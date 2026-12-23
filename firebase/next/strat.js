/* Nifty Desk · Strategies (Markets › Strategies, #markets/strategies).
   Every rule we score each evening on recorded option quotes (/strategies/summary, pipeline/strategies_nightly.py) and the
   daily stock rules from the Swing Lab's nightly run (/strategies/daily). Read-only. One of them, marked "Trading", also
   places the intraday paper trade (tracking/opening_range.py). */
(function () {
  const H = () => window.NDH;
  const esc = v => H().esc(v), fin = v => H().fin(v), rs = v => H().rs(v), srs = v => H().srs(v), cls = v => H().cls(v), day = v => H().day(v);
  const GROUPS = [['all', 'All'], ['day', 'Intraday'], ['sell', 'Option selling'], ['hold', 'Overnight'], ['swing', 'Swing stocks']];
  const STATE = { trading: ['Trading', 'live'], ready: ['Ready to review', 'live'], watching: ['Watching', ''], losing: ['Losing', 'warn'] };
  const NAMES = {"OR": "Opening-range breakout", "6.3": "Buying at the biggest open interest", "6.6": "Momentum option buying", "W3": "First 5-minute breakout", "5.5": "5 EMA reversal, first hour", "2.2": "Supertrend + pivots", "3.6": "Donchian pullback", "5.1": "SAR + RSI + Heikin Ashi", "7.7": "Two-legged pullback", "2.6": "Double RSI", "3.2": "Smart Money order blocks", "1.3": "MACD + Fibonacci", "2.5": "Pivot pullback", "3.1": "Dow Theory breaks", "7.1": "9/21 EMA + range break", "2.7": "CPR trend or range day", "5.3": "RSI + VWAP scalp", "2.4": "RSI + volume oscillator", "1.2": "Williams %R pullback", "1.1": "Bollinger gap-to-band", "5.2": "RSI divergence + Bollinger", "5.4": "1-minute consolidation", "1.6": "Bollinger squeeze breakout", "3.4": "Fractals + 50 SMA", "2.3": "VWAP band reversal", "7.3": "Pin bar in a range", "2.1": "200 MA + Fibonacci", "W1": "Straddle, stop moved to cost", "W2": "Expiry-day stacking straddle", "6.11": "3:00 PM decay selling", "6.9": "Theta decay straddle", "6.8": "Combined-stop strangle", "6.12": "Momentum selling", "6.5": "Straddle below its VWAP", "6.4": "Supertrend option selling", "6.2": "Multi-time option selling", "6.10": "Overnight call buying", "6.7": "Expiry decay strangle", "6.13": "Swing straddle buying", "6.1": "VIX-based weekly calendar", "sw-4.4": "M and W on RSI", "sw-7.4": "Retest of a breakout", "sw-1.6": "Bollinger squeeze (daily)", "sw-1.7": "Ichimoku cloud", "sw-4.1": "Pivots, positional", "sw-4.3": "Relative strength", "sw-4.2": "Supertrend + RSI 60/40", "sw-7.2": "Rally, base, breakout", "sw-1.5": "Gap zones", "sw-1.4": "Triangle breakout", "sw-7.6": "Volatility contraction"};
  let view = 'all';
  const open = new Set();

  function curve(r, s) {
    const c = [0, ...r.curve], W = 600, HT = 150, P = 8, lo = Math.min(...c), hi = Math.max(...c), X = i => P + i / (c.length - 1) * (W - 2 * P), Y = v => HT - 22 - (v - lo) / ((hi - lo) || 1) * (HT - 40);
    const path = c.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`).join('');
    const cut = c.length - 1 - s.new_sessions;                                  // everything right of this is new since the rules were added
    return `<svg class="st-svg" viewBox="0 0 ${W} ${HT}" role="img" aria-label="Running total per lot, from ${rs(lo)} at the lowest to ${rs(hi)} at the highest, now ${rs(c[c.length - 1])}">
      <line x1="${P}" x2="${W - P}" y1="${Y(0)}" y2="${Y(0)}" class="st-zero"/>${s.new_sessions ? `<rect x="${X(cut).toFixed(1)}" y="8" width="${(X(c.length - 1) - X(cut)).toFixed(1)}" height="${HT - 30}" class="st-new"/>` : ''}
      <path d="${path}" class="st-line"/><text x="${P}" y="${HT - 5}" class="v-lbl">${esc(day(s.first_day))}</text><text x="${W - P}" y="${HT - 5}" text-anchor="end" class="v-lbl">${esc(day(s.last_day))}</text></svg>`;
  }

  /* ---------- what a strategy does: the pattern with a sketch, its indicators, and the steps in and out (strat-info.js) ---------- */
  const INFO = () => window.STRAT_INFO || { IND: {}, COMMON: {}, RULES: {}, SWING: {} };
  const OWN_RULES = ['OR', '6.3', '6.6', 'W3'];                                  // these say everything themselves

  function sketch(x, what, note) {
    const k = x.sk, W = 360, HT = 190, L = 12, Rr = 104, T = 24, B = 22, n = k.p.length, X = i => L + i / (n - 1) * (W - L - Rr), all = [...k.p, ...k.l.flatMap(([, v]) => v)].filter(v => v != null), lo = Math.min(...all), hi = Math.max(...all), Y = v => HT - B - (v - lo) / (hi - lo) * (HT - T - B - 22);
    const line = a => { let d = '', on = false; a.forEach((v, i) => { if (v == null) { on = false; return; } d += `${on ? 'L' : 'M'}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`; on = true; }); return d; };
    const labs = k.l.map(([t, v]) => { const a = Array.isArray(v) ? v : k.p.map(() => v), e = a.reduce((m, z, i) => z == null ? m : i, 0); return { t, a, flat: !Array.isArray(v), x: e < n - 1 ? X(e) + 6 : W - Rr + 8, y: Y(a[e]) }; }).sort((a, b) => a.y - b.y);
    labs.forEach((o, i) => { o.ty = Math.max(o.y + 4, i && Math.abs(labs[i - 1].x - o.x) < 60 ? labs[i - 1].ty + 14 : 0); });
    const mark = (i, t, c) => { const x0 = X(i), y0 = Y(k.p[i]), up = y0 > T + 26; return `<circle cx="${x0.toFixed(1)}" cy="${y0.toFixed(1)}" r="5" class="${c}"/><text x="${x0.toFixed(1)}" y="${(up ? y0 - 10 : y0 + 19).toFixed(1)}" text-anchor="${i < 1 ? 'start' : i === n - 1 ? 'end' : 'middle'}" class="sk-m">${t}</text>`; };
    return `<figure class="sk"><svg viewBox="0 0 ${W} ${HT}" role="img" aria-label="Sketch of the pattern. ${esc(x.sees)}"><text x="${L}" y="13" class="v-lbl">${esc(k.y || what)}</text>
      ${labs.map((o, i) => `<path d="${line(o.a)}" class="sk-l sk-l${i % 2} ${o.flat ? 'flat' : ''}"/><text x="${o.x.toFixed(1)}" y="${o.ty.toFixed(1)}" class="v-lbl">${esc(o.t)}</text>`).join('')}
      <path d="${line(k.p)}" class="sk-p"/>${mark(k.i, 'In', 'sk-in')}${mark(k.o, 'Out', 'sk-out')}</svg><figcaption class="small muted">A sketch of the idea, not real prices.${note ? ' ' + esc(note) : ''}</figcaption></figure>`;
  }

  function explain(x, what, common, note) {
    if (!x) return '';
    const steps = a => `<ol>${a.map(t => `<li>${esc(t)}</li>`).join('')}</ol>`;
    return `<div class="st-top"><div><h4>What it looks for</h4><p>${esc(x.sees)}</p><h4>Indicators it uses</h4><ul class="st-ind">${x.ind.map(([k, v]) => { const d = INFO().IND[k] || [k, '']; return `<li><b>${esc(d[0])}</b> <span class="st-set">${esc(v)}</span><br><span class="muted">${esc(d[1])}</span></li>`; }).join('')}</ul>
      <p class="small muted">Reads: ${esc(x.tf)}.</p></div>${x.sk ? sketch(x, what, note) : ''}</div>
      <div class="st-two"><div><h4>How it gets in</h4>${steps(x.enter)}</div><div><h4>How it gets out</h4>${steps(x.exit)}</div></div>
      <p><b>Suits:</b> ${esc(x.good)} <b>Struggles with:</b> ${esc(x.bad)}</p>${common ? `<p class="small muted">${esc(common)}</p>` : ''}`;
  }

  function row(r, s) {
    /* Firebase does not store empty values: last5 comes back as an object, or not at all, when a day had no trade */
    const [t, c] = STATE[r.state] || ['', ''], a = r.all || {}, n = r.new || {};
    const cell = (l, v, k = '') => `<div><span>${l}</span><b class="${k}">${v}</b></div>`;
    return `<details class="st card" data-st="${esc(r.id)}" ${open.has(r.id) ? 'open' : ''}><summary><span class="st-n"><b>${esc(r.name)}</b><small class="muted">${r.id === 'OR' ? 'Our own rule' : r.id[0] === 'W' ? 'Found online' : 'No. ' + esc(r.id)}</small></span>
      <span class="st-v ${cls(a.net)}">${srs(a.net)}</span><span class="pill ${c}">${t}</span></summary>
      ${explain(INFO().RULES[r.id], 'NIFTY', r.group === 'day' && !OWN_RULES.includes(r.id) ? INFO().COMMON.index : '', r.group === 'sell' || r.id === '6.7' ? 'A falling price is a profit for the seller.' : '') || `<p><b>Gets in:</b> ${esc(r.enter)}</p><p><b>Gets out:</b> ${esc(r.exit)}</p>`}
      <h4>How it has done</h4>${curve(r, s)}
      <div class="kpis">${cell('Days traded', a.days)}${cell('Days won', fin(a.win) ? a.win + '%' : '—')}${cell('Biggest fall', rs(-a.dd))}${cell('Without its 3 best days', srs(a.best3), cls(a.best3))}
        ${cell('First 60% of days', srs(r.first), cls(r.first))}${cell('Last 40% of days', srs(r.second), cls(r.second))}${cell('Since it was added', n.days ? srs(n.net) : 'No trades yet', cls(n.net))}</div>
      <p class="small muted">Last five sessions: ${s.last5.map((d, i) => [d, r.last5?.[i]]).map(([d, v]) => `${esc(day(d))} ${v == null ? 'no trade' : srs(v)}`).join(' · ')}</p></details>`;
  }

  function swing(d, s) {
    if (!d || !(d.table || []).length) return `<p class="muted">The stock results are published after the evening run.</p>`;
    const p = v => fin(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)}%</span>` : '—';
    const by = (s.swing_rules || []).map(x => ({ ...x, res: d.table.filter(t => t.id === x.id && t.n) })).filter(x => x.res.length).sort((a, b) => Math.max(...b.res.map(t => t.avg_pct)) - Math.max(...a.res.map(t => t.avg_pct)));
    const side = t => t.side === 'long' ? 'Buying' : 'Selling';
    return `<p class="muted">These trade stock futures for days to weeks, so the result is the average per trade after charges. They cover every F&amp;O stock with enough history, with entries from ${esc(day(d.first))} ${esc(d.first.slice(0, 4))} to ${esc(day(d.last))} ${esc(d.last.slice(0, 4))}.</p>
      <div class="st-list">${by.map(x => `<details class="st card" data-st="sw-${esc(x.id)}" ${open.has('sw-' + x.id) ? 'open' : ''}><summary><span class="st-n"><b>${esc(x.name)}</b><small class="muted">No. ${esc(x.id)}</small></span><span class="st-v st-s">${x.res.map(t => `<span>${side(t)} ${p(t.avg_pct)}</span>`).join('')}</span></summary>
        ${explain(INFO().SWING[x.id], 'Share price', INFO().COMMON.stock) || `<p>${esc(x.enter)}</p>`}
        <h4>How it has done</h4><div class="tblw"><table class="tbl keep"><thead><tr><th>Side</th><th class="r">Trades</th><th class="r">Average</th><th class="r">Earlier</th><th class="r">Later</th><th class="r">Won</th><th class="r">Days held</th></tr></thead><tbody>${x.res.map(t => `<tr><td>${side(t)}</td><td class="r">${t.n}</td><td class="r">${p(t.avg_pct)}</td><td class="r">${p(t.first_pct)}</td><td class="r">${p(t.second_pct)}</td><td class="r">${fin(t.win) ? t.win + '%' : '—'}</td><td class="r">${fin(t.days) ? Math.round(t.days) : '—'}</td></tr>`).join('')}</tbody></table></div></details>`).join('')}</div>`;
  }

  window.stratView = async function () {
    const { crumbs, labNode } = H(), head = '';
    const [s, d] = await Promise.all([labNode('strategies/summary'), labNode('strategies/daily')]);
    if (!s) return head + `<div class="empty">The strategy scores have not been published yet. They are rebuilt every evening after the close.</div>`;
    const R = s.rules, up = R.filter(r => r.all.net > 0).length, or = R.find(r => r.state === 'trading'), live = H().D?.book?.intraday_rule;
    const list = R.filter(r => view === 'all' || r.group === view);
    return head + `<div class="hero slim"><p class="eyebrow">Scored every evening · last session ${esc(day(s.last_day))}</p><h1>Strategies</h1>
      <p class="muted">${R.length + (s.swing_rules || []).filter(x => !R.some(r => r.id === x.id)).length} strategies, each run on real recorded prices after charges. Only one places the intraday paper trade. The rest are watched until they earn it.</p></div>
      ${or ? `<div class="card"><div class="row-head"><h3>Trading now: ${esc(or.name)}</h3><span class="sp"></span><span class="pill live">Paper</span></div><p>${esc(or.enter)} ${esc(or.exit)}</p>
        <p>It made ${srs(or.all.net)} per lot over ${s.sessions} sessions, but only ${srs(or.all.best3)} without its three best days. Expect more losing days than winning ones.</p>${live ? `<p class="small muted">Today: ${esc(live.text)}</p>` : ''}</div>` : ''}
      <div class="row-head"><div class="seg" role="group" aria-label="Kind of strategy">${GROUPS.map(([k, l]) => `<button data-stg="${k}" aria-pressed="${view === k}">${l}</button>`).join('')}</div></div>
      ${view === 'swing' ? '' : `<p class="muted">Profit or loss for one NIFTY lot (${s.lot}) over ${s.sessions} sessions from ${esc(day(s.first_day))}. ${up} of ${R.length} option rules are ahead. Open one to see the pattern it trades, its indicators, and how it gets in and out.</p>
      <div class="st-list">${list.map(r => row(r, s)).join('')}</div>`}
      ${view === 'all' || view === 'swing' ? `<h2 class="sec">Swing strategies on stocks</h2>${swing(d, s)}` : ''}
      ${view === 'all' ? `<h2 class="sec">Left out, and why</h2><div class="card"><ul class="rn-list">${(s.left_out || []).map(x => `<li><b>${esc(x.name)}</b>: ${esc(x.why)}</li>`).join('')}</ul></div>` : ''}
      <div class="note"><b>Read this honestly.</b> With this many strategies on the same days, the best one can look good by luck alone, and none here is proven. A strategy is worth reviewing only after ${s.needed} new sessions in profit since it was added on ${esc(day(s.live_from))}. Option sellers are scored without a cap on losses. Paper research only, not advice.</div>`;
  };

  /* for the site search: every strategy, and a way to land on one */
  let land = null;
  window.stratList = () => [...Object.entries(INFO().RULES).map(([id, x]) => ({ id, name: NAMES[id] || id, sees: x.sees })), ...Object.entries(INFO().SWING).map(([id, x]) => ({ id: 'sw-' + id, name: NAMES['sw-' + id] || id, sees: x.sees }))];
  window.stratOpen = id => { view = 'all'; open.add(id); land = id; };
  window.stratBind = function () {
    const { $$, paint } = H();
    if (land) { const x = $$('details[data-st]').find(y => y.dataset.st === land); if (x) { land = null; setTimeout(() => { x.scrollIntoView({ block: 'start' }); scrollBy(0, -130); }, 60); } }
    $$('[data-stg]').forEach(b => b.onclick = () => { view = b.dataset.stg; paint(); });
    $$('details[data-st]').forEach(x => x.ontoggle = () => { if (x.open) open.add(x.dataset.st); else open.delete(x.dataset.st); });
  };
})();
