"""Pre-turn Codex app-server protocol probe (never sends turn/start)."""
from __future__ import annotations

import argparse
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
        AppServerProtocol, BudgetGuard, CONTEXT_WINDOW, GuardError, codex_command, start_local_app_server,
    )
except ImportError:  # pragma: no cover - ruta del CLI directo
    from arq191_codex_guard import (
        AppServerProtocol, BudgetGuard, CONTEXT_WINDOW, GuardError, codex_command, start_local_app_server,
    )

RESPONSE_TIMEOUT_SECONDS = 10.0
DEFAULT_REPO_CWD = Path(__file__).resolve().parents[2]


class AppServerProbe:
    def __init__(self, process: Any):
        if process.stdin is None or process.stdout is None or process.stderr is None:
            raise GuardError("app-server stdio pipes unavailable")
        self.process = process
        self.next_id = 1
        self.notifications: list[dict[str, Any]] = []
        self._stdout_buffer = bytearray()
        self.effective_context_window: int | None = None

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
                raise GuardError("app-server stdout closed before response")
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
                raise GuardError("app-server stdout closed before response")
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

    def connect_and_start_thread(self, cwd: str) -> str:
        # This is deliberately the entire protocol scope: no turn/start method.
        self.request("initialize", {"clientInfo": {
            "name": "arq191_guardrail_probe", "title": "ARQ-191 guardrail probe",
            "version": "0.1.0"}})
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
        result = self.request("thread/start", {"cwd": cwd})
        thread = result.get("thread")
        if not isinstance(thread, dict) or not isinstance(thread.get("id"), str) or not thread["id"]:
            raise GuardError("thread/start response has no thread id")
        return thread["id"]

    def interrupt_canary(self, thread_id: str, turn_id: str) -> None:
        """Cancela un turno ya identificado sin esperar al primer dato de consumo."""
        deadline = time.monotonic() + RESPONSE_TIMEOUT_SECONDS
        protocol = AppServerProtocol(BudgetGuard(), thread_id, turn_id)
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

    def close(self) -> None:
        try:
            self.process.stdin.close()
        finally:
            try:
                self.process.wait(timeout=2)
            except (subprocess.TimeoutExpired, TimeoutError):
                self.process.terminate()
                self.process.wait(timeout=2)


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
