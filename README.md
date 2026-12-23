# Sentiment-Driven Energy Signal Engine

**Does news sentiment lead energy-stock prices, follow them, or show no reliable relationship at all?**

This project downloads daily prices and company news for a basket of GICS Energy-sector stocks, scores every headline for sentiment, and measures how daily sentiment lines up with price moves 1, 3 and 5 trading days ahead and behind. Results are shown in an interactive dashboard.

## What it does

1. **Prices** — full daily split- and dividend-adjusted history from Yahoo Finance (`yfinance`), stored in SQLite.
2. **News** — company headlines from two free sources, stored in SQLite and refreshed incrementally: **Finnhub** (a year of history, free key) and **Yahoo Finance** (the newest articles from different publishers, no key). Repeated stories are removed before analysis.
3. **Sentiment** — each headline scored from -1 (very negative) to +1 (very positive) with VADER.
4. **Alignment** — scores are averaged per trading day. Articles published after the 4 pm New York close, or on weekends and holidays, count towards the *next* trading day, so the analysis never uses information from the future.
5. **Lag correlation** — daily sentiment is correlated with the price move over the next 1/3/5 trading days ("sentiment leads price") and the previous 1/3/5 trading days ("price leads sentiment"), with a rough check for whether each result is larger than chance would produce.
6. **Dashboard** — price and sentiment charts, the lag results in plain English, and the scored headlines.

## Ticker basket

SU (Suncor), CNQ (Canadian Natural Resources), IMO (Imperial Oil), SLB (SLB) and XOM (ExxonMobil), all classified under **GICS Energy** (not Utilities, which is where nuclear-operating utilities such as Constellation and Vistra sit).

## Architecture (model / view / controller)

| Layer | Files | Responsibility |
|---|---|---|
| **Model** | `db.py`, `prices.py`, `news.py`, `sentiment.py`, `analysis.py` | Get, store and analyse data. No screen code. |
| **View** | `app.py` (web dashboard), `main.py` (terminal) | Display results and pass on clicks. No database code or calculations. |
| **Controller** | `controller.py` | Receives requests from a view, asks the model, returns display-ready results. |

Both views talk only to the controller, so a new view can be added without touching the model. Each model file separates *fetching* (needs the internet) from *reshaping* (pure functions), which is what lets the tests run without network access.

## Setup

```bash
pip install -r requirements.txt
pytest                      # runs the tests, no internet needed
```

Yahoo news works with no setup. To also download a year of news history, get a free API key at [finnhub.io](https://finnhub.io) and set it (PowerShell shown):

```powershell
$env:FINNHUB_API_KEY="your-key-here"
```

## Usage

```bash
python main.py              # download prices and news (the first news download takes several minutes)
streamlit run app.py        # open the dashboard
```

The dashboard's sidebar can also refresh prices and news, and accepts the Finnhub key if the environment variable isn't set. Later refreshes only download what is new.

## Project structure

```
main.py          terminal view
app.py           web dashboard view
controller.py    controller + settings
db.py            SQLite helpers and table definitions
prices.py        Yahoo Finance download and storage
news.py          Finnhub download, scoring and storage
sentiment.py     VADER scoring
analysis.py      trading-day alignment, returns, lag correlations
test_pipeline.py tests for the database and price code
test_features.py tests for news, analysis, controller and dashboard
```

## Findings

> *Fill this in after your first full run: which tickers showed a relationship beyond chance, at which lags, and in which direction. "No reliable relationship" is a valid and honest finding.*

## Limitations and design decisions

- **Alpha Vantage was tried first and dropped.** Its free tier no longer includes the adjusted-daily endpoint, full price history, or per-article news sentiment. The project uses no Alpha Vantage data: prices come from `yfinance`, news from Finnhub and Yahoo Finance.
- **Free news has limited history.** Finnhub's free plan keeps about a year of company news, which is a small sample (roughly 250 trading days per ticker). Yahoo only serves its newest articles and cannot be backfilled, but every run adds to the history, so the sample grows over time.
- **Headlines and summaries only.** No free source provides full article text, so sentiment is scored on headlines.
- **Two sources overlap.** The same story often appears in both feeds, so repeats are removed by headline text (ignoring capitalisation and punctuation). Two different headlines about one event still count separately.
- **VADER is a general-purpose scorer**, not finance-specific. A finance model such as FinBERT would likely read headlines more accurately.
- **Rough significance test.** "Beyond chance" uses a simple rule of thumb (|r| > 2/√n, made stricter for overlapping multi-day windows), not a formal statistical test.
- **Only days with news are used.** Days without articles are excluded, not treated as neutral.
- **Correlation is not causation**, and nothing here is a trading signal.

## Future work

- Swap VADER for FinBERT behind the same `score_headline` function
- Flag days when sentiment and price diverge sharply
- Weight recent articles more heavily (time decay)
- Add a second sector to test whether any relationship is sector-specific
- Backtest a simple sentiment-based rule
- Add Reddit, or the GDELT archive (free, decades of history, but no article text or ticker tags), as further text sources