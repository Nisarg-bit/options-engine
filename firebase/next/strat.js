/* Nifty Desk · Strategies (Markets › Strategies, #markets/strategies).
   Every rule we score each evening on recorded option quotes (/strategies/summary, pipeline/strategies_nightly.py) and the
   daily stock rules from the Swing Lab's nightly run (/strategies/daily). Read-only. One of them, marked "Trading", also
   places the intraday paper trade (tracking/opening_range.py). */
(function () {
  const H = () => window.NDH;
  const esc = v => H().esc(v), fin = v => H().fin(v), rs = v => H().rs(v), srs = v => H().srs(v), cls = v => H().cls(v), day = v => H().day(v);
  const GROUPS = [['all', 'All'], ['day', 'Intraday'], ['sell', 'Option selling'], ['hold', 'Overnight'], ['swing', 'Swing stocks']];
  const STATE = { trading: ['Trading', 'live'], ready: ['Ready to review', 'live'], watching: ['Watching', ''], losing: ['Losing', 'warn'] };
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

  function row(r, s) {
    /* Firebase does not store empty values: last5 comes back as an object, or not at all, when a day had no trade */
    const [t, c] = STATE[r.state] || ['', ''], a = r.all || {}, n = r.new || {};
    const cell = (l, v, k = '') => `<div><span>${l}</span><b class="${k}">${v}</b></div>`;
    return `<details class="st card" data-st="${esc(r.id)}" ${open.has(r.id) ? 'open' : ''}><summary><span class="st-n"><b>${esc(r.name)}</b><small class="muted">${r.id === 'OR' ? 'Our own rule' : r.id[0] === 'W' ? 'Found online' : 'No. ' + esc(r.id)}</small></span>
      <span class="st-v ${cls(a.net)}">${srs(a.net)}</span><span class="pill ${c}">${t}</span></summary>
      <p><b>Gets in:</b> ${esc(r.enter)}</p><p><b>Gets out:</b> ${esc(r.exit)}</p>${curve(r, s)}
      <div class="kpis">${cell('Days traded', a.days)}${cell('Days won', fin(a.win) ? a.win + '%' : '—')}${cell('Biggest fall', rs(-a.dd))}${cell('Without its 3 best days', srs(a.best3), cls(a.best3))}
        ${cell('First 60% of days', srs(r.first), cls(r.first))}${cell('Last 40% of days', srs(r.second), cls(r.second))}${cell('Since it was added', n.days ? srs(n.net) : 'No trades yet', cls(n.net))}</div>
      <p class="small muted">Last five sessions: ${s.last5.map((d, i) => [d, r.last5?.[i]]).map(([d, v]) => `${esc(day(d))} ${v == null ? 'no trade' : srs(v)}`).join(' · ')}</p></details>`;
  }

  function swing(d, s) {
    const rule = id => (s.swing_rules || []).find(x => x.id === id);
    if (!d || !(d.table || []).length) return `<p class="muted">The stock results are published after the evening run.</p>`;
    const rows = d.table.filter(x => x.n).sort((a, b) => b.avg_pct - a.avg_pct);
    const p = v => fin(v) ? `<span class="${cls(v)}">${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)}%</span>` : '—';
    return `<div class="card"><p>These trade stock futures for days to weeks, so the result is the average per trade after charges. Stocks tested: every F&amp;O stock with enough history, entries from ${esc(day(d.first))} ${esc(d.first.slice(0, 4))} to ${esc(day(d.last))} ${esc(d.last.slice(0, 4))}.</p>
      <div class="tblw"><table class="tbl keep"><thead><tr><th>Strategy</th><th>Side</th><th class="r">Trades</th><th class="r">Average</th><th class="r">Earlier</th><th class="r">Later</th><th class="r">Won</th></tr></thead><tbody>${rows.map(x => `<tr><td title="${esc(rule(x.id)?.enter || '')}">${esc(x.name)}</td><td>${x.side === 'long' ? 'Buy' : 'Sell'}</td><td class="r">${x.n}</td><td class="r">${p(x.avg_pct)}</td><td class="r">${p(x.first_pct)}</td><td class="r">${p(x.second_pct)}</td><td class="r">${x.win}%</td></tr>`).join('')}</tbody></table></div>
      <details><summary>What each rule does</summary><ul class="rn-list">${(s.swing_rules || []).map(x => `<li><b>${esc(x.name)}</b>: ${esc(x.enter)}</li>`).join('')}</ul></details></div>`;
  }

  window.stratView = async function () {
    const { crumbs, labNode } = H(), head = crumbs([['Markets', '#markets'], ['Strategies', '']]);
    const [s, d] = await Promise.all([labNode('strategies/summary'), labNode('strategies/daily')]);
    if (!s) return head + `<div class="empty">The strategy scores have not been published yet. They are rebuilt every evening after the close.</div>`;
    const R = s.rules, up = R.filter(r => r.all.net > 0).length, or = R.find(r => r.state === 'trading'), live = H().D?.book?.intraday_rule;
    const list = R.filter(r => view === 'all' || r.group === view);
    return head + `<div class="hero slim"><p class="eyebrow">Scored every evening · last session ${esc(day(s.last_day))}</p><h1>Strategies</h1>
      <p class="muted">${R.length + (s.swing_rules || []).filter(x => !R.some(r => r.id === x.id)).length} strategies, each run on real recorded prices after charges. Only one places the intraday paper trade. The rest are watched until they earn it.</p></div>
      ${or ? `<div class="card"><div class="row-head"><h3>Trading now: ${esc(or.name)}</h3><span class="sp"></span><span class="pill live">Paper</span></div><p>${esc(or.enter)} ${esc(or.exit)}</p>
        <p>It made ${srs(or.all.net)} per lot over ${s.sessions} sessions, but only ${srs(or.all.best3)} without its three best days. Expect more losing days than winning ones.</p>${live ? `<p class="small muted">Today: ${esc(live.text)}</p>` : ''}</div>` : ''}
      <div class="row-head"><div class="seg" role="group" aria-label="Kind of strategy">${GROUPS.map(([k, l]) => `<button data-stg="${k}" aria-pressed="${view === k}">${l}</button>`).join('')}</div></div>
      ${view === 'swing' ? '' : `<p class="muted">Profit or loss for one NIFTY lot (${s.lot}) over ${s.sessions} sessions from ${esc(day(s.first_day))}. ${up} of ${R.length} option rules are ahead. Open one to see its rules and its record.</p>
      <div class="st-list">${list.map(r => row(r, s)).join('')}</div>`}
      ${view === 'all' || view === 'swing' ? `<h2 class="sec">Swing strategies on stocks</h2>${swing(d, s)}` : ''}
      ${view === 'all' ? `<h2 class="sec">Left out, and why</h2><div class="card"><ul class="rn-list">${(s.left_out || []).map(x => `<li><b>${esc(x.name)}</b>: ${esc(x.why)}</li>`).join('')}</ul></div>` : ''}
      <div class="note"><b>Read this honestly.</b> With this many strategies on the same days, the best one can look good by luck alone, and none here is proven. A strategy is worth reviewing only after ${s.needed} new sessions in profit since it was added on ${esc(day(s.live_from))}. Option sellers are scored without a cap on losses. Paper research only, not advice.</div>`;
  };

  window.stratBind = function () {
    const { $$, paint } = H();
    $$('[data-stg]').forEach(b => b.onclick = () => { view = b.dataset.stg; paint(); });
    $$('details[data-st]').forEach(x => x.ontoggle = () => { if (x.open) open.add(x.dataset.st); else open.delete(x.dataset.st); });
  };
})();
