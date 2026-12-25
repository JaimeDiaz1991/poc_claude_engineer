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
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

RAIZ_REPO = Path(__file__).resolve().parent.parent
RUTA_TARIFAS = RAIZ_REPO / "config" / "tarifas.json"
REINICIO = (4, 16)  # viernes 16:00, como Config.reinicio del despachador
DEPARTAMENTOS = ("innovacion", "investigacion", "seguridad", "factoria", "despachador", "costes", "documentacion")
FUENTES = ("total_cost_usd", "tokens_x_precio", "tope_supuesto")
FUENTES_ROL = ("medido", "reparto_estimado")  # ARQ-252: fuente del coste de cada rol
CLAVES_TOKENS = ("entrada", "salida", "cache_lectura", "cache_creacion", "razonamiento")
# ARQ-315: escritura en caché por duración; solo aparecen en el evento si la CLI las informa
CLAVES_CACHE_TTL = {"cache_creacion_5m": "ephemeral_5m_input_tokens", "cache_creacion_1h": "ephemeral_1h_input_tokens"}
CAMPOS = ("origen", "motor_pagador", "motor_ticket", "modelo", "esfuerzo", "proyecto", "ticket", "departamentos",
          "talla", "fase", "vuelta", "intento", "coste_nativo_micro", "unidad", "fuente", "minutos",
          "resultado", "causa", "roles", "estimacion_micro")
logger = logging.getLogger("gasto")


def _en_pruebas() -> bool:
    """¿Este proceso es una batería de tests? (pytest, `-m unittest` o un fichero de tests/ lanzado a mano)."""
    main = sys.modules.get("__main__")
    fichero = getattr(main, "__file__", None)
    return ("pytest" in sys.modules or getattr(main, "__package__", None) == "unittest"
            or bool(fichero) and Path(fichero).resolve().parent == RAIZ_REPO / "tests")


def exigir_aislamiento(ruta) -> None:
    """ARQ-292: en pruebas solo se escribe gasto o consumo dentro de la carpeta temporal del sistema."""
    if _en_pruebas() and not Path(ruta).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()):
        raise PermissionError(f"los tests no escriben en el libro de gasto ni en el consumo reales: {ruta}")


def departamentos_de(etiquetas) -> list[str]:
    """Filtra etiquetas operativas y conserva cada departamento una sola vez."""
    return [dep for dep in DEPARTAMENTOS if dep in (etiquetas or ())]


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


CLASES_PRECIO = ("input", "cached", "cache_write", "output")


def modelo_codex(tarifas: dict, modelo) -> tuple[dict, Decimal]:
    """(precios en USD por millón, tope en USD por turno) de un modelo de Codex. ValueError dice qué falta:
    nunca se usa el precio de otro modelo."""
    modelos = ((tarifas.get("motores") or {}).get("codex") or {}).get("modelos") or {}
    datos = modelos.get(modelo) or {}
    crudos = datos.get("precio_usd_por_millon") or {}
    valores = {**{k: crudos.get(k) for k in CLASES_PRECIO}, "tope_usd": datos.get("tope_usd")}
    try:
        numeros = {k: Decimal(str(v)) for k, v in valores.items() if v is not None and not isinstance(v, bool)}
    except ArithmeticError:
        numeros = {}
    faltan = [k for k in valores if k not in numeros or not numeros[k].is_finite() or numeros[k] <= 0]
    if faltan:
        raise ValueError(f"config/tarifas.json no tiene {', '.join(faltan)} del modelo de Codex «{modelo}»")
    tope = numeros.pop("tope_usd")
    return numeros, tope


def coste_codex_micro(tokens: dict, tarifas: dict, modelo=None) -> Optional[int]:
    """Micro-USD de Codex a partir de tokens x precio del modelo (None si faltan tokens o precios)."""
    try:
        p, _ = modelo_codex(tarifas, modelo)
        ent, sal = int(tokens["entrada"]), int(tokens["salida"])
        cl, cc = int(tokens.get("cache_lectura") or 0), int(tokens.get("cache_creacion") or 0)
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


# --- ARQ-252: coste por rol dentro de una ejecución -------------------------------------------
# La CLI (claude 2.1.353, `-p --output-format json`) da modelUsage y subagent_stats, pero NO el coste
# por subagente. Sí deja tokens medidos por subagente en <proyecto>/<sesion>/subagents/agent-*.jsonl
# (+ .meta.json con agentType). Por eso el coste de Claude por rol es `reparto_estimado` (nunca `medido`);
# el de Codex sale del turno de cada rol y es `medido`.
ROL_ORQUESTADOR = "orquestador"


def repartir_micro(total: int, pesos: dict) -> dict:
    """Reparte `total` (micro, entero) entre las claves en proporción a `pesos` (método del mayor resto).
    La suma de lo repartido es exactamente `total`. Sin pesos positivos todo va a la primera clave."""
    if not pesos:
        return {}
    suma = sum(Decimal(str(p)) for p in pesos.values() if p and p > 0)
    if suma <= 0:
        claves = list(pesos)
        return {k: (total if i == 0 else 0) for i, k in enumerate(claves)}
    exactos = {k: Decimal(total) * Decimal(str(max(p or 0, 0))) / suma for k, p in pesos.items()}
    base = {k: int(v) for k, v in exactos.items()}
    resto = total - sum(base.values())
    for k in sorted(exactos, key=lambda k: (exactos[k] - base[k]), reverse=True)[:resto]:
        base[k] += 1
    return base


def _validar_roles(roles, total) -> Optional[list]:
    """Normaliza `roles`; exige fuente válida y que la suma coincida con el total al micro."""
    if not roles:
        return None
    salida = []
    for r in roles:
        if r.get("fuente") not in FUENTES_ROL:
            raise ValueError(f"fuente de rol desconocida: {r.get('fuente')}")
        salida.append({"rol": r["rol"], "coste_nativo_micro": _entero_o_none(r.get("coste_nativo_micro")),
                       "fuente": r["fuente"],
                       "tokens": {k: _entero_o_none((r.get("tokens") or {}).get(k)) for k in CLAVES_TOKENS}})
    if total is not None and any(r["coste_nativo_micro"] is None for r in salida):
        raise ValueError("roles con coste desconocido en un evento con coste")
    if total is not None and sum(r["coste_nativo_micro"] for r in salida) != total:
        raise ValueError("la suma por roles no coincide con el total del evento")
    return salida


def _peso_tokens(t: dict) -> int:
    return sum(int(t.get(k) or 0) for k in CLAVES_TOKENS)


def uso_subagentes(directorio) -> dict:
    """Tokens medidos por rol (agentType) a partir de los transcripts de subagentes de una sesión de Claude.
    Cada mensaje del asistente se cuenta una vez por `message.id`. Devuelve {} si no hay nada legible."""
    uso: dict = {}
    for meta in sorted(Path(directorio).glob("agent-*.meta.json")):
        try:
            rol = json.loads(meta.read_text(encoding="utf-8")).get("agentType")
            vistos, acum = set(), dict.fromkeys(CLAVES_TOKENS, 0)
            for linea in meta.with_name(meta.name[:-len(".meta.json")] + ".jsonl").read_text(encoding="utf-8").splitlines():
                try:
                    m = json.loads(linea).get("message") or {}
                except (ValueError, AttributeError):
                    continue
                u = m.get("usage") if isinstance(m, dict) else None
                if not u or m.get("id") in vistos and m.get("id"):
                    continue
                vistos.add(m.get("id"))
                acum["entrada"] += int(u.get("input_tokens") or 0)
                acum["salida"] += int(u.get("output_tokens") or 0)
                acum["cache_lectura"] += int(u.get("cache_read_input_tokens") or 0)
                acum["cache_creacion"] += int(u.get("cache_creation_input_tokens") or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if rol:
            destino = uso.setdefault(rol, dict.fromkeys(CLAVES_TOKENS, 0))
            for k, v in acum.items():
                destino[k] += v
    return uso


def dir_subagentes(cwd, sesion: Optional[str], base: Optional[Path] = None) -> Optional[Path]:
    """Carpeta de transcripts de subagentes de una sesión (la CLI codifica el cwd cambiando / y . por -)."""
    if not sesion:
        return None
    base = Path(base) if base else Path.home() / ".claude" / "projects"
    codificado = "".join("-" if c in "/." else c for c in str(cwd))
    return base / codificado / str(sesion) / "subagents"


def desglose_claude(total_micro: Optional[int], tokens_por_rol: dict, tokens_total: Optional[dict] = None) -> Optional[list]:
    """Coste de Claude por rol, repartido en proporción a tokens: fuente `reparto_estimado`.
    `tokens_total` (opcional, todos los tokens de la ejecución) aporta el resto como `orquestador`."""
    if total_micro is None or not tokens_por_rol:
        return None
    roles = {r: dict(t) for r, t in tokens_por_rol.items()}
    if tokens_total:
        resto = {k: max(int(tokens_total.get(k) or 0) - sum(int(t.get(k) or 0) for t in roles.values()), 0)
                 for k in CLAVES_TOKENS}
        if _peso_tokens(resto) > 0:
            roles[ROL_ORQUESTADOR] = resto
    partes = repartir_micro(total_micro, {r: _peso_tokens(t) for r, t in roles.items()})
    return [{"rol": r, "coste_nativo_micro": partes[r], "fuente": "reparto_estimado", "tokens": roles[r]}
            for r in roles]


def tokens_de_model_usage(model_usage) -> Optional[dict]:
    """ARQ-252 (revisión): tokens totales de la sesión, sumando `modelUsage` de todos los modelos,
    con las mismas claves que CLAVES_TOKENS. Sin datos, None."""
    if not isinstance(model_usage, dict) or not model_usage:
        return None
    nombres = {"entrada": "inputTokens", "salida": "outputTokens", "cache_lectura": "cacheReadInputTokens",
               "cache_creacion": "cacheCreationInputTokens", "razonamiento": "thinkingTokens"}
    total = dict.fromkeys(CLAVES_TOKENS, 0)
    for m in model_usage.values():
        if isinstance(m, dict):
            for clave, nombre in nombres.items():
                total[clave] += int(m.get(nombre) or 0)
    return total


def tokens_de_claude(salida: dict) -> Optional[dict]:
    """Tokens de una salida de `claude -p`: totales de `modelUsage` más, si `usage.cache_creation` los da,
    los escritos en caché de 5 minutos y de 1 hora (ARQ-315). Sin datos, None."""
    total = tokens_de_model_usage(salida.get("modelUsage"))
    uso = salida.get("usage")
    creacion = uso.get("cache_creation") if isinstance(uso, dict) else None
    creacion = creacion if isinstance(creacion, dict) else {}
    por_ttl = {clave: creacion[nombre] for clave, nombre in CLAVES_CACHE_TTL.items()
               if _entero_o_none(creacion.get(nombre)) is not None}
    return {**(total or {}), **por_ttl} or None


def desglose_codex(total_micro: Optional[int], turnos: list, tarifas: dict, modelo=None) -> Optional[list]:
    """Coste de Codex por rol: cada turno trae su rol y sus tokens, sin estimar (fuente `medido`).
    Se valora cada turno con la tarifa y el redondeo se absorbe para que la suma sea el total."""
    if total_micro is None or not turnos:
        return None
    por_rol: dict = {}
    for tu in turnos:
        acum = por_rol.setdefault(tu["rol"], dict.fromkeys(CLAVES_TOKENS, 0))
        for k in CLAVES_TOKENS:
            acum[k] += int((tu.get("tokens") or {}).get(k) or 0)
    costes = {r: coste_codex_micro(t, tarifas, modelo) for r, t in por_rol.items()}
    if any(c is None for c in costes.values()):
        return None
    partes = repartir_micro(total_micro, costes)
    return [{"rol": r, "coste_nativo_micro": partes[r], "fuente": "medido", "tokens": por_rol[r]} for r in por_rol]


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
    e["tokens"].update({k: tokens[k] for k in CLAVES_CACHE_TTL if _entero_o_none(tokens.get(k)) is not None})
    if e["fuente"] not in FUENTES + (None,):
        raise ValueError(f"fuente desconocida: {e['fuente']}")
    if e["coste_nativo_micro"] is None and e["fuente"] == "tokens_x_precio" and e["motor_pagador"] == "codex":
        e["coste_nativo_micro"] = coste_codex_micro(e["tokens"], tarifas, e.get("modelo"))
    if e["coste_nativo_micro"] is not None:
        e["coste_nativo_micro"] = _entero_o_none(e["coste_nativo_micro"])
    e["eur_micro"] = evento.get("eur_micro")
    if e["eur_micro"] is None:
        e["eur_micro"] = eur_micro(e["motor_pagador"], e["coste_nativo_micro"], e["minutos"], tarifas)
    e["roles"] = _validar_roles(evento.get("roles"), e["coste_nativo_micro"])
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
        exigir_aislamiento(ruta)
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


def leer_libro(raiz, bruto: bool = False) -> list:
    """Eventos vigentes: sin los corregidos (`corrige`) ni las anulaciones. `bruto=True` devuelve todo."""
    eventos = []
    for ruta in sorted(Path(raiz).glob("*.jsonl")):
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            try:
                eventos.append(json.loads(linea))
            except json.JSONDecodeError:
                continue
    if bruto:
        return eventos
    corregidos = {e["corrige"] for e in eventos if isinstance(e, dict) and e.get("corrige")}
    return [e for e in eventos
            if not isinstance(e, dict) or e.get("id") not in corregidos and e.get("origen") != "anulacion"]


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
            "modelo": r.get("modelo"), "esfuerzo": r.get("esfuerzo"), "ticket": r["clave"], "proyecto": r["clave"].split("-")[0],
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
            exigir_aislamiento(ruta)
            ruta.parent.mkdir(parents=True, exist_ok=True)
            if e["id"] in _ids_existentes(ruta):
                continue
            with open(ruta, "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
            nuevos += 1
        except Exception as exc:
            logger.error("No se pudo importar una línea: %s", exc)
    return nuevos
