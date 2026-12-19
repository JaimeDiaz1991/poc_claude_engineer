#!/usr/bin/env python3
"""Base para varios bucles en paralelo, uno por proyecto (ARQ-100).

Cerrojo por proyecto, reparto del presupuesto entre bucles y log separado por bucle.
El despachador sigue usando su cerrojo global; esto es el terreno preparado para sustituirlo.
"""
from __future__ import annotations

import fcntl
import re
from pathlib import Path

_PROYECTO = re.compile(r"[A-Z][A-Z0-9]{1,9}")


def _validar(proyecto: str) -> str:
    if not isinstance(proyecto, str) or not _PROYECTO.fullmatch(proyecto):
        raise ValueError(f"clave de proyecto inválida: {proyecto!r}")
    return proyecto


def ruta_cerrojo(logs: Path, proyecto: str) -> Path:
    return Path(logs) / "cerrojos" / f"{_validar(proyecto)}.lock"


def ruta_log(logs: Path, proyecto: str) -> Path:
    """Log propio de cada bucle, para que dos bucles no mezclen líneas."""
    return Path(logs) / "bucles" / f"{_validar(proyecto)}.log"


def tomar_cerrojo(logs: Path, proyecto: str):
    """Toma el cerrojo del proyecto sin bloquear. Devuelve el fichero abierto (mantenerlo vivo) o None."""
    ruta = ruta_cerrojo(logs, proyecto)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    f = open(ruta, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


def repartir_presupuesto(total: float, proyectos: list[str]) -> dict[str, float]:
    """Reparto a partes iguales del presupuesto compartido; la suma nunca supera `total`."""
    if total < 0:
        raise ValueError("el presupuesto no puede ser negativo")
    unicos = list(dict.fromkeys(_validar(p) for p in proyectos))
    if not unicos:
        return {}
    parte = int(total * 100 / len(unicos)) / 100  # redondeo hacia abajo al céntimo
    return {p: parte for p in unicos}
