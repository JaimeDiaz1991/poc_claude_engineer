"""Libro de gasto (ARQ-247): eventos por llamada a un motor, solo de añadir.

Una línea por evento en logs/gasto/AAAA-Wnn.jsonl (semana de cuota). Nunca se reescribe:
una corrección es un evento nuevo con `corrige: <id>`. Importes en enteros de micro-unidades
(1e-6); desconocido = None, nunca 0. No importa el despachador: este le pasa la raíz.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

RAIZ_REPO = Path(__file__).resolve().parent.parent
RUTA_TARIFAS = RAIZ_REPO / "config" / "tarifas.json"
REINICIO = (4, 16)  # viernes 16:00, como Config.reinicio del despachador
FUENTES = ("total_cost_usd", "tokens_x_precio", "tope_supuesto")
CLAVES_TOKENS = ("entrada", "salida", "cache_lectura", "cache_creacion", "razonamiento")
CAMPOS = ("origen", "motor_pagador", "motor_ticket", "modelo", "proyecto", "ticket", "departamentos",
          "talla", "fase", "vuelta", "intento", "coste_nativo_micro", "unidad", "fuente", "minutos",
          "resultado", "causa")
logger = logging.getLogger("gasto")


def a_micro(valor) -> Optional[int]:
    """Importe -> entero en micro-unidades. None si es desconocido (nunca 0)."""
    if valor is None or isinstance(valor, bool):
        return None
    try:
        d = Decimal(str(valor))
    except Exception:
        return None
    if not d.is_finite():
        return None
    return int((d * 1_000_000).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def cargar_tarifas(ruta: Optional[Path] = None) -> dict:
    return json.loads(Path(ruta or RUTA_TARIFAS).read_text(encoding="utf-8"))


def _inicio_semana(ts: dt.datetime, reinicio=REINICIO) -> dt.datetime:
    dia, hora = reinicio
    base = ts.replace(hour=hora, minute=0, second=0, microsecond=0)
    base -= dt.timedelta(days=(ts.weekday() - dia) % 7)
    return base - dt.timedelta(days=7) if base > ts else base


def semana_cuota(ts: dt.datetime, reinicio=REINICIO) -> str:
    """Etiqueta AAAA-Wnn de la semana de cuota (ISO de la fecha en que empezó)."""
    iso = _inicio_semana(ts, reinicio).isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def coste_codex_micro(tokens: dict, tarifas: dict) -> Optional[int]:
    """Micro-USD de Codex a partir de tokens x precio (None si faltan tokens o precios)."""
    precios = ((tarifas.get("motores") or {}).get("codex") or {}).get("precio_usd_por_millon")
    try:
        ent, sal = int(tokens["entrada"]), int(tokens["salida"])
        cl, cc = int(tokens.get("cache_lectura") or 0), int(tokens.get("cache_creacion") or 0)
        p = {k: Decimal(str(v)) for k, v in precios.items()}
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    sin_cache = max(ent - cl - cc, 0)
    # precio por millón == micro-USD por token
    total = sin_cache * p["input"] + cl * p["cached"] + cc * p["cache_write"] + sal * p["output"]
    return a_micro(total / 1_000_000)


def eur_micro(motor: str, coste_nativo_micro: Optional[int], minutos, tarifas: dict) -> Optional[int]:
    """Coste en micro-EUR según la tarifa del motor; None si no se puede calcular."""
    t = (tarifas.get("motores") or {}).get(motor)
    if not t:
        return None
    try:
        if motor == "claude":
            if coste_nativo_micro is None:
                return None
            # plan con IVA, prorrateado por semana (12/52 del año) y por capacidad semanal en $eq
            eur_eq = (Decimal(str(t["eur_mes"])) * (1 + Decimal(str(t["iva"]))) * 12 / 52
                      / Decimal(str(t["capacidad_eq_semana"])))
            return a_micro(Decimal(coste_nativo_micro) / 1_000_000 * eur_eq)
        if motor == "codex":
            if coste_nativo_micro is None:
                return None
            return a_micro(Decimal(coste_nativo_micro) / 1_000_000 * Decimal(str(t["usd_eur"])))
        if motor == "opencode":
            if minutos is None:
                return None
            return a_micro(Decimal(str(minutos)) / 60 * Decimal(str(t["eur_hora_maquina"])))
    except Exception:
        return None
    return None


def _entero_o_none(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def normalizar(evento: dict, tarifas: dict, ahora: Optional[dt.datetime] = None) -> dict:
    """Completa y valida los campos obligatorios de un evento."""
    ahora = ahora or dt.datetime.now()
    e = {k: evento.get(k) for k in CAMPOS}
    e["ts"] = evento.get("ts") or ahora.isoformat(timespec="seconds")
    ts = dt.datetime.fromisoformat(e["ts"])
    e["origen"] = e["origen"] or "ejecucion"
    e["motor_pagador"] = e["motor_pagador"] or e["motor_ticket"]
    e["motor_ticket"] = e["motor_ticket"] or e["motor_pagador"]
    e["departamentos"] = list(e["departamentos"] or [])
    e["vuelta"] = e["vuelta"] or 0
    e["intento"] = e["intento"] or 1
    tokens = evento.get("tokens") or {}
    e["tokens"] = {k: _entero_o_none(tokens.get(k)) for k in CLAVES_TOKENS}
    if e["fuente"] not in FUENTES + (None,):
        raise ValueError(f"fuente desconocida: {e['fuente']}")
    if e["coste_nativo_micro"] is None and e["fuente"] == "tokens_x_precio" and e["motor_pagador"] == "codex":
        e["coste_nativo_micro"] = coste_codex_micro(e["tokens"], tarifas)
    if e["coste_nativo_micro"] is not None:
        e["coste_nativo_micro"] = _entero_o_none(e["coste_nativo_micro"])
    e["eur_micro"] = evento.get("eur_micro")
    if e["eur_micro"] is None:
        e["eur_micro"] = eur_micro(e["motor_pagador"], e["coste_nativo_micro"], e["minutos"], tarifas)
    e["version_tarifa"] = tarifas.get("version")
    if evento.get("corrige"):
        e["corrige"] = evento["corrige"]
    clave = evento.get("id_clave") or json.dumps(
        [e["origen"], e["motor_pagador"], e["ticket"], e["fase"], e["vuelta"], e["intento"], e["ts"],
         e["corrige"] if "corrige" in e else None], ensure_ascii=False)
    e["id"] = evento.get("id") or hashlib.sha256(clave.encode()).hexdigest()[:20]
    e["_ts"] = ts
    return e


def _ruta_libro(raiz: Path, ts: dt.datetime) -> Path:
    return Path(raiz) / f"{semana_cuota(ts)}.jsonl"


def _ids_existentes(ruta: Path) -> set:
    ids = set()
    if ruta.exists():
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            try:
                ids.add(json.loads(linea).get("id"))
            except json.JSONDecodeError:
                continue
    return ids


def apuntar(evento: dict, *, raiz=None) -> Optional[dict]:
    """Única puerta de escritura. Añade el evento al libro; nunca lanza (el fallo va al log)."""
    try:
        if raiz is None:
            raise ValueError("falta la raíz del libro de gasto")
        e = normalizar(evento, cargar_tarifas())
        ts = e.pop("_ts")
        ruta = _ruta_libro(Path(raiz), ts)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        if e["id"] in _ids_existentes(ruta):
            return e  # idempotente: ya estaba
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return e
    except Exception as exc:
        logger.error("No se pudo apuntar el gasto: %s", exc)
        print(f"[gasto] no se pudo apuntar el gasto: {exc}", file=sys.stderr)
        return None


def leer_libro(raiz) -> list:
    eventos = []
    for ruta in sorted(Path(raiz).glob("*.jsonl")):
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            try:
                eventos.append(json.loads(linea))
            except json.JSONDecodeError:
                continue
    return eventos


def _lineas_consumo(ruta_consumo) -> list:
    registros = []
    for linea in Path(ruta_consumo).read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(linea)
        except json.JSONDecodeError:
            continue
        if isinstance(r, dict) and r.get("clave") and r.get("inicio"):
            registros.append(r)
    return registros


def suma_micro(ruta_consumo) -> int:
    """Suma de `coste` de consumo.jsonl en micro-unidades (línea a línea; sin coste = no suma)."""
    return sum(m for m in (a_micro(r.get("coste")) for r in _lineas_consumo(ruta_consumo)) if m is not None)


def suma_libro_micro(raiz, origen: str = "importado") -> int:
    return sum(e["coste_nativo_micro"] for e in leer_libro(raiz)
               if e.get("origen") == origen and e.get("coste_nativo_micro") is not None)


def importar_historico(ruta_consumo, raiz) -> int:
    """Un evento `importado` por línea de consumo.jsonl; reimportar no duplica. Devuelve los nuevos."""
    nuevos = 0
    for r in _lineas_consumo(ruta_consumo):
        motor = r.get("motor") or "claude"
        fase = r.get("fase") or "completa"
        evento = {
            "id_clave": f"importado|{r['clave']}|{r['inicio']}|{fase}",
            "id": hashlib.sha256(f"importado|{r['clave']}|{r['inicio']}|{fase}".encode()).hexdigest()[:20],
            "ts": r["inicio"], "origen": "importado", "motor_pagador": motor, "motor_ticket": motor,
            "modelo": r.get("modelo"), "ticket": r["clave"], "proyecto": r["clave"].split("-")[0],
            "talla": r.get("talla"), "fase": fase, "vuelta": r.get("vuelta") or 0,
            "coste_nativo_micro": a_micro(r.get("coste")),
            "unidad": "eq_usd" if motor == "claude" else "usd",
            "fuente": "total_cost_usd" if r.get("coste_verificado", True) else "tope_supuesto",
            "minutos": r.get("minutos"),
            "resultado": "limite" if r.get("limite") else r.get("validacion") or "ok", "causa": None,
        }
        try:
            e = normalizar(evento, cargar_tarifas())
            ts = e.pop("_ts")
            ruta = _ruta_libro(Path(raiz), ts)
            ruta.parent.mkdir(parents=True, exist_ok=True)
            if e["id"] in _ids_existentes(ruta):
                continue
            with open(ruta, "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
            nuevos += 1
        except Exception as exc:
            logger.error("No se pudo importar una línea: %s", exc)
    return nuevos
