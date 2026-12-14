"""
Scores sentiment and tags topics with free, open-source models.

I ran this on Google Colab (free GPU) with notebooks/cilantro_step2_colab.ipynb,
but it also runs locally. It is self-contained on purpose (no import from paths.py)
so I can upload just this file to Colab.

Input : reviews_prepared.csv   (from prepare_text.py)
Output: reviews_scored.csv     one row per review with text: model sentiment, final
                               sentiment, topics (one True/False column per topic)
        review_topics.csv      long format: one row per review x topic (for Power BI)
        branch_topics.csv      per branch x topic: mentions, % negative, net sentiment
        branch_monthly.csv     per branch x month: all reviews (incl. star-only) + text
        topics.csv             my keyword list - created on first run if missing; I tuned it and reran

Sentiment models (downloaded once from Hugging Face, ~1.5 GB total, then run offline):
  English         cardiffnlp/twitter-roberta-base-sentiment-latest
  Arabic          CAMeL-Lab/bert-base-arabic-camelbert-da-sentiment  (dialect Arabic)
  Franco / mixed  cardiffnlp/twitter-xlm-roberta-base-sentiment     (multilingual)
Results are cached in sentiment_cache.csv, so a rerun only scores new reviews.

Setup:  pip install torch transformers sentencepiece protobuf
Run:    python src/analyze_reviews.py                # 2025+ reviews (default)
        python src/analyze_reviews.py --all-years
        python src/analyze_reviews.py --stars-only   # skip the models, sentiment from stars
In the repo, inputs come from data/ and outputs go to data/results/.
Anywhere else (e.g. Colab), everything is read from and written to the current folder.
"""
import argparse
import hashlib
import re
import sys
import time
from pathlib import Path

import pandas as pd

# Inside the repo use data/...; on Colab (file uploaded alone) use the current folder.
_root = Path(__file__).resolve().parents[1]
if (_root / "data" / "reference").is_dir():
    IN_DIR, TOPICS_DIR, OUT_DIR = _root / "data" / "interim", _root / "data" / "reference", _root / "data" / "results"
else:
    IN_DIR = TOPICS_DIR = OUT_DIR = Path(".")

ap = argparse.ArgumentParser()
ap.add_argument("--input", default=str(IN_DIR / "reviews_prepared.csv"))
ap.add_argument("--topics", default=str(TOPICS_DIR / "topics.csv"))
ap.add_argument("--cache", default=str(OUT_DIR / "sentiment_cache.csv"))
ap.add_argument("--outdir", default=str(OUT_DIR), help="where the result CSVs are written")
ap.add_argument("--all-years", action="store_true", help="score all years, not only 2025+")
ap.add_argument("--stars-only", action="store_true", help="no models: sentiment from stars")
ap.add_argument("--batch-size", type=int, default=32)
ap.add_argument("--min-reviews", type=int, default=30,
                help="branches with fewer text reviews are marked small_sample in branch_topics")
args = ap.parse_args()
OUT = Path(args.outdir)
OUT.mkdir(parents=True, exist_ok=True)

MODELS = {
    "english": "cardiffnlp/twitter-roberta-base-sentiment-latest",
    "arabic": "CAMeL-Lab/bert-base-arabic-camelbert-da-sentiment",
    "multi": "cardiffnlp/twitter-xlm-roberta-base-sentiment",
}
ROUTE = {"english": "english", "arabic": "arabic", "franco": "multi", "mixed": "multi"}
CONF_MIN = {"english": 0.60, "arabic": 0.60, "multi": 0.75}   # below this -> use stars

# ============================================================ topic keywords
# One keyword per line. Matching uses the normalized text (lowercase, Arabic letter
# variants unified: أإآ->ا, ة->ه, ى->ي, stretched letters shortened).
#  - Latin words match whole words; end a keyword with * to match word starts
#    (price* -> price, prices, pricey). Multi-word phrases are allowed.
#  - Arabic keywords also match with the usual prefixes (و ف ب ل ك ال لل) and with
#    endings when they end in * (موظف* -> موظفين, الموظفه).
DEFAULT_TOPICS = {
    "coffee_drinks": """coffee*, latte*, cappuccino*, capuccino*, espresso*, americano*, mocha*, macchiato*,
        frappe*, frappuccino*, frapp*, matcha*, tea, chai, drink*, beverage*, shake*, milkshake*, smoothie*,
        juice*, lemonade, mojito*, iced, hot chocolate, chocolate*, flat white, spanish latte, caramel*,
        syrup*, beans, cortado*, turkish coffee, 2ahwa*, ahwa*, 2hwa*, mashrob*, mashroob*,
        قهوه*, كوفي*, لاتيه*, كابتشينو*, كابوتشينو*, اسبريسو*, امريكانو*, موكا*, فرابيه*, فرابتشينو*,
        ماتشا*, شاي, مشروب*, مشاريب*, درينك*, كورتادو*, اسبانش*, سبانش*, عصير*, سموزي*, ميلك شيك, موهيتو*, ايس كوفي, نسكافيه*""",
    "food": """food*, sandwich*, sandwitch*, croissant*, cake*, cheesecake*, dessert*, salad*, breakfast*,
        pastr*, cookie*, muffin*, donut*, doughnut*, pizza*, pasta*, burger*, meal*, waffle*, brownie*,
        tiramisu*, bagel*, toast*, panini*, wrap*, sweets, snack*, fries, omelet*, eggs, akl, fetar,
        اكل*, ساندوتش*, سندوتش*, ساندويتش*, كرواسون*, كرواسان*, كيك*, تشيز*, حلويات*, سلطه*, سلاطه*,
        فطار*, فطور*, وجبه*, وجبات*, بيتزا*, باستا*, برجر*, وافل*, براوني*, تيراميسو*, توست*, دونات*, كوكيز*""",
    "staff_service": """staff*, service*, servic*, waiter*, waitress*, barista*, employee*, team, crew,
        manager*, cashier*, friendly, unfriendly, polite, rude*, helpful, unhelpful, hospitality,
        hospitable, welcom*, attitude, respectful, disrespect*, professional, unprofessional, kind,
        smile*, smiling, customer service, thank, thanks, thankyou, mo7trm*, mohtrm*, mohtarm*,
        ta3amol*, t3amol*, ta3amul*, shokran*,
        خدمه*, موظف*, طاقم*, ستاف*, ويتر*, باريستا*, كاشير*, معامله*, تعامل*, ذوق*, محترم*, استقبال*,
        ادب*, مدير*, شكر*, لطيف*, بشوش*, ابتسام*, boss, supervisor*, مشرف*,
        mohamed, mohammed, mohamad, ahmed, ahmad, mahmoud, ali, omar, youssef, yousef, mostafa, moustafa,
        adham, muhab, mohab, mouhab, seif, saif, tarek, tareq, eman, iman, nada, shimaa, shaimaa, sara,
        sarah, mariam, maryam, nour, salma, rehab, fatma, fatima, hussein, hussien, islam, eslam,
        karim, kareem, amr, hassan, khaled, ibrahim, ziad, abdelrahman, abdo, hamza, yassin, yassine,
        marwan, moaz, moatz, menna, habiba, aya, yasmin, yasmine, rana, dina, heba, mai, esraa, nahla,
        shrouk, shorouk, basem, bassem, ragab, saleh, sayed, waleed, walid, samer, fady, fadi, gamal,
        محمد, احمد, محمود, عمر, يوسف, مصطفي, ادهم, مهاب, طارق, ايمان, ندي, شيماء, ساره, مريم, سلمي,
        رحاب, فاطمه, حسين, اسلام, كريم, عمرو, حسن, خالد, ابراهيم, زياد, عبدالرحمن, عبده, حمزه, ياسين,
        مروان, معاذ, منه, حبيبه, ايه, ياسمين, رنا, دينا, هبه, اسراء, نهله, شروق, باسم, رجب, صالح,
        سيد, وليد, سامر, فادي""",
    "speed_wait": """slow*, wait, waited, waiting, delay*, fast, quick*, took long, long time,
        took forever, queue, minutes, speed, est2nit*, et2akhar*,
        تاخير*, تاخر*, اتاخر*, انتظار*, استنيت*, استنينا*, بطء*, بطي*, سريع*, سرعه*, طابور*, دقيقه*,
        دقايق*, نص ساعه""",
    "price_value": """price*, expensive*, cheap*, overpric*, value, worth, money, minimum charge, cost*,
        pricey, affordable, reasonabl*, budget, ghaly*, 8aly*, ghalya, as3ar*, se3r*, fulus, felous,
        سعر*, اسعار*, غالي*, رخيص*, فلوس*, مينيمم*, حد ادني, تمن*, يستاهل*, مبالغ*""",
    "order_accuracy": """wrong order, wrong drink, wrong item, wrong*, forgot my, forgot the, forgot to, forgotten, missing,
        mixed up, mix up, incorrect, never came, didnt get, remade, remake, 8alat, ghalat,
        الاوردر غلط, اوردر غلط, الطلب غلط, طلب غلط, غلط في الاوردر, غلط في الطلب, نسيو*, نسيوا*, ناقص*, مش اللي طلبته""",
    "cleanliness": """clean*, dirty, dirt*, hygien*, unhygien*, bathroom*, toilet*, restroom*, washroom*,
        wc, flies, insect*, cockroach*, smell*, stink*, sticky, dust*, nedif*, nedef*, nadif*, wesekh*,
        نضيف*, نظيف*, نظافه*, نضافه*, وسخ*, وساخه*, حمام*, تواليت*, ريحه*, صرصار*, صراصير*, دبان*, ذباب*""",
    "atmosphere_seating": """atmospher*, ambian*, ambienc*, vibe*, cozy, cosy, calm, quiet, noisy, noise,
        loud, crowd*, music, song*, seat*, chair*, table*, sofa*, couch*, spacious, tiny, cramped, view*,
        outdoor*, indoor*, terrace, balcony, decor*, comfort*, relax*, smoking, smoke*, air condition*,
        hady*, za7ma*, zahma*, 23da, 2a3da, a3da, gaw,
        جو, هادي*, هدوء*, دوشه*, زحمه*, مزحوم*, موسيقي*, مزيكا*, اغاني*, قعده*, كراسي*, كرسي*, ترابيزه*,
        منظر*, اطلاله*, تكييف*, سجاير*, تدخين*, مريح*, راحه*, واسع*, ضيق*, ديكور*""",
    "wifi_work": """wifi, wi fi, internet, charger*, socket*, outlet*, plug*, laptop*, study*, work,
        working, remote work, mozakra*, mzakra*,
        واي فاي, وايفاي, نت, انترنت*, شاحن*, فيشه*, مذاكره*, اذاكر*, لابتوب*""",
    "delivery_app": """delivery, deliver*, talabat, app, online, takeaway, take away, takeout, pickup,
        pick up, instashop, elmenus, breadfast,
        دليفري*, ديليفري*, توصيل*, مندوب*, مناديب*, اونلاين, تطبيق*, ابلكيشن*, تيك اواي""",
    "payment_billing": """card*, visa, cash, payment, receipt*, bill*, invoice, charged, overcharg*,
        change back, service charge, vat, tax*,
        فيزا, دفع*, فاتوره*, الباقي, الحساب, ضريبه*""",
    "parking_location": """parking, location, located, accessible, entrance, easy to find, garage, traffic,
        ركن*, باركينج*, جراج*, موقع*, مرور""",
}

AR = re.compile(r"[\u0600-\u06FF]")


def normalize(t):
    """Same normalization as prepare_text.py (keep the two in sync)."""
    t = str(t).lower()
    t = re.sub("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200d]", " ", t)
    t = re.sub(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]", "", t).replace("\u0640", "")
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    t = re.sub(r"[^\w\s*]", " ", t)
    t = re.sub(r"(.)\1{2,}", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def write_default_topics(path):
    rows = [(topic, k.strip()) for topic, words in DEFAULT_TOPICS.items()
            for k in words.replace("\n", " ").split(",") if k.strip()]
    out = pd.DataFrame(rows, columns=["topic", "keyword"]).drop_duplicates()
    out.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"created {path} ({len(out)} keywords, {out.topic.nunique()} topics) - I can edit it and rerun to tune")


def compile_topics(path):
    kw = pd.read_csv(path, encoding="utf-8-sig").dropna()
    pats = {}
    for topic, grp in kw.groupby("topic"):
        parts = []
        for k in grp.keyword:
            k = normalize(k.strip())
            if not k:
                continue
            star = k.endswith("*")
            k = k.rstrip("*").strip()
            body = r"\s+".join(re.escape(x) for x in k.split())
            if AR.search(k):
                # Arabic: optional clitic prefixes, optional endings only with *
                # very short words (جو, نت) only take ال-type prefixes, so كنت / بجو don't match
                core = k.replace(" ", "")
                pre = r"(?:[وفبلك])?(?:ال|لل)?" if len(core) > 2 else r"(?:[وفبع]?ال|لل)"
                end = r"\S*" if star else r"(?:ه|ها|هم|ين|ات|و)?"
                parts.append(rf"(?<!\S){pre}{body}{end}(?!\S)")
            else:
                end = r"\w*" if star else ""
                parts.append(rf"\b{body}{end}\b")
        pats[topic] = re.compile("|".join(parts))
    return pats


# ============================================================ load data
if not Path(args.input).exists():
    sys.exit(f"{args.input} not found - run src/prepare_text.py first")
allrev = pd.read_csv(args.input, low_memory=False, encoding="utf-8-sig",
                     dtype={"comment_translation_en": str})
allrev["in_2025_plus"] = allrev["in_2025_plus"].astype(str).str.lower() == "true"
flag = "use_for_text" if args.all_years else "use_for_text_2025"
allrev[flag] = allrev[flag].astype(str).str.lower() == "true"
df = allrev[allrev[flag]].copy()
df["text_norm"] = df["text_norm"].fillna("").astype(str)
print(f"{len(df)} reviews with text in scope ({'all years' if args.all_years else '2025+'})")

# ============================================================ sentiment
df["model"] = df["language"].map(ROUTE).fillna("multi")
df["_key"] = (df["review_id"].astype(str) + "|" +
              df["text_clean"].astype(str).map(lambda s: hashlib.md5(s.encode("utf-8")).hexdigest()[:10]))
probs_cols = ["p_negative", "p_neutral", "p_positive"]

if args.stars_only:
    for c in probs_cols:
        df[c] = float("nan")
else:
    cache = pd.read_csv(args.cache) if Path(args.cache).exists() else pd.DataFrame(
        columns=["_key", "model"] + probs_cols)
    todo = df[~df["_key"].isin(cache["_key"])]
    print(f"sentiment: {len(df) - len(todo)} cached, {len(todo)} to score")
    if len(todo):
        try:
            import torch
            from transformers import AutoTokenizer, pipeline
        except ImportError:
            sys.exit("missing packages - run:  pip install torch transformers sentencepiece protobuf\n"
                     "(or run with --stars-only to skip the models)")
        device = 0 if torch.cuda.is_available() else -1
        new = []
        for m, grp in todo.groupby("model"):
            name = MODELS[m]
            print(f"  loading {name} (first time downloads it) ...")
            try:
                tok = AutoTokenizer.from_pretrained(name)
            except Exception as e:      # e.g. protobuf/sentencepiece version clash
                print(f"  fast tokenizer failed ({type(e).__name__}); trying the slow one ...")
                tok = AutoTokenizer.from_pretrained(name, use_fast=False)
            clf = pipeline("text-classification", model=name, tokenizer=tok, device=device,
                           top_k=None, truncation=True, max_length=256)
            texts = grp["text_clean"].astype(str).str.slice(0, 2000).tolist()
            t0 = time.time()
            out = []
            for i in range(0, len(texts), args.batch_size):
                out += clf(texts[i:i + args.batch_size], batch_size=args.batch_size)
                done = min(i + args.batch_size, len(texts))
                print(f"\r  {m}: {done}/{len(texts)}  ({time.time() - t0:.0f}s)", end="", flush=True)
            print()
            idx2 = {0: "negative", 1: "neutral", 2: "positive"}
            for key, res in zip(grp["_key"], out):
                p = {"negative": 0.0, "neutral": 0.0, "positive": 0.0}
                for r in res:
                    lab = str(r["label"]).lower()
                    if lab.startswith("label_"):
                        lab = idx2[int(lab.split("_")[1])]
                    for k in p:
                        if lab.startswith(k[:3]):
                            p[k] = float(r["score"])
                new.append({"_key": key, "model": m, "p_negative": p["negative"],
                            "p_neutral": p["neutral"], "p_positive": p["positive"]})
            # save after each model, so a crash in a later model keeps this work
            cache = pd.concat([cache, pd.DataFrame(new)], ignore_index=True) \
                .drop_duplicates("_key", keep="last")
            cache.to_csv(args.cache, index=False)
            new = []
            del clf
            if device == 0:
                torch.cuda.empty_cache()
    df = df.drop(columns=["model"]).merge(cache.drop_duplicates("_key", keep="last"),
                                          on="_key", how="left")

df["model_sentiment"] = df[probs_cols].idxmax(axis=1, skipna=True).str.replace("p_", "") \
    if df[probs_cols].notna().any().any() else ""
df["model_confidence"] = df[probs_cols].max(axis=1).round(3)
df["sentiment_score"] = (df["p_positive"] - df["p_negative"]).round(3)   # -1 .. +1

# final sentiment: trust the model when it is confident, otherwise fall back to stars
thr = df["model"].map(CONF_MIN).fillna(0.75) if "model" in df else 1.1
use_model = df["model_confidence"].ge(thr) & df["model_sentiment"].ne("")
df["final_sentiment"] = df["star_sentiment"].where(~use_model, df["model_sentiment"])
df["sentiment_source"] = use_model.map({True: "model", False: "stars"})
# flag reviews where text and stars clearly disagree (worth reading)
df["stars_disagree"] = (
    (df["model_sentiment"].eq("negative") & df["model_confidence"].ge(0.7) & df["rating"].ge(4)) |
    (df["model_sentiment"].eq("positive") & df["model_confidence"].ge(0.7) & df["rating"].le(2))
)

# ============================================================ topics
if not Path(args.topics).exists():
    write_default_topics(args.topics)
pats = compile_topics(args.topics)
topic_names = list(pats)
for t, p in pats.items():
    df[f"topic_{t}"] = df["text_norm"].str.contains(p, regex=True)
tcols = [f"topic_{t}" for t in topic_names]
df["topic_count"] = df[tcols].sum(axis=1)
df["topics"] = df[tcols].apply(lambda r: "|".join(t for t, v in zip(topic_names, r) if v), axis=1)
df.loc[df["topic_count"] == 0, "topics"] = "general_only"   # "Nice", "ممتاز", "To7fa" ...

# ============================================================ outputs
keep = ["review_id", "branch", "governorate", "area", "status", "review_date", "year_month",
        "rating", "star_sentiment", "language", "text_clean", "comment_translation_en",
        "model_sentiment", "model_confidence", "sentiment_score", "p_negative", "p_neutral",
        "p_positive", "final_sentiment", "sentiment_source", "stars_disagree",
        "topics", "topic_count"] + tcols + ["likes", "owner_replied", "place_id"]
df[keep].to_csv(OUT / "reviews_scored.csv", index=False, encoding="utf-8-sig")

long = df.assign(topic=df["topics"].str.split("|")).explode("topic")
long = long[["review_id", "branch", "governorate", "year_month", "rating", "final_sentiment",
             "sentiment_score", "topic"]]
long.to_csv(OUT / "review_topics.csv", index=False, encoding="utf-8-sig")

n_text = df.groupby("branch").size().rename("text_reviews")
bt = long.groupby(["branch", "topic"]).agg(
    mentions=("review_id", "size"),
    avg_rating=("rating", "mean"),
    pct_negative=("final_sentiment", lambda s: (s == "negative").mean()),
    pct_positive=("final_sentiment", lambda s: (s == "positive").mean()),
).reset_index().merge(n_text, on="branch")
bt["share_of_reviews"] = bt["mentions"] / bt["text_reviews"]
bt["net_sentiment"] = bt["pct_positive"] - bt["pct_negative"]
bt["small_sample"] = (bt["text_reviews"] < args.min_reviews) | (bt["mentions"] < 10)
for c in ["avg_rating", "pct_negative", "pct_positive", "share_of_reviews", "net_sentiment"]:
    bt[c] = bt[c].round(3)
bt.to_csv(OUT / "branch_topics.csv", index=False, encoding="utf-8-sig")

scope = allrev if args.all_years else allrev[allrev["in_2025_plus"]]
bm = scope.groupby(["branch", "year_month"]).agg(
    reviews=("review_id", "size"), avg_rating=("rating", "mean"),
    pct_1_2_stars=("rating", lambda s: (s <= 2).mean())).reset_index()
tm = df.groupby(["branch", "year_month"]).agg(
    text_reviews=("review_id", "size"),
    pct_negative_text=("final_sentiment", lambda s: (s == "negative").mean()),
    avg_sentiment_score=("sentiment_score", "mean")).reset_index()
bm = bm.merge(tm, on=["branch", "year_month"], how="left")
bm[["text_reviews"]] = bm[["text_reviews"]].fillna(0).astype(int)
bm.round(3).to_csv(OUT / "branch_monthly.csv", index=False, encoding="utf-8-sig")

# ============================================================ report
print(f"\nsaved reviews_scored.csv, review_topics.csv, branch_topics.csv, branch_monthly.csv in {OUT}\n")
print("final sentiment:", df["final_sentiment"].value_counts().to_dict())
if not args.stars_only:
    print("source:", df["sentiment_source"].value_counts().to_dict(),
          "| text/stars disagree:", int(df["stars_disagree"].sum()))
    print("\nmodel sentiment by language:")
    print(pd.crosstab(df["language"], df["model_sentiment"]).to_string())
cov = (df["topic_count"] > 0).mean()
print(f"\nreviews with at least one topic: {cov:.0%} (the rest are short general praise/complaints)")
tt = long[long.topic != "general_only"].groupby("topic").agg(
    mentions=("review_id", "size"),
    pct_negative=("final_sentiment", lambda s: round((s == "negative").mean() * 100, 1)))
print(tt.sort_values("mentions", ascending=False).to_string())
