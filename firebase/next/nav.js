/* Nifty Desk · navigation: grouped menus, the row of sibling pages, search and favourites.
   MAP is the whole site. Adding a page here puts it in the menu, the sibling row, the phone menu and search at once.
     [title, address, one line about it, extra search words, other addresses that belong to the page]  */
(function () {
  const H = () => window.NDH, esc = v => H().esc(v), $ = (s, r) => H().$(s, r), $$ = (s, r) => H().$$(s, r);
  const MAP = [
    { id: 'home', title: 'Home', icon: '⌂', href: '#today', pages: [['Today', '#today', 'Today’s calls, the day trade and your shortcuts.', 'home start']] },
    { id: 'market', title: 'Market', icon: '▦', pages: [
      ['Overview', '#markets', 'The mood of the market, with the main number from each page.', 'mood breadth vix dashboard'],
      ['Sectors', '#markets/sectors', 'Which sectors lead and lag, over a day, week or month.', 'heatmap', /^#markets\/sector\//],
      ['Index levels', '#markets/index', 'Call and put walls, max pain and the gamma flip.', 'positioning gex gamma max pain support resistance'],
      ['Build-up', '#markets/buildup', 'Where futures positions are being added or closed.', 'open interest oi long short positions'],
      ['Movers', '#markets/movers', 'Biggest gainers and losers, and 52-week highs and lows.', 'gainers losers 52 week high low'],
      ['Money flow', '#markets/flow', 'Foreign and domestic investors, and buying against selling.', 'fii dii institutions'],
      ['Order blocks', '#markets/blocks', 'Price zones where large orders may be waiting.', 'smart money zones'],
      ['Smart Money', 'ml/smart.html', 'Every F&O stock live, with replay of past days.', 'live tape structure liquidity replay'],
      ['Market weather', '#lab/today', 'What the market is doing and what is coming up.', 'events calendar news']] },
    { id: 'options', title: 'Options', icon: '◫', pages: [
      ['Option chain', '#lab/chain', 'Live prices for every strike.', 'strikes premium iv greeks'],
      ['Open interest', '#lab/oi', 'Where the big option positions sit, by strike.', 'oi pcr max pain'],
      ['Strategy builder', '#lab/builder', 'Build a position leg by leg and see its payoff.', 'payoff spread straddle condor'],
      ['Price a structure', '#lab/structure', 'What a spread or straddle costs through the day.', 'straddle strangle premium chart'],
      ['Today’s view', '#lab/opts', 'The view on each index and the trades that fit it.', 'direction odds'],
      ['Is selling worth it?', '#lab/opportunity', 'Whether option sellers are being paid enough today.', 'opportunity premium volatility'],
      ['Trade sizing', '#lab/trade', 'What to trade and how much.', 'the trade lots risk']] },
    { id: 'stocks', title: 'Stocks', icon: '≣', pages: [
      ['All F&O stocks', '#stocks', 'Find any of the 218 stocks, then open its chart and company note.', 'search finder list fundamentals research', /^#markets\/stock\//],
      ['Breakout odds', '#stocks/odds', 'The Time Machine: how often a breakout like today’s has worked.', 'time machine probability']] },
    { id: 'strategies', title: 'Strategies', icon: '◎', pages: [
      ['All strategies', '#markets/strategies', 'All 50, explained and scored every trading day.', 'ranking score rules'],
      ['Swing Lab', '#markets/swing', 'Swing rules on every stock, and the ones that fired last.', 'radar signals futures'],
      ['Backtest', '#markets/backtest', 'Build your own rule and test it on any stock.', 'test own rule builder']] },
    { id: 'bot', title: 'Paper trades', icon: '≡', pages: [
      ['Trades', '#trades', 'Every paper trade, in plain words.', 'positions open closed'],
      ['Track record', '#record', 'How the paper books have done after costs.', 'profit loss results performance'],
      ['Replay a day', '#replay', 'Watch the agents decide, step by step.', 'history', /^#replay\//],
      ['Index agents', '#agentdesk', 'NIFTY, BANKNIFTY and SENSEX, agent by agent.', 'index agent desk runs'],
      ['Stock agents', '#lab/sfut', 'The seven agents that trade stock futures.', 'stock futures scans'],
      ['Live map', '#lab/agentpilot', 'The agents as a live picture, with each call they make.', 'agent pilot constellation'],
      ['Research results', '#lab/proof', 'Every experiment and how it turned out.', 'results proof']] },
    { id: 'learn', title: 'Learn', icon: '?', pages: [
      ['How it works', '#learn', 'The words and the rules behind the desk.', 'glossary help'],
      ['Options basics', '#lab/learn', 'A guided introduction to options.', 'beginner course'],
      ['Data health', '#lab/health', 'Whether every data feed is fresh.', 'status feeds'],
      ['Market Pulse (old)', '#lab/pulse', 'The earlier market page, kept for reference.', 'previous'],
      ['All pages', '#lab', 'Everything on this site, in one list.', 'index sitemap lab']] },
  ];
  const DOCK = ['home', 'market', 'options', 'strategies'], KEY = 'nd-fav', START = ['#lab/chain', 'ml/smart.html', '#markets/strategies', '#stocks'];
  const ALL = MAP.flatMap(g => g.pages.map(p => ({ g, title: p[0], href: p[1], about: p[2], words: p[3] || '', also: p[4] })));
  const out = h => !h.startsWith('#');                                            // a page of its own, outside this one

  const favs = () => { try { const f = JSON.parse(localStorage.getItem(KEY)); if (Array.isArray(f)) return f.filter(h => ALL.some(p => p.href === h)); } catch (e) { } return START; };
  const setFavs = f => { try { localStorage.setItem(KEY, JSON.stringify(f)); } catch (e) { } };
  const here = () => { const h = location.hash || '#today'; return ALL.find(p => p.href === h) || ALL.find(p => p.also && p.also.test(h)) || ALL.find(p => p.href === '#today'); };

  /* ---------- header menus ---------- */
  let openId = null;
  function menu(id, focus) {
    openId = id; const box = $('#menu'), g = MAP.find(x => x.id === id);
    $$('.tabs button').forEach(b => b.setAttribute('aria-expanded', String(b.dataset.g === id)));
    if (!g) { box.hidden = true; return; }
    const cur = here();
    box.innerHTML = `<div class="mn"><ul>${g.pages.map(p => `<li><a href="${p[1]}" ${cur.href === p[1] ? 'aria-current="page"' : ''}><b>${esc(p[0])}</b><span>${esc(p[2])}</span></a></li>`).join('')}</ul></div>`;
    box.hidden = false; if (focus) $('a', box)?.focus();
  }
  function header() {
    $('.tabs').innerHTML = MAP.map(g => g.href ? `<a href="${g.href}" data-g="${g.id}">${g.title}</a>` : `<button data-g="${g.id}" aria-expanded="false" aria-controls="menu">${g.title}<i aria-hidden="true">▾</i></button>`).join('');
    $$('.tabs button').forEach(b => {
      b.onclick = () => menu(openId === b.dataset.g ? null : b.dataset.g);
      b.onkeydown = e => { if (e.key === 'ArrowDown') { e.preventDefault(); menu(b.dataset.g, true); } };
      b.onpointerenter = e => { if (e.pointerType === 'mouse' && openId && openId !== b.dataset.g) menu(b.dataset.g); };
    });
    $('.dock').innerHTML = DOCK.map(id => { const g = MAP.find(x => x.id === id); return `<a href="${g.href || g.pages[0][1]}" data-g="${id}"><span>${g.icon}</span>${g.title}</a>`; }).join('') + '<button id="more" aria-haspopup="dialog"><span>☰</span>All pages</button>';
    new ResizeObserver(() => document.documentElement.style.setProperty('--toph', $('.top').offsetHeight + 'px')).observe($('.top'));
    $('#more').onclick = () => sheet(); $('#find').onclick = () => search();
    document.addEventListener('click', e => { if (openId && !e.target.closest('.tabs') && !e.target.closest('#menu')) menu(null); if (e.target.closest('#menu a')) menu(null); });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && openId) { const b = $(`.tabs button[data-g="${openId}"]`); menu(null); b?.focus(); }
      const typing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement?.tagName || '');
      if ((e.key === '/' && !typing) || (e.key.toLowerCase() === 'k' && (e.ctrlKey || e.metaKey))) { e.preventDefault(); search(); }
    });
  }

  /* ---------- where you are: the group's pages in a row, and a star ---------- */
  function mark() {
    if (!$('.tabs')?.children.length) header();
    const cur = here(), f = favs(), on = f.includes(cur.href);
    $$('.tabs [data-g], .dock [data-g]').forEach(x => x.setAttribute('aria-current', x.dataset.g === cur.g.id ? 'page' : 'false'));
    const s = $('#subnav'); s.hidden = cur.g.pages.length < 2;
    if (!s.hidden && s.dataset.at !== location.hash + on) {
      s.dataset.at = location.hash + on;
      s.innerHTML = `<nav aria-label="${esc(cur.g.title)} pages">${cur.g.pages.map(p => `<a href="${p[1]}" ${p[1] === cur.href ? 'aria-current="page"' : ''}>${esc(p[0])}${out(p[1]) ? ' <small aria-hidden="true">↗</small>' : ''}</a>`).join('')}</nav>
        <button id="star" aria-pressed="${on}" title="${on ? 'Remove from your shortcuts' : 'Add to your shortcuts'}"><span aria-hidden="true">${on ? '★' : '☆'}</span><span class="st-t">${on ? 'Saved' : 'Save'}</span></button>`;
      $('#star').onclick = () => { setFavs(on ? f.filter(x => x !== cur.href) : [...f, cur.href]); mark(); };
      const a = $('[aria-current="page"]', s), n = $('nav', s); if (a) n.scrollLeft = a.offsetLeft - 40;
    }
    document.title = `${cur.title} · Nifty Desk`;
  }

  /* ---------- search: pages, stocks and strategies ---------- */
  function dialog(html, cls) {
    const d = $('#dlg'); d.className = cls; d.innerHTML = html; if (!d.open) d.showModal();
    d.onclick = e => { if (e.target === d || e.target.closest('a') || e.target.closest('[data-shut]')) d.close(); };
    return d;
  }
  function find(q) {
    const t = q.trim().toLowerCase(); if (!t) return [];
    const score = (name, rest) => { const n = name.toLowerCase(); return n === t ? 0 : n.startsWith(t) ? 1 : n.split(/[\s/&-]+/).some(w => w.startsWith(t)) ? 2 : n.includes(t) ? 3 : rest.toLowerCase().includes(t) ? 4 : 9; };
    const D = H().D || {}, R = [];
    ALL.forEach(p => R.push({ s: score(p.title, p.about + ' ' + p.words + ' ' + p.g.title), k: p.g.title, t: p.title, d: p.about, h: p.href }));
    (D.pulse?.stock_oi?.rows || []).forEach(r => R.push({ s: score(r.symbol, r.sector) + .1, k: 'Stock', t: r.symbol, d: r.sector, h: '#markets/stock/' + encodeURIComponent(r.symbol) }));
    (window.stratList ? window.stratList() : []).forEach(x => R.push({ s: score(x.name, x.sees) + .2, k: 'Strategy', t: x.name, d: x.sees, h: '#markets/strategies', open: x.id }));
    return R.filter(x => x.s < 9).sort((a, b) => a.s - b.s).slice(0, 12);
  }
  function search() {
    const d = dialog(`<form method="dialog"><input id="q" type="search" placeholder="Search pages, stocks and strategies" aria-label="Search pages, stocks and strategies" autocomplete="off"><button data-shut aria-label="Close search">Close</button></form><div id="hits" role="listbox" aria-label="Results"></div>`, 'find');
    const q = $('#q'), box = $('#hits'); let at = 0, hits = [];
    const go = x => { if (!x) return; d.close(); if (x.open && window.stratOpen) window.stratOpen(x.open); if (out(x.h)) location.href = x.h; else if (location.hash === x.h) H().paint(); else location.hash = x.h; };
    const draw = () => {
      box.innerHTML = hits.length ? hits.map((x, i) => `<div class="hit" role="option" data-i="${i}" aria-selected="${i === at}"><b>${esc(x.t)}</b><small>${esc(x.k)}</small><span>${esc(x.d)}</span></div>`).join('')
        : q.value.trim() ? '<p class="muted">Nothing matches. Try a stock symbol, or a word like “payoff”.</p>' : `<p class="muted">Try “RELIANCE”, “max pain” or “breakout”.</p>`;
      $$('.hit', box).forEach(b => b.onclick = e => { e.stopPropagation(); go(hits[+b.dataset.i]); });
    };
    q.oninput = () => { hits = find(q.value); at = 0; draw(); };
    d.onkeydown = e => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); at = Math.max(0, Math.min(hits.length - 1, at + (e.key === 'ArrowDown' ? 1 : -1))); draw(); $(`.hit[data-i="${at}"]`, box)?.scrollIntoView({ block: 'nearest' }); }
      if (e.key === 'Enter') { e.preventDefault(); go(hits[at]); }
    };
    draw(); q.focus();
  }
  const directory = () => MAP.filter(g => g.id !== 'home').map(g => `<section><h2 class="sec">${esc(g.title)}</h2><ul class="dir">${g.pages.map(p => `<li><a href="${p[1]}"><b>${esc(p[0])}</b><span>${esc(p[2])}</span></a></li>`).join('')}</ul></section>`).join('');
  function sheet() { dialog(`<header><b>All pages</b><button data-shut>Close</button></header><button class="btn" id="sheetfind">Search pages, stocks and strategies</button>${directory()}`, 'sheet'); $('#sheetfind').onclick = e => { e.stopPropagation(); $('#dlg').close(); search(); }; }

  window.NAV = {
    mark, directory, title: h => ALL.find(p => p.href === h)?.title,
    shortcuts() {
      const f = favs().map(h => ALL.find(p => p.href === h));
      return `<div class="row-head"><h2 class="sec">Your shortcuts</h2></div>${f.length ? `<div class="fav">${f.map(p => `<a class="card" href="${p.href}"><b>${esc(p.title)}</b><span class="muted">${esc(p.about)}</span></a>`).join('')}</div>` : '<p class="muted">Press “Save” on any page to keep it here.</p>'}`;
    },
  };
})();
