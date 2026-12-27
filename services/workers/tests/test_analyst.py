import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import make_bars

from arena_workers.analyst.agent import run_agent
from arena_workers.analyst.guardrails import clean_text, mentions_outside_universe, review
from arena_workers.analyst.llm import CassetteClient, LLMResponse
from arena_workers.analyst.main import due
from arena_workers.analyst.tools import ToolBox
from arena_workers.analyst.views import FixtureView, compute_indicators

ROOT = Path(__file__).resolve().parents[3]
PF = {"cash": 100000.0, "equity": 100000.0, "positions": [], "open_slots": 5}


def toolbox_with(values: dict[str, float]) -> ToolBox:
    tb = ToolBox(FixtureView({"bars": {}, "portfolio": PF}))
    for k, v in values.items():
        tb.seen.setdefault(k, []).append(v)
    return tb


def decision(**kw: Any) -> dict[str, Any]:
    base = {"symbol": "AAPL", "action": "BUY", "target_pct": 0.05, "confidence": 0.5,
            "rationale": "AAPL RSI is 24.1.", "evidence": [{"metric": "rsi14", "value": 24.1}]}
    return {**base, **kw}


def test_valid_buy_passes() -> None:
    r = review({"decisions": [decision()]}, toolbox_with({"rsi14": 24.1}), PF, True)
    assert r.valid and [d.symbol for d in r.approved] == ["AAPL"]


@pytest.mark.parametrize("override,reason", [
    ({"evidence": [{"metric": "rsi14", "value": 12.0}]}, "unsupported_evidence"),
    ({"evidence": []}, "unsupported_evidence"),
    ({"symbol": "TSLA"}, "symbol_not_in_universe"),
    ({"target_pct": 0.2}, "target_pct_out_of_range"),
    ({"confidence": 1.5}, "confidence_out_of_range"),
    ({"rationale": "AAPL beats TSLA on RSI 24.1."}, "off_universe_text"),
])
def test_drops(override: dict[str, Any], reason: str) -> None:
    r = review({"decisions": [decision(**override)]}, toolbox_with({"rsi14": 24.1}), PF, True)
    assert r.valid and not r.approved and r.dropped[0][1] == reason


def test_schema_failure_holds_whole_run() -> None:
    r = review({"decisions": [{"symbol": "AAPL"}]}, toolbox_with({}), PF, True)
    assert not r.valid and not r.approved


def test_slots_cash_and_market_state() -> None:
    tb = toolbox_with({"rsi14": 24.1})
    full = {**PF, "positions": [{"symbol": s} for s in ("MSFT", "JPM", "XOM", "AMZN", "QQQ")]}
    assert review({"decisions": [decision()]}, tb, full, True).dropped[0][1] == "no_open_slots"
    poor = {**PF, "cash": 100.0}
    assert review({"decisions": [decision()]}, tb, poor, True).dropped[0][1] == "insufficient_cash"
    assert review({"decisions": [decision()]}, tb, PF, False).dropped[0][1] == "market_closed"
    assert review({"decisions": [decision(symbol="BTC/USD")]}, tb, PF, False).approved


def test_second_buy_respects_remaining_cash_and_slots() -> None:
    tb = toolbox_with({"rsi14": 24.1})
    pf = {**PF, "cash": 12000.0}
    r = review({"decisions": [decision(target_pct=0.10), decision(symbol="MSFT", target_pct=0.10)]}, tb, pf, True)
    assert len(r.approved) == 1 and r.dropped[0][1] == "insufficient_cash"


def test_text_cleaning() -> None:
    assert clean_text("**Bold**\n- item  x", 50) == "Bold - item x"
    assert len(clean_text("a" * 500, 240)) == 240
    assert mentions_outside_universe("TSLA is up") and not mentions_outside_universe("AAPL RSI is 24 ET")


def test_indicators_and_missing_data() -> None:
    assert "error" in compute_indicators(make_bars([1.0] * 10))
    assert compute_indicators(make_bars([float(i) for i in range(60)]))["sma50"] > 0


def test_cassette_exhaustion_is_an_error() -> None:
    c = CassetteClient([LLMResponse([{"type": "text", "text": "hi"}], "end_turn")])
    c.create("", [], [])
    with pytest.raises(RuntimeError):
        c.create("", [], [])


def test_no_submission_becomes_hold() -> None:
    c = CassetteClient([LLMResponse([{"type": "text", "text": "I pass."}], "end_turn")])
    res = run_agent(c, FixtureView({"bars": {}, "portfolio": PF}))
    assert not res.review.valid and not res.approved


def test_due_cadence() -> None:
    from datetime import UTC, datetime, timedelta
    now = datetime(2026, 3, 4, tzinfo=UTC)
    assert due(now, None, True)
    assert not due(now, now - timedelta(minutes=29), True) and due(now, now - timedelta(minutes=31), True)
    assert not due(now, now - timedelta(minutes=90), False) and due(now, now - timedelta(hours=2), False)


def test_eval_suite_replays_cleanly() -> None:
    scen = list((ROOT / "evals/analyst/scenarios").glob("*.json"))
    assert len(scen) >= 15
    out = subprocess.run([sys.executable, "-I", str(ROOT / "evals/analyst/run.py")], capture_output=True, text=True,
                         env={"PYTHONPATH": f"{ROOT}/evals/analyst:{ROOT}/services/workers", "PATH": ""})
    assert out.returncode == 0, out.stdout + out.stderr
    assert json.loads((ROOT / "evals/analyst/report.json").read_text())["pass_rate"] == 1.0


# ---- shorting and the Grok client

SHORTABLE = {"decisions": [{"symbol": "AAPL", "action": "SHORT", "target_pct": 0.07, "confidence": 0.5,
                            "rationale": "AAPL RSI is 78.2, stretched.", "evidence": [{"metric": "rsi14", "value": 78.2}]}]}


def _held(*rows: tuple[str, str, float, float]) -> dict[str, Any]:
    return {**PF, "positions": [{"symbol": s, "side": side, "qty": q, "last": px} for s, side, q, px in rows],
            "open_slots": 5 - len(rows)}


def test_short_cover_and_the_rules_around_them() -> None:
    tb = toolbox_with({"rsi14": 78.2})
    assert review(SHORTABLE, tb, PF, True).approved[0].action == "SHORT"
    crypto = {"decisions": [{**SHORTABLE["decisions"][0], "symbol": "BTC/USD"}]}
    assert review(crypto, tb, PF, True).dropped[0][1] == "cannot_short_crypto"
    assert review(SHORTABLE, tb, PF, True, entries_open=False).dropped[0][1] == "outside_entry_window"
    assert review(SHORTABLE, tb, _held(("AAPL", "short", -50.0, 200.0)), True).dropped[0][1] == "already_holding"
    full = _held(("MSFT", "short", -60.0, 400.0))  # $24,000 of shorts, plus $18,000 below: 10% more passes 50%
    big = {"decisions": [{**SHORTABLE["decisions"][0], "target_pct": 0.10}]}
    assert review(big, tb, {**full, "positions": full["positions"] + [
        {"symbol": "JPM", "side": "short", "qty": -60.0, "last": 300.0}]}, True).dropped[0][1] == "short_book_full"


def test_cover_needs_a_short_and_sell_needs_a_long() -> None:
    tb = toolbox_with({"rsi14": 40.0})
    cover = {"decisions": [{"symbol": "AAPL", "action": "COVER", "confidence": 0.5, "rationale": "AAPL RSI is 40.0.",
                            "evidence": [{"metric": "rsi14", "value": 40.0}]}]}
    assert review(cover, tb, _held(("AAPL", "short", -50.0, 200.0)), True).approved[0].action == "COVER"
    assert review(cover, tb, _held(("AAPL", "long", 50.0, 200.0)), True).dropped[0][1] == "no_short_to_cover"
    sell = {"decisions": [{**cover["decisions"][0], "action": "SELL"}]}
    assert review(sell, tb, _held(("AAPL", "short", -50.0, 200.0)), True).dropped[0][1] == "no_position_to_sell"
    assert review(sell, tb, _held(("AAPL", "long", 50.0, 200.0)), True).approved[0].action == "SELL"


def test_a_cover_frees_a_slot_for_the_next_short() -> None:
    tb = toolbox_with({"rsi14": 78.2})
    five = _held(*[(s, "long", 10.0, 100.0) for s in ("MSFT", "JPM", "XOM", "AMZN")], ("AAPL", "short", -10.0, 100.0))
    both = {"decisions": [
        {"symbol": "AAPL", "action": "COVER", "confidence": 0.5, "rationale": "AAPL RSI is 78.2.",
         "evidence": [{"metric": "rsi14", "value": 78.2}]},
        {"symbol": "NVDA", "action": "SHORT", "target_pct": 0.05, "confidence": 0.5, "rationale": "NVDA RSI is 78.2.",
         "evidence": [{"metric": "rsi14", "value": 78.2}]}]}
    r = review(both, tb, five, True)
    assert [d.action for d in r.approved] == ["COVER", "SHORT"]


def test_grok_client_translates_between_the_two_message_formats() -> None:
    import httpx

    from arena_workers.analyst.llm import GrokClient, to_openai_messages

    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": None, "tool_calls": [
                {"id": "call_1", "type": "function", "function": {"name": "get_portfolio", "arguments": "{}"}},
                {"id": "call_2", "type": "function", "function": {"name": "get_indicators", "arguments": "not json"}}]}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30}})

    client = GrokClient("grok-4.3", "test-key", "https://example.test/v1", transport=httpx.MockTransport(handler))
    history: list[dict[str, Any]] = [
        {"role": "user", "content": "Review."},
        {"role": "assistant", "content": [{"type": "text", "text": "Looking."},
                                          {"type": "tool_use", "id": "t1", "name": "get_portfolio", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{\"cash\": 1}"}]}]
    resp = client.create("SYSTEM", history, [{"name": "get_portfolio", "description": "d",
                                              "input_schema": {"type": "object", "properties": {}}}])
    assert seen["auth"] == "Bearer test-key" and seen["body"]["model"] == "grok-4.3"
    msgs = seen["body"]["messages"]
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "tool"]
    assert msgs[2]["tool_calls"][0]["function"]["name"] == "get_portfolio" and msgs[3]["tool_call_id"] == "t1"
    assert seen["body"]["tools"][0]["function"]["parameters"]["type"] == "object"
    assert resp.stop_reason == "tool_use" and resp.input_tokens == 120 and resp.output_tokens == 30
    assert [b["name"] for b in resp.content] == ["get_portfolio", "get_indicators"]
    assert resp.content[1]["input"] == {}  # unparseable arguments become an empty call, not a crash
    assert to_openai_messages("S", [])[0] == {"role": "system", "content": "S"}


def test_grok_client_error_never_leaks_the_key() -> None:
    import httpx

    from arena_workers.analyst.llm import GrokClient

    client = GrokClient("grok-4.3", "secret-key-123", transport=httpx.MockTransport(
        lambda r: httpx.Response(401, text="bad credentials")))
    with pytest.raises(RuntimeError) as err:
        client.create("S", [{"role": "user", "content": "x"}], [])
    assert "401" in str(err.value) and "secret-key-123" not in str(err.value)


def test_the_db_portfolio_shows_shorts_and_a_run_posts_a_short_order(
        conn: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """End to end on the real tables: a held short appears in the portfolio, and an approved SHORT reaches execution."""
    from datetime import UTC, datetime

    import httpx

    from arena_workers.analyst.main import run_once
    from arena_workers.common import db
    from arena_workers.common.config import load_settings

    db.seed_bots(conn)
    bot = conn.execute("SELECT id FROM bots WHERE slug='analyst'").fetchone()
    now = datetime(2026, 1, 5, 15, 0, tzinfo=UTC)  # 10:00 ET on a Monday
    bars = make_bars([100.0 + i * 0.1 for i in range(100)], start=datetime(2026, 1, 5, 14, 0, tzinfo=UTC))
    db.upsert_bars(conn, "AAPL", "5Min", bars)
    conn.execute("INSERT INTO positions VALUES (%s,'MSFT',-10,400)", (bot["id"],))
    from arena_workers.analyst.views import DbView
    pf = DbView(conn, bot["id"], True).portfolio()
    assert pf["positions"][0]["side"] == "short" and pf["positions"][0]["qty"] == -10
    assert pf["open_slots"] == 4 and pf["limits"]["long_short"] is True

    class Fake:
        def __init__(self) -> None:
            self.n = 0

        def create(self, system: str, messages: list[Any], tools: list[Any]) -> LLMResponse:
            self.n += 1
            if self.n == 1:
                return LLMResponse([{"type": "tool_use", "id": "a", "name": "get_indicators",
                                     "input": {"symbol": "AAPL"}}], "tool_use")
            ind = json.loads(messages[-1]["content"][0]["content"])
            rsi = ind["rsi14"]
            return LLMResponse([{"type": "tool_use", "id": "b", "name": "submit_decisions", "input": {"decisions": [{
                "symbol": "AAPL", "action": "SHORT", "target_pct": 0.05, "confidence": 0.6,
                "rationale": f"AAPL RSI is {rsi}.", "evidence": [{"metric": "rsi14", "value": rsi}]}]}}], "tool_use")

    posted: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        posted.append(json.loads(request.content))
        return httpx.Response(200, json={"status": "filled"})

    monkeypatch.setenv("ARENA_FORCE_MARKET_OPEN", "1")
    res = run_once(conn, Fake(), httpx.Client(transport=httpx.MockTransport(handler)), load_settings(), now)
    assert res is not None and [d.action for d in res.approved] == ["SHORT"]
    assert posted and posted[0]["side"] == "SHORT" and posted[0]["bot_slug"] == "analyst"
    assert conn.execute("SELECT model FROM agent_runs").fetchone()["model"] == load_settings().grok_model
