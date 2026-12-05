"""Tests for the backtest: trading-day alignment, horizon returns, cooldown, scorecards,
price caching, and the historical sync (all offline: fake prices, fake Apify)."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

import apify_fetcher
import backtest
import fetcher
import storage
from setup_symbols import FALLBACK_SYMBOLS, build_symbols
from test_tracker import XSearch, tw

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)   # Saturday 5 Dec 2026, 17:30 IST
TODAY = date(2026, 12, 5)
HOLIDAYS = {date(2026, 11, 24), date(2026, 1, 26)}


@pytest.fixture(scope="module")
def symbols():
    return build_symbols(FALLBACK_SYMBOLS)


def calendar(start: date, end: date, holidays=HOLIDAYS) -> list[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5 and d not in holidays:
            days.append(d)
        d += timedelta(days=1)
    return days


def closes(start=date(2025, 11, 1), end=date(2026, 12, 4), base=100.0, step=1.0) -> dict[str, float]:
    """One close per NSE session; rises by `step` each session."""
    return {d.isoformat(): base + i * step for i, d in enumerate(calendar(start, end))}


def post(pid, handle, text, created: datetime, source="apify"):
    return {"id": pid, "handle": handle, "text": text, "created_at": created.isoformat(),
            "url": f"https://x.com/{handle}/status/{pid}", "source": source}


def ist(y, m, d, hh=10, mm=0) -> datetime:
    """A time in India, as UTC."""
    return datetime(y, m, d, hh, mm, tzinfo=backtest.IST).astimezone(timezone.utc)


# =============================================================================
# 1. Weekend / holiday tweets roll forward to the next session's close
# =============================================================================
def test_entry_uses_same_day_close_on_a_trading_day():
    c = backtest.Closes(closes())
    status, day, price = backtest.entry_point(c, date(2026, 11, 18), TODAY)  # Wednesday
    assert (status, day) == ("ok", date(2026, 11, 18))
    assert price == closes()["2026-11-18"]


@pytest.mark.parametrize("tweet_day, entry_day", [
    (date(2026, 11, 14), date(2026, 11, 16)),   # Saturday -> Monday
    (date(2026, 11, 15), date(2026, 11, 16)),   # Sunday -> Monday
    (date(2026, 11, 24), date(2026, 11, 25)),   # NSE holiday (Tuesday) -> Wednesday
    (date(2026, 1, 24), date(2026, 1, 27)),     # Saturday before a Monday holiday -> Tuesday
])
def test_weekend_and_holiday_tweets_roll_to_next_session(tweet_day, entry_day):
    c = backtest.Closes(closes())
    status, day, price = backtest.entry_point(c, tweet_day, TODAY)
    assert status == "ok" and day == entry_day and price == closes()[entry_day.isoformat()]


def test_tweet_day_is_the_indian_calendar_day():
    # 20:00 UTC Friday = 01:30 IST Saturday: entry is Monday's close, not Friday's.
    assert backtest.ist_day("2026-11-13T20:00:00+00:00") == date(2026, 11, 14)
    c = backtest.Closes(closes())
    assert backtest.entry_point(c, backtest.ist_day("2026-11-13T20:00:00+00:00"), TODAY)[1] == date(2026, 11, 16)


def test_entry_pending_until_next_session_closes_and_no_data_for_unlisted():
    c = backtest.Closes(closes())               # last close Fri 4 Dec
    assert backtest.entry_point(c, TODAY, TODAY)[0] == "pending"           # Saturday tweet
    assert backtest.entry_point(backtest.Closes({}), date(2026, 11, 18), TODAY)[0] == "no_data"
    listed_later = backtest.Closes(closes(start=date(2026, 6, 1)))
    assert backtest.entry_point(listed_later, date(2026, 3, 2), TODAY)[0] == "no_data"


# =============================================================================
# 2. Returns at every horizon, Pending when the horizon hasn't elapsed
# =============================================================================
def test_returns_across_all_horizons_and_pending():
    prices = {"RELIANCE": closes()}
    old = {"handle": "A", "symbol": "RELIANCE", "tweet_day": "2025-12-01", "created_at": "x"}
    recent = {"handle": "A", "symbol": "RELIANCE", "tweet_day": "2026-10-01", "created_at": "y"}
    r_old, r_new = backtest.evaluate_calls([old, recent], prices, TODAY)

    by_day = closes()
    entry = by_day["2025-12-01"]                                    # Monday, a session
    assert r_old["entry_date"] == "2025-12-01" and r_old["entry_price"] == entry
    expected_dates = {                                              # entry + offset, rolled forward
        "7D": "2025-12-08",    # Monday
        "14D": "2025-12-15",   # Monday
        "1M": "2025-12-31",    # Wednesday
        "3M": "2026-03-02",    # Sun 1 Mar -> Mon 2 Mar
        "6M": "2026-05-30",    # Sat 30 May... rolls below
        "1Y": "2026-12-01",    # Tuesday
    }
    expected_dates["6M"] = "2026-06-01"                             # Sat 30 May -> Mon 1 Jun
    for label, offset in backtest.HORIZONS:
        assert r_old[f"{label}_status"] == "ok"
        assert r_old[f"{label}_date"] == expected_dates[label], label
        exit_ = by_day[expected_dates[label]]
        assert r_old[f"{label}_price"] == exit_
        assert r_old[f"{label}_return"] == pytest.approx((exit_ - entry) / entry * 100)

    # Entry 1 Oct 2026: 7D..1M are done, 3M (30 Dec) / 6M / 1Y are still in the future.
    assert [r_new[f"{lb}_status"] for lb, _ in backtest.HORIZONS] == \
        ["ok", "ok", "ok", "pending", "pending", "pending"]
    assert r_new["3M_return"] is None and r_new["1Y_price"] is None


def test_return_formula_and_negative_returns():
    assert backtest.pct_return(200, 250) == pytest.approx(25.0)
    assert backtest.pct_return(200, 150) == pytest.approx(-25.0)
    falling = {d: 500 - i for i, d in enumerate(closes())}
    row = backtest.evaluate_calls([{"handle": "A", "symbol": "X", "tweet_day": "2026-06-01",
                                    "created_at": "z"}], {"X": falling}, TODAY)[0]
    assert row["7D_return"] < 0 and row["1M_return"] < row["7D_return"]


def test_forward_target_pending_when_its_session_has_not_closed():
    c = backtest.Closes(closes())                          # last close Fri 4 Dec
    # Entry Fri 27 Nov + 7 = Fri 4 Dec: closed -> ok.  Entry Mon 30 Nov + 7 = Mon 7 Dec -> future.
    assert backtest.forward_point(c, date(2026, 11, 27), 7, TODAY)[0] == "ok"
    assert backtest.forward_point(c, date(2026, 11, 30), 7, TODAY)[0] == "pending"
    # Target is today (Saturday): the next session hasn't happened -> pending, not "no data".
    assert backtest.forward_point(c, date(2026, 11, 28), 7, TODAY)[0] == "pending"
    # A suspended stock with no prices for weeks after the target -> no_data.
    gap = backtest.Closes({k: v for k, v in closes().items() if not "2026-03-01" <= k <= "2026-04-30"})
    assert backtest.forward_point(gap, date(2026, 2, 2), 30, TODAY)[0] == "no_data"


# =============================================================================
# 3. Cooldown: repeat mentions within 7 days are follow-ups, not new calls
# =============================================================================
def test_cooldown_dedup(symbols):
    posts = [
        post("1", "A", "$RELIANCE breakout, buy above 1450", ist(2026, 11, 2)),
        post("2", "A", "Reliance Industries still strong, adding", ist(2026, 11, 4)),    # +2 days
        post("3", "A", "#RELIANCE target hit soon", ist(2026, 11, 8, 9)),                # +6d23h
        post("4", "A", "RELIANCE fresh breakout again", ist(2026, 11, 10)),              # +8 days: new call
        post("5", "B", "$RELIANCE looks good", ist(2026, 11, 3)),                        # other handle
        post("6", "A", "$BEL and $RELIANCE", ist(2026, 11, 5)),                          # BEL: own call
    ]
    calls = backtest.extract_calls(posts, symbols, ["A", "B"])
    a_rel = [c for c in calls if c["handle"] == "A" and c["symbol"] == "RELIANCE"]
    assert [c["tweet_id"] for c in a_rel] == ["1", "4"]
    assert [f["tweet_id"] for f in a_rel[0]["follow_ups"]] == ["2", "6", "3"]
    assert a_rel[1]["follow_ups"] == []
    assert [(c["handle"], c["symbol"], c["tweet_id"]) for c in calls
            if (c["handle"], c["symbol"]) != ("A", "RELIANCE")] == [("B", "RELIANCE", "5"), ("A", "BEL", "6")]
    # Cooldown counts from the call, not the last follow-up: a daily mention makes a new call weekly.
    daily = [post(f"d{i}", "A", "$INFY", ist(2026, 10, 1) + timedelta(days=i)) for i in range(15)]
    assert [c["tweet_id"] for c in backtest.extract_calls(daily, symbols, ["A"])] == ["d0", "d7", "d14"]


def test_bullish_filter_untracked_handles_and_window(symbols):
    posts = [post("1", "A", "Buy $RELIANCE, target 1600", ist(2026, 11, 2)),
             post("2", "A", "Reliance Industries AGM today", ist(2026, 11, 20)),
             post("3", "Z", "$RELIANCE buy", ist(2026, 11, 2)),               # untracked handle
             post("4", "A", "$INFY breakout", ist(2025, 1, 2))]               # outside window
    since = NOW - timedelta(days=365)
    assert [c["tweet_id"] for c in backtest.extract_calls(posts, symbols, ["A"], since=since)] == ["1", "2"]
    assert [c["tweet_id"] for c in backtest.extract_calls(posts, symbols, ["A"], since=since,
                                                          bullish_only=True)] == ["1"]
    assert backtest.is_bullish("Accumulating on dips. CMP 420") and not backtest.is_bullish("AGM today")


# =============================================================================
# 4. Scorecards
# =============================================================================
def row(handle, sym, **rets):
    r = {"handle": handle, "symbol": sym, "tweet_day": "2026-01-05", "entry_status": "ok"}
    for label, _ in backtest.HORIZONS:
        v = rets.get(label)
        r[f"{label}_return"] = v
        r[f"{label}_status"] = "ok" if v is not None else "pending"
    return r


def test_scorecard_win_rate_average_median_best_worst():
    rows = [row("A", "RELIANCE", **{"7D": 10.0, "1M": 20.0, "3M": -5.0}),
            row("A", "INFY", **{"7D": -4.0, "1M": 2.0, "3M": 15.0}),
            row("A", "BEL", **{"7D": 0.0, "1M": 5.0}),
            row("A", "TCS", **{"7D": 6.0}),
            row("B", "HAL", **{"7D": -1.0})]
    card = backtest.scorecard(rows)
    h7 = card["A"]["horizons"]["7D"]
    assert h7["calls"] == 4
    assert h7["win_rate"] == pytest.approx(50.0)          # 10 and 6 win; 0 is not a win
    assert h7["avg"] == pytest.approx(3.0) and h7["median"] == pytest.approx(3.0)
    assert h7["best"]["symbol"] == "RELIANCE" and h7["worst"] == {
        "symbol": "INFY", "return": -4.0, "tweet_day": "2026-01-05"}
    m1 = card["A"]["horizons"]["1M"]
    assert (m1["calls"], m1["median"], m1["pending"]) == (3, 5.0, 1)
    assert card["A"]["horizons"]["1Y"] == {**card["A"]["horizons"]["1Y"], "calls": 0, "avg": None,
                                           "win_rate": None, "pending": 4}
    # Short run = mean of the 7D/14D/1M averages (14D has none): (3 + 9) / 2; long run = 3M only.
    assert card["A"]["short_run_avg"] == pytest.approx(6.0)
    assert card["A"]["long_run_avg"] == pytest.approx(5.0) and card["A"]["edge"] == "short run"
    assert card["B"]["horizons"]["7D"]["win_rate"] == 0.0
    comp = {r["handle"]: r for r in backtest.comparison(card)}
    assert comp["A"]["7D_avg"] == pytest.approx(3.0) and comp["A"]["1M_win_rate"] == pytest.approx(100.0)
    assert comp["B"]["6M_win_rate"] is None


# =============================================================================
# Prices: batch download once, then the SQLite cache
# =============================================================================
class FakeYahoo:
    def __init__(self, data):
        self.data, self.calls = data, []

    def __call__(self, symbols, start, end):
        self.calls.append((list(symbols), start, end))
        return {s: self.data[s] for s in symbols if s in self.data}


def test_prices_downloaded_once_then_cached(tmp_path):
    db = storage.SqliteStorage(tmp_path / "t.db")
    yahoo = FakeYahoo({"RELIANCE": closes(), "BEL": closes(base=50)})
    rep = backtest.ensure_prices(db, ["RELIANCE", "BEL", "NOPE"], date(2026, 1, 5), TODAY, downloader=yahoo)
    assert rep["requested"] == 3 and rep["missing"] == ["NOPE"] and rep["error"] is None
    assert yahoo.calls == [(["BEL", "NOPE", "RELIANCE"], date(2025, 12, 29), TODAY)]  # one batch, 7-day lead
    assert db.load_prices(["BEL"])["BEL"]["2026-01-05"] == closes(base=50)["2026-01-05"]

    rep = backtest.ensure_prices(db, ["RELIANCE", "BEL", "NOPE"], date(2026, 1, 5), TODAY, downloader=yahoo)
    assert rep["requested"] == 0 and len(yahoo.calls) == 1                           # all cached
    backtest.ensure_prices(db, ["BEL"], date(2025, 12, 1), TODAY, downloader=yahoo)  # earlier start
    assert yahoo.calls[-1][0] == ["BEL"] and len(yahoo.calls) == 2
    backtest.ensure_prices(db, ["BEL"], date(2026, 1, 5), TODAY, downloader=yahoo, force=True)
    assert len(yahoo.calls) == 3


def test_price_download_failure_is_reported_not_raised(tmp_path):
    db = storage.SqliteStorage(tmp_path / "t.db")

    def down(*a):
        raise ConnectionError("Yahoo unreachable")
    rep = backtest.ensure_prices(db, ["RELIANCE"], date(2026, 1, 5), TODAY, downloader=down)
    assert "Yahoo unreachable" in rep["error"] and db.price_fetches() == {}


# =============================================================================
# End to end (no Apify, no Yahoo)
# =============================================================================
@pytest.fixture
def project(tmp_path, symbols):
    (tmp_path / "handles.md").write_text("- @A\n- @B\n", encoding="utf-8")
    (tmp_path / "nse_symbols.json").write_text(json.dumps(symbols), encoding="utf-8")
    return tmp_path, storage.SqliteStorage(tmp_path / "data" / "tracker.db")


def test_run_backtest_on_stored_tweets(project):
    path, db = project
    db.backtest().save_tweets([
        post("1", "A", "$RELIANCE breakout", ist(2025, 12, 6, 20)),   # Saturday night IST
        post("2", "A", "$RELIANCE again", ist(2025, 12, 8)),           # follow-up
        post("3", "B", "Buy #BEL", ist(2026, 11, 30)),
    ], [], {})
    # Dashboard tweets are a separate set: the backtest never reads them.
    db.save_tweets([post("9", "A", "$INFY breakout", ist(2026, 11, 2))], [], {})
    yahoo = FakeYahoo({"RELIANCE": closes(), "BEL": closes(base=50, step=-0.1)})
    res = backtest.run_backtest("fetched", days=365, store=db, handles_path=path / "handles.md",
                                symbols_path=path / "nse_symbols.json", now=NOW, downloader=yahoo)
    assert res["today"] == "2026-12-05" and res["prices"]["requested"] == 2
    rel = next(c for c in res["calls"] if c["symbol"] == "RELIANCE")
    assert rel["entry_date"] == "2025-12-08" and len(rel["follow_ups"]) == 1
    assert rel["1Y_status"] == "pending"                       # 8 Dec 2026 hasn't come yet
    assert rel["6M_return"] > 0
    bel = next(c for c in res["calls"] if c["symbol"] == "BEL")
    assert bel["entry_date"] == "2026-11-30" and bel["7D_status"] == "pending"
    assert {r["handle"] for r in res["comparison"]} == {"A", "B"}
    assert "INFY" not in {c["symbol"] for c in res["calls"]}
    assert res["scorecard"]["A"]["horizons"]["6M"]["win_rate"] == 100.0
    assert backtest.default_dataset(db) == "fetched"

    only_b = backtest.run_backtest("fetched", handle="b", days=365, store=db,
                                   handles_path=path / "handles.md",
                                   symbols_path=path / "nse_symbols.json", now=NOW, downloader=yahoo)
    assert [c["handle"] for c in only_b["calls"]] == ["B"] and len(yahoo.calls) == 1  # cached


def test_demo_history_dataset_is_deterministic_and_never_stored(project):
    path, db = project
    yahoo = FakeYahoo({s: closes() for s, _ in __import__("tracker")._SEED_STOCKS})
    kw = dict(days=365, store=db, handles_path=path / "handles.md",
              symbols_path=path / "nse_symbols.json", now=NOW, downloader=yahoo)
    a, b = backtest.run_backtest("demo", **kw), backtest.run_backtest("demo", **kw)
    assert a["calls"] and [c["tweet_id"] for c in a["calls"]] == [c["tweet_id"] for c in b["calls"]]
    assert a["dataset_label"].startswith("Demo") and db.load_tweets()["posts"] == []
    assert all(c["source"] == "demo_history" for c in a["calls"])
    assert a["scorecard"]["A"]["horizons"]["7D"]["calls"] > 0


# =============================================================================
# Historical sync (fake Apify): fills back to the lookback, respects the cap
# =============================================================================
def test_history_sync_backfills_to_lookback_within_cap(project):
    path, db = project
    (path / "handles.md").write_text("- @A\n", encoding="utf-8")
    # 120 tweets, one every ~3 days over the past year.
    tweets = [tw(f"a{i}", "A", "$RELIANCE note", 1 + i * 73) for i in range(120)]
    client = XSearch(tweets)
    plan = fetcher.backtest_plan(days=365, max_tweets_per_handle=300, handles_path=path / "handles.md",
                                store=db, now=NOW)
    # Up to: 13 month-sized slices of the year + 6 extra full runs (300 / 50) for busy months.
    assert plan["handles"][0]["max_runs"] == 19 and plan["per_run"] == 50  # Free-plan cap per run

    rep = fetcher.run_backtest_fetch(days=365, max_tweets_per_handle=300, store=db, client=client,
                                   handles_path=path / "handles.md", now=NOW)
    assert rep["errors"] == 0 and rep["kind"] == "backtest"
    bt = db.backtest()
    assert bt.load_tweets()["coverage"]["a"]["since"] == "2025-12-05"    # whole year stored
    assert len(bt.load_tweets()["posts"]) == 120 and rep["new_posts"] == 120
    assert len(client.calls) == 13                                       # one run per ~month
    assert all(apify_fetcher.span_days(_term_range(c)) <= apify_fetcher.TRUSTED_SPAN_DAYS
               for c in client.calls)
    assert bt.list_runs()[-1]["kind"] == "backtest" and len(bt.list_runs()) == 1
    # Stored in the backtest tables only: the dashboard's tweets and runs are untouched.
    assert db.load_tweets()["posts"] == [] and db.load_tweets()["coverage"] == {}
    assert db.list_runs() == []

    # Running it again fetches only what's new, nothing older.
    again = XSearch(tweets)
    fetcher.run_backtest_fetch(days=365, store=db, client=again, handles_path=path / "handles.md", now=NOW)
    assert all("since:2026-12-04" in c["run_input"]["searchTerms"][0] for c in again.calls)


def test_history_sync_stops_at_per_handle_cap(project):
    path, db = project
    (path / "handles.md").write_text("- @A\n", encoding="utf-8")
    tweets = [tw(f"a{i}", "A", "$RELIANCE", 1 + i * 20) for i in range(400)]
    client = XSearch(tweets)
    rep = fetcher.run_backtest_fetch(days=365, max_tweets_per_handle=100, store=db, client=client,
                                   handles_path=path / "handles.md", now=NOW)
    assert rep["raw_items"] == 100 and len(client.calls) == 3   # 36 (a month) + 50 + 14
    assert db.backtest().load_tweets()["coverage"]["a"]["since"] > "2025-12-05"  # cap hit first


def _term_range(call) -> dict:
    """since/until of a fake Actor call's (single) search term."""
    term = call["run_input"]["searchTerms"][0]
    return {k: term.split(f"{k}:")[1].split()[0] for k in ("since", "until")}


class RecentOnly(XSearch):
    """Like the real Actor: a search spanning months quietly returns only the
    most recent 3 weeks of it."""

    def call(self, run_input=None, max_items=None, **kw):
        res = super().call(run_input, max_items)
        r = _term_range({"run_input": run_input})
        if apify_fetcher.span_days(r) > 40:
            cutoff = apify_fetcher.shift_day(r["until"], -21)
            self._current = [t for t in self._current if apify_fetcher._parse_any_dt(
                t["createdAt"]).strftime("%Y-%m-%d") >= cutoff]
        return res


def test_wide_search_cut_short_is_not_treated_as_complete(project):
    """The bug seen live: a 1-year search returned 3 weeks and the year was marked fetched."""
    path, db = project
    (path / "handles.md").write_text("- @A\n", encoding="utf-8")
    tweets = [tw(f"a{i}", "A", "$RELIANCE", 1 + i * 48) for i in range(150)]   # one per 2 days, ~10 months
    # Unsliced (as before the fix): the short answer only counts from its oldest tweet.
    fetcher.run_fetch(fetcher.FetchOptions(days=365, max_items=50), store=db.backtest(),
                      client=RecentOnly(tweets), handles_path=path / "handles.md", now=NOW)
    assert db.backtest().load_tweets()["coverage"]["a"]["since"] >= "2026-11-14"
    # Backtest fetch in month slices gets the whole history.
    client = RecentOnly(tweets)
    rep = fetcher.run_backtest_fetch(days=365, max_tweets_per_handle=1000, store=db, client=client,
                                     handles_path=path / "handles.md", now=NOW)
    stored = db.backtest().load_tweets()
    assert rep["errors"] == 0 and len(stored["posts"]) == 150
    assert stored["coverage"]["a"]["since"] == "2025-12-05"
    assert min(p["created_at"] for p in stored["posts"]) < "2026-02-15"   # ~300 days back


def test_quiet_months_do_not_stop_the_backfill(project):
    path, db = project
    (path / "handles.md").write_text("- @A\n", encoding="utf-8")
    # Tweets in the last month and ~8 months ago, nothing in between.
    tweets = [tw(f"n{i}", "A", "$BEL", 1 + i * 24) for i in range(10)] + \
             [tw(f"o{i}", "A", "$BEL", 24 * 240 + i * 24) for i in range(10)]
    client = XSearch(tweets)
    fetcher.run_backtest_fetch(days=365, max_tweets_per_handle=300, store=db, client=client,
                               handles_path=path / "handles.md", now=NOW)
    stored = db.backtest().load_tweets()
    assert len(stored["posts"]) == 20 and stored["coverage"]["a"]["since"] == "2025-12-05"


def test_plan_cap_marks_runs_cut_short_even_if_more_items_were_asked(project):
    """Free plan stops at 50 items although maxItems was 300: only the returned days count."""
    path, db = project
    (path / "handles.md").write_text("- @A\n", encoding="utf-8")

    class FreePlan(XSearch):
        def call(self, run_input=None, max_items=None, **kw):
            res = super().call(run_input, max_items)
            self._current = self._current[:50]
            return res

    tweets = [tw(f"a{i}", "A", "$RELIANCE", 1 + i * 2) for i in range(80)]
    fetcher.run_fetch(fetcher.FetchOptions(days=30, max_items=300), store=db, client=FreePlan(tweets),
                      handles_path=path / "handles.md", now=NOW)
    assert db.load_tweets()["coverage"]["a"]["since"] > "2026-11-05"   # not the whole 30 days


# =============================================================================
# Separate backtest tables, handle selection, configurable horizons
# =============================================================================
def test_backtest_scope_has_its_own_tables_and_shares_handle_ids(project):
    path, db = project
    db.sync_handles(["A", "B"])
    bt = db.backtest()
    assert bt.scope == "backtest" and db.scope == "dashboard"
    bt.save_tweets([post("1", "A", "$RELIANCE", ist(2026, 11, 2))], ["c1"],
                   {"a": {"since": "2026-01-01", "fetched_at": "2026-12-01T00:00:00+00:00"}})
    bt.append_run({"started_at": "x", "kind": "backtest"})
    assert db.load_tweets() == {**db.load_tweets(), "posts": [], "comment_ids": [], "coverage": {}}
    assert db.list_runs() == [] and len(bt.list_runs()) == 1
    counts = db.counts()
    assert (counts["tweets"], counts["bt_tweets"], counts["bt_comment_ids"], counts["bt_fetch_runs"]) == (0, 1, 1, 1)
    ids = {h["handle"]: h["id"] for h in db.list_handles()}
    assert {h["handle"]: h["id"] for h in bt.list_handles()} == ids
    a = next(h for h in bt.list_handles() if h["handle"] == "A")
    assert a["tweets"] == 1 and a["coverage_since"] == "2026-01-01"
    assert next(h for h in db.list_handles() if h["handle"] == "A")["tweets"] == 0
    # Raw Apify output for the backtest goes to its own folder.
    assert "backtest_raw" in str(bt.raw_dir) and bt.raw_dir != db.raw_dir
    # A dashboard save does not touch the backtest version.
    v = bt.tweets_version()
    db.save_tweets([post("2", "B", "$BEL", ist(2026, 11, 3))], [], {})
    assert bt.tweets_version() == v and len(bt.load_tweets()["posts"]) == 1


def test_backtest_fetch_only_selected_handles(project):
    path, db = project
    (path / "handles.md").write_text("- @A\n- @B\n", encoding="utf-8")
    tweets = [tw(f"a{i}", "A", "$RELIANCE", 1 + i * 600) for i in range(5)] + \
             [tw(f"b{i}", "B", "$BEL", 1 + i * 600) for i in range(5)]
    plan = fetcher.backtest_plan(days=30, handles=["B"], handles_path=path / "handles.md",
                                 store=db, now=NOW)
    assert [r["handle"] for r in plan["handles"]] == ["B"]
    assert fetcher.backtest_plan(days=30, handles=[], handles_path=path / "handles.md",
                                 store=db, now=NOW)["runs"] == 0
    client = XSearch(tweets)
    rep = fetcher.run_backtest_fetch(days=30, handles=["B"], store=db, client=client,
                                     handles_path=path / "handles.md", now=NOW)
    assert rep["handles"] == ["B"] and all("from:B" in c["run_input"]["searchTerms"][0]
                                           for c in client.calls)
    stored = db.backtest().load_tweets()
    assert {p["handle"] for p in stored["posts"]} == {"B"} and set(stored["coverage"]) == {"b"}
    # The dashboard still sees B as never fetched; the backtest sees only A as never fetched.
    assert [r["handle"] for r in fetcher.status(db.backtest(), path / "handles.md")["handles"]
            if not r["last_fetched"]] == ["A"]
    assert all(not r["last_fetched"] for r in fetcher.status(db, path / "handles.md")["handles"])


def test_parse_horizons_and_labels(monkeypatch):
    assert backtest.parse_horizons("30, 7,14;7") == (7, 14, 30)
    assert backtest.parse_horizons(["1M", "6m", "1Y", "21D"]) == (21, 30, 180, 365)
    assert [backtest.horizon_label(d) for d in (7, 30, 45, 90, 365, 730)] == \
        ["7D", "1M", "45D", "3M", "1Y", "2Y"]
    for bad in ("", "0", "abc", "-5"):
        with pytest.raises(ValueError):
            backtest.parse_horizons(bad)
    assert backtest.make_horizons() == backtest.HORIZONS                      # default set
    monkeypatch.setenv("BACKTEST_HORIZONS", "3,21,60")
    assert backtest.make_horizons() == (("3D", 3), ("21D", 21), ("2M", 60))
    monkeypatch.setenv("BACKTEST_HORIZONS", "nonsense")
    assert backtest.configured_horizon_days() == backtest.DEFAULT_HORIZON_DAYS
    assert backtest.split_runs(backtest.make_horizons([3, 30, 31, 90])) == (("3D", "1M"), ("31D", "3M"))


def test_custom_horizons_flow_through_evaluation_scorecard_and_comparison(project):
    path, db = project
    hz = backtest.make_horizons([3, 21])
    rows = backtest.evaluate_calls([{"handle": "A", "symbol": "X", "tweet_day": "2026-06-01",
                                     "created_at": "z"}], {"X": closes()}, TODAY, hz)
    assert rows[0]["3D_status"] == "ok" and rows[0]["21D_return"] > 0 and "7D_status" not in rows[0]
    card = backtest.scorecard(rows, hz)
    assert set(card["A"]["horizons"]) == {"3D", "21D"}
    assert card["A"]["short_run_avg"] is not None and card["A"]["long_run_avg"] is None
    comp = backtest.comparison(card, hz)[0]
    assert comp["21D_win_rate"] == 100.0 and "1M_avg" not in comp

    db.backtest().save_tweets([post("1", "A", "$RELIANCE buy", ist(2026, 6, 1))], [], {})
    res = backtest.run_backtest("fetched", days=365, store=db, handles_path=path / "handles.md",
                                symbols_path=path / "nse_symbols.json", now=NOW,
                                downloader=FakeYahoo({"RELIANCE": closes()}), horizons=[14, 120])
    assert [lb for lb, _ in res["horizons"]] == ["14D", "4M"]
    assert res["short_run"] == ("14D",) and res["long_run"] == ("4M",)
    assert res["calls"][0]["4M_status"] == "ok" and "1Y_status" not in res["calls"][0]


def test_usage_limit_stops_the_fetch_and_marks_nothing(project):
    """Seen live: the Actor 'succeeds' with 0 items once the Free plan's fair-use
    limit is hit. That must not be read as months without tweets."""
    path, db = project
    (path / "handles.md").write_text("- @A\n- @B\n", encoding="utf-8")

    class Limited(XSearch):
        def call(self, run_input=None, max_items=None, **kw):
            res = super().call(run_input, max_items)
            if len(self.calls) > 2:   # the limit hits on the 3rd run
                self._current = []
                res = {**res, "statusMessage": "Apify Free plan fair-use limit reached (0 items billed)."}
            return res

    tweets = [tw(f"a{i}", "A", "$RELIANCE", 1 + i * 24) for i in range(200)] + \
             [tw(f"b{i}", "B", "$BEL", 1 + i * 24) for i in range(50)]
    client = Limited(tweets)
    rep = fetcher.run_backtest_fetch(days=365, max_tweets_per_handle=1000, store=db, client=client,
                                     handles_path=path / "handles.md", now=NOW)
    cov = db.backtest().load_tweets()["coverage"]
    assert rep["limit_reached"] and rep["errors"] == 1 and "limit" in rep["error"]
    assert len(client.calls) == 3                      # stopped at once, B not attempted
    assert rep["skipped"] == ["B"] and "b" not in cov
    oldest = min(p["created_at"] for p in db.backtest().load_tweets()["posts"])
    assert cov["a"]["since"] == oldest[:10] or cov["a"]["since"] > "2026-09-01"  # only what came back
