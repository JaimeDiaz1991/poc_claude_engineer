import json
import os
import time
from pathlib import Path
from decimal import Decimal

import pytest

from scripts.poc.arq191_codex_guard import (
    AppServerProtocol, BudgetGuard, AJUSTES_AHORRO, CONTEXT_WINDOW, GuardError,
    STOP_AT, Usage, ajustes_del_usuario, cerrar_grupo, codex_command, preparar_codex_home,
    start_local_app_server,
)
PRICES = {"input": Decimal("0.10"), "cached": Decimal("0.01"),
          "cache_write": Decimal("0.25"), "output": Decimal("0.50")}


def usage(i=0, cached=0, write=0, out=0, reasoning=0):
    return {"inputTokens": i, "cachedInputTokens": cached,
            "cacheWriteInputTokens": write, "outputTokens": out,
            "reasoningOutputTokens": reasoning, "totalTokens": i + out}


def event(raw, method="thread/tokenUsage/updated"):
    return {"jsonrpc": "2.0", "method": method,
            "params": {"threadId": "th-1", "turnId": "tu-1",
                       "tokenUsage": {"total": raw}}}


def test_cost_cache_and_reasoning_are_accounted_once():
    u = Usage.parse(usage(i=1_000_000, cached=200_000, write=100_000,
                          out=100_000, reasoning=40_000))
    assert u.cost(PRICES) == Decimal("0.147")
    assert u.cost(PRICES) * 1_000_000 == (700_000 * PRICES["input"] + 200_000 * PRICES["cached"] +
                        100_000 * PRICES["cache_write"] + 100_000 * PRICES["output"])


def test_repeated_cumulative_snapshots_are_not_double_counted():
    g = BudgetGuard(PRICES)
    raw = usage(i=10_000, cached=3_000, out=1_000, reasoning=500)
    assert not g.update(raw)
    cost = g.cost
    assert not g.update(raw)
    assert g.cost == cost


def test_limit_triggers_single_interrupt_with_headroom():
    assert STOP_AT == Decimal("0.172")
    p = AppServerProtocol(BudgetGuard(PRICES), "th-1", "tu-1")
    # 560k output tokens cost $0.28, above STOP_AT and below CAP; snapshots use cumulative totals.
    raw = usage(out=560_000, reasoning=100_000)
    req = p.consume(event(raw))
    assert req == {"jsonrpc": "2.0", "id": 1, "method": "turn/interrupt",
                   "params": {"threadId": "th-1", "turnId": "tu-1"}}
    assert p.consume(event(raw)) is None


@pytest.mark.parametrize("raw", [None, {}, usage(i=-1),
    {**usage(i=1), "extra": 1, "totalTokens": 99}, {**usage(i=2, cached=3)}])
def test_unknown_missing_or_invalid_usage_fails_closed(raw):
    with pytest.raises(GuardError):
        BudgetGuard(PRICES).update(raw)


def test_unknown_notification_is_ignored_but_unknown_request_and_thread_fail_closed():
    p = AppServerProtocol(BudgetGuard(PRICES), "th-1", "tu-1")
    assert p.consume({"method": "turn/started", "params": {}}) is None
    assert p.consume({"method": "item/started", "params": {}}) is None
    assert p.consume({"method": "future/event"}) is None
    with pytest.raises(GuardError):
        p.consume({"id": 9, "method": "future/request"})
    e = event(usage())
    e["params"]["threadId"] = "other"
    with pytest.raises(GuardError):
        p.consume(e)


def test_usage_decrease_and_server_error_fail_closed():
    g = BudgetGuard(PRICES)
    g.update(usage(i=100, out=10))
    with pytest.raises(GuardError):
        g.update(usage(i=90, out=10))
    with pytest.raises(GuardError):
        AppServerProtocol(BudgetGuard(PRICES), "th-1", "tu-1").consume(
            {"method": "turn/failed", "params": {"error": "simulated"}})


def test_interrupted_event_is_accepted_and_unknown_usage_shape_is_rejected():
    p = AppServerProtocol(BudgetGuard(PRICES), "th-1", "tu-1")
    assert p.consume({"method": "turn/completed", "params": {
        "threadId": "th-1", "turn": {"id": "tu-1", "status": "interrupted", "items": []}}}) is None
    e = event(usage())
    e["params"]["tokenUsage"] = {}
    with pytest.raises(GuardError):
        p.consume(e)


def test_cache_write_counter_omission_uses_schema_default_zero():
    raw = usage(i=5, cached=2, out=1)
    del raw["cacheWriteInputTokens"]
    assert Usage.parse(raw).cache_write == 0


def test_context_is_explicit_and_reserves_a_maximum_response():
    assert CONTEXT_WINDOW == 128_000
    assert "model_context_window=128000" in codex_command()
    assert STOP_AT + 2 * Decimal(CONTEXT_WINDOW) * PRICES["output"] / 1_000_000 == Decimal("0.30")


def test_command_disables_connectors_and_plugins():
    cmd = codex_command()
    for funcion in ("apps", "plugins", "computer_use", "browser_use"):
        assert cmd[cmd.index(funcion) - 1] == "--disable"


def test_only_model_settings_are_inherited(tmp_path):
    (tmp_path / "config.toml").write_text(
        'model = "m"\nmodel_reasoning_effort = "high"\nnotify = ["x"]\n[mcp_servers.a]\ncommand = "x"\n',
        encoding="utf-8")
    assert ajustes_del_usuario(tmp_path) == ["-c", 'model="m"', "-c", 'model_reasoning_effort="high"']
    assert ajustes_del_usuario(tmp_path / "no-existe") == []
    (tmp_path / "config.toml").write_text("esto no es toml", encoding="utf-8")
    with pytest.raises(GuardError):
        ajustes_del_usuario(tmp_path)


def test_factory_codex_home_only_has_the_login(tmp_path):
    origen = tmp_path / "personal"
    (origen / "rules").mkdir(parents=True)
    (origen / "rules" / "default.rules").write_text("allow", encoding="utf-8")
    (origen / "config.toml").write_text("", encoding="utf-8")
    (origen / "auth.json").write_text("{}", encoding="utf-8")
    casa = preparar_codex_home(tmp_path / "casa", origen)
    assert sorted(p.name for p in casa.iterdir()) == ["auth.json", "config.toml"]
    # El config.toml es el de la factoría (claves de ahorro), no el personal.
    assert (casa / "config.toml").read_text(encoding="utf-8").splitlines() == [
        f"{clave} = {valor}" for clave, valor in AJUSTES_AHORRO.items()]
    assert (casa / "auth.json").resolve() == (origen / "auth.json").resolve()


def test_real_process_uses_clean_home_and_leaves_nothing_behind(tmp_path):
    origen, bin_ = tmp_path / "personal", tmp_path / "bin"
    origen.mkdir()
    bin_.mkdir()
    (origen / "auth.json").write_text("{}", encoding="utf-8")
    falso = bin_ / "codex"
    # Un nieto que sobreviviría al cierre y más stderr del que cabe en una tubería
    falso.write_text("#!/bin/sh\nsleep 60 &\necho \"$! $CODEX_HOME\"\nhead -c 300000 /dev/zero | tr '\\0' x >&2\n"
                     "echo fin\ncat >/dev/null\n", encoding="utf-8")
    falso.chmod(0o755)
    proceso = start_local_app_server({"PATH": f"{bin_}:/usr/bin:/bin", "CODEX_HOME": str(origen)})
    nieto, casa = proceso.stdout.readline().split()
    assert proceso.stdout.readline() == "fin\n"
    assert casa != str(origen) and Path(casa).is_dir()
    proceso.stdin.close()
    cerrar_grupo(proceso)
    assert not Path(casa).exists() and (origen / "auth.json").exists()
    for _ in range(50):
        try:
            os.kill(int(nieto), 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        pytest.fail("el proceso nieto sigue vivo")


def test_json_lines_emits_interrupt_request():
    p = AppServerProtocol(BudgetGuard(PRICES), "th-1", "tu-1")
    line = json.dumps(event(usage(out=560_000, reasoning=20_000)))
    from scripts.poc.arq191_codex_guard import read_events
    end = json.dumps({"method": "turn/completed", "params": {
        "threadId": "th-1", "turn": {"id": "tu-1", "status": "interrupted"}}})
    assert list(read_events([line, end], p))[0]["method"] == "turn/interrupt"


def test_stream_eof_without_interruption_is_rejected():
    from scripts.poc.arq191_codex_guard import read_events
    p = AppServerProtocol(BudgetGuard(PRICES), "th-1", "tu-1")
    stream = read_events([json.dumps(event(usage(out=560_000)))], p)
    assert next(stream)["method"] == "turn/interrupt"
    with pytest.raises(GuardError):
        next(stream)
