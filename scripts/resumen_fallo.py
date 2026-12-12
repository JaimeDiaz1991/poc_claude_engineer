"""ARQ-153: resumen legible de la salida de un comando de tests que falla (función pura, sin red)."""
from __future__ import annotations

import re

MAX_LINEAS = 40
CONTEXTO = 2
_MARCAS = ("FAIL", "AssertionError", "Error:", "✗", "×")
_RESUMEN = re.compile(r"^\s*(Test Files|Tests)\b.*\bfailed\b")


def _es_util(linea: str) -> bool:
    return any(m in linea for m in _MARCAS) or bool(_RESUMEN.search(linea))


def resumir_salida_tests(salida: str, limite: int = 2000) -> str:
    """Devuelve las líneas útiles del fallo (+2 de contexto), máx. 40 líneas y `limite` caracteres,
    conservando el final. Sin líneas útiles, la cola de la salida. Nunca lanza."""
    try:
        if not salida:
            return ""
        limite = max(int(limite), 0)
        lineas = salida.strip().splitlines()
        elegidas: list[int] = []
        vistas: set[int] = set()
        for i, linea in enumerate(lineas):
            if _es_util(linea):
                for j in range(i, min(i + CONTEXTO + 1, len(lineas))):
                    if j not in vistas:
                        vistas.add(j)
                        elegidas.append(j)
        if not elegidas:
            return salida[-limite:] if limite else ""
        texto = "\n".join(lineas[j] for j in sorted(elegidas)[-MAX_LINEAS:])
        return texto[-limite:] if limite else ""
    except Exception:  # noqa: BLE001 - contrato: nunca lanza
        return (salida or "")[-2000:] if isinstance(salida, str) else ""
