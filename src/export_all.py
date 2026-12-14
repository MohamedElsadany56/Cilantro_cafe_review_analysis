"""
Exports every review in the scraper database into one CSV (UTF-8 with BOM, so Excel
shows Arabic correctly). I ran it before each re-scrape as a backup.
It opens the database read-only, so it never changes anything.

Usage:
    python src/export_all.py
    python src/export_all.py data/raw/cilantro_reviews.db data/raw/backups/reviews_2026-11-25.csv
"""
import csv
import sqlite3
import sys
from pathlib import Path

from paths import DB as DEFAULT_DB, RAW

DB = sys.argv[1] if len(sys.argv) > 1 else str(DEFAULT_DB)
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else RAW / "backups" / "cilantro_reviews_all.csv"
OUT.parent.mkdir(parents=True, exist_ok=True)

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
con.row_factory = sqlite3.Row

place_cols = [r[1] for r in con.execute("PRAGMA table_info(places)")]
review_cols = [r[1] for r in con.execute("PRAGMA table_info(reviews)")]
print("reviews columns:", review_cols)
print("places columns: ", place_cols)

sql = "SELECT r.*"
if "name" in place_cols and "place_name" not in review_cols:
    sql += ", p.name AS place_name"
sql += " FROM reviews r LEFT JOIN places p ON r.place_id = p.place_id"

cur = con.execute(sql)
cols = [d[0] for d in cur.description]

n = 0
with open(OUT, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(cols)
    for row in cur:
        w.writerow(list(row))
        n += 1

print(f"\nWrote {n} reviews to {OUT}")
# This file has reviewer names and profile links, so it stays in data/raw/ (git-ignored).
print("Note: this file contains reviewer names and profile links - keep it out of git.")
