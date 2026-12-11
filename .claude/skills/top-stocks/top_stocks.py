"""Print the Stock Board's top stocks. Run from the project root. Never fetches."""
import argparse
import os
import sys

sys.path.insert(0, os.getcwd())
from stocktracker import config  # noqa: E402
from stocktracker.analysis.leaderboard import build_summary  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("-n", type=int, default=5, help="how many stocks")
ap.add_argument("--days", type=int, default=config.default_lookback_days(), help="lookback window")
ap.add_argument("--bullish", action="store_true", help="count bullish mentions only")
args = ap.parse_args()

s = build_summary(days=args.days, bullish_only=args.bullish)
print(f"Last {args.days} days{', bullish only' if args.bullish else ''} | "
      f"{s['tracked_handles_count']} approved handles | {s['posts_scanned']} posts | "
      f"{s['unique_stocks']} stocks | data updated {s['data_updated_at']}")
for r in s["leaderboard"][:args.n]:
    print(f"{r['rank']}. {r['symbol']} | {r['company']} | {r['cap'] or '-'} | "
          f"{r['unique_handles']} handles ({', '.join(r['quoting_handles'])}) | "
          f"{r['total_mentions']} mentions, {r['bullish_mentions']} bullish")
