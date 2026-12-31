"""Contratos compartidos y preflight de capacidades para los motores de la factoría.

``MOTORES`` es la lista visible en Oficina; ``MOTORES_DESPACHADOR`` incluye
adaptadores que requieren habilitación explícita y aún no están expuestos allí.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from numbers import Real
from types import MappingProxyType
from typing import Callable, Mapping, Protocol


ROLES_FACTORÍA = ("planificador", "programador", "revisor")


@dataclass(frozen=True)
class DiagnosticoMotor:
    disponible: bool
    detalle: str = ""
    incompatible_con_ajuste: bool = False


@dataclass(frozen=True)
class ResultadoMotor:
    """Forma neutral para salida y consumo; None significa coste desconocido."""

    version_contrato: int
    estado: str
    coste_usd: float | None
    uso: Mapping[str, object] | None
    salida: Mapping[str, object]
    error: str | None = None
    metadatos: Mapping[str, object] | None = None


class AdaptadorMotor(Protocol):
    """Interfaz que implementan los futuros adaptadores de ejecución."""

    nombre: str
    contrato: "ContratoMotor"

    def diagnosticar(self) -> DiagnosticoMotor: ...

    def ejecutar(self, *, roles: tuple[str, ...], prompt: str, presupuesto_usd: float | None,
                 contexto: Mapping[str, object]) -> ResultadoMotor: ...


@dataclass(frozen=True)
class AdaptadorCallable:
    """Puente para un ejecutor existente, con diagnóstico y resultado del contrato común."""

    nombre: str
    diagnostico_fn: Callable[[], DiagnosticoMotor]
    ejecutar_fn: Callable[[Mapping[str, object]], tuple[Mapping[str, object], Mapping[str, object]]]
    contrato: "ContratoMotor"

    def diagnosticar(self) -> DiagnosticoMotor:
        return self.diagnostico_fn()

    def ejecutar(self, *, roles: tuple[str, ...], prompt: str, presupuesto_usd: float | None,
                 contexto: Mapping[str, object]) -> ResultadoMotor:
        respuesta, metadatos = self.ejecutar_fn(contexto)
        uso = {"roles": roles, "presupuesto_usd": presupuesto_usd,
               "turnos": respuesta.get("num_turns"), "modelos": respuesta.get("modelUsage"),
               "subagentes": (respuesta.get("subagent_stats") or {}).get("by_type")}
        return normalizar_resultado(respuesta, uso, metadatos)


@dataclass(frozen=True)
class ContratoMotor:
    version: int
    nombre: str
    roles: tuple[str, ...]
    tallas: tuple[str, ...] | None  # None: sin filtro de talla (comportamiento legacy de Claude)
    coste: str  # "presupuesto", "cero-local" o "desconocido"
    adaptador: str | None
    prioridades_excluidas: tuple[str, ...] = ()


class ErrorPreflightMotor(ValueError):
    pass


class ErrorPreflightCandidato(ErrorPreflightMotor):
    """Rechazo acotado a la talla, fase o ajuste solicitado."""


CONTRATOS: Mapping[str, ContratoMotor] = MappingProxyType({
    "claude": ContratoMotor(1, "claude", ROLES_FACTORÍA, None, "presupuesto", "legacy-claude"),
    "opencode": ContratoMotor(1, "opencode", ROLES_FACTORÍA, ("XS", "S"), "cero-local", "legacy-opencode", ("highest",)),
    "codex": ContratoMotor(1, "codex", ROLES_FACTORÍA, None, "presupuesto", "codex-app-server"),
})
MOTORES = ("claude", "opencode", "codex")
MOTORES_DESPACHADOR = tuple(CONTRATOS)


def preflight(nombre: str, *, roles=ROLES_FACTORÍA, talla: str | None = None,
              presupuesto_usd: float | None = None,
              diagnostico: DiagnosticoMotor | None = None) -> ContratoMotor:
    """Valida capacidades, disponibilidad y que el gasto esté acotado antes del claim."""
    contrato = CONTRATOS.get(nombre)
    if contrato is None:
        raise ErrorPreflightMotor(f"Motor no registrado: {nombre!r}")
    faltan = sorted(set(roles) - set(contrato.roles))
    if faltan:
        raise ErrorPreflightMotor(f"{nombre} no admite los roles: {', '.join(faltan)}")
    if talla is not None and contrato.tallas is not None and talla.upper() not in contrato.tallas:
        raise ErrorPreflightCandidato(f"{nombre} no admite la talla {talla}")
    if diagnostico is not None and not diagnostico.disponible:
        error = ErrorPreflightCandidato if diagnostico.incompatible_con_ajuste else ErrorPreflightMotor
        raise error(diagnostico.detalle or f"{nombre} no está disponible")
    if contrato.coste == "desconocido":
        raise ErrorPreflightMotor(f"{nombre} tiene coste desconocido y no satisface un límite de gasto")
    if presupuesto_usd is not None and (not isfinite(presupuesto_usd) or presupuesto_usd < 0):
        raise ErrorPreflightMotor("El presupuesto del motor debe ser finito y no negativo")
    return contrato


def normalizar_resultado(respuesta: Mapping[str, object], uso: Mapping[str, object] | None = None,
                         metadatos: Mapping[str, object] | None = None) -> ResultadoMotor:
    """Normaliza el sobre legado de Claude/OpenCode sin convertir un coste ausente en cero."""
    valor = respuesta.get("total_cost_usd")
    coste = float(valor) if isinstance(valor, Real) and not isinstance(valor, bool) \
        and isfinite(float(valor)) and float(valor) >= 0 else None
    error = respuesta.get("api_error") or respuesta.get("error")
    return ResultadoMotor(1, "error" if error else "ok", coste, uso, dict(respuesta),
                          str(error) if error else None, metadatos)
