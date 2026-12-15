"""YouTube: channel list, fetch, analysis and board. A fake YouTube and a fake model."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from stocktracker import config, storage
from stocktracker.market import prices as market_prices
from stocktracker.youtube import analyse, board, channels, fetch, jobs, source

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
SYMBOLS = {"BEL": {"name": "Bharat Electronics Limited", "aliases": ["Bharat Electronics"],
                   "cap": "Large Cap"},
           "IRCTC": {"name": "Indian Railway Catering And Tourism Corporation Limited",
                     "aliases": ["IRCTC"]},
           "INFY": {"name": "Infosys Limited", "aliases": ["Infosys"]}}


def ago(days):
    return (NOW - timedelta(days=days)).isoformat()


def video(video_id, days=1, language="hi", track=("hi", "auto", []), live_now=False):
    return {"video_id": video_id, "url": f"https://www.youtube.com/watch?v={video_id}",
            "title": f"Video {video_id}", "description": "", "published_at": ago(days),
            "duration_seconds": 600, "kind": "video", "live_now": live_now, "language": language,
            "track": track}


class FakeYouTube:
    def __init__(self, videos, captions=None):
        self.videos = {v["video_id"]: v for v in videos}
        self.asked, self.captions_asked = [], 0
        self.replies = captions or []

    def channel_videos(self, url, tab, limit):
        ids = list(self.videos) if tab == "videos" else []
        return {"channel_id": "UC1", "title": "Groww", "ids": ids}

    def video(self, video_id):
        self.asked.append(video_id)
        found = self.videos[video_id]
        if isinstance(found.get("error"), Exception):
            raise found["error"]
        return found

    def captions(self, track):
        self.captions_asked += 1
        reply = self.replies.pop(0) if self.replies else [[0, "नमस्ते"], [40, "BEL खरीदें"]]
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeModel:
    name, model, agreement = "fake", "fake-1", "I agree"

    def __init__(self, stocks=None, fail=False):
        self.calls, self.fail = [], fail
        self.stocks = stocks if stocks is not None else [stock("BEL", "Bharat Electronics")]

    def missing(self):
        return None

    def cost(self, usage, model=None):
        return None

    def analyse(self, system, data, schema):
        self.calls.append(data)
        if self.fail:
            raise RuntimeError("usage limit")
        answer = {"primary_category": "stock_recommendation",
                  "categories": ["stock_recommendation", "trading_strategy"],
                  "summary": "A summary.",
                  "key_points": [{"category": "trading_strategy", "text": "Wait for a breakout.",
                                  "start_seconds": 40},
                                 {"category": "other", "text": "Past the end.",
                                  "start_seconds": 9999}],
                  "stocks": self.stocks}
        return answer, {"input_tokens": 10, "output_tokens": 5, "model": "fake-1"}


def stock(symbol, name, category="recommendation", action="buy"):
    return {"symbol": symbol, "name": name, "category": category, "action": action,
            "horizon": "swing", "entry": "above 500", "target": "", "stop_loss": "",
            "reason": "r", "quote": "q", "start_seconds": 40}


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "youtube.md"
    path.write_text("# Channels\n\n- https://www.youtube.com/@Groww\n", encoding="utf-8")
    return path, storage.get_storage(tmp_path)


def run_fetch(project, client, **kw):
    path, db = project
    return fetch.run_fetch(7, store=db, client=client, path=path, now=NOW,
                           pause=lambda s: None, **kw)


# --- channel list ------------------------------------------------------------------
def test_channel_lines(tmp_path):
    path = tmp_path / "youtube.md"
    path.write_text("# Title\nprose youtube.com/@no here\n- https://www.youtube.com/@Groww/videos\n"
                    "@MarketsByMO\n@groww\nyoutube.com/channel/UCw5TLrz3qADabwezTEcOmgQ\n",
                    encoding="utf-8")
    assert [h for h, _ in channels.parse_channels(path)] == [
        "@Groww", "@MarketsByMO", "channel/UCw5TLrz3qADabwezTEcOmgQ"]


def test_removed_channel_is_kept_inactive(project):
    path, db = project
    run_fetch(project, FakeYouTube([video("a")]))
    path.write_text("", encoding="utf-8")
    assert channels.sync_channels(db, path) == []
    assert db.yt_videos() == [] and db.yt_channels()[0]["videos"] == 1


# --- fetching ----------------------------------------------------------------------
def test_stores_recent_videos_with_captions(project):
    db = project[1]
    client = FakeYouTube([video("new"), video("live", live_now=True), video("old", days=8)])
    report = run_fetch(project, client)
    assert (report["new_videos"], report["transcripts"], report["errors"]) == (1, 1, 0)
    assert [v["video_id"] for v in db.yt_videos()] == ["new"]
    assert db.yt_transcript("new")["language"] == "hi"
    channel = db.yt_channels()[0]
    assert channel["title"] == "Groww" and channel["channel_id"] == "UC1"
    assert channel["last_fetched_at"] == NOW.isoformat()
    assert db.yt_runs()[0]["new_videos"] == 1


def test_stored_videos_are_not_asked_again_but_missing_captions_are(project):
    run_fetch(project, FakeYouTube([video("done"), video("later", track=None)]))
    client = FakeYouTube([video("done"), video("later")])
    report = run_fetch(project, client)
    assert client.asked == ["later"]
    assert (report["new_videos"], report["transcripts"]) == (0, 1)


def test_stops_after_three_older_videos(project):
    client = FakeYouTube([video(f"v{i}", days=10 + i) for i in range(6)])
    run_fetch(project, client)
    assert client.asked == ["v0", "v1", "v2"]


@pytest.mark.parametrize("kw, status", [
    ({"track": None}, "no_captions"),
    ({"track": None, "language": "ta"}, "unsupported_language"),
])
def test_videos_without_usable_captions(project, kw, status):
    run_fetch(project, FakeYouTube([video("a", **kw)]))
    assert project[1].yt_videos()[0]["transcript_status"] == status


def test_too_long_captions_are_not_cut(project, monkeypatch):
    monkeypatch.setattr(fetch, "MAX_TRANSCRIPT_CHARS", 3)
    run_fetch(project, FakeYouTube([video("a")]))
    assert project[1].yt_videos()[0]["transcript_status"] == "too_long"
    assert project[1].yt_transcript("a") is None


def test_a_block_stops_the_fetch(project):
    client = FakeYouTube([video("a"), video("b")], captions=[source.BlockedError("429")])
    report = run_fetch(project, client)
    assert report["blocked"] and client.asked == ["a"]
    assert project[1].yt_channels()[0]["last_fetched_at"] is None


def test_one_unreadable_video_is_skipped(project):
    bad = video("a")
    bad["error"] = source.YouTubeError("Members only")
    report = run_fetch(project, FakeYouTube([bad, video("b")]))
    assert (report["new_videos"], report["errors"]) == (1, 1)


def test_auto_translated_captions_are_never_used():
    hindi = {"language": "hi", "automatic_captions": {"hi-orig": [1], "en": [2], "hi": [3]}}
    assert source.pick_track(hindi) == ("hi", "auto", [1])
    assert source.pick_track({"language": "ta", "automatic_captions": {"en": [2]}}) is None
    written = {"subtitles": {"en-GB": [4]}, "automatic_captions": {"hi-orig": [1]}}
    assert source.pick_track(written) == ("en", "manual", [4])


def test_caption_segments():
    raw = {"events": [{"tStartMs": 1500, "segs": [{"utf8": "a "}, {"utf8": "b"}]},
                      {"tStartMs": 2000, "segs": [{"utf8": "\n"}]}]}
    assert source.segments(raw) == [[1, "a b"]]


# --- analysis ----------------------------------------------------------------------
def analysed(project, model=None, videos=("a",)):
    run_fetch(project, FakeYouTube([video(v) for v in videos]))
    model = model or FakeModel()
    db = project[1]
    ids = [v["video_id"] for v in analyse.pending(db, 7, NOW)]
    return db, model, analyse.run_many(db, ids, SYMBOLS, model)


def test_analysis_is_stored(project):
    db, model, report = analysed(project)
    assert [r["status"] for r in report["results"]] == ["done"]
    record = db.yt_analysis("a")
    assert record["categories"] == ["stock_recommendation", "trading_strategy"]
    assert [p["start_seconds"] for p in record["points"]] == [40, None]
    assert record["calls"][0]["symbol"] == "BEL" and record["calls"][0]["target"] is None
    assert model.calls[0]["captions"] == ["[0] नमस्ते", "[40] BEL खरीदें"]
    assert analyse.pending(db, 7, NOW) == []


def test_a_stored_analysis_is_not_paid_for_again(project):
    db, model, _ = analysed(project)
    assert analyse.run(db, "a", SYMBOLS, model)["status"] == "cached"
    assert len(model.calls) == 1
    assert analyse.run(db, "a", SYMBOLS, model, force=True)["status"] == "done"
    assert len(db.yt_calls()) == 1  # only the latest analysis counts


def test_two_failures_end_the_run(project):
    db, model, report = analysed(project, FakeModel(fail=True), videos=("a", "b", "c"))
    assert report["stopped"] == "errors" and len(model.calls) == 2
    assert len(analyse.pending(db, 7, NOW)) == 3


@pytest.mark.parametrize("guess, name, expected", [
    ("bel", "anything", "BEL"),
    ("", "Infosys Limited", "INFY"),
    ("WRONG", "Bharat Electronics", "BEL"),
    ("", "Some Private Company", None),
])
def test_symbols_must_be_in_the_list(guess, name, expected):
    matcher = analyse.SymbolMatcher(SYMBOLS)
    assert analyse.resolve_symbol(guess, name, SYMBOLS, matcher) == expected


# --- board -------------------------------------------------------------------------
def test_board_counts_videos_once_and_leaves_out_news(project):
    model = FakeModel([stock("BEL", "Bharat Electronics"), stock("BEL", "Bharat Electronics"),
                       stock("IRCTC", "IRCTC", "analysis", "none"),
                       stock("INFY", "Infosys", "news", "none"),
                       stock("", "Unlisted Co")])
    db, _, _ = analysed(project, model, videos=("a", "b"))
    summary = board.build(db, SYMBOLS, 7, NOW)
    assert [(r["symbol"], r["total_videos"], r["unique_channels"])
            for r in summary["leaderboard"]] == [("BEL", 2, 1), ("IRCTC", 2, 1)]
    assert summary["unmatched"] == {"Unlisted Co": 2} and summary["analysed"] == 2
    # FakeModel tags every video stock_recommendation and trading_strategy
    assert summary["leaderboard"][0]["categories"] == ["stock_recommendation", "trading_strategy"]
    assert summary["leaderboard"][0]["videos"][0]["categories"] == [
        "stock_recommendation", "trading_strategy"]
    buys = board.build(db, SYMBOLS, 7, NOW, buy_only=True)
    assert [r["symbol"] for r in buys["leaderboard"]] == ["BEL"]
    json.dumps(summary)  # the download button needs it


def test_board_prices_are_kept_apart_from_the_x_board(project):
    db, _, _ = analysed(project)

    def yahoo(symbols, start, end):
        return {s: {"2026-12-11": 100.0, "2026-12-14": 110.0} for s in symbols}

    report = board.update_prices(db, NOW, yahoo)
    assert report["added"] == 1 and db.board_stocks() == {}
    assert db.for_source(board.SOURCE).board_stocks()["BEL"]["first_mention_at"] == ago(1)


def test_one_youtube_job_at_a_time(project):
    import threading
    release = threading.Event()
    assert jobs._launch(jobs.Job("fetch"), lambda: release.wait(5) and {})
    assert not jobs._launch(jobs.Job("analyse"), dict)
    release.set()
    jobs.current().thread.join(5)
    assert not jobs.running()


# --- pacing ------------------------------------------------------------------------
def paced(project, client, channels_text=None, stop=None, pause=None):
    path, db = project
    if channels_text:
        path.write_text(channels_text, encoding="utf-8")
    seen = []

    def pause_fn(seconds):
        seen.append(seconds)
        if pause:
            pause(seconds)
    report = fetch.run_fetch(7, store=db, client=client, path=path, now=NOW, pause=pause_fn,
                             stop=stop)
    return report, seen


def test_every_request_is_followed_by_a_random_pause(project):
    client = FakeYouTube([video("a")])
    _, seen = paced(project, client)
    # two tab listings, the video's details and its captions
    assert len(seen) == 4 and all(3 <= s <= 6 for s in seen)
    assert len(set(seen)) > 1  # not a fixed rhythm


def test_channels_are_spaced_further_apart(project):
    two = "- https://www.youtube.com/@Groww\n- https://www.youtube.com/@MarketsByMO\n"
    _, seen = paced(project, FakeYouTube([video("a")]), two)
    assert [s for s in seen if s >= 20] != [] and len([s for s in seen if s >= 20]) == 1
    assert all(20 <= s <= 40 for s in seen if s >= 20)


def test_the_first_channel_is_not_delayed_and_a_single_channel_has_no_channel_pause(project):
    _, seen = paced(project, FakeYouTube([]))
    assert seen and all(s <= 6 for s in seen)


def test_stop_during_a_pause_ends_the_run(project):
    import threading
    stop = threading.Event()
    two = "- https://www.youtube.com/@Groww\n- https://www.youtube.com/@MarketsByMO\n"
    client = FakeYouTube([video("a")])
    report, seen = paced(project, client, two, stop=stop, pause=lambda s: stop.set())
    assert client.asked == [] and len(seen) == 1 and len(report["channels"]) == 1


def test_pause_scale_from_the_environment(project, monkeypatch):
    monkeypatch.setenv("YOUTUBE_PAUSE_SCALE", "2")
    _, seen = paced(project, FakeYouTube([video("a")]))
    assert all(6 <= s <= 12 for s in seen)
    for text, expected in (("abc", 1.0), ("0", 0.25), ("0.5", 0.5)):
        monkeypatch.setenv("YOUTUBE_PAUSE_SCALE", text)
        assert config.youtube_pause_scale() == expected


def test_members_only_videos_end_the_channel_without_errors(project):
    members = source.YouTubeError("[youtube] x: Join this channel to get access to members-only "
                                  "content like this video")
    vids = [{**video(f"m{i}"), "error": members} for i in range(6)]
    client = FakeYouTube(vids)
    report, seen = paced(project, client)
    assert client.asked == ["m0", "m1", "m2"]  # stopped after three
    assert report["errors"] == 0 and "members-only" in report["channels"][0]["note"]
    assert len(seen) == 1 + 3  # the listing, then one pause per failed request


def test_a_public_video_resets_the_members_only_count(project):
    members = source.YouTubeError("Join this channel to get access to members-only content")
    vids = [{**video("m0"), "error": members}, {**video("m1"), "error": members},
            video("ok"), {**video("m2"), "error": members}, {**video("m3"), "error": members}]
    client = FakeYouTube(vids)
    report, _ = paced(project, client)
    assert client.asked == ["m0", "m1", "ok", "m2", "m3"] and report["new_videos"] == 1


def test_other_errors_are_counted_and_explained(project):
    client = FakeYouTube([{**video("x"), "error": source.YouTubeError("Video unavailable")}])
    report, _ = paced(project, client)
    assert report["errors"] == 1 and "Video unavailable" in report["channels"][0]["note"]


def test_a_block_says_to_wait(project):
    blocked = video("a", track=("hi", "auto", []))
    client = FakeYouTube([blocked], captions=[source.BlockedError("429")])
    report, _ = paced(project, client)
    assert report["blocked"] and "hour" in report["error"]


# --- pages -------------------------------------------------------------------------
@pytest.mark.parametrize("page", ["ui/youtube_board.py", "ui/youtube_videos.py", "YouTube view"])
def test_pages_show_stored_data_without_fetching_or_analysing(project, monkeypatch, page):
    """conftest blocks YouTube and the claude command, so either call would fail the page."""
    path, db = project
    recent = video("a")
    recent["published_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    fetch.run_fetch(7, store=db, client=FakeYouTube([recent]), path=path, pause=lambda s: None)
    analyse.run(db, "a", SYMBOLS, FakeModel())
    (path.parent / "nse_symbols.json").write_text(json.dumps(SYMBOLS), encoding="utf-8")
    monkeypatch.setattr(config, "DATA_DIR", path.parent)
    monkeypatch.setattr(config, "SYMBOLS_PATH", path.parent / "nse_symbols.json")
    monkeypatch.setattr(config, "YOUTUBE_PATH", path)
    monkeypatch.setattr(market_prices, "download_closes", lambda *a: {})

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    if page == "YouTube view":
        at.session_state["procurement_view"] = "YouTube"
        page = "ui/data_procurement.py"
    at.switch_page(page)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    if page == "ui/youtube_videos.py":  # the newest analysed video is open: its summary and stocks
        assert [t.value for t in at.text][:1] == ["A summary."] and len(at.dataframe) == 2
    elif page == "ui/data_procurement.py":  # channel table and "what will be fetched"
        assert len(at.dataframe) == 2 and [m.label for m in at.metric] == [
            "Videos stored", "With captions", "Fetch runs logged"]
    else:
        assert len(at.dataframe) == 1
