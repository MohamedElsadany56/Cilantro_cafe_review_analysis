"""
One row per branch for 2025+ reviews: volume, rating, rating change between the two
periods, trend label and the main complaint topics.

Why two periods and not months: Google shows older reviews only as "a year ago",
which covers anything from 12 to 23 months back. So I compare
  Previous year   = reviews Google labels "a year ago"   (about Dec 2024 - Nov 2025)
  Last 12 months  = everything newer                     (about Dec 2025 - Nov 2026)

Rules I use:
  trend      declining / improving when the average moved by 0.25 stars or more,
             stable otherwise - only when BOTH periods have 50+ reviews
  reliable   100+ reviews since 2025
  top_complaint_topics
             the 3 topics mentioned most in negative comments (only when a branch
             has 5+ negative comments; ties keep the topic column order)

Inputs : data/interim/reviews_prepared.csv, data/results/reviews_scored.csv,
         data/reference/branches.csv, data/reference/branch_types.csv
Output : data/results/branch_summary_2025.csv

Run:  python src/build_branch_summary.py
"""
import numpy as np
import pandas as pd

from paths import BRANCHES, REFERENCE, RESULTS, REVIEWS_PREPARED

MIN_PER_PERIOD = 50
TREND_STEP = 0.25
MIN_RELIABLE = 100
MIN_NEGATIVE = 5

p = pd.read_csv(REVIEWS_PREPARED, low_memory=False, encoding="utf-8-sig")
p = p[p["in_2025_plus"].astype(str).str.lower() == "true"].copy()
p["period"] = np.where(p["raw_date"].astype(str).str.contains("year"), "prev", "last")
s = pd.read_csv(RESULTS / "reviews_scored.csv", low_memory=False, encoding="utf-8-sig")

# ------------------------------------------------------------------ ratings (all reviews)
g = p.groupby("branch")
out = pd.DataFrame({
    "reviews_2025_plus": g.size(),
    "avg_rating": g["rating"].mean().round(2),
    "pct_1_2_stars": g["rating"].apply(lambda x: round((x <= 2).mean() * 100, 1)),
})
for per, name in [("prev", "prev_year"), ("last", "last_12m")]:
    q = p[p["period"] == per].groupby("branch")["rating"]
    out["reviews_" + name] = q.size()
    out["avg_" + name] = q.mean().round(2)
out["rating_change"] = (out["avg_last_12m"] - out["avg_prev_year"]).round(2)

enough = (out["reviews_prev_year"].fillna(0) >= MIN_PER_PERIOD) & \
         (out["reviews_last_12m"].fillna(0) >= MIN_PER_PERIOD)
out["trend"] = np.select(
    [~enough, out["rating_change"] <= -TREND_STEP, out["rating_change"] >= TREND_STEP],
    ["too few reviews", "declining", "improving"], default="stable")

# ------------------------------------------------------------------ comments
gt = s.groupby("branch")
out["text_reviews"] = gt.size()
out["pct_negative_text"] = gt["final_sentiment"].apply(lambda x: round((x == "negative").mean() * 100, 1))

tcols = [c for c in s.columns if c.startswith("topic_") and c != "topic_count"]
hits = s[tcols].astype(str).apply(lambda c: c.str.lower() == "true")


def top_complaints(df):
    neg = df[df["final_sentiment"] == "negative"]
    if len(neg) < MIN_NEGATIVE:
        return np.nan
    share = hits.loc[neg.index].mean()
    share = share.iloc[np.argsort(-share.values, kind="stable")].head(3)
    return ", ".join(f"{k.replace('topic_', '')} {round(v * 100):.0f}%" for k, v in share.items())


out["top_complaint_topics"] = s.groupby("branch")[["final_sentiment"]].apply(top_complaints)
out["reliable"] = out["reviews_2025_plus"] >= MIN_RELIABLE

# ------------------------------------------------------------------ branch info
types = pd.read_csv(REFERENCE / "branch_types.csv", encoding="utf-8-sig").set_index("branch")
info = pd.read_csv(BRANCHES, encoding="utf-8-sig").set_index("branch")
out.insert(0, "branch_type", types["branch_type"].reindex(out.index).fillna("street"))
out = out.join(info[["governorate", "area", "status", "in_official_map"]], how="left")

out = out[["branch_type", "reviews_2025_plus", "avg_rating", "pct_1_2_stars", "reviews_prev_year",
           "reviews_last_12m", "avg_prev_year", "avg_last_12m", "rating_change", "trend",
           "text_reviews", "pct_negative_text", "top_complaint_topics", "reliable",
           "governorate", "area", "status", "in_official_map"]]
out = out.sort_values("pct_negative_text", ascending=False).reset_index()
out.to_csv(RESULTS / "branch_summary_2025.csv", index=False, encoding="utf-8-sig")

print(f"saved branch_summary_2025.csv ({len(out)} branches)")
print(out["trend"].value_counts().to_string())
print("\ndeclining:")
print(out.loc[out["trend"] == "declining", ["branch", "avg_prev_year", "avg_last_12m", "rating_change"]]
      .sort_values("rating_change").to_string(index=False))
