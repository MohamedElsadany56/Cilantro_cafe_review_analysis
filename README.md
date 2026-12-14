# Cilantro Café — Google Maps Review Analysis (Egypt)

I collected and analyzed **38,000+ Google Maps reviews** from **66 Cilantro café branches** across Egypt, to understand what customers praise, what they complain about, and which branches are slipping.

**[View the live Power BI dashboard](https://app.powerbi.com/view?r=eyJrIjoiNWQ5NjA0NTktZjUyNC00MjQwLTgyYzktOTExOGViMWZiN2RkIiwidCI6IjJiNzczZDk5LWYyMjktNDcwNC1iNTYyLTVhMzE5ODgzMTc3OSIsImMiOjh9)** · [PDF export](docs/dashboard.pdf)

---

## Key findings (reviews from 2025 onward)

| | |
|---|---|
| Average rating | **4.55 / 5** across 14,799 reviews |
| Most-mentioned topic | **Staff**, in 56% of comments |
| Most negative topics | **Billing** (69% of mentions negative), **wrong orders** (64%) |
| Waiting-time complaints | up from **0.96 → 1.56** per 100 comments |
| Branch type | Mall branches average **4.68** vs **4.28** for club, campus and hospital branches |
| Watch list | **6 branches** dropped 0.25★ or more in the last 12 months |

## How I built it

```
Google Maps ──► scraper ──► SQLite ──► clean + map branches ──► prepare text ──► sentiment + topics ──► Power BI
               (config/)   data/raw    build_workbook.py       prepare_text.py   analyze_reviews.py     powerbi/
                                                                                 (Google Colab, GPU)
```

1. **Data collection** — I scraped the reviews with [google-reviews-scraper-pro](https://github.com/georgekhananaev/google-reviews-scraper-pro) (SeleniumBase). My scrape configs are in `config/`.
2. **Branch verification** — Cilantro's official store map lists 34 branches; Google Maps has 60+ listings (closed, renamed, duplicates, branches inside clubs and hospitals). I checked each one by hand and kept the result in `data/reference/branches.csv` and `data/reference/manual_map.csv` (Google place ID → branch).
3. **Cleaning** — `build_workbook.py` maps every review to a branch and drops personal fields. `prepare_text.py` cleans the text, detects the language (Arabic / English / Franco-Arabic / mixed) and removes duplicates.
4. **Sentiment and topics** — `analyze_reviews.py` runs a different open-source model for each language. When a model isn't confident, it falls back to the star rating. It also tags 12 complaint topics using a keyword list I wrote and tuned (`data/reference/topics.csv`).
5. **Branch summary** — `build_branch_summary.py` compares two periods per branch and labels the trend.
6. **Dashboard** — `build_powerbi_data.py` writes the model tables. The report is a Power BI Project (PBIP), so its pages, visuals and DAX measures are plain text files in git.

### Sentiment models

| Language | Model |
|---|---|
| English | `cardiffnlp/twitter-roberta-base-sentiment-latest` |
| Arabic (dialect) | `CAMeL-Lab/bert-base-arabic-camelbert-da-sentiment` |
| Franco-Arabic / mixed | `cardiffnlp/twitter-xlm-roberta-base-sentiment` |

I checked the results against **130 reviews I labelled by hand**. The final sentiment (model plus star fallback) was **96%** accurate. The models alone scored 89%, and stars alone 94%.

## Problems I ran into

- **The scraper landed on the wrong branch.** It searches by the place name, so "Nile City Tower" opened "Nile Tower". I fixed it by building URLs from the Google place ID with a nonsense name (`zzqxv`), so the ID decides which place opens (see `config/nile_city_tower.yaml`).
- **Google has no exact dates for older reviews.** Anything older than about 12 months shows only as "a year ago", which can mean 12 to 23 months. So I didn't build a fake monthly trend. Instead I compare two periods: *Previous year* (the "a year ago" reviews) and *Last 12 months*.
- **Franco-Arabic.** Comments like *"el service kan 7elw awy"* confuse standard language detection and the models. I wrote a rule-based detector (a Franco word list, digits used as letters, stretched letters squashed), and I trust the star rating when the model isn't confident.
- **Incomplete scrapes.** Some branches stopped early. I found them by comparing my counts with the counts Google Maps shows, then re-scraped from Jan 2025 (`config/rescrape_2025.yaml`).

## Repository layout

```
config/                 my scraper configs (one per scrape run)
src/
  paths.py              all file locations in one place
  export_all.py         backup: whole database to one CSV
  check_places.py       review count + scrape status per Google listing
  build_workbook.py     map reviews to branches, drop personal fields -> Excel + CSV
  prepare_text.py       clean text, detect language, flag duplicates
  analyze_reviews.py    sentiment models + topic tagging (runs on Colab or locally)
  build_branch_summary.py  per-branch periods, rating change, trend
  build_powerbi_data.py the three tables the dashboard reads
notebooks/              the Colab notebook for the model step
data/reference/         hand-checked branch list, place-ID mapping, branch types, topic keywords
powerbi/Cilantro_Reviews/   Power BI project (PBIP: TMDL model + PBIR report)
powerbi/theme/          Cilantro colour theme
docs/                   dashboard PDF export
```

These folders are **not** in git: `data/raw`, `data/interim`, `data/results`, `powerbi/data` and the scraper itself (see [Data and privacy](#data-and-privacy)).

## Running it

```bash
# 1. scraper (separate repo, unmodified; I used release v1.4.0)
git clone https://github.com/georgekhananaev/google-reviews-scraper-pro.git
cd google-reviews-scraper-pro && pip install -r requirements.txt
python start.py --config ../config/all_branches.yaml      # writes ../data/raw/cilantro_reviews.db
cd ..

# 2. my pipeline (run from the repo root)
pip install -r requirements.txt
python src/build_workbook.py --no-links
python src/prepare_text.py
python src/analyze_reviews.py          # or notebooks/cilantro_step2_colab.ipynb on a free GPU
python src/build_branch_summary.py
python src/build_powerbi_data.py
```

Then open `powerbi/Cilantro_Reviews/Cilantro_Reviews.pbip` in Power BI Desktop. Set the `DataFolder` parameter to your `powerbi\data\` folder and press **Refresh**.

## Tools

Python (pandas, SQLite), SeleniumBase, Hugging Face Transformers, Google Colab, Power BI (DAX, Power Query, PBIP / TMDL).

## Data and privacy

The raw reviews include reviewer names and profile links, so I keep all scraped data out of this repo. The dashboard tables contain no reviewer names, only the review text, rating, date and my labels. This is a personal portfolio project. It is not affiliated with Cilantro, and collecting data from Google Maps is subject to Google's Terms of Service.
