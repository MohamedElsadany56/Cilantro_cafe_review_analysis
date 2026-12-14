"""
Prepares the review text before sentiment scoring.

Reads data/interim/reviews.csv (from build_workbook.py) and, read-only, the scraper
database - only to get each review's author so I can catch copy-pasted duplicates.
The author name itself is hashed and never written out.

Writes (data/interim/):
  reviews_prepared.csv     every review + cleaned text, language, duplicate flag,
                           star sentiment and a `use_for_text` flag for the next step
  text_prep_by_branch.csv  per-branch counts (reviews, with text, usable text, languages)

Run:  python src/prepare_text.py
      python src/prepare_text.py --db data/raw/backup/some_backup.db
"""
import argparse
import hashlib
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path

import pandas as pd

from paths import DB, INTERIM, REVIEWS, REVIEWS_PREPARED

ap = argparse.ArgumentParser()
ap.add_argument("--reviews", default=str(REVIEWS))
ap.add_argument("--db", default=str(DB))
ap.add_argument("--out", default=str(REVIEWS_PREPARED))
ap.add_argument("--out-branch", default=str(INTERIM / "text_prep_by_branch.csv"))
args = ap.parse_args()

if not Path(args.reviews).exists():
    sys.exit(f"{args.reviews} not found - run src/build_workbook.py first")

df = pd.read_csv(args.reviews, low_memory=False, dtype={"comment_translation_en": str})
print(f"loaded {len(df)} reviews from {args.reviews}")

# ---------------------------------------------------------------- author (for duplicates)
if Path(args.db).exists():
    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    auth = pd.read_sql("select review_id, author from reviews", con)
    con.close()
    auth = auth.drop_duplicates("review_id")
    auth["author_key"] = auth["author"].fillna("").map(
        lambda a: hashlib.sha1(a.strip().lower().encode("utf-8")).hexdigest()[:12] if a.strip() else ""
    )
    df = df.merge(auth[["review_id", "author_key"]], on="review_id", how="left")
    df["author_key"] = df["author_key"].fillna("")
else:
    print(f"  {args.db} not found - duplicate check will use text only")
    df["author_key"] = ""

# ---------------------------------------------------------------- cleaning
INVISIBLE = re.compile(r"[​-‏‪-‮⁦-⁩﻿­]")
AR_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭ]")
TATWEEL = "ـ"
EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍❤♥❣]"
)
AR_LETTER = re.compile(r"[ء-يٱ-ۓ]")
LAT_LETTER = re.compile(r"[A-Za-zÀ-ɏ]")
OTHER_SCRIPT = re.compile(r"[Ѐ-ӿͰ-Ͽ฀-๿぀-ヿ一-鿿가-힯]")


def clean(t):
    """Readable cleaned text: same words, emojis kept, whitespace and junk chars fixed."""
    if not isinstance(t, str):
        return ""
    t = unicodedata.normalize("NFKC", t)
    t = INVISIBLE.sub("", t)
    t = t.replace("\r", "\n")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t)
    return t.strip()


def normalize(t):
    """Matching form: lowercase, no emojis/punctuation, Arabic letter variants unified,
    stretched letters shortened (ممتااااز -> ممتاز, awyyyy -> awy). Used for duplicates
    and later for keyword/topic matching."""
    t = t.lower()
    t = EMOJI.sub(" ", t)
    t = AR_DIACRITICS.sub("", t).replace(TATWEEL, "")
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    t = re.sub(r"[^\w\s]", " ", t)          # punctuation -> space (keeps digits: to7fa)
    t = re.sub(r"(.)\1{2,}", r"\1", t)       # 3+ repeats -> 1
    return re.sub(r"\s+", " ", t).strip()


df["text_clean"] = df["comment"].map(clean)
df["text_norm"] = df["text_clean"].map(normalize)
df["has_text"] = df["text_norm"].str.len() > 0
df["emoji_only"] = (df["text_clean"].str.len() > 0) & ~df["has_text"]
df["word_count"] = df["text_norm"].str.split().str.len().fillna(0).astype(int)

# ---------------------------------------------------------------- language
# Franco-Arabic (Arabizi) markers. Matched on the normalized text, where stretched
# letters are already shortened (awyyyy -> awy, bgddd -> bgd).
FRANCO_WORDS = set("""
awy awi awe aweh awie bgd bgad begad bgded gdn gedan geddan gdan gamed gamda gamdin gamid
helw hlw helwa hlwa helwin helween 7elw 7lw 7elwa 7alw 7alwa 7alween
to7fa tohfa tu7fa tuhfa touhfa to7fteen tohfteen tu7faah
kda keda kedah kdh msh mesh mish mosh mafish mfesh mafesh bs bas bardo bardu
mkan elmkan makan elmakan ahla a7la ahlaa ahsan a7san aktar aktr
kwayes kwayis kwais kowayes kwys mo7tarm mohtarm mo7trmeen mohtrmeen mo7taram nedif nedef nadif
zaki lazez lazeez lziz lzez ta3amol t3amol ta3amul el7amdulelah elhamdolelah
shokran shukran mersi merci gamda wallahi walahy wallah yarab ya3ni yani
3ala 3la 3al fl fel elly elli eli ely ezay ezzay leh lih 3shan 3ashan alshan 3lshan
kol kul kolo kolha haga 7aga hagat 7agat tagroba tagrba tagreba 5ales khales 5alis
fe fih feh mafeh odam oddam ba2a ba2ah 2awy 2wy m3a ma3a m3ana ma3ana
el2a3da el23da a3da 2a3da 2ahwa ahwa 2ahwah ahwah 2l 7aram mot sokar sokkar 3asal
sh3b mabrook mabrouk ta7ya tahya yegnn yegnan gnan genan
laziz lazez lziz mohtrm mo7trm mohtarameen gedn gdeda gedyda gdida gedid gdid khsosan khosousan
khatera 5atera shater shatra 7lwa 7elween kwyes kwysa wesh w7sh henak hnak hena hna
fady 3amo 3amw ammo m3lm zalat zabta mazbot mazboot taht fo2 tani tany kaman kman
3ayez 3awz 3ayza 3awza 3mlt 3amlt by3ml by3mlo bey3mel btaa bta3 bta3t bta3to bta3etna
almkan almakan kways kwaysa kwayesa gamila gamela gameel gmeel 7ala 7elo zay zayy z2y odamy oddamy mesh7elw wa7sh we7esh weha
""".split())
WEAK_FRANCO = {"w", "we", "el", "l", "wl", "fl", "bl", "lel", "ll"}


def squash(tok):
    return re.sub(r"(.)\1+", r"\1", tok)


FRANCO_SQ = {squash(w) for w in FRANCO_WORDS}
DIGIT_IN_WORD = re.compile(r"\b(?=\w*[a-z])(?=\w*[235789])\w+\b")
NOT_FRANCO_DIGITS = re.compile(
    r"^(\d+(st|nd|rd|th|am|pm|h|hr|hrs|min|mins|k|x|egp|le|l|kg|g|ml|m|km|s|cm|d)|"
    r"(egp|le|v|x|no|top|covid|mp|ps|iphone|ip|win|g|h|f|b|q|s|s\d+)\d+\w*)$"
)
EN_STOP = set("""the and is was a an of to in for it very good nice place this with
staff service but not are i we my you they great coffee food best friendly""".split())
LATIN_OTHER = {
    "fr": set("le la les est très tres et une un des pour avec mais pas nous vous c'était du".split()),
    "es": set("el la los las es muy y una un para con pero no por que café".split()),
    "de": set("der die das ist sehr und ein eine für mit aber nicht wir".split()),
    "it": set("il la è molto e una un per con ma non".split()),
}
GOOGLE_OTHER = {"ru", "ko", "zh", "ja", "el", "th", "tr", "de", "fr", "es", "it", "pt"}


def franco_score(norm):
    toks = norm.split()
    w = sum(squash(t) in FRANCO_SQ for t in toks)
    w += min(1.0, 0.5 * sum(t in WEAK_FRANCO for t in toks))
    d = sum(1 for m in DIGIT_IN_WORD.findall(norm) if not NOT_FRANCO_DIGITS.match(m))
    return w + d, len(toks), sum(t in EN_STOP for t in toks)


def language(row):
    if row.emoji_only:
        return "emoji_only"
    if not row.has_text:
        return "none"
    txt = row.text_clean
    ar = len(AR_LETTER.findall(txt))
    lat = len(LAT_LETTER.findall(txt))
    oth = len(OTHER_SCRIPT.findall(txt))
    letters = ar + lat + oth
    if letters == 0:
        return "other"              # digits / symbols only, e.g. "10/10"
    if oth / letters > 0.5:
        return "other"
    if ar / letters >= 0.7:
        return "arabic"
    if ar / letters >= 0.2:
        return "mixed"              # Arabic and Latin both substantial
    # Latin script: English, Franco-Arabic, or another European language
    fs, n, en = franco_score(row.text_norm)
    if fs >= 2 or (fs >= 1 and (n <= 3 or en == 0)):
        return "franco"
    toks = set(row.text_norm.split())
    other_hits = {k: len(toks & v) for k, v in LATIN_OTHER.items()}
    best = max(other_hits, key=other_hits.get)
    if other_hits[best] >= 3 and other_hits[best] > len(toks & EN_STOP):
        return "other"
    g = str(row.comment_language_key) if pd.notna(row.comment_language_key) else ""
    if g in GOOGLE_OTHER:
        return "other"
    return "english"


df["language"] = df.apply(language, axis=1)

# ---------------------------------------------------------------- duplicates
# A review is a duplicate when, in the SAME branch, the same author posted the same text
# again (e.g. on Google's two listings of Family Mall, or a re-post), or when the same
# long text (8+ words) appears more than once from different accounts (copy-paste/spam).
# The same person writing "ممتاز" about two different branches is two real reviews.
# Short generic texts from different people ("Good", "ممتاز") are never duplicates.
# The earliest copy is kept; later copies point to it in `duplicate_of`.
df["_date"] = pd.to_datetime(df["review_date"], errors="coerce")
df = df.sort_values(["_date", "review_id"], na_position="last").reset_index(drop=True)
df["duplicate_of"] = ""
t = df[df.has_text]
ta = t[t.author_key != ""]
first = ta.groupby(["branch", "author_key", "text_norm"]).review_id.transform("first")
hit = first != ta.review_id
df.loc[first[hit].index, "duplicate_of"] = first[hit]
tl = t[t.word_count >= 8]
first = tl.groupby(["branch", "text_norm"]).review_id.transform("first")
hit = (first != tl.review_id) & (df.loc[first.index, "duplicate_of"] == "")
df.loc[first[hit].index, "duplicate_of"] = first[hit]
df["is_duplicate"] = df["duplicate_of"] != ""

# ---------------------------------------------------------------- sentiment from stars
df["star_sentiment"] = pd.cut(df["rating"], bins=[0, 2, 3, 5],
                              labels=["negative", "neutral", "positive"]).astype(str)
df.loc[df["rating"].isna(), "star_sentiment"] = ""

# ---------------------------------------------------------------- flags for next steps
df["in_2025_plus"] = df["_date"] >= "2025-01-01"
df["use_for_text"] = df.has_text & ~df.is_duplicate & df.language.ne("other")
df["use_for_text_2025"] = df.use_for_text & df.in_2025_plus

cols = ["review_id", "branch", "governorate", "area", "status", "review_date", "raw_date",
        "year_month", "in_2025_plus", "rating", "star_sentiment",
        "comment", "text_clean", "text_norm", "comment_translation_en",
        "language", "comment_language_key", "word_count", "has_text", "emoji_only",
        "is_duplicate", "duplicate_of", "use_for_text", "use_for_text_2025",
        "likes", "owner_replied", "edited", "place_id", "google_place_name"]
out = df[cols]
out.to_csv(args.out, index=False, encoding="utf-8-sig")   # -sig so Excel shows Arabic

# ---------------------------------------------------------------- per-branch summary
g = df.groupby("branch")
by = pd.DataFrame({
    "reviews": g.size(),
    "reviews_2025_plus": g.in_2025_plus.sum(),
    "with_text": g.has_text.sum(),
    "usable_text": g.use_for_text.sum(),
    "usable_text_2025_plus": g.use_for_text_2025.sum(),
    "duplicates": g.is_duplicate.sum(),
    "avg_rating_2025_plus": df[df.in_2025_plus].groupby("branch").rating.mean().round(2),
})
lang = pd.crosstab(df[df.use_for_text].branch, df[df.use_for_text].language)
by = by.join(lang.add_prefix("lang_"), how="left")
num = by.columns.drop("avg_rating_2025_plus")
by[num] = by[num].fillna(0).astype(int)     # avg rating stays blank when there are no 2025+ reviews
by.sort_values("usable_text_2025_plus", ascending=False).to_csv(
    args.out_branch, encoding="utf-8-sig")

# ---------------------------------------------------------------- report
n = len(df)
print(f"\nsaved {args.out} ({n} rows) and {args.out_branch} ({len(by)} branches)\n")
print(f"with text:            {df.has_text.sum():>6}  ({df.has_text.mean():.0%})")
print(f"emoji only:           {df.emoji_only.sum():>6}")
print(f"star-only:            {(~df.has_text & ~df.emoji_only).sum():>6}")
print(f"duplicates flagged:   {df.is_duplicate.sum():>6}")
print(f"usable text:          {df.use_for_text.sum():>6}")
print(f"usable text 2025+:    {df.use_for_text_2025.sum():>6}\n")
print("language of usable text (all years / 2025+):")
u = df[df.use_for_text]
print(pd.concat([u.language.value_counts(), u[u.in_2025_plus].language.value_counts()],
                axis=1, keys=["all", "2025+"]).fillna(0).astype(int).to_string())
print("\nstar sentiment (2025+):")
print(df[df.in_2025_plus].star_sentiment.value_counts().to_string())
