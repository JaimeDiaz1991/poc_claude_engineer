"""Adaptador Codex app-server con presupuesto incremental y sandbox por turno.

ARQ-219: solo se ejecuta tras selección explícita y preflight de CLI/app-server.
El coste desconocido, la salida inválida o el sandbox no aplicado fallan cerrado.
"""

from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal, InvalidOperation
import json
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


def codex_child_environment(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Keep Codex login/path settings but never inherit dispatcher credentials."""
    origen = os.environ if env is None else env
    prohibidas = {
        "GH_TOKEN", "GITHUB_TOKEN", "DESPACHADOR_GH_TOKEN", "JIRA_API_TOKEN", "JIRA_LOGIN",
        "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
        "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "SSH_AUTH_SOCK", "GIT_ASKPASS", "SSH_ASKPASS",
    }
    return {
        k: v for k, v in origen.items()
        if k not in prohibidas and not k.endswith(("_TOKEN", "_SECRET", "_API_KEY"))
        and not k.startswith(("GH_", "GITHUB_", "JIRA_", "CLOUDFLARE_", "AWS_"))
    }


def sandbox_policy_for(cwd: str | os.PathLike[str]) -> dict[str, object]:
    """Build the only supported Codex write policy: this ticket worktree, offline."""
    ruta = str(Path(cwd).resolve())
    if not Path(ruta).is_dir():
        raise ValueError(f"El directorio de trabajo de Codex no existe: {ruta}")
    return {"type": "workspaceWrite", "writableRoots": [ruta], "networkAccess": False,
            "excludeTmpdirEnvVar": True, "excludeSlashTmp": True}


def output_schema_for(fase: str) -> dict[str, object]:
    """Strict structured outputs consumed by each dispatcher path."""
    if fase == "refinado":
        props = {"resultado": {"type": "string", "enum": ["ok"]}, "spec": {"type": "string"},
                 "escenarios": {"type": "array", "items": {
                     "type": "object", "properties": {campo: {"type": "string"}
                                                           for campo in ("nombre", "dado", "cuando", "entonces")},
                     "required": ["nombre", "dado", "cuando", "entonces"], "additionalProperties": False,
                 }}}
        required = list(props)
    elif fase == "correccion":
        props = {"resultado": {"type": "string", "enum": ["ok", "bloqueado", "rechazado"]},
                 "resumen": {"type": "string"}, "motivo": {"type": "string"},
                 "rechazados": {"type": "array", "items": {
                     "type": "object", "properties": {"hallazgo": {"type": "string"},
                                                          "motivo": {"type": "string"}},
                     "required": ["hallazgo", "motivo"], "additionalProperties": False,
                 }}}
        required = list(props)
    else:
        props = {"resultado": {"type": "string", "enum": ["ok"]}, "plan": {"type": "string"},
                 "resumen": {"type": "string"}, "veredicto": {"type": "string", "enum": ["APROBADO"]},
                 "hallazgos": {"type": "string"}, "skills": {"type": "array", "items": {"type": "string"}}}
        required = list(props)
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


def validar_y_guardar_salida(output: str, fase: str, resultado: object) -> dict[str, object]:
    try:
        data = json.loads(output)
    except (TypeError, ValueError) as exc:
        raise GuardError("Codex no devolvió JSON válido para el contrato del despachador") from exc
    if not isinstance(data, dict):
        raise GuardError("la salida estructurada de Codex no es un objeto")
    if fase == "completa":
        if (data.get("resultado") != "ok" or data.get("veredicto") != "APROBADO"
                or not isinstance(data.get("plan"), str) or not data["plan"].strip()
                or not isinstance(data.get("resumen"), str)
                or not isinstance(data.get("hallazgos"), str)
                or not isinstance(data.get("skills"), list)
                or any(not isinstance(skill, str) for skill in data["skills"])):
            raise GuardError("Codex devolvió un resultado incompleto o sin aprobación")
    elif fase == "refinado":
        if (data.get("resultado") != "ok" or not isinstance(data.get("spec"), str)
                or not data["spec"].strip() or not isinstance(data.get("escenarios"), list)):
            raise GuardError("Codex no devolvió una spec y escenarios válidos")
    elif fase == "correccion":
        if data.get("resultado") not in ("ok", "bloqueado", "rechazado"):
            raise GuardError("Codex devolvió un resultado de corrección desconocido")
        if (not isinstance(data.get("resumen"), str) or not isinstance(data.get("motivo"), str)
                or not isinstance(data.get("rechazados"), list)
                or any(not isinstance(item, dict) or set(item) != {"hallazgo", "motivo"}
                       or not all(isinstance(item.get(key), str) for key in ("hallazgo", "motivo"))
                       for item in data["rechazados"])):
            raise GuardError("Codex no devolvió un resumen de corrección")
    else:
        raise GuardError(f"fase Codex no admitida: {fase}")
    ruta_resultado = Path(str(resultado))
    temporal = ruta_resultado.with_suffix(ruta_resultado.suffix + ".tmp")
    temporal.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temporal.replace(ruta_resultado)
    return data


def _start_sanitized_app_server() -> Any:
    return start_local_app_server(env=codex_child_environment())


class CodexAppServerAdapter(AdaptadorMotor):
    """Ejecuta un turno de rol, registra su uso y exige acuse de interrupción."""

    nombre = "codex"
    contrato = CONTRATO_CODEX
    PRESUPUESTO_MAXIMO_USD = float(CAP)

    def __init__(self, *, process_factory: Callable[[], Any] | None = None,
                 probe_factory: Callable[[Any], AppServerProbe] = AppServerProbe,
                 binary_exists: Callable[[], bool] | None = None,
                 cwd: str | os.PathLike[str] | None = None):
        self._process_factory = process_factory or _start_sanitized_app_server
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
            policy = sandbox_policy_for(self._cwd)
            probe.connect_and_start_thread(str(self._cwd), sandbox_policy=policy)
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

    @classmethod
    def validar_presupuesto(cls, presupuesto_usd: float | None) -> Decimal:
        """Public preflight hook so the dispatcher can reject oversized tickets before claim."""
        return cls._cap(presupuesto_usd)

    def ejecutar(self, *, roles: tuple[str, ...], prompt: str, presupuesto_usd: float | None,
                 contexto: Mapping[str, object]) -> ResultadoMotor:
        rol = contexto.get("rol")
        if rol not in self.contrato.roles or rol not in roles:
            return ResultadoMotor(1, "error", None, None, {}, f"rol Codex no admitido: {rol!r}")
        try:
            cap = self._cap(presupuesto_usd)
        except GuardError as exc:
            return ResultadoMotor(1, "error", None, None, {}, str(exc))
        try:
            policy = sandbox_policy_for(contexto.get("cwd") or contexto.get("ruta") or self._cwd)
        except (OSError, TypeError, ValueError) as exc:
            return ResultadoMotor(1, "error", None, None, {}, str(exc))
        cwd = Path(policy["writableRoots"][0])
        if not self._binary_exists():
            return ResultadoMotor(1, "error", None, None, {}, "No se encuentra el ejecutable codex")

        guard = BudgetGuard(cap)
        proceso = None
        probe = None
        try:
            proceso = self._process_factory()
            probe = self._probe_factory(proceso)
            thread_id = probe.connect_and_start_thread(str(cwd), sandbox_policy=policy)
            fase = str(contexto.get("fase") or "completa")
            ruta_resultado = contexto.get("resultado")
            if ruta_resultado is None:
                raise GuardError("falta la ruta de resultado normalizado de Codex")
            prompt_codex = (prompt + "\n\nLa factoría validará tu respuesta final como JSON estructurado "
                            "y escribirá el fichero de resultado. No escribas fuera del worktree. "
                            "Incluye todos los campos requeridos por el esquema de salida.")
            salida = probe.execute_bounded_turn(thread_id, prompt_codex, guard,
                                                sandbox_policy=policy, cwd=str(cwd),
                                                output_schema=output_schema_for(fase))
            if not salida["output"].strip():
                raise GuardError("Codex completó el turno sin salida de agente")
            data = validar_y_guardar_salida(salida["output"], fase, ruta_resultado)
            uso = {"rol": rol, "thread_id": thread_id, "turn_id": salida["turn_id"],
                   "contadores": asdict(salida["usage"]), "model_context_window": CONTEXT_WINDOW,
                   "coste_calculado_desde_tokens": True}
            if salida["interrupted"]:
                return ResultadoMotor(1, "error", float(salida["cost_usd"]), uso,
                                      {"result": salida["output"]}, "presupuesto de Codex alcanzado; turno interrumpido",
                                      {"modelo": "codex", "returncode": 1})
            respuesta = {"total_cost_usd": float(salida["cost_usd"]), "api_error": None,
                         "result": json.dumps(data, ensure_ascii=False), "num_turns": 1,
                         "subagent_stats": {"by_type": {}}}
            return ResultadoMotor(1, "ok", float(salida["cost_usd"]), uso, respuesta,
                                  metadatos={"modelo": "codex", "returncode": 0})
        except Exception as exc:
            coste = float(guard.cost) if guard.latest is not None and math.isfinite(float(guard.cost)) else None
            uso = {"rol": rol, "contadores": asdict(guard.latest)} if guard.latest is not None else None
            return ResultadoMotor(1, "error", coste, uso, {}, str(exc),
                                  {"modelo": "codex", "returncode": 1})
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
