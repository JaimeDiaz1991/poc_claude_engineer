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
            params = request["params"]
            roots = params.get("runtimeWorkspaceRoots", [])
            network_access = self.process.mode == "unsafe-sandbox"
            self.process.stdout.push({"jsonrpc": "2.0", "id": request_id,
                                      "result": {"thread": {"id": "thread-1"},
                                                 "runtimeWorkspaceRoots": roots,
                                                 "sandbox": {"type": "workspaceWrite",
                                                             "writableRoots": [],
                                                             "networkAccess": network_access,
                                                            }}})
        elif method == "turn/start":
            policy = request["params"].get("sandboxPolicy")
            if policy is not None and (policy.get("type") != "workspaceWrite"
                                       or policy.get("networkAccess") is not False):
                raise AssertionError("unsafe Codex sandbox policy")
            if self.process.mode in ("init-events", "malformed-settings"):
                settings_thread = ("other-thread" if self.process.mode == "malformed-settings"
                                   else "thread-1")
                self.process.stdout.push({"jsonrpc": "2.0", "method": "thread/settings/updated",
                                          "params": {"threadId": settings_thread,
                                                     "threadSettings": {
                                                         "cwd": request["params"].get("cwd"),
                                                         "approvalPolicy": "never",
                                                         "sandboxPolicy": policy,
                                                     }}})
            if self.process.mode in ("init-events", "malformed-read-state",
                                     "malformed-read-state-revision",
                                     "malformed-read-state-position"):
                read_state = {"firstUnread": None, "revision": "fixture-1"}
                if self.process.mode == "malformed-read-state-revision":
                    read_state["revision"] = ""
                if self.process.mode == "malformed-read-state-position":
                    read_state["firstUnread"] = "invalid"
                self.process.stdout.push({"jsonrpc": "2.0", "method": "thread/readState/changed",
                                          "params": {
                                              "threadId": ("other-thread" if self.process.mode == "malformed-read-state"
                                                           else "thread-1"),
                                              "readState": read_state,
                                          }})
            if self.process.mode == "init-events":
                self.process.stdout.push({"jsonrpc": "2.0", "method": "item/plan/delta",
                                          "params": {"delta": "plan de inicialización"}})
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
            commentary = "Voy a ejecutar la tarea y luego devolver el JSON."
            self.process.stdout.push({"jsonrpc": "2.0", "method": "item/agentMessage/delta",
                                      "params": {"threadId": "thread-1", "turnId": "turn-1",
                                                 "itemId": "comment-1", "delta": commentary}})
            self.process.stdout.push({"jsonrpc": "2.0", "method": "item/completed",
                                      "params": {"threadId": "thread-1", "turnId": "turn-1",
                                                 "item": {"id": "comment-1", "type": "agentMessage",
                                                          "phase": "commentary", "text": commentary}}})
            output = ("respuesta no estructurada" if self.process.mode == "salida-invalida" else
                      '{"resultado":"ok","plan":"plan","resumen":"hecho",'
                      '"veredicto":"APROBADO","hallazgos":"","skills":[]}')
            self.process.stdout.push({"jsonrpc": "2.0", "method": "item/agentMessage/delta",
                                      "params": {"threadId": "thread-1", "turnId": "turn-1",
                                                 "itemId": "item-1", "delta": output}})
            self.process.stdout.push({"jsonrpc": "2.0", "method": "item/completed",
                                      "params": {"threadId": "thread-1", "turnId": "turn-1",
                                                 "item": {"id": "item-1", "type": "agentMessage",
                                                          "phase": "final_answer", "text": output}}})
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
                               contexto={"rol": "programador", "cwd": str(tmp_path),
                                         "resultado": tmp_path / "resultado.json"})

    assert (resultado.version_contrato, resultado.estado) == (1, "ok")
    assert json.loads(resultado.salida["result"])["plan"] == "plan"
    assert json.loads((tmp_path / "resultado.json").read_text())["resultado"] == "ok"
    assert resultado.coste_usd is not None and resultado.coste_usd < 0.30
    assert resultado.uso["contadores"]["output"] == 100
    thread_start = procesos[0].requests[3]["params"]
    turn_start = procesos[0].requests[4]["params"]
    assert thread_start["sandbox"] == "workspace-write"
    assert thread_start["runtimeWorkspaceRoots"] == [str(tmp_path.resolve())]
    assert turn_start["sandboxPolicy"] == {
        "type": "workspaceWrite", "writableRoots": [str(tmp_path.resolve())],
        "networkAccess": False, "excludeTmpdirEnvVar": True, "excludeSlashTmp": True,
    }
    assert turn_start["approvalPolicy"] == "never"
    assert [r["method"] for r in procesos[0].requests] == [
        "initialize", "initialized", "config/read", "thread/start", "turn/start"]
    assert procesos[0].waited


def test_delayed_app_server_initialization_events_do_not_mask_turn_usage(tmp_path):
    motor, procesos = adapter(tmp_path, "init-events")

    resultado = motor.ejecutar(roles=("programador",), prompt="haz la tarea",
                               presupuesto_usd=0.30,
                               contexto={"rol": "programador", "cwd": str(tmp_path),
                                         "resultado": tmp_path / "resultado.json"})

    assert resultado.estado == "ok"
    assert resultado.uso["contadores"]["input"] == 100
    assert procesos[0].waited


def test_codex_rejects_thread_settings_for_unknown_thread(tmp_path):
    motor, procesos = adapter(tmp_path, "malformed-settings")

    resultado = motor.ejecutar(roles=("programador",), prompt="trabaja",
                               presupuesto_usd=0.30,
                               contexto={"rol": "programador", "cwd": str(tmp_path),
                                         "resultado": tmp_path / "resultado.json"})

    assert resultado.estado == "error"
    assert "thread settings for unknown thread" in resultado.error
    assert resultado.coste_usd is None
    assert not (tmp_path / "resultado.json").exists()


def test_codex_rejects_read_state_for_unknown_thread(tmp_path):
    for mode in ("malformed-read-state", "malformed-read-state-revision",
                 "malformed-read-state-position"):
        motor, _procesos = adapter(tmp_path, mode)

        resultado = motor.ejecutar(roles=("programador",), prompt="trabaja",
                                   presupuesto_usd=0.30,
                                   contexto={"rol": "programador", "cwd": str(tmp_path),
                                             "resultado": tmp_path / "resultado.json"})

        assert resultado.estado == "error"
        assert "thread read state for unknown thread or malformed" in resultado.error
        assert resultado.coste_usd is None
    assert not (tmp_path / "resultado.json").exists()


def test_codex_environment_drops_dispatcher_and_cloud_credentials():
    from motor_codex import codex_child_environment

    limpio = codex_child_environment({"PATH": "/bin", "HOME": "/tmp/home", "GH_TOKEN": "gh",
                                     "JIRA_API_TOKEN": "jira", "CLOUDFLARE_API_TOKEN": "cf",
                                     "AWS_SECRET_ACCESS_KEY": "aws", "CODEX_HOME": "/tmp/codex"})

    assert limpio == {"PATH": "/bin", "HOME": "/tmp/home", "CODEX_HOME": "/tmp/codex"}


def test_codex_rejects_unstructured_output_and_unsafe_effective_sandbox(tmp_path):
    motor, procesos = adapter(tmp_path, "salida-invalida")
    contexto = {"rol": "programador", "cwd": str(tmp_path), "resultado": tmp_path / "resultado.json"}

    resultado = motor.ejecutar(roles=("programador",), prompt="haz la tarea",
                               presupuesto_usd=0.30, contexto=contexto)
    assert resultado.estado == "error"
    assert "JSON válido" in resultado.error
    assert not (tmp_path / "resultado.json").exists()

    motor, procesos_inseguros = adapter(tmp_path, "unsafe-sandbox")
    resultado = motor.ejecutar(roles=("programador",), prompt="haz la tarea",
                               presupuesto_usd=0.30, contexto=contexto)
    assert resultado.estado == "error"
    assert "sandbox" in resultado.error
    assert [r["method"] for r in procesos_inseguros[0].requests][-1] == "thread/start"


def test_threshold_requests_interrupt_and_waits_for_ack_and_terminal(tmp_path):
    motor, procesos = adapter(tmp_path, "umbral")

    resultado = motor.ejecutar(roles=("programador",), prompt="trabaja",
                               presupuesto_usd=0.30,
                               contexto={"rol": "programador", "cwd": str(tmp_path),
                                         "resultado": tmp_path / "resultado.json"})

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
                                   contexto={"rol": "programador", "cwd": str(tmp_path),
                                             "resultado": tmp_path / "resultado.json"})
        assert resultado.estado == "error"
        assert resultado.coste_usd is None
        assert procesos[0].waited


def test_unknown_or_oversized_budget_never_starts_process(tmp_path):
    motor, procesos = adapter(tmp_path)
    for budget in (None, float("inf"), 0.31):
        resultado = motor.ejecutar(roles=("programador",), prompt="trabaja",
                                   presupuesto_usd=budget,
                               contexto={"rol": "programador", "cwd": str(tmp_path),
                                         "resultado": tmp_path / "resultado.json"})
        assert resultado.estado == "error"
    assert not procesos


def test_missing_cli_fails_diagnostic_and_execution_without_spawning(tmp_path):
    motor, procesos = adapter(tmp_path, binary=False)

    assert not motor.diagnosticar().disponible
    resultado = motor.ejecutar(roles=("programador",), prompt="trabaja",
                               presupuesto_usd=0.30,
                               contexto={"rol": "programador", "cwd": str(tmp_path),
                                         "resultado": tmp_path / "resultado.json"})
    assert resultado.estado == "error"
    assert not procesos
