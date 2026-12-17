import json
from decimal import Decimal

import pytest

from scripts.poc.arq191_codex_guard import (
    AppServerProtocol, BudgetGuard, CONTEXT_WINDOW, GuardError, PRICES,
    STOP_AT, Usage, codex_command,
)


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
    assert u.cost() == Decimal("0.147")
    assert u.cost() == (700_000 * PRICES["input"] + 200_000 * PRICES["cached"] +
                        100_000 * PRICES["cache_write"] + 100_000 * PRICES["output"])


def test_repeated_cumulative_snapshots_are_not_double_counted():
    g = BudgetGuard()
    raw = usage(i=10_000, cached=3_000, out=1_000, reasoning=500)
    assert not g.update(raw)
    cost = g.cost
    assert not g.update(raw)
    assert g.cost == cost


def test_limit_triggers_single_interrupt_with_headroom():
    assert STOP_AT == Decimal("0.28")
    p = AppServerProtocol(BudgetGuard(), "th-1", "tu-1")
    # 560k output tokens cost $0.28; snapshots use cumulative totals.
    raw = usage(out=560_000, reasoning=100_000)
    req = p.consume(event(raw))
    assert req == {"jsonrpc": "2.0", "id": 1, "method": "turn/interrupt",
                   "params": {"threadId": "th-1", "turnId": "tu-1"}}
    assert p.consume(event(raw)) is None


@pytest.mark.parametrize("raw", [None, {}, usage(i=-1),
    {**usage(i=1), "extra": 1}, {**usage(i=2, cached=3)}])
def test_unknown_missing_or_invalid_usage_fails_closed(raw):
    with pytest.raises(GuardError):
        BudgetGuard().update(raw)


def test_unknown_event_and_unknown_thread_fail_closed():
    p = AppServerProtocol(BudgetGuard(), "th-1", "tu-1")
    assert p.consume({"method": "turn/started", "params": {}}) is None
    assert p.consume({"method": "item/started", "params": {}}) is None
    with pytest.raises(GuardError):
        p.consume({"method": "future/event"})
    e = event(usage())
    e["params"]["threadId"] = "other"
    with pytest.raises(GuardError):
        p.consume(e)


def test_usage_decrease_and_server_error_fail_closed():
    g = BudgetGuard()
    g.update(usage(i=100, out=10))
    with pytest.raises(GuardError):
        g.update(usage(i=90, out=10))
    with pytest.raises(GuardError):
        AppServerProtocol(BudgetGuard(), "th-1", "tu-1").consume(
            {"method": "turn/failed", "params": {"error": "simulated"}})


def test_interrupted_event_is_accepted_and_unknown_usage_shape_is_rejected():
    p = AppServerProtocol(BudgetGuard(), "th-1", "tu-1")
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
    assert CONTEXT_WINDOW == 20_000
    cmd = codex_command()
    assert cmd[-2:] == ["-c", "model_context_window=20000"]
    assert Decimal(CONTEXT_WINDOW) * PRICES["output"] == Decimal("0.01")
    assert STOP_AT + Decimal("0.02") == Decimal("0.30")


def test_json_lines_emits_interrupt_request():
    p = AppServerProtocol(BudgetGuard(), "th-1", "tu-1")
    line = json.dumps(event(usage(out=560_000, reasoning=20_000)))
    from scripts.poc.arq191_codex_guard import read_events
    end = json.dumps({"method": "turn/completed", "params": {
        "threadId": "th-1", "turn": {"id": "tu-1", "status": "interrupted"}}})
    assert list(read_events([line, end], p))[0]["method"] == "turn/interrupt"


def test_stream_eof_without_interruption_is_rejected():
    from scripts.poc.arq191_codex_guard import read_events
    p = AppServerProtocol(BudgetGuard(), "th-1", "tu-1")
    stream = read_events([json.dumps(event(usage(out=560_000)))], p)
    assert next(stream)["method"] == "turn/interrupt"
    with pytest.raises(GuardError):
        next(stream)
