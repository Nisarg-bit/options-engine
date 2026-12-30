# Index Agent Desk

A read-only view of the agents and paper books that already run. Open it from the nav bar (**Index Agent Desk**), or go straight to `#agentdesk`, `#agentdesk/NIFTY/options` or `#agentdesk/STOCKS/futures/<run id>`.

Opening, switching, replaying or reconnecting never starts a scan, never runs a strategy, never calls Claude, and never sends an order. The page only makes `GET` requests.

## Where the data comes from

| Piece | File |
|---|---|
| Builder (read-only) | `service/agentdesk_api.py`: `build()`, `run_detail()`, `publish()` |
| Logged-in dashboard | `GET /api/agentdesk` (index) and `GET /api/agentdesk/run?id=<run>` (one run's evidence) |
| Public site | the publisher's `agentdesk` node writes `/agentdesk/index` and `/agentdesk/runs/<run>` to Firebase, outside `/live`. Only visitors who open the desk download it, and only changed parts are written. |
| Page | `firebase/public/agentdesk.js`, `agentdesk.css` |

What the builder reads:

- `data/futures/futures.db`, opened read-only:
  - `events`, `consumed` (hand-off evidence) and `failures`
  - `scans`, `trades`, `orders`, `fills` and `configs`
- `data/paper_book.json`
- `data/journal/intraday_trades_v2.csv`
- the newest `data/instruments/*.json`
- file times of the data partitions (for freshness only; no market data is read)
- the research crew's status from `library.db`, shown separately and not on the trade path

## Workflows shown

| Market / instrument | Workflow | Agents (real names) |
|---|---|---|
| Stock futures (Intraday, Swing) | `futures/sf_agents.py` | scheduler, 1-market-regime, 2-sector-ranking, 3-stock-screening, 4-desk-verification, 5-futures-entry, paper_broker, 6-position-monitor, 7-paper-exit, notifier |
| NIFTY 50 / BANK NIFTY / SENSEX options | `tracking/oa_agents.py` options agents (paper-book rules, own ledger in `data/options_agents/agents.db`) | scheduler, 1-market-data, 2-direction, 3-volatility, 4-range, 5-view, 6-strategy-selection, 7-card-choice, 8-entry-intraday, 8-entry-hold, 9-position-monitor, 10-paper-exit |
| NIFTY 50 / BANK NIFTY options | `tracking/paper_book.py` (the old paper book, still running alongside) | options view, card choice, intraday-book entry, hold-book entry, marking, exit |
| NIFTY 50 options | `tracking/daytrade.py` journal | session data, entry rule, stop/target, exit and scoring |
| NIFTY 50 futures | none (the near-month future is the Market regime agent's VWAP input; its recent decisions are listed) | |
| BANK NIFTY futures, SENSEX futures | none (the capability list says what is missing) | |

## Options agents (`tracking/oa_agents.py`)

- **Rules:** the paper book's rules, split into agents that call the same functions (`quant/regime.py`, `paper_book.choose/open_trade/mark_pnl/exit_reason/close_trade`). For the same inputs and prices they open and close exactly the same trades; `tests/test_options_agents.py` checks this against the old paper book.
- **Parallel work:** Direction and Volatility read the same market-data result at the same time. Range follows Direction, and View joins the two branches. The intraday and hold entry agents act on the chosen card in parallel.
- **SENSEX:** paper-traded with the same rules on its own data: BSE, the expiries and lot size from the instrument master, and the SENSEX index bars. Breadth and money flow are the NSE F&O universe, shared by all three indices, exactly as on the Options page.
- **Rollout:** runs alongside the old paper book with its own ledger, so the two can be compared session by session. Nothing is retired until you decide.
- **Deterministic:** no model is called. Driven once a minute by the publisher (node `options_agents`); it never raises into the publisher.
- **Recording:** every step is an event in `data/options_agents/agents.db` (the same event store as the stock-futures agents). Marks are kept each minute in the trade record, which feeds the P&L chart.

## How to read it

**Nodes.** One node per real agent or step. Each node always shows a text status next to its colour:

| Status | Meaning |
|---|---|
| Completed | The step finished. |
| Running | Work is in progress (for example, an open position being monitored). |
| Waiting | Its input is ready, or an earlier step is still working. |
| Rejected / no trade | It decided against trading. |
| Skipped / not reached | The run stopped earlier, or there was nothing to do. |
| Error | A recorded failure. |
| Unknown | No record exists. |

**Lines.**
- **Solid:** the records prove the hand-off. That means a `consumed` mark, or a shared `client_order_id` or `trade_id`.
- **Dashed:** a configured link only.
- **Animation:** only new recorded hand-offs animate. **Replay hand-offs** plays a run's recorded hand-offs in time order. With reduced motion, nothing moves.

**Times.**
- All times are IST.
- "Decision recorded" is when the agent wrote its event.
- Start times and durations are not recorded by the agents, and the desk says so instead of guessing.

**Runs.**
- **Latest** follows the newest run.
- Picking an older run pins it: new runs never replace it.
- **Now: every active run** shows the stock-futures agents across all runs in progress at once. Each run's evidence stays separate.

**Paper trade tab.**
- Ledger fills, orders, P&L and the exit plan that is actually attached to the position.
- The market signal (for example LONG, or an options view of "down") is shown separately from the order sides and legs.

**Chart tab.**
- **Stock futures:** the contract's 15-minute candles, with the recorded fills plotted at their time and price.
- **Index options:** the underlying's parity forward, with entry and exit times. It is labelled as the underlying, never as an option premium.

## Run locally

Use two terminals.

**Terminal 1** (from the repository root): start the API, which also serves the site from `site/`.

```powershell
.venv-agents\Scripts\python -c "import sys,os; [sys.path.insert(0,os.path.join(os.getcwd(),d)) for d in ('futures','service','quant','pipeline','strategy','signals','tracking','research','tools','')]; import uvicorn, api; uvicorn.run(api.app, host='127.0.0.1', port=8771)"
```

Before starting, copy `firebase/public` to `site/` so the API serves the current page.

**Terminal 2:** run the tests.

```powershell
.venv-agents\Scripts\python -m pytest tests/test_agentdesk.py -q
```
