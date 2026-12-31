"""Lee la cuota de Claude sin sesión interactiva ni coste (ARQ-421).

`claude -p /usage --output-format json` es una orden local de la CLI: no inicia ningún turno de modelo
(`num_turns` 0, `total_cost_usd` 0) y devuelve el % usado y el reinicio de la ventana de 5 h y de la semana.
Se guarda en `logs/cuota.json` con el mismo formato y origen que la línea de estado. Si algo falla o el texto
cambia, no se escribe nada: nunca se infiere un dato.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Callable, Mapping, Optional
from zoneinfo import ZoneInfo

ORDEN = ("claude", "-p", "/usage", "--output-format", "json", "--max-turns", "1")
REFRESCO = dt.timedelta(minutes=5)
VENTANAS = {"session": ("sesion", dt.timedelta(hours=5)), "week (all models)": ("semana", dt.timedelta(days=7))}
MESES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
RE_VENTANA = re.compile(r"^Current (session|week \(all models\)): (\d{1,3}(?:\.\d+)?)% used\b(.*)$", re.M)
RE_REINICIO = re.compile(r"\bresets (?:([A-Z][a-z]{2}) (\d{1,2})(?:, (\d{4}))? at )?"
                         r"(\d{1,2})(?::(\d{2}))?(am|pm) \(([\w/+-]+)\)")


def _reinicio(texto: str, ahora: dt.datetime, duracion: dt.timedelta) -> Optional[int]:
    """Epoch del reinicio; None si no se entiende o no cae dentro de la ventana."""
    m = RE_REINICIO.search(texto)
    if not m:
        return None
    mes, dia, anio, hora, minuto, mitad, zona = m.groups()
    try:
        local = ahora.astimezone(ZoneInfo(zona))
        t = local.replace(hour=int(hora) % 12 + (12 if mitad == "pm" else 0), minute=int(minuto or 0),
                          second=0, microsecond=0)
        if mes:
            t = t.replace(year=int(anio or local.year), month=MESES.index(mes.lower()) + 1, day=int(dia))
            if not anio and t <= local:
                t = t.replace(year=t.year + 1)
        elif t <= local:
            t += dt.timedelta(days=1)
    except (ValueError, OSError, KeyError):  # KeyError: zona horaria desconocida
        return None
    # la CLI redondea la hora: un margen corto por arriba
    return int(t.timestamp()) if local < t <= local + duracion + dt.timedelta(hours=1) else None


def interpretar(salida: str, ahora: dt.datetime) -> dict:
    """{"sesion", "reinicio_sesion_ts", "semana", "reinicio_semana_ts"} con lo que venga; {} si no es /usage."""
    try:
        datos = json.loads(salida)
    except ValueError:
        return {}
    if (not isinstance(datos, dict) or datos.get("is_error") is not False or datos.get("num_turns") != 0
            or not isinstance(datos.get("result"), str)):
        return {}
    res = {}
    for nombre, pct, resto in RE_VENTANA.findall(datos["result"]):
        clave, duracion = VENTANAS[nombre]
        if float(pct) > 100:
            continue
        res[clave] = round(float(pct), 1)
        ts = _reinicio(resto, ahora, duracion)
        if ts is not None:
            res[f"reinicio_{clave}_ts"] = ts
    return res


def leer(ahora: dt.datetime, env: Optional[Mapping[str, str]] = None, ejecutar: Callable = subprocess.run,
         timeout: float = 10) -> dict:
    """Cuota de Claude ahora mismo; {} si no hay CLI, sesión o dato. Nunca lanza."""
    try:
        r = ejecutar(ORDEN, capture_output=True, text=True, errors="replace", timeout=timeout,
                     stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.SubprocessError):
        return {}
    return interpretar(r.stdout, ahora) if r.returncode == 0 else {}


def _leer_json(ruta: Path) -> dict:
    try:
        datos = json.loads(ruta.read_text())
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def reciente(cuota: dict, ahora: dt.datetime) -> bool:
    """¿El dato guardado es de Claude Code, trae la semana y tiene menos de REFRESCO?"""
    if cuota.get("origen") != "claude-code" or "semana" not in cuota or "reinicio_semana_ts" not in cuota:
        return False
    try:
        return dt.timedelta(0) <= ahora - dt.datetime.fromisoformat(cuota["anotado"]) < REFRESCO
    except (KeyError, TypeError, ValueError):
        return False


def refrescar(ruta: Path, ahora: dt.datetime, env: Optional[Mapping[str, str]] = None) -> bool:
    """Actualiza `ruta` si el dato guardado no es reciente. Devuelve si escribió. Nunca lanza."""
    previo = _leer_json(ruta)
    if reciente(previo, ahora):
        return False
    datos = leer(ahora, env)
    if "semana" not in datos:  # una lectura a medias no pisa el dato que haya
        return False
    cuota = dict(datos)
    for clave in ("sesion", "semana"):
        ts = datos.get(f"reinicio_{clave}_ts")
        if clave in datos:  # texto para la Oficina
            cuota[f"reinicio_{clave}"] = f"{dt.datetime.fromtimestamp(ts):%d/%m %H:%M}" if ts else ""
    # ARQ-236: el último reinicio de sesión sobrevive a una lectura sin él
    ultimo = datos.get("reinicio_sesion_ts") or (
        previo.get("reinicio_sesion_ts") if previo.get("origen") == "claude-code" else None
    ) or previo.get("ultimo_reinicio_sesion_ts")
    if ultimo:
        cuota["ultimo_reinicio_sesion_ts"] = ultimo
    cuota.update(anotado=ahora.isoformat(timespec="seconds"), origen="claude-code")
    try:
        tmp = ruta.with_name(f"{ruta.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cuota, ensure_ascii=False))
        tmp.replace(ruta)
    except OSError:
        return False
    try:  # ARQ-249: historial de lecturas para el cuadre semanal
        import cuadre
        cuadre.anotar_lectura("claude", datos.get("semana"), ahora, "claude-code", ruta.parent / "gasto")
    except Exception:  # noqa: BLE001
        pass
    return True
