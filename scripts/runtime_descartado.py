"""ARQ-245: versión del motor descartada por actualizar-runtime.sh (logs/runtime-fallido).

El aviso se deduce de las versiones: deja de existir cuando el runtime usa una igual o posterior.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable, Mapping, Optional

_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def _numero(texto: str) -> Optional[tuple]:
    m = _VERSION.fullmatch(texto.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def leer(logs: Path, env: Optional[Mapping[str, str]] = None) -> Optional[dict]:
    """{descartada, en_uso, salida} de la versión descartada más alta aún sin superar; None si no hay."""
    env = os.environ if env is None else env
    runtime = Path(env.get("DESPACHADOR_RUNTIME") or Path.home() / "agentes-lab-runtime")
    try:
        fallidas = [t.strip() for t in (Path(logs) / "runtime-fallido").read_text().splitlines() if _numero(t)]
    except (OSError, UnicodeError):
        return None
    if not fallidas:
        return None
    try:
        en_uso = (runtime / "VERSION").read_text().strip()
    except (OSError, UnicodeError):
        en_uso = ""
    ultima, actual = max(fallidas, key=_numero), _numero(en_uso)
    if actual and actual >= _numero(ultima):
        return None
    return {"descartada": ultima, "en_uso": f"v{en_uso.lstrip('v')}" if actual else "desconocida",
            "salida": str(Path(logs) / "runtime-verificacion.txt")}


def texto(d: dict) -> str:
    return (f"Versión {d['descartada']} del motor descartada (en uso: {d['en_uso']}). "
            f"Salida de los tests: {d['salida']}")


def avisar_una_vez(logs: Path, avisar: Callable[[str], None], env: Optional[Mapping[str, str]] = None) -> bool:
    """Llama a «avisar» una sola vez por versión descartada (registro en logs/runtime-avisado)."""
    d = leer(logs, env)
    if not d:
        return False
    registro = Path(logs) / "runtime-avisado"
    try:
        if registro.exists() and d["descartada"] in registro.read_text().split():
            return False
        # se anota antes de avisar: si no se puede escribir, mejor callar que repetir en cada pasada
        with registro.open("a") as f:
            f.write(d["descartada"] + "\n")
    except (OSError, UnicodeError):
        return False
    avisar(texto(d))
    return True
