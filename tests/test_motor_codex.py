"""Tests offline del adaptador Codex; nunca invocan un turno real."""

import json
import io
import shlex
from collections import deque
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

import motor_codex
from poc import arq191_codex_guard as guard_codex
from motor_codex import (
    CARPETA_TEMPORAL, CodexAppServerAdapter, GuardError, carpeta_temporal, output_schema_for,
    validar_y_guardar_salida, web_search_para,
)
from poc.arq191_codex_guard import codex_command, preparar_codex_home
from poc.arq191_codex_probe import AppServerProbe


PRECIOS = {"input": Decimal("0.10"), "cached": Decimal("0.01"), "cache_write": Decimal("0.125"),
           "output": Decimal("0.50")}


def usage(*, output=0, input_=100):
    return {"inputTokens": input_, "cachedInputTokens": 0, "cacheWriteInputTokens": 0,
            "outputTokens": output, "reasoningOutputTokens": 0, "totalTokens": input_ + output}


def perfil_efectivo(web_search="disabled"):
    return {"model_context_window": 128_000, "web_search": web_search, "agents": {"enabled": False},
            "features": {"multi_agent": False, "multi_agent_v2": False, "goals": False},
            "tool_output_token_limit": 6_000, "model_auto_compact_token_limit": 80_000}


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
                                      "result": {"config": {**perfil_efectivo(), **self.process.config}}})
        elif method == "thread/start":
            params = request["params"]
            roots = params.get("runtimeWorkspaceRoots", [])
            network_access = self.process.mode == "unsafe-sandbox"
            self.process.stdout.push({"jsonrpc": "2.0", "id": request_id,
                                      "result": {"thread": {"id": "thread-1"},
                                                 "model": self.process.model,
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
            if self.process.mode in ("red-agotada", "auth"):
                codigo = 401 if self.process.mode == "auth" else None
                self.process.stdout.push({"method": "turn/completed", "params": {
                    "threadId": "thread-1", "turn": {
                        "id": "turn-1", "status": "failed", "error": {
                            "message": "Falló el transporte",
                            "codexErrorInfo": {"responseTooManyFailedAttempts": {"httpStatusCode": codigo}},
                        },
                    },
                }})
                return
            commentary = "Voy a ejecutar la tarea y luego devolver el JSON."
            self.process.stdout.push({"jsonrpc": "2.0", "method": "item/agentMessage/delta",
                                      "params": {"threadId": "thread-1", "turnId": "turn-1",
                                                 "itemId": "comment-1", "delta": commentary}})
            self.process.stdout.push({"jsonrpc": "2.0", "method": "item/completed",
                                      "params": {"threadId": "thread-1", "turnId": "turn-1",
                                                 "item": {"id": "comment-1", "type": "agentMessage",
                                                          "phase": "commentary", "text": commentary}}})
            self.process.stdout.push({"jsonrpc": "2.0", "method": "item/completed",
                                      "params": {"threadId": "thread-1", "turnId": "turn-1",
                                                 "item": {"id": "test-1", "type": "commandExecution",
                                                          "command": "python3 -m pytest -q",
                                                          "status": "completed", "exitCode": 0,
                                                          "aggregatedOutput": "2 passed"}}})
            output = ("respuesta no estructurada" if self.process.mode == "salida-invalida" else
                      '{"resultado":"ok","plan":"plan","resumen":"hecho",'
                      '"veredicto":"APROBADO","hallazgos":"","skills":[],'
                      '"tests":[{"name":"pytest","command":"python3 -m pytest -q",'
                      '"status":"passed"}],"motivo":""}')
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
                                                                    "modelContextWindow": 128_000}}})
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
        self.config = {}
        self.model = "gpt-6-luna"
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

    return CodexAppServerAdapter(process_factory=start, binary_exists=lambda: binary, version_reader=lambda: "0.179.0",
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
    assert "reporter predeterminado" in turn_start["input"][0]["text"]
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


@pytest.mark.parametrize(
    ("resumen", "hallazgos"),
    [
        (
            "bloqueado: las llamadas al entorno fallaron al intentar ejecutar pwd",
            "No se pudo implementar ni verificar el ticket; no se ejecutaron tests.",
        ),
        (
            "No se hizo ningún cambio porque faltaban permisos.",
            "No se implementó ni se probó nada.",
        ),
        (
            "Implementación bloqueada por falta de acceso al worktree.",
            "No se revisó el diff ni se ejecutaron tests.",
        ),
    ],
)
def test_complete_output_cannot_approve_a_blocked_unverified_task(tmp_path, resumen, hallazgos):
    salida = {
        "resultado": "ok",
        "plan": "Implementar el cambio, ejecutar tests y revisar el diff.",
        "resumen": resumen,
        "veredicto": "APROBADO",
        "hallazgos": hallazgos,
        "skills": [],
        "tests": [{"name": "pytest", "command": "python3 -m pytest -q", "status": "passed"}],
        "motivo": "",
    }
    ruta = tmp_path / "resultado.json"

    with pytest.raises(GuardError):
        validar_y_guardar_salida(json.dumps(salida, ensure_ascii=False), "completa", ruta,
                                 command_executions=evidencia())

    assert not ruta.exists()


def completa(**cambios):
    return {"resultado": "ok", "plan": "Implementar y probar.", "resumen": "Hecho.", "veredicto": "APROBADO",
            "hallazgos": "", "skills": [], "tests": [{"name": "pytest tests/test_a.py",
                                                             "command": "python3 -m pytest -q",
                                                             "status": "passed"}],
            "motivo": "", **cambios}


def evidencia(command="python3 -m pytest -q", output="1 passed in 0.01s"):
    return [{"command": command, "status": "completed", "exit_code": 0, "output": output}]


def test_complete_output_requires_some_passed_test_for_approval(tmp_path):
    ruta = tmp_path / "resultado.json"
    for tests in ([], [{"name": "pytest", "command": "python3 -m pytest -q", "status": "failed"}],
                  [{"name": "pytest", "command": "python3 -m pytest -q", "status": "not_run"}]):
        with pytest.raises(GuardError, match="sin tests pasados"):
            validar_y_guardar_salida(json.dumps(completa(tests=tests)), "completa", ruta,
                                     command_executions=[])
        assert not ruta.exists()


def test_full_suite_failing_inside_the_sandbox_does_not_reject_the_work(tmp_path):
    tests = [{"name": "pytest tests/test_a.py", "command": "python3 -m pytest -q tests/test_a.py",
              "status": "passed"},
             {"name": "pytest -q", "command": "python3 -m pytest -q", "status": "failed"}]
    ruta = tmp_path / "resultado.json"
    validar_y_guardar_salida(json.dumps(completa(tests=tests)), "completa", ruta,
                             command_executions=evidencia("python3 -m pytest -q tests/test_a.py"))
    assert json.loads(ruta.read_text(encoding="utf-8"))["tests"] == tests


def test_a_summary_that_mentions_blocked_tickets_is_not_a_blocked_result(tmp_path):
    salida = completa(resumen="El despachador salta un ticket bloqueado.")
    assert validar_y_guardar_salida(json.dumps(salida), "completa", tmp_path / "r.json",
                                    command_executions=evidencia()) == salida


def test_blocked_output_takes_its_reason_from_findings_or_summary(tmp_path):
    salida = completa(resultado="bloqueado", veredicto="BLOQUEADO", hallazgos="Falta la API.", tests=[])
    assert validar_y_guardar_salida(json.dumps(salida), "completa", tmp_path / "r.json")["motivo"] == "Falta la API."
    for malo in ({**salida, "hallazgos": "", "resumen": " "}, {**salida, "veredicto": "APROBADO"}):
        with pytest.raises(GuardError):
            validar_y_guardar_salida(json.dumps(malo), "completa", tmp_path / "otro.json")


def test_approval_rejects_declared_pass_without_observed_command(tmp_path):
    ruta = tmp_path / "sin-evento.json"
    with pytest.raises(GuardError, match="evidencia app-server"):
        validar_y_guardar_salida(json.dumps(completa()), "completa", ruta, command_executions=[])
    assert not ruta.exists()


def test_approval_rejects_nonzero_observed_command(tmp_path):
    ruta = tmp_path / "exit-no-cero.json"
    event = [{"command": "python3 -m pytest -q", "status": "completed",
              "exit_code": 1, "output": "1 failed"}]
    with pytest.raises(GuardError, match="evidencia app-server"):
        validar_y_guardar_salida(json.dumps(completa()), "completa", ruta, command_executions=event)
    assert not ruta.exists()


def test_approval_accepts_real_pytest_output_and_wrapper(tmp_path):
    command = "python3 -m pytest -q tests/test_a.py"
    output = "30 passed in 0.02s"
    event = evidencia(f"/bin/zsh -lc '{command}'", output)
    data = validar_y_guardar_salida(
        json.dumps(completa(tests=[{"name": "pytest", "command": command, "status": "passed"}])),
        "completa", tmp_path / "resultado.json", command_executions=event)
    assert data["resultado"] == "ok"


@pytest.mark.parametrize("runner", ["python", "python3", "/entorno/bin/python3.12", "/mi entorno/bin/python"])
def test_approval_accepts_configured_python(tmp_path, runner):
    command = f"{shlex.quote(runner)} -m pytest -q tests/test_a.py"
    output = json.dumps(completa(tests=[{"name": "pytest", "command": command, "status": "passed"}]))
    events = evidencia(shlex.join(["/bin/zsh", "-lc", command]))
    interpretes = (runner,) if runner.startswith("/") else ()

    data = validar_y_guardar_salida(output, "completa", tmp_path / "r.json",
                                    command_executions=events, interpretes_tests=interpretes)
    assert data["resultado"] == "ok"

    if interpretes:
        with pytest.raises(GuardError, match="comando de pruebas compatible"):
            validar_y_guardar_salida(output, "completa", tmp_path / "r.json", command_executions=events)


def test_approval_accepts_pytest_file_test_selector_from_simulated_app_server(tmp_path):
    command = "python3 -m pytest -q tests/test_a.py::test_real"
    result = validar_y_guardar_salida(
        json.dumps(completa(tests=[{"name": "pytest", "command": command, "status": "passed"}])),
        "completa", tmp_path / "resultado.json", command_executions=evidencia(command, "1 passed in 0.01s"))
    assert result["resultado"] == "ok"


@pytest.mark.parametrize(("events", "reason"), [
    ([], "evento_verificable_ausente"),
    ([{"command": "python3 -m pytest -q", "status": "inProgress", "exit_code": 0,
      "output": "1 passed"}], "ejecucion_no_completada"),
    ([{"command": "python3 -m pytest -q", "status": "completed", "exit_code": 1,
      "output": "1 failed"}], "codigo_salida_no_cero_o_ausente"),
    ([{"command": "python3 -m pytest -q", "status": "completed", "exit_code": 0,
      "output": "bind: address unavailable"}], "salida_sin_resumen_exitoso"),
])
def test_rejection_diagnostic_is_structured_and_does_not_echo_command_or_output(tmp_path, events, reason):
    command = "python3 -m pytest -q /private/path/secret_test.py"
    events = [{**event, "command": command} for event in events]
    with pytest.raises(GuardError) as error:
        validar_y_guardar_salida(
            json.dumps(completa(tests=[{"name": "pytest", "command": command, "status": "passed"}])),
            "completa", tmp_path / "resultado.json", command_executions=events)
    assert "tipo=pytest" in str(error.value)
    assert f"motivo={reason}" in str(error.value)
    assert "/private/path" not in str(error.value)


def test_approval_rejects_shell_chaining_or_metacharacters(tmp_path):
    for suffix in ("|| true", "; true", "& true", "| true", "> /tmp/out", "$HOME"):
        command = f"python3 -m pytest -q {suffix}"
        with pytest.raises(GuardError, match="compatible"):
            validar_y_guardar_salida(
                json.dumps(completa(tests=[{"name": "pytest", "command": command, "status": "passed"}])),
                "completa", tmp_path / "resultado.json", command_executions=[])


@pytest.mark.parametrize("command", ["python3 -m pytest --setup-plan -q", "python3 -m pytest --co -q"])
def test_approval_rejects_pytest_options_that_do_not_execute_tests(tmp_path, command):
    with pytest.raises(GuardError, match="compatible"):
        validar_y_guardar_salida(
            json.dumps(completa(tests=[{"name": "pytest", "command": command, "status": "passed"}])),
            "completa", tmp_path / "resultado.json", command_executions=[])


def test_approval_rejects_pytest_output_that_only_collects_tests(tmp_path):
    event = evidencia(output="collected 3 items")
    with pytest.raises(GuardError, match="salida de pruebas"):
        validar_y_guardar_salida(json.dumps(completa()), "completa", tmp_path / "resultado.json",
                                 command_executions=event)


@pytest.mark.parametrize("output", ["Ran 0 tests in 0s\n\nOK", "Ran 3 tests in 0.01s"])
def test_approval_rejects_unittest_without_positive_run_and_ok(tmp_path, output):
    command = "python3 -m unittest discover -s tests -q"
    with pytest.raises(GuardError, match="salida de pruebas"):
        validar_y_guardar_salida(
            json.dumps(completa(tests=[{"name": "unittest", "command": command, "status": "passed"}])),
            "completa", tmp_path / "resultado.json", command_executions=evidencia(command, output))


def test_approval_accepts_unittest_summary(tmp_path):
    command = "python3 -m unittest discover -s tests -q"
    output = "Ran 2 tests in 0.01s\n\nOK"
    result = validar_y_guardar_salida(
        json.dumps(completa(tests=[{"name": "unittest", "command": command, "status": "passed"}])),
        "completa", tmp_path / "resultado.json", command_executions=evidencia(command, output))
    assert result["resultado"] == "ok"


@pytest.mark.parametrize("command", ["node --test tests/a.test.js", "npm test"])
@pytest.mark.parametrize("output", ["", "tests 2\npass 0\nfail 0", "tests 2\npass 1\nfail 1"])
def test_approval_rejects_node_or_npm_without_passing_summary(tmp_path, command, output):
    with pytest.raises(GuardError, match="(salida de pruebas|evidencia app-server)"):
        validar_y_guardar_salida(
            json.dumps(completa(tests=[{"name": "node", "command": command, "status": "passed"}])),
            "completa", tmp_path / "resultado.json", command_executions=evidencia(command, output))


@pytest.mark.parametrize(
    ("command", "output"),
    [("node --test tests/a.test.js", "ℹ tests 2\nℹ pass 2\nℹ fail 0"),
     ("npm test", "# tests 2\n# pass 2\n# fail 0")],
)
def test_approval_accepts_node_or_npm_test_summary(tmp_path, command, output):
    result = validar_y_guardar_salida(
        json.dumps(completa(tests=[{"name": "node", "command": command, "status": "passed"}])),
        "completa", tmp_path / "resultado.json", command_executions=evidencia(command, output))
    assert result["resultado"] == "ok"


def test_approval_accepts_configured_arq_node_glob(tmp_path):
    root = Path(__file__).resolve().parents[1]
    command = next(command for command in json.loads(
        (root / "config/proyecto.json").read_text(encoding="utf-8")
    )["proyectos"][0]["tests"] if command.startswith("node --test "))
    output = (root / "tests/datos/node-conversor-resumen.txt").read_text(encoding="utf-8")
    result = validar_y_guardar_salida(
        json.dumps(completa(tests=[{"name": "node", "command": command, "status": "passed"}])),
        "completa", tmp_path / "resultado.json",
        command_executions=evidencia(shlex.join(["/bin/zsh", "-lc", command]), output),
    )
    assert result["resultado"] == "ok"


@pytest.mark.parametrize("command", [
    "node --test tests/*.test.js; true",
    "node --test tests/*.test.js --help",
    "node --test tests/**/*.test.js",
    "node --test tests/*",
    "python3 -m pytest tests/*.test.js",
])
def test_approval_rejects_globs_outside_simple_node_test_paths(tmp_path, command):
    with pytest.raises(GuardError, match="comando de pruebas compatible"):
        validar_y_guardar_salida(
            json.dumps(completa(tests=[{"name": "test", "command": command, "status": "passed"}])),
            "completa", tmp_path / "resultado.json", command_executions=[],
        )


def test_rejected_answer_is_returned_for_the_log(tmp_path):
    motor, _ = adapter(tmp_path, "salida-invalida")
    r = motor.ejecutar(roles=("programador",), prompt="x", presupuesto_usd=0.30,
                       contexto={"rol": "programador", "cwd": str(tmp_path), "resultado": tmp_path / "r.json"})
    assert r.estado == "error"
    assert r.salida == {"respuesta_rechazada": "respuesta no estructurada"}


def test_temporary_folder_lives_in_the_worktree_and_is_removed(tmp_path, monkeypatch):
    vistos = []

    def arrancar(env, web_search, python_bin=None):
        carpeta = tmp_path / CARPETA_TEMPORAL
        vistos.append((env["TMPDIR"], (carpeta / ".gitignore").read_text(encoding="utf-8")))
        raise OSError("sin proceso")

    monkeypatch.setattr("motor_codex.start_local_app_server", arrancar)
    r = CodexAppServerAdapter(binary_exists=lambda: True, version_reader=lambda: "0.179.0", cwd=tmp_path).ejecutar(
        roles=("programador",), prompt="x", presupuesto_usd=0.30,
        contexto={"rol": "programador", "cwd": str(tmp_path), "resultado": tmp_path / "r.json"})
    assert r.estado == "error"
    assert vistos == [(str(tmp_path.resolve() / CARPETA_TEMPORAL), "*\n")]
    assert not (tmp_path / CARPETA_TEMPORAL).exists()


def test_temporary_folder_with_read_only_leftovers_is_removed(tmp_path):
    for _ in range(2):
        with carpeta_temporal(tmp_path) as ruta:
            (ruta / "ro" / "sub").mkdir(parents=True)
            (ruta / "ro" / "sub" / "f.txt").write_text("x", encoding="utf-8")
            (ruta / "ro" / "sub").chmod(0o555)
            (ruta / "ro").chmod(0o555)
            ruta.chmod(0o555)
        assert not (tmp_path / CARPETA_TEMPORAL).exists()


def test_temporary_folder_replaced_by_a_file_is_removed(tmp_path):
    with carpeta_temporal(tmp_path) as ruta:
        (ruta / ".gitignore").unlink()
        ruta.rmdir()
        ruta.write_text("x", encoding="utf-8")
    assert not (tmp_path / CARPETA_TEMPORAL).exists()


def test_repo_with_its_own_codex_config_is_not_launched(tmp_path):
    (tmp_path / ".codex").mkdir()
    motor, procesos = adapter(tmp_path)
    r = motor.ejecutar(roles=("programador",), prompt="x", presupuesto_usd=0.30,
                       contexto={"rol": "programador", "cwd": str(tmp_path), "resultado": tmp_path / "r.json"})
    assert r.estado == "error" and ".codex" in r.error and not procesos


def test_temporary_folder_never_follows_a_symlink(tmp_path):
    destino = tmp_path / "importante"
    destino.mkdir()
    (destino / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / CARPETA_TEMPORAL).symlink_to(destino)
    with pytest.raises(GuardError):
        with carpeta_temporal(tmp_path):
            pass
    assert (destino / "a.txt").exists()


def test_closed_app_server_stdout_reports_exit_status_and_stderr():
    process = SimpleNamespace(
        stdin=SimpleNamespace(write=lambda _line: None, flush=lambda: None),
        stdout=FakeStdout(),
        stderr=io.StringIO("sandbox startup failed"),
        poll=lambda: 17,
    )
    probe = AppServerProbe(process)

    with pytest.raises(GuardError, match=r"exit code 17.*sandbox startup failed"):
        probe.request("initialize", {})


def test_complete_output_accepts_a_well_formed_blocked_result(tmp_path):
    salida = {
        "resultado": "bloqueado",
        "plan": "Implementar el cambio y comprobarlo.",
        "resumen": "No se pudo completar el cambio.",
        "veredicto": "BLOQUEADO",
        "hallazgos": "La herramienta de terminal no estuvo disponible.",
        "skills": [],
        "tests": [],
        "motivo": "Codex no pudo ejecutar comandos en el worktree.",
    }
    ruta = tmp_path / "resultado-bloqueado.json"

    validada = validar_y_guardar_salida(json.dumps(salida, ensure_ascii=False), "completa", ruta)

    assert validada == salida
    assert json.loads(ruta.read_text(encoding="utf-8")) == salida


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


def test_salida_de_validacion_exige_escenarios(tmp_path):
    destino = tmp_path / "r.json"
    escenario = {"nombre": "n", "dado": "", "cuando": "", "entonces": "", "detalle": "", "pasa": True, "comprobado": True}
    datos = motor_codex.validar_y_guardar_salida(json.dumps({"escenarios": [escenario]}), "validacion", destino)
    assert json.loads(destino.read_text()) == datos
    with pytest.raises(motor_codex.GuardError):
        motor_codex.validar_y_guardar_salida('{"escenarios": []}', "validacion", destino)
    campos = motor_codex.output_schema_for("validacion")["properties"]["escenarios"]["items"]
    assert set(campos["required"]) == set(escenario) and campos["properties"]["pasa"] == {"type": "boolean"}


@pytest.mark.parametrize("evento", [
    {"method": "error", "params": {"error": {"message": "try again at 2:55 AM.", "codexErrorInfo": "usageLimitExceeded"}}},
    {"method": "turn/completed", "params": {"threadId": "t", "turn": {"id": "u", "status": "failed", "error": {
        "message": "try again at 2:55 AM.", "codexErrorInfo": "usageLimitExceeded"}}}},
])
def test_limite_de_uso_de_codex_se_reconoce(evento):
    protocolo = guard_codex.AppServerProtocol(guard_codex.BudgetGuard(PRECIOS), "t", "u")
    with pytest.raises(guard_codex.UsageLimitError, match="2:55 AM"):
        protocolo.consume(evento)


def test_otro_error_de_turno_conserva_el_motivo():
    protocolo = guard_codex.AppServerProtocol(guard_codex.BudgetGuard(PRECIOS), "t", "u")
    with pytest.raises(guard_codex.GuardError, match="modelo caído") as e:
        protocolo.consume({"method": "error", "params": {"error": {"message": "modelo caído"}}})
    assert not isinstance(e.value, guard_codex.UsageLimitError)


@pytest.mark.parametrize(("modo", "error"), [("red-agotada", "connection_failed"), ("auth", None)])
def test_adaptador_distingue_transporte_de_autenticacion(tmp_path, modo, error):
    motor, _ = adapter(tmp_path, modo)
    ruta = tmp_path / "resultado.json"
    resultado = motor.ejecutar(roles=("programador",), prompt="prueba",
                               presupuesto_usd=0.30,
                               contexto={"rol": "programador", "resultado": ruta})
    assert resultado.estado == "error"
    assert resultado.salida.get("api_error") == error
    assert not ruta.exists()


def _ejecutar_con_config(tmp_path, config, etiquetas=()):
    procesos, avisos = [], []

    def start():
        proceso = FakeProcess("completed")
        proceso.config = config
        procesos.append(proceso)
        return proceso

    motor = CodexAppServerAdapter(process_factory=start, binary_exists=lambda: True, cwd=tmp_path)
    resultado = motor.ejecutar(
        roles=("programador",), prompt="haz algo", presupuesto_usd=0.30,
        contexto={"rol": "programador", "cwd": str(tmp_path), "resultado": tmp_path / "r.json",
                  "ticket": {"etiquetas": list(etiquetas)}, "avisar": avisos.append})
    return resultado, [r.get("method") for r in procesos[0].requests], avisos


@pytest.mark.parametrize("config", [
    {"web_search": "live"},
    {"web_search": "cached"},
    {"web_search": None},
    {"agents": {"enabled": True}},
    {"agents": None},
    {"features": {"multi_agent": True, "multi_agent_v2": False, "goals": False}},
    {"features": {"multi_agent": False, "multi_agent_v2": True, "goals": False}},
    {"features": {"multi_agent": False, "multi_agent_v2": False, "goals": True}},
    {"features": {"multi_agent": False, "goals": False}},
])
def test_sin_el_perfil_de_seguridad_no_se_inicia_el_turno(tmp_path, config):
    resultado, metodos, _ = _ejecutar_con_config(tmp_path, config)

    assert "perfil de seguridad" in resultado.error
    assert "turn/start" not in metodos and "thread/start" not in metodos


@pytest.mark.parametrize("clave", ["tool_output_token_limit", "model_auto_compact_token_limit"])
def test_ajuste_de_ahorro_no_aplicado_avisa_y_sigue(tmp_path, clave):
    _, metodos, avisos = _ejecutar_con_config(tmp_path, {clave: None})

    assert "turn/start" in metodos
    assert len(avisos) == 1 and clave in avisos[0]


def test_la_etiqueta_web_permite_solo_el_modo_cached(tmp_path):
    _, metodos, avisos = _ejecutar_con_config(tmp_path, {"web_search": "cached"}, ["web"])
    assert "turn/start" in metodos and not avisos

    resultado, metodos, _ = _ejecutar_con_config(tmp_path, {"web_search": "live"}, ["web"])
    assert "perfil de seguridad" in resultado.error and "turn/start" not in metodos


def test_web_search_para_solo_mira_la_etiqueta_web():
    assert web_search_para({"ticket": {"etiquetas": ["web"]}}) == "cached"
    assert web_search_para({"ticket": {"etiquetas": ["webhook"]}}) == "disabled"
    assert web_search_para({}) == "disabled"


def test_el_arranque_apaga_subagentes_objetivos_y_busqueda():
    orden = codex_command()

    apagadas = {orden[i + 1] for i, parte in enumerate(orden) if parte == "--disable"}
    assert {"multi_agent", "multi_agent_v2", "goals"} <= apagadas
    assert "agents.enabled=false" in orden and 'web_search="disabled"' in orden
    assert 'web_search="cached"' in codex_command(web_search="cached")
    with pytest.raises(GuardError):
        codex_command(web_search="live")


def test_el_ahorro_va_en_el_codex_home_temporal_sin_tocar_el_personal(tmp_path):
    origen = tmp_path / "personal"
    origen.mkdir()
    (origen / "config.toml").write_text('web_search = "live"\n', encoding="utf-8")

    casa = preparar_codex_home(tmp_path / "limpio", origen)

    assert (casa / "config.toml").read_text(encoding="utf-8").splitlines() == [
        "tool_output_token_limit = 6000", "model_auto_compact_token_limit = 80000"]
    assert (origen / "config.toml").read_text(encoding="utf-8") == 'web_search = "live"\n'


def test_el_aviso_de_compactacion_no_tumba_el_turno():
    protocolo = guard_codex.AppServerProtocol(guard_codex.BudgetGuard(PRECIOS), "thread-1", "turn-1")

    assert protocolo.consume({"method": "thread/compacted", "params": {"threadId": "thread-1"}}) is None

def test_approval_accepts_non_login_shell(tmp_path):
    command = "python3 -m pytest -q tests/test_cli.py"
    events = evidencia(f"/bin/zsh -c '{command}'", "1 passed in 0.1s")
    result = validar_y_guardar_salida(
        json.dumps(completa(tests=[{"name": "CLI", "command": command, "status": "passed"}])),
        "completa", tmp_path / "resultado.json", command_executions=events)
    assert result["resultado"] == "ok"

def test_app_server_prepara_python_y_shell_fuera_del_worktree(tmp_path, monkeypatch):
    python_bin = tmp_path / "entorno con espacios"
    python_bin.mkdir()
    (python_bin / "python3").touch()
    trabajo = tmp_path / "checkout"
    trabajo.mkdir()
    vistos = {}

    def popen(*_args, env, **_kwargs):
        vistos.update(env)
        return SimpleNamespace()

    monkeypatch.setattr(guard_codex, "ajustes_del_usuario", lambda *a: {})
    monkeypatch.setattr(guard_codex, "preparar_codex_home", lambda ruta, origen: ruta)
    monkeypatch.setattr(guard_codex.subprocess, "Popen", popen)
    proceso = guard_codex.start_local_app_server({"PATH": "/usr/bin"}, python_bin=python_bin)
    try:
        assert vistos["PATH"].split(":")[0] == str(python_bin)
        perfil = proceso.codex_casa / "shell" / ".zprofile"
        assert vistos["BASH_ENV"] == str(perfil)
        assert not perfil.is_relative_to(trabajo)
        assert f"'{python_bin}'" in perfil.read_text()
    finally:
        proceso.stderr.close()
        guard_codex.shutil.rmtree(proceso.codex_casa)
