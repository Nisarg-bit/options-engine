# Nifty Desk

![tests](https://github.com/Nisarg-bit/options-engine/actions/workflows/tests.yml/badge.svg)

**A research and paper-trading desk for the Indian derivatives market: NIFTY, BANKNIFTY and
SENSEX options, plus 218 stocks with futures.**

It records live market data on AWS, prices options, runs trading agents that explain each
decision, scores 50 strategies every evening after costs, and publishes it all to a website
that works on a laptop or a phone.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/home-dark.jpg">
  <img alt="Nifty Desk home page: the day's market call, shortcuts, market mood and the day trade" src="docs/screenshots/home.jpg">
</picture>

Built solo, from an Excel/VBA prototype to a Python system with 980+ automated tests.

> **Research and paper trading only.** Nothing in this repository places a real order,
> and nothing here is investment advice or a recommendation to buy or sell any security.
> The author is not a SEBI-registered Research Analyst or Investment Adviser.

## A tour of the site

Screenshots were taken on 30 December 2026 before the market opened, so they show the
29 December session.

### Smart Money: every F&O stock on one screen

![Smart Money: every F&O stock's move since the open, ranked, with the strongest and weakest as tiles](docs/screenshots/smart-money.jpg)

Each line is one stock's move since the open. The strongest and weakest 20 become tiles, and
clicking one opens its chart. Prices refresh about every 10 seconds in market hours, and any of
the last 60 sessions can be replayed.

| | |
|---|---|
| ![Stock chart with order blocks, fair value gaps, structure breaks and liquidity levels](docs/screenshots/smart-money-chart.jpg) | ![Market overview: mood gauge, breadth, India VIX and index ranges](docs/screenshots/market-overview.jpg) |
| **Chart reads:** order blocks, fair value gaps, structure and liquidity, found by fixed rules | **Market overview:** mood, breadth, India VIX and each index's expected range |
| ![Index levels: estimated dealer gamma by strike with call wall, put wall and max pain](docs/screenshots/index-levels.jpg) | ![Stock page: candles with VWAP and optional indicators](docs/screenshots/stock-page.jpg) |
| **Index levels:** call and put walls, gamma flip and max pain (a model estimate) | **Stock page:** intraday to daily candles, indicators and futures positioning |

### Strategies: tested, scored and explained

| | |
|---|---|
| ![Strategies page with one rule opened: what it looks for, how it gets in and out, and its results](docs/screenshots/strategies.jpg) | ![Backtest results for a rule built in the browser](docs/screenshots/backtest.jpg) |
| **50 strategies:** each explained in plain words and re-scored every evening | **Backtest:** build a rule and test it on any F&O stock, in the browser |
| ![Swing Lab: rules ranked by their later-period result with 90% ranges](docs/screenshots/swing-lab.jpg) | ![Research note: score, quarters, strengths, weaknesses and peers](docs/screenshots/research-note.jpg) |
| **Swing Lab:** 23 swing rules on every stock's futures, split into earlier and later periods | **Research note:** a company summary and score, built only from fixed rules |

### Options tools

| | |
|---|---|
| ![Option chain: volatility smile and the ATM straddle through the session](docs/screenshots/option-chain.jpg) | ![Strategy builder: a bull call spread with its legs and payoff chart](docs/screenshots/strategy-builder.jpg) |
| **Option chain:** volatility smile, ATM straddle by the minute, and every strike | **Strategy builder:** 25 strategies with editable legs, payoff and probability of profit |

### Paper trades: see why each one happened

| | |
|---|---|
| ![Index Agent Desk: the agent graph and timeline of a recorded run](docs/screenshots/agent-desk.jpg) | ![Replay: twelve agent steps of a recorded SENSEX trade](docs/screenshots/replay.jpg) |
| **Index agents:** each agent, what it handed on, and the resulting trade | **Replay a day:** step through a recorded run in plain language |
| ![Live map: the agents as a connected picture with their latest calls](docs/screenshots/live-map.jpg) | ![Track record: results after costs, including losing books](docs/screenshots/track-record.jpg) |
| **Live map:** the agents and their latest calls | **Track record:** results after costs, losses included |

### On a phone

<p>
  <img alt="Home page on a phone" src="docs/screenshots/phone-home.jpg" width="250">
  <img alt="Strategies page on a phone" src="docs/screenshots/phone-strategies.jpg" width="250">
  <img alt="Stock page on a phone in the dark theme" src="docs/screenshots/phone-stock-dark.jpg" width="250">
</p>

## What is on the site

| Menu | Pages |
|---|---|
| **Home** | The market in one sentence, today's calls, the week ahead, alerts and your saved shortcuts |
| **Market** | Overview, sectors, index levels, futures build-up, movers, money flow (FII/DII), order blocks, Smart Money, market weather |
| **Options** | Option chain, open interest, strategy builder, structure pricing, today's view, whether selling is worth it, trade sizing |
| **Stocks** | All 218 F&O stocks with charts and research notes; breakout odds from the Time Machine |
| **Strategies** | All 50 strategies, Swing Lab, backtest |
| **Paper trades** | Trades, track record, replay, index agents, stock agents, live map, research results |
| **Learn** | How it works, options basics, data health, all pages |

Press `/` to search pages, stocks and strategies. Light and dark themes are both supported.

## How it works

```mermaid
flowchart LR
    K[Kite Connect<br/>live ticks + quotes] --> C[Collector<br/>ticks to 1-min bars]
    N[NSE daily files,<br/>Yahoo Finance, Wikipedia] --> E
    C --> P[(Parquet store)]
    P --> S3[(S3 backup)]
    P --> M[Pricing and<br/>probability models]
    M --> A[Index options agents<br/>and paper books]
    P --> F[Stock futures agents<br/>SQLite event store]
    P --> T[Smart Money tape]
    P --> E[Evening jobs<br/>strategy scores, Swing Lab,<br/>research notes, replay archive]
    A --> PUB[Publisher]
    F --> PUB
    PUB --> FB[(Firebase)]
    T --> FB
    E --> FB
    FB --> D[Nifty Desk website]
    A --> TG[Telegram reports]
    F --> TG
```

Everything runs unattended on one small AWS server (t4g.small, Mumbai) under systemd. The site
is plain JavaScript that only reads from Firebase, so visitors never reach the trading server.

| Area | What it does | Where |
|---|---|---|
| **Data pipeline** | Turns live option, index and stock ticks into 1-minute bars. On 29 December, NIFTY options alone made 446,250 bars from 1,190 contracts. Includes end-of-day reconciliation and recovery after outages. | [`pipeline/`](pipeline/) |
| **Pricing and probability** | Black-Scholes and Bachelier pricing off the put-call-parity forward, implied volatility, probability of profit, and Monte Carlo odds of a stop being hit | [`quant/`](quant/), [`strategy/`](strategy/) |
| **Index options agents** | Twelve steps, from market data to paper exit, for NIFTY, BANKNIFTY and SENSEX. Every step is recorded. | [`tracking/oa_agents.py`](tracking/oa_agents.py), [guide](docs/index-agent-desk.md) |
| **Stock futures agents** | Seven agents, intraday and swing, long and short, one lot per trade, on a durable event store | [`futures/`](futures/), [full guide](docs/stock-futures.md) |
| **Time Machine** | Replays the rest of the day 10,000 times from a stock's own history to give the odds of a breakout. Advisory only. | [`futures/sf_timemachine.py`](futures/sf_timemachine.py) |
| **Research crew** | Seven parallel agents that look for and test strategy ideas, using Claude. Changes need explicit approval. | [`futures/`](futures/), [guide](docs/strategy-research.md) |
| **Strategy scoring** | Replays every rule on recorded bid/ask quotes after charges, each trading evening | [`research/`](research/), [`pipeline/strategies_nightly.py`](pipeline/strategies_nightly.py) |
| **Delivery** | FastAPI service, a Firebase publisher that writes only what changed, the website and Telegram reports | [`service/`](service/), [`firebase/next/`](firebase/next/) |

## What I found

The project is built to test whether an edge is real, not to assume one. So far, **none is proven**.
Paper results below are to 29 December 2026.

- **The volatility premium exists, but costs consumed it.** Across ten years of expiries,
  short-premium zones finished inside more often than the model said, by about 6 percentage
  points. Measured at the price a seller is actually paid, no holding period from 7 to 60 days
  reached t = 2.
- **Selling the daily NIFTY straddle has lost money.** Over 81 paper sessions it averaged about
  −₹606 a day per lot after costs.
- **The options paper books are down.** Day trades are at −₹39,729 over 53 trades, and
  hold-to-expiry trades at −₹50,902 over 31, on a ₹20 lakh paper account.
- **The best of the 50 strategies is not proof either.** The opening-range breakout shows
  +₹70,394 a lot over 78 sessions, but +₹27,972 without its three best days, and −₹1,205 since it
  was added to the page. With this many rules on the same days, one will look good by luck
  ([details](docs/strategies51-results-2026-12-14.md)).
- **Common swing rules lost money on stock futures.** In Swing Lab's 137,731 backtested trades,
  only 23 of 282 rule-and-exit pairs made money in both the earlier and later periods.
- **Model probabilities were over-confident live.** Early weekly trades predicted about 80%
  probability of profit and achieved about 57%, on a small sample.

Losing results stay on the site on purpose, with sample sizes, so nothing looks stronger than it is.

## Tech stack

Python (pandas, NumPy, SciPy, PyArrow), FastAPI, Kite Connect API, Parquet, SQLite, AWS (EC2,
S3, IAM), systemd, Firebase Realtime Database and Hosting, vanilla JavaScript with SVG and canvas
charts, LangGraph and the Claude API (research crew only), Telegram Bot API, pytest, GitHub Actions.

## Project layout

```
pipeline/   live data, instrument master, Parquet store, calendar, evening jobs
quant/      pricing, volatility, probability, option-chain and market-structure models
strategy/   structures, strategy catalogue, positions, feature store
signals/    daily and live signal generation
tracking/   journals, paper books, index options agents, post-mortems
futures/    stock-futures paper system, Time Machine and research crew
service/    FastAPI endpoints, Firebase publisher, Smart Money tape
research/   strategy scoring, Swing Lab, research notes, studies and replays
firebase/   next/ is the live website; public/ is the previous one; database rules
deploy/     systemd units and install scripts
tools/      maintenance and checking scripts
tests/      980+ pytest tests
docs/       guides, research write-ups and screenshots
```

Modules import each other by name (`import pricing`), because the production
server runs everything from one flat folder. `pytest.ini` puts each folder on the
import path for tests and CI; `env.sh` / `env.ps1` do the same for running a script
by hand. `project_paths.py` finds the `data/` folder in either layout.

## Running it

**The website** needs no credentials. It reads the public data:

```bash
python -m http.server 8790 --directory firebase/next --bind 127.0.0.1
```

Then open http://127.0.0.1:8790/

**The Python code** needs Python 3.12 or later:

```bash
pip install -r requirements.txt
pytest -q            # no market data or credentials needed
source env.sh        # (Windows: . .\env.ps1) then e.g. python research/replay.py
```

To run against live data you need a Kite Connect subscription and a `.env` in the
project root (never committed):

```
KITE_API_KEY=
KITE_API_SECRET=
KITE_USER_ID=
KITE_PASSWORD=
KITE_TOTP_SEED=
TELEGRAM_TOKEN=
TELEGRAM_CHAT_ID=
BACKUP_BUCKET=s3://your-bucket
```

Server setup is in [`infra/SETUP.md`](infra/SETUP.md) and the systemd units and install
scripts are in [`deploy/`](deploy/). Market data from Kite Connect and NSE is not included.

## Roadmap

- Find an edge that holds on new data after real costs; until then, everything stays on paper
- One paper book sized by risk
- Small, manually approved live orders only after a long paper record, under SEBI's retail-algo rules

## Credits

- Smart Money, Swing Lab and the research-note rules are adapted from
  [Market Lab](https://github.com/heysanjeevv/market-lab) (MIT). See [THIRD_PARTY.md](THIRD_PARTY.md).
- The Time Machine is ported from
  [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) (MIT).

## Author

**Nisarg** · Computer Science (Data Science) student, Monash University, Melbourne
