"""
Lists every place the scraper saved, with its review count and last scrape status.

I used this to map each scraped Google listing to a branch in my sheet and to spot
listings that stopped early and needed a re-scrape.

Usage:
    python src/check_places.py                              # data/raw/cilantro_reviews.db
    python src/check_places.py data/raw/backup/some_backup.db
Output:
    data/interim/places_summary.csv   (fewest reviews first)
"""
import csv
import sqlite3
import sys

from paths import DB as DEFAULT_DB, INTERIM

DB = sys.argv[1] if len(sys.argv) > 1 else str(DEFAULT_DB)
OUT = INTERIM / "places_summary.csv"

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)   # read-only
con.row_factory = sqlite3.Row


def cols(table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


places_cols, sess_cols = cols("places"), cols("scrape_sessions")
print("places columns:         ", places_cols)
print("scrape_sessions columns:", sess_cols)

if "place_id" not in places_cols:
    sys.exit("No place_id column in places - the scraper's schema has changed.")

# review count per place
rows = [dict(r) for r in con.execute(
    "SELECT p.*, (SELECT COUNT(*) FROM reviews r WHERE r.place_id = p.place_id) AS n_reviews "
    "FROM places p ORDER BY n_reviews ASC"
)]

# last session status per place (only if the table has the columns I expect)
status_col = next((c for c in sess_cols if "status" in c.lower()), None)
if status_col and "place_id" in sess_cols:
    order = "id" if "id" in sess_cols else "rowid"
    last = {}
    for r in con.execute(f"SELECT place_id, {status_col} AS st FROM scrape_sessions ORDER BY {order}"):
        last[r["place_id"]] = r["st"]
    for row in rows:
        row["last_status"] = last.get(row["place_id"], "")
else:
    for row in rows:
        row["last_status"] = "(status column not found)"

# empty columns I filled in by hand while checking each listing on Google Maps
for row in rows:
    row["sheet_branch"] = ""          # branch name from my branch sheet
    row["include"] = ""               # yes / no (no for the Culinary Academy, for example)
    row["google_count_on_maps"] = ""  # the review count Google Maps shows

fields = list(rows[0].keys())
with open(OUT, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader()
    w.writerows(rows)

print(f"\nWrote {OUT} with {len(rows)} places (fewest reviews first).")
print("Places with 20 or fewer reviews:")
for r in rows:
    if r["n_reviews"] <= 20:
        print(f"  {r['n_reviews']:>4}  {r.get('name', '')}  [{r['place_id']}]  status={r['last_status']}")
