"""Local Codex app-server budget guard; no character-based token estimates."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import json
import logging
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
from typing import Any, Iterable, Mapping

log = logging.getLogger(__name__)

# ARQ-306: único sitio con el rango de versiones de la CLI probadas (ambos extremos incluidos)
VERSIONES_PROBADAS = ((0, 177, 4), (0, 179, 0))
VERSION_DESCONOCIDA = "desconocida"
_versiones_avisadas: set[str] = set()

CAP = Decimal("0.30")
# ARQ-288: con 20k tokens Codex compactaba sin parar y agotaba el turno sin tocar un fichero
CONTEXT_WINDOW = 128_000
# Tope y precios de referencia (GPT-6 Luna): el despachador presupuesta en esta escala y el adaptador la
# convierte a dólares del modelo real con `tope_usd / CAP` (config/tarifas.json, ARQ-303)
RESPONSE_RESERVE = Decimal(CONTEXT_WINDOW) * Decimal("0.50") / 1_000_000  # toda la ventana a precio de salida
IN_FLIGHT_RESERVE = RESPONSE_RESERVE * 2
STOP_AT = CAP - IN_FLIGHT_RESERVE
COUNTERS = ("inputTokens", "cachedInputTokens", "cacheWriteInputTokens",
            "outputTokens", "reasoningOutputTokens", "totalTokens")
REQUIRED_COUNTERS = set(COUNTERS) - {"cacheWriteInputTokens"}
KNOWN_NON_ACCOUNTING_EVENTS = {
    "turn/started", "turn/diff/updated", "turn/plan/updated",
    "turn/moderationMetadata", "item/started", "item/completed",
    "item/agentMessage/delta", "item/plan/delta",
    "item/commandExecution/outputDelta", "item/commandExecution/terminalInteraction",
    "item/fileChange/outputDelta", "item/fileChange/patchUpdated",
    "item/mcpToolCall/progress", "item/reasoning/summaryPartAdded",
    "item/reasoning/summaryTextDelta", "item/reasoning/textDelta",
    "mcpServer/startupStatus/updated",
    "thread/status/changed",
    "thread/readState/changed",
    "thread/settings/updated",
    "warning",
    "account/updated", "account/rateLimits/updated",
    "thread/compacted",  # ARQ-308: aviso de la compactación automática; no trae consumo
    "item/autoApprovalReview/started", "item/autoApprovalReview/completed",
    "remoteControl/status/changed", "skills/changed", "thread/started",
}
ACCOUNTING_EVENTS = {"thread/tokenUsage/updated", "turn/completed", "turn/failed", "error"}


def leer_version_cli(env: Mapping[str, str] | None = None) -> str:
    """`codex --version`: no abre hilo ni turno, así que no gasta cuota."""
    try:
        salida = subprocess.run(["codex", "--version"], capture_output=True, text=True, timeout=10,
                                stdin=subprocess.DEVNULL, env=None if env is None else dict(env))
    except (OSError, ValueError, subprocess.SubprocessError):
        return VERSION_DESCONOCIDA
    version = re.search(r"\b\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?", salida.stdout or "")
    return version.group(0) if salida.returncode == 0 and version else VERSION_DESCONOCIDA


def avisar_version_no_probada(version: str) -> None:
    """Avisa una vez por proceso y versión; nunca detiene la ejecución."""
    minima, maxima = VERSIONES_PROBADAS
    numeros = re.match(r"(\d+)\.(\d+)\.(\d+)$", version)
    if (numeros and minima <= tuple(map(int, numeros.groups())) <= maxima) or version in _versiones_avisadas:
        return
    _versiones_avisadas.add(version)
    log.warning("Codex CLI %s fuera del rango probado (%s a %s); se continúa", version,
                ".".join(map(str, minima)), ".".join(map(str, maxima)))


class GuardError(RuntimeError):
    """Invalid or unverifiable accounting/protocol state: stop closed."""


class UsageLimitError(GuardError):
    """La cuenta agotó su cuota de Codex: no es culpa del ticket."""


class CodexConnectionError(GuardError):
    """El turno terminó por un fallo transitorio de transporte."""


def error_de_turno(error: Any) -> GuardError:
    """Traduce el `error` de un turno; conserva su mensaje para poder diagnosticarlo."""
    datos = error if isinstance(error, dict) else {}
    mensaje = str(datos.get("message") or "")[:300]
    if datos.get("codexErrorInfo") == "usageLimitExceeded":
        return UsageLimitError(mensaje or "usage limit reached")
    informacion = datos.get("codexErrorInfo")
    if isinstance(informacion, dict):
        for clase in ("httpConnectionFailed", "responseStreamConnectionFailed",
                      "responseStreamDisconnected", "responseTooManyFailedAttempts"):
            detalle = informacion.get(clase)
            if isinstance(detalle, dict):
                codigo = detalle.get("httpStatusCode")
                if codigo is None or type(codigo) is int and (codigo == 408 or 500 <= codigo < 600):
                    return CodexConnectionError(mensaje or clase)
    return GuardError("app-server reported turn error" + (f": {mensaje}" if mensaje else ""))


def ignorar_aviso_desconocido(message: Mapping[str, Any], thread_id: str, turn_id: str | None,
                              vistos: set[str]) -> bool:
    """True si es una notificación nueva que se puede saltar; anota su nombre una vez.

    Las peticiones del servidor (con `id`) nunca se saltan, ni los avisos de otro hilo o turno.
    """
    method = message.get("method")
    if "id" in message or not isinstance(method, str) or method in KNOWN_NON_ACCOUNTING_EVENTS | ACCOUNTING_EVENTS:
        return False
    params = message.get("params")
    if isinstance(params, dict):
        for clave, anidado, propio in (("threadId", "thread", thread_id), ("turnId", "turn", turn_id)):
            objeto = params.get(anidado)
            ajenos = (params.get(clave), objeto.get("id") if isinstance(objeto, dict) else None)
            if propio is not None and any(valor not in (None, propio) for valor in ajenos):
                raise GuardError(f"unknown app-server event for unknown thread or turn: {method[:200]}")
    if method not in vistos:
        vistos.add(method)
        log.warning("aviso desconocido del app-server, se ignora: %r", method[:200])
    return True


@dataclass(frozen=True)
class Usage:
    input: int
    cached: int
    cache_write: int
    output: int
    reasoning: int
    total: int

    @classmethod
    def parse(cls, raw: Any) -> "Usage":
        if not isinstance(raw, dict):
            raise GuardError("usage missing or not an object")
        missing = REQUIRED_COUNTERS - raw.keys()
        if missing:
            raise GuardError(f"incomplete usage counters: missing={sorted(missing)}")
        # Un contador nuevo se tolera si es un entero válido y los conocidos siguen cuadrando
        for key in raw.keys() - set(COUNTERS):
            if type(raw[key]) is not int or raw[key] < 0:
                raise GuardError(f"invalid counter {key}")
        values = []
        for key in COUNTERS:
            v = raw.get(key, 0) if key == "cacheWriteInputTokens" else raw[key]
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise GuardError(f"invalid counter {key}")
            values.append(raw.get(key, 0) if key == "cacheWriteInputTokens" else v)
        u = cls(*values)
        if u.cached + u.cache_write > u.input or u.reasoning > u.output:
            raise GuardError("inconsistent token counters")
        if u.total != u.input + u.output:
            raise GuardError("totalTokens does not match input + output")
        return u

    def cost(self, precios: Mapping[str, Decimal]) -> Decimal:
        """Coste en USD con los precios por millón del modelo del turno."""
        uncached = self.input - self.cached - self.cache_write
        return (Decimal(uncached) * precios["input"] +
                Decimal(self.cached) * precios["cached"] +
                Decimal(self.cache_write) * precios["cache_write"] +
                Decimal(self.output) * precios["output"]) / 1_000_000


class BudgetGuard:
    def __init__(self, precios: Mapping[str, Decimal], cap: Decimal = CAP):
        reserva = 2 * Decimal(CONTEXT_WINDOW) * precios["output"] / 1_000_000
        if cap <= reserva:
            raise GuardError("budget cannot cover response reserve")
        self.precios = dict(precios)
        self.cap = cap
        self.stop_at = cap - reserva
        self.latest: Usage | None = None
        self.cost = Decimal(0)
        self.interrupt_sent = False

    def update(self, raw: Any) -> bool:
        usage = Usage.parse(raw)
        if self.latest == usage:  # repeated cumulative snapshot
            return self.interrupt_sent
        if self.latest is not None:
            if any(getattr(usage, f) < getattr(self.latest, f) for f in Usage.__dataclass_fields__):
                raise GuardError("cumulative usage decreased")
            if usage.input < self.latest.input or usage.output < self.latest.output:
                raise GuardError("cumulative usage regressed")
        new_cost = usage.cost(self.precios)
        if new_cost < self.cost:
            raise GuardError("computed cost decreased")
        self.cost = new_cost
        self.latest = usage
        if self.cost >= self.stop_at:
            self.interrupt_sent = True
        if self.cost > self.cap:
            raise GuardError("budget cap exceeded")
        return self.interrupt_sent


# ARQ-308: perfil mínimo de la factoría (claves comprobadas con config/read en codex-cli 0.179.0).
# SEGURIDAD: van por argumentos (una clave desconocida impide arrancar) y se comprueban antes del turno.
FUNCIONES_APAGADAS = (
    "multi_agent",     # subagentes: abren otros hilos y el guardián solo contabiliza el principal
    "multi_agent_v2",  # la implementación nueva de subagentes; `multi_agent` está obsoleta
    "goals",           # objetivos con continuación automática: turnos que nadie ha pedido
)
AJUSTES_SEGUROS = {
    "agents.enabled": False,  # quita la herramienta de subagentes aunque el modelo pida su propia versión
}
WEB_SEARCH_POR_DEFECTO = "disabled"  # la búsqueda sale al exterior aunque el sandbox no tenga red
WEB_SEARCH_CON_ETIQUETA = "cached"   # etiqueta `web`: índice en caché, nunca páginas en vivo
# AHORRO: van en el config.toml del CODEX_HOME temporal (una clave desconocida se ignora) y, si faltan, se avisa.
AJUSTES_AHORRO = {
    # Cada salida se reenvía en todos los pasos siguientes; 6k tokens dejan ver el principio y el final de un test
    "tool_output_token_limit": 6_000,
    # Acota lo que se reenvía en cada paso sin compactar sin parar, como pasaba con 20k (ARQ-288)
    "model_auto_compact_token_limit": 80_000,
}


def codex_command(ajustes: Iterable[str] = (), web_search: str = WEB_SEARCH_POR_DEFECTO) -> list[str]:
    """Only starts the local protocol process; callers decide when to start it."""
    if web_search not in (WEB_SEARCH_POR_DEFECTO, WEB_SEARCH_CON_ETIQUETA):
        raise GuardError(f"modo de web_search no admitido: {web_search!r}")
    seguros = {**AJUSTES_SEGUROS, "web_search": web_search}
    return ["codex", "app-server", "--listen", "stdio://",
            "-c", f"model_context_window={CONTEXT_WINDOW}", *aislamiento_de_herramientas(), *ajustes,
            *[parte for clave, valor in seguros.items() for parte in ("-c", f"{clave}={json.dumps(valor)}")]]


# ARQ-288: conectores, plugins y servidores MCP corren FUERA del sandbox (Jira, GitHub, escritorio, node)
FUNCIONES_VETADAS = ("apps", "plugins", "remote_plugin", "browser_use", "browser_use_external",
                     "computer_use", "in_app_browser", "skill_mcp_dependency_install")


AJUSTES_HEREDADOS = ("model", "model_reasoning_effort")


def aislamiento_de_herramientas() -> list[str]:
    return [parte for funcion in (*FUNCIONES_VETADAS, *FUNCIONES_APAGADAS) for parte in ("--disable", funcion)]


def ajustes_del_usuario(origen: Path) -> list[str]:
    """Solo el modelo y su esfuerzo; ni reglas, ni MCP, ni avisos de la configuración personal."""
    try:
        import tomllib
    except ImportError:  # Python 3.9 del Mac
        import tomli as tomllib
    try:
        config = tomllib.loads((origen / "config.toml").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise GuardError(f"no puedo leer la configuración de Codex: {exc}") from exc
    return [parte for clave in AJUSTES_HEREDADOS if isinstance(config.get(clave), str)
            for parte in ("-c", f"{clave}={json.dumps(config[clave])}")]


def preparar_codex_home(destino: Path, origen: Path) -> Path:
    """CODEX_HOME limpio con solo la sesión iniciada. Las reglas `allow` personales (git push, gh, cp…) hacen
    que Codex ejecute esos comandos FUERA del sandbox, así que la factoría no las hereda (ARQ-288)."""
    destino.mkdir(mode=0o700, parents=True, exist_ok=True)
    (destino / "config.toml").write_text(
        "".join(f"{clave} = {valor}\n" for clave, valor in AJUSTES_AHORRO.items()), encoding="utf-8")
    credencial = origen / "auth.json"
    if credencial.exists():
        (destino / "auth.json").symlink_to(credencial)  # enlace: si se renueva la sesión, se renueva la del usuario
    return destino


class AppServerProtocol:
    """Small JSON-RPC dispatcher suitable for a line-oriented app-server stream."""
    def __init__(self, guard: BudgetGuard, thread_id: str, turn_id: str):
        self.guard, self.thread_id, self.turn_id = guard, thread_id, turn_id
        self.next_id = 1
        self._interrupt_requested = False
        self.interrupted = False
        self.avisos_desconocidos: set[str] = set()

    def interrupt(self) -> dict[str, Any]:
        if self._interrupt_requested or not all(
            isinstance(value, str) and value.strip() for value in (self.thread_id, self.turn_id)
        ):
            raise GuardError("invalid or duplicate interrupt")
        self._interrupt_requested = True
        request = {"jsonrpc": "2.0", "id": self.next_id, "method": "turn/interrupt",
                   "params": {"threadId": self.thread_id, "turnId": self.turn_id}}
        self.next_id += 1
        return request

    def consume(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            raise GuardError("unknown or malformed app-server event")
        method = message["method"]
        if "id" in message:
            raise GuardError(f"unexpected app-server request: {method}")
        if method == "thread/tokenUsage/updated":
            params = message.get("params")
            if not isinstance(params, dict) or params.get("threadId") != self.thread_id:
                raise GuardError("token usage for unknown thread")
            if "turnId" in params and params["turnId"] != self.turn_id:
                raise GuardError("token usage for unknown turn")
            usage = params.get("tokenUsage")
            if not isinstance(usage, dict):
                raise GuardError("tokenUsage missing")
            raw = usage.get("total")
            should_interrupt = self.guard.update(raw)
            if should_interrupt and not self._interrupt_requested:
                return self.interrupt()
            return None
        if method in {"turn/failed", "error"}:
            params = message.get("params")
            params = params if isinstance(params, dict) else {}
            turno = params.get("turn")
            turn_id = params.get("turnId", turno.get("id") if isinstance(turno, dict) else None)
            thread_id = params.get("threadId")
            if thread_id not in (None, self.thread_id) or turn_id not in (None, self.turn_id):
                raise GuardError("error notification for unknown thread or turn")
            error = params.get("error") or (turno.get("error") if isinstance(turno, dict) else None)
            if method == "error" and params.get("willRetry") is True:
                if thread_id != self.thread_id or turn_id != self.turn_id or not isinstance(error, dict):
                    raise GuardError("retry notification for unknown thread or turn, or malformed error")
                return None
            raise error_de_turno(error)
        if method == "turn/completed":
            params = message.get("params")
            turn = params.get("turn") if isinstance(params, dict) else None
            if (not isinstance(turn, dict) or params.get("threadId") != self.thread_id
                    or turn.get("id") != self.turn_id):
                raise GuardError("completion for unknown thread or turn")
            status = turn.get("status")
            if status == "failed" and turn.get("error"):
                raise error_de_turno(turn["error"])
            if status not in ("completed", "interrupted"):
                raise GuardError("invalid terminal status")
            if self._interrupt_requested and status != "interrupted":
                raise GuardError("interrupt not confirmed")
            self.interrupted = status == "interrupted"
            return None
        if method not in KNOWN_NON_ACCOUNTING_EVENTS:
            ignorar_aviso_desconocido(message, self.thread_id, self.turn_id, self.avisos_desconocidos)
        return None

def read_events(lines: Iterable[str], protocol: AppServerProtocol):
    """Parser de trazas finitas. Para procesos vivos usar AppServerProbe.interrupt_canary."""
    for line in lines:
        try:
            message = json.loads(line)
        except (TypeError, json.JSONDecodeError) as exc:
            raise GuardError("invalid JSON-RPC line") from exc
        request = protocol.consume(message)
        if request is not None:
            yield request
    if protocol._interrupt_requested and not protocol.interrupted:
        raise GuardError("stream ended before interruption was confirmed")


def start_local_app_server(env: Mapping[str, str] | None = None,
                           web_search: str = WEB_SEARCH_POR_DEFECTO,
                           python_bin: Path | None = None) -> subprocess.Popen[str]:
    """Start only the protocol server; it does not create a model turn."""
    entorno = dict(os.environ if env is None else env)
    origen = Path(entorno.get("CODEX_HOME") or Path.home() / ".codex")
    ajustes = ajustes_del_usuario(origen)
    casa = Path(tempfile.mkdtemp(prefix="codex-factoria-"))
    try:
        entorno["CODEX_HOME"] = str(preparar_codex_home(casa / "home", origen))
        if python_bin is not None:
            if not (python_bin / "python3").is_file():
                raise GuardError(f"No hay python3 en el entorno de pruebas {python_bin}")
            shell = casa / "shell"
            shell.mkdir()
            # macOS path_helper puede reordenar el PATH de un shell de login.
            perfil = shell / ".zprofile"
            perfil.write_text(f'export PATH={shlex.quote(str(python_bin))}:"$PATH"\n')
            entorno.update(ZDOTDIR=str(shell), BASH_ENV=str(perfil))
            entorno["PATH"] = str(python_bin) + os.pathsep + entorno.get("PATH", os.defpath)
        # stderr a fichero: una tubería que nadie lee se llena y congela el turno
        errores = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")
        proceso = subprocess.Popen(codex_command(ajustes, web_search), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=errores, text=True, bufsize=1, env=entorno, start_new_session=True)
    except BaseException:
        shutil.rmtree(casa, ignore_errors=True)
        raise
    proceso.stderr = errores
    proceso.codex_casa = casa
    return proceso


def cerrar_grupo(proceso: Any) -> None:
    """Mata lo que quede del grupo del app-server y borra su CODEX_HOME temporal."""
    casa = getattr(proceso, "codex_casa", None)
    if casa is None:  # proceso no lanzado por start_local_app_server
        return
    try:
        os.killpg(proceso.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proceso.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    shutil.rmtree(casa, ignore_errors=True)
