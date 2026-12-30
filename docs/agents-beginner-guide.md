# Agents in Nifty Desk: a beginner's guide

This guide assumes you have never used LangChain or LangGraph. Everything here is **paper
trading only**. No real orders are ever placed.

## The two libraries, in one paragraph each

**LangGraph** runs a *workflow*: a fixed list of steps (called *nodes*) connected by arrows. After
every step it saves a *checkpoint* (a snapshot of where it got to) in a small database file. If the
server restarts halfway, the workflow continues from the last checkpoint instead of starting over.
A workflow can also *pause and wait for a person*. Here, each strategy suggestion waits for your
decision, for as long as it takes, even across restarts.

**LangChain** is the connector to Claude. It sends Claude the research questions, lets Claude
search the web, and turns what Claude finds into a strict, structured format that our code checks.

**Claude never decides anything about money.** Claude finds and describes ideas. Our own code
(the "numeric engine") validates the rules, replays them on recorded data and calculates every
number you see. Only you can activate a strategy.

## The research crew: agents that work in parallel

The research system is a **crew of seven agents**. They run at the same time inside one background
service (`options-futures-research`, program `futures/sf_crew.py`) and pass work to each other like
colleagues passing notes. A note is a *message* with a topic. Every agent that listens to that topic
gets its own copy, does its job, and sends new notes onward.

| Agent | AI? | Wakes up on | Does | Sends on |
|---|---|---|---|---|
| Scout | yes (Claude + web search) | research.requested | searches the web for published, testable rules | ideas.found → Analyst |
| Analyst | yes (Claude, structured output) | research.requested, ideas.found | writes small tweaks of the active strategies; turns findings into exact rules | candidate.proposed → Validator |
| Validator | no | candidate.proposed | checks the rules, the data and the locks; skips duplicates; saves the version | candidate.valid → Tester |
| Tester | no | candidate.valid | replays on recorded sessions with real costs; starts forward shadow testing | evidence.ready → Explainer |
| Explainer | yes (Claude) | evidence.ready | explains the numbers in plain words; creates the suggestion and its approval request | suggestion.ready → Notifier |
| Reviewer | yes (Claude) | every 15 minutes | watches closed paper trades and automatic pauses; after a losing streak (4 in a row) it writes a review and asks for a new research cycle | review.alert → Notifier, plus a new cycle |
| Notifier | no | suggestion.ready, review.alert, agent.failed | sends you a Telegram message | |

A **coordinator** starts a cycle when one is due: every 3 completed sessions, **Research now**, or the
Reviewer. It closes the cycle when no messages are left.

**In parallel, for real:** while the Scout is still searching, the Analyst's tweaks are already being
validated and replayed. Each agent has a limit on how many jobs it runs at once; the Tester runs one
replay at a time because the server has 2 GB of memory.

**Safe by design:**
- Messages are stored in `data/futures/library.db`, so nothing is lost if the server restarts. A job
  an agent was doing when it stopped is picked up again after 30 minutes.
- Sending the same message twice creates it once.
- A failing job is retried three times (after 5 s, 30 s and 2 min). After that it is marked DEAD
  and the Notifier tells you.
- No agent can activate a strategy, change a setting or see a password. Web pages are treated as
  data, never as instructions.
- **You approve every change** in the Research tab. Each suggestion waits in a durable LangGraph
  approval workflow: prepare → wait for you → apply.

The seven **trading** agents (market → sector → stock → verification → entry → monitoring → exit)
stay rule-based and are unchanged. The Reviewer only *reads* their results.

There is no agents page on the website. You watch the crew from a terminal (section 6).

## 1. Install (on your PC, for the local demo)

You need Python 3.12. In PowerShell, from the project folder:

```powershell
python -m venv .venv-agents
```

```powershell
.venv-agents\Scripts\python -m pip install -r requirements.txt -r requirements-agents.txt
```

## 2. Run the local demo (free, offline)

```powershell
.venv-agents\Scripts\python futures\sf_agents_demo.py
```

It uses a throw-away folder and runs:

1. One synthetic paper-trading session.
2. The crew working one research cycle in parallel, with **FIXTURE** search results, a **MOCK** model
   and synthetic replays, so there are no API calls and no cost. One replay fails on purpose so you
   can see the Tester retry.
3. The approval requests the Explainer opened.
4. A simulated restart: a new process picks up a waiting approval and applies it.
5. Four losing paper trades: the Reviewer alerts you and starts a new cycle.
6. The crew status table.

To open the dashboard afterwards (Research tab):

```powershell
.venv-agents\Scripts\python futures\sf_agents_demo.py --serve 8770
```

Open the link it prints and go to **Stock Futures → Research**. The link contains a one-time local token. It works only on your PC and changes every run.

## 3. Run the tests

```powershell
.venv-agents\Scripts\python -m pytest tests/test_crew.py tests/test_agent_graphs.py tests/test_strategy_research.py -q
```

## 4. Connect Claude and web search (when you're ready to pay for it)

1. Create an API key in the Claude Console (console.anthropic.com) under **API keys**, and set a
   monthly spend limit there.
2. Web search must be allowed for your organisation in the Console's privacy settings.
3. Put the key **only** in the server's `/home/ubuntu/.env`. Don't put it in chat, in the code,
   or in git. Edit it on the server with `nano /home/ubuntu/.env` and add:
   ```
   ANTHROPIC_API_KEY=<your key>
   SF_SEARCH_PROVIDER=anthropic_web
   SF_LLM_PROVIDER=anthropic
   ```
   `.env.example` in the project lists every setting with a safe default.
4. Restart the research worker after the market close (see section 5). The Research tab then shows
   "anthropic_web via LangChain ready (key present; no call made yet)". The first real call happens at
   the next research cycle, or when you press **Research now**.

To try it out without paying, use `SF_SEARCH_PROVIDER=fixture` and `SF_LLM_PROVIDER=mock`.
Everything shown is then labelled FIXTURE or MOCK.

## 5. Workers and scheduling (on the server)

| Service | What it does | When |
|---|---|---|
| `options-futures` | paper trading + shadow strategies | market hours |
| `options-futures-eval.timer` | daily checks; counts sessions toward the research cadence | 16:10 IST |
| `options-futures-research` | the research crew (`sf_crew.py run`) | research work starts after 15:40 IST; the Reviewer and Notifier run all day |
| `options-api` | dashboard and approvals | always |

To install or update the agent layer on the server, run `deploy/install-agents.sh` there. It refuses
to run during market hours.

## 6. Watching the agents (terminal only)

On the server:

```
~/.venv/bin/python sf_crew.py status          # each agent: idle/busy, inbox, done, failed + recent hand-offs
~/.venv/bin/python sf_crew.py trace <corr-id> # every hand-off of one research cycle, in order
sudo journalctl -u options-futures-research -f
```

On your PC, the demo prints the same table. `GET /api/futures/agents/workflows` (behind the
dashboard login) returns the same information as JSON.

## 7. Creating and testing strategies

- **Strategies tab:** New intraday / New swing opens the builder. Edit the rules, check the preview
  chart, then Save (a new version).
- **Replay** tests a version on recorded sessions. **Start shadow** freezes it and paper-tests it
  forward, separately from the active portfolio.
- **Request activation** turns it into a suggestion in the Research tab.

## 8. Approve, continue, dismiss, disable, archive

These are in the **Research tab → suggestion card**:

| Button | Effect |
|---|---|
| Replace current | This exact version takes over that profile's future entries. |
| Run alongside | Runs next to the current one (shared limits; priority decides who goes first). |
| Continue testing | Keep collecting evidence; the approval keeps waiting. |
| Dismiss | Stop suggesting it (optionally until new evidence arrives). |
| Edit a copy | Open a copy in the builder. |

- **Disable / Archive:** use the strategy's page in the Strategies tab. Stopping a strategy never
  needs approval. Open positions keep their own exit plan.
- **Required lock changes:** tick each box to approve that lock change explicitly.

## 9. Pausing

In the Research tab:
- **Pause research:** queued cycles wait; nothing is searched or replayed. Trading is not affected.
- **Pause new intraday / swing entries:** the paper trader opens nothing new in that profile. Open
  positions are still monitored and exited.
- **Locks:** "Unlock for research" lets research *propose* changes to the market or sector gate.
  Proposals still need your explicit approval of that lock change.

## 10. When something goes wrong

| What you see | What to do |
|---|---|
| `sf_crew.py status` shows a `dead` count | Run `sf_crew.py trace <corr-id>` to read the error. The Notifier has already messaged you. Failed jobs were retried 3 times first. |
| Research job FAILED after retries | Press **Research now** to try again. Check `sudo journalctl -u options-futures-research -n 100`. |
| The Scout's search failed | Usually the API key, spend limit or web-search permission. The cycle still finishes with the Analyst's tweaks. |
| Approve says "evidence changed" | New results arrived. Re-open the card, review, approve again. |
| Approve says "lock changes do not match" | Tick exactly the lock changes listed on the card. |
| Approvals apply without waiting in a workflow | `langgraph` isn't installed on the server. Run `deploy/install-agents.sh`. |
| Something looks stuck | `sudo systemctl restart options-futures-research` after 15:40 IST. Agents pick up their unfinished messages. |

**Restoring the checkpoint file:** if `data/futures/agent_checkpoints.db` is lost, nothing about
trading, the library or the crew's messages is lost. Waiting approvals restart on the next decision.

## What leaves the server

- **Only when Claude is connected:** search questions, retrieved web text, and small evidence numbers
  go to Anthropic.
- **Only when you turn tracing on:** with `LANGSMITH_TRACING=true`, the same data goes to LangSmith.
  It's off by default.
- **Never:** credentials, account details or data files.

## Costs

| Category | When it costs | Notes |
|---|---|---|
| Claude API tokens | Only with `SF_LLM_PROVIDER=anthropic` | Scout 1-2 calls and Analyst 1 call per cycle, Explainer 1 short call per suggestion, Reviewer 1 short call per alert. Cap it with a Console spend limit. |
| Web search | Only with `SF_SEARCH_PROVIDER=anthropic_web` | Billed per search, capped by `web_search_max_uses_per_cycle`. |
| LangSmith | Only if you enable tracing | Has a free tier. |
| LangGraph / LangChain | Free | Open-source libraries. |
| Server | Existing EC2 box | Adds about 80-120 MB of memory to the research worker and the API while in use. |
