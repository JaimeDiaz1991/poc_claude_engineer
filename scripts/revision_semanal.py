#!/usr/bin/env python3
"""Revisión semanal de arquitectura (ARQ-128): bloqueos, reintentos y gasto, sin LLM.

Solo escribe claves de ticket, causas de una lista fija y cifras: nunca el texto libre del log.
"""
import argparse
import datetime as dt
import re
import sys
from pathlib import Path
from typing import Optional

import informe_consumo as ic
import sprint

_CLAVE = re.compile(r"[A-Z][A-Z0-9]*-\d+")
_LINEA = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] BLOQUEADO ([A-Z][A-Z0-9]*-\d+): (.*)$")
_FALLOS = ("fallo", "limite", "error")
_EJECUCION = ("ok",) + _FALLOS
_VENTANA = dt.timedelta(hours=6)  # máximo entre el inicio de una ejecución y su BLOQUEADO
TOP = 5


def _patrones(*pares):
    return tuple((re.compile(p, re.I), causa) for p, causa in pares)


# Redacciones concretas: afinan causas que `causa_fallo` solo da en grueso (ci, motor, verificacion)
_ESPECIFICOS = _patrones(
    (r"el ci no arranc[óo]", "CI no arrancó"),
    (r"fall[óo] `npm test", "npm test"),
    (r"(el agente|opencode|codex)[^.]{0,40} terminó con código 1\b", "agente código 1"),
)
_GENERICOS = _patrones(
    (r"l[íi]mite de uso|usage limit|rate limit", "límite de uso"),
    (r"tiempo agotado|timed out|timeout", "timeout"),
    (r"fall[óo] el ci\b", "CI"),
    (r"validaci[óo]n de aceptaci[óo]n", "validación"),
    (r"la rama no integra", "conflicto"),
    (r"el revisor", "revisión"),
    (r"la sesión no confirmó|registro in|el agente no escribió", "registro"),
    (r"el agente no pudo completar", "agente no pudo completar"),
)
_ESTRUCTURADAS = {
    "limite_uso": "límite de uso", "tope": "tope de gasto", "tiempo": "timeout", "ci": "CI", "e2e": "e2e",
    "validacion": "validación", "revision": "revisión", "publicacion": "publicación", "registro": "registro",
    "agente": "agente no pudo completar", "conflicto": "conflicto", "motor": "motor", "red": "red",
    "verificacion": "verificación (tests)", "herramienta": "herramienta",
}


def _fecha(r) -> Optional[dt.datetime]:
    try:
        return ic._fecha(r).replace(tzinfo=None)
    except (KeyError, TypeError, ValueError):
        return None


def _validos(registros: list) -> list:
    return [r for r in registros
            if isinstance(r, dict) and _CLAVE.fullmatch(str(r.get("clave"))) and _fecha(r)]


def parsear_bloqueos(log: str) -> list:
    """[(fecha, clave, motivo)] de las líneas BLOQUEADO; las demás o sin fecha válida se ignoran."""
    out = []
    for linea in log.splitlines():
        m = _LINEA.match(linea)
        if not m:
            continue
        try:
            fecha = dt.datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        out.append((fecha, m[2], m[3]))
    return out


def clasificar(motivo: str, causa_fallo: Optional[str] = None) -> str:
    for patron, causa in _ESPECIFICOS:
        if patron.search(motivo):
            return causa
    if causa_fallo in _ESTRUCTURADAS:
        return _ESTRUCTURADAS[causa_fallo]
    return next((causa for patron, causa in _GENERICOS if patron.search(motivo)), "otros")


def resumir(registros: list, bloqueos: list, desde: dt.datetime, hasta: dt.datetime) -> dict:
    """Cifras de [desde, hasta)."""
    regs = sorted((r for r in _validos(registros) if desde <= _fecha(r) < hasta), key=_fecha)
    bloq = sorted(b for b in bloqueos if desde <= b[0] < hasta)
    libres = [r for r in regs if r.get("resultado") in _FALLOS]
    causas: dict = {}
    veces: dict = {}
    for fecha, clave, motivo in bloq:
        previo = next((r for r in reversed(libres)
                       if r["clave"] == clave and fecha - _VENTANA <= _fecha(r) <= fecha), None)
        if previo is not None:
            libres.remove(previo)
        c = causas.setdefault(clasificar(motivo, previo and previo.get("causa_fallo")),
                              {"n": 0, "claves": set()})
        c["n"] += 1
        c["claves"].add(clave)
        veces[clave] = veces.get(clave, 0) + 1
    # las fases (validación, corrección, refinado...) suman coste pero no cuentan como ejecución
    ejecuciones = [r for r in regs if not r.get("fase") and r.get("resultado") in _EJECUCION]
    tickets: dict = {}
    for r in regs:
        t = tickets.setdefault(r["clave"], {"ejecuciones": 0, "fallidas": 0, "perdido": 0.0})
        if r.get("resultado") in _FALLOS:
            t["fallidas"] += 1
            t["perdido"] += ic._coste(r) or 0.0
    for r in ejecuciones:
        tickets[r["clave"]]["ejecuciones"] += 1
    reintentos = []
    for clave in sorted(set(tickets) | set(veces)):
        t = tickets.get(clave, {"ejecuciones": 0, "fallidas": 0, "perdido": 0.0})
        n = veces.get(clave, 0)
        if t["ejecuciones"] > 1 or n > 1:
            reintentos.append({"clave": clave, "bloqueos": n, **t})
    caras = sorted((r for r in ejecuciones if r.get("talla") in ("M", "L") and ic._coste(r) is not None),
                   key=lambda r: -ic._coste(r))[:TOP]
    return {
        "hay_datos": bool(regs or bloq), "hay_registros": bool(regs),
        "causas": causas, "bloqueos": len(bloq),
        "reintentos": sorted(reintentos, key=lambda t: (-t["perdido"], t["clave"])),
        "perdido": sum(t["perdido"] for t in tickets.values()),
        "caras": [(r["clave"], r["talla"], ic._coste(r)) for r in caras],
        "e2e": ic.avisos_e2e(regs),
    }


def a_markdown(actual: dict, anterior: dict) -> str:
    def seccion(titulo: str, lineas: list, hay: bool) -> list:
        return ["", f"### {titulo}"] + (lineas or ["Ninguno." if hay else "Sin datos."])

    l = ["## Diagnóstico de arquitectura"]
    causas = sorted(actual["causas"].items(), key=lambda c: (-c[1]["n"], c[0]))
    l += seccion("Bloqueos por causa",
                 [f"- {nombre}: {c['n']} ({', '.join(sorted(c['claves']))})" for nombre, c in causas],
                 actual["hay_datos"])
    lineas = [f"- {t['clave']}: {t['ejecuciones']} ejecuciones, {t['fallidas']} fallos, "
              f"{t['bloqueos']} bloqueos, {t['perdido']:.2f} $eq perdidos" for t in actual["reintentos"]]
    l += seccion("Tickets con reintentos", lineas, actual["hay_datos"])
    total = f"{actual['perdido']:.2f} $eq" if actual["hay_registros"] else "sin datos"
    l += ["", f"Coste desperdiciado en ejecuciones fallidas: {total}."]
    l += seccion("Ejecuciones M/L más caras",
                 [f"- {clave} ({talla}): {coste:.2f} $eq" for clave, talla, coste in actual["caras"]],
                 actual["hay_registros"])
    l += seccion("E2E declarados sin ejecutar", [f"- {c}" for c in actual["e2e"]], actual["hay_registros"])
    l += ["", "### Comparación con la semana anterior"]
    if not anterior["hay_datos"]:
        l.append("Sin datos.")
    else:
        for nombre, a, b in (("Bloqueos", actual["bloqueos"], anterior["bloqueos"]),
                             ("Tickets con reintentos", len(actual["reintentos"]), len(anterior["reintentos"]))):
            l.append(f"- {nombre}: {a} ({a - b:+d}; antes {b})")
        a, b = actual["perdido"], anterior["perdido"]
        l.append(f"- Coste desperdiciado: {a:.2f} $eq ({a - b:+.2f}; antes {b:.2f})")
    return "\n".join(l) + "\n"


def anadir_al_sprint(ruta: Path, seccion: str) -> bool:
    """Pone la sección tras el marcador del sprint de ARQ-81 (idempotente)."""
    if not ruta.exists():
        return False
    antes, marcador, _ = ruta.read_text(encoding="utf-8").partition(sprint.MARCADOR_DIAGNOSTICO)
    if not marcador:
        return False
    ruta.write_text(f"{antes}{marcador}\n\n{seccion}", encoding="utf-8")
    return True


def generar(registros: list, log: str, inicio: dt.datetime, logs: Path, sprints: Path) -> Path:
    """Revisa la semana [inicio, inicio + 7 días) frente a la anterior y escribe los documentos."""
    semana = dt.timedelta(days=7)
    bloqueos = parsear_bloqueos(log)
    md = a_markdown(resumir(registros, bloqueos, inicio, inicio + semana),
                    resumir(registros, bloqueos, inicio - semana, inicio))
    ruta = logs / "revision-semanal.md"
    logs.mkdir(parents=True, exist_ok=True)
    ruta.write_text(f"# Revisión semanal desde {inicio:%Y-%m-%d %H:%M}\n\n{md}", encoding="utf-8")
    iso = inicio.isocalendar()
    anadir_al_sprint(sprints / f"{iso[0]}-W{iso[1]:02d}.md", md)
    return ruta


def main(argv: Optional[list] = None, ahora: Optional[dt.datetime] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--logs", type=Path)
    ap.add_argument("--sprints", type=Path)
    a = ap.parse_args(argv)
    d = ic._despachador()
    logs = a.logs or d.LOGS
    # siempre la semana de cuota recién cerrada
    inicio = d.inicio_semana(ahora or dt.datetime.now(), d.cargar_config().reinicio) - dt.timedelta(days=7)
    log = logs / "despachador.log"
    texto = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    ruta = generar(d.leer_consumo(logs / "consumo.jsonl"), texto, inicio.replace(tzinfo=None), logs,
                   a.sprints or ic.AQUI.parent / "notas" / "sprints")
    print(f"Revisión semanal: {ruta}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
