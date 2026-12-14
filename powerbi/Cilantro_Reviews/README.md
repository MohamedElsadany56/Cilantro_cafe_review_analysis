# Cilantro Reviews — Power BI project

Open **Cilantro_Reviews.pbip** in Power BI Desktop. It loads the three CSV files in
`powerbi/data/` and opens my three-page report in the Cilantro theme.

The CSVs are not in git. Run `python src/build_powerbi_data.py` first (see the main README),
or view the published version: [live dashboard](https://app.powerbi.com/view?r=eyJrIjoiNWQ5NjA0NTktZjUyNC00MjQwLTgyYzktOTExOGViMWZiN2RkIiwidCI6IjJiNzczZDk5LWYyMjktNDcwNC1iNTYyLTVhMzE5ODgzMTc3OSIsImMiOjh9).

## Pages
1. **Overview** — rating, reviews, 1–2★ share, negative comments, declining branches;
   monthly rating (last 12 months); rating by branch type; product photos; watch list.
2. **Branches** — map (bubble size = reviews); rating change per branch (maroon = down
   0.25★+, green = up 0.25★+); table of all branches.
3. **Customer voice** — negative share per topic; sentiment by language; complaints per
   100 comments by period; table of the reviews themselves.

The four slicers at the top of each page (period, governorate, branch type, branch) filter
everything on that page.

## First open
- If Desktop asks, allow the report format: **File › Options › Preview features** and turn on
  *Power BI Project (.pbip) save option* and *Store reports using enhanced metadata format
  (PBIR)* (on by default from the March 2026 release).
- Press **Refresh** if the visuals are empty.
- After cloning, point the `DataFolder` parameter at your own `powerbi\data\` folder: **Transform data › Edit parameters**
  (keep the trailing backslash).
- The map uses Azure Maps. If it is blank, turn it on under **File › Options › Security ›
  Map and filled map visuals**, or drag *Latitude* and *Longitude* into the map's wells.

## Refreshing with new reviews
1. Scrape, then `python src/build_workbook.py --no-links`
2. `python src/prepare_text.py`, then the Colab notebook (unzip results into `data/results/`)
3. `python src/build_branch_summary.py`, then `python src/build_powerbi_data.py`
4. Refresh in Power BI Desktop.

## Measures (table: Reviews unless noted)
Review Count, Avg Rating, % 1-2 Stars, Comments, Negative Comments, % Negative Comments,
Avg Rating Prev Year, Avg Rating Last 12m, Rating Change (blank when a period has < 50
reviews), Rating Change Color, Declining Branches, Rating Change vs Prev Year.
Review Topics: Mentions, Negative Mentions, % Negative Mentions, Complaints per 100 Comments.

"Previous year" = reviews Google dates as "a year ago" (about Dec 2024–Nov 2025).
"Last 12 months" = Dec 2025–Nov 2026.
