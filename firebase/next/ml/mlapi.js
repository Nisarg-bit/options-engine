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

  function live(withPaths) {
    const t = TAPE.tree || {}, stocks = [];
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

  async function answer(url) {
    const u = new URL(url, location.href), q = Object.fromEntries(u.searchParams), p = u.pathname;
    await ready();
    switch (p) {
      case "/api/sm/live": return live(q.paths !== "0");
      case "/api/sm/quote": return quote((q.sym || "NIFTY").toUpperCase());
      case "/api/sm/chart": return chart((q.sym || "NIFTY").toUpperCase(), q.tf || "5m");
      case "/api/sm/replay/dates": return {dates: []};                               // replay: a later phase
      case "/api/lab/summary": return {list: []};                                     // Swing Lab: a later phase
      case "/api/lab/swing": return {list: [], exits: {}};
      case "/api/lab/trades": return {trades: [], note: "The Swing Lab is not on this site yet."};
      case "/api/research": return {error: "Research notes are not on this site yet."};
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
