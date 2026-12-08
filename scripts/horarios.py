"""CONV-24: cuándo puede arrancar el despachador (franjas, pausa manual, sesión interactiva)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from config_despachador import DIAS

ZONA = ZoneInfo("Europe/Madrid")


def _minutos(hora: str) -> int:
    h, m = hora.split(":")
    return int(h) * 60 + int(m)


def _casa(franja: dict, momento: dt.datetime) -> bool:
    """Intervalo [desde, hasta). Si cruza medianoche, «dias» es el día en que empieza."""
    dias = {DIAS[x] for x in franja.get("dias", DIAS)}
    desde = _minutos(franja.get("desde", "00:00"))
    hasta = _minutos(franja.get("hasta", "24:00"))
    t, hoy = momento.hour * 60 + momento.minute, momento.weekday()
    if desde < hasta:
        return hoy in dias and desde <= t < hasta
    return (hoy in dias and t >= desde) or ((hoy - 1) % 7 in dias and t < hasta)


def en_franja(ahora: dt.datetime, franjas: dict) -> bool:
    """¿Se puede arrancar en este instante (con zona)? Las prohibidas mandan sobre las permitidas."""
    local = ahora.astimezone(ZONA)
    permitidas = franjas.get("permitidas") or []
    if permitidas and not any(_casa(f, local) for f in permitidas):
        return False
    return not any(_casa(f, local) for f in franjas.get("prohibidas") or [])


def pausa_manual(ruta: Path, ahora: dt.datetime) -> Optional[dt.datetime]:
    """Hasta cuándo dura la pausa manual; None si no hay, ha caducado o el fichero no vale."""
    try:
        hasta = dt.datetime.fromisoformat(ruta.read_text().strip())
        return hasta if ahora < hasta else None  # sin zona: TypeError
    except (OSError, ValueError, TypeError):
        return None


def escribir_pausa(ruta: Path, hasta: dt.datetime) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(hasta.isoformat() + "\n")


def borrar_pausa(ruta: Path) -> None:
    ruta.unlink(missing_ok=True)


def hay_sesion_interactiva(salida_ps: str) -> bool:
    """Busca en «ps -o pid=,tty=,command=» un claude con terminal y sin -p/--print."""
    for linea in salida_ps.splitlines():
        partes = linea.split()
        if len(partes) < 3 or partes[1] in ("?", "??", "-"):
            continue
        orden = partes[2:]
        if Path(orden[0]).name == "node" and len(orden) > 1:
            orden = orden[1:]
        if Path(orden[0]).name == "claude" and not {"-p", "--print"} & set(orden[1:]):
            return True
    return False
