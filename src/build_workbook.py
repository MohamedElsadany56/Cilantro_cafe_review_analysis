"""
Turns the scraper database into one clean Excel workbook with two sheets:

  Reviews   - every review: branch, location, date, rating, comment text, flags
  Branches  - my branch list (data/reference/branches.csv) + the Google listing(s)
              matched to each branch + review counts, average rating, first/last date

It also writes CSV copies to data/interim/ for the next steps.
Reviewer names, profile links, photos and hashes are left out on purpose.

Run:
    python src/build_workbook.py --no-links
    python src/build_workbook.py data/raw/backup/some_backup.db --no-links
    (without --no-links it also resolves each branch's share link online)

How I match scraped listings to my branches (first match wins):
    1. data/reference/manual_map.csv  (place_id,branch) - my checked mappings
    2. the branch's share link -> Google place id (resolved online, cached)
    3. exact branch name == Google place name
    4. a short alias list of obvious spelling differences
Anything left stays UNMAPPED and is listed in data/interim/unmapped_places.csv.
"""
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request

import pandas as pd

from paths import BRANCHES, DB as DEFAULT_DB, INTERIM, MANUAL_MAP, REVIEWS

_args = [a for a in sys.argv[1:] if not a.startswith("--")]
DB = _args[0] if _args else str(DEFAULT_DB)
NO_LINKS = "--no-links" in sys.argv      # skip the online share-link lookup (manual_map.csv is enough)
BRANCHES_CSV = BRANCHES
MANUAL_CSV = MANUAL_MAP
CACHE_JSON = INTERIM / "link_resolution_cache.json"
OUT_XLSX = INTERIM / "cilantro_reviews_workbook.xlsx"
SCOPE_START = "2025-01-01"

PLACE_ID = re.compile(r"0x[0-9a-fA-F]+:0x[0-9a-fA-F]+")


def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", str(s).lower())).strip()


# Obvious spelling differences between Google's place names and my branch names.
ALIASES = {
    "cilantro msaha": "Cilantro Mesaha",
    "cilantro abbas al akkad": "Cilantro Abbas Akkad",
    "cilantro city lights": "Cilantro City Light",
    "cilantro military academy": "Cilantro Harbeya",
    "cilantro mobil gesr el seuez": "Cilantro Mobil Gesr Suez",
    "cilantro mohandssain": "Cilantro Mohandeseen",
    "cilantro cfc mall": "Cilantro Cairo Festival City",
    "cilantro total 90": "Cilantro Total 90 Street",
    "cilantro mossadak new": "Cilantro Dokki",
    "cilantro street 9": "Cilantro Road 9 Maadi",
    "cilantro hyperone": "Cilantro Hyper One",
}

# ----------------------------------------------------------------------------
# 1. Load from the database (read-only)
# ----------------------------------------------------------------------------
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
reviews = pd.read_sql_query("SELECT * FROM reviews", con)
places = pd.read_sql_query("SELECT * FROM places", con)
con.close()
print(f"loaded {len(reviews)} reviews and {len(places)} places from {DB}")

name_col = next((c for c in ["name", "place_name", "title"] if c in places.columns), places.columns[1])
places = places.rename(columns={name_col: "google_place_name"})[["place_id", "google_place_name"]]

reviews = reviews[pd.to_numeric(reviews["is_deleted"], errors="coerce").fillna(0) == 0]
reviews = reviews.drop_duplicates(subset=["place_id", "review_id"]).copy()

# ----------------------------------------------------------------------------
# 2. Clean review fields
# ----------------------------------------------------------------------------
def parse_text(s):
    """review_text is JSON like {"en": "..."} or {"ar": "..."}; {} means stars only."""
    try:
        d = json.loads(s) if isinstance(s, str) and s else {}
    except Exception:
        d = {}
    if not isinstance(d, dict) or not d:
        return ("", "", "")
    keys = list(d.keys())
    orig_key = next((k for k in keys if k != "en"), keys[0])
    original = str(d.get(orig_key, "")).strip()
    english = str(d.get("en", "")).strip() if orig_key != "en" else ""
    return (original, orig_key, english)


parsed = reviews["review_text"].apply(parse_text)
reviews["comment"] = parsed.str[0]
reviews["comment_language_key"] = parsed.str[1]
reviews["comment_translation_en"] = parsed.str[2]
reviews["has_comment"] = reviews["comment"].str.len() > 0

reviews["rating"] = pd.to_numeric(reviews["rating"], errors="coerce")
reviews["likes"] = pd.to_numeric(reviews["likes"], errors="coerce").fillna(0).astype(int)
dt = pd.to_datetime(reviews["review_date"], utc=True, errors="coerce")
reviews["in_2025_plus"] = dt >= pd.Timestamp(SCOPE_START, tz="UTC")
naive = dt.dt.tz_convert(None)
reviews["_dt"] = naive                # real datetime, used for min/max in the Branches sheet
reviews["review_date"] = naive.dt.date
reviews["year_month"] = naive.dt.to_period("M").astype(str)
reviews["edited"] = reviews["raw_date"].astype(str).str.startswith("Edited")
reviews["owner_replied"] = ~reviews["owner_responses"].fillna("{}").isin(["", "{}"])

# ----------------------------------------------------------------------------
# 3. Match scraped places to my branch list
# ----------------------------------------------------------------------------
branches = pd.read_csv(BRANCHES_CSV, dtype=str, keep_default_na=False)
branch_names = set(branches["branch"])

cache = json.load(open(CACHE_JSON, encoding="utf-8")) if os.path.exists(CACHE_JSON) else {}


def resolve_link(url):
    """Follow a Google Maps share link and read the place id out of the final URL."""
    if cache.get(url):
        return cache[url]
    pid = ""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/120 Safari/537.36",
            "Accept-Language": "en"})
        with urllib.request.urlopen(req, timeout=25) as r:
            final = r.geturl()
        text = urllib.parse.unquote(urllib.parse.unquote(final))
        m = PLACE_ID.search(text)
        pid = m.group(0).lower() if m else ""
    except Exception as e:
        print(f"  could not resolve {url}: {e}")
    if pid:
        cache[url] = pid
    time.sleep(0.7)
    return pid


link_claims = {}                      # place_id -> [branch, ...]
if NO_LINKS:
    print("\nskipping share-link lookup (--no-links)")
else:
    print("\nresolving branch share links (cached after the first run)...")
    for _, b in branches.iterrows():
        pid = resolve_link(b["url"])
        if pid:
            link_claims.setdefault(pid, []).append(b["branch"])
    json.dump(cache, open(CACHE_JSON, "w", encoding="utf-8"), indent=1)

link_map = {}
for pid, names in link_claims.items():
    if len(names) == 1:
        link_map[pid] = names[0]
    else:
        print(f"  WARNING: {names} all point to the same Google place ({pid}). "
              f"Check their links in branches.csv; none of them is matched by link.")

name_map = {norm(n): n for n in branch_names}
alias_map = {k: v for k, v in ALIASES.items() if v in branch_names}

manual = {}
if os.path.exists(MANUAL_CSV):
    m = pd.read_csv(MANUAL_CSV, dtype=str, keep_default_na=False)
    for _, r in m.iterrows():
        if r.get("place_id") and r.get("branch"):
            manual[r["place_id"].strip().lower()] = r["branch"].strip()
    print(f"loaded {len(manual)} manual mappings from {MANUAL_CSV}")


def match_place(pid, gname):
    p = str(pid).lower()
    if p in manual:
        return manual[p], "manual"
    if p in link_map:
        return link_map[p], "share link"
    if norm(gname) in name_map:
        return name_map[norm(gname)], "exact name"
    if norm(gname) in alias_map:
        return alias_map[norm(gname)], "alias"
    return "", "unmapped"


res = places.apply(lambda r: match_place(r["place_id"], r["google_place_name"]), axis=1)
places["branch"] = res.str[0]
places["match_method"] = res.str[1]

# places I marked EXCLUDE in manual_map.csv (not a Cilantro café) are dropped here;
# the database itself is untouched
excluded_ids = set(places.loc[places["branch"] == "EXCLUDE", "place_id"])
if excluded_ids:
    n_ex = int(reviews["place_id"].isin(excluded_ids).sum())
    print(f"excluding {len(excluded_ids)} places ({n_ex} reviews) marked EXCLUDE in {MANUAL_CSV}")
    reviews = reviews[~reviews["place_id"].isin(excluded_ids)].copy()
    places = places[~places["place_id"].isin(excluded_ids)].copy()

dupes = places[places["branch"] != ""].groupby("branch")["place_id"].nunique()
for b, n in dupes[dupes > 1].items():
    print(f"  WARNING: {n} scraped places are matched to '{b}' - their reviews are combined. Check manual_map.csv.")

# ----------------------------------------------------------------------------
# 4. Reviews sheet
# ----------------------------------------------------------------------------
reviews = reviews.merge(places, on="place_id", how="left")
reviews["is_mapped"] = reviews["branch"].fillna("") != ""
reviews["branch"] = reviews["branch"].where(reviews["is_mapped"], "UNMAPPED")
reviews = reviews.merge(
    branches[["branch", "governorate", "area", "status"]], on="branch", how="left")

reviews_out = reviews[[
    "review_id", "branch", "governorate", "area", "status",
    "review_date", "raw_date", "year_month", "in_2025_plus",
    "rating", "comment", "comment_translation_en", "comment_language_key", "has_comment",
    "likes", "owner_replied", "edited", "is_mapped", "place_id", "google_place_name",
]].sort_values(["branch", "review_date"], ascending=[True, False])

# ----------------------------------------------------------------------------
# 5. Branches sheet
# ----------------------------------------------------------------------------
ids = places[places["branch"] != ""].groupby("branch").agg(
    place_id=("place_id", " | ".join),
    google_place_name=("google_place_name", " | ".join),
    match_method=("match_method", " | ".join),
).reset_index()

stats = reviews[reviews["is_mapped"]].groupby("branch").agg(
    reviews_total=("review_id", "count"),
    reviews_with_comment=("has_comment", "sum"),
    reviews_2025_plus=("in_2025_plus", "sum"),
    avg_rating_all=("rating", "mean"),
    first_review_date=("_dt", "min"),
    last_review_date=("_dt", "max"),
).reset_index()
stats["first_review_date"] = stats["first_review_date"].dt.date
stats["last_review_date"] = stats["last_review_date"].dt.date
in_scope = reviews[reviews["is_mapped"] & reviews["in_2025_plus"]].groupby("branch")["rating"].mean()
stats["avg_rating_2025_plus"] = stats["branch"].map(in_scope)

branches_out = branches.merge(ids, on="branch", how="left").merge(stats, on="branch", how="left")
branches_out["sheet_rating"] = pd.to_numeric(branches_out["sheet_rating"], errors="coerce")
branches_out["match_method"] = branches_out["match_method"].fillna("NOT FOUND in scraped data")
for c in ["avg_rating_all", "avg_rating_2025_plus"]:
    branches_out[c] = branches_out[c].round(2)
branches_out["rating_gap_vs_sheet"] = (branches_out["avg_rating_all"] - branches_out["sheet_rating"]).round(2)
for c in ["reviews_total", "reviews_with_comment", "reviews_2025_plus"]:
    branches_out[c] = branches_out[c].fillna(0).astype(int)

# ----------------------------------------------------------------------------
# 6. Save
# ----------------------------------------------------------------------------
ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")   # Excel rejects these control characters
for col in ["comment", "comment_translation_en", "google_place_name"]:
    reviews_out[col] = reviews_out[col].map(lambda s: ILLEGAL.sub("", s) if isinstance(s, str) else s)

# CSV copies first (fast), so the next steps can run even if the Excel step is slow
reviews_out.to_csv(REVIEWS, index=False, encoding="utf-8-sig")
branches_out.to_csv(INTERIM / "branches_with_stats.csv", index=False, encoding="utf-8-sig")
print(f"saved {REVIEWS.name} and branches_with_stats.csv in {INTERIM}")

# xlsxwriter is much faster than openpyxl for 30k+ rows (pip install xlsxwriter)
try:
    import xlsxwriter  # noqa: F401
    ENGINE = "xlsxwriter"
except ImportError:
    ENGINE = "openpyxl"
print(f"writing {OUT_XLSX} with {ENGINE}"
      + (" (this can take a few minutes - install xlsxwriter for a faster run)" if ENGINE == "openpyxl" else "")
      + " ...")

widths = {"comment": 90, "comment_translation_en": 60, "branch": 30, "area": 30,
          "google_place_name": 32, "place_id": 40, "review_id": 20, "url": 40}
with pd.ExcelWriter(OUT_XLSX, engine=ENGINE) as xw:
    for name, frame in [("Reviews", reviews_out), ("Branches", branches_out)]:
        frame.to_excel(xw, sheet_name=name, index=False)
        ws = xw.sheets[name]
        if ENGINE == "xlsxwriter":
            ws.freeze_panes(1, 0)
            ws.autofilter(0, 0, len(frame), len(frame.columns) - 1)
            for i, col in enumerate(frame.columns):
                ws.set_column(i, i, widths.get(col, 16))
        else:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for cell in ws[1]:
                ws.column_dimensions[cell.column_letter].width = widths.get(cell.value, 16)

unmapped = (reviews[~reviews["is_mapped"]].groupby(["place_id", "google_place_name"])
            .size().reset_index(name="reviews").sort_values("reviews", ascending=False))
unmapped.insert(1, "branch", "")      # I fill this in, copy the rows to manual_map.csv, run again
unmapped.to_csv(INTERIM / "unmapped_places.csv", index=False, encoding="utf-8-sig")

# ----------------------------------------------------------------------------
# 7. Report
# ----------------------------------------------------------------------------
print(f"\nSaved {OUT_XLSX.name}: Reviews ({len(reviews_out)} rows) + Branches ({len(branches_out)} rows)")
print(f"mapped reviews: {int(reviews_out['is_mapped'].sum())} of {len(reviews_out)}")
nf = branches_out[branches_out["match_method"].str.startswith("NOT FOUND")]["branch"].tolist()
if nf:
    print("\nBranches in my list with NO scraped place matched:")
    for b in nf:
        print("  -", b)
if len(unmapped):
    print(f"\n{len(unmapped)} scraped places are not matched to a branch (see unmapped_places.csv):")
    print(unmapped.head(25).to_string(index=False))
    print("Fill the `branch` column (exact name from branches.csv), add the rows to")
    print("data/reference/manual_map.csv, and run this script again.")
