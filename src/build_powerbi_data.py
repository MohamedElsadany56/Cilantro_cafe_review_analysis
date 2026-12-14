"""
Builds the three CSV files my Power BI report reads (powerbi/data/).

I run it last, after build_workbook.py, prepare_text.py, the Colab sentiment step
and build_branch_summary.py:   python src/build_powerbi_data.py
Then I press Refresh in Power BI Desktop.

Inputs : data/interim/reviews_prepared.csv, data/results/reviews_scored.csv,
         data/results/branch_summary_2025.csv, data/reference/branches.csv,
         data/reference/manual_map.csv, the scraper database (read-only, for coordinates)
Outputs: powerbi/data/reviews.csv, branches.csv, review_topics.csv
         (no reviewer names - only review text, rating, date and my labels)
Scope  : reviews dated 2025-01-01 or later (Google's "a year ago" bucket counts as previous year)
"""
import sqlite3

import numpy as np
import pandas as pd

from paths import BRANCHES, DB, MANUAL_MAP, POWERBI_DATA as OUT, RESULTS, REVIEWS_PREPARED

TOPICS = {
    "staff_service": "Staff and service", "coffee_drinks": "Coffee and drinks",
    "atmosphere_seating": "Atmosphere and seating", "food": "Food",
    "wifi_work": "Wi-Fi and working", "cleanliness": "Cleanliness",
    "speed_wait": "Speed and waiting", "price_value": "Price and value",
    "parking_location": "Parking and location", "delivery_app": "Delivery and apps",
    "payment_billing": "Payment and billing", "order_accuracy": "Wrong orders",
}
TYPES = {"mall": "Mall", "gas_station": "Gas station", "street": "Street",
         "club_campus_hospital": "Club, campus or hospital"}
LANG = {"english": "English", "arabic": "Arabic", "franco": "Franco-Arabic", "mixed": "Mixed"}

# ------------------------------------------------------------------ reviews
p = pd.read_csv(REVIEWS_PREPARED, low_memory=False, encoding="utf-8-sig")
p = p[p["in_2025_plus"].astype(str).str.lower() == "true"].copy()
s = pd.read_csv(RESULTS / "reviews_scored.csv", low_memory=False, encoding="utf-8-sig")

p["period"] = np.where(p["raw_date"].astype(str).str.contains("year"), "Previous year", "Last 12 months")
p["review_date"] = pd.to_datetime(p["review_date"], errors="coerce").dt.date
p["month"] = pd.to_datetime(p["year_month"] + "-01").dt.date
sc = s[["review_id", "final_sentiment", "sentiment_score", "stars_disagree", "topic_count"]]
r = p.merge(sc, on="review_id", how="left")
r["has_comment"] = r["final_sentiment"].notna()
r["language"] = r["language"].map(LANG).where(r["has_comment"], "")
r["final_sentiment"] = r["final_sentiment"].fillna("")
r["stars_disagree"] = r["stars_disagree"].fillna(False).astype(bool)
r["text"] = r["text_clean"].fillna("").where(r["has_comment"], "").str.slice(0, 1000)
r["rating"] = r["rating"].astype(int)
reviews = r[["review_id", "branch", "review_date", "month", "year_month", "period", "rating",
             "star_sentiment", "has_comment", "language", "final_sentiment", "sentiment_score",
             "stars_disagree", "text", "likes", "owner_replied"]]
reviews.to_csv(OUT / "reviews.csv", index=False, encoding="utf-8")

# ------------------------------------------------------------------ review topics
tcols = [c for c in s.columns if c.startswith("topic_") and c != "topic_count"]
long = s.melt(id_vars=["review_id"], value_vars=tcols, var_name="topic", value_name="hit")
long = long[long["hit"].astype(str).str.lower() == "true"]
long["topic"] = long["topic"].str.replace("topic_", "", regex=False).map(TOPICS)
long = long[long["review_id"].isin(reviews["review_id"])]
long[["review_id", "topic"]].to_csv(OUT / "review_topics.csv", index=False, encoding="utf-8")

# ------------------------------------------------------------------ branches
b = pd.read_csv(BRANCHES, encoding="utf-8-sig")
bs = pd.read_csv(RESULTS / "branch_summary_2025.csv", encoding="utf-8-sig")
mm = pd.read_csv(MANUAL_MAP, encoding="utf-8-sig")
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
places = pd.read_sql("select place_id, latitude, longitude, total_reviews from places", con)
con.close()
geo = mm.merge(places, on="place_id").sort_values("total_reviews", ascending=False) \
        .drop_duplicates("branch")[["branch", "latitude", "longitude"]]

def nice_topics(t):
    if not isinstance(t, str) or not t:
        return ""
    first = t.split(",")[0].strip().rsplit(" ", 1)[0]
    return TOPICS.get(first, first)

bs["top_complaint"] = bs["top_complaint_topics"].map(nice_topics)
br = b.merge(bs[["branch", "branch_type", "reviews_prev_year", "reviews_last_12m", "avg_prev_year",
                 "avg_last_12m", "rating_change", "trend", "reliable", "top_complaint"]],
             on="branch", how="left").merge(geo, on="branch", how="left")
br["branch_type"] = br["branch_type"].map(TYPES).fillna("Street")
br["trend"] = br["trend"].fillna("too few reviews")
br["reliable"] = br["reliable"].fillna(False).astype(bool)
br["short_name"] = br["branch"].str.replace("Cilantro ", "", regex=False)
branches = br[["branch", "short_name", "branch_type", "governorate", "area", "status", "in_official_map",
               "sheet_rating", "latitude", "longitude", "reviews_prev_year", "reviews_last_12m",
               "avg_prev_year", "avg_last_12m", "rating_change", "trend", "reliable", "top_complaint"]]
missing = set(reviews["branch"]) - set(branches["branch"])
if missing:
    print("WARNING: reviews for branches not in branches.csv:", missing)
branches.to_csv(OUT / "branches.csv", index=False, encoding="utf-8")

print(f"reviews.csv       {len(reviews):>6} rows ({reviews['has_comment'].sum()} with comments)")
print(f"review_topics.csv {len(long):>6} rows")
print(f"branches.csv      {len(branches):>6} rows ({branches['latitude'].notna().sum()} with coordinates)")
