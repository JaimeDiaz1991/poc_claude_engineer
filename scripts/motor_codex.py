"""Adaptador aislado para Codex app-server con presupuesto incremental.

ARQ-216: no se registra en ``motores.CONTRATOS`` hasta validar en vivo el coste
y la interrupción. Los tests usan un app-server simulado; esta clase no se
activa automáticamente desde el despachador.
"""

from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal, InvalidOperation
import math
import os
import shutil
from pathlib import Path
from typing import Any, Callable, Mapping

try:  # módulo importado como scripts.motor_codex
    from .motores import AdaptadorMotor, ContratoMotor, DiagnosticoMotor, ResultadoMotor
    from .poc.arq191_codex_guard import (
        BudgetGuard, CAP, CONTEXT_WINDOW, IN_FLIGHT_RESERVE, GuardError, start_local_app_server,
    )
    from .poc.arq191_codex_probe import AppServerProbe
except ImportError:  # scripts/ en sys.path (despachador y pytest)
    from motores import AdaptadorMotor, ContratoMotor, DiagnosticoMotor, ResultadoMotor
    from poc.arq191_codex_guard import (
        BudgetGuard, CAP, CONTEXT_WINDOW, IN_FLIGHT_RESERVE, GuardError, start_local_app_server,
    )
    from poc.arq191_codex_probe import AppServerProbe


CONTRATO_CODEX = ContratoMotor(
    version=1,
    nombre="codex",
    roles=("planificador", "programador", "revisor"),
    tallas=None,
    coste="presupuesto",
    adaptador="codex-app-server",
)


class CodexAppServerAdapter(AdaptadorMotor):
    """Ejecuta un turno de rol, registra su uso y exige acuse de interrupción."""

    nombre = "codex"
    contrato = CONTRATO_CODEX

    def __init__(self, *, process_factory: Callable[[], Any] = start_local_app_server,
                 probe_factory: Callable[[Any], AppServerProbe] = AppServerProbe,
                 binary_exists: Callable[[], bool] | None = None,
                 cwd: str | os.PathLike[str] | None = None):
        self._process_factory = process_factory
        self._probe_factory = probe_factory
        self._binary_exists = binary_exists or (lambda: shutil.which("codex") is not None)
        self._cwd = Path(cwd or Path.cwd()).resolve()

    def diagnosticar(self) -> DiagnosticoMotor:
        """Comprueba CLI, handshake, ventana efectiva y thread/start sin iniciar un turno."""
        if not self._binary_exists():
            return DiagnosticoMotor(False, "No se encuentra el ejecutable codex")
        if not self._cwd.is_dir():
            return DiagnosticoMotor(False, "El directorio de trabajo de Codex no existe")
        proceso = probe = None
        try:
            proceso = self._process_factory()
            probe = self._probe_factory(proceso)
            probe.connect_and_start_thread(str(self._cwd))
            return DiagnosticoMotor(True, f"app-server listo; model_context_window={CONTEXT_WINDOW}")
        except Exception as exc:  # el diagnóstico informa; nunca inicia turn/start
            return DiagnosticoMotor(False, f"Codex app-server no disponible: {exc}")
        finally:
            if probe is not None:
                try:
                    probe.close()
                except Exception:
                    if proceso is not None:
                        try:
                            proceso.terminate()
                        except Exception:
                            pass
            elif proceso is not None:
                try:
                    proceso.terminate()
                    proceso.wait(timeout=2)
                except Exception:
                    pass

    @staticmethod
    def _cap(presupuesto_usd: float | None) -> Decimal:
        if isinstance(presupuesto_usd, bool) or presupuesto_usd is None:
            raise GuardError("Codex necesita un presupuesto finito antes de iniciar el turno")
        try:
            cap = Decimal(str(presupuesto_usd))
        except (InvalidOperation, ValueError) as exc:
            raise GuardError("presupuesto de Codex no válido") from exc
        if not cap.is_finite() or cap <= 0 or cap > CAP:
            raise GuardError(f"el presupuesto de Codex debe estar entre 0 y {CAP} $eq")
        if cap <= IN_FLIGHT_RESERVE:
            raise GuardError("el presupuesto no cubre la reserva de salida en curso")
        return cap

    def ejecutar(self, *, roles: tuple[str, ...], prompt: str, presupuesto_usd: float | None,
                 contexto: Mapping[str, object]) -> ResultadoMotor:
        rol = contexto.get("rol")
        if rol not in self.contrato.roles or rol not in roles:
            return ResultadoMotor(1, "error", None, None, {}, f"rol Codex no admitido: {rol!r}")
        try:
            cap = self._cap(presupuesto_usd)
        except GuardError as exc:
            return ResultadoMotor(1, "error", None, None, {}, str(exc))
        cwd = Path(str(contexto.get("cwd") or self._cwd)).resolve()
        if not cwd.is_dir():
            return ResultadoMotor(1, "error", None, None, {}, f"directorio Codex inexistente: {cwd}")
        if not self._binary_exists():
            return ResultadoMotor(1, "error", None, None, {}, "No se encuentra el ejecutable codex")

        guard = BudgetGuard(cap)
        proceso = None
        probe = None
        try:
            proceso = self._process_factory()
            probe = self._probe_factory(proceso)
            thread_id = probe.connect_and_start_thread(str(cwd))
            salida = probe.execute_bounded_turn(thread_id, prompt, guard)
            if not salida["output"].strip():
                raise GuardError("Codex completó el turno sin salida de agente")
            uso = {"rol": rol, "thread_id": thread_id, "turn_id": salida["turn_id"],
                   "contadores": asdict(salida["usage"]), "model_context_window": CONTEXT_WINDOW,
                   "coste_calculado_desde_tokens": True}
            if salida["interrupted"]:
                return ResultadoMotor(1, "error", float(salida["cost_usd"]), uso,
                                      {"result": salida["output"]}, "presupuesto de Codex alcanzado; turno interrumpido")
            return ResultadoMotor(1, "ok", float(salida["cost_usd"]), uso,
                                  {"result": salida["output"]})
        except Exception as exc:
            coste = float(guard.cost) if guard.latest is not None and math.isfinite(float(guard.cost)) else None
            uso = {"rol": rol, "contadores": asdict(guard.latest)} if guard.latest is not None else None
            return ResultadoMotor(1, "error", coste, uso, {}, str(exc))
        finally:
            if probe is not None:
                try:
                    probe.close()
                except Exception:
                    if proceso is not None:
                        try:
                            proceso.terminate()
                        except Exception:
                            pass
            elif proceso is not None:
                try:
                    proceso.terminate()
                    proceso.wait(timeout=2)
                except Exception:
                    pass
