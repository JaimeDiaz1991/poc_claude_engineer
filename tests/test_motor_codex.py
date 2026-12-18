"""Tests offline del adaptador Codex; nunca invocan un turno real."""

import json
from collections import deque

from motor_codex import CodexAppServerAdapter


def usage(*, output=0, input_=100):
    return {"inputTokens": input_, "cachedInputTokens": 0, "cacheWriteInputTokens": 0,
            "outputTokens": output, "reasoningOutputTokens": 0, "totalTokens": input_ + output}


class FakeStdout:
    def __init__(self):
        self.lines = deque()

    def readline(self):
        return self.lines.popleft() if self.lines else ""

    def push(self, message):
        self.lines.append(json.dumps(message) + "\n")


class FakeStdin:
    def __init__(self, process):
        self.process = process
        self.closed = False

    def write(self, line):
        request = json.loads(line)
        self.process.requests.append(request)
        method, request_id = request.get("method"), request.get("id")
        if method == "initialize":
            self.process.stdout.push({"jsonrpc": "2.0", "id": request_id, "result": {}})
        elif method == "config/read":
            self.process.stdout.push({"jsonrpc": "2.0", "id": request_id,
                                      "result": {"config": {"model_context_window": 20_000}}})
        elif method == "thread/start":
            self.process.stdout.push({"jsonrpc": "2.0", "id": request_id,
                                      "result": {"thread": {"id": "thread-1"}}})
        elif method == "turn/start":
            if self.process.mode == "init-events":
                self.process.stdout.push({"jsonrpc": "2.0", "method": "remoteControl/status/changed",
                                          "params": {"status": "disabled"}})
                self.process.stdout.push({"jsonrpc": "2.0", "method": "thread/started",
                                          "params": {"thread": {"id": "thread-1"}}})
                self.process.stdout.push({"jsonrpc": "2.0", "method": "mcpServer/startupStatus/updated",
                                          "params": {"threadId": "thread-1", "name": "fixture", "status": "ready"}})
                self.process.stdout.push({"jsonrpc": "2.0", "method": "thread/status/changed",
                                          "params": {"threadId": "thread-1", "status": {"type": "active"}}})
                self.process.stdout.push({"jsonrpc": "2.0", "method": "account/updated",
                                          "params": {"authMode": "chatgpt", "planType": "fixture"}})
                self.process.stdout.push({"jsonrpc": "2.0", "method": "warning",
                                          "params": {"threadId": "thread-1", "message": "fixture warning"}})
                self.process.stdout.push({"jsonrpc": "2.0", "method": "skills/changed", "params": {}})
            self.process.stdout.push({"jsonrpc": "2.0", "id": request_id,
                                      "result": {"turn": {"id": "turn-1", "status": "inProgress"}}})
            self.process.stdout.push({"jsonrpc": "2.0", "method": "turn/started",
                                      "params": {"threadId": "thread-1",
                                                 "turn": {"id": "turn-1", "status": "inProgress"}}})
            self.process.stdout.push({"jsonrpc": "2.0", "method": "item/agentMessage/delta",
                                      "params": {"threadId": "thread-1", "turnId": "turn-1",
                                                 "itemId": "item-1", "delta": "respuesta"}})
            if self.process.mode != "sin-uso":
                raw = None if self.process.mode == "uso-invalido" else usage(
                    output=560_000 if self.process.mode == "umbral" else 100)
                self.process.stdout.push({"jsonrpc": "2.0", "method": "thread/tokenUsage/updated",
                                          "params": {"threadId": "thread-1", "turnId": "turn-1",
                                                     "tokenUsage": {"last": raw, "total": raw,
                                                                    "modelContextWindow": 20_000}}})
            if self.process.mode != "sin-uso" and self.process.mode not in ("umbral", "uso-invalido"):
                self.process.stdout.push({"jsonrpc": "2.0", "method": "turn/completed",
                                          "params": {"threadId": "thread-1",
                                                     "turn": {"id": "turn-1", "status": "completed"}}})
        elif method == "turn/interrupt":
            self.process.stdout.push({"jsonrpc": "2.0", "id": request_id, "result": {}})
            self.process.stdout.push({"jsonrpc": "2.0", "method": "turn/completed",
                                      "params": {"threadId": "thread-1",
                                                 "turn": {"id": "turn-1", "status": "interrupted"}}})

    def flush(self):
        pass

    def close(self):
        self.closed = True


class FakeProcess:
    def __init__(self, mode="completed"):
        self.mode = mode
        self.stdout = FakeStdout()
        self.stdin = FakeStdin(self)
        self.stderr = object()
        self.requests = []
        self.waited = False
        self.terminated = False

    def wait(self, timeout=None):
        self.waited = True
        return 0

    def terminate(self):
        self.terminated = True


def adapter(tmp_path, mode="completed", *, binary=True):
    procesos = []

    def start():
        proceso = FakeProcess(mode)
        procesos.append(proceso)
        return proceso

    return CodexAppServerAdapter(process_factory=start, binary_exists=lambda: binary,
                                 cwd=tmp_path), procesos


def test_diagnostico_only_handshakes_and_creates_thread_not_turn(tmp_path):
    motor, procesos = adapter(tmp_path)

    diagnostico = motor.diagnosticar()

    assert diagnostico.disponible
    metodos = [r.get("method") for r in procesos[0].requests]
    assert metodos == ["initialize", "initialized", "config/read", "thread/start"]
    assert "turn/start" not in metodos
    assert procesos[0].waited


def test_bounded_turn_returns_normalized_result_with_usage(tmp_path):
    motor, procesos = adapter(tmp_path)

    resultado = motor.ejecutar(roles=("programador",), prompt="haz la tarea",
                               presupuesto_usd=0.30,
                               contexto={"rol": "programador", "cwd": str(tmp_path)})

    assert (resultado.version_contrato, resultado.estado, resultado.salida["result"]) == (1, "ok", "respuesta")
    assert resultado.coste_usd is not None and resultado.coste_usd < 0.30
    assert resultado.uso["contadores"]["output"] == 100
    assert [r["method"] for r in procesos[0].requests] == [
        "initialize", "initialized", "config/read", "thread/start", "turn/start"]
    assert procesos[0].waited


def test_delayed_app_server_initialization_events_do_not_mask_turn_usage(tmp_path):
    motor, procesos = adapter(tmp_path, "init-events")

    resultado = motor.ejecutar(roles=("programador",), prompt="haz la tarea",
                               presupuesto_usd=0.30,
                               contexto={"rol": "programador", "cwd": str(tmp_path)})

    assert resultado.estado == "ok"
    assert resultado.uso["contadores"]["input"] == 100
    assert procesos[0].waited


def test_threshold_requests_interrupt_and_waits_for_ack_and_terminal(tmp_path):
    motor, procesos = adapter(tmp_path, "umbral")

    resultado = motor.ejecutar(roles=("programador",), prompt="trabaja",
                               presupuesto_usd=0.30,
                               contexto={"rol": "programador", "cwd": str(tmp_path)})

    methods = [r["method"] for r in procesos[0].requests]
    assert methods == ["initialize", "initialized", "config/read", "thread/start",
                       "turn/start", "turn/interrupt"]
    assert resultado.estado == "error"
    assert 0.28 <= resultado.coste_usd <= 0.30
    assert "interrumpido" in resultado.error


def test_missing_or_invalid_usage_fails_closed(tmp_path):
    for mode in ("sin-uso", "uso-invalido"):
        motor, procesos = adapter(tmp_path, mode)
        resultado = motor.ejecutar(roles=("programador",), prompt="trabaja",
                                   presupuesto_usd=0.30,
                                   contexto={"rol": "programador", "cwd": str(tmp_path)})
        assert resultado.estado == "error"
        assert resultado.coste_usd is None
        assert procesos[0].waited


def test_unknown_or_oversized_budget_never_starts_process(tmp_path):
    motor, procesos = adapter(tmp_path)
    for budget in (None, float("inf"), 0.31):
        resultado = motor.ejecutar(roles=("programador",), prompt="trabaja",
                                   presupuesto_usd=budget,
                                   contexto={"rol": "programador", "cwd": str(tmp_path)})
        assert resultado.estado == "error"
    assert not procesos


def test_missing_cli_fails_diagnostic_and_execution_without_spawning(tmp_path):
    motor, procesos = adapter(tmp_path, binary=False)

    assert not motor.diagnosticar().disponible
    resultado = motor.ejecutar(roles=("programador",), prompt="trabaja",
                               presupuesto_usd=0.30,
                               contexto={"rol": "programador", "cwd": str(tmp_path)})
    assert resultado.estado == "error"
    assert not procesos
