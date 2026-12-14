"""
All the file locations I use in this project, in one place.

Every script in src/ imports from here, so I can run them from any folder:
    python src/build_workbook.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DATA = ROOT / "data"
REFERENCE = DATA / "reference"      # hand-made files I keep in git
RAW = DATA / "raw"                  # scraper output (not in git: has reviewer names)
INTERIM = DATA / "interim"          # cleaned / prepared tables (not in git)
RESULTS = DATA / "results"          # sentiment + topic outputs from Colab (not in git)
POWERBI_DATA = ROOT / "powerbi" / "data"

DB = RAW / "cilantro_reviews.db"

BRANCHES = REFERENCE / "branches.csv"
MANUAL_MAP = REFERENCE / "manual_map.csv"
TOPICS = REFERENCE / "topics.csv"

REVIEWS = INTERIM / "reviews.csv"
REVIEWS_PREPARED = INTERIM / "reviews_prepared.csv"

for _d in (RAW, INTERIM, RESULTS, POWERBI_DATA):
    _d.mkdir(parents=True, exist_ok=True)
