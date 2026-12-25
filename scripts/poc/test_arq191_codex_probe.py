from decimal import Decimal
import io
import json
import subprocess
import sys
import time

import pytest

from scripts.poc.arq191_codex_guard import (
    AJUSTES_AHORRO, FUNCIONES_APAGADAS, WEB_SEARCH_POR_DEFECTO,
    BudgetGuard, CodexConnectionError, GuardError,
)
from scripts.poc.arq191_codex_probe import AppServerProbe, run_probe
from scripts.poc import arq191_codex_probe as probe_module


# Configuración efectiva de un app-server que aplicó el perfil de la factoría (ARQ-308).
CONFIG_VALIDA = {
    "model_context_window": 128_000,
    "features": {nombre: False for nombre in FUNCIONES_APAGADAS},
    "agents": {"enabled": False},
    "web_search": WEB_SEARCH_POR_DEFECTO,
    **AJUSTES_AHORRO,
}


class FakeStdout:
    def __init__(self):
        self.lines = []

    def add(self, obj):
        self.lines.append(json.dumps(obj) + "\n")

    def readline(self):
        return self.lines.pop(0) if self.lines else ""


class FakeStdin:
    def __init__(self, process):
        self.process = process
        self.closed = False
        self.writes = []

    def write(self, text):
        self.writes.append(text)
        return len(text)

    def flush(self):
        req = json.loads(self.writes[-1])
        assert req["jsonrpc"] == "2.0"
        if req.get("method") == "initialized":
            return
        if req["method"] == "initialize":
            self.process.stdout.add({"jsonrpc": "2.0", "method": "server/ready",
                                     "params": {"channel": "stdout"}})
            self.process.stdout.add({"jsonrpc": "2.0", "id": req["id"],
                                     "result": {"protocolVersion": "test"}})
        elif req["method"] == "thread/start":
            self.process.stdout.add({"jsonrpc": "2.0", "method": "thread/started",
                                     "params": {"thread": {"id": "thread-test"}}})
            self.process.stdout.add({"jsonrpc": "2.0", "id": req["id"],
                                     "result": {"thread": {"id": "thread-test"}}})
        elif req["method"] == "config/read":
            self.process.stdout.add({"jsonrpc": "2.0", "id": req["id"],
                                     "result": {"config": CONFIG_VALIDA,
                                                "origins": {}}})
        else:
            raise AssertionError(f"unexpected RPC method: {req['method']}")

    def close(self):
        self.closed = True


class FakeProcess:
    def __init__(self):
        self.stdout = FakeStdout()
        self.stderr = io.StringIO("diagnostics remain on stderr\n")
        self.stdin = FakeStdin(self)
        self.waited = False

    def wait(self, timeout=None):
        self.waited = True
        return 0

    def terminate(self):
        raise AssertionError("normal fake process should close without terminate")


def test_fake_server_reads_effective_context_then_registers_thread_without_turn(tmp_path):
    proc = FakeProcess()
    result = run_probe(lambda: proc, cwd=tmp_path)
    sent = [json.loads(line) for line in proc.stdin.writes]
    assert [m.get("method") for m in sent] == [
        "initialize", "initialized", "config/read", "thread/start"]
    assert all(m.get("method") != "turn/start" for m in sent)
    assert sent[0]["params"]["clientInfo"]["name"] == "arq191_guardrail_probe"
    assert sent[2]["params"] == {"cwd": str(tmp_path.resolve()), "includeLayers": False}
    assert sent[3]["params"]["cwd"] == str(tmp_path.resolve())
    assert result["thread_id"] == "thread-test"
    assert result["cwd"] == str(tmp_path.resolve())
    assert result["context_window_requested"] == 128_000
    assert result["effective_context_window"] == 128_000
    assert result["turn_started"] is False
    assert [n["method"] for n in result["notifications"]] == ["server/ready", "thread/started"]
    assert result["notifications"][0]["params"]["channel"] == "stdout"
    assert "diagnostics" in proc.stderr.getvalue()
    assert proc.stdin.closed and proc.waited


@pytest.mark.parametrize("config_value", [None, 0, 127_999, "128000", True, 128_000.0])
def test_wrong_or_missing_effective_context_fails_closed_before_thread(config_value, tmp_path):
    class WrongContextProcess(FakeProcess):
        def __init__(self):
            super().__init__()

            def flush():
                req = json.loads(self.stdin.writes[-1])
                if req["method"] == "initialized":
                    return
                if req["method"] == "initialize":
                    self.stdout.add({"jsonrpc": "2.0", "id": req["id"], "result": {}})
                elif req["method"] == "config/read":
                    config = {} if config_value is None else {"model_context_window": config_value}
                    self.stdout.add({"jsonrpc": "2.0", "id": req["id"],
                                     "result": {"config": config, "origins": {}}})
                else:
                    raise AssertionError(f"unexpected RPC after failed context validation: {req['method']}")

            self.stdin.flush = flush

    proc = WrongContextProcess()
    with pytest.raises(GuardError, match="effective model_context_window"):
        run_probe(lambda: proc, cwd=tmp_path)
    sent = [json.loads(line).get("method") for line in proc.stdin.writes]
    assert sent == ["initialize", "initialized", "config/read"]
    assert proc.stdin.closed and proc.waited


def test_initialize_rpc_error_fails_and_process_is_closed():
    class ErrorProcess(FakeProcess):
        def __init__(self):
            super().__init__()

            def failing_flush():
                req = json.loads(self.stdin.writes[-1])
                self.stdout.add({"jsonrpc": "2.0", "id": req["id"],
                                 "error": {"code": -1, "message": "bad config"}})

            self.stdin.flush = failing_flush

    proc = ErrorProcess()
    with pytest.raises(GuardError, match="RPC error"):
        run_probe(lambda: proc)
    assert proc.stdin.closed and proc.waited


def test_probe_rejects_missing_thread_id():
    class MissingThreadProcess(FakeProcess):
        def __init__(self):
            super().__init__()

            def flush():
                req = json.loads(self.stdin.writes[-1])
                if req["method"] == "initialized":
                    return
                if req["method"] == "initialize":
                    self.stdout.add({"jsonrpc": "2.0", "id": req["id"], "result": {}})
                elif req["method"] == "config/read":
                    self.stdout.add({"jsonrpc": "2.0", "id": req["id"],
                                     "result": {"config": CONFIG_VALIDA,
                                                "origins": {}}})
                elif req["method"] == "thread/start":
                    self.stdout.add({"jsonrpc": "2.0", "id": req["id"], "result": {"thread": {}}})

            self.stdin.flush = flush

    with pytest.raises(GuardError, match="no thread id"):
        run_probe(MissingThreadProcess)


def test_probe_read_timeout_does_not_wait_for_stalled_server():
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(2)"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    probe = AppServerProbe(process)
    try:
        with pytest.raises(GuardError, match="timed out"):
            probe._readline(time.monotonic() + 0.01)
    finally:
        process.terminate()
        process.wait(timeout=2)


def test_probe_uses_one_deadline_for_continuous_notifications(monkeypatch):
    script = (
        "import json,time\n"
        "while True:\n"
        " print(json.dumps({'jsonrpc':'2.0','method':'server/ready','params':{}}), flush=True)\n"
        " time.sleep(.001)\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", script], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    monkeypatch.setattr(probe_module, "RESPONSE_TIMEOUT_SECONDS", 0.02)
    probe = AppServerProbe(process)
    try:
        with pytest.raises(GuardError, match="timed out"):
            probe.request("initialize", {})
    finally:
        process.terminate()
        process.wait(timeout=2)


def terminal(thread="th", turn="tu", status="interrupted"):
    return {"method": "turn/completed", "params": {
        "threadId": thread, "turn": {"id": turn, "status": status}}}


def fake_canary(monkeypatch, events):
    p = AppServerProbe(FakeProcess())
    p.next_id = 5
    sent = []
    monkeypatch.setattr(p, "_send", sent.append)
    for event in events:
        p.process.stdout.add(event)
    return p, sent


@pytest.mark.parametrize("jsonrpc", [None, "2.0"])
def test_bounded_turn_accepts_codex_notifications_without_jsonrpc(monkeypatch, jsonrpc):
    p = AppServerProbe(FakeProcess())
    p.next_id = 5
    sent = []
    monkeypatch.setattr(p, "_send", sent.append)
    started = {"method": "turn/started", "params": {
        "threadId": "th", "turn": {"id": "tu", "status": "inProgress"}}}
    usage = {"method": "thread/tokenUsage/updated", "params": {
        "threadId": "th", "turnId": "tu", "tokenUsage": {"total": {
            "inputTokens": 2, "cachedInputTokens": 0, "outputTokens": 1,
            "reasoningOutputTokens": 0, "totalTokens": 3}}}}
    completed = terminal(thread="th", turn="tu", status="completed")
    if jsonrpc is not None:
        started["jsonrpc"] = jsonrpc
        usage["jsonrpc"] = jsonrpc
        completed["jsonrpc"] = jsonrpc
    for event in [
        {"jsonrpc": "2.0", "id": 5, "result": {"turn": {"id": "tu"}}},
        started, usage, completed,
    ]:
        p.process.stdout.add(event)

    result = p.execute_bounded_turn("th", "safe prompt", BudgetGuard({"input": Decimal("0.10"), "cached": Decimal("0.01"),
                                                      "cache_write": Decimal("0.25"), "output": Decimal("0.50")}), timeout=1)

    assert result["status"] == "completed"
    assert result["usage"].total == 3
    assert sent[0]["method"] == "turn/start"


def aviso_reconexion(*, thread="th", turn="tu", will_retry=True):
    return {"method": "error", "params": {
        "threadId": thread, "turnId": turn, "willRetry": will_retry,
        "error": {"message": "Reconnecting... 2/5", "codexErrorInfo": {
            "responseStreamDisconnected": {"httpStatusCode": None}}}}}


def test_bounded_turn_sigue_contabilizando_durante_reconexion(monkeypatch):
    uso = {"method": "thread/tokenUsage/updated", "params": {
        "threadId": "th", "turnId": "tu", "tokenUsage": {"total": {
            "inputTokens": 2, "cachedInputTokens": 0, "outputTokens": 1,
            "reasoningOutputTokens": 0, "totalTokens": 3}}}}
    p, enviados = fake_canary(monkeypatch, [
        {"id": 5, "result": {"turn": {"id": "tu"}}},
        aviso_reconexion(), uso, terminal(status="completed"),
    ])
    result = p.execute_bounded_turn("th", "safe prompt", BudgetGuard({"input": Decimal("0.10"), "cached": Decimal("0.01"),
                                                      "cache_write": Decimal("0.25"), "output": Decimal("0.50")}), timeout=1)
    assert result["status"] == "completed" and result["usage"].total == 3
    assert len(enviados) == 1


@pytest.mark.parametrize("aviso", [aviso_reconexion(thread="otro"), aviso_reconexion(turn="otro")])
def test_bounded_turn_no_acepta_reconexion_de_otro_turno_o_hilo(monkeypatch, aviso):
    p, _ = fake_canary(monkeypatch, [{"id": 5, "result": {"turn": {"id": "tu"}}}, aviso])
    with pytest.raises(GuardError, match="unknown thread or turn"):
        p.execute_bounded_turn("th", "safe prompt", BudgetGuard({"input": Decimal("0.10"), "cached": Decimal("0.01"),
                                                      "cache_write": Decimal("0.25"), "output": Decimal("0.50")}), timeout=1)


@pytest.mark.parametrize("como_terminal", [False, True])
def test_bounded_turn_clasifica_reconexion_agotada(monkeypatch, como_terminal):
    fallo = aviso_reconexion(will_retry=False)
    if como_terminal:
        fallo, error = terminal(status="failed"), fallo["params"]["error"]
        fallo["params"]["turn"]["error"] = error
    p, _ = fake_canary(monkeypatch, [
        {"id": 5, "result": {"turn": {"id": "tu"}}}, aviso_reconexion(), fallo,
    ])
    with pytest.raises(CodexConnectionError, match="Reconnecting"):
        p.execute_bounded_turn("th", "safe prompt", BudgetGuard({"input": Decimal("0.10"), "cached": Decimal("0.01"),
                                                      "cache_write": Decimal("0.25"), "output": Decimal("0.50")}), timeout=1)


def test_bounded_turn_returns_final_answer_without_intermediate_commentary(monkeypatch):
    p = AppServerProbe(FakeProcess())
    p.next_id = 5
    monkeypatch.setattr(p, "_send", lambda _message: None)
    final_json = '{"resultado":"ok","plan":"pwd","resumen":"hecho",' \
                 '"veredicto":"APROBADO","hallazgos":"","skills":[]}'
    for event in [
        {"jsonrpc": "2.0", "id": 5, "result": {"turn": {"id": "tu"}}},
        {"method": "turn/started", "params": {
            "threadId": "th", "turn": {"id": "tu", "status": "inProgress"}}},
        {"method": "item/agentMessage/delta", "params": {
            "threadId": "th", "turnId": "tu", "itemId": "comment-1",
            "delta": "Voy a ejecutar pwd."}},
        {"method": "item/completed", "params": {
            "threadId": "th", "turnId": "tu", "item": {
                "id": "comment-1", "type": "agentMessage", "phase": "commentary",
                "text": "Voy a ejecutar pwd."}}},
        {"method": "item/agentMessage/delta", "params": {
            "threadId": "th", "turnId": "tu", "itemId": "final-1", "delta": final_json}},
        {"method": "item/completed", "params": {
            "threadId": "th", "turnId": "tu", "item": {
                "id": "final-1", "type": "agentMessage", "phase": "final_answer",
                "text": final_json}}},
        {"method": "thread/tokenUsage/updated", "params": {
            "threadId": "th", "turnId": "tu", "tokenUsage": {"total": {
                "inputTokens": 2, "cachedInputTokens": 0, "outputTokens": 1,
                "reasoningOutputTokens": 0, "totalTokens": 3}}}},
        terminal(thread="th", turn="tu", status="completed"),
    ]:
        p.process.stdout.add(event)

    result = p.execute_bounded_turn("th", "safe prompt", BudgetGuard({"input": Decimal("0.10"), "cached": Decimal("0.01"),
                                                      "cache_write": Decimal("0.25"), "output": Decimal("0.50")}), timeout=1)

    assert result["status"] == "completed"
    assert result["output"] == final_json


def test_bounded_turn_ignores_status_updates_for_other_threads(monkeypatch):
    p = AppServerProbe(FakeProcess())
    p.next_id = 5
    monkeypatch.setattr(p, "_send", lambda _message: None)
    for event in [
        {"jsonrpc": "2.0", "id": 5, "result": {"turn": {"id": "tu"}}},
        {"method": "thread/status/changed", "params": {
            "threadId": "other-thread", "status": {"type": "idle", "activeFlags": []}}},
        {"method": "turn/started", "params": {
            "threadId": "th", "turn": {"id": "tu", "status": "inProgress"}}},
        {"method": "thread/tokenUsage/updated", "params": {
            "threadId": "th", "turnId": "tu", "tokenUsage": {"total": {
                "inputTokens": 2, "cachedInputTokens": 0, "outputTokens": 1,
                "reasoningOutputTokens": 0, "totalTokens": 3}}}},
        terminal(thread="th", turn="tu", status="completed"),
    ]:
        p.process.stdout.add(event)

    result = p.execute_bounded_turn("th", "safe prompt", BudgetGuard({"input": Decimal("0.10"), "cached": Decimal("0.01"),
                                                      "cache_write": Decimal("0.25"), "output": Decimal("0.50")}), timeout=1)

    assert result["status"] == "completed"
    assert result["usage"].total == 3


@pytest.mark.parametrize("params", [
    {"threadId": "th", "status": "idle"},
    {"threadId": "th", "status": {"type": ""}},
    {"threadId": "", "status": {"type": "idle"}},
    {"status": {"type": "idle"}},
])
def test_bounded_turn_rejects_malformed_thread_status(monkeypatch, params):
    p = AppServerProbe(FakeProcess())
    p.next_id = 5
    monkeypatch.setattr(p, "_send", lambda _message: None)
    p.process.stdout.add({"jsonrpc": "2.0", "id": 5, "result": {"turn": {"id": "tu"}}})
    p.process.stdout.add({"method": "thread/status/changed", "params": params})

    with pytest.raises(GuardError, match="thread status malformed"):
        p.execute_bounded_turn("th", "safe prompt", BudgetGuard({"input": Decimal("0.10"), "cached": Decimal("0.01"),
                                                      "cache_write": Decimal("0.25"), "output": Decimal("0.50")}), timeout=1)


def test_bounded_turn_rejects_invalid_jsonrpc_version(monkeypatch):
    p = AppServerProbe(FakeProcess())
    monkeypatch.setattr(p, "_send", lambda _message: None)
    p.process.stdout.add({"jsonrpc": "1.0", "method": "server/ready", "params": {}})

    with pytest.raises(GuardError, match="malformed JSON-RPC"):
        p.execute_bounded_turn("th", "safe prompt", BudgetGuard({"input": Decimal("0.10"), "cached": Decimal("0.01"),
                                                      "cache_write": Decimal("0.25"), "output": Decimal("0.50")}), timeout=1)


@pytest.mark.parametrize("reverse", [True, False])
def test_interrupt_before_usage_requires_ack_and_terminal(monkeypatch, reverse):
    events = [{"id": 5, "result": {}}, terminal()]
    p, sent = fake_canary(monkeypatch, events[::-1] if reverse else events)
    p.interrupt_canary("th", "tu")
    assert sent == [{"jsonrpc": "2.0", "id": 5, "method": "turn/interrupt",
                     "params": {"threadId": "th", "turnId": "tu"}}]


def test_interrupt_accepts_schema_valid_object_result(monkeypatch):
    p, sent = fake_canary(monkeypatch, [{"id": 5, "result": {"accepted": True}}, terminal()])
    p.interrupt_canary("th", "tu")
    assert sent[0]["method"] == "turn/interrupt"


@pytest.mark.parametrize("result", [None, [], "", 1])
def test_interrupt_rejects_non_object_result(monkeypatch, result):
    p, _ = fake_canary(monkeypatch, [{"id": 5, "result": result}])
    with pytest.raises(GuardError, match="result is not an object"):
        p.interrupt_canary("th", "tu")


def test_interrupt_rpc_error_is_distinguished(monkeypatch):
    p, _ = fake_canary(monkeypatch, [{"id": 5, "error": {"code": -32000, "message": "no active turn"}}])
    with pytest.raises(GuardError, match="app-server rejected turn/interrupt"):
        p.interrupt_canary("th", "tu")


@pytest.mark.parametrize("end", [terminal(thread="other"), terminal(turn="other"),
                                 terminal(status="completed"), terminal(status="inProgress"), None])
def test_invalid_canary_completion(monkeypatch, end):
    p, _ = fake_canary(monkeypatch, [{"id": 5, "result": {}}] + ([end] if end else []))
    with pytest.raises(GuardError):
        p.interrupt_canary("th", "tu")


def test_absolute_canary_deadline(monkeypatch):
    p, _ = fake_canary(monkeypatch, [{"id": 5, "result": {}}, terminal()])
    ticks = iter([0, 0, 12, 12])
    monkeypatch.setattr(probe_module.time, "monotonic", lambda: next(ticks))
    with pytest.raises(GuardError, match="timed out"):
        p.interrupt_canary("th", "tu")


@pytest.mark.parametrize("reply", [None, {"id": 5, "error": {}}, {"id": 6, "result": {}},
                                   {"id": True, "result": {}}])
def test_interrupt_requires_matching_rpc_reply(monkeypatch, reply):
    p, _ = fake_canary(monkeypatch, [terminal()] + ([reply] if reply else []))
    p.next_id = 1
    with pytest.raises(GuardError):
        p.interrupt_canary("th", "tu")
