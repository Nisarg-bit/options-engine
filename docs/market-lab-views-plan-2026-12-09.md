# Market Lab views on Nifty Desk: plan

9 Dec 2026. Status: Phase 1 built on branch `feat/market-lab-views` (not deployed); Phases 2-3 not started.

**Phase 1 as built, where it differs from the plan below:**
- **Cash prices, not futures**, for the tape and charts (`stocks_1m` EQ). That is what Market Lab reads, so
  "% from the open", gaps and previous-day levels mean the same thing as on Market Lab, with no basis or roll.
  Futures OI stays on the existing Markets pages.
- **Its own service and node**, `service/ml_tape.py` writing `/ml`, not new fields in `/live/pulse` or
  `/candles/fut`. The existing Markets order blocks (`market_pulse.order_blocks`) are untouched; merging the
  two implementations is left for later so live pages do not change in this release.
- **Streamed, not polled.** The page holds one EventSource on `/ml/tape`; quotes rewrite one small leaf
  per stock every 10 s (`ML_FAST_SECONDS`), bars and reads once a minute.
- **Chart bars: last 5 sessions** of 1-minute bars per stock, so 1H has enough candles for a read. The D
  (daily) button says daily candles are not on the site yet (Phase 2.1).
- `data/hl52/daily.parquet` (cash EQ high / low / close for a year) already gives previous-day levels and a
  normal day's range, and is the natural base for 2.1 if it also keeps open and volume.

## Goal

Bring the useful parts of Market Lab (github.com/heysanjeevv/market-lab, MIT licence) into Nifty Desk,
built on the data Nifty Desk already collects from Kite rather than Market Lab's delayed Yahoo/NSE feed.

| Market Lab view | Nifty Desk phase |
|---|---|
| Smart Money tape (move since open, waterfall, tiles) | 1 |
| Smart-money layers on charts (BOS / CHoCH, order blocks, FVGs, liquidity sweeps) | 1 |
| Sector Map vs NIFTY: today, week, month | 2 |
| Smart Money Replay (any saved day, minute by minute) | 2 |
| Charts: 5-minute to daily | 2 |
| Swing Lab (backtest, radar, past signals on charts) | 3a |
| Research note under every stock | 3b |

## Ground rules

- **Read-only and paper only.** Nothing here places an order. Every new view carries the existing
  not-advice / SEBI note.
- **Our data first.** No new paid feeds. Kite (already paid) for intraday, NSE F&O bhavcopy for daily.
- **Same publish pattern as today.** Pure functions in `quant/`, an API in `service/`, the publisher
  writing only what changed. Heavy or on-demand data lives **outside `/live`** (like `/candles/fut`,
  `/agentdesk`, `/timemachine`) so a visitor downloads it only when they open that view.
- **Honest numbers.** Backtests show sample size, costs and confidence intervals, and negative results
  stay visible, as the rest of the site already does.
- **Attribution.** Any file ported from Market Lab keeps its MIT copyright notice at the top, and
  `THIRD_PARTY.md` lists what was taken.
- **Work on a new branch** (`feat/market-lab-views`), not `feat/time-machine`, which has uncommitted
  changes of its own.

## Look and interactivity (decided 9 Dec 2026: match Market Lab)

The new views copy Market Lab's look and behaviour, not Nifty Desk's current style.

**Approach: port the pages, swap the data layer.** Market Lab's front end is three self-contained pages
(`web/smart.html` ~1,000 lines, `web/sector.html` ~900, `web/lab.html` ~270) with canvas charts and a light
grey/white palette (`--bg #edf0f3`, green `#2f9e5f`, red `#d6455d`), JetBrains Mono plus Barlow Condensed.
Every number they show comes from about 15 `fetch("/api/...")` calls. So:

1. Copy those pages into `firebase/next/ml/` with their MIT notice, keeping their HTML, CSS, canvas
   drawing and interactions as they are.
2. Replace each `fetch("/api/...")` with a call into one small adapter, `ml/mlapi.js`, that reads the
   matching Firebase node or static JSON and returns **the same JSON shape** Market Lab's server returns.
3. Make our backend produce those shapes. That is the real work in each phase. The page code barely changes.
4. Remove Market Lab's own name and links, its Live prices bar and its Angel One panel. The data
   comes from our Kite collector. Keep the attribution in a footer and in `THIRD_PARTY.md`.
5. The Nifty Desk Markets tab links into these pages (`#ml/smart`, `#ml/sector`), embedded the same way the
   Lab sections are, so the site keeps one header and Back works.

| Market Lab endpoint | Our source | Phase |
|---|---|---|
| `/api/sm/live` (tape: every stock since the open, tiles, sector chips) | new `/live/tape` | 1 |
| `/api/sm/chart`, `/api/sm/quote`, `/api/chart` (candles + smart-money layers) | `/candles/fut/<SYM>` extended | 1, then 2.4 for timeframes |
| `/api/tick` (live prices) | `/live/tape` | 1 |
| `/api/sector`, `/api/stock`, `/api/search` | `/live/pulse` plus 2.1's daily history | 2 |
| `/api/sm/replay/dates`, `/api/sm/replay` | `/replay/stocks/*` | 2.3 |
| `/api/lab/summary`, `/api/lab/swing`, `/api/lab/trades` | `/swing/*` | 3a |
| `/api/research` | `/research/<SYM>` | 3b |
| `/api/rt/*`, `/api/horizon`, `/api/lab/journal` | not used (Angel One settings, local-only features) | n/a |

Until a phase lands, the adapter answers that endpoint with an "available later" response, so each page
still loads and shows what it has.

**Refresh speed.** Market Lab's free mode reloads every 4 seconds and its Angel mode pushes 4 times a
second. Ours is 30 seconds today. Phase 1 adds `/live/tape`: one batched Kite quote call for the ~200
stocks and the indices every **5–10 seconds** during market hours (the same cheap path the `ticker` node
already uses), written only when prices change. Tick-by-tick on a public site would cost too much in
Firebase bandwidth, so 5 seconds is the floor.

**Trade-off accepted.** These pages will look different from the rest of Nifty Desk (Today, Trades, Track
record keep the current style). A small shared header in the Nifty Desk style keeps navigation consistent.
Dark mode follows Market Lab's own toggle.

## What we already have

| Data | Where | Coverage |
|---|---|---|
| 1-minute bars, ~200 F&O stocks, cash (`EQ`) and nearest future with OI (`STKFUT`) | `data/stocks_1m/date=*/underlying=*` on the server (collector, QUOTE mode) | Since ~18 Nov 2026 |
| Index bars, VIX | option tier | Long |
| Daily F&O bhavcopy (stock futures: OHLC, OI, volume) | `data/bhavcopy/*.csv` (new UDiFF format) | Jul 2024 onward, ~530 sessions |
| Sector map | `sectors` module | Current |
| `/live/pulse`: breadth, flow, sectors, `stock_oi` rows, 52-week, order blocks (24 stocks), FII/DII | `service/pulse_api.py`, `quant/market_pulse.py` | Live |
| `/candles/fut/<SYM>`: 15-minute candles + VWAP per stock future | `publisher.publish_fut_candles` | Latest session |
| Markets tab with sector, then stock, drill-down and an SVG candle chart with indicators | `firebase/next/next.js` (`markets`, `sectorView`, `stockView`, `candleChart`) | Live |

Gaps: no long daily history for stocks before Jul 2024 (the 2016 backfill kept NIFTY only), no company
fundamentals, and intraday stock history is only about three weeks deep so far.

---

## Phase 1: Smart Money view and chart layers

**What the visitor gets**
- A new **Smart money** section on Markets: a waterfall of every F&O stock's move since the open (strongest
  on the left, weakest on the right, coloured by sector), the 10 strongest and 10 weakest as live tiles, and
  sector chips that filter the waterfall.
- On each stock page, chart layers that can be switched on or off: break of structure / change of character
  lines, order-block boxes, fair-value-gap boxes, previous-day high/low and opening-range lines, and markers
  where those levels were swept. Under the chart, the day's events in plain words, for example "10:40 broke
  above the morning high, then fell back below it (a sweep)".

**Backend**
1. `quant/smc.py`: port `sm/structure.py` (swing points, BOS / CHoCH) and `sm/smc.py` (FVGs, order
   blocks, liquidity and sweeps, event list) from Market Lab. Adapt them to our bar columns and IST
   handling, and replace the current `market_pulse.order_blocks` so there is one implementation.
2. `pulse_api`: add to each `stock_oi` row a small `smc` summary (last structure break and its direction,
   nearest untested order block, nearest open FVG, whether PDH or PDL was swept today) and a compact
   `since_open` series (5-minute % moves, rounded to 2 dp) for the waterfall and tiles.
3. Extend `/candles/fut/<SYM>` with an `smc` block (levels and boxes as bar indexes plus prices) so the chart
   draws overlays without computing anything in the browser.
4. **Payload budget.** At about 200 stocks × 75 points, the `since_open` series could add tens of kB to
   `/live/pulse`. If it pushes the node past what the 30-second cycle should send, move it to its own node
   (`/live/tape`) on a 60-second cadence, using the existing changed-only writes.

**Decision for Phase 1:** smart-money patterns on cash or futures prices? Recommendation: **futures**
(`STKFUT`), because the stock page and the published candles are already futures-based and futures carry OI.
Cash bars stay available if we change our minds.

**Fast tape:** `/live/tape` (see "Look and interactivity"), in Market Lab's `/api/sm/live` shape,
every 5–10 seconds in market hours.

**Frontend** (`firebase/next/ml/`)
- Port `smart.html` and the `mlapi.js` adapter for `/api/sm/live`, `/api/sm/chart`, `/api/sm/quote` and
  `/api/tick`. Replay, Swing Lab and research panels show "available later" until their phases land.
- A Smart Money entry on the Markets tab that opens `#ml/smart`.

**Tests**
- `tests/test_smc.py`: synthetic bars with a known FVG, order block, BOS, CHoCH and sweep; edge cases (first
  bars of the day, gaps, flat bars, missing minutes).
- `tests/test_pulse_api.py`: new fields present, `available: false` with a reason when there is no stock data.
- A publisher dry-run size check for `/live/pulse` (or `/live/tape`).
- `tools/` render check of the Markets section and one stock page, in light and dark themes.

**Done when** the section and overlays render on a live session and on a replayed fixture, tests pass,
and the published payload stays within budget.

**Size:** medium.

---

## Phase 2: Sector vs NIFTY over time, day replay, more timeframes

**2.1 Daily stock history** (needed by 2.2, 2.4 and Phase 3a)
- `pipeline/stock_daily.py`: from the UDiFF bhavcopy, build one **continuous front-month series per stock
  future** (OHLC, volume, OI). At each roll, ratio-adjust earlier prices so the roll gap is not read as a
  move, and record the roll dates. Write it to `data/stock_daily.parquet`. Run after the evening bhavcopy
  download, and backfill once from Jul 2024.
- Optional: download the NSE **cash** bhavcopy too (same source, CM segment), which gives clean prices with
  no rolls for stocks. Decide in 2.1; futures alone are enough to start.

**2.2 Sector Map vs NIFTY for today, week and month**
- Sector line = median of member stocks' returns (Market Lab's fallback method), compared with NIFTY over
  1 day, 5 days and 21 days. Add to `/live/pulse.sectors` as `rel_1d`, `rel_1w` and `rel_1m`.
- The current diverging-bar chart gets a Today / Week / Month switch, and the sector page gets the same
  three numbers per stock.

**2.3 Market replay**
- An evening job writes a compact archive per session, `/replay/stocks/<day>`: for each stock, 5-minute
  closes as % from the previous close, plus the day's high/low/previous close needed for sweeps. That is
  roughly 200 × 75 numbers, about 100 kB per day before compression. It sits outside `/live`, keeps the last
  60 sessions and prunes older ones. A day index at `/replay/stocks/index`.
- The **Replay** tab gets a "Market tape" mode: pick a day, Play / pause, speed 1–8×, a time slider. Each
  frame redraws the Phase 1 waterfall and tiles from the archive, entirely in the browser.
- The existing agent replay stays as it is; this is a second mode, not a replacement.

**2.4 Chart timeframes**
- Stock page chart: 5-minute, 15-minute, 1-hour (from 1-minute bars) and daily (from 2.1). Publish 5-minute
  candles only for the stock being viewed, through the existing on-demand `/candles/fut` pattern or a
  sibling node, never for all ~200 stocks every cycle.

**Tests:** roll stitching against hand-checked roll dates, sector relative-strength maths, archive shape,
size and pruning, and the replay frame builder on a fixture day.

**Size:** medium to large (2.1 is the riskiest part: rolls, holidays, symbol changes, splits and bonuses).

---

## Phase 3a: Swing Lab on stock futures

**What the visitor gets:** a backtest table of swing rules on F&O stocks, a radar of stocks where a rule's
setup is forming today, and each rule's past signals with stop and target boxes on the daily chart.

**How it differs from Market Lab**
- **Futures, long and short.** Market Lab backtests delivery (cash, long only). On futures, shorts are real,
  so both sides are tested.
- **Our cost model.** Use the futures charges already in `futures/sf_broker.py` (not Market Lab's delivery
  costs), plus slippage measured from our own fills where we have them.
- **About 2.3 years of data, not 5.** Every result shows trade count and a confidence interval. Rules with
  too few trades are shown as "not enough data", not ranked.
- **Walk-forward, not one in-sample fit.** Fit on the first part, report on the rest, in line with
  `docs/forward-validation-2026-10-27.md`.

**Build**
- `research/swing/`: port `lab/features.py`, the daily-bar rules in `lab/strategies.py` (the
  intraday-only rules such as opening-range breakouts are left out), and `lab/swing.py` / `lab/engine.py`,
  adapted to the continuous series from 2.1 and the futures roll dates (no position held across a roll
  without paying the roll).
- A nightly job writes `/swing/summary`, `/swing/radar` and `/swing/sym/<SYM>` (past signals), all outside
  `/live`. Run it on the server if the t4g.small copes; otherwise run it locally and upload the results.
- **No link to the paper agents.** A rule that looks good goes through the existing shadow-candidate
  promotion rule like any other idea, and is never wired straight in.

**Size:** large.

---

## Phase 3b: Research note per stock

**What the visitor gets:** under each stock page, what the company does in plain words, recent quarterly
results, valuation against its sector, peers, and a rules-based strengths and weaknesses list.

**Build**
- `pipeline/research_fetch.py`: NSE quote and financial-results endpoints (cookie session, polite rate,
  12-hour cache) and a Wikipedia summary, for the ~200 F&O stocks only. Port the scoring and wording rules
  from Market Lab's `lab/research.py` and `lab/industries.py`.
- Writes `/research/<SYM>`, fetched only when a stock page opens.

**Risk:** NSE often blocks requests from cloud (AWS) IP addresses. If it blocks the server, run the fetcher
on a home machine on a schedule and upload the results, or drop the NSE parts and keep only what can be
fetched reliably.

**Size:** medium to large, mostly in scraping robustness.

---

## Cross-cutting

- **Firebase bandwidth.** Each phase adds published data. Before Phase 2, measure the current monthly
  download and check it against the Firebase plan's limit.
- **Database rules:** public read-only for the new top-level nodes (`/replay`, `/swing`, `/research`),
  as was done for `/agentdesk`.
- **Service worker / caching:** bump the cache version in `firebase/next/sw.js` with each release.
- **Docs:** update `firebase/next/README.md` (tabs and data nodes) and the main README's "What it does".

## Order and sizes

| Step | Depends on | Size |
|---|---|---|
| 1 Smart Money view + chart layers | — | M |
| 2.1 Daily stock history | — | M (risky) |
| 2.2 Sector vs NIFTY week / month | 2.1 | S |
| 2.3 Market replay | Phase 1 (reuses its drawing) | M |
| 2.4 Chart timeframes | 2.1 for daily | S |
| 3a Swing Lab | 2.1 | L |
| 3b Research notes | — | M–L |

Phase 1 and 2.1 do not depend on each other and can be built in parallel. 3b is independent of everything
and can move earlier if it matters more than the Swing Lab.

## Open questions

0. ~~Look~~: decided, match Market Lab (see above).
1. Smart-money patterns on **futures or cash** prices? (Recommended: futures.)
2. Also collect the **NSE cash bhavcopy** for clean daily prices, or futures only?
3. Which **Firebase plan** is the project on, and how much of its monthly download is used now?
4. Is fetching from **NSE's website from the AWS server** acceptable, or should the research fetcher run
   from a home machine?
5. Should Swing Lab results ever be considered for the **paper agents**, through the shadow-candidate rule?
