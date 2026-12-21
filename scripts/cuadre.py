#!/usr/bin/env python3
"""Cuadre semanal del libro de gasto contra la cuota real (ARQ-249, Gasto F3).

Compara la suma del libro de Claude ($eq) con la variación del % semanal de `logs/cuota.json`,
calcula la capacidad observada ($eq por 1 % de cuota) y el residuo (cuota consumida que el libro no
explica). `cuota.json` solo guarda la última lectura, así que cada lectura se añade además a
`logs/gasto/cuota-lecturas.jsonl` (solo de añadir; lo hace `statusline-cuota.py` y este mismo script).
Sin al menos 2 lecturas en la semana el resultado es «sin dato», nunca 0. No aplica nada sola: la
nueva versión de `config/tarifas.json` es solo una propuesta.

Uso: cuadre.py [--actual | --semana AAAA-Wnn] [--codex-pct N] [--ticket-tracker CLAVE]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import queue
import subprocess
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gasto  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
LOGS = RAIZ / "logs"
UMBRAL_RESIDUO = 0.10      # residuo > 10 % de la cuota consumida -> alerta de cobertura
UMBRAL_CAPACIDAD = 0.05    # capacidad observada a más de un 5 % de la vigente -> propuesta
SIN_DATO = "sin dato"


def _ruta_lecturas(raiz) -> Path:
    return Path(raiz) / "cuota-lecturas.jsonl"


def anotar_lectura(motor: str, pct, ts: Optional[dt.datetime] = None, origen: str = "manual",
                   raiz=None) -> Optional[dict]:
    """Añade una lectura del % semanal usado. Devuelve None (sin escribir) si el dato no es válido
    o repite la última lectura de ese motor. Nunca lanza."""
    try:
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 <= pct <= 100:
            return None
        ruta = _ruta_lecturas(raiz or LOGS / "gasto")
        ts = ts or dt.datetime.now()
        lectura = {"ts": ts.isoformat(timespec="seconds"), "motor": motor, "semana_pct": round(float(pct), 1),
                   "origen": origen}
        previas = [x for x in leer_lecturas(ruta.parent) if x["motor"] == motor]
        if previas and previas[-1]["semana_pct"] == lectura["semana_pct"] \
                and gasto.semana_cuota(dt.datetime.fromisoformat(previas[-1]["ts"])) == gasto.semana_cuota(ts):
            return None  # sin cambio: no se llena el fichero con lo mismo
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(json.dumps(lectura, ensure_ascii=False) + "\n")
        return lectura
    except Exception as exc:  # noqa: BLE001 - anotar nunca rompe a quien llama
        print(f"[cuadre] no se pudo anotar la lectura: {exc}", file=sys.stderr)
        return None


def anotar_desde_cuota_json(ruta_cuota=None, raiz=None) -> Optional[dict]:
    """Copia la lectura semanal actual de cuota.json al historial (Claude)."""
    try:
        datos = json.loads(Path(ruta_cuota or LOGS / "cuota.json").read_text(encoding="utf-8"))
        return anotar_lectura("claude", datos.get("semana"), dt.datetime.fromisoformat(datos["anotado"]),
                              datos.get("origen") or "cuota.json", raiz)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def extraer_pct_codex(resultado) -> Optional[float]:
    """% usado de la ventana semanal en la respuesta de `account/rateLimits/read` (None si no está)."""
    try:
        limites = resultado["rateLimits"]
        ventanas = [v for v in (limites.get("secondary"), limites.get("primary")) if isinstance(v, dict)]
        # La ventana semanal dura 10080 min; si no se indica, la secundaria es la semanal.
        for v in ventanas:
            if v.get("windowDurationMins") == 10080 and isinstance(v.get("usedPercent"), (int, float)):
                return float(v["usedPercent"])
        sec = limites.get("secondary")
        if isinstance(sec, dict) and isinstance(sec.get("usedPercent"), (int, float)):
            return float(sec["usedPercent"])
    except (KeyError, TypeError, AttributeError):
        pass
    return None


def leer_codex_app_server(lanzar: Optional[Callable] = None, timeout: float = 15.0) -> Optional[float]:
    """Lee el % semanal de Codex Plus del app-server (`codex app-server`, JSON-RPC por stdio).
    Devuelve None si no hay codex, no responde o no expone el %. Nunca lanza."""
    try:
        if lanzar is None:
            def lanzar():
                return subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True)
        proc = lanzar()
        try:
            limite = time.monotonic() + timeout
            cola: queue.Queue = queue.Queue()

            def lector():  # readline() bloquea: se lee en un hilo y el plazo se aplica al consumir
                for linea in iter(proc.stdout.readline, ""):
                    cola.put(linea)
                cola.put(None)

            threading.Thread(target=lector, daemon=True).start()

            def pedir(id_, metodo, params):
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": id_, "method": metodo, "params": params}) + "\n")
                proc.stdin.flush()
                while True:
                    restante = limite - time.monotonic()
                    if restante <= 0:
                        return None
                    try:
                        linea = cola.get(timeout=restante)
                    except queue.Empty:
                        return None
                    if linea is None:
                        return None
                    msg = json.loads(linea)
                    if isinstance(msg, dict) and msg.get("id") == id_:
                        return msg.get("result") if "error" not in msg else None
            if pedir(1, "initialize", {"clientInfo": {"name": "cuadre", "title": "cuadre", "version": "1"}}) is None:
                return None
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "initialized"}) + "\n")
            proc.stdin.flush()
            return extraer_pct_codex(pedir(2, "account/rateLimits/read", {}))
        finally:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001 - la lectura automática es best-effort
        return None


def leer_lecturas(raiz) -> list:
    ruta = _ruta_lecturas(raiz)
    salida = []
    if ruta.exists():
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            try:
                x = json.loads(linea)
                dt.datetime.fromisoformat(x["ts"])
                if x["motor"] and isinstance(x["semana_pct"], (int, float)):
                    salida.append(x)
            except (ValueError, KeyError, TypeError):
                continue
    return sorted(salida, key=lambda x: x["ts"])


def _tramo(lecturas: list, motor: str, semana: str):
    """Primera y última lectura del motor en la semana (None si hay menos de 2 o no avanza el %)."""
    ls = [x for x in lecturas if x["motor"] == motor
          and gasto.semana_cuota(dt.datetime.fromisoformat(x["ts"])) == semana]
    if len(ls) < 2 or ls[-1]["semana_pct"] <= ls[0]["semana_pct"]:
        return None
    return ls[0], ls[-1]


def _suma_libro_micro(eventos: list, motor: str, desde: str, hasta: str) -> int:
    return sum(e["coste_nativo_micro"] for e in eventos
               if e.get("motor_pagador") == motor and e.get("coste_nativo_micro") is not None
               and desde <= e["ts"] <= hasta)


def cuadrar(semana: str, raiz_gasto=None, tarifas: Optional[dict] = None) -> dict:
    """Cuadre de una semana de cuota. Devuelve un dict con `claude`, `codex` y `alertas`."""
    raiz_gasto = Path(raiz_gasto or LOGS / "gasto")
    tarifas = tarifas or gasto.cargar_tarifas()
    lecturas, eventos = leer_lecturas(raiz_gasto), gasto.leer_libro(raiz_gasto)
    res = {"semana": semana, "claude": {"estado": SIN_DATO}, "codex": {"estado": SIN_DATO}, "alertas": [],
           "propuesta_tarifas": None}

    t = _tramo(lecturas, "claude", semana)
    if t:
        a, b = t
        delta = Decimal(str(b["semana_pct"])) - Decimal(str(a["semana_pct"]))
        libro = Decimal(_suma_libro_micro(eventos, "claude", a["ts"], b["ts"])) / 1_000_000
        vigente = Decimal(str(tarifas["motores"]["claude"]["capacidad_eq_semana"]))
        consumida = delta * vigente / 100            # $eq que la cuota dice haber gastado
        observada = libro / delta                    # $eq por 1 %
        residuo = consumida - libro
        residuo_pct = residuo / consumida
        res["claude"] = {
            "estado": "ok", "desde": a["ts"], "hasta": b["ts"], "delta_pct": float(delta),
            "libro_eq": float(libro), "cuota_eq": float(consumida),
            "capacidad_observada_eq_por_pct": float(observada), "capacidad_observada_eq_semana": float(observada * 100),
            "capacidad_vigente_eq_semana": float(vigente),
            "residuo_eq": float(residuo), "residuo_pct": float(residuo_pct * 100),
            "residuo_eur": (gasto.eur_micro("claude", gasto.a_micro(residuo), None, tarifas) or 0) / 1_000_000,
        }
        if residuo_pct > Decimal(str(UMBRAL_RESIDUO)):
            res["alertas"].append(
                f"Cuadre {semana}: alerta de cobertura. El libro no explica {residuo_pct * 100:.1f} % de la cuota "
                f"({residuo:.2f} $eq, {res['claude']['residuo_eur']:.2f} EUR)")
        if libro > 0 and abs(observada * 100 - vigente) / vigente > Decimal(str(UMBRAL_CAPACIDAD)):
            nueva = json.loads(json.dumps(tarifas))
            nueva["motores"]["claude"]["capacidad_eq_semana"] = round(float(observada * 100), 1)
            nueva["version"] = f"{tarifas.get('version')}+cuadre-{semana}"
            res["propuesta_tarifas"] = {"motor": "claude", "capacidad_eq_semana": nueva["motores"]["claude"]["capacidad_eq_semana"],
                                        "version": nueva["version"], "aplicada": False}
            res["alertas"].append(
                f"Cuadre {semana}: capacidad observada {float(observada * 100):.1f} $eq/semana frente a "
                f"{float(vigente):.0f} vigente; se propone config/tarifas.json {nueva['version']} (no aplicada)")

    t = _tramo(lecturas, "codex", semana)
    if t:
        a, b = t
        delta = b["semana_pct"] - a["semana_pct"]
        usd = Decimal(_suma_libro_micro(eventos, "codex", a["ts"], b["ts"])) / 1_000_000
        res["codex"] = {"estado": "ok", "desde": a["ts"], "hasta": b["ts"], "delta_pct": delta,
                        "libro_usd": float(usd), "usd_por_pct": float(usd / Decimal(str(delta))),
                        "libro_eur": (gasto.eur_micro("codex", gasto.a_micro(usd), None, tarifas) or 0) / 1_000_000}
    return res


def avisar(res: dict, log: Callable = print, api: Optional[Callable] = None, clave: Optional[str] = None) -> None:
    import informe_consumo
    for texto in res["alertas"]:
        log(texto)
        informe_consumo.comentar_alerta(api, clave, texto)


def informe(res: dict) -> str:
    c, x = res["claude"], res["codex"]
    out = [f"Cuadre de la semana {res['semana']}"]
    if c["estado"] != "ok":
        out.append(f"Claude: {SIN_DATO} (menos de 2 lecturas del % semanal, o el % no avanzó)")
    else:
        out.append(f"Claude: libro {c['libro_eq']:.2f} $eq · cuota {c['cuota_eq']:.2f} $eq ({c['delta_pct']:.1f} %) · "
                   f"capacidad observada {c['capacidad_observada_eq_por_pct']:.3f} $eq/1 % "
                   f"({c['capacidad_observada_eq_semana']:.1f}/semana, vigente {c['capacidad_vigente_eq_semana']:.0f})")
        out.append(f"Residuo: {c['residuo_eq']:.2f} $eq = {c['residuo_eur']:.2f} EUR = {c['residuo_pct']:.1f} %")
    if x["estado"] != "ok":
        out.append(f"Codex: {SIN_DATO} (anota el % con --codex-pct, mínimo 2 lecturas en la semana)")
    else:
        out.append(f"Codex: libro {x['libro_usd']:.2f} USD ({x['libro_eur']:.2f} EUR) · plan {x['delta_pct']:.1f} % · "
                   f"{x['usd_por_pct']:.3f} USD por 1 %")
    return "\n".join(out)


def _api_jira(clave: str, texto: str) -> None:
    subprocess.run(["jira", "issue", "comment", "add", clave, texto, "--no-input"], check=False, timeout=60,
                   capture_output=True)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--semana", help="semana de cuota AAAA-Wnn (por defecto, la anterior)")
    p.add_argument("--actual", action="store_true", help="la semana en curso")
    p.add_argument("--codex-pct", type=float, help="anota el %% semanal usado de Codex Plus ahora")
    p.add_argument("--sin-app-server", action="store_true", help="no intenta leer el %% de Codex del app-server")
    p.add_argument("--ticket-tracker", help="ticket donde comentar las alertas")
    a = p.parse_args(argv)
    ahora = dt.datetime.now()
    if a.codex_pct is not None:
        if anotar_lectura("codex", a.codex_pct, ahora, "manual") is None:
            print("Lectura de Codex no válida o repetida (0-100)", file=sys.stderr)
    elif not a.sin_app_server:
        pct = leer_codex_app_server()
        if pct is not None:
            anotar_lectura("codex", pct, ahora, "app-server")
    anotar_desde_cuota_json()
    semana = a.semana or gasto.semana_cuota(ahora if a.actual else ahora - dt.timedelta(days=7))
    res = cuadrar(semana)
    print(informe(res))
    avisar(res, api=_api_jira if a.ticket_tracker else None, clave=a.ticket_tracker)
    return 0


if __name__ == "__main__":
    sys.exit(main())
