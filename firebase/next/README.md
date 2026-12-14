# Nifty Desk Next

A simpler, separate version of the site, built for clarity. It is not deployed. The current site (`firebase/public`) is untouched, and the hosting config only serves `public`, so a normal deploy never publishes this folder.

## What it is

One promise: **an options co-pilot that shows why it took or skipped every trade.**

| Tab | What it shows |
|---|---|
| **Today** | The market in one sentence, today's call per index (what was traded, what it bets on in plain words, live paper P&L, why), stock futures, an alerts feed, and the track record at a glance. Special days (expiry, market closed) are explained up front. **This week** sets out the desk's own model for the days to each index's next expiry: its call and odds, what agrees or disagrees (foreign investors' 5-day flow, put-call OI ratio, dealer gamma), the 1σ week range from VIX, the put and call walls, the model's 1%-sized pick and the close that would cancel the view. |
| **Markets** | Eight sections, with jump links: mood; **index positioning** (estimated dealer gamma by strike from the published chain: call wall, put wall, gamma flip, max pain; a model estimate, since who holds the open interest is assumed); the sector heatmap; 52-week highs and lows; gainers and losers; who is building positions, plus **every stock future** in a filterable table; money flow (FII/DII tiles and chart, the published top-8 net buying/selling and fastest in/out, and the sector ribbons from the old Market Pulse page); and **order blocks** for the 24 most active stocks. Every list has a "View all" button, except the money-flow lists, which are published as the top 8 only. Data: `/live/pulse` and `/live/chain`. |
| **Replay** | Any recent recorded run played back step by step, agent by agent, in plain language. These are recorded events, not a simulation. |
| **Trades** | Open and recent paper trades, with plain explanations and links to replay them. Also lists the original paper book's history. |
| **Track record** | Two featured strategies: the options bot (day and hold books) and the NIFTY breakout test. Shows results after costs, win rate, worst dip, the equity curve, and a "sessions before judging" meter. |
| **Learn** | How the bot works and a glossary, with no jargon, plus the paper-only / not-advice / SEBI note. |
| **Index Agent Desk** (`#agentdesk`, opened from Lab) | The full desk, inside this site and in its theme: the agent graph, each agent's checks and decisions, timeline, chart and paper trade. `desk.js` and `desk.css` are copies of the live site's `firebase/public/agentdesk.*`. Their only changes: no extra nav button, and a "Back to Lab" link. The end of `next.css` points the desk's colour tokens at this site's tokens. |
| **Lab sections** (`#lab/<section>`) | Every other section of the current site opens here too: Agent Pilot, Stock Futures, Options, Strategy builder, Option chain, Open interest, Structure price, Market Pulse, Market weather, Opportunity, The trade, Results, Learn the basics and Data health. They run from `lab/`, an embedded copy of `firebase/public`. The copy's changes: relative paths, no service worker or manifest, Firebase forced via `window.RTDB_URL`, and `lab-embed.js` / `lab-embed.css` added. The add-ons open the section, follow this site's light/dark choice, hide the old header and menu, and map every old colour token to this palette. The frame grows to fit the section, so the page has one scrollbar. |
| **Lab** | Links to everything advanced on the current site (Index Agent Desk, Agent Pilot, chain, OI, research) and the list of all experiments. |
| **Smart Money** (`ml/smart.html`, button on Markets) | Market Lab's Smart Money page (MIT, see `THIRD_PARTY.md`), in Market Lab's own look: every F&O stock's move since the open, the waterfall, the 20 strongest and weakest as tiles, sector chips, index cards, and a pop-up chart (1m / 5m / 15m / 1H) with order blocks, FVGs, structure, liquidity and VWAP. Its `/api/...` calls are answered in the browser by `ml/mlapi.js` from `/ml` (see Data); the chart's read is computed by `ml/mlsmc.js`. Its Replay bar plays back any of the last 60 sessions from `/replay` (button also on the Replay tab). Clicking a stock also shows its research note under the chart, from `/research/<KEY>` (preview with test data: `?researchfixture=<file>`). Preview with test data: `ml/smart.html?fixture=<file from ml_tape.py --once --out>`. |
| **Stock page timeframes** (Markets → sector → stock) | `15m · future` (today's nearest-month future), `5m` / `15m` / `1h` built in the browser from the cash 1-minute bars in `/ml/bars1m/<KEY>` (last 2 or 5 sessions), and `Daily` from `/daily/<KEY>` (about a year, adjusted for splits and bonuses). |
| **Sectors vs NIFTY** (Markets) | Today / week / month switch, from the daily history. |
| **Research note** (bottom of every stock page) | `/research/<KEY>`: what the company does, last four quarters, valuation against F&O peers, a score out of 100 with its seven parts, a SWOT and the economy drivers. Market Lab's rules on Yahoo Finance and Wikipedia data (NSE refuses our requests). |
| **Swing Lab** (Markets → "Swing Lab", `#markets/swing`; a card on every stock page) | `/swing/summary`, `/swing/radar`, `/swing/sym/<KEY>`: Market Lab's 23 swing rules and 7 exits backtested on every F&O stock's continuous futures, long and short, after charges, split into an earlier and a later part with 90% ranges; plus the rules that fired at the last close. Research only. |
| **Strategies** (Markets → "Strategies", `#markets/strategies`, `strat.js`) | `/strategies/summary` (40 option rules scored each evening on recorded quotes, `pipeline/strategies_nightly.py`) and `/strategies/daily` (the daily stock rules, from `lab_nightly.py`). Rules in words, running total, last five sessions, and which one places the intraday paper trade. |
| **Backtest** (Markets → "Backtest your own rule", `#markets/backtest`, `bt.js`) | A rule builder that runs in the browser on `/daily` and `/ml/bars1m`. |

## Charts

Charts are drawn as inline SVG, with no chart library. Every chart has a hover tooltip.

- **Market odds bar** (Fall / Range / Rise), in the hero and in each index's "Why".
- **How the trade went**: minute-by-minute paper P&L against the target and stop lines.
- **What it pays at expiry**: the payoff by index level, with breakevens and where the index is now.
- **Where the stock-futures checks stopped**: a count for each stage of the latest session.
- **Track record**: the growth of each book, plus trade-by-trade bars.

Gains and losses are never shown by colour alone. Losses are hatched, sit below the zero line and carry a − sign. The gain/loss colours were checked with a colour-blindness validator in both themes.

## Data

Read-only. It reads the same public Firebase data the current site publishes:

- `/live/ticker`
- `/live/options_view`
- `/live/paper_book`
- `/live/confirmation_forward`
- `/live/pulse`
- `/agentdesk/index`
- `/agentdesk/runs/<run>`
- `/ml/tape` (Smart Money, streamed with EventSource: Firebase sends only the leaves that change) and `/ml/bars1m/<SYM>` (chart bars, when a chart opens). Written by `service/ml_tape.py`, which runs as its own service (`deploy/options-mltape.service`).
- `/replay/index`, `/replay/stocks/<day>`: one compact copy of each finished session's tape, last 60 sessions (`ml_tape.py --archive`, `deploy/options-mlreplay.timer`, 21:15 IST).
- `/daily/<KEY>`: adjusted daily candles per stock (`pipeline/stock_daily.py --update --publish`, `deploy/options-stockdaily.timer`).
- `/swing/*` and `/research/<KEY>`: built each evening by `pipeline/lab_nightly.py` (`deploy/options-lab.timer`, 22:00 IST) from the F&O bhavcopy futures history (`pipeline/fut_daily.py`), `research/swing_lab.py`, `pipeline/research_fetch.py` and `research/research_note.py`.

A page downloads a stock's `/daily`, `/research` and `/swing/sym` node only when that stock is opened.

It never writes, starts a run or places an order. Deployed on Firebase Hosting, it uses the hosting's own config. Locally, it falls back to the public database URL.

## Preview locally

```powershell
.venv-agents\Scripts\python -m http.server 8790 --directory firebase/next --bind 127.0.0.1
```

Then open http://127.0.0.1:8790/

## Not in this version yet

- **Alerts** are shown in the page only. Sending them to Telegram is a separate backend step.
- **The expiry-day stock-futures gap** (next-month contracts) is a planned backend change, not built.
- **The featured track record** uses the original paper book's history, because it has the same rules and a longer record. The options agents' own ledger starts on 23 Nov 2026.
