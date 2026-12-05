"""Tests for the three components: view (tracker), fetch (fetcher/apify_fetcher), storage."""
import inspect
import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import apify_fetcher
import fetcher
import storage
import tracker
from setup_symbols import FALLBACK_SYMBOLS, build_symbols, clean_alias

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
EXPECTED_HANDLES = [
    "Abhi4Research", "SWINGSTOCKSWALA", "ArindamPramnk", "thebigbulldeals",
    "CAAshishDaluka", "vsvicky_", "BaluGorade",
]


@pytest.fixture(scope="module")
def symbols():
    return build_symbols(FALLBACK_SYMBOLS)


@pytest.fixture
def env(tmp_path, symbols):
    """A project in tmp_path: handles.md, nse_symbols.json, empty JSON storage."""
    def write_handles(handles):
        (tmp_path / "handles.md").write_text(
            "# Handles\n\n" + "\n".join(f"- https://x.com/{h}" for h in handles), encoding="utf-8")
    write_handles(EXPECTED_HANDLES)
    (tmp_path / "nse_symbols.json").write_text(json.dumps(symbols), encoding="utf-8")
    return SimpleNamespace(path=tmp_path, store=storage.SqliteStorage(tmp_path / "data" / "tracker.db"),
                           handles=tmp_path / "handles.md", write_handles=write_handles)


def view(env, days=7, dataset=None):
    return tracker.build_summary(days=days, dataset=dataset, handles_path=env.handles,
                                 symbols_path=env.path / "nse_symbols.json", store=env.store, now=NOW)


def fetch(env, client, **opts):
    return fetcher.run_fetch(fetcher.FetchOptions(**opts), store=env.store, client=client,
                             handles_path=env.handles, now=NOW)


def post(pid, handle, text, days_ago):
    """A stored real tweet."""
    return {
        "id": pid, "handle": handle, "text": text, "source": "apify", "kind": "post",
        "thread_id": pid, "created_at": (NOW - timedelta(days=days_ago)).isoformat(),
        "url": f"https://x.com/{handle}/status/{pid}",
    }


@pytest.fixture
def sample_posts():
    return [
        post("1", "Abhi4Research", "$RELIANCE breakout, CMP 1450 SL 1400", 1),
        post("2", "Abhi4Research", "Reliance Industries again, adding more", 2),   # same handle, dup
        post("3", "vsvicky_", "#RELIANCE and #BEL look strong", 2.5),
        post("4", "BaluGorade", "BEL near ATH, trail SL", 5),
        post("5", "CAAshishDaluka", "Infosys results solid", 6.5),
        post("6", "ArindamPramnk", "INFY weekly chart breakout", 10),
        post("7", "thebigbulldeals", "Bharat Electronics order win", 13),
        post("8", "SWINGSTOCKSWALA", "Old post on $TCS", 20),
        post("9", "someoneelse", "$RELIANCE from an untracked handle", 1),
    ]


# =============================================================================
# handles.md
# =============================================================================
def test_parse_handles_extracts_original_seven(tmp_path):
    f = tmp_path / "handles.md"
    f.write_text("# X Handles\n\n" + "\n".join(f"- https://x.com/{h}" for h in EXPECTED_HANDLES),
                 encoding="utf-8")
    assert tracker.parse_handles(f) == EXPECTED_HANDLES


def test_repo_handles_file_parses_cleanly():
    handles = tracker.parse_handles(tracker.HANDLES_PATH)
    assert handles, "handles.md should list at least one handle"
    assert len({h.lower() for h in handles}) == len(handles)
    assert all(re.fullmatch(r"[A-Za-z0-9_]{1,15}", h) for h in handles)


def test_parse_handles_all_formats(tmp_path):
    f = tmp_path / "handles.md"
    f.write_text(
        "# Handles\n\nSome prose line here.\n"
        "- https://x.com/Abhi4Research\n"
        "* https://twitter.com/SWINGSTOCKSWALA/\n"
        "@ArindamPramnk\n"
        "thebigbulldeals\n"
        "https://www.x.com/vsvicky_?s=20\n"
        "- @abhi4research\n",  # duplicate, different case
        encoding="utf-8",
    )
    assert tracker.parse_handles(f) == [
        "Abhi4Research", "SWINGSTOCKSWALA", "ArindamPramnk", "thebigbulldeals", "vsvicky_",
    ]


# =============================================================================
# symbol extraction
# =============================================================================
def test_clean_alias_strips_limited():
    assert clean_alias("Infosys Limited") == "Infosys"
    assert clean_alias("Dixon Technologies (India) Ltd.") == "Dixon Technologies"


def test_extracts_cashtag_hashtag_uppercase_and_alias(symbols):
    m = tracker.SymbolMatcher(symbols)
    assert m.extract("$infy and #TCS plus HDFCBANK") == {"INFY", "TCS", "HDFCBANK"}
    assert m.extract("Reliance Industries and Bharat Electronics") == {"RELIANCE", "BEL"}
    assert m.extract("M&M and BAJAJ-AUTO") == {"M&M", "BAJAJ-AUTO"}


def test_trading_jargon_excluded(symbols):
    m = tracker.SymbolMatcher(symbols)
    text = "IPO on NSE BSE, SEBI rules. RSI 65, EMA 50, ATH, CMP 100, SL 90, TGT 120. FII DII buying. #IPO $NSE"
    assert m.extract(text) == set()
    assert "BSE" in symbols and "BSE" not in m.extract("$BSE #BSE BSE")


def test_unknown_tickers_ignored(symbols):
    assert tracker.extract_symbols("$FOOBAR and XYZQ are not listed", symbols) == set()


# =============================================================================
# windowing
# =============================================================================
def test_default_window_is_seven_days(sample_posts):
    assert inspect.signature(tracker.build_summary).parameters["days"].default == 7
    assert inspect.signature(tracker.filter_posts_by_window).parameters["days"].default == 7
    assert fetcher.FetchOptions().days == 7
    ids = {p["id"] for p in tracker.filter_posts_by_window(sample_posts, now=NOW)}
    assert ids == {"1", "2", "3", "4", "5", "9"}


@pytest.mark.parametrize("days, expected", [
    (3, {"1", "2", "3", "9"}),
    (7, {"1", "2", "3", "4", "5", "9"}),
    (14, {"1", "2", "3", "4", "5", "6", "7", "9"}),
    (30, {"1", "2", "3", "4", "5", "6", "7", "8", "9"}),
])
def test_custom_windows(sample_posts, days, expected):
    assert {p["id"] for p in tracker.filter_posts_by_window(sample_posts, days, NOW)} == expected


def test_invalid_days_rejected(sample_posts):
    with pytest.raises(ValueError):
        tracker.filter_posts_by_window(sample_posts, 0, NOW)


# =============================================================================
# view component (tracker.build_summary): reads storage, never fetches
# =============================================================================
def test_unique_handles_deduplicated_and_written(env, sample_posts):
    env.store.save_tweets(sample_posts, [], {})
    summary = view(env, 7)

    written = json.loads(env.store.summary_bytes())
    assert written == summary
    assert written["lookback_days"] == 7 and "generated_at" in written
    assert written["dataset"] == "fetched"
    assert written["posts_scanned"] == 5  # untracked handle excluded

    board = {r["symbol"]: r for r in written["leaderboard"]}
    rel = board["RELIANCE"]
    assert rel["unique_handles"] == 2          # Abhi4Research twice counts once
    assert rel["total_mentions"] == 3
    assert rel["quoting_handles"] == ["Abhi4Research", "vsvicky_"]
    assert {p["id"] for p in rel["posts"]} == {"1", "2", "3"}
    assert board["BEL"]["unique_handles"] == 2
    assert board["INFY"]["unique_handles"] == 1
    assert "TCS" not in board
    assert written["leaderboard"][0]["rank"] == 1
    assert written["leaderboard"][0]["symbol"] == "RELIANCE"


def test_window_changes_leaderboard(env, sample_posts):
    env.store.save_tweets(sample_posts, [], {})
    b3 = {r["symbol"]: r for r in view(env, 3)["leaderboard"]}
    s14 = view(env, 14)
    b14 = {r["symbol"]: r for r in s14["leaderboard"]}
    assert set(b3) == {"RELIANCE", "BEL"} and b3["BEL"]["unique_handles"] == 1
    assert b14["BEL"]["unique_handles"] == 3 and b14["INFY"]["unique_handles"] == 2
    assert s14["lookback_days"] == 14


def test_handles_md_edits_apply_on_view_refresh(env, sample_posts):
    env.store.save_tweets(sample_posts, [], {})
    # Removed handle: its tweets stay stored but no longer count.
    env.write_handles([h for h in EXPECTED_HANDLES if h != "vsvicky_"])
    s = view(env, 7)
    board = {r["symbol"]: r for r in s["leaderboard"]}
    assert board["RELIANCE"]["quoting_handles"] == ["Abhi4Research"]
    assert "vsvicky_" not in s["tracked_handles"]
    assert any(p["id"] == "3" for p in env.store.load_tweets()["posts"])
    # Added handle without fetched tweets: reported, nothing invented.
    env.write_handles(EXPECTED_HANDLES + ["ThetaVegaCap"])
    s = view(env, 7)
    assert s["handles_without_data"] == ["ThetaVegaCap"]
    assert s["tracked_handles_count"] == 8 and s["generated_for"] == []


def test_view_never_fetches(env, sample_posts, monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "would-cost-money")

    def boom(*a, **k):
        raise AssertionError("the view must not fetch")
    monkeypatch.setattr(apify_fetcher, "fetch_posts", boom)
    monkeypatch.setattr(apify_fetcher, "fetch_by_ids", boom)
    env.store.save_tweets(sample_posts, [], {})
    assert view(env, 7)["unique_stocks"] > 0
    assert view(env, 7, dataset="demo")["unique_stocks"] > 0


def test_default_dataset_is_fetched_only_when_tweets_exist(env, sample_posts):
    assert view(env)["dataset"] == "demo"
    env.store.save_tweets(sample_posts, [], {})
    assert view(env)["dataset"] == "fetched"


def test_demo_dataset_without_snapshot_generates_posts(env):
    s = view(env, 30, dataset="demo")
    assert s["generated_for"] == EXPECTED_HANDLES
    assert s["unique_stocks"] > 0 and s["snapshot"] is None
    assert env.store.load_tweets()["posts"] == []  # demo data is never stored


def test_demo_dataset_uses_real_snapshot_time_shifted(env):
    env.write_handles(["Abhi4Research", "vsvicky_", "ThetaVegaCap"])
    fetched_at = NOW - timedelta(days=10)
    env.store.save_snapshot({
        "fetched_at": fetched_at.isoformat(),
        "handles": ["Abhi4Research", "vsvicky_"],  # ThetaVegaCap not in snapshot
        "posts": [
            {"id": "s1", "handle": "Abhi4Research", "text": "$RELIANCE breakout", "source": "apify",
             "created_at": (fetched_at - timedelta(days=1)).isoformat(), "url": "u1"},
            {"id": "s2", "handle": "vsvicky_", "text": "#BEL strong", "source": "apify",
             "created_at": (fetched_at - timedelta(days=20)).isoformat(), "url": "u2"},
        ],
    })
    s7 = view(env, 7, dataset="demo")
    assert s7["dataset_label"].endswith("real snapshot") and s7["snapshot"]["posts"] == 2
    assert s7["generated_for"] == ["ThetaVegaCap"]
    post_ = {r["symbol"]: r for r in s7["leaderboard"]}["RELIANCE"]["posts"][0]
    assert post_["source"] == "snapshot"
    assert post_["created_at"] == (NOW - timedelta(days=1)).isoformat()  # shifted by 10 days
    assert "vsvicky_" not in {h for r in s7["leaderboard"] for h in r["quoting_handles"]}
    assert "vsvicky_" in {h for r in view(env, 30, dataset="demo")["leaderboard"] for h in r["quoting_handles"]}


# =============================================================================
# storage
# =============================================================================
def sqlite(tmp_path):
    return storage.SqliteStorage(tmp_path / "tracker.db")


def test_sqlite_round_trip(tmp_path, sample_posts):
    db = sqlite(tmp_path)
    assert db.load_tweets()["posts"] == [] and db.list_runs() == [] and db.load_snapshot() is None
    thread = {**sample_posts[1], "kind": "thread_reply", "thread_id": "1", "in_reply_to_id": "1",
              "parent_missing": False, "original_created_at": "2026-11-01T00:00:00+00:00"}
    posts = [sample_posts[0], thread, {**sample_posts[2], "source": "seed"}]
    v0 = db.tweets_version()
    db.save_tweets(posts, ["c2", "c1", "c1"], {"abhi4research": {"since": "2026-11-28",
                                                              "fetched_at": "2026-12-05T10:00:00+00:00"}})
    data = db.load_tweets()
    assert [p["id"] for p in data["posts"]] == ["1", "2"]  # newest first, seed dropped
    assert data["posts"][1] == thread                         # every field round-trips
    assert data["comment_ids"] == ["c1", "c2"] and data["updated_at"]
    assert data["coverage"] == {"abhi4research": {"since": "2026-11-28",
                                                  "fetched_at": "2026-12-05T10:00:00+00:00"}}
    assert db.tweets_version() != v0
    db.save_tweets(posts[:1], [], {})  # replace-set
    assert [p["id"] for p in db.load_tweets()["posts"]] == ["1"] and db.load_tweets()["coverage"] == {}

    db.append_run({"started_at": "a", "options": {"days": 7}, "new_posts": 3})
    db.append_run({"started_at": "b"})
    assert [(r["started_at"], r["run_id"]) for r in db.list_runs()] == [("a", 1), ("b", 2)]
    db.save_snapshot({"fetched_at": "2026-12-01T00:00:00+00:00", "handles": ["Abhi4Research"],
                      "posts": sample_posts[:2]})
    snap = db.load_snapshot()
    assert snap["handles"] == ["Abhi4Research"] and [p["id"] for p in snap["posts"]] == ["1", "2"]
    db.write_summary({"x": 1})
    assert json.loads(db.summary_bytes()) == {"x": 1}
    assert db.save_raw([{"id": "r"}], "_h").startswith("apify_raw_") and db.load_raw() == [{"id": "r"}]
    assert db.counts() == {"handles": 1, "tweets": 1, "comment_ids": 0, "fetch_runs": 2,
                           "snapshot_posts": 2, "prices": 0,
                           "bt_tweets": 0, "bt_comment_ids": 0, "bt_fetch_runs": 0}


def test_handles_table_mirrors_handles_md(env, sample_posts):
    tracker.sync_handles(env.store, env.handles)
    ids = {h["handle"]: h["id"] for h in env.store.list_handles()}
    assert list(ids) == EXPECTED_HANDLES and list(ids.values()) == list(range(1, 8))
    env.store.save_tweets(sample_posts[:4], [], {})

    # Removed from handles.md: inactive, same id, tweets kept but not counted.
    env.write_handles([h for h in EXPECTED_HANDLES if h != "vsvicky_"] + ["NewOne"])
    s = view(env, 7)
    rows = {h["handle"]: h for h in env.store.list_handles()}
    assert rows["vsvicky_"]["active"] == 0 and rows["vsvicky_"]["removed_at"]
    assert rows["vsvicky_"]["tweets"] == 1 and rows["NewOne"]["id"] == 8
    assert "vsvicky_" not in {h for r in s["leaderboard"] for h in r["quoting_handles"]}
    assert [h["handle"] for h in env.store.list_handles(include_inactive=False)][-1] == "NewOne"

    # Back in the file (different case): same id, active again, display name updated.
    env.write_handles(EXPECTED_HANDLES[:5] + ["VSVICKY_"])
    tracker.sync_handles(env.store, env.handles)
    rows = {h["id"]: h for h in env.store.list_handles()}
    assert rows[ids["vsvicky_"]]["handle"] == "VSVICKY_" and rows[ids["vsvicky_"]]["active"] == 1
    assert len(rows) == 8


def test_query_tweets_filters(env, sample_posts):
    tracker.sync_handles(env.store, env.handles)
    env.store.save_tweets(sample_posts[:8], [], {})
    q = env.store.query_tweets
    assert len(q()) == 8
    assert [r["id"] for r in q(handles=["Abhi4Research"])] == ["1", "2"]
    assert q(handles=["Abhi4Research"])[0]["handle_id"] == 1
    assert q(handles=[]) == []
    since = (NOW - timedelta(days=3)).isoformat()
    assert {r["id"] for r in q(since=since)} == {"1", "2", "3"}
    assert {r["id"] for r in q(until=since)} == {"4", "5", "6", "7", "8"}
    assert [r["id"] for r in q(text="reliance")] == ["1", "2", "3"]  # case-insensitive
    assert q(kind="post") and q(kind="thread_reply") == []
    assert len(q(limit=2)) == 2


def test_json_store_migrates_into_sqlite_once(tmp_path, sample_posts):
    legacy = {"posts": sample_posts[:2] + [{**sample_posts[2], "source": "seed"}],
              "live_coverage": {"abhi4research": {"since": "2026-11-01",
                                                  "fetched_at": "2026-12-01T00:00:00+00:00"}},
              "comment_ids": ["c1"], "updated_at": "2026-12-01T00:00:00+00:00"}
    (tmp_path / "posts.json").write_text(json.dumps(legacy), encoding="utf-8")
    (tmp_path / "fetch_runs.json").write_text(json.dumps([{"started_at": "s"}]), encoding="utf-8")
    (tmp_path / "demo_snapshot.json").write_text(json.dumps(
        {"fetched_at": "2026-12-01T00:00:00+00:00", "posts": sample_posts[:3]}), encoding="utf-8")

    db = storage.get_storage(tmp_path)
    assert isinstance(db, storage.SqliteStorage) and db.db_path == tmp_path / "tracker.db"
    data = db.load_tweets()
    assert [p["id"] for p in data["posts"]] == ["1", "2"]
    assert data["comment_ids"] == ["c1"] and data["updated_at"] == "2026-12-01T00:00:00+00:00"
    assert data["coverage"]["abhi4research"]["since"] == "2026-11-01"
    assert [r["started_at"] for r in db.list_runs()] == ["s"]
    assert len(db.load_snapshot()["posts"]) == 3
    assert (tmp_path / "posts.json").exists()  # JSON kept as a backup

    db.save_tweets([], [], {})  # later changes are not overwritten by a second import
    assert storage.get_storage(tmp_path).load_tweets()["posts"] == []


def test_json_storage_still_reads_legacy_file(tmp_path, sample_posts):
    st_ = storage.JsonStorage(tmp_path)
    assert st_.load_tweets()["posts"] == [] and st_.list_runs() == [] and st_.load_snapshot() is None
    # Legacy posts.json: generated demo posts mixed in, old "live_coverage" key.
    legacy = {"posts": sample_posts[:2] + [{**sample_posts[2], "source": "seed"}],
              "live_coverage": {"abhi4research": {"since": "2026-11-01"}}, "comment_ids": ["c1"]}
    (tmp_path / "posts.json").write_text(json.dumps(legacy), encoding="utf-8")
    data = st_.load_tweets()
    assert [p["id"] for p in data["posts"]] == ["1", "2"]
    assert data["coverage"] == {"abhi4research": {"since": "2026-11-01"}}
    v1 = st_.tweets_version()
    st_.save_tweets(data["posts"], ["c1", "c2"], data["coverage"])
    assert st_.load_tweets()["comment_ids"] == ["c1", "c2"] and st_.tweets_version() != v1
    st_.append_run({"n": 1})
    st_.append_run({"n": 2})
    assert [r["n"] for r in st_.list_runs()] == [1, 2]
    name = st_.save_raw([{"id": "x"}], "_h")
    assert name.startswith("apify_raw_") and st_.load_raw() == [{"id": "x"}]


# =============================================================================
# Apify adapter (apify_fetcher): queries, normalisation, threads
# =============================================================================
class FakeApify:
    """Stands in for ApifyClient: client.actor(id).call(...) and client.dataset(id).iterate_items()."""

    def __init__(self, items=(), status="SUCCEEDED", exc=None, run_as_object=False, per_handle=None):
        self.items, self.status, self.exc, self.run_as_object = list(items), status, exc, run_as_object
        self.per_handle = per_handle  # {handle: items or Exception} for per-handle runs
        self.calls, self.actor_ids, self.dataset_ids = [], [], []
        self._current = self.items

    def actor(self, actor_id):
        self.actor_ids.append(actor_id)
        return self

    def call(self, run_input=None, max_items=None, **kwargs):
        if self.exc:
            raise self.exc
        self.calls.append({"run_input": run_input, "max_items": max_items})
        self._current = self.items
        if self.per_handle is not None and "searchTerms" in run_input:
            handle = re.search(r"from:(\S+)", run_input["searchTerms"][0]).group(1)
            got = self.per_handle.get(handle, [])
            if isinstance(got, Exception):
                raise got
            self._current = got
        if self.run_as_object:  # apify-client v2+/v3 returns a model with snake_case attrs
            return SimpleNamespace(id="run1", status=SimpleNamespace(value=self.status),
                                   default_dataset_id="ds1", status_message=None)
        return {"id": f"run{len(self.calls)}", "status": self.status, "defaultDatasetId": "ds1"}

    def dataset(self, dataset_id):
        self.dataset_ids.append(dataset_id)
        return self

    def iterate_items(self):
        return iter(self._current)


APIFY_ITEMS = [
    {  # kaitoeasyapi actor shape
        "type": "tweet", "id": "111", "url": "https://x.com/Abhi4Research/status/111",
        "twitterUrl": "https://twitter.com/Abhi4Research/status/111",
        "text": "$RELIANCE breakout above 1450", "createdAt": "Fri Dec 04 09:30:41 +0000 2026",
        "author": {"userName": "Abhi4Research"}, "isRetweet": False, "isQuote": False,
    },
    {  # legacy Twitter shape
        "id_str": "222", "full_text": "Bharat Electronics order win, adding more",
        "created_at": "2026-12-03T10:00:00Z", "user": {"screen_name": "vsvicky_"},
    },
    {  # flat username, numeric id, twitterUrl only, different case
        "id": 333, "text": "#BEL strong", "createdAt": "2026-12-02T08:00:00.000Z",
        "username": "@balugorade", "twitterUrl": "https://twitter.com/BaluGorade/status/333",
    },
    {  # duplicate of 111
        "type": "tweet", "id": "111", "text": "$RELIANCE breakout above 1450",
        "createdAt": "Fri Dec 04 09:30:41 +0000 2026", "author": {"userName": "Abhi4Research"},
    },
    {  # pure retweet
        "id": "444", "text": "RT @someone: $TCS looks good", "createdAt": "2026-12-04T01:00:00Z",
        "author": {"userName": "CAAshishDaluka"}, "isRetweet": True, "isQuote": False,
    },
    {  # quote tweet is kept
        "id": "445", "text": "Agree, $INFY too &amp; more", "createdAt": "2026-12-04T02:00:00Z",
        "author": {"userName": "CAAshishDaluka"}, "isRetweet": False, "isQuote": True,
    },
    {  # untracked author (e.g. a placeholder/mock row)
        "id": "666", "text": "$TCS", "createdAt": "2026-12-04T01:00:00Z", "author": {"userName": "randomuser"},
    },
    {"type": "mock_tweet", "id": "-1", "text": "no results"},  # placeholder row
    {  # outside a 7-day window
        "id": "777", "text": "$SBIN", "createdAt": "2026-11-01T01:00:00Z", "author": {"userName": "BaluGorade"},
    },
]


def items_for(handle):
    return [i for i in APIFY_ITEMS if handle.lower() in json.dumps(i).lower()]


def test_apify_queries_for_7_and_30_days():
    q7 = apify_fetcher.build_queries(["Abhi4Research", "vsvicky_"], 7, NOW)
    assert [q["query"] for q in q7] == [
        "from:Abhi4Research since:2026-11-28 until:2026-12-06 -filter:retweets",
        "from:vsvicky_ since:2026-11-28 until:2026-12-06 -filter:retweets",
    ]
    q30 = apify_fetcher.build_queries(["Abhi4Research"], 30, NOW)
    assert q30[0]["query"] == "from:Abhi4Research since:2026-11-05 until:2026-12-06 -filter:retweets"
    assert apify_fetcher.window_dates(7, NOW) == ("2026-11-28", "2026-12-06")


def test_queries_continue_from_each_handles_last_fetch():
    fetched = "2026-12-04T12:00:00+00:00"
    coverage = {
        "abhi4research": {"since": "2026-11-20", "fetched_at": fetched},   # whole window stored
        "vsvicky_": {"since": "2026-12-01", "fetched_at": fetched},        # earlier run was capped
        "balugorade": {"since": "2026-11-01", "fetched_at": "2026-11-10T08:00:00+00:00"},  # stale
    }
    qs = apify_fetcher.build_queries(
        ["Abhi4Research", "vsvicky_", "BaluGorade", "NewHandle"], 7, NOW, coverage)
    assert [(q["handle"], q["kind"], q["since"], q["until"]) for q in qs] == [
        ("Abhi4Research", "new", "2026-12-03", "2026-12-06"),      # only since the last fetch
        ("vsvicky_", "new", "2026-12-03", "2026-12-06"),
        ("vsvicky_", "backfill", "2026-11-28", "2026-12-02"),      # just the missing older days
        ("BaluGorade", "new", "2026-11-28", "2026-12-06"),         # last fetch older than window
        ("NewHandle", "window", "2026-11-28", "2026-12-06"),       # new handle: past 7 days
    ]
    # Widening the window only adds the older days.
    wide = apify_fetcher.build_queries(["Abhi4Research"], 30, NOW, coverage)
    assert [(q["kind"], q["since"], q["until"]) for q in wide] == [
        ("new", "2026-12-03", "2026-12-06"), ("backfill", "2026-11-05", "2026-11-21")]
    assert apify_fetcher.describe_query(wide[1]) == "2026-11-05 → 2026-11-20 (older days not fetched yet)"


def test_merge_coverage():
    m = apify_fetcher.merge_coverage
    old = {"since": "2026-12-01", "fetched_at": "2026-12-04T12:00:00+00:00"}
    now_iso = NOW.isoformat()
    new_q = {"kind": "new", "since": "2026-12-03", "until": "2026-12-06"}
    back_q = {"kind": "backfill", "since": "2026-11-28", "until": "2026-12-02"}
    assert m(old, new_q, "complete", None, NOW) == {"since": "2026-12-01", "fetched_at": now_iso}
    # Capped run that still reaches back past the last fetch: no gap, extend.
    assert m(old, new_q, "partial", "2026-12-04T09:00:00+00:00", NOW)["since"] == "2026-12-01"
    # Capped run that leaves a gap after the last fetch: only the new part is trusted.
    assert m(old, new_q, "partial", "2026-12-05T01:00:00+00:00", NOW) == {
        "since": "2026-12-05", "fetched_at": now_iso}
    assert m(old, back_q, "complete", None, NOW) == {**old, "since": "2026-11-28"}
    assert m(old, back_q, "partial", "2026-11-30T10:00:00+00:00", NOW)["since"] == "2026-11-30"
    assert m(old, back_q, "unknown", None, NOW) == old
    assert m(None, {"kind": "window", "since": "2026-11-28", "until": "2026-12-06"},
             "complete", None, NOW) == {"since": "2026-11-28", "fetched_at": now_iso}


def test_apify_normalize_variants():
    n = apify_fetcher.normalize_item
    assert n(APIFY_ITEMS[0]) == {
        "id": "111", "handle": "Abhi4Research", "text": "$RELIANCE breakout above 1450",
        "created_at": "2026-12-04T09:30:41+00:00",
        "url": "https://x.com/Abhi4Research/status/111", "source": "apify",
        "kind": "post", "thread_id": "111", "in_reply_to_id": None,
    }
    legacy = n(APIFY_ITEMS[1])
    assert (legacy["id"], legacy["handle"], legacy["created_at"]) == ("222", "vsvicky_", "2026-12-03T10:00:00+00:00")
    assert legacy["url"] == "https://x.com/vsvicky_/status/222"
    flat = n(APIFY_ITEMS[2])
    assert (flat["id"], flat["handle"], flat["url"]) == ("333", "balugorade", "https://twitter.com/BaluGorade/status/333")
    assert n(APIFY_ITEMS[4]) is None                          # retweet
    assert n(APIFY_ITEMS[5])["text"] == "Agree, $INFY too & more"  # quote kept, entities decoded
    assert n(APIFY_ITEMS[7]) is None                          # placeholder
    assert n({"id": "1", "text": "no author"}) is None


def test_apify_run_model_object_supported():
    fake = FakeApify(APIFY_ITEMS[:1], run_as_object=True)
    res = apify_fetcher.fetch_posts(["Abhi4Research"], 7, NOW, client=fake)
    assert [p["id"] for p in res.posts] == ["111"] and fake.dataset_ids == ["ds1"]
    with pytest.raises(RuntimeError, match="failed"):
        apify_fetcher.fetch_posts(["Abhi4Research"], 7, NOW, client=FakeApify(status="FAILED"))


def tw(tid, user, text, hours_ago, reply_to=None, reply_user=None, conv=None, uid=None):
    """Raw Apify-style tweet."""
    return {
        "type": "tweet", "id": tid, "text": text,
        "createdAt": (NOW - timedelta(hours=hours_ago)).strftime("%a %b %d %H:%M:%S +0000 %Y"),
        "author": {"userName": user, "id": uid or f"u-{user.lower()}"},
        "isReply": reply_to is not None, "inReplyToId": reply_to, "inReplyToUsername": reply_user,
        "inReplyToUserId": f"u-{reply_user.lower()}" if reply_user else None,
        "conversationId": conv or tid, "isRetweet": False, "isQuote": False,
    }


THREAD_ITEMS = [
    tw("t1", "CAAshishDaluka", "Defence thread 🧵 1/3: $BEL order book strong", 10),
    tw("t2", "CAAshishDaluka", "2/3: margins improving, #BEL capex done", 9, "t1", "CAAshishDaluka", "t1"),
    tw("t3", "CAAshishDaluka", "3/3: also like TATASTEEL here", 8, "t2", "CAAshishDaluka", "t1"),
    tw("c1", "CAAshishDaluka", "@someone agree, $INFY looks good", 7, "x9", "someone", "x9"),   # comment
    tw("c2", "CAAshishDaluka", "adding: $WIPRO too", 6, "c1", "CAAshishDaluka", "x9"),          # under a comment
    tw("o1", "randomguy", "what about $HCLTECH?", 5, "t3", "CAAshishDaluka", "t1"),             # someone else
    tw("t9", "vsvicky_", "contd: $BEL target 450", 4, "t8", "vsvicky_", "t7"),                  # parent missing
]


def test_classify_threads_keeps_threads_drops_comments():
    kept, comments, fetched = apify_fetcher.resolve_threads(THREAD_ITEMS, ["CAAshishDaluka", "vsvicky_"])
    assert {p["id"]: p["kind"] for p in kept} == {
        "t1": "post", "t2": "thread_reply", "t3": "thread_reply", "t9": "thread_reply"}
    assert comments == {"c1", "c2"} and fetched == 0
    by_id = {p["id"]: p for p in kept}
    assert {by_id[i]["thread_id"] for i in ("t1", "t2", "t3")} == {"t1"}
    assert by_id["t3"]["parent_missing"] is False and by_id["t9"]["parent_missing"] is True
    assert apify_fetcher.missing_parent_ids(kept) == ["t8"]


def test_known_comment_ids_classify_later_replies():
    later = [tw("c3", "CAAshishDaluka", "one more: $TCS", 1, "c1", "CAAshishDaluka", "x9")]
    kept, comments, _ = apify_fetcher.resolve_threads(later, ["CAAshishDaluka"], known={"c1": "comment"})
    assert kept == [] and comments == {"c3"}
    kept, _, _ = apify_fetcher.resolve_threads(later, ["CAAshishDaluka"], known={"c1": "post"})
    assert kept[0]["kind"] == "thread_reply" and kept[0]["parent_missing"] is False


class ById(FakeApify):
    """Answers tweetIDs lookups from a dict."""

    def __init__(self, by_id):
        super().__init__()
        self.by_id = by_id

    def call(self, run_input=None, max_items=None, **kw):
        self.calls.append({"run_input": run_input, "max_items": max_items})
        self._current = [self.by_id[i] for i in run_input["tweetIDs"] if i in self.by_id]
        return {"id": "r", "status": "SUCCEEDED", "defaultDatasetId": "d"}


def test_fill_thread_parents_fetches_missing_parts_by_id():
    parents = {"t8": tw("t8", "vsvicky_", "2/3: Bharat Electronics capex", 4.5, "t7", "vsvicky_", "t7"),
               "t7": tw("t7", "vsvicky_", "1/3 thread on $HAL", 5)}
    fake = ById(parents)
    kept, _, fetched = apify_fetcher.resolve_threads(
        [THREAD_ITEMS[-1]], ["vsvicky_"], client=fake, fill_parents=True)
    assert [c["run_input"]["tweetIDs"] for c in fake.calls] == [["t8"], ["t7"]]
    assert fetched == 2
    assert {p["id"]: p["kind"] for p in kept} == {"t9": "thread_reply", "t8": "thread_reply", "t7": "post"}
    assert not any(p.get("parent_missing") for p in kept)

    gone = ById({})  # deleted parent: asked for once, not every round
    kept, _, fetched = apify_fetcher.resolve_threads(
        [tw("z2", "vsvicky_", "contd $BEL", 1, "z1", "vsvicky_", "z1")], ["vsvicky_"],
        client=gone, fill_parents=True)
    assert [c["run_input"]["tweetIDs"] for c in gone.calls] == [["z1"]]
    assert fetched == 0 and kept[0]["parent_missing"] is True


def test_thread_counts_as_one_mention_and_comments_ignored(env):
    kept, comments, _ = apify_fetcher.resolve_threads(THREAD_ITEMS, ["CAAshishDaluka", "vsvicky_"])
    env.write_handles(["CAAshishDaluka", "vsvicky_"])
    env.store.save_tweets(kept, comments, {})
    summary = view(env, 7)
    board = {r["symbol"]: r for r in summary["leaderboard"]}
    assert set(board) == {"BEL", "TATASTEEL"}  # INFY/WIPRO only in comments, HCLTECH untracked
    bel = board["BEL"]
    assert bel["unique_handles"] == 2 and bel["total_mentions"] == 2
    thread = next(u for u in bel["posts"] if u["handle"] == "CAAshishDaluka")
    assert thread["id"] == "t1" and thread["thread_size"] == 3
    assert [p["symbols"] for p in thread["thread_parts"]] == [["BEL"], ["BEL"], ["TATASTEEL"]]
    assert board["TATASTEEL"]["posts"][0]["id"] == "t1"
    assert summary["posts_scanned"] == 4


# =============================================================================
# fetch component (fetcher.run_fetch): only runs when called, writes storage
# =============================================================================
def test_fetch_without_token_does_nothing(env):
    rep = fetcher.run_fetch(fetcher.FetchOptions(), store=env.store, handles_path=env.handles, now=NOW)
    assert rep["errors"] == 1 and "APIFY_TOKEN" in rep["error"]
    assert env.store.load_tweets()["posts"] == [] and env.store.list_runs() == []


def test_fetch_per_handle_stores_normalized_tweets_and_logs_run(env):
    fake = FakeApify(per_handle={h: items_for(h) for h in EXPECTED_HANDLES})
    rep = fetch(env, fake, days=7, max_items=50)

    assert len(fake.calls) == 7  # one Actor run per handle
    first = fake.calls[0]
    assert first["max_items"] == 50 and first["run_input"]["maxItems"] == 50
    assert first["run_input"]["searchTerms"] == [
        "from:Abhi4Research since:2026-11-28 until:2026-12-06 -filter:retweets"]
    assert fake.actor_ids[0] == apify_fetcher.DEFAULT_ACTOR_ID

    data = env.store.load_tweets()
    by_id = {p["id"]: p for p in data["posts"]}
    assert set(by_id) == {"111", "222", "333", "445"}      # dup, RT, untracked, old, mock dropped
    assert by_id["333"]["handle"] == "BaluGorade"          # canonical case from handles.md
    # A handle's own run returning nothing still means its window is fetched.
    assert set(data["coverage"]) == {h.lower() for h in EXPECTED_HANDLES}
    assert {c["since"] for c in data["coverage"].values()} == {"2026-11-28"}
    assert rep["new_posts"] == 4 and rep["errors"] == 0 and rep["stored_tweets"] == 4
    assert env.store.list_runs()[-1]["new_posts"] == 4
    assert env.store.load_raw()  # raw responses archived

    # Fetching again: nothing duplicated.
    rep2 = fetch(env, FakeApify(per_handle={h: items_for(h) for h in EXPECTED_HANDLES}), days=7)
    assert rep2["new_posts"] == 0 and len(env.store.load_tweets()["posts"]) == 4
    assert len(env.store.list_runs()) == 2


def test_fetch_batched_and_handle_subset(env):
    fake = FakeApify(APIFY_ITEMS)
    fetch(env, fake, days=30, per_handle=False, max_items=140)
    assert len(fake.calls) == 1 and len(fake.calls[0]["run_input"]["searchTerms"]) == 7
    assert fake.calls[0]["run_input"]["maxItems"] == 20  # 140 // 7
    subset = FakeApify(per_handle={"vsvicky_": items_for("vsvicky_")})
    rep = fetch(env, subset, handles=["VSVICKY_", "nobody"])
    assert rep["handles"] == ["vsvicky_"]
    # The batched run may have been cut short, so only vsvicky_'s returned days are
    # trusted: fetch what's new plus the older days, not the whole window again.
    assert [g["ranges"] for g in rep["groups"]] == [
        ["2026-12-04 → 2026-12-05 (new since last fetch)"],
        ["2026-11-28 → 2026-12-03 (older days not fetched yet)"]]


def test_fetch_failure_in_one_group_keeps_others(env):
    fake = FakeApify(per_handle={"Abhi4Research": RuntimeError("Monthly usage hard limit exceeded"),
                                 "vsvicky_": items_for("vsvicky_")})
    rep = fetch(env, fake, handles=["Abhi4Research", "vsvicky_"])
    assert rep["errors"] == 1 and rep["new_posts"] == 1
    assert "hard limit" in rep["groups"][0]["error"]
    assert [p["id"] for p in env.store.load_tweets()["posts"]] == ["222"]


def test_fetch_then_view(env):
    fetch(env, FakeApify(per_handle={h: items_for(h) for h in EXPECTED_HANDLES}))
    s = view(env, 7)
    assert s["dataset"] == "fetched" and s["last_fetch_run_at"]
    board = {r["symbol"]: r for r in s["leaderboard"]}
    assert board["BEL"]["quoting_handles"] == ["BaluGorade", "vsvicky_"]
    assert set(s["handles_without_data"]) == {"SWINGSTOCKSWALA", "ArindamPramnk", "thebigbulldeals"}


def test_plan_estimates_without_fetching(env):
    p = fetcher.plan(fetcher.FetchOptions(max_items=50), handles_path=env.handles, store=env.store, now=NOW)
    assert p["runs"] == 7 and p["max_tweets"] == 350 and p["max_cost_usd"] == 0.049
    assert {r["kind"] for r in p["ranges"]} == {"window"}
    p = fetcher.plan(fetcher.FetchOptions(per_handle=False, max_items=500), handles_path=env.handles,
                     store=env.store, now=NOW)
    assert p["runs"] == 1 and p["max_tweets"] == 500
    # An empty selection (e.g. every handle already fetched) fetches nothing.
    p = fetcher.plan(fetcher.FetchOptions(handles=[]), handles_path=env.handles, store=env.store, now=NOW)
    assert p["handles"] == [] and p["runs"] == 0
    rep = fetch(env, FakeApify(APIFY_ITEMS), handles=[])
    assert rep["errors"] == 1 and rep["groups"] == []


class XSearch(FakeApify):
    """Behaves like the search Actor: honours from:/since:/until:, newest first, capped."""

    def __init__(self, tweets):
        super().__init__()
        self.tweets = tweets

    def call(self, run_input=None, max_items=None, **kw):
        self.calls.append({"run_input": run_input, "max_items": max_items})
        out = []
        for term in run_input["searchTerms"]:
            h, since, until = re.search(r"from:(\S+) since:(\S+) until:(\S+)", term).groups()
            hits = [t for t in self.tweets if t["author"]["userName"].lower() == h.lower()
                    and since <= apify_fetcher._parse_any_dt(t["createdAt"]).strftime("%Y-%m-%d") < until]
            hits.sort(key=lambda t: apify_fetcher._parse_any_dt(t["createdAt"]), reverse=True)
            out += hits[:run_input["maxItems"]]
        self._current = out[:max_items]
        return {"id": f"run{len(self.calls)}", "status": "SUCCEEDED", "defaultDatasetId": "ds"}


def terms(fake):
    return [c["run_input"]["searchTerms"][0] for c in fake.calls]


def test_fetch_continues_from_last_fetch_and_new_handle_gets_window(env):
    env.write_handles(["Abhi4Research"])
    tweets = [tw(f"a{h}", "Abhi4Research", f"$BEL note {h}", h) for h in range(1, 24 * 9, 12)]
    first = XSearch(tweets)
    fetcher.run_fetch(fetcher.FetchOptions(days=7), store=env.store, client=first,
                      handles_path=env.handles, now=NOW - timedelta(days=2))
    assert terms(first) == ["from:Abhi4Research since:2026-11-26 until:2026-12-04 -filter:retweets"]
    assert env.store.load_tweets()["coverage"]["abhi4research"]["since"] == "2026-11-26"

    # Two days later, plus a handle just added to handles.md.
    env.write_handles(["Abhi4Research", "vsvicky_"])
    tweets.append(tw("v1", "vsvicky_", "#BEL", 30))
    second = XSearch(tweets)
    rep = fetcher.run_fetch(fetcher.FetchOptions(days=7), store=env.store, client=second,
                            handles_path=env.handles, now=NOW)
    assert terms(second) == [
        "from:Abhi4Research since:2026-12-02 until:2026-12-06 -filter:retweets",  # since last fetch
        "from:vsvicky_ since:2026-11-28 until:2026-12-06 -filter:retweets",       # new: past 7 days
    ]
    assert rep["groups"][0]["ranges"] == ["2026-12-02 → 2026-12-05 (new since last fetch)"]
    cov = env.store.load_tweets()["coverage"]
    assert cov["abhi4research"] == {"since": "2026-11-26", "fetched_at": NOW.isoformat()}
    assert cov["vsvicky_"]["since"] == "2026-11-28"


def test_capped_handle_is_backfilled_not_refetched(env):
    env.write_handles(["thebigbulldeals"])
    # 60 tweets over the last 6 days: more than one 20-item run can return.
    tweets = [tw(f"b{i}", "thebigbulldeals", "$PARAS", 2 + i * 2.4) for i in range(60)]
    first = XSearch(tweets)
    fetcher.run_fetch(fetcher.FetchOptions(days=7, max_items=20), store=env.store, client=first,
                      handles_path=env.handles, now=NOW)
    cov = env.store.load_tweets()["coverage"]["thebigbulldeals"]
    assert cov["since"] > "2026-11-28"  # capped: only the newest part is known complete

    later = NOW + timedelta(hours=6)
    p = fetcher.plan(fetcher.FetchOptions(days=7, max_items=20), handles_path=env.handles,
                     store=env.store, now=later)
    assert [r["kind"] for r in p["ranges"]] == ["new", "backfill"]
    second = XSearch(tweets)
    for _ in range(8):  # keep fetching until nothing is left to backfill
        opts = fetcher.FetchOptions(days=7, max_items=20)
        if "backfill" not in {r["kind"] for r in fetcher.plan(
                opts, handles_path=env.handles, store=env.store, now=later)["ranges"]}:
            break
        fetcher.run_fetch(opts, store=env.store, client=second, handles_path=env.handles, now=later)
    else:
        pytest.fail("backfill never finished")
    assert all("since:2026-11-28" not in t or "until:2026-12-06" not in t for t in terms(second))
    assert env.store.load_tweets()["coverage"]["thebigbulldeals"]["since"] == "2026-11-28"
    stored = {p["id"] for p in env.store.load_tweets()["posts"]}
    in_window = {t["id"] for t in tweets
                 if apify_fetcher._parse_any_dt(t["createdAt"]) >= later - timedelta(days=7)}
    assert in_window <= stored


def test_rebuild_and_snapshot_are_offline(env):
    env.store.save_raw(THREAD_ITEMS)
    rep = fetcher.rebuild(env.store, handles_path=env.handles)
    assert rep == {"kept": 4, "comments": 2, "thread_parents_fetched": 0, "threads_missing_parts": 1}
    assert set(env.store.load_tweets()["comment_ids"]) == {"c1", "c2"}
    snap = fetcher.freeze_snapshot(env.store)
    assert snap == {"posts": 4, "handles": 2}
    assert env.store.load_snapshot()["handles"] == ["CAAshishDaluka", "vsvicky_"]
