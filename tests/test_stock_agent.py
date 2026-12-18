"""Stock analysis: indicators, the agent pipeline, the model provider and the pages.

No network and no model calls: prices, figures and the model are all fakes."""
import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from stocktracker.market.board_prices import last_close_day
from stocktracker.setup_symbols import FALLBACK_SYMBOLS
from stocktracker.stock_agent import agent, fundamentals, indicators
from stocktracker.stock_agent.llm import claude, claude_code, get_provider

from test_onboarding import env, pages  # noqa: F401  (fixtures)

NOW = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)  # Monday, after the close
SYMBOLS = {"RELIANCE": {"name": "Reliance Industries Limited", "sector": "Energy"}}
INFO = {"trailingPE": 21.15, "returnOnEquity": 0.0876, "debtToEquity": 44.3,
        "dividendYield": 0.47, "marketCap": 17_000_000_000_000, "priceToBook": float("nan"),
        "financialCurrency": "INR", "sector": "Energy"}
QUARTERS = [{"end": "2026-09-30", "revenue": 2_500_000_000_000, "net_income": None}]
ANSWER = {"rating": "Neutral", "summary": "Costs $1.", "reasons": ["P/E 21"], "strengths": [],
          "risks": [], "data_gaps": ["P/B"], "trend_comment": "Above both averages."}


def closes(values, end=date(2026, 12, 7)):
    """Consecutive weekdays ending on `end`."""
    days, day = [], end
    while len(days) < len(values):
        if day.weekday() < 5:
            days.append(day.isoformat())
        day -= timedelta(days=1)
    return dict(zip(reversed(days), values))


def rising(symbols, start, end):
    return {s: closes([100 + i for i in range(300)], end) for s in symbols}


def info(symbol):
    return INFO, QUARTERS


class Model:
    name, model = "fake", "fake-1"
    agreement = "I understand"

    def __init__(self, answer=ANSWER, missing=None):
        self.answer, self.why, self.calls = answer, missing, []

    def missing(self):
        return self.why

    def notice(self, stocks):
        return f"This uses plan usage: {stocks} stock(s)."

    def cost(self, usage, model=None):
        return 0.03

    def analyse(self, system, data, schema):
        self.calls.append(data)
        return self.answer, {"input_tokens": 100, "output_tokens": 50, "model": self.model}


def run(db, model, **kw):
    return agent.run(db, "RELIANCE", SYMBOLS, model,
                     **{"now": NOW, "price_downloader": rising, "info_downloader": info, **kw})


# --- Indicators -----------------------------------------------------------------

def test_rising_prices_are_a_strong_trend():
    found = indicators.compute(closes([100 + i for i in range(300)]))
    assert found["trend_rating"] == "Strong"
    assert (found["price"], found["sma50"], found["sma200"]) == (399, 374.5, 299.5)
    assert found["from_high_pct"] == 0 and found["rsi14"] == 100
    assert found["last_cross"] is None  # above all along


def test_falling_prices_are_a_weak_trend():
    found = indicators.compute(closes([400 - i for i in range(300)]))
    assert found["trend_rating"] == "Weak" and found["vs_sma200_pct"] < 0


def test_a_turn_up_is_dated_as_a_golden_cross():
    found = indicators.compute(closes([300 - i for i in range(250)] + [50 + 4 * i for i in range(150)]))
    assert found["last_cross"]["type"] == "golden"


def test_short_history_has_no_rating():
    found = indicators.compute(closes([10.0] * 120))
    assert found["trend_rating"] == "Not enough data"
    assert found["sma200"] is None and found["sma50"] == 10
    assert indicators.compute({})["trend_rating"] == "Not enough data"


@pytest.mark.parametrize("price,sma50,sma200,slope,rating", [
    (120, 110, 100, 1.0, "Strong"),
    (120, 110, 100, -1.0, "Neutral"),   # the 200 DMA is falling
    (105, 110, 100, 1.0, "Neutral"),    # under the 50 DMA
    (90, 95, 100, -1.0, "Weak"),
    (90, 105, 100, 1.0, "Neutral"),
])
def test_trend_rules(price, sma50, sma200, slope, rating):
    assert indicators.trend_rating(price, sma50, sma200, slope)[0] == rating


# --- Fundamentals ----------------------------------------------------------------

def test_figures_are_scaled_and_gaps_stay_empty():
    found = fundamentals.fetch("RELIANCE", info)
    m = found["metrics"]
    assert (m["roe_pct"], m["debt_to_equity"], m["dividend_yield_pct"]) == (8.76, 0.44, 0.47)
    assert m["market_cap_cr"] == 1_700_000 and m["price_to_book"] is None
    assert found["quarters"] == [{"quarter_end": "2026-09-30", "revenue_cr": 250000.0,
                                  "net_income_cr": None}]


def test_no_figures_at_all_is_none():
    assert fundamentals.fetch("X", lambda s: ({"marketCap": 1e9}, [])) is None


# --- The pipeline ------------------------------------------------------------------

def test_analysis_is_saved_and_reused(env):  # noqa: F811
    _, db = env
    model = Model()
    first = run(db, model)
    assert first["status"] == "done"
    record = db.latest_analysis("RELIANCE")
    assert (record["rating"], record["cost_usd"], record["input_tokens"]) == ("Neutral", 0.03, 100)
    assert record["close_day"] == "2026-12-07" and record["result"] == ANSWER
    assert model.calls[0]["price_indicators"]["trend_rating"] == "Strong"

    assert run(db, model)["status"] == "cached" and len(model.calls) == 1
    assert run(db, model, force=True)["status"] == "done" and len(model.calls) == 2
    later = run(db, model, now=NOW + timedelta(days=1))  # a newer close
    assert later["status"] == "done" and len(model.calls) == 3


def test_only_public_figures_are_sent(env):  # noqa: F811
    _, db = env
    model = Model()
    run(db, model)
    assert set(model.calls[0]) == {
        "symbol", "company", "market_cap_category", "sector", "industry", "fundamentals",
        "statement_currency", "recent_quarters", "price_indicators"}


def test_no_paid_call_without_figures_or_key(env):  # noqa: F811
    _, db = env
    model = Model()
    assert run(db, model, info_downloader=lambda s: ({}, []))["status"] == "skipped"

    def offline(symbol):
        raise ConnectionError("offline")

    assert "offline" in run(db, model, info_downloader=offline)["message"]
    assert run(db, Model(missing="no key"))["message"] == "no key"
    assert model.calls == [] and db.latest_analysis("RELIANCE") is None


def test_a_bad_answer_is_not_saved(env):  # noqa: F811
    _, db = env
    outcome = run(db, Model({**ANSWER, "rating": "Great"}))
    assert outcome["status"] == "error" and db.latest_analysis("RELIANCE") is None


def test_prices_download_once_per_close_and_failures_are_retried(env):  # noqa: F811
    _, db = env
    calls = []

    def yahoo(symbols, start, end):
        calls.append(start)
        return rising(symbols, start, end)

    def down(*args):
        raise ConnectionError("offline")

    assert "offline" in agent.price_history(db, "RELIANCE", NOW, down)[1]
    found, error = agent.price_history(db, "RELIANCE", NOW, yahoo)
    assert error is None and len(found) == 300
    agent.price_history(db, "RELIANCE", NOW, yahoo)
    assert len(calls) == 1 and (last_close_day(NOW) - calls[0]).days == agent.HISTORY_DAYS


# --- The Claude provider -----------------------------------------------------------

class FakeClient:
    def __init__(self, stop="end_turn"):
        self.stop, self.sent = stop, None
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.sent = kwargs
        return SimpleNamespace(
            stop_reason=self.stop, model=kwargs["model"],
            content=[SimpleNamespace(type="thinking"),
                     SimpleNamespace(type="text", text=json.dumps(ANSWER))],
            usage=SimpleNamespace(input_tokens=2000, output_tokens=1000))


def test_claude_request_and_cost():
    client = FakeClient()
    provider = claude.ClaudeProvider(client=client)
    answer, usage = provider.analyse("system", {"symbol": "X"}, agent.ANSWER_SCHEMA)
    assert answer == ANSWER and provider.cost(usage) == pytest.approx(0.028)
    assert client.sent["model"] == "claude-opus-5-5" and client.sent["fallbacks"] == "default"
    assert client.sent["output_config"]["format"]["schema"] == agent.ANSWER_SCHEMA


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_claude_unusable_answers_raise(stop):
    with pytest.raises(RuntimeError):
        claude.ClaudeProvider(client=FakeClient(stop)).analyse("s", {}, {})


def test_provider_settings(monkeypatch):
    assert get_provider().name == "claude_code" and get_provider().model == ""
    monkeypatch.setenv("ANALYSIS_PROVIDER", "claude")
    assert "ANTHROPIC_API_KEY" in get_provider().missing()
    monkeypatch.setenv("ANALYSIS_MODEL", "claude-haiku-5-5")
    assert get_provider().model == "claude-haiku-5-5"
    monkeypatch.setenv("ANALYSIS_PROVIDER", "other")
    with pytest.raises(ValueError):
        get_provider()


# --- The Claude Code provider ------------------------------------------------------

def cli(monkeypatch, stdout="", status=None, error=None):
    """A fake `claude` command; returns the calls made to it."""
    calls = []

    def fake(args, stdin=""):
        calls.append((args, stdin))
        if error:
            raise error
        out = json.dumps(status) if args[1:3] == ["auth", "status"] else stdout
        return SimpleNamespace(stdout=out, stderr="", returncode=0)

    monkeypatch.setattr(claude_code, "find_cli", lambda: "claude")
    monkeypatch.setattr(claude_code, "run_cli", fake)
    return calls


REPLY = {"is_error": False, "structured_output": ANSWER,
         "usage": {"input_tokens": 2, "cache_creation_input_tokens": 1000, "output_tokens": 50},
         "modelUsage": {"claude-sonnet-5-5": {"outputTokens": 50}}}


def test_claude_code_runs_without_tools_and_reads_the_answer(monkeypatch):
    calls = cli(monkeypatch, json.dumps(REPLY))
    provider = claude_code.ClaudeCodeProvider()
    answer, usage = provider.analyse("system", {"symbol": "X"}, agent.ANSWER_SCHEMA)
    assert answer == ANSWER and provider.cost(usage) is None
    assert usage == {"input_tokens": 1002, "output_tokens": 50, "model": "claude-sonnet-5-5"}
    args, stdin = calls[0]
    assert args[args.index("--tools") + 1] == "" and "--safe-mode" in args
    assert "--model" not in args and json.loads(stdin) == {"symbol": "X"}


@pytest.mark.parametrize("stdout", [
    "not json",
    json.dumps({"is_error": True, "result": "usage limit reached"}),
    json.dumps({"is_error": False, "result": "no structured answer"}),
])
def test_claude_code_failures_raise(monkeypatch, stdout):
    cli(monkeypatch, stdout)
    with pytest.raises(RuntimeError):
        claude_code.ClaudeCodeProvider("opus").analyse("s", {}, {})


def test_claude_code_needs_a_plan_sign_in(monkeypatch):
    assert "not found" in claude_code.ClaudeCodeProvider().missing()
    cli(monkeypatch, status={"loggedIn": True, "authMethod": "claude.ai"})
    assert claude_code.ClaudeCodeProvider().missing() is None
    cli(monkeypatch, status={"loggedIn": True, "authMethod": "api_key"})
    assert "not signed in with a Claude plan" in claude_code.ClaudeCodeProvider().missing()
    cli(monkeypatch, status={"loggedIn": False})
    assert claude_code.ClaudeCodeProvider().missing()


def test_claude_code_gets_no_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("CLAUDE_CODE_SIMPLE", "1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "x")
    env = claude_code._environment()
    assert "ANTHROPIC_API_KEY" not in env and "CLAUDE_CODE_SIMPLE" not in env
    assert env["CLAUDE_CONFIG_DIR"] == "x"


# --- Pages ------------------------------------------------------------------------

@pytest.fixture
def analysis_page(pages, monkeypatch):  # noqa: F811
    """The analysis page for RELIANCE, with fake prices and figures."""
    import streamlit as st

    from stocktracker.market import prices as market_prices
    monkeypatch.setattr(market_prices, "download_closes", rising)
    monkeypatch.setattr(fundamentals, "download", info)
    st.cache_data.clear()
    open_page, db = pages

    def open_stock(symbol="RELIANCE"):
        at = open_page("ui/stock_analysis.py")
        at.query_params["symbol"] = symbol
        return at.run()

    return open_stock, db


def test_analysis_page_is_free_to_view(analysis_page):
    open_stock, db = analysis_page
    at = open_stock()
    assert not at.exception
    assert [h.value for h in at.subheader] == [
        "Price and moving averages", "Company figures", "Fundamental analysis"]
    assert any("Not analysed yet" in i.value for i in at.info)
    assert db.latest_analysis("RELIANCE") is None


def test_unknown_symbol_asks_for_a_stock(analysis_page):
    open_stock, _ = analysis_page
    at = open_stock("NOPE")
    assert not at.exception and not at.subheader


def test_run_needs_claude_code_and_a_confirmation(analysis_page):
    open_stock, db = analysis_page
    at = open_stock()
    at.button(key="analyse_open").click().run()
    assert any("usage limits" in w.value for w in at.warning)
    assert any("`claude` command was not found" in e.value for e in at.error)
    assert at.button(key="analyse_run").disabled
    assert db.latest_analysis("RELIANCE") is None


def test_confirmed_run_shows_the_verdict(analysis_page, monkeypatch):
    model = Model()
    monkeypatch.setattr("ui.run_analysis.get_provider", lambda: model)  # the page module is cached
    open_stock, db = analysis_page
    at = open_stock()
    at.button(key="analyse_open").click().run()
    assert at.button(key="analyse_run").disabled and model.calls == []
    # AppTest reruns the whole page, not just the dialog, so keep the dialog open by hand.
    at.checkbox(key="analyse_agree").check()
    at.button(key="analyse_open").click()
    at.run()
    assert not at.button(key="analyse_run").disabled
    at.button(key="analyse_open").click()
    at.button(key="analyse_run").click()
    at.run()
    assert not at.exception
    assert len(model.calls) == 1 and db.latest_analysis("RELIANCE")["rating"] == "Neutral"


def test_board_offers_analysis_for_ticked_rows_only(pages):  # noqa: F811
    open_page, _ = pages
    at = open_page("ui/stock_board.py")
    button = at.button(key="analyse_open")
    assert button.disabled and button.label.endswith("(0)")


# --- Verdict banners ----------------------------------------------------------------

def saved(rating):
    return {"symbol": "RELIANCE", "created_at": "2026-12-07T14:00:00+00:00", "close_day": "2026-12-07",
            "price_date": "2026-12-07", "provider": "fake", "model": "fake-1", "rating": rating,
            "result": {**ANSWER, "rating": rating}, "data": {}, "input_tokens": 1,
            "output_tokens": 1, "cost_usd": None}


@pytest.mark.parametrize("rating,box,text", [
    ("Strong", "success", "Fundamentals: Invest"),
    ("Neutral", "info", "Fundamentals: Neutral"),
    ("Weak", "error", "Fundamentals: Don't invest"),
])
def test_fundamental_banner_colour(analysis_page, rating, box, text):
    open_stock, db = analysis_page
    db.save_analysis(saved(rating))
    at = open_stock()
    assert any(text in b.value and "07 Dec 2026" in b.value for b in getattr(at, box))


def test_banners_before_an_analysis(analysis_page):
    open_stock, _ = analysis_page
    at = open_stock()
    assert any("Price trend: Invest" in b.value for b in at.success)  # the fake prices rise
    assert any("Fundamentals: Not analysed" in m.value for m in at.markdown)


# --- The paged board ------------------------------------------------------------------

def test_ticks_on_other_pages_are_kept():
    from ui.common import merge_ticks
    assert merge_ticks(["A"], ["C", "D"], ["D"]) == ["A", "D"]
    assert merge_ticks(["A", "D"], ["C", "D"], []) == ["A"]
    assert merge_ticks(["D", "A"], ["C", "D"], ["D", "C"]) == ["D", "A", "C"]


@pytest.fixture
def long_board(pages):  # noqa: F811
    """The board with 30 stocks."""
    open_page, db = pages
    names = [s for s in sorted(FALLBACK_SYMBOLS) if s.isalpha() and s != "BSE"][:30]  # BSE: jargon
    now = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    db.save_tweets([{"id": str(i), "handle": "A", "text": f"${s}", "source": "apify",
                     "kind": "post", "thread_id": str(i), "created_at": now, "url": "u"}
                    for i, s in enumerate(names)], [], {})
    return lambda **state: open_page("ui/stock_board.py", **state)


def table(at):
    return at.dataframe[0].value


def test_board_shows_one_page_at_a_time(long_board):
    at = long_board()
    assert list(table(at)["Rank"]) == list(range(1, 21))
    at.session_state["board_page"] = 2
    at.run()
    assert list(table(at)["Rank"]) == list(range(21, 31))
    at.selectbox(key="board_page_size").set_value(50).run()
    assert list(table(at)["Rank"]) == list(range(1, 31))


def test_ticks_survive_paging_and_clear(long_board):
    first = table(long_board())["Symbol"]
    names = [first.iloc[i].split("#")[1] for i in (0, 1)]
    at = long_board(board_ticked=names)
    at.session_state["board_page"] = 2
    at.run()
    assert at.button(key="analyse_open").label.endswith("(2)")
    assert any(all(n in m.value for n in names) for m in at.markdown)
    at.button(key="board_clear").click().run()
    assert at.button(key="analyse_open").label.endswith("(0)")


def test_thread_posts_are_shown_as_plain_text(pages):  # noqa: F811
    open_page, db = pages
    now = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    hostile = "$BEL ![x](https://example.invalid/p.png) [safe](https://example.invalid)"
    db.save_tweets([{"id": str(i), "handle": "A", "text": text, "source": "apify", "kind": "post",
                     "thread_id": "t", "created_at": now, "url": "u"}
                    for i, text in enumerate([hostile, "more"], start=1)], [], {})
    at = open_page("ui/stock_board.py", board_ticked=["BEL"])
    assert hostile in [t.value for t in at.text]
    assert not any("example.invalid" in e.value for e in [*at.info, *at.markdown])


@pytest.mark.parametrize("origin,page,name", [
    (None, "ui/stock_board.py", "XStock Board"),
    ("x", "ui/stock_board.py", "XStock Board"),
    ("youtube", "ui/youtube_board.py", "YouTube Board"),
    ("master", "ui/master_board.py", "Master Board"),
    ("nonsense", "ui/stock_board.py", "XStock Board"),
])
def test_analysis_page_links_back_to_the_board_it_came_from(analysis_page, origin, page, name):
    open_stock, _ = analysis_page
    at = open_stock()
    if origin:
        at.query_params["from"] = origin
        at.run()
    assert not at.exception
    assert [l.label for l in at.page_link][:1] == [f"Back to {name}"]
