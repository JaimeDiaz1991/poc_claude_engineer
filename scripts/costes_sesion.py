#!/usr/bin/env python3
"""Coste de los tickets trabajados en sesión interactiva, desde las transcripciones (ARQ-146).

  python3 scripts/costes_sesion.py --ticket ARQ-1             # escribe en Jira (se puede repetir)
  python3 scripts/costes_sesion.py --ticket ARQ-1 --simular   # solo lee
  python3 scripts/costes_sesion.py --recuperar [--aplicar]    # tickets cerrados vacíos (simula sin --aplicar)

Cada turno del asistente se asigna al ticket que estaba «En curso» o «En revisión» en ese momento;
si había varios, se reparte a partes iguales. Los importes son estimaciones. De las transcripciones
solo se leen identificadores, fechas, modelos y contadores: nunca el contenido de los mensajes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_proyecto  # noqa: E402
import costes  # noqa: E402
from gasto import repartir_micro  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
# USD por millón de tokens: entrada, salida, lectura de caché, escritura 5 min y 1 h
PRECIOS = {"sonnet": (2, 10, 0.1, 2.5, 4), "opus": (4, 20, 0.2, 5, 8),
           "haiku": (0.1, 0.5, 0.01, 0.125, 0.2)}
ABRE, SIGUE = ("en curso", "in progress"), ("en revisión", "in review")
LOG_DE_EJECUCION = re.compile(r"^([A-Z][A-Z0-9]*-\d+)-(?:v\d+-|validacion-)?(\d{8}-\d{6})\.log$")


def _fecha(texto) -> Optional[dt.datetime]:
    """Fecha ISO de las transcripciones («Z») o de Jira («+0100»), siempre con zona."""
    try:
        texto = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", str(texto).replace("Z", "+00:00"))
        fecha = dt.datetime.fromisoformat(texto)
    except ValueError:
        return None
    return fecha if fecha.tzinfo else None


# --- Transcripciones -----------------------------------------------------------------------
def carpetas_proyecto(base: Path, raiz_repo: Path) -> list[Path]:
    """Carpetas de transcripciones del repo y de sus worktrees (vecinos, visibles u ocultos)."""
    def codificar(ruta) -> str:
        return re.sub(r"[^A-Za-z0-9]", "-", str(ruta))

    carpetas = set(base.glob(codificar(raiz_repo) + "*"))  # incluye <repo>-worktrees
    # En la carpeta oculta conviven worktrees de varios repos: <repo>-<hash>/local/CLAVE-N
    oculta = f"{codificar(raiz_repo.parent)}--agentes-lab-worktrees"
    propia = re.compile(rf"{re.escape(oculta)}.*?-{re.escape(codificar(raiz_repo.name))}-[0-9a-f]{{6,}}(-|$)")
    carpetas.update(c for c in base.glob(oculta + "*") if propia.match(c.name))
    return sorted(c for c in carpetas if c.is_dir())


def _lineas(ruta: Path):
    with ruta.open(errors="replace") as fichero:
        for linea in fichero:
            try:
                dato = json.loads(linea)
            except ValueError:
                continue
            if isinstance(dato, dict):
                yield dato


def _turno(dato: dict) -> Optional[dict]:
    mensaje = dato.get("message")
    if dato.get("type") != "assistant" or not isinstance(mensaje, dict):
        return None
    uso, fecha = mensaje.get("usage"), _fecha(dato.get("timestamp"))
    if not mensaje.get("id") or not isinstance(uso, dict) or fecha is None:
        return None

    def n(origen, clave):
        valor = origen.get(clave)
        return valor if isinstance(valor, int) and valor > 0 else 0

    creacion = uso.get("cache_creation") if isinstance(uso.get("cache_creation"), dict) else {}
    tokens = {"entrada": n(uso, "input_tokens"), "salida": n(uso, "output_tokens"),
              "cache_lectura": n(uso, "cache_read_input_tokens"),
              "cache_creacion": n(uso, "cache_creation_input_tokens")}
    if not any(tokens.values()):
        return None
    return {"id": mensaje["id"], "fecha": fecha, "modelo": str(mensaje.get("model") or ""),
            "tokens": tokens, "una_hora": min(n(creacion, "ephemeral_1h_input_tokens"), tokens["cache_creacion"])}


def leer_sesiones(carpetas: list[Path]) -> dict[str, dict]:
    """{sessionId: {turnos, cost_states, corte, sdk}}, sin turnos repetidos entre ficheros."""
    sesiones: dict[str, dict] = {}
    vistos: dict[str, tuple[str, dict]] = {}
    for carpeta in carpetas:
        for principal in sorted(carpeta.glob("*.jsonl")):
            sid = principal.stem
            s = sesiones.setdefault(sid, {"turnos": [], "cost_states": [], "corte": None, "sdk": False})
            ficheros = [principal, *sorted((carpeta / sid / "subagents").glob("*.jsonl"))]
            for ruta in ficheros:
                ultima = None
                for dato in _lineas(ruta):
                    s["sdk"] = s["sdk"] or dato.get("entrypoint") == "sdk-cli"
                    fecha = _fecha(dato.get("timestamp"))
                    if fecha and (ultima is None or fecha > ultima):
                        ultima = fecha
                    if dato.get("type") == "cost-state" and ruta == principal:
                        total = costes._numero(dato.get("totalCostUSD"))
                        if total is not None:
                            s["cost_states"].append(total)
                            s["corte"] = ultima  # lo posterior no está incluido en el total
                    turno = _turno(dato)
                    if turno:
                        anterior = vistos.get(turno["id"])
                        if anterior is None:
                            vistos[turno["id"]] = (sid, turno)
                        elif turno["tokens"]["salida"] >= anterior[1]["tokens"]["salida"]:
                            anterior[1].update(turno, fecha=anterior[1]["fecha"])
    for sid, turno in vistos.values():
        sesiones[sid]["turnos"].append(turno)
    return sesiones


# --- Changelog -----------------------------------------------------------------------------
def tramos_en_curso(cambios: list[tuple]) -> list[tuple]:
    """[(inicio, fin)] a partir de [(fecha, estado)]; fin None si sigue abierto."""
    tramos, inicio = [], None
    for fecha, estado in sorted(cambios, key=lambda c: c[0]):
        estado = estado.lower()
        if estado in ABRE:
            inicio = inicio or fecha
        elif estado not in SIGUE and inicio:
            tramos.append((inicio, fecha))
            inicio = None
    if inicio:
        tramos.append((inicio, None))
    return tramos


def _dentro(fecha, tramos) -> bool:
    return any(a <= fecha and (b is None or fecha < b) for a, b in tramos)


# --- Reparto -------------------------------------------------------------------------------
def total_sesion(cost_states: list[float]) -> float:
    """Los totales son acumulados; si bajan (contador reiniciado), se suman los máximos."""
    total = anterior = 0.0
    for valor in cost_states:
        if valor < anterior:
            total += anterior
        anterior = valor
    return total + anterior


def _precio_usd(turno: dict) -> float:
    familia = next((f for f in PRECIOS if f in turno["modelo"]), "sonnet")
    entrada, salida, lectura, corta, larga = PRECIOS[familia]
    t, una_hora = turno["tokens"], turno["una_hora"]
    return (t["entrada"] * entrada + t["salida"] * salida + t["cache_lectura"] * lectura
            + (t["cache_creacion"] - una_hora) * corta + una_hora * larga) / 1e6


def repartir(sesiones: dict, tramos: dict[str, list], excluidas: dict[str, list] = {},
             log: Callable = print) -> tuple[dict, int, int]:
    """(ejecuciones por clave, micro-USD no asignados, micro-USD totales).
    `excluidas` son las ventanas del despachador, que ya tienen su coste exacto."""
    asignado: dict[str, dict] = {}
    sin_asignar = total_micro = 0
    desconocidos = set()
    for sid, s in sorted(sesiones.items()):
        turnos = sorted(s["turnos"], key=lambda t: t["fecha"])
        desconocidos.update(t["modelo"] for t in turnos if not any(f in t["modelo"] for f in PRECIOS))
        cubiertos = [t for t in turnos if s["corte"] and t["fecha"] <= s["corte"]]
        micros = {}
        if s["cost_states"]:
            if any(b < a for a, b in zip(s["cost_states"], s["cost_states"][1:])):
                log(f"Aviso: la sesión {sid} tiene varios contadores de coste; se suman.")
            total = round(total_sesion(s["cost_states"]) * 1e6)
            total_micro += total
            if cubiertos:
                micros = repartir_micro(total, {t["id"]: _precio_usd(t) for t in cubiertos})
            else:
                sin_asignar += total
        for t in turnos:
            if t["id"] not in micros:  # sesión sin cerrar o turno posterior al último total
                micros[t["id"]] = round(_precio_usd(t) * 1e6)
                total_micro += micros[t["id"]]
            claves = [k for k, v in sorted(tramos.items())
                      if _dentro(t["fecha"], v) and not _dentro(t["fecha"], excluidas.get(k, []))]
            if not claves:
                sin_asignar += micros[t["id"]]
                continue
            partes = dict.fromkeys(claves, 1)
            usd = repartir_micro(micros[t["id"]], partes)
            tokens = {tipo: repartir_micro(v, partes) for tipo, v in t["tokens"].items()}
            for k in claves:
                e = asignado.setdefault(k, {}).setdefault(sid, {"micro": 0, "tokens": dict.fromkeys(t["tokens"], 0)})
                e["micro"] += usd[k]
                for tipo in t["tokens"]:
                    e["tokens"][tipo] += tokens[tipo][k]
    if desconocidos - {""}:
        log(f"Aviso: modelos sin precio, se estiman como sonnet: {', '.join(sorted(desconocidos - {''}))}")
    ejecuciones = {k: [{"id": f"sesion-{sid}-{k}", "usd": e["micro"] / 1e6, "tokens": e["tokens"],
                        "estado": "estimado"} for sid, e in v.items()] for k, v in asignado.items()}
    return ejecuciones, sin_asignar, total_micro


# --- Despachador ---------------------------------------------------------------------------
def leer_despachador(logs: Path) -> tuple[set, dict]:
    """(session_id lanzados por el despachador, {clave: ventanas de ejecución})."""
    sesiones, ventanas = set(), {}
    for ruta in logs.glob("*.log"):
        m = LOG_DE_EJECUCION.match(ruta.name)
        if not m:
            continue
        sesiones.update(re.findall(r'"session_id"\s*:\s*"([^"]+)"', ruta.read_text(errors="replace")))
        inicio = dt.datetime.strptime(m.group(2), "%Y%m%d-%H%M%S").astimezone()
        fin = dt.datetime.fromtimestamp(ruta.stat().st_mtime).astimezone()
        ventanas.setdefault(m.group(1), []).append((inicio, fin))
    return sesiones, ventanas


# --- Jira ----------------------------------------------------------------------------------
def leer_tickets(api: Callable, proyectos: list[str], desde: dt.datetime) -> dict[str, dict]:
    """{clave: {etiquetas, cerrado, vacio, tramos}} de los tickets tocados desde `desde`."""
    nombres = (costes.CAMPO_COSTE, costes.CAMPO_CUOTA, costes.CAMPO_TOKENS)
    campos = [c["id"] for c in api("GET", "/rest/api/3/field") if c.get("name") in nombres]
    params = {"jql": f'project in ({", ".join(proyectos)}) AND updated >= "{desde:%Y-%m-%d}"',
              "fields": ",".join(["labels", "status", "issuetype", *campos]), "maxResults": 100}
    tickets = {}
    while True:
        pagina = api("GET", "/rest/api/3/search/jql", params=params)
        for issue in pagina.get("issues", []):
            f = issue["fields"]
            if (f.get("issuetype") or {}).get("hierarchyLevel", 0) >= 1:  # épicas fuera
                continue
            tickets[issue["key"]] = {
                "etiquetas": f.get("labels") or [],
                "cerrado": ((f.get("status") or {}).get("statusCategory") or {}).get("key") == "done",
                "vacio": any(f.get(c) is None for c in campos),
                "tramos": _tramos_de(api, issue["key"])}
        if not pagina.get("nextPageToken"):
            return tickets
        params = {**params, "nextPageToken": pagina["nextPageToken"]}


def _tramos_de(api: Callable, clave: str) -> list[tuple]:
    cambios, desde = [], 0
    while True:
        pagina = api("GET", f"/rest/api/3/issue/{clave}/changelog",
                     params={"startAt": desde, "maxResults": 100})
        valores = pagina.get("values", [])
        cambios += [(_fecha(h["created"]), i.get("toString") or "")
                    for h in valores for i in h.get("items", []) if i.get("field") == "status"]
        desde += len(valores)
        if not valores or pagina.get("isLast", desde >= pagina.get("total", 0)):
            return tramos_en_curso(cambios)


def _raiz_principal() -> Path:
    """El checkout principal, aunque se ejecute desde un worktree."""
    try:
        comun = subprocess.run(["git", "-C", str(RAIZ), "rev-parse", "--path-format=absolute",
                                "--git-common-dir"], capture_output=True, text=True, check=True).stdout.strip()
        return Path(comun).parent
    except (OSError, subprocess.CalledProcessError):
        return RAIZ


def main(argv: Optional[list[str]] = None, api: Optional[Callable] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    modo = parser.add_mutually_exclusive_group(required=True)
    modo.add_argument("--ticket", action="append", metavar="CLAVE-N", help="repetible")
    modo.add_argument("--recuperar", action="store_true", help="tickets cerrados con campos vacíos")
    escritura = parser.add_mutually_exclusive_group()
    escritura.add_argument("--aplicar", action="store_true",
                           help="escribe en Jira; necesario con --recuperar (--ticket ya escribe)")
    escritura.add_argument("--simular", action="store_true", help="solo lee, no escribe en Jira")
    parser.add_argument("--transcripciones", type=Path, metavar="DIR",
                        default=Path.home() / ".claude" / "projects")
    args = parser.parse_args(argv)
    try:
        factores = costes.factores_desde_env(os.environ)
    except ValueError as e:
        parser.error(str(e))

    raiz = _raiz_principal()
    logs = Path(os.environ.get("DESPACHADOR_LOGS") or raiz / "logs")
    del_despachador, ventanas = leer_despachador(logs)
    todas = leer_sesiones(carpetas_proyecto(args.transcripciones, raiz))
    sesiones = {k: v for k, v in todas.items() if not v["sdk"] and k not in del_despachador and v["turnos"]}
    print(f"{len(sesiones)} sesiones interactivas; {len(todas) - len(sesiones)} excluidas "
          "(claude -p o sin consumo).")
    if not sesiones:
        print("No hay consumo que repartir.")
        return 0

    import despachador  # solo para Jira y las tallas
    if api is None:
        despachador.cargar_token()
        api = despachador.api
    config, aviso = config_proyecto.cargar_con_locales(logs)
    if aviso:
        print(f"Aviso: {aviso}")
    desde = min(t["fecha"] for s in sesiones.values() for t in s["turnos"])
    tickets = leer_tickets(api, list(config.claves), desde - dt.timedelta(days=1))
    ejecuciones, sin_asignar, total = repartir(sesiones, {k: t["tramos"] for k, t in tickets.items()}, ventanas)

    if args.recuperar:
        claves = [k for k in ejecuciones if tickets[k]["cerrado"] and tickets[k]["vacio"]]
    else:
        claves = [k for k in args.ticket if k in ejecuciones]
        for k in args.ticket:
            if k not in ejecuciones:
                print(f"{k}: sin consumo asignado (¿pasó por «En curso»?).")
    for k in sorted(claves):
        usd = sum(e["usd"] for e in ejecuciones[k])
        tokens = sum(sum(e["tokens"].values()) for e in ejecuciones[k])
        print(f"{k}: {usd:.4f} USD-eq, {costes.a_eur(usd, factores):.4f} EUR, {tokens} tokens (estimado)")
    print(f"Total {total / 1e6:.4f} USD: asignado {(total - sin_asignar) / 1e6:.4f}, "
          f"sin ticket {sin_asignar / 1e6:.4f}.")
    if args.simular or (args.recuperar and not args.aplicar):
        consejo = "Usa --aplicar" if args.recuperar else "Quita --simular"
        print(f"Simulación: no se ha escrito nada. {consejo} para escribir en Jira.")
        return 0

    fallidos = [k for k in sorted(claves)
                if costes.registrar(k, api, ejecuciones=ejecuciones[k],
                                    talla=despachador.talla_de(tickets[k]["etiquetas"])) is None]
    if fallidos:
        print(f"Fallaron: {', '.join(fallidos)}. Se puede repetir sin duplicar nada.")
    return 1 if fallidos else 0


if __name__ == "__main__":
    sys.exit(main())
