"""Codex app-server protocol probe and guarded turn transport."""
from __future__ import annotations

import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time
from typing import Any, Callable

try:  # Funciona como script y como módulo importado desde la raíz del repo.
    from .arq191_codex_guard import (
        AppServerProtocol, BudgetGuard, CONTEXT_WINDOW, GuardError, KNOWN_NON_ACCOUNTING_EVENTS,
        cerrar_grupo, codex_command, ignorar_aviso_desconocido, start_local_app_server,
        AJUSTES_AHORRO, FUNCIONES_APAGADAS, WEB_SEARCH_POR_DEFECTO,
    )
except ImportError:  # pragma: no cover - ruta del CLI directo
    from arq191_codex_guard import (
        AppServerProtocol, BudgetGuard, CONTEXT_WINDOW, GuardError, KNOWN_NON_ACCOUNTING_EVENTS,
        cerrar_grupo, codex_command, ignorar_aviso_desconocido, start_local_app_server,
        AJUSTES_AHORRO, FUNCIONES_APAGADAS, WEB_SEARCH_POR_DEFECTO,
    )

RESPONSE_TIMEOUT_SECONDS = 10.0
GUARDED_TURN_TIMEOUT_SECONDS = 1800.0
DEFAULT_REPO_CWD = Path(__file__).resolve().parents[2]


# El canario de interrupción no contabiliza gasto: precios a cero, nunca los de un modelo concreto
SIN_PRECIOS = dict.fromkeys(("input", "cached", "cache_write", "output"), Decimal(0))


class AppServerProbe:
    def __init__(self, process: Any):
        if process.stdin is None or process.stdout is None or process.stderr is None:
            raise GuardError("app-server stdio pipes unavailable")
        self.process = process
        self.avisos: list[str] = []
        self.next_id = 1
        self.notifications: list[dict[str, Any]] = []
        self._stdout_buffer = bytearray()
        self.effective_context_window: int | None = None
        self.model: str | None = None

    def _stdout_closed_error(self, phase: str) -> GuardError:
        details = []
        poll = getattr(self.process, "poll", None)
        try:
            returncode = poll() if callable(poll) else None
        except OSError:
            returncode = None
        if returncode is not None:
            details.append(f"exit code {returncode}")
            stderr = getattr(self.process, "stderr", None)
            try:
                if stderr is not None and stderr.seekable():
                    stderr.seek(0)
                text = stderr.read() if stderr is not None else ""
            except (OSError, ValueError):
                text = ""
            if isinstance(text, bytes):
                text = text.decode("utf-8", errors="replace")
            if isinstance(text, str) and text.strip():
                details.append(f"stderr: {text.strip()[-2000:]}")
        suffix = f" ({'; '.join(details)})" if details else ""
        return GuardError(f"app-server stdout closed {phase}{suffix}")

    def _readline(self, deadline: float) -> str:
        # Use the file descriptor directly so select's timeout also applies when
        # the child is alive but has stopped responding. Keep read-ahead bytes.
        if not hasattr(self.process.stdout, "fileno"):
            return self.process.stdout.readline()  # fake stream in unit tests
        while b"\n" not in self._stdout_buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select(
                [self.process.stdout], [], [], max(0, remaining)
            )[0]:
                raise GuardError("timed out waiting for app-server response")
            chunk = os.read(self.process.stdout.fileno(), 4096)
            if not chunk:
                raise self._stdout_closed_error("before response")
            self._stdout_buffer.extend(chunk)
        line, _, rest = self._stdout_buffer.partition(b"\n")
        self._stdout_buffer = bytearray(rest)
        try:
            return line.decode("utf-8") + "\n"
        except UnicodeDecodeError as exc:
            raise GuardError("non-UTF-8 data on app-server stdout") from exc

    def _send(self, payload: dict[str, Any]) -> None:
        self.process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
        self.process.stdin.flush()

    def _read_response(self, request_id: int, deadline: float) -> dict[str, Any]:
        while True:
            line = self._readline(deadline)
            if not line:
                raise self._stdout_closed_error("before response")
            try:
                message = json.loads(line)
            except (TypeError, json.JSONDecodeError) as exc:
                raise GuardError("non-JSON data on app-server stdout") from exc
            if not isinstance(message, dict):
                raise GuardError("malformed JSON-RPC message on stdout")
            if "method" in message and "id" not in message:
                # App-server notifications are JSON-RPC messages on stdout.
                self.notifications.append(message)
                continue
            if message.get("id") != request_id:
                raise GuardError("unexpected JSON-RPC response id")
            if "error" in message:
                raise GuardError(f"app-server RPC error: {message['error']}")
            if "result" not in message or not isinstance(message["result"], dict):
                raise GuardError("missing or malformed JSON-RPC result")
            return message["result"]

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        request_id = self.next_id
        self.next_id += 1
        self._send({"jsonrpc": "2.0", "id": request_id,
                    "method": method, "params": params})
        deadline = time.monotonic() + RESPONSE_TIMEOUT_SECONDS
        return self._read_response(request_id, deadline)

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._send(msg)

    def _comprobar_perfil(self, config: dict[str, Any], web_search: str) -> None:
        """ARQ-308: sin las claves de seguridad no hay turno; sin las de ahorro, aviso."""
        features, agents = config.get("features"), config.get("agents")
        efectivos = {f"features.{nombre}": (features.get(nombre) if isinstance(features, dict) else None, False)
                     for nombre in FUNCIONES_APAGADAS}
        efectivos["agents.enabled"] = (agents.get("enabled") if isinstance(agents, dict) else None, False)
        efectivos["web_search"] = (config.get("web_search"), web_search)
        sin_aplicar = [f"{clave}={actual!r} (se pedía {pedido!r})"
                       for clave, (actual, pedido) in efectivos.items()
                       if type(actual) is not type(pedido) or actual != pedido]
        if sin_aplicar:
            raise GuardError("Codex no aplicó el perfil de seguridad: " + "; ".join(sin_aplicar))
        self.avisos = [f"Codex no aplicó {clave}={pedido} (efectivo: {config.get(clave)!r}); se sigue sin ese ahorro"
                       for clave, pedido in AJUSTES_AHORRO.items() if config.get(clave) != pedido]

    def connect_and_start_thread(self, cwd: str, *, sandbox_policy: dict[str, Any] | None = None,
                                 web_search: str = WEB_SEARCH_POR_DEFECTO, model: str | None = None,
                                 antes_del_hilo: Callable[[], None] | None = None) -> str:
        # This is deliberately the entire protocol scope: no turn/start method.
        self.request("initialize", {"clientInfo": {
            "name": "arq191_guardrail_probe", "title": "ARQ-191 guardrail probe",
            "version": "0.1.0"}, "capabilities": {
                "experimentalApi": True, "requestAttestation": False}})
        self.notify("initialized")
        config_result = self.request("config/read", {"cwd": cwd, "includeLayers": False})
        config = config_result.get("config")
        if not isinstance(config, dict):
            raise GuardError("config/read response has no effective config object")
        effective_context = config.get("model_context_window")
        if type(effective_context) is not int or effective_context != CONTEXT_WINDOW:
            raise GuardError(
                f"effective model_context_window is {effective_context!r}; "
                f"expected {CONTEXT_WINDOW}"
            )
        self.effective_context_window = effective_context
        self._comprobar_perfil(config, web_search)
        params: dict[str, Any] = {"cwd": cwd}
        if sandbox_policy is not None:
            roots = sandbox_policy.get("writableRoots")
            if (sandbox_policy.get("type") != "workspaceWrite" or roots != [cwd]
                    or sandbox_policy.get("networkAccess") is not False):
                raise GuardError("Codex sandbox must be workspace-write, restricted to cwd, with network disabled")
            if (sandbox_policy.get("excludeTmpdirEnvVar") is not True
                    or sandbox_policy.get("excludeSlashTmp") is not True):
                raise GuardError("Codex sandbox must exclude temporary-directory write roots")
            params.update({"sandbox": "workspace-write", "runtimeWorkspaceRoots": [cwd],
                           "approvalPolicy": "never"})
        if antes_del_hilo is not None:
            antes_del_hilo()
        if model is not None:  # ARQ-309: gana al de la configuración personal
            params["model"] = model
        result = self.request("thread/start", params)
        thread = result.get("thread")
        if not isinstance(thread, dict) or not isinstance(thread.get("id"), str) or not thread["id"]:
            raise GuardError("thread/start response has no thread id")
        if sandbox_policy is not None:
            effective = result.get("sandbox")
            if (not isinstance(effective, dict) or effective.get("type") != "workspaceWrite"
                    or effective.get("networkAccess") is not False):
                raise GuardError(f"Codex did not apply the requested workspace-write sandbox: {effective!r}")
            if result.get("runtimeWorkspaceRoots") != [cwd]:
                raise GuardError("Codex did not apply the requested runtime workspace root")
        self.model = result.get("model")  # el modelo real del hilo, no el de la configuración
        self.effort = result.get("reasoningEffort")
        return thread["id"]

    def list_models(self) -> dict[str, list[str]]:
        """ARQ-309: {modelo: esfuerzos admitidos} según `model/list`, que no inicia ningún turno."""
        modelos: dict[str, list[str]] = {}
        cursor = None
        for _ in range(20):  # tope de páginas: un cursor repetido no puede colgar el preflight
            pagina = self.request("model/list", {} if cursor is None else {"cursor": cursor})
            datos = pagina.get("data")
            if not isinstance(datos, list):
                raise GuardError("model/list response has no model list")
            for entrada in datos:
                nombre = entrada.get("model") if isinstance(entrada, dict) else None
                if isinstance(nombre, str) and nombre:
                    modelos[nombre] = [e["reasoningEffort"] for e in entrada.get("supportedReasoningEfforts") or []
                                       if isinstance(e, dict) and isinstance(e.get("reasoningEffort"), str)]
            cursor = pagina.get("nextCursor")
            if not cursor:
                return modelos
        raise GuardError("model/list devolvió demasiadas páginas")

    def interrupt_canary(self, thread_id: str, turn_id: str) -> None:
        """Cancela un turno ya identificado sin esperar al primer dato de consumo."""
        deadline = time.monotonic() + RESPONSE_TIMEOUT_SECONDS
        protocol = AppServerProtocol(BudgetGuard(SIN_PRECIOS), thread_id, turn_id)
        protocol.next_id = self.next_id
        request = protocol.interrupt()
        self.next_id = protocol.next_id
        self._send(request)
        acknowledged = False
        while not (acknowledged and protocol.interrupted):
            if time.monotonic() >= deadline:
                raise GuardError("timed out waiting for interruption")
            try:
                message = json.loads(self._readline(deadline))
            except json.JSONDecodeError as exc:
                raise GuardError("missing or malformed interrupt response") from exc
            if time.monotonic() >= deadline:
                raise GuardError("timed out waiting for interruption")
            if isinstance(message, dict) and "id" in message:
                if acknowledged:
                    raise GuardError("duplicate interrupt response")
                if type(message["id"]) is not int or message["id"] != request["id"]:
                    raise GuardError("interrupt response id mismatch")
                if "error" in message:
                    raise GuardError("app-server rejected turn/interrupt")
                if "method" in message:
                    raise GuardError("unexpected server request while interrupting")
                if not isinstance(message.get("result"), dict):
                    raise GuardError("interrupt response result is not an object")
                acknowledged = True
            else:
                protocol.consume(message)

    def execute_bounded_turn(self, thread_id: str, prompt: str, guard: BudgetGuard,
                             timeout: float = GUARDED_TURN_TIMEOUT_SECONDS,
                             sandbox_policy: dict[str, Any] | None = None,
                             cwd: str | None = None,
                             output_schema: dict[str, Any] | None = None,
                             model: str | None = None, effort: str | None = None) -> dict[str, Any]:
        """Stream one turn, account every usage event, and confirm any budget interrupt."""
        if not isinstance(thread_id, str) or not thread_id.strip() or not isinstance(prompt, str) or not prompt:
            raise GuardError("thread id and prompt are required")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise GuardError("turn timeout must be positive")
        request_id = self.next_id
        self.next_id += 1
        params: dict[str, Any] = {"threadId": thread_id,
                                  "input": [{"type": "text", "text": prompt}]}
        if sandbox_policy is not None:
            if (cwd is None or sandbox_policy.get("type") != "workspaceWrite"
                    or sandbox_policy.get("writableRoots") != [cwd]
                    or sandbox_policy.get("networkAccess") is not False):
                raise GuardError("Codex turn sandbox must be restricted to cwd with network disabled")
            params.update({"cwd": cwd, "runtimeWorkspaceRoots": [cwd], "approvalPolicy": "never",
                           "sandboxPolicy": sandbox_policy})
        if output_schema is not None:
            params["outputSchema"] = output_schema
        if model is not None:
            params["model"] = model
        if effort is not None:
            params["effort"] = effort
        self._send({"jsonrpc": "2.0", "id": request_id, "method": "turn/start", "params": params})
        deadline = time.monotonic() + timeout
        turn_id: str | None = None
        protocol: AppServerProtocol | None = None
        start_ack = False
        interrupt_id: int | None = None
        interrupt_ack = False
        terminal_status: str | None = None
        output_by_item: dict[str, list[str]] = {}
        command_executions: list[dict[str, Any]] = []
        last_output_item_id: str | None = None
        last_completed_output: str | None = None
        final_output: str | None = None
        avisos_desconocidos: set[str] = set()

        def bind_turn(candidate: Any) -> None:
            nonlocal turn_id, protocol
            if not isinstance(candidate, str) or not candidate:
                raise GuardError("turn/start omitted the turn id")
            if turn_id is not None and turn_id != candidate:
                raise GuardError("app-server changed the turn id")
            turn_id = candidate
            if protocol is None:
                protocol = AppServerProtocol(guard, thread_id, turn_id)
                protocol.next_id = self.next_id

        while True:
            if time.monotonic() >= deadline:
                raise GuardError("timed out waiting for bounded turn completion")
            line = self._readline(deadline)
            if not line:
                raise self._stdout_closed_error("during turn")
            try:
                message = json.loads(line)
            except (TypeError, json.JSONDecodeError) as exc:
                raise GuardError("non-JSON data during turn") from exc
            if (not isinstance(message, dict)
                    or ("jsonrpc" in message and message["jsonrpc"] != "2.0")):
                raise GuardError("malformed JSON-RPC message during turn")

            if "method" in message:
                if "id" in message:
                    raise GuardError("unexpected app-server request during turn")
                method = message["method"]
                if not isinstance(method, str):
                    raise GuardError("notification method is malformed")
                # ARQ-306: un aviso nuevo no identifica el turno ni cuenta gasto
                if ignorar_aviso_desconocido(message, thread_id, turn_id, avisos_desconocidos):
                    continue
                params = message.get("params")
                if not isinstance(params, dict):
                    raise GuardError("notification parameters missing")
                # App-server can flush initialization notifications after thread/start
                # returns. They carry no turn usage and must not hide a later budget event.
                if method in {"remoteControl/status/changed", "skills/changed",
                              "account/updated", "account/rateLimits/updated",
                              "configWarning"}:
                    continue
                if method == "warning":
                    if (params.get("threadId") not in (None, thread_id)
                            or not isinstance(params.get("message"), str)):
                        raise GuardError("warning for unknown thread or malformed")
                    continue
                if method == "thread/started":
                    thread = params.get("thread")
                    if not isinstance(thread, dict) or thread.get("id") != thread_id:
                        raise GuardError("thread/started for unknown thread")
                    continue
                if method == "mcpServer/startupStatus/updated":
                    if params.get("threadId") not in (None, thread_id):
                        raise GuardError("MCP startup status for unknown thread")
                    continue
                if method == "thread/status/changed":
                    status_thread_id = params.get("threadId")
                    status = params.get("status")
                    if (not isinstance(status_thread_id, str) or not status_thread_id
                            or not isinstance(status, dict)
                            or not isinstance(status.get("type"), str) or not status["type"]):
                        raise GuardError("thread status malformed")
                    if status_thread_id != thread_id:
                        # App-server may emit status for other visible/background threads.
                        # It is UI state only; turn identity and accounting stay scoped below.
                        continue
                    continue
                if method == "thread/readState/changed":
                    state = params.get("readState")
                    first_unread = state.get("firstUnread") if isinstance(state, dict) else None
                    if (params.get("threadId") != thread_id or not isinstance(state, dict)
                            or not isinstance(state.get("revision"), str) or not state["revision"]
                            or (first_unread is not None and not isinstance(first_unread, dict))):
                        raise GuardError("thread read state for unknown thread or malformed")
                    if protocol is None:
                        # Read/unread position is UI state, not turn identity or token usage.
                        continue
                if method == "thread/settings/updated":
                    settings = params.get("threadSettings")
                    if (params.get("threadId") != thread_id or not isinstance(settings, dict)):
                        raise GuardError("thread settings for unknown thread or malformed")
                    if protocol is None:
                        # This notification updates settings for subsequent turns; the
                        # active turn has its own validated sandboxPolicy in turn/start.
                        continue
                if (method in {"item/started", "item/completed"}
                        and params.get("threadId") == thread_id and not params.get("turnId")):
                    continue
                if (protocol is None and params.get("threadId") == thread_id
                        and isinstance(params.get("turnId"), str)):
                    bind_turn(params["turnId"])
                if method in {"turn/started", "turn/completed"}:
                    turn = params.get("turn")
                    if params.get("threadId") != thread_id or not isinstance(turn, dict):
                        raise GuardError("turn notification for unknown thread")
                    bind_turn(turn.get("id"))
                    if method == "turn/completed":
                        terminal_status = turn.get("status")
                elif method == "item/agentMessage/delta":
                    if params.get("threadId") != thread_id:
                        raise GuardError("agent output for unknown thread")
                    bind_turn(params.get("turnId"))
                    item_id = params.get("itemId")
                    delta = params.get("delta")
                    if not isinstance(item_id, str) or not item_id or not isinstance(delta, str):
                        raise GuardError("agent output delta is malformed")
                    output_by_item.setdefault(item_id, []).append(delta)
                    last_output_item_id = item_id
                elif method == "item/completed":
                    item = params.get("item")
                    if isinstance(item, dict) and item.get("type") == "commandExecution":
                        if params.get("threadId") != thread_id:
                            raise GuardError("command execution for unknown thread")
                        bind_turn(params.get("turnId"))
                        command = item.get("command")
                        status = item.get("status")
                        exit_code = item.get("exitCode")
                        output = item.get("aggregatedOutput")
                        if (not isinstance(command, str) or not command.strip()
                                or not isinstance(status, str)
                                or (exit_code is not None and type(exit_code) is not int)
                                or (output is not None and not isinstance(output, str))):
                            raise GuardError("command execution event is malformed")
                        command_executions.append({
                            "command": command,
                            "status": status,
                            "exit_code": exit_code,
                            "output": output or "",
                        })
                    if isinstance(item, dict) and item.get("type") == "agentMessage":
                        if params.get("threadId") != thread_id:
                            raise GuardError("agent output for unknown thread")
                        bind_turn(params.get("turnId"))
                        item_id = item.get("id")
                        text = item.get("text")
                        if not isinstance(item_id, str) or not item_id:
                            raise GuardError("completed agent message omitted its item id")
                        if text is not None and not isinstance(text, str):
                            raise GuardError("completed agent message text is malformed")
                        completed_text = (text if isinstance(text, str)
                                          else "".join(output_by_item.get(item_id, [])))
                        last_completed_output = completed_text
                        if item.get("phase") == "final_answer":
                            final_output = completed_text
                elif method == "thread/tokenUsage/updated":
                    if params.get("threadId") != thread_id:
                        raise GuardError("token usage for unknown thread")
                    bind_turn(params.get("turnId"))
                if protocol is None:
                    # The server may flush known, non-accounting notifications between
                    # turn/start and the first event that identifies the turn. Keep
                    # rejecting usage and output events without an identity.
                    if (method in KNOWN_NON_ACCOUNTING_EVENTS
                            and method != "item/agentMessage/delta"):
                        if params.get("threadId") not in (None, thread_id):
                            raise GuardError(f"{method} for unknown thread")
                        continue
                    raise GuardError(f"app-server event {method!r} arrived before turn identity")
                interrupt = protocol.consume(message)
                if interrupt is not None:
                    interrupt_id = interrupt["id"]
                    self._send(interrupt)
                    self.next_id = protocol.next_id
            elif "id" in message:
                response_id = message.get("id")
                if type(response_id) is not int:
                    raise GuardError("JSON-RPC response id is malformed")
                if response_id == request_id:
                    if "error" in message:
                        raise GuardError("app-server rejected turn/start")
                    result = message.get("result")
                    turn = result.get("turn") if isinstance(result, dict) else None
                    if not isinstance(turn, dict):
                        raise GuardError("turn/start response has no turn")
                    bind_turn(turn.get("id"))
                    start_ack = True
                elif response_id == interrupt_id and interrupt_id is not None:
                    if interrupt_ack:
                        raise GuardError("duplicate interrupt response")
                    if "error" in message or not isinstance(message.get("result"), dict):
                        raise GuardError("app-server did not acknowledge turn/interrupt")
                    interrupt_ack = True
                else:
                    raise GuardError("unexpected JSON-RPC response id during turn")
            else:
                raise GuardError("unrecognized JSON-RPC message during turn")

            if start_ack and terminal_status is not None:
                if terminal_status not in ("completed", "interrupted"):
                    raise GuardError("invalid terminal status")
                if protocol is None or protocol.guard.latest is None:
                    raise GuardError("turn completed without verifiable token usage")
                if protocol._interrupt_requested and not interrupt_ack:
                    continue
                if protocol._interrupt_requested and terminal_status != "interrupted":
                    raise GuardError("turn did not confirm the requested interruption")
                if not protocol._interrupt_requested and terminal_status != "completed":
                    raise GuardError("turn ended without a requested interruption")
                final_text = (final_output if final_output is not None else
                              last_completed_output if last_completed_output is not None else
                              "".join(output_by_item.get(last_output_item_id or "", [])))
                return {"thread_id": thread_id, "turn_id": turn_id, "status": terminal_status,
                        "interrupted": protocol.interrupted, "output": final_text,
                        "usage": protocol.guard.latest, "cost_usd": protocol.guard.cost,
                        "command_executions": command_executions}

    def close(self) -> None:
        try:
            self.process.stdin.close()
        finally:
            try:
                self.process.wait(timeout=2)
            except (subprocess.TimeoutExpired, TimeoutError):
                self.process.terminate()
                self.process.wait(timeout=2)
            finally:
                cerrar_grupo(self.process)


def run_probe(process_factory: Callable[[], Any] = start_local_app_server,
              cwd: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    repo_cwd = os.path.abspath(os.fspath(cwd) if cwd is not None else DEFAULT_REPO_CWD)
    if not os.path.isdir(repo_cwd):
        raise GuardError(f"config/read cwd is not a directory: {repo_cwd}")
    process = process_factory()
    probe = AppServerProbe(process)
    try:
        thread_id = probe.connect_and_start_thread(repo_cwd)
        return {"thread_id": thread_id, "cwd": repo_cwd,
                "context_window_requested": CONTEXT_WINDOW,
                "effective_context_window": probe.effective_context_window,
                "notifications": list(probe.notifications),
                "turn_started": False}
    finally:
        probe.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--real-probe", action="store_true",
                        help="start local app-server and create a thread; does not start a turn")
    args = parser.parse_args()
    if not args.real_probe:
        parser.error("this command only runs with explicit --real-probe; no model turn is started")
    try:
        result = run_probe()
    except Exception as exc:
        print(f"Probe failed closed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
