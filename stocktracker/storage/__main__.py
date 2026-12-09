"""python -m stocktracker.storage: what is in the database."""
from stocktracker.storage import get_storage

s = get_storage()
print(f"{s.db_path} ({s.db_path.stat().st_size // 1024} KB)")
for table, n in s.counts().items():
    print(f"  {table:<18} {n}")
for h in s.list_handles():
    print(f"  #{h['id']:<3} @{h['handle']:<18} {'active  ' if h['active'] else 'inactive'} "
          f"{h['status']:<9}{h['tweets']:>4} tweets  since {h['coverage_since'] or '-'}  "
          f"last fetched {(h['last_fetched_at'] or 'never')[:16]}")
