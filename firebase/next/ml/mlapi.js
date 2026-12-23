/* Market Lab's pages ask a local server for /api/...; on Nifty Desk there is no server, only Firebase.
   This file answers those requests in the browser, from the tree service/ml_tape.py publishes at /ml,
   in exactly the shapes Market Lab's server returns, so the page code stays as Market Lab wrote it.

   Live data: one EventSource on /ml/tape.json. Firebase sends the whole tape once, then only the leaves
   that change; every price change is also passed to the page as Market Lab's own "rt" tick event.
   Chart bars: /ml/bars1m/<KEY>.json, fetched when a chart opens. The smart-money read for the chart's
   timeframe is computed here by mlsmc.js (the same code as quant/smc.py).

   Local preview without Firebase: ?fixture=<file>, a file written by `ml_tape.py --once --out`.
   Read-only: this file never writes anything anywhere. */
(function () {
  "use strict";
  const FALLBACK_DB = "https://jds-wealth-management-default-rtdb.asia-southeast1.firebasedatabase.app";   // public, read-only
  const FIXTURE = new URLSearchParams(location.search).get("fixture");
  const realFetch = window.fetch.bind(window);
  const TAPE = {tree: null, charts: {}, errors: 0, mode: "connecting"};
  let DB = null, READY = null, GOT_FIRST = null;
  window.RT = window.RT || {};
  window.ML = TAPE;                                     // for debugging in the console

  function dbUrl() {
    if (!DB) DB = (async () => {
      if (window.RTDB_URL) return window.RTDB_URL;
      try { const r = await realFetch("/__/firebase/init.json", {cache: "no-store"}); if (r.ok) { const j = await r.json(); if (j.databaseURL) return j.databaseURL; } } catch (e) {}
      return FALLBACK_DB;
    })();
    return DB;
  }
  const key = s => String(s).replace(/[.$#\[\]\/]/g, "_");
  const num = v => (typeof v === "number" && isFinite(v)) ? v : null;
  // Firebase returns objects with mostly-numeric keys as (possibly sparse) arrays: read both the same way.
  const entries = o => !o ? [] : Array.isArray(o) ? o.map((v, i) => [String(i), v]).filter(([, v]) => v != null) : Object.entries(o);

  // ---------------------------------------------------------------- the live tree
  function setAt(path, value) {
    const parts = path.split("/").filter(Boolean);
    if (!parts.length) { TAPE.tree = value || {}; return; }
    if (!TAPE.tree || typeof TAPE.tree !== "object") TAPE.tree = {};
    let o = TAPE.tree;
    for (let i = 0; i < parts.length - 1; i++) {
      if (o[parts[i]] == null || typeof o[parts[i]] !== "object") o[parts[i]] = {};
      o = o[parts[i]];
    }
    const last = parts[parts.length - 1];
    if (value == null) { if (Array.isArray(o)) o[+last] = undefined; else delete o[last]; }
    else o[last] = value;
  }

  // the page's own real-time hook: {SYM: {ltp, open, prev}} for every row whose price moved
  function tick(changed) {
    if (!changed.size || !TAPE.tree) return;
    const out = {};
    for (const k of changed) {
      const r = (TAPE.tree.rows || {})[k], ix = (TAPE.tree.idx || {})[k], q = r ? r.q : ix ? ix.q : null;
      if (!q || num(q[0]) == null || num(q[1]) == null || num(q[2]) == null) continue;
      const t = {ltp: q[0], prev: q[0] / (1 + q[1] / 100), open: q[0] / (1 + q[2] / 100)};
      const sym = r ? r.sym : k;
      out[sym] = t; window.RT[sym] = t;
    }
    if (Object.keys(out).length) window.dispatchEvent(new CustomEvent("rt", {detail: out}));
  }

  function touched(path, data, changed) {
    // which rows' prices a put/patch moved: tape paths look like /rows/KEY/q or /idx/NAME
    const m = path.match(/^\/?(rows|idx)\/([^\/]+)(\/q)?$/);
    if (m && (m[3] || (data && data.q))) changed.add(m[2]);
    if ((path === "/" || path === "") && data && typeof data === "object") {
      for (const k of Object.keys(data)) { const mm = k.match(/^(rows|idx)\/([^\/]+)\/q$/); if (mm) changed.add(mm[2]); }
    }
  }

  // One Firebase streaming event ("put" replaces at path, "patch" merges children, whose keys may hold slashes).
  function apply(kind, path, data) {
    const changed = new Set();
    if (kind === "put") { setAt(path, data); touched(path, data, changed); }
    else for (const [k, v] of Object.entries(data || {})) { const p = (path === "/" ? "" : path) + "/" + k; setAt(p, v); touched(p, v, changed); }
    tick(changed);
  }
  TAPE.apply = apply;                                   // console / test hook: ML.apply("patch", "/", {"rows/TCS/q": [...]})

  async function stream() {
    const db = await dbUrl();
    let es;
    try { es = new EventSource(`${db}/ml/tape.json`); } catch (e) { return poll(); }
    let failures = 0;
    es.addEventListener("put", e => {
      const {path, data} = JSON.parse(e.data);
      TAPE.mode = "stream"; failures = 0;
      apply("put", path, data);
      if (GOT_FIRST) { GOT_FIRST(); GOT_FIRST = null; }
    });
    es.addEventListener("patch", e => { const {path, data} = JSON.parse(e.data); apply("patch", path, data); });
    es.onerror = () => { TAPE.errors++; if (++failures >= 3 && TAPE.mode !== "stream") { es.close(); poll(); } };
  }

  async function poll() {                                // where EventSource is blocked: re-read every 15 s
    TAPE.mode = "poll";
    const once = async () => {
      try {
        const r = await realFetch(`${await dbUrl()}/ml/tape.json`, {cache: "no-store"});
        if (r.ok) { TAPE.tree = await r.json(); TAPE.errors = 0; if (GOT_FIRST) { GOT_FIRST(); GOT_FIRST = null; } }
      } catch (e) { TAPE.errors++; }
    };
    await once(); setInterval(once, 15000);
  }

  function ready() {
    if (!READY) READY = new Promise(res => {
      GOT_FIRST = res;
      if (FIXTURE) {
        realFetch(FIXTURE, {cache: "no-store"}).then(r => r.json()).then(j => {
          TAPE.tree = j.tape; TAPE.charts = j.bars1m || {}; TAPE.mode = "fixture"; res(); GOT_FIRST = null;
        }).catch(() => { TAPE.errors++; res(); });
      } else stream();
      setTimeout(res, 12000);                            // never hang the page: it shows "loading" until data comes
    });
    return READY;
  }

  // ---------------------------------------------------------------- Market Lab's API, answered here
  const series = o => entries(o).map(([m, v]) => [+m, v]).filter(([, v]) => num(v) != null).sort((a, b) => a[0] - b[0]);
  const barList = o => entries(o).map(([i, v]) => [+i, v]).filter(([, v]) => Array.isArray(v)).sort((a, b) => a[0] - b[0]).map(([, v]) => v);

  function live(withPaths, tree) {
    const t = tree || TAPE.tree || {}, stocks = [];
    for (const [k, r] of entries(t.rows)) {
      const q = r.q || [];
      if ([0, 1, 2, 3].some(i => num(q[i]) == null)) continue;
      const s = {sym: r.sym || k, name: r.name || r.sym || k, sector: r.sector || "OTHERS", ltp: q[0], pct: q[1], from_open: q[2], disp: q[3],
                 bars: barList((t.bars || {})[k]), liq: entries(r.liq).map(([, v]) => v), read: r.read || null, trail: num(r.trail)};
      if (r.read && r.read.ev) s.read = {...r.read, ev: entries(r.read.ev).map(([, v]) => v)};
      if (num(r.pdh) != null) { s.pdh = r.pdh; s.pdl = r.pdl; }
      if (withPaths) s.path = series((t.path || {})[k]);
      stocks.push(s);
    }
    const bull = stocks.filter(s => s.from_open > 0).sort((a, b) => b.disp - a.disp);
    const bear = stocks.filter(s => s.from_open <= 0).sort((a, b) => a.disp - b.disp);
    bull.forEach((s, i) => { s.rank = i + 1; s.side = "bull"; });
    bear.forEach((s, i) => { s.rank = i + 1; s.side = "bear"; });
    const secs = {};
    stocks.forEach(s => (secs[s.sector] = secs[s.sector] || []).push(s));
    const sectors = Object.entries(secs).map(([name, v]) => ({name, pct: +(v.reduce((a, s) => a + s.pct, 0) / v.length).toFixed(2),
      up: v.filter(s => s.pct > 0).length, down: v.filter(s => s.pct < 0).length, n: v.length})).sort((a, b) => b.pct - a.pct);
    const indices = {};
    for (const [k, x] of entries(t.idx)) {
      const q = x.q || [];
      if (num(q[0]) == null) continue;
      const rd = x.read ? {...x.read, ev: entries(x.read.ev).map(([, v]) => v), liq: x.read.liq ? {...x.read.liq, swept: entries(x.read.liq.swept).map(([, v]) => v)} : {}} : null;
      indices[k] = {ltp: q[0], pct: num(q[1]), from_open: num(q[2]) ?? 0, bars: barList((t.bars || {})[k]), read: rd, expiry: x.expiry || null, delay: x.delay || 0};
      if (withPaths) indices[k].path = series((t.path || {})[k]);
    }
    const meta = t.meta || {};
    return {time: meta.time || new Date().toISOString(), market: meta.market || "closed", errors: TAPE.errors > 5 ? 1 : 0,
            indices, stocks, sectors, bull: bull.map(s => s.sym), bear: bear.map(s => s.sym)};
  }

  function quote(sym) {
    const t = TAPE.tree || {}, r = (t.rows || {})[key(sym)] || (t.idx || {})[sym], q = r && r.q;
    if (!q || num(q[0]) == null) return {};
    return {ltp: q[0], prev: num(q[1]) != null ? q[0] / (1 + q[1] / 100) : null, time: Math.floor(Date.now() / 1000), live: true};
  }

  // ---------------------------------------------------------------- replay (Phase 2.3)
  // service/ml_tape.py --archive keeps the last 60 finished sessions at /replay/stocks/<day>. Market Lab's
  // replay bar asks for one 5-minute mark at a time; the tape as it stood then is rebuilt here from the
  // archive (downloaded once per session) and answered through live(), exactly like the live view.
  const ARCH = {};
  const r2 = x => Math.round(x * 100) / 100;
  const RFIX = new URLSearchParams(location.search).get("replayfixture");   // local preview: one archive file
  async function replayDates() {
    if (RFIX) { const a = await archive("fixture"); return {dates: a && a.meta ? [a.meta.session] : []}; }
    try {
      const r = await realFetch(`${await dbUrl()}/replay/stocks/index.json?shallow=true`, {cache: "no-store"});
      const j = r.ok ? await r.json() : null;
      return {dates: j ? Object.keys(j).sort().reverse() : []};
    } catch (e) { return {dates: []}; }
  }
  function archive(day) {
    if (RFIX) return ARCH.fixture || (ARCH.fixture = realFetch(RFIX, {cache: "no-store"}).then(r => r.ok ? r.json() : null).catch(() => null));
    if (!/^\d{4}-\d\d-\d\d$/.test(day || "")) return Promise.resolve(null);
    if (!ARCH[day]) ARCH[day] = dbUrl().then(db => realFetch(`${db}/replay/stocks/${day}.json`)).then(r => r.ok ? r.json() : null).catch(() => null);
    return ARCH[day];
  }
  function readAt(changes, m, ltp) {                    // the read that was showing at minute m (0 = none yet)
    let best = null, bm = -1;
    for (const [k, v] of entries(changes)) if (k !== "ev" && +k <= m && +k > bm) { bm = +k; best = v; }
    if (!best) return null;
    if (Array.isArray(best)) {                          // a stock tile's read, packed by ml_tape.pack_read
      const [s, o, f] = best;
      best = {struct: Array.isArray(s) ? {type: s[0], dir: s[1], time: s[2]} : null,
              ob: Array.isArray(o) ? {dir: o[0], lo: o[1], hi: o[2], time: o[3], tested: !!o[4]} : null,
              fvg: Array.isArray(f) ? {dir: f[0], lo: f[1], hi: f[2], time: f[3], status: f[4]} : null};
    }
    // the archive drops each zone's distance from the price (it moved every bar); put it back for this minute,
    // the way quant/smc.py and mlsmc.js measure it: from the nearest edge, 0 inside the zone
    const dist = z => {
      if (!z || typeof z !== "object" || num(z.lo) == null || num(z.hi) == null || !ltp) return z;
      const edge = ltp > z.hi ? z.hi : ltp < z.lo ? z.lo : ltp;
      return {...z, dist_pct: r2((edge / ltp - 1) * 100)};
    };
    const out = {...best};
    // the day's structure events are stored once per stock; show the ones before this minute
    const ev = entries((changes || {}).ev).map(([, e]) => e).filter(e => Array.isArray(e) && e[0] < m);
    if (ev.length) out.ev = ev;
    for (const k of ["ob", "fvg"]) if (out[k]) out[k] = dist(out[k]);
    for (const k of ["order_blocks", "fvgs"]) if (Array.isArray(out[k])) out[k] = out[k].map(dist);
    return out;
  }
  function pathUpTo(o, m, last) {                        // the 5-minute path before m, plus the price at m
    const p = {};
    for (const [mm, v] of series(o)) if (mm < m) p[mm] = v;
    if (last != null) p[m] = +last.toFixed(3);
    return p;
  }
  function frame(A, m) {
    const nb = Math.floor(m / 5), rows = {}, idx = {}, path = {}, bars = {};
    for (const [k, r] of entries(A.rows)) {
      const b = barList((A.bars || {})[k]).slice(0, nb), [prev, open, rng] = r.x || [];
      if (!b.length || !open) continue;
      const ltp = b[b.length - 1][3], fo = (ltp / open - 1) * 100, p = pathUpTo((A.path || {})[k], m, fo);
      const back = series(p).filter(([mm]) => mm <= m - 15);
      const row = {sym: r.sym || k, name: r.name || r.sym || k, sector: r.sector || "OTHERS",
                   q: [r2(ltp), prev ? r2((ltp / prev - 1) * 100) : 0, r2(fo), r2(fo / (rng || 2))],
                   read: readAt((A.reads || {})[k], m, ltp), trail: back.length ? back[back.length - 1][1] : null};
      if (num(r.pdh) != null) {
        const hi = Math.max(...b.map(x => x[1])), lo = Math.min(...b.map(x => x[2]));
        row.pdh = r.pdh; row.pdl = r.pdl;
        row.liq = [...(hi > r.pdh ? ["PDH"] : []), ...(lo > 0 && lo < r.pdl ? ["PDL"] : [])];
      }
      rows[k] = row; path[k] = p; bars[k] = b;
    }
    for (const [name, x] of entries(A.idx)) {
      const b = barList((A.bars || {})[name]).slice(0, nb), [prev, base] = x.x || [];
      if (!b.length) continue;
      const ltp = b[b.length - 1][3], fo = base ? (ltp / base - 1) * 100 : 0;
      idx[name] = {q: [r2(ltp), prev ? r2((ltp / prev - 1) * 100) : null, r2(fo)], read: readAt((A.reads || {})[name], m, ltp),
                   expiry: x.expiry || null, delay: 0};
      path[name] = pathUpTo((A.path || {})[name], m, fo); bars[name] = b;
    }
    const t = 555 + m, hm = `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
    return {meta: {time: `${A.meta.session}T${hm}:00+05:30`, market: "closed", session: A.meta.session}, rows, idx, path, bars};
  }
  async function replay(day, m) {
    const A = await archive(day);
    if (!A || !A.meta) return {stocks: []};
    return live(true, frame(A, Math.max(5, Math.min(375, Math.round((+m || 5) / 5) * 5))));
  }
  TAPE.replayFrame = frame;                             // console / test hook

  // Show Market Lab's replay button once there is something to replay; ?replay=YYYY-MM-DD opens that session.
  document.addEventListener("DOMContentLoaded", async () => {
    const d = await replayDates();
    if (!d.dates.length) return;
    const btn = document.getElementById("rpbtn");
    if (btn) btn.style.display = "";
    const want = new URLSearchParams(location.search).get("replay");
    if (btn && want) {
      btn.click();
      for (let i = 0; i < 40; i++) {                     // wait for the page to fill the session list
        const sel = document.getElementById("rpdate");
        if (sel && sel.options.length) {
          if ([...sel.options].some(o => o.value === want) && sel.value !== want) { sel.value = want; sel.dispatchEvent(new Event("change")); }
          break;
        }
        await new Promise(r => setTimeout(r, 150));
      }
    }
  });

  const CHART_TTL = 30000, CHART_AT = {};
  async function minuteBars(sym) {
    const k = key(sym);
    if (!FIXTURE && (!TAPE.charts[k] || Date.now() - (CHART_AT[k] || 0) > CHART_TTL)) {
      const r = await realFetch(`${await dbUrl()}/ml/bars1m/${encodeURIComponent(k)}.json`, {cache: "no-store"});
      if (r.ok) { TAPE.charts[k] = await r.json(); CHART_AT[k] = Date.now(); }
    }
    const out = [];
    for (const [day, mins] of entries(TAPE.charts[k])) {
      const t0 = Date.parse(day + "T03:45:00Z") / 1000;          // 09:15 IST
      for (const [m, b] of entries(mins)) {
        if (!Array.isArray(b) || b.length < 4) continue;
        out.push({time: t0 + 60 * (+m), open: b[0], high: b[1], low: b[2], close: b[3], volume: b[4] || 0});
      }
    }
    return out.sort((a, b) => a.time - b.time);
  }

  async function chart(sym, tf) {
    if (tf === "1d") return {error: "Daily candles are not on this site yet. Pick 1m, 5m, 15m or 1H."};
    const bars = window.MLSMC.resample(await minuteBars(sym), tf);
    if (!bars.length) return {error: `No chart bars published for ${sym} yet.`};
    const q = quote(sym);
    return {sym, tf, ltp: q.ltp ?? bars[bars.length - 1].close, prev: q.prev ?? null, candles: bars,
            read: bars.length >= 30 ? window.MLSMC.read(bars, tf === "1m" || tf === "5m" ? 2 : 3) : null};
  }

  /* Phase 3b: the research note under the chart, from /research/<KEY> (built each evening by lab_nightly.py
     with Market Lab's rules on Yahoo Finance and Wikipedia data). Same shape as Market Lab's /api/research,
     except debt sits at the top level and there is no NSE delivery figure. Cached for an hour. */
  const NOTES = {};
  async function research(sym) {
    if (!sym) return {error: "no stock"};
    const c = NOTES[sym];
    if (c && Date.now() - c.at < 3600000) return c.d;
    const fx = new URLSearchParams(location.search).get("researchfixture");   // local preview: {research: {KEY: note}}
    let n;
    if (fx) n = ((await (await realFetch("../" + fx.replace(/[^\w.-]/g, ""))).json()).research || {})[key(sym)] || null;
    else { const r = await realFetch(`${await dbUrl()}/research/${encodeURIComponent(key(sym))}.json`); n = r.ok ? await r.json() : null; }
    if (!n) return {error: `No research note for ${sym} yet.`};
    const d = {...n, balance: {de: n.de ?? null, as_of: null}, peers: n.peers || [], economy: n.economy || [],
               results: n.results || [], summary: n.summary || [], sources: n.sources || [], scores: n.scores || {}, weights: n.weights || {}};
    NOTES[sym] = {d, at: Date.now()};
    return d;
  }

  async function answer(url) {
    const u = new URL(url, location.href), q = Object.fromEntries(u.searchParams), p = u.pathname;
    await ready();
    switch (p) {
      case "/api/sm/live": return live(q.paths !== "0");
      case "/api/sm/quote": return quote((q.sym || "NIFTY").toUpperCase());
      case "/api/sm/chart": return chart((q.sym || "NIFTY").toUpperCase(), q.tf || "5m");
      case "/api/sm/replay/dates": return replayDates();
      case "/api/sm/replay": return replay(q.date, q.m);
      case "/api/lab/summary": return {list: []};                                     // Swing Lab: a later phase
      case "/api/lab/swing": return {list: [], exits: {}};
      case "/api/lab/trades": return {trades: [], note: "The Swing Lab is not on this site yet."};
      case "/api/research": return research((q.sym || "").toUpperCase());
      default: return {error: "not available on this site"};
    }
  }

  window.fetch = function (input, init) {
    const url = typeof input === "string" ? input : input && input.url;
    if (url && /^\/api\//.test(url)) {
      return answer(url).then(obj => new Response(JSON.stringify(obj), {status: 200, headers: {"Content-Type": "application/json"}}),
                              err => new Response(JSON.stringify({error: String(err && err.message || err)}), {status: 200, headers: {"Content-Type": "application/json"}}));
    }
    return realFetch(input, init);
  };
  ready();
})();
