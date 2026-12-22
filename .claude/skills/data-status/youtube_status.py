"""What is stored for YouTube, per channel. Reads only; never fetches or analyses.

Run from the project root.
"""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

SQL = """
SELECT c.handle, c.active, c.last_fetched_at, COUNT(v.video_id),
       MAX(v.published_at),
       COALESCE(SUM(v.transcript_status = 'ok'), 0),
       COALESCE(SUM(v.transcript_status = 'ok' AND NOT EXISTS
                    (SELECT 1 FROM yt_analyses a WHERE a.video_id = v.video_id)), 0)
FROM yt_channels c LEFT JOIN yt_videos v ON v.channel_ref = c.id
GROUP BY c.id ORDER BY c.active DESC, c.id
"""


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    db = Path("data/tracker.db")
    if not db.exists():
        sys.exit("No data/tracker.db here. Run from the main folder.")
    with closing(sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        for handle, active, fetched, videos, newest, captions, waiting in conn.execute(SQL):
            print(f"{handle:<30} {'active  ' if active else 'inactive'} {videos:>4} videos  "
                  f"newest {(newest or '-')[:10]}  {captions:>4} with captions  "
                  f"{waiting:>4} not analysed  last fetched {(fetched or 'never')[:16]}")
        reasons = conn.execute(
            "SELECT transcript_status, COUNT(*) FROM yt_videos WHERE transcript_status != 'ok' "
            "GROUP BY transcript_status ORDER BY 2 DESC").fetchall()
        print("Videos without captions: " +
              (", ".join(f"{count} {status}" for status, count in reasons) or "none"))


if __name__ == "__main__":
    main()
