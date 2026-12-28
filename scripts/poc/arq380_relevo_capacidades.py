"""PoC aislada de selección por capacidades para ejecución E2E.

No invoca motores ni modifica el despachador. Las capacidades siguen el contrato
conceptual de ARQ-215: requisito, estado conocido y disponibilidad de cuota.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Caso:
    id: str
    fallo: str
    capacidad: str
    cuota: str
    otro_motor: str = "no"
    recuperado: bool = False
    manual: bool = False
    veto: bool = False
    pr_fusionada: bool = False


CASOS = (
    Caso("A", "bind_denegado", "no", "si", "si"),
    Caso("B", "ok", "si", "si"),
    Caso("C", "funcional", "si", "si", "si"),
    Caso("D", "desconocido", "desconocida", "desconocida", "si"),
    Caso("E", "bind_denegado", "no", "no"),
    Caso("F", "pendiente", "si", "si", recuperado=True),
)


def clasificar(caso: Caso) -> dict[str, str | int]:
    """Clasifica sin ejecución, gasto ni cambio de motor implícito."""
    if caso.pr_fusionada:
        return {"estado": "terminado", "motor": "ninguno", "reintentos": 0,
                "motivo": "PR ya fusionada; no relanzar"}
    if caso.recuperado:
        return {"estado": "recuperar", "motor": "actual", "reintentos": 0,
                "motivo": "conservar rama, worktree y checkpoint"}
    if caso.manual:
        return {"estado": "manual", "motor": "actual", "reintentos": 0,
                "motivo": "modo manual conserva la política"}
    if caso.veto:
        return {"estado": "vetado", "motor": "ninguno", "reintentos": 0,
                "motivo": "veto simulado; no invocar motor"}
    if caso.fallo == "funcional":
        return {"estado": "bloqueado", "motor": "actual", "reintentos": 0,
                "motivo": "fallo funcional real; mantener validación bloqueada"}
    if caso.capacidad == "desconocida" or caso.cuota == "desconocida":
        return {"estado": "espera", "motor": "ninguno", "reintentos": 0,
                "motivo": "capacidad o cuota desconocida; no invocar motor"}
    if caso.fallo == "bind_denegado":
        if caso.otro_motor == "si" and caso.cuota == "si":
            return {"estado": "relevo_propuesto", "motor": "apto_disponible", "reintentos": 0,
                    "motivo": "limitación confirmada del motor; relevo antes de ejecutar"}
        return {"estado": "pendiente", "motor": "ninguno", "reintentos": 0,
                "motivo": "ningún motor apto con cuota disponible"}
    return {"estado": "listo", "motor": "actual", "reintentos": 0,
            "motivo": "capacidad confirmada; ejecutar la prueba"}


def baseline(caso: Caso) -> int:
    """Reintentos de código consumidos por la política simulada actual."""
    return 1 if caso.fallo in {"bind_denegado", "funcional"} else 0

