/* Nifty Desk · Backtest (Markets › Backtest, #markets/backtest).
   Build a rule from conditions, run it on one F&O stock's candles, and see the trades and results after charges.
   Everything runs in the visitor's browser on data the site already publishes: daily cash candles
   (/daily/<KEY>, adjusted for splits and bonuses) or 15-minute candles built from the last five sessions of
   1-minute bars (/ml/bars1m/<KEY>). No server work, nothing stored outside this browser.
   Our own code (inspired by the idea of a no-code strategy tester; nothing is copied from other projects).
   Fills: a signal is read on a bar's close and filled at the next bar's open; a stop is checked before a target
   inside the same bar (the cautious reading); a gap through the stop fills at the open. Charges: the paper agents'
   futures charges plus slippage, 0.131% of the position per round trip. Paper research only. */
(function () {
  /* the site's own helpers, shared by next.js as window.NDH (looked up when used, since next.js loads after this file) */
  const H = () => window.NDH;
  const $ = (a, b) => H().$(a, b), $$ = (a, b) => H().$$(a, b), esc = v => H().esc(v), fin = v => H().fin(v), num = (v, d) => H().num(v, d);
  const day = v => H().day(v), cls = v => H().cls(v), crumbs = p => H().crumbs(p), paint = () => H().paint();
  const dailyCandles = s => H().dailyCandles(s), bars1m = s => H().bars1m(s);
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const COST = 0.131;                                   // % per round trip: research/swing_lab.py cost_frac()
  const KEY = 'nd-bt';

  /* ---------- indicators (each returns an array the length of the candles; null while warming up) ---------- */
  const sma = (a, n) => a.map((_, i) => { if (i < n - 1) return null; let s = 0; for (let j = i - n + 1; j <= i; j++) s += a[j]; return s / n; });
  const ema = (a, n) => { const k = 2 / (n + 1), o = []; let e = null; a.forEach((v, i) => { if (i < n - 1) { o.push(null); return; } e = e == null ? a.slice(0, n).reduce((s, x) => s + x, 0) / n : v * k + e * (1 - k); o.push(e); }); return o; };
  const wilder = (a, n) => { const o = a.map(() => null); if (a.length < n) return o; let s = 0; for (let i = 0; i < n; i++) s += a[i]; let v = s / n; o[n - 1] = v; for (let i = n; i < a.length; i++) { v = (v * (n - 1) + a[i]) / n; o[i] = v; } return o; };
  function rsi(c, n) {
    const o = c.map(() => null); if (c.length <= n) return o; let g = 0, l = 0;
    for (let i = 1; i <= n; i++) { const d = c[i] - c[i - 1]; if (d > 0) g += d; else l -= d; }
    g /= n; l /= n; o[n] = l === 0 ? 100 : 100 - 100 / (1 + g / l);
    for (let i = n + 1; i < c.length; i++) { const d = c[i] - c[i - 1]; g = (g * (n - 1) + Math.max(d, 0)) / n; l = (l * (n - 1) + Math.max(-d, 0)) / n; o[i] = l === 0 ? 100 : 100 - 100 / (1 + g / l); }
    return o;
  }
  const trueRange = k => k.c.map((_, i) => i ? Math.max(k.h[i] - k.l[i], Math.abs(k.h[i] - k.c[i - 1]), Math.abs(k.l[i] - k.c[i - 1])) : k.h[i] - k.l[i]);
  function supertrend(k, n, m) {
    const atr = wilder(trueRange(k), n), N = k.c.length, line = Array(N).fill(null); let fu = null, fl = null, up = true;
    for (let i = 0; i < N; i++) {
      if (atr[i] == null) continue;
      const mid = (k.h[i] + k.l[i]) / 2, bu = mid + m * atr[i], bl = mid - m * atr[i];
      fu = fu == null || bu < fu || k.c[i - 1] > fu ? bu : fu; fl = fl == null || bl > fl || k.c[i - 1] < fl ? bl : fl;
      if (up && k.c[i] < fl) up = false; else if (!up && k.c[i] > fu) up = true;
      line[i] = up ? fl : fu;
    }
    return line;
  }
  const prevMax = (a, n) => a.map((_, i) => i < n ? null : Math.max(...a.slice(i - n, i)));      // excludes today
  const prevMin = (a, n) => a.map((_, i) => i < n ? null : Math.min(...a.slice(i - n, i)));
  const change = (a, n) => a.map((v, i) => i < n ? null : (v / a[i - n] - 1) * 100);
  function vwap(k) {
    let pv = 0, vv = 0, d = null;
    return k.c.map((c, i) => { if (k.day[i] !== d) { d = k.day[i]; pv = 0; vv = 0; } const v = k.v[i] || 0; pv += (k.h[i] + k.l[i] + c) / 3 * v; vv += v; return vv ? pv / vv : null; });
  }

  /* The operands a condition can use. `p` is the label pattern for the bar unit (day / bar). */
  const OPS = [
    ['close', 'Close'], ['open', 'Open'], ['high', 'High'], ['low', 'Low'], ['volume', 'Volume'],
    ['ema9', 'EMA 9'], ['ema20', 'EMA 20'], ['ema50', 'EMA 50'], ['ema200', 'EMA 200'],
    ['sma5', 'SMA 5'], ['sma20', 'SMA 20'], ['sma50', 'SMA 50'], ['sma200', 'SMA 200'],
    ['rsi14', 'RSI 14'], ['rsi2', 'RSI 2'], ['macd', 'MACD line'], ['macds', 'MACD signal'], ['macdh', 'MACD histogram'],
    ['bbu', 'Bollinger upper (20, 2)'], ['bbm', 'Bollinger middle (20)'], ['bbl', 'Bollinger lower (20, 2)'],
    ['st', 'Supertrend line (10, 3)'], ['atr14', 'ATR 14'], ['vwap', 'VWAP (15m only)'],
    ['hh20', '20-{u} high (before this one)'], ['hh55', '55-{u} high (before this one)'], ['ll10', '10-{u} low (before this one)'], ['ll20', '20-{u} low (before this one)'],
    ['vol20', 'Volume, 20-{u} average'], ['chg1', 'Change over 1 {u}, %'], ['chg5', 'Change over 5 {u}s, %'], ['chg20', 'Change over 20 {u}s, %'],
  ];
  const opLabel = (id, tf) => (OPS.find(o => o[0] === id) || [id, id])[1].replace('{u}', tf === 'd1' ? 'day' : 'bar');

  function build(k) {
    const c = k.c, e12 = ema(c, 12), e26 = ema(c, 26);
    const ml = c.map((_, i) => e12[i] == null || e26[i] == null ? null : e12[i] - e26[i]);
    const first = ml.findIndex(v => v != null), sig = Array(c.length).fill(null);
    if (first >= 0) ema(ml.slice(first), 9).forEach((v, j) => { sig[first + j] = v; });
    const mid = sma(c, 20), sd = c.map((_, i) => { if (mid[i] == null) return null; let s = 0; for (let j = i - 19; j <= i; j++) s += (c[j] - mid[i]) ** 2; return Math.sqrt(s / 20); });
    return {
      close: c, open: k.o, high: k.h, low: k.l, volume: k.v,
      ema9: ema(c, 9), ema20: ema(c, 20), ema50: ema(c, 50), ema200: ema(c, 200),
      sma5: sma(c, 5), sma20: mid, sma50: sma(c, 50), sma200: sma(c, 200),
      rsi14: rsi(c, 14), rsi2: rsi(c, 2), macd: ml, macds: sig, macdh: ml.map((v, i) => v == null || sig[i] == null ? null : v - sig[i]),
      bbu: mid.map((m, i) => m == null ? null : m + 2 * sd[i]), bbm: mid, bbl: mid.map((m, i) => m == null ? null : m - 2 * sd[i]),
      st: supertrend(k, 10, 3), atr14: wilder(trueRange(k), 14), vwap: k.day ? vwap(k) : c.map(() => null),
      hh20: prevMax(k.h, 20), hh55: prevMax(k.h, 55), ll10: prevMin(k.l, 10), ll20: prevMin(k.l, 20),
      vol20: prevMax(k.v, 0).map((_, i) => i < 20 ? null : k.v.slice(i - 20, i).reduce((s, x) => s + x, 0) / 20),
      chg1: change(c, 1), chg5: change(c, 5), chg20: change(c, 20),
    };
  }

  /* A condition: {a: operand, op: 'xa'|'xb'|'gt'|'lt', b: operand | 'num', n: number, m: multiplier on b} */
  function val(S, cond, i) {
    const b = cond.b === 'num' ? +cond.n : (S[cond.b] || [])[i];
    return b == null || !isFinite(b) ? null : (cond.b === 'num' ? b : b * (+cond.m || 1));
  }
  function test(S, cond, i) {
    const a = (S[cond.a] || [])[i], b = val(S, cond, i);
    if (a == null || b == null) return false;
    if (cond.op === 'gt') return a > b;
    if (cond.op === 'lt') return a < b;
    if (i < 1) return false;
    const a0 = (S[cond.a] || [])[i - 1], b0 = val(S, cond, i - 1);
    if (a0 == null || b0 == null) return false;
    return cond.op === 'xa' ? a0 <= b0 && a > b : a0 >= b0 && a < b;
  }
  const fires = (S, list, mode, i) => list.length > 0 && (mode === 'any' ? list.some(c => test(S, c, i)) : list.every(c => test(S, c, i)));

  /* The engine. Returns {trades, equity[], hold[]} in % terms. */
  function run(k, rule) {
    const S = build(k), N = k.c.length, out = [], eq = Array(N).fill(100), hold = k.c.map(c => c / k.c[0] * 100);
    const stopP = +rule.stop > 0 ? +rule.stop / 100 : null, tgtP = +rule.target > 0 ? +rule.target / 100 : null, maxB = +rule.maxBars > 0 ? +rule.maxBars : null;
    let pos = null, cash = 100;
    const sides = rule.side === 'both' ? ['long', 'short'] : [rule.side];
    const close = (j, px, why) => {
      const gross = pos.side === 'long' ? (px / pos.e - 1) * 100 : (1 - px / pos.e) * 100;
      const net = gross - COST;
      cash *= 1 + net / 100;
      out.push({ side: pos.side, i: pos.i, j, e: pos.e, x: px, stop: pos.s0, gross, net, why, R: stopP ? net / (stopP * 100) : null, bars: j - pos.i + 1 });
      pos = null;
    };
    for (let i = 0; i < N; i++) {
      if (pos) {                                                         // manage an open trade on bar i
        const L = pos.side === 'long', o = k.o[i], h = k.h[i], l = k.l[i], c = k.c[i];
        let done = false;
        if (pos.exitNext) { close(i, o, 'Exit rule'); done = true; }
        if (!done && pos.s != null) {
          if (i > pos.i && (L ? o <= pos.s : o >= pos.s)) { close(i, o, pos.locked ? 'Profit lock' : 'Stop'); done = true; }
          else if (L ? l <= pos.s : h >= pos.s) { close(i, pos.s, pos.locked ? 'Profit lock' : 'Stop'); done = true; }
        }
        if (!done && pos.t != null && (L ? h >= pos.t : l <= pos.t)) { close(i, i > pos.i ? (L ? Math.max(pos.t, o) : Math.min(pos.t, o)) : pos.t, 'Target'); done = true; }
        if (!done && rule.lock && stopP) {                              // profit lock: +1R -> entry + costs; from +1.5R trail 1R
          const R = pos.e * stopP, best = L ? Math.max(pos.best, h) : Math.min(pos.best, l); pos.best = best;
          const run1 = L ? best - pos.e : pos.e - best;
          if (run1 >= R) { const be = L ? pos.e * (1 + COST / 100) : pos.e * (1 - COST / 100); pos.s = L ? Math.max(pos.s, be) : Math.min(pos.s, be); pos.locked = true; }
          if (run1 >= 1.5 * R) pos.s = L ? Math.max(pos.s, best - R) : Math.min(pos.s, best + R);
        }
        if (!done && k.day && rule.dayEnd && (i === N - 1 || k.day[i + 1] !== k.day[i])) { close(i, c, 'Day end'); done = true; }
        if (!done && maxB && i - pos.i + 1 >= maxB) { close(i, c, 'Time'); done = true; }
        if (!done && i < N - 1) {                                       // an exit rule on this close leaves at the next open
          const ex = (pos.side === 'long' ? rule.exitLong : rule.exitShort) || [], opp = (pos.side === 'long' ? rule.short : rule.long) || [];
          if ((ex.length && fires(S, ex, rule.exitMode || 'any', i)) || (rule.opposite && fires(S, opp, rule.mode, i))) pos.exitNext = true;
        }
        if (!done && i === N - 1) close(i, c, 'Still open');
      }
      if (!pos && i < N - 1) {                                           // a signal on this close enters at the next open
        for (const side of sides) {
          if (fires(S, side === 'long' ? rule.long : rule.short, rule.mode, i)) {
            const e = k.o[i + 1], L = side === 'long';
            pos = { side, i: i + 1, e, s: stopP ? (L ? e * (1 - stopP) : e * (1 + stopP)) : null, t: tgtP ? (L ? e * (1 + tgtP) : e * (1 - tgtP)) : null, best: e, locked: false };
            pos.s0 = pos.s;
            break;
          }
        }
      }
      // mark to market for the equity curve
      eq[i] = pos && i >= pos.i ? cash * (1 + ((pos.side === 'long' ? k.c[i] / pos.e - 1 : 1 - k.c[i] / pos.e))) : cash;
    }
    return { trades: out, equity: eq, hold };
  }

  /* ---------- data ---------- */
  async function candlesFor(sym, tf) {
    if (tf === 'd1') {
      const d = await dailyCandles(sym);
      if (!d || !(d.c || []).length) return null;
      return { t: d.t.slice(), o: d.o.slice(), h: d.h.slice(), l: d.l.slice(), c: d.c.slice(), v: (d.v || d.c.map(() => 0)).slice(), day: null };
    }
    const days = await bars1m(sym), k = { t: [], o: [], h: [], l: [], c: [], v: [], day: [] };
    Object.keys(days || {}).sort().slice(-5).forEach(d => {
      const raw = days[d], bars = Array.isArray(raw) ? raw.map((b, m) => [m, b]) : Object.entries(raw || {}).map(([m, b]) => [+m, b]).sort((a, b) => a[0] - b[0]);
      let g = null, gb = -1;
      const push = () => { k.t.push(`${d} ${g.t}`); k.o.push(g.o); k.h.push(g.h); k.l.push(g.l); k.c.push(g.c); k.v.push(g.v); k.day.push(d); };
      for (const [m, b] of bars) {
        if (!Array.isArray(b) || !isFinite(b[3])) continue;
        const bk = Math.floor(m / 15);
        if (bk !== gb) { if (g) push(); gb = bk; const t = 555 + bk * 15; g = { t: `${String(Math.floor(t / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`, o: b[0], h: b[1], l: b[2], c: b[3], v: b[4] || 0 }; }
        else { g.h = Math.max(g.h, b[1]); g.l = Math.min(g.l, b[2]); g.c = b[3]; g.v += b[4] || 0; }
      }
      if (g) push();
    });
    return k.c.length ? k : null;
  }

  /* ---------- rule state ---------- */
  const C = (a, op, b, n, m) => ({ a, op, b, n: n ?? '', m: m ?? 1 });
  const PRESETS = {
    ema: { name: 'EMA 20 cross with momentum', side: 'long', mode: 'all', long: [C('close', 'xa', 'ema20'), C('rsi14', 'gt', 'num', 50), C('volume', 'gt', 'vol20', '', 1.5)], short: [C('close', 'xb', 'ema20'), C('rsi14', 'lt', 'num', 50), C('volume', 'gt', 'vol20', '', 1.5)], exitLong: [], exitShort: [], exitMode: 'any', stop: 3, target: 6, maxBars: 10, lock: true, opposite: false, dayEnd: true },
    desk: { name: "Our desk's swing rule (simplified)", side: 'both', mode: 'all', long: [C('chg5', 'gt', 'num', 1), C('close', 'gt', 'ema20')], short: [C('chg5', 'lt', 'num', -1), C('close', 'lt', 'ema20')], exitLong: [], exitShort: [], exitMode: 'any', stop: 3, target: 6, maxBars: 5, lock: true, opposite: false, dayEnd: true },
    turtle: { name: '55-day breakout', side: 'long', mode: 'all', long: [C('close', 'gt', 'hh55'), C('close', 'gt', 'sma200')], short: [C('close', 'lt', 'll20')], exitLong: [C('close', 'lt', 'll20')], exitShort: [], exitMode: 'any', stop: 6, target: '', maxBars: 60, lock: true, opposite: false, dayEnd: true },
    rsi2: { name: 'RSI(2) dip in an uptrend', side: 'long', mode: 'all', long: [C('rsi2', 'lt', 'num', 10), C('close', 'gt', 'sma200')], short: [C('rsi2', 'gt', 'num', 90), C('close', 'lt', 'sma200')], exitLong: [C('close', 'gt', 'sma5')], exitShort: [C('close', 'lt', 'sma5')], exitMode: 'any', stop: 5, target: '', maxBars: 10, lock: false, opposite: false, dayEnd: true },
  };
  const clone = o => JSON.parse(JSON.stringify(o));
  function load() {
    try { const s = JSON.parse(localStorage.getItem(KEY) || 'null'); if (s && s.rule && Array.isArray(s.rule.long)) return s; } catch (e) {}
    return { sym: 'TATASTEEL', tf: 'd1', rule: clone(PRESETS.ema) };
  }
  let ST = load(), RES = null;
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(ST)); } catch (e) {} };

  /* ---------- page ---------- */
  const opt = (v, l, sel) => `<option value="${esc(v)}"${sel ? ' selected' : ''}>${esc(l)}</option>`;
  function condRow(list, idx, c, tf) {
    const ops = [['xa', 'crosses above'], ['xb', 'crosses below'], ['gt', 'is above'], ['lt', 'is below']];
    return `<div class="bt-cond" data-list="${list}" data-i="${idx}">
      <select data-f="a" aria-label="Left side">${OPS.map(o => opt(o[0], opLabel(o[0], tf), o[0] === c.a)).join('')}</select>
      <select data-f="op" aria-label="Comparison">${ops.map(o => opt(o[0], o[1], o[0] === c.op)).join('')}</select>
      <select data-f="b" aria-label="Right side">${opt('num', 'a number', c.b === 'num')}${OPS.map(o => opt(o[0], opLabel(o[0], tf), o[0] === c.b)).join('')}</select>
      ${c.b === 'num' ? `<input data-f="n" type="number" step="any" value="${esc(c.n)}" aria-label="Number" class="bt-n">` : `<label class="bt-m">× <input data-f="m" type="number" step="0.1" value="${esc(c.m)}" aria-label="Multiplier"></label>`}
      <button class="bt-x" data-del aria-label="Remove this condition">×</button></div>`;
  }
  function condBox(title, list, tf, modeKey) {
    const L = ST.rule[list] || [], mode = ST.rule[modeKey] || 'all';
    return `<div class="bt-box"><div class="bt-row"><b>${esc(title)}</b>
      <div class="seg" role="group" aria-label="${esc(title)}: how conditions combine">${[['all', 'ALL of'], ['any', 'ANY of']].map(([m, l]) => `<button data-btmode="${modeKey}" data-v="${m}" aria-pressed="${mode === m}">${l}</button>`).join('')}</div></div>
      ${L.map((c, i) => condRow(list, i, c, tf)).join('') || `<p class="small muted">No conditions${list.startsWith('exit') ? ': only the stop, target and time limit close trades' : ''}.</p>`}
      <button class="link" data-btadd="${list}">+ Condition</button></div>`;
  }

  window.btView = async function () {
    const p = H().D?.pulse, syms = [...new Set((p?.stock_oi?.rows || []).map(r => r.symbol))].sort();
    if (syms.length && !syms.includes(ST.sym)) ST.sym = syms[0];
    const r = ST.rule, tf = ST.tf, unit = tf === 'd1' ? 'days' : 'bars';
    const head = crumbs([['Markets', '#markets'], ['Backtest', '']]);
    return head + `<div class="hero slim"><p class="eyebrow">Research · runs in your browser</p><h1>Backtest a rule</h1>
      <p class="muted">Pick a stock, describe when to get in and out, and see how that rule would have done on its past candles, after charges.</p></div>
      <div class="card bt">
        <div class="bt-row"><label>Stock <select id="bt-sym">${(syms.length ? syms : [ST.sym]).map(s => opt(s, s, s === ST.sym)).join('')}</select></label>
          <div class="seg" role="group" aria-label="Candles">${[['d1', 'Daily · since Jul 2024'], ['m15', '15m · last 5 days']].map(([v, l]) => `<button data-bttf="${v}" aria-pressed="${tf === v}">${l}</button>`).join('')}</div>
          <div class="seg" role="group" aria-label="Side">${[['long', 'Long'], ['short', 'Short'], ['both', 'Both']].map(([v, l]) => `<button data-btside="${v}" aria-pressed="${r.side === v}">${l}</button>`).join('')}</div></div>
        <div class="bt-row small">Presets: ${Object.entries(PRESETS).map(([k, v]) => `<button class="link" data-btpreset="${k}">${esc(v.name)}</button>`).join(' · ')}</div>
        ${r.side !== 'short' ? condBox('Buy (go long) when', 'long', tf, 'mode') : ''}
        ${r.side !== 'long' ? condBox('Sell short when', 'short', tf, 'mode') : ''}
        ${r.side !== 'short' ? condBox('Close a long early when', 'exitLong', tf, 'exitMode') : ''}
        ${r.side !== 'long' ? condBox('Close a short early when', 'exitShort', tf, 'exitMode') : ''}
        <div class="bt-row bt-exit"><b>Exits</b>
          <label>Stop <input id="bt-stop" type="number" step="0.1" min="0" value="${esc(r.stop)}">%</label>
          <label>Target <input id="bt-target" type="number" step="0.1" min="0" value="${esc(r.target)}" placeholder="none">%</label>
          <label>At most <input id="bt-max" type="number" step="1" min="0" value="${esc(r.maxBars)}" placeholder="no limit"> ${unit}</label>
          <label><input id="bt-lock" type="checkbox" ${r.lock ? 'checked' : ''}> Profit lock</label>
          <label><input id="bt-opp" type="checkbox" ${r.opposite ? 'checked' : ''}> Close on the opposite signal</label>
          ${tf === 'm15' ? `<label><input id="bt-day" type="checkbox" ${r.dayEnd ? 'checked' : ''}> Close at the day's end</label>` : ''}</div>
        <p class="small muted">Profit lock (as the paper desk): at +1R the stop moves to entry plus charges; from +1.5R it trails 1R behind the best price (1R = the stop distance). Charges: futures brokerage, taxes and slippage, ${COST}% a round trip.</p>
        <div class="bt-row"><span class="sp"></span><button class="btn primary" id="bt-run">Run backtest ▶</button></div>
      </div>
      <div id="bt-res">${RES && RES.key === resKey() ? RES.html : ''}</div>
      <p class="small muted">Signals are read on a candle's close and filled at the next candle's open. Inside one candle the stop is checked before the target. Daily candles are the cash price adjusted for splits and bonuses; 15-minute candles are built from the last five sessions of 1-minute bars. One stock and a couple of years is a small sample: a rule that looks good here still needs the Swing Lab's all-stocks test. Paper research only; not advice.</p>`;
  };
  const resKey = () => JSON.stringify([ST.sym, ST.tf, ST.rule]);

  function results(k, R) {
    const T = R.trades, N = k.c.length, tf = ST.tf, lab = i => tf === 'd1' ? `${day(k.t[i])} ${k.t[i].slice(2, 4)}` : `${day(k.t[i])} ${k.t[i].slice(11)}`;
    const won = T.filter(t => t.net > 0), gw = won.reduce((s, t) => s + t.net, 0), gl = -T.filter(t => t.net <= 0).reduce((s, t) => s + t.net, 0);
    let pk = 0, dd = 0; R.equity.forEach(v => { pk = Math.max(pk, v); dd = Math.min(dd, (v / pk - 1) * 100); });
    const net = R.equity[N - 1] - 100, holdR = R.hold[N - 1] - 100;
    const pct = v => !fin(v) ? '—' : Math.abs(v) < 0.05 ? '0.0%' : (v > 0 ? '+' : '−') + Math.abs(v).toFixed(1) + '%';
    const tiles = [['Trades', T.length, ''], ['Won', T.length ? Math.round(won.length / T.length * 100) + '%' : '—', ''], ['Net after charges', pct(net), cls(net)],
      ['Profit factor', gl > 0 ? (gw / gl).toFixed(2) : T.length ? '∞' : '—', ''], ['Worst fall', pct(dd), dd < 0 ? 'down' : ''], ['Average trade', T.length ? pct(T.reduce((s, t) => s + t.net, 0) / T.length) : '—', ''], ['Holding instead', pct(holdR), cls(holdR)]];
    // equity curve
    const small = innerWidth < 700, W = small ? 400 : 900, H = small ? 190 : 230, L = 6, Rr = small ? 58 : 70, lo = Math.min(...R.equity, ...R.hold), hi = Math.max(...R.equity, ...R.hold), Y = v => H - 16 - (v - lo) / (hi - lo || 1) * (H - 30), X = i => L + i * ((W - L - Rr) / Math.max(1, N - 1));
    const path = a => a.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`).join(' ');
    const grid = [0, .5, 1].map(f => { const v = lo + (hi - lo) * f; return `<line x1="${L}" x2="${W - Rr}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="v-grid"/><text x="${W - Rr + 4}" y="${(Y(v) + 4).toFixed(1)}" class="v-lbl axis">₹${(v * 1000).toLocaleString('en-IN', { maximumFractionDigits: 0 })}</text>`; }).join('');
    const eqSvg = `<svg viewBox="0 0 ${W} ${H}" class="bt-svg" role="img" aria-label="Growth of 1 lakh rupees with the rule, against holding">${grid}<path d="${path(R.hold)}" class="bt-hold"/><path d="${path(R.equity)}" class="bt-eq"/><text x="${L + 4}" y="14" class="v-lbl bt-eq-t">The rule</text><text x="${L + 64}" y="14" class="v-lbl">Holding</text></svg>`;
    // price chart with trades
    const plo = Math.min(...k.l), phi = Math.max(...k.h), H2 = H, PY = v => H2 - 16 - (v - plo) / (phi - plo || 1) * (H2 - 30);
    const pgrid = [0, .5, 1].map(f => { const v = plo + (phi - plo) * f; return `<line x1="${L}" x2="${W - Rr}" y1="${PY(v).toFixed(1)}" y2="${PY(v).toFixed(1)}" class="v-grid"/><text x="${W - Rr + 4}" y="${(PY(v) + 4).toFixed(1)}" class="v-lbl axis">${num(v, v < 100 ? 2 : 0)}</text>`; }).join('');
    const boxes = T.map(t => { const x1 = X(t.i) - 1, x2 = X(t.j) + 1, y1 = Math.min(PY(t.e), PY(t.x)), h = Math.max(4, Math.abs(PY(t.e) - PY(t.x))), up = t.side === 'long', ty = up ? PY(k.l[t.i]) + 11 : PY(k.h[t.i]) - 11, u = up ? 1 : -1;
      return `<rect x="${x1.toFixed(1)}" y="${(y1 - Math.max(0, 4 - Math.abs(PY(t.e) - PY(t.x))) / 2).toFixed(1)}" width="${Math.max(2, x2 - x1).toFixed(1)}" height="${h.toFixed(1)}" class="sw-box ${t.net > 0 ? 'sw-win' : 'sw-loss'}"><title>${esc(`${up ? 'Long' : 'Short'} ${lab(t.i)} to ${lab(t.j)}: ${num(t.e, 2)} to ${num(t.x, 2)}, ${t.why}, ${pct(t.net)} after charges`)}</title></rect><path d="M${(X(t.i) - 4).toFixed(1)} ${(ty + 4 * u).toFixed(1)} L${(X(t.i) + 4).toFixed(1)} ${(ty + 4 * u).toFixed(1)} L${X(t.i).toFixed(1)} ${(ty - 3 * u).toFixed(1)} Z" class="sw-sig"/>`; }).join('');
    const pxLine = k.c.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)} ${PY(v).toFixed(1)}`).join(' ');
    const pxSvg = `<svg viewBox="0 0 ${W} ${H2}" class="bt-svg" role="img" aria-label="Price with each trade marked">${pgrid}${boxes}<path d="${pxLine}" class="bt-px"/></svg>`;
    // periods: month (daily) or day (15m)
    const per = {}; R.equity.forEach((v, i) => { const key = tf === 'd1' ? k.t[i].slice(0, 7) : k.t[i].slice(0, 10); (per[key] = per[key] || []).push(v); });
    let prev = 100; const cells = Object.entries(per).map(([key, vs]) => { const end = vs[vs.length - 1], r = (end / prev - 1) * 100; prev = end;
      const lbl = tf === 'd1' ? `${MONTHS[+key.slice(5, 7) - 1]} ${key.slice(2, 4)}` : day(key); return `<div class="bt-mc ${r > 0.005 ? 'up' : r < -0.005 ? 'down' : ''}" style="--a:${Math.min(1, Math.abs(r) / 6).toFixed(2)}"><span>${esc(lbl)}</span><b>${pct(r)}</b></div>`; }).join('');
    // halves
    const mid = Math.floor(N / 2), half = a => { const w = a.filter(t => t.net > 0).length, s = a.reduce((x, t) => x + t.net, 0); return `<td class="r">${a.length}</td><td class="r">${a.length ? Math.round(w / a.length * 100) + '%' : '—'}</td><td class="r ${cls(s)}">${pct(s)}</td><td class="r">${a.length ? pct(s / a.length) : '—'}</td>`; };
    const h1 = T.filter(t => t.i < mid), h2 = T.filter(t => t.i >= mid);
    // trade list
    const rows = T.map((t, n) => `<tr><td>${n + 1}</td><td>${t.side === 'long' ? 'Long' : 'Short'}</td><td>${esc(lab(t.i))}</td><td>${esc(lab(t.j))}</td><td class="r">${t.bars}</td><td class="r">${num(t.e, 2)}</td><td class="r">${num(t.x, 2)}</td><td>${esc(t.why)}</td><td class="r ${cls(t.net)}">${pct(t.net)}</td></tr>`).join('');
    const warn = T.length < 30 ? `<p class="bt-warn">Only ${T.length} trade${T.length === 1 ? '' : 's'}: too few to trust. A real edge has to show up across many stocks and many trades.</p>` : '';
    RES_CSV = 'side,entry_date,exit_date,bars,entry,exit,reason,gross_pct,net_pct\n' + T.map(t => [t.side, k.t[t.i], k.t[t.j], t.bars, t.e.toFixed(2), t.x.toFixed(2), t.why, t.gross.toFixed(3), t.net.toFixed(3)].join(',')).join('\n');
    return `<div class="card"><div class="row-head"><h3>Results · ${esc(ST.sym)} · ${tf === 'd1' ? 'daily' : '15-minute'} · ${esc(ST.rule.side)}</h3><span class="sp"></span><span class="small muted">${esc(lab(0))} to ${esc(lab(N - 1))} · ${N} candles</span></div>
      <div class="kpis">${tiles.map(([a, b, c]) => `<div><span>${a}</span><b class="${c}">${b}</b></div>`).join('')}</div>${warn}
      <h4>Growth of ₹1,00,000, after charges, against simply holding</h4>${eqSvg}
      <h4>Trades on the price <small class="muted">· triangle where it entered, box to the exit, green won, red lost (hover a box)</small></h4>${pxSvg}
      <div class="grid2"><div><h4>${tf === 'd1' ? 'Month by month' : 'Day by day'}</h4><div class="bt-months">${cells}</div></div>
        <div><h4>Earlier half against later half</h4><div class="tblw"><table class="tbl keep"><thead><tr><th></th><th class="r">Trades</th><th class="r">Won</th><th class="r">Net</th><th class="r">Average</th></tr></thead>
          <tbody><tr><td>Earlier half</td>${half(h1)}</tr><tr><td>Later half</td>${half(h2)}</tr></tbody></table></div>
          <p class="small muted">A rule worth a second look makes money in both halves, not just one.</p></div></div>
      <div class="row-head"><h4>Every trade</h4><span class="sp"></span>${T.length ? '<button class="link" id="bt-csv">Download CSV</button>' : ''}</div>
      ${T.length ? `<div class="tblw"><table class="tbl keep"><thead><tr><th>#</th><th>Side</th><th>In</th><th>Out</th><th class="r">${tf === 'd1' ? 'Days' : 'Bars'}</th><th class="r">Entry</th><th class="r">Exit</th><th>Why it closed</th><th class="r">Net</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="muted">The rule never fired on these candles. Loosen a condition or pick another stock.</p>'}</div>`;
  }
  let RES_CSV = '';

  async function doRun() {
    const box = $('#bt-res'); if (!box) return;
    box.innerHTML = '<div class="empty">Running…</div>';
    const k = await candlesFor(ST.sym, ST.tf);
    if (!k || k.c.length < 30) { box.innerHTML = `<div class="empty">Not enough ${ST.tf === 'd1' ? 'daily' : '15-minute'} candles for ${esc(ST.sym)}.</div>`; return; }
    const R = run(k, ST.rule);
    RES = { key: resKey(), html: results(k, R) };
    box.innerHTML = RES.html; bindRes();
  }
  function bindRes() {
    const b = $('#bt-csv'); if (b) b.onclick = () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([RES_CSV], { type: 'text/csv' })); a.download = `backtest-${ST.sym}-${ST.tf}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); };
  }

  window.btBind = function () {
    if (!$('.card.bt')) return;
    const re = () => { save(); paint(); };
    const num0 = v => v === '' ? '' : +v;
    $('#bt-sym').onchange = e => { ST.sym = e.target.value; re(); };
    $$('[data-bttf]', $('.card.bt')).forEach(b => b.onclick = () => { ST.tf = b.dataset.bttf; re(); });
    $$('[data-btside]').forEach(b => b.onclick = () => { ST.rule.side = b.dataset.btside; re(); });
    $$('[data-btmode]').forEach(b => b.onclick = () => { ST.rule[b.dataset.btmode] = b.dataset.v; re(); });
    $$('[data-btpreset]').forEach(b => b.onclick = () => { ST.rule = clone(PRESETS[b.dataset.btpreset]); re(); });
    $$('[data-btadd]').forEach(b => b.onclick = () => { (ST.rule[b.dataset.btadd] = ST.rule[b.dataset.btadd] || []).push(C('close', 'gt', 'sma50')); re(); });
    $$('.bt-cond').forEach(row => {
      const c = ST.rule[row.dataset.list][+row.dataset.i];
      $$('[data-f]', row).forEach(el => el.onchange = () => { const f = el.dataset.f; c[f] = f === 'n' || f === 'm' ? num0(el.value) : el.value; if (f === 'b') re(); else save(); });
      $('[data-del]', row).onclick = () => { ST.rule[row.dataset.list].splice(+row.dataset.i, 1); re(); };
    });
    const bindNum = (id, f) => { const el = $(id); if (el) el.onchange = () => { ST.rule[f] = num0(el.value); save(); }; };
    bindNum('#bt-stop', 'stop'); bindNum('#bt-target', 'target'); bindNum('#bt-max', 'maxBars');
    const bindChk = (id, f) => { const el = $(id); if (el) el.onchange = () => { ST.rule[f] = el.checked; save(); }; };
    bindChk('#bt-lock', 'lock'); bindChk('#bt-opp', 'opposite'); bindChk('#bt-day', 'dayEnd');
    $('#bt-run').onclick = doRun;
    bindRes();
  };

  window.BT = { run, build, test, PRESETS };            // for checks in the console
})();
