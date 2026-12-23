/* Smart-money read of one chart, in the browser: the same algorithms as quant/smc.py (ported from
   Market Lab, Copyright (c) 2026 Market Lab contributors, MIT licence: https://github.com/heysanjeevv/market-lab).
   The pop-up chart switches between 1m, 5m, 15m and 1H, so the read is computed here from the
   published 1-minute bars instead of being published for every timeframe of every stock.
   tests/test_smc.py runs this file under Node against the Python version and requires agreement.

   Bars: [{time (epoch seconds), open, high, low, close, volume}], oldest first. */
(function (root) {
  "use strict";
  const IST = 19800;                                   // +05:30, no daylight saving
  const istDay = t => { const d = new Date((t + IST) * 1000); return d.toISOString().slice(0, 10); };
  const istMin = t => Math.floor(((t + IST) % 86400) / 60);
  const hm = t => { const m = istMin(t); return String(Math.floor(m / 60)).padStart(2, "0") + ":" + String(m % 60).padStart(2, "0"); };

  // Python's round(): halves go to the even neighbour.
  function pyRound(x, nd = 0) {
    const p = Math.pow(10, nd), y = x * p, f = Math.floor(y), diff = y - f;
    let r;
    if (Math.abs(diff - 0.5) < 1e-9) r = (f % 2 === 0) ? f : f + 1;
    else r = Math.round(y);
    return r / p;
  }

  function atr(b, n = 14) {
    const a = 1 / n, out = new Array(b.length);
    let y = null;
    for (let i = 0; i < b.length; i++) {
      const pc = i ? b[i - 1].close : null;
      const tr = pc == null ? b[i].high - b[i].low : Math.max(b[i].high - b[i].low, Math.abs(b[i].high - pc), Math.abs(b[i].low - pc));
      y = y == null ? tr : (1 - a) * y + a * tr;
      out[i] = y;
    }
    return out;
  }

  function swings(b, n) {
    const out = [];
    for (let i = n; i < b.length - n; i++) {
      let mx = -Infinity, mn = Infinity;
      for (let k = i - n; k <= i + n; k++) { if (b[k].high > mx) mx = b[k].high; if (b[k].low < mn) mn = b[k].low; }
      if (b[i].high === mx) out.push({id: out.length, time: b[i].time, kind: "H", price: b[i].high, conf: b[i + n].time});
      if (b[i].low === mn) out.push({id: out.length, time: b[i].time, kind: "L", price: b[i].low, conf: b[i + n].time});
    }
    return out;
  }

  function structureEvents(b, sw) {
    const s = sw.slice().sort((p, q) => p.conf - q.conf);
    const ev = [];
    let trend = 0, hi = null, lo = null, usedHi = null, usedLo = null, j = 0;
    for (let i = 0; i < b.length; i++) {
      const t = b[i].time;
      while (j < s.length && s[j].conf <= t) { if (s[j].kind === "H") hi = s[j]; else lo = s[j]; j++; }
      const c = b[i].close;
      if (hi && c > hi.price && usedHi !== hi.id) { ev.push({time: t, type: trend < 0 ? "CHoCH" : "BOS", dir: "bull", level: hi.price}); trend = 1; usedHi = hi.id; }
      else if (lo && c < lo.price && usedLo !== lo.id) { ev.push({time: t, type: trend > 0 ? "CHoCH" : "BOS", dir: "bear", level: lo.price}); trend = -1; usedLo = lo.id; }
    }
    return {ev, trend};
  }

  function fvgs(b, lookback = 300) {
    const d = b.slice(-lookback), out = [];
    for (let i = 2; i < d.length; i++) {
      if (d[i].low > d[i - 2].high) out.push({dir: 1, lo: d[i - 2].high, hi: d[i].low, i});
      else if (d[i].high < d[i - 2].low) out.push({dir: -1, lo: d[i].high, hi: d[i - 2].low, i});
    }
    for (const g of out) {
      let touched = false, filled = false;
      for (let k = g.i + 1; k < d.length; k++) {
        if (g.dir > 0) { if (d[k].low <= g.hi) touched = true; if (d[k].low <= g.lo) filled = true; }
        else { if (d[k].high >= g.lo) touched = true; if (d[k].high >= g.hi) filled = true; }
      }
      g.touched = touched; g.filled = filled; g.time = d[g.i].time;
      g.status = filled ? "filled" : touched ? "touched, not filled" : "untouched";
    }
    return out;
  }

  function orderBlocks(b, ev, lookback = 300) {
    const d = b.slice(-lookback), idx = new Map(d.map((x, i) => [x.time, i])), out = [];
    for (const e of ev) {
      const k = idx.get(e.time);
      if (k === undefined) continue;
      const s = e.dir === "bull" ? 1 : -1;
      let j = null;
      for (let m = k - 1; m > Math.max(k - 15, 0); m--) {
        if (s > 0 ? d[m].close < d[m].open : d[m].close > d[m].open) { j = m; break; }
      }
      if (j === null) continue;
      const ob = {dir: s, lo: d[j].low, hi: d[j].high, time: d[j].time, formed: d[k].time, type: e.type, tested: false, broken: false};
      for (let m = k + 1; m < d.length; m++) {
        if (s > 0 ? d[m].low <= ob.hi : d[m].high >= ob.lo) ob.tested = true;
        if (s > 0 ? d[m].close < ob.lo : d[m].close > ob.hi) ob.broken = true;
      }
      out.push(ob);
    }
    return out;
  }

  function vwap(b) {
    let any = 0;
    for (const x of b) any += x.volume || 0;
    if (!any) return null;
    const out = new Array(b.length);
    let day = null, pv = 0, v = 0;
    for (let i = 0; i < b.length; i++) {
      const d = istDay(b[i].time);
      if (d !== day) { day = d; pv = 0; v = 0; }
      const vol = b[i].volume || 0;
      pv += (b[i].high + b[i].low + b[i].close) / 3 * vol; v += vol;
      out[i] = v ? pv / v : NaN;
    }
    return out;
  }

  function read(b, swing = 2) {
    if (!b || b.length < 30) return null;
    const A = atr(b), sw = swings(b, swing), {ev, trend} = structureEvents(b, sw);
    const days = b.map(x => istDay(x.time)), lastDay = days[days.length - 1];
    const today = b.filter((x, i) => days[i] === lastDay);
    const uniq = [...new Set(days)].sort();
    const prev = uniq.length > 1 ? b.filter((x, i) => days[i] === uniq[uniq.length - 2]) : null;
    const t0 = today[0].time, last = b[b.length - 1].close;
    const out = {price: last, bias: {1: "bullish", "-1": "bearish", 0: "neutral"}[trend], atr: pyRound(A[A.length - 1], 2)};
    const tev = ev.filter(e => e.time >= t0), le = ev.length ? ev[ev.length - 1] : null;
    out.structure = {last: le && {type: le.type, dir: le.dir, level: pyRound(le.level, 2), time: hm(le.time), today: le.time >= t0}, breaks_today: tev.length};
    const allOb = orderBlocks(b, ev), allFv = fvgs(b);
    const obs = allOb.filter(x => !x.broken), fv = allFv.filter(x => !x.filled);
    const near = zs => zs.map((z, i) => [Math.abs((z.lo + z.hi) / 2 - last), i, z]).sort((p, q) => p[0] - q[0] || p[1] - q[1]).slice(0, 3).map(r => r[2]);
    const fmt = z => {
      const edge = last > z.hi ? z.hi : last < z.lo ? z.lo : last;
      const o = {dir: z.dir, lo: pyRound(z.lo, 2), hi: pyRound(z.hi, 2), time: z.time, dist_pct: pyRound((edge / last - 1) * 100, 2)};
      if ("tested" in z) o.tested = z.tested; else o.status = z.status;
      return o;
    };
    out.order_blocks = near(obs).map(fmt);
    out.fvgs = near(fv).map(fmt);
    const liq = {};
    if (prev && prev.length) {
      liq.pdh = Math.max(...prev.map(x => x.high)); liq.pdl = Math.min(...prev.map(x => x.low)); liq.pdc = prev[prev.length - 1].close;
    }
    const orng = today.filter(x => istMin(x.time) - 555 < 15);
    if (orng.length) { liq.or_hi = Math.max(...orng.map(x => x.high)); liq.or_lo = Math.min(...orng.map(x => x.low)); }
    const swept = [];
    for (const [k, side] of [["pdh", 1], ["pdl", -1]]) {
      if (k in liq) {
        const hit = today.find(x => side > 0 ? x.high > liq[k] : x.low < liq[k]);
        if (hit) swept.push({label: k.toUpperCase() + " " + hm(hit.time), time: hit.time});
      }
    }
    out.liquidity = {};
    for (const [k, v] of Object.entries(liq)) out.liquidity[k] = pyRound(v, 2);
    out.liquidity.swept = swept.map(s => s.label);
    const vw = vwap(b);
    if (vw) {
      out.vwap = pyRound(vw[vw.length - 1], 2);
      let up = 0, tot = 0;
      for (const x of today) { tot += x.volume || 0; if (x.close >= x.open) up += x.volume || 0; }
      out.buyers_pct = tot ? pyRound(up / tot * 100) : null;
    }
    const evs = [];
    if ("pdc" in liq && today.length) {
      const gap = (today[0].open / liq.pdc - 1) * 100;
      if (Math.abs(gap) >= 0.2) {
        const fill = today.find(x => gap > 0 ? x.low <= liq.pdc : x.high >= liq.pdc);
        evs.push([today[0].time, `Gap ${gap > 0 ? "up" : "down"} ${gap > 0 ? "+" : gap < 0 ? "-" : ""}${Math.abs(gap).toFixed(1)}%`]);
        if (fill) evs.push([fill.time, "Gap filled"]);
      }
    }
    for (const e of tev) evs.push([e.time, `${e.type} ${e.dir === "bull" ? "up" : "down"}`]);
    for (const z of allFv) if (z.time >= t0) evs.push([z.time, `FVG formed (${z.dir > 0 ? "bull" : "bear"})`]);
    for (const z of allOb) if (z.formed >= t0) evs.push([z.formed, `Order block formed (${z.dir > 0 ? "bull" : "bear"})`]);
    for (const s of swept) {
      const [k, h] = s.label.split(" "), [hh, mm] = h.split(":").map(Number);
      evs.push([Date.parse(lastDay + "T00:00:00Z") / 1000 - IST + (hh * 60 + mm) * 60, `${k} swept`]);
    }
    evs.sort((p, q) => p[0] - q[0]);
    const gaps = evs.filter(e => e[1].startsWith("Gap")), rest = evs.filter(e => !e[1].startsWith("Gap"));
    out.events = gaps.concat(rest.slice(-(16 - gaps.length))).map(([t, x]) => ({time: hm(t), text: x}));
    out.chart = {
      events: ev.map(e => ({time: e.time, type: e.type, dir: e.dir, level: e.level})).slice(-40),
      obs: obs.slice(-6).map(z => ({...fmt(z), end: null})), fvgs: fv.slice(-8).map(fmt),
      vwap: vw ? b.map((x, i) => [x.time, vw[i]]).filter(([t, v]) => t >= t0 && !Number.isNaN(v)).map(([t, v]) => ({time: t, value: pyRound(v, 2)})) : []
    };
    return out;
  }

  /* 1-minute bars to a coarser timeframe, buckets anchored at 09:15 IST (03:45 UTC), as Yahoo and
     Market Lab draw them. tf: "1m" | "5m" | "15m" | "60m". */
  function resample(bars, tf) {
    const sec = {"1m": 60, "5m": 300, "15m": 900, "60m": 3600}[tf];
    if (!sec || sec === 60) return bars.slice();
    const off = 13500 % sec, out = [];
    let cur = null;
    for (const x of bars) {
      const t = Math.floor((x.time - off) / sec) * sec + off;
      if (!cur || cur.time !== t) { cur = {time: t, open: x.open, high: x.high, low: x.low, close: x.close, volume: x.volume || 0}; out.push(cur); }
      else { cur.high = Math.max(cur.high, x.high); cur.low = Math.min(cur.low, x.low); cur.close = x.close; cur.volume += x.volume || 0; }
    }
    return out;
  }

  const api = {read, resample, pyRound};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.MLSMC = api;
})(typeof window !== "undefined" ? window : globalThis);
