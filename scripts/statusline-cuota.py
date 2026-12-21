#!/usr/bin/env python3
"""Línea de estado de Claude Code que guarda la cuota real de /usage (ARQ-141).

Claude Code envía por stdin un JSON con `rate_limits.five_hour` y `rate_limits.seven_day`
(`used_percentage`, `resets_at` en segundos Unix). Se guarda en `logs/cuota.json` para la Oficina
con su fecha y el origen «claude-code». Si falta una ventana, no se guarda (nunca se infiere).
Configuración: `"statusLine": {"type": "command", "command": "python3 <ruta>/scripts/statusline-cuota.py"}`
en `~/.claude/settings.json`. Imprime una línea corta y nunca falla (no debe romper la interfaz).
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
REFRESCO = 300  # s: si nada cambia, no se reescribe el fichero antes de este tiempo
DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def texto_reinicio(epoch, ahora: dt.datetime) -> str:
    """«19:00» si es hoy; «vie 11 dic 16:00» si no. Vacío si el dato no es un número."""
    if isinstance(epoch, bool) or not isinstance(epoch, (int, float)):
        return ""
    t = dt.datetime.fromtimestamp(epoch)
    if t.date() == ahora.date():
        return t.strftime("%H:%M")
    return f"{DIAS[t.weekday()]} {t.day} {MESES[t.month - 1]} {t.strftime('%H:%M')}"


def extraer(payload, ahora: dt.datetime) -> dict:
    """Solo las ventanas presentes y con porcentaje válido, en el formato de oficina.guardar_cuota."""
    limites = payload.get("rate_limits") if isinstance(payload, dict) else None
    datos = {}
    for clave, ventana in (("sesion", "five_hour"), ("semana", "seven_day")):
        v = limites.get(ventana) if isinstance(limites, dict) else None
        pct = v.get("used_percentage") if isinstance(v, dict) else None
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 <= pct <= 100:
            continue
        datos[clave] = pct
        datos["reinicio_" + clave] = texto_reinicio(v.get("resets_at"), ahora)
        if isinstance(v.get("resets_at"), (int, float)) and not isinstance(v.get("resets_at"), bool):
            datos["reinicio_" + clave + "_ts"] = v["resets_at"]
    return datos


def linea(datos: dict) -> str:
    partes = [f"{n} {datos[k]:.0f} %" for k, n in (("sesion", "sesión"), ("semana", "semana")) if k in datos]
    return " · ".join(partes)


def guardar(datos: dict, ruta: Path, ahora: dt.datetime) -> bool:
    """Escribe si hay datos y han cambiado (o el fichero tiene más de REFRESCO s)."""
    if not datos:
        return False
    import oficina
    try:
        previo = json.loads(ruta.read_text())
        igual = all(previo.get(k) == (v.strip()[:40] if isinstance(v, str) else int(v) if k.endswith("_ts")
                                      else round(float(v), 1)) for k, v in datos.items()) and previo.get("origen") == "claude-code"
        if igual and time.time() - ruta.stat().st_mtime < REFRESCO:
            return False
    except (OSError, ValueError):
        pass
    oficina.guardar_cuota(datos, ruta, ahora, origen="claude-code")
    try:  # ARQ-249: historial de lecturas para el cuadre semanal
        import cuadre
        cuadre.anotar_lectura("claude", datos.get("semana"), ahora, "claude-code", ruta.parent / "gasto")
    except Exception:  # noqa: BLE001
        pass
    return True


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        ahora = dt.datetime.now()
        datos = extraer(payload, ahora)
        guardar(datos, RAIZ / "logs" / "cuota.json", ahora)
        print(linea(datos))
    except Exception:  # la línea de estado nunca debe romper la sesión
        print("")


if __name__ == "__main__":
    main()
