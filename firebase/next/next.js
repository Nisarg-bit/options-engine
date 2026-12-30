/* Nifty Desk Next: a simpler, separate version of the site. READ-ONLY.
   It reads the same public data the current site publishes (Firebase /live and
   /agentdesk) and never writes anything, starts nothing, or places an order.
   The current site (firebase/public) is not touched by this file. */
(function(){
'use strict';

/* ---------------------------------------------------------------- tiny helpers */
const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fin=v=>v!=null&&v!==''&&isFinite(v);
const rs=v=>fin(v)?(v<0?'−':'')+'₹'+Math.abs(Math.round(v)).toLocaleString('en-IN'):'—';
const srs=v=>fin(v)?(v>0?'+':'')+rs(v):'—';
const num=(v,d=0)=>fin(v)?Number(v).toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const pct=v=>fin(v)?Math.round(v*100)+'%':'—';
const MON=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const istNow=()=>new Date(Date.now()+(330+new Date().getTimezoneOffset())*60000);
const clock=()=>{const t=istNow();return `${String(t.getHours()).padStart(2,'0')}:${String(t.getMinutes()).padStart(2,'0')}`;};
const todayIso=()=>{const t=istNow();return `${t.getFullYear()}-${String(t.getMonth()+1).padStart(2,'0')}-${String(t.getDate()).padStart(2,'0')}`;};
const hhmm=s=>{const m=String(s||'').match(/T?(\d\d):(\d\d)/);return m?`${m[1]}:${m[2]}`:'';};
const day=s=>{const m=String(s||'').match(/^(\d{4})-(\d\d)-(\d\d)/);return m?`${+m[3]} ${MON[+m[2]-1]}`:'';};
const when=s=>s?`${day(s)}${hhmm(s)?', '+hhmm(s)+' IST':''}`:'—';
const cls=v=>!fin(v)||v===0?'':v>0?'up':'down';
const NAME={NIFTY:'NIFTY 50',BANKNIFTY:'BANK NIFTY',SENSEX:'SENSEX',STOCKS:'Stock futures'};

/* ---------------------------------------------------------------- data (GET only) */
const FALLBACK_DB='https://jds-wealth-management-default-rtdb.asia-southeast1.firebasedatabase.app'; // public, read-only
let DBP=null, D={}, LAST=0, ERR=null, RUNS={};
function dbUrl(){
  /* one lookup, shared by every request: the hosting's own config when deployed, else the public URL */
  if(!DBP) DBP=(async()=>{ try{ const r=await fetch('/__/firebase/init.json',{cache:'no-store'}); if(r.ok){ const j=await r.json(); if(j.databaseURL) return j.databaseURL; } }catch(e){} return FALLBACK_DB; })();
  return DBP;
}
async function getJ(path){ const r=await fetch(`${await dbUrl()}/${path}.json`,{cache:'no-store'}); if(!r.ok) throw new Error(`HTTP ${r.status} for ${path}`); return r.json(); }
async function load(){
  try{
    const [ticker,view,book,conf,desk,pulse]=await Promise.all(['live/ticker','live/options_view','live/paper_book','live/confirmation_forward','agentdesk/index','live/pulse'].map(p=>getJ(p).catch(()=>null)));
    D={ticker,view,book,conf,desk,pulse,tm:await loadTM()}; LAST=Date.now(); ERR=desk||view?null:'no data published';
  }catch(e){ ERR=e.message; }
}
/* Time Machine odds: the server's published copy when there is one, else the local demo file next to this page */
async function loadTM(){
  const live=await getJ('live/timemachine').catch(()=>null); if(live&&live.candidates) return live;
  try{ const r=await fetch('timemachine.json',{cache:'no-store'}); return r.ok?await r.json():null; }catch(e){ return null; }
}
const runKey=id=>String(id).replace(/[.$#[\]/]/g,'_');
async function run(id){ if(!id) return null; if(RUNS[id]&&Date.now()-RUNS[id].at<25000) return RUNS[id].d;
  try{ const d=await getJ(`agentdesk/runs/${encodeURIComponent(runKey(id))}`); RUNS[id]={d,at:Date.now()}; return d; }catch(e){ return RUNS[id]?.d||null; } }
const wf=id=>((D.desk?.workflows)||[]).find(w=>w.id===id);

/* ---------------------------------------------------------------- plain language */
const VIEW_WORD={up:'rise',down:'fall',sideways:'stay in a range',unclear:'go either way'};
function viewSentence(v){
  if(!v||!v.available) return 'The market view is not available yet.';
  const o=v.odds||{}, top=v.call==='unclear'?v.lean:v.call, score=Math.round((o[top]||0)*100);
  return `${NAME[v.underlying]||'The index'} looks more likely to ${VIEW_WORD[top]||top}${v.call==='unclear'?' (a weak lead)':''} — score ${score} of 100.`;
}
function volSentence(vol,vix){
  const s={low:'calm',normal:'normal',high:'nervous'}[vol?.state]||'unknown';
  const p={rich:'option prices are expensive',cheap:'option prices are cheap',fair:'option prices look fair'}[vol?.premium]||'';
  return `Volatility is ${s}${vix?` (India VIX ${num(vix,1)})`:''}${p?'; '+p:''}.`;
}
function tradeSentence(t,und){
  /* what the selected legs bet on, from the legs themselves (never inferred from the view alone) */
  const legs=t?.legs||[]; if(!legs.length) return t?.label?`${t.label}.`:'';
  const sc=legs.filter(l=>l.type==='CE'&&l.side==='SELL').map(l=>l.strike), lc=legs.filter(l=>l.type==='CE'&&l.side==='BUY').map(l=>l.strike);
  const sp=legs.filter(l=>l.type==='PE'&&l.side==='SELL').map(l=>l.strike), lp=legs.filter(l=>l.type==='PE'&&l.side==='BUY').map(l=>l.strike);
  const n=NAME[und]||und, k=x=>num(x);
  if(sc.length&&sp.length) return `Earns if ${n} stays between ${k(Math.max(...sp))} and ${k(Math.min(...sc))} until expiry; the loss is capped by the bought options.`;
  if(sc.length&&!sp.length) return `Earns if ${n} stays below ${k(Math.min(...sc))} until expiry; the loss is capped by the call bought at ${k(Math.max(...lc))}.`;
  if(sp.length&&!sc.length) return `Earns if ${n} stays above ${k(Math.max(...sp))} until expiry; the loss is capped by the put bought at ${k(Math.min(...lp))}.`;
  if(lc.length&&!lp.length) return `Earns if ${n} rises above ${k(Math.min(...lc))}; the most it can lose is what was paid.`;
  if(lp.length&&!lc.length) return `Earns if ${n} falls below ${k(Math.max(...lp))}; the most it can lose is what was paid.`;
  return `${t.label}: a defined-risk option position.`;
}
function legsShort(t){ return (t?.legs||[]).map(l=>`${l.side==='SELL'?'Sell':'Buy'} ${num(l.strike)} ${l.type==='CE'?'call':'put'}`).join(' · '); }
function exitWord(r){
  const s=String(r||'').toLowerCase();
  if(!s) return ''; if(s.startsWith('target')) return 'hit its profit target'; if(s.startsWith('stop')) return 'hit its stop-loss';
  if(s.includes('expiry')) return 'was held to expiry'; if(s.includes('15:15')||s.includes('deadline')||s.startsWith('time')) return 'was closed at the end of the day (15:15)';
  return r;
}
function stopSentence(reason){
  const r=String(reason||'');
  if(/to expiry < 1/.test(r)) return 'Every contract expires today, and the bot never opens a position in an expiring contract.';
  if(/no direction permitted|opening range .* still forming|no completed NIFTY 50 confirmation/.test(r)) return 'The market had no clear direction yet, so the bot stayed out.';
  if(/outside the (intraday|swing) entry window/.test(r)) return 'Outside the time window for new trades.';
  if(/stop beyond|hard limit/.test(r)) return 'The safe stop-loss would have been too far away, so the risk was too big.';
  if(/open-position limit/.test(r)) return 'Already holding the maximum number of positions.';
  if(/spread/.test(r)) return 'Prices were too thin to trade safely.';
  if(/money_flow|oi_read|verification|FAIL/.test(r)) return 'The shortlisted stocks did not show enough real buying or selling pressure.';
  if(/no sector qualified/.test(r)) return 'No sector was moving strongly enough.';
  if(/no stock in the qualifying sectors/.test(r)) return 'No stock passed the entry checks.';
  if(/not enough live data/.test(r)) return 'Not enough live data yet to form a view.';
  if(/sized within the risk limit/.test(r)) return 'No suitable trade fitted within the 1% risk limit.';
  if(/market data unavailable|chain too thin/.test(r)) return 'The option prices were not available or too thin.';
  if(/still hold an open trade|still open/.test(r)) return 'A previous trade in this book is still open.';
  return r||'No reason recorded.';
}
const AGENT_PLAIN={
  'scheduler':'Started the check','1-market-data':'Collected the market data','2-direction':'Judged the direction','3-volatility':'Judged volatility',
  '4-range':'Checked if the day is range-bound','5-view':'Formed a view','6-strategy-selection':'Picked suitable strategies','7-card-choice':'Chose one strategy and its size',
  '8-entry-intraday':'Opened the day-trade position','8-entry-hold':'Opened the hold position','9-position-monitor':'Watches the position every minute','10-paper-exit':'Closes the position',
  '1-market-regime':'Checked the market direction','2-sector-ranking':'Found the strongest sectors','3-stock-screening':'Shortlisted stocks','4-desk-verification':'Double-checked buying/selling pressure',
  '5-futures-entry':'Checked risk and opened the trade','paper_broker':'Filled the paper order','6-position-monitor':'Watches the position every minute','7-paper-exit':'Closes the position','notifier':'Sent a message'
};
function callSentence(c){
  const t=c.text||'';
  if(/Run requested|Scan requested/.test(t)) return 'Started a new check.';
  if(/Market regime (\w+): permitted (\w+)/.test(t)){ const m=t.match(/Market regime (\w+): permitted (\w+)/); return m[2]==='none'?`Market ${m[1].toLowerCase()}: no trades allowed now.`:`Market ${m[1].toLowerCase()}: only ${m[2]==='LONG'?'buy':'sell'} trades allowed.`; }
  if(/Market data ready/.test(t)) return 'Collected prices, option data and market breadth.';
  if(/Direction score (-?[\d.]+)/.test(t)){ const v=+t.match(/Direction score (-?[\d.]+)/)[1]; return v<=-0.25?'Momentum points down.':v>=0.25?'Momentum points up.':'No strong direction in the momentum.'; }
  if(/Volatility (\w+), premium (\w+)/.test(t)){ const m=t.match(/Volatility (\w+), premium (\w+)/); return `Market mood is ${({low:'calm',normal:'normal',high:'nervous'})[m[1]]||m[1]}; option prices look ${m[2]==='rich'?'expensive':m[2]}.`; }
  if(/Sideways score (-?[\d.]+)/.test(t)){ const v=+t.match(/Sideways score (-?[\d.]+)/)[1]; return v>=0.25?'The day looks range-bound.':'The day does not look range-bound.'; }
  if(/card\(s\) ranked for (\w+)/.test(t)) return `Found strategies that fit a ${t.match(/ranked for (\w+)/)[1]} view, sized to the 1% risk limit.`;
  if(/Paper order (BUY|SELL) (\d+) (.+)/.test(t)){ const m=t.match(/Paper order (BUY|SELL) (\d+) (.+)/); return `Placed a paper order to ${m[1].toLowerCase()} ${m[2]} units of ${m[3]}.`; }
  if(/Paper fill (OPEN|CLOSE) (BUY|SELL) (\d+) (.+) @ ([\d.]+)/.test(t)){ const m=t.match(/Paper fill (OPEN|CLOSE) (BUY|SELL) (\d+) (.+) @ ([\d.]+)/); return `${m[1]==='OPEN'?'Filled':'Closed'}: ${m[2].toLowerCase()} ${m[3]} units of ${m[4]} at ${m[5]}.`; }
  if(/Exit triggered: (.+)/.test(t)) return `Exit signal: the position ${exitWord(t.match(/Exit triggered: (.+)/)[1])}.`;
  if(/Sectors ranked: qualified (.+)/.test(t)) return `Strongest sectors: ${t.match(/qualified (.+)/)[1]}.`;
  if(/candidate\(s\) ranked: (.+)/.test(t)) return `Shortlisted: ${t.match(/ranked: (.+)/)[1]}.`;
  if(/View: (\w+)/.test(t)) return `View: market likely to ${VIEW_WORD[t.match(/View: (\w+)/)[1]]||'move'}.`;
  if(/Card chosen: (.+)/.test(t)) return `Chose a ${t.match(/Card chosen: (.+)/)[1]}.`;
  if(/opened (.+) x(\d+)/.test(t)){ const m=t.match(/(intraday|hold) book opened (.+) x(\d+)/); return m?`Opened a ${m[2]} (${m[3]} lots) in the ${m[1]==='hold'?'hold':'day-trade'} book.`:t; }
  if(/Position closed \(([^)]+)\)/.test(t)) return `Position ${exitWord(t.match(/Position closed \(([^)]+)\)/)[1])}.`;
  if(/Run stopped|no candidate could be entered|rejected:/.test(t)) return stopSentence(t);
  if(/Verification FAIL/.test(t)) return 'A stock failed the pressure check.';
  if(/verified/.test(t)) return 'A stock passed the pressure check.';
  return t.replace(/_/g,' ');
}

/* ---------------------------------------------------------------- visuals (inline SVG, no library)
   Gain/loss colours fail colour-blind separation on their own, so every chart also encodes
   the sign by position (above/below a zero line), a +/− label, and a hatch on losses. */
let VID=0;
const kRs=v=>{ if(!fin(v)) return '—'; const a=Math.abs(v), s=v<0?'−':v>0?'+':''; return s+'₹'+(a>=1e5?(a/1e5).toFixed(a>=1e6?0:1)+'L':a>=1e3?(a/1e3).toFixed(a>=1e4?0:1)+'k':Math.round(a)); };
const P=(x,y)=>`${x.toFixed(1)},${y.toFixed(1)}`;
function scale(d0,d1,r0,r1){ const k=(r1-r0)/((d1-d0)||1); return v=>r0+(v-d0)*k; }
function niceTicks(lo,hi,n=3){ const raw=(hi-lo)/n||1, p=Math.pow(10,Math.floor(Math.log10(raw))), m=raw/p, st=(m<1.5?1:m<3?2:m<7?5:10)*p;
  const out=[]; for(let v=Math.ceil(lo/st)*st; v<=hi+1e-9; v+=st) out.push(+v.toFixed(6)); return out; }
function hatch(id){ return `<pattern id="${id}" patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(45)"><rect width="6" height="6" class="v-down-soft"/><line x1="0" y1="0" x2="0" y2="6" class="v-hatch"/></pattern>`; }
/* hover: invisible columns carry data-tip and data-x; a crosshair line in the same svg follows them */
function cols(xs,tips,X0,H,top=0){ if(!xs.length) return ''; const w=xs.length>1?Math.abs(xs[1]-xs[0]):40;
  return xs.map((x,i)=>`<rect class="v-hit" x="${(x-w/2).toFixed(1)}" y="${top}" width="${w.toFixed(1)}" height="${H-top}" data-x="${x.toFixed(1)}" data-tip="${esc(tips[i])}"/>`).join(''); }

/* market odds as one bar: fall | range | rise (diverging: two poles, gray middle) */
function oddsBar(o,compact){
  if(!o) return ''; const seg=[['down','Fall'],['sideways','Range'],['up','Rise']].map(([k,l])=>({k,l,v:Math.max(0,+o[k]||0)}));
  const tot=seg.reduce((a,s)=>a+s.v,0)||1;
  return `<div class="odds${compact?' compact':''}" role="img" aria-label="${esc(seg.map(s=>`${s.l} ${pct(s.v/tot)}`).join(', '))}">
    <div class="odds-bar">${seg.filter(s=>s.v>0).map(s=>`<span class="o-${s.k}" style="flex:${(s.v/tot).toFixed(4)}" data-tip="${s.l}: ${pct(s.v/tot)}"></span>`).join('')}</div>
    <div class="odds-key">${seg.map(s=>`<span><i class="o-${s.k}"></i>${s.l} <b>${pct(s.v/tot)}</b></span>`).join('')}</div></div>`;
}

/* a trade's paper P&L minute by minute, against its target and stop */
function tradeChart(t){
  const h=(t?.mark_history||[]).filter(p=>Array.isArray(p)&&fin(p[1])); if(h.length<2) return '';
  const W=320,H=128,L=4,R=4,T=14,B=18, ys=h.map(p=>+p[1]);
  const lo=Math.min(0,...ys,fin(t.stop_rs)?t.stop_rs:0), hi=Math.max(0,...ys,fin(t.target_rs)?t.target_rs:0);
  const X=scale(0,h.length-1,L,W-R), Y=scale(lo,hi,H-B,T); const id='v'+(++VID);
  const xs=h.map((_,i)=>X(i)); const last=h[h.length-1];
  const ref=(v,c,lbl)=>fin(v)?`<line x1="${L}" x2="${W-R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="v-ref ${c}"/><text x="${W-R}" y="${(Y(v)-4).toFixed(1)}" text-anchor="end" class="v-lbl">${lbl} ${kRs(v)}</text>`:'';
  /* stop label sits above its line so it never meets the time labels underneath */
  return `<figure class="viz"><figcaption>How the trade went <span class="muted">· paper P&amp;L after costs</span></figcaption>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Paper P&L from ${srs(ys[0])} to ${srs(last[1])}, target ${srs(t.target_rs)}, stop ${srs(t.stop_rs)}">
    <defs><clipPath id="${id}u"><rect x="0" y="0" width="${W}" height="${Y(0).toFixed(1)}"/></clipPath><clipPath id="${id}d"><rect x="0" y="${Y(0).toFixed(1)}" width="${W}" height="${H}"/></clipPath>${hatch(id+'h')}</defs>
    ${(()=>{ const area=`M${P(xs[0],Y(0))} `+h.map((p,i)=>'L'+P(xs[i],Y(p[1]))).join(' ')+` L${P(xs[xs.length-1],Y(0))} Z`;
      return `<path d="${area}" class="v-up-soft" clip-path="url(#${id}u)"/><path d="${area}" fill="url(#${id}h)" clip-path="url(#${id}d)"/>`; })()}
    <line x1="${L}" x2="${W-R}" y1="${Y(0).toFixed(1)}" y2="${Y(0).toFixed(1)}" class="v-zero"/>
    ${ref(t.target_rs,'v-ref-up','Target')}${ref(t.stop_rs,'v-ref-down','Stop')}
    <path d="${h.map((p,i)=>(i?'L':'M')+P(xs[i],Y(p[1]))).join(' ')}" class="v-line"/>
    <circle cx="${xs[xs.length-1].toFixed(1)}" cy="${Y(last[1]).toFixed(1)}" r="4" class="v-end"/>
    <text x="${L}" y="${H-4}" class="v-lbl">${esc(hhmm(h[0][0]))}</text><text x="${W-R}" y="${H-4}" text-anchor="end" class="v-lbl">${esc(hhmm(last[0]))}</text>
    <line class="v-xh" x1="0" x2="0" y1="${T}" y2="${H-B}"/>
    ${cols(xs,h.map(p=>`${hhmm(p[0])} · ${srs(p[1])}`),0,H-B,T)}</svg></figure>`;
}

/* what the position pays at expiry, by index level (from the legs and their entry prices) */
function payoff(t,und){
  const legs=(t?.legs||[]).filter(l=>fin(l.strike)&&fin(l.entry_premium)); if(!legs.length) return '';
  const q=(+t.lot_size||0)*(+t.lots||0); if(!q) return '';
  const f=x=>legs.reduce((a,l)=>{ const intr=l.type==='CE'?Math.max(0,x-l.strike):Math.max(0,l.strike-x); return a+(l.side==='SELL'?-1:1)*(intr-l.entry_premium)*q; },0);
  const ks=[...new Set(legs.map(l=>+l.strike))].sort((a,b)=>a-b); const spot=D.ticker?.by?.[und]?.spot;
  const width=Math.max(ks[ks.length-1]-ks[0], ks[0]*0.004), pad=Math.max(width*1.2, ks[0]*0.006);
  let lo=ks[0]-pad, hi=ks[ks.length-1]+pad; if(fin(spot)&&spot>lo-pad&&spot<hi+pad){ lo=Math.min(lo,spot-width*.3); hi=Math.max(hi,spot+width*.3); }
  const xsD=[lo,...ks,hi], ysD=xsD.map(f), yl=Math.min(0,...ysD), yh=Math.max(0,...ysD);
  const W=320,H=120,L=4,R=4,T=16,B=18, X=scale(lo,hi,L,W-R), Y=scale(yl,yh,H-B,T), id='v'+(++VID);
  const be=[]; for(let i=1;i<xsD.length;i++){ const a=ysD[i-1], b=ysD[i]; if((a<0&&b>0)||(a>0&&b<0)) be.push(xsD[i-1]+(xsD[i]-xsD[i-1])*(-a/(b-a))); }
  const area=`M${P(X(lo),Y(0))} `+xsD.map((x,i)=>'L'+P(X(x),Y(ysD[i]))).join(' ')+` L${P(X(hi),Y(0))} Z`;
  const samp=Array.from({length:32},(_,i)=>lo+(hi-lo)*(i+.5)/32);
  return `<figure class="viz"><figcaption>What it pays at expiry <span class="muted">· by ${esc(NAME[und]||und)} level, before costs</span></figcaption>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Payoff at expiry: best ${srs(Math.max(...ysD))}, worst ${srs(Math.min(...ysD))}${be.length?', breakeven '+be.map(b=>num(b)).join(' and '):''}">
    <defs><clipPath id="${id}u"><rect x="0" y="0" width="${W}" height="${Y(0).toFixed(1)}"/></clipPath><clipPath id="${id}d"><rect x="0" y="${Y(0).toFixed(1)}" width="${W}" height="${H}"/></clipPath>${hatch(id+'h')}</defs>
    <path d="${area}" class="v-up-soft" clip-path="url(#${id}u)"/><path d="${area}" fill="url(#${id}h)" clip-path="url(#${id}d)"/>
    <line x1="${L}" x2="${W-R}" y1="${Y(0).toFixed(1)}" y2="${Y(0).toFixed(1)}" class="v-zero"/>
    <path d="${xsD.map((x,i)=>(i?'L':'M')+P(X(x),Y(ysD[i]))).join(' ')}" class="v-line ink"/>
    <text x="${L}" y="${(Y(yh)-4).toFixed(1)}" class="v-lbl">Best ${kRs(yh)}</text><text x="${W-R}" y="${(Y(yl)+12).toFixed(1)}" text-anchor="end" class="v-lbl">Worst ${kRs(yl)}</text>
    ${ks.map(k=>`<text x="${X(k).toFixed(1)}" y="${H-4}" text-anchor="middle" class="v-lbl">${num(k)}</text>`).join('')}
    ${be.map(b=>`<circle cx="${X(b).toFixed(1)}" cy="${Y(0).toFixed(1)}" r="3.5" class="v-be"/>`).join('')}
    ${fin(spot)&&spot>lo&&spot<hi?`<line x1="${X(spot).toFixed(1)}" x2="${X(spot).toFixed(1)}" y1="${T-6}" y2="${H-B}" class="v-now"/><text x="${X(spot).toFixed(1)}" y="${H-B-5}" text-anchor="${X(spot)>W*.7?'end':'start'}" dx="${X(spot)>W*.7?-4:4}" class="v-lbl strong">Now ${num(spot)}</text>`:''}
    <line class="v-xh" x1="0" x2="0" y1="${T}" y2="${H-B}"/>
    ${cols(samp.map(X),samp.map(x=>`At ${num(x)}: ${srs(f(x))}`),0,H-B,T)}</svg>
    ${be.length?`<p class="small muted">Breakeven ${be.map(b=>num(b)).join(' and ')} · dot = breakeven${fin(spot)?' · line = index now':''}</p>`:''}</figure>`;
}

/* where the latest session's stock-futures checks stopped (single-hue bars: magnitude only) */
const STAGE=[['1-market-regime','Market had no clear direction'],['2-sector-ranking','No sector strong enough'],['3-stock-screening','No stock passed screening'],
  ['4-desk-verification','Failed the buying/selling-pressure check'],['5-futures-entry','Passed checks, rejected at entry'],['_trade','Traded']];
function stageBars(runs){
  if(!runs.length) return ''; const c={}; for(const r of runs){ const k=r.has_trade?'_trade':(r.stopped_at||'_other'); c[k]=(c[k]||0)+1; }
  const rows=STAGE.filter(([k])=>c[k]).map(([k,l])=>({k,l,n:c[k]})); if(c._other) rows.push({k:'_other',l:'Other / in progress',n:c._other});
  const mx=Math.max(...rows.map(r=>r.n));
  return `<figure class="viz"><figcaption>Where the ${runs.length} checks stopped</figcaption><div class="bars">${rows.map(r=>`<div class="brow" data-tip="${esc(r.l)}: ${r.n} of ${runs.length}">
    <span class="bl">${esc(r.l)}</span><span class="bt"><i class="${r.k==='_trade'?'b-trade':''}" style="width:${Math.max(3,r.n/mx*100).toFixed(1)}%"></i></span><b>${r.n}</b></div>`).join('')}</div></figure>`;
}

/* cumulative paper result over time, from the book's equity curve */
function equityChart(curve,capital,label){
  const pts=(curve||[]).filter(p=>Array.isArray(p)&&fin(p[1])); if(pts.length<2) return '';
  const base=fin(capital)?+capital:+pts[0][1]; const ys=pts.map(p=>p[1]-base);
  const W=560,H=190,L=46,R=10,T=12,B=22, lo=Math.min(0,...ys), hi=Math.max(0,...ys), tk=niceTicks(lo,hi,3);
  const yl=Math.min(lo,tk[0]), yh=Math.max(hi,tk[tk.length-1]), X=scale(0,pts.length-1,L,W-R), Y=scale(yl,yh,H-B,T), id='v'+(++VID);
  const xs=pts.map((_,i)=>X(i)), area=`M${P(xs[0],Y(0))} `+ys.map((v,i)=>'L'+P(xs[i],Y(v))).join(' ')+` L${P(xs[xs.length-1],Y(0))} Z`;
  return `<figure class="viz"><figcaption>${esc(label)} <span class="muted">· cumulative result after costs</span></figcaption>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}: cumulative result ${srs(ys[ys.length-1])} over ${pts.length} points">
    <defs><clipPath id="${id}u"><rect x="0" y="0" width="${W}" height="${Y(0).toFixed(1)}"/></clipPath><clipPath id="${id}d"><rect x="0" y="${Y(0).toFixed(1)}" width="${W}" height="${H}"/></clipPath>${hatch(id+'h')}</defs>
    ${tk.map(v=>`<line x1="${L}" x2="${W-R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="${v===0?'v-zero':'v-grid'}"/><text x="${L-6}" y="${(Y(v)+4).toFixed(1)}" text-anchor="end" class="v-lbl">${kRs(v)}</text>`).join('')}
    <path d="${area}" class="v-up-soft" clip-path="url(#${id}u)"/><path d="${area}" fill="url(#${id}h)" clip-path="url(#${id}d)"/>
    <path d="${ys.map((v,i)=>(i?'L':'M')+P(xs[i],Y(v))).join(' ')}" class="v-line"/>
    <circle cx="${xs[xs.length-1].toFixed(1)}" cy="${Y(ys[ys.length-1]).toFixed(1)}" r="4" class="v-end"/>
    <text x="${(xs[xs.length-1]-6).toFixed(1)}" y="${(Y(ys[ys.length-1])-8).toFixed(1)}" text-anchor="end" class="v-lbl strong">${srs(ys[ys.length-1])}</text>
    <text x="${L}" y="${H-5}" class="v-lbl">${esc(day(pts[0][0]))}</text><text x="${W-R}" y="${H-5}" text-anchor="end" class="v-lbl">${esc(day(pts[pts.length-1][0]))}</text>
    <line class="v-xh" x1="0" x2="0" y1="${T}" y2="${H-B}"/>
    ${cols(xs,pts.map((p,i)=>`${day(p[0])} · ${srs(ys[i])} so far`),0,H-B,T)}</svg></figure>`;
}

/* each closed trade as a bar above (gain) or below (loss, hatched) zero */
function tradeBars(recent,label){
  const tr=(recent||[]).filter(t=>fin(t.pnl_rs)&&String(t.status).toLowerCase()!=='open').sort((a,b)=>String(a.closed||a.opened).localeCompare(String(b.closed||b.opened)));
  if(tr.length<2) return '';
  const W=560,H=170,L=46,R=10,T=12,B=22, ys=tr.map(t=>+t.pnl_rs), tk=niceTicks(Math.min(0,...ys),Math.max(0,...ys),3);
  const yl=Math.min(0,...ys,tk[0]), yh=Math.max(0,...ys,tk[tk.length-1]), Y=scale(yl,yh,H-B,T), id='v'+(++VID);
  const slot=(W-L-R)/tr.length, bw=Math.max(4,Math.min(28,slot-2)), y0=Y(0);
  const bar=(t,i)=>{ const x=L+slot*i+(slot-bw)/2, y=Y(t.pnl_rs), up=t.pnl_rs>=0, h=Math.max(1,Math.abs(y-y0)), r=Math.min(4,bw/2,h);
    /* 4px rounded end away from the baseline, square at the baseline */
    const d=up?`M${P(x,y0)} L${P(x,y+r)} Q${P(x,y)} ${P(x+r,y)} L${P(x+bw-r,y)} Q${P(x+bw,y)} ${P(x+bw,y+r)} L${P(x+bw,y0)} Z`
              :`M${P(x,y0)} L${P(x,y-r)} Q${P(x,y)} ${P(x+r,y)} L${P(x+bw-r,y)} Q${P(x+bw,y)} ${P(x+bw,y-r)} L${P(x+bw,y0)} Z`;
    return `<path d="${d}" ${up?'class="v-bar-up"':`fill="url(#${id}h)" class="v-bar-down"`} tabindex="0" data-tip="${esc(`${day(t.date||t.opened)} · ${NAME[t.underlying]||t.underlying||''} ${t.label||''} · ${srs(t.pnl_rs)}${t.exit_reason?' ('+exitWord(t.exit_reason)+')':''}`)}"/>`; };
  return `<figure class="viz"><figcaption>${esc(label)} <span class="muted">· each bar is one trade, after costs</span></figcaption>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}: ${tr.filter(t=>t.pnl_rs>=0).length} gains and ${tr.filter(t=>t.pnl_rs<0).length} losses">
    <defs>${hatch(id+'h')}</defs>
    ${tk.map(v=>`<line x1="${L}" x2="${W-R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="${v===0?'v-zero':'v-grid'}"/><text x="${L-6}" y="${(Y(v)+4).toFixed(1)}" text-anchor="end" class="v-lbl">${kRs(v)}</text>`).join('')}
    ${tr.map(bar).join('')}
    <text x="${L}" y="${H-5}" class="v-lbl">${esc(day(tr[0].date||tr[0].opened))}</text><text x="${W-R}" y="${H-5}" text-anchor="end" class="v-lbl">${esc(day(tr[tr.length-1].date||tr[tr.length-1].opened))}</text></svg>
    <p class="small muted">Solid bars above the line are gains; hatched bars below are losses.</p></figure>`;
}

/* one tooltip for every chart */
const TIP=document.createElement('div'); TIP.className='tip'; TIP.setAttribute('role','tooltip'); document.body.appendChild(TIP);
function showTip(el,ev){ TIP.textContent=el.dataset.tip; TIP.style.display='block';
  const r=el.getBoundingClientRect(), x=ev&&ev.clientX!=null?ev.clientX:r.left+r.width/2, y=ev&&ev.clientY!=null?ev.clientY:r.top;
  const tw=TIP.offsetWidth; TIP.style.left=Math.max(8,Math.min(innerWidth-tw-8,x-tw/2))+'px'; TIP.style.top=Math.max(8,y-TIP.offsetHeight-12)+'px';
  const svg=el.closest('svg'), xh=svg&&$('.v-xh',svg); if(xh&&el.dataset.x){ xh.setAttribute('x1',el.dataset.x); xh.setAttribute('x2',el.dataset.x); xh.style.opacity=1; } }
function hideTip(){ if(TIP.style.display==='none') return; TIP.style.display='none'; $$('.v-xh').forEach(x=>x.style.opacity=0); }
document.addEventListener('pointermove',e=>{ const el=e.target.closest&&e.target.closest('[data-tip]'); if(el) showTip(el,e); else hideTip(); });
document.documentElement.addEventListener('pointerleave',hideTip);
addEventListener('scroll',hideTip,{passive:true});
document.addEventListener('focusin',e=>{ const el=e.target.closest&&e.target.closest('[data-tip]'); if(el) showTip(el); });
document.addEventListener('focusout',hideTip);

/* ---------------------------------------------------------------- app state + routing */
const S={tab:'today', replay:null, more:{}}; let PAINTS=0;
/* The Index Agent Desk (desk.js, a copy of the live site's) reads this source object: public Firebase, GET only */
window.SRC={mode:'firebase', db:FALLBACK_DB, live:{}};
dbUrl().then(u=>{ window.SRC.db=u; });
let INTRA=null;
function deskOn(on){
  const d=document.getElementById('agentdesk'), was=d&&d.classList.contains('on'); if(d) d.classList.toggle('on',on);
  if(on&&!was&&window.AGENTDESK) window.AGENTDESK.refresh(true);   // the desk only fetches while it is visible
  $('#view').hidden=on;
  if(on&&!INTRA) INTRA=getJ('live/intraday').then(v=>{ window.SRC.live.intraday=v; }).catch(()=>{});  // the desk's underlying chart, current session only
}
/* Lab: every section of the current site. The Index Agent Desk is built in (desk.js); the rest run from an
   embedded copy of the current site (lab/), restyled to this theme by lab/lab-embed.css. */
const LAB=[
  ['Agents',[['agentdesk','Index Agent Desk','Every run agent by agent: checks, decisions, where it stopped and the paper trade.'],
    ['agentpilot','Agent Pilot','The agents as a live constellation, with each call they make.'],
    ['sfut','Stock Futures','The seven-agent stock-futures system: scans, verification, trades and market movers.']]],
  ['Options tools',[['opts','Options','Today\'s view per index and the strategy cards that fit it.'],['builder','Strategy builder','Build a position leg by leg and see its payoff.'],
    ['chain','Option chain','The live chain with prices for every strike.'],['oi','Open interest','Where the big option positions sit, by strike.'],['structure','Structure price','Price a spread or structure from the chain.']]],
  ['Research',[['pulse','Market Pulse','Mood, money flow, open-interest build-up and order blocks.'],['today','Market weather','What the market is doing and what is coming up.'],
    ['opportunity','Opportunity','Is selling options worth it today?'],['trade','The trade','What to trade and how much.'],['proof','Results','Track record and every research result.']]],
  ['More',[['learn','Learn the basics','A guided introduction to options.'],['health','Data health','Is every data feed fresh and complete?']]]];
const LABNAME=Object.fromEntries(LAB.flatMap(([,xs])=>xs.map(([id,t])=>[id,t])));
function labOn(id){
  const w=$('#labwrap'); w.hidden=!id; if(!id) return;
  $('#labtitle').textContent=window.NAV.title('#lab/'+id)||LABNAME[id]||id;
  let f=$('#labframe');
  if(!f){ f=document.createElement('iframe'); f.id='labframe'; f.title='Lab section'; f.src=`lab/index.html#${id}`; f.setAttribute('scrolling','no'); w.appendChild(f);
    setInterval(fitFrame,700); f.addEventListener('load',()=>{ fitFrame(); topOnce(); }); }
  else{ try{ f.contentWindow.location.hash=id; }catch(e){ f.src=`lab/index.html#${id}`; } }
  setTimeout(fitFrame,300); setTimeout(topOnce,900);
}
/* the embedded page can move focus while it loads, which scrolls this page; open each section at the top */
function topOnce(){ if(S.tab==='labframe') scrollTo(0,0); }
/* one scrollbar: the frame grows to the height of the section it shows (same origin, so it can be measured) */
function fitFrame(){
  const f=$('#labframe'); if(!f||$('#labwrap').hidden) return;
  try{ const d=f.contentDocument, m=d&&d.querySelector('main'); if(!m) return;
    const hdr=d.querySelector('body>header'), h=Math.min(40000,Math.ceil((hdr?hdr.offsetHeight:0)+m.scrollHeight+40));
    if(Math.abs(h-f.offsetHeight)>4) f.style.height=Math.max(420,h)+'px'; }catch(e){}
}
function route(){
  const raw=(location.hash||'#today').slice(1), t=raw.split('/')[0], sub=raw.split('/')[1];
  if(t==='agentdesk'){ S.tab='desk'; labOn(null); deskOn(true); markNav(); paintStatus(); scrollTo(0,0); return; }   // desk.js paints itself
  if(t==='lab'&&sub&&LABNAME[sub]&&sub!=='agentdesk'){ S.tab='labframe'; deskOn(false); $('#view').hidden=true; labOn(sub); markNav(); paintStatus(); scrollTo(0,0); return; }
  labOn(null); deskOn(false);
  S.tab=['today','markets','stocks','trades','record','learn','lab','replay'].includes(t)?t:'today'; scrollTo(0,0); paint();
}
function markNav(){ window.NAV.mark(); }
function markNavOld(){ $$('.tabs [data-tab], .dock [data-tab]').forEach(a=>a.setAttribute('aria-current',
  a.dataset.tab===S.tab||(S.tab==='replay'&&a.dataset.tab==='today')||((S.tab==='desk'||S.tab==='labframe')&&a.dataset.tab==='lab')?'page':'false')); }
addEventListener('hashchange',route);
$('#theme').onclick=()=>{ const t=document.documentElement.getAttribute('data-theme')==='dark'?'light':'dark'; document.documentElement.setAttribute('data-theme',t); try{localStorage.setItem('nd-theme',t);}catch(e){} if(S.tab==='markets') drawTree();
  const f=$('#labframe'); if(f&&f.contentWindow) f.contentWindow.postMessage({ndTheme:t},location.origin); };

function paintStatus(){
  const el=$('#status'); const m=D.desk?.market;
  const age=D.desk?.generated?Math.round((Date.now()-Date.parse(D.desk.generated))/60000):null;
  el.innerHTML=ERR?`<span class="dot off"></span>Offline · ${esc(ERR)}`:
    `<span class="dot ${m?.open?'on':''}"></span>${esc(m?.label||'—')} · ${age!=null&&age>5&&m?.open?`updated ${age} min ago`:'live'} · ${clock()} IST`;
}
async function paint(){
  if(S.tab==='desk'||S.tab==='labframe') return;
  markNav(); paintStatus();
  const v=$('#view');
  if(!D.desk&&!D.view){ v.innerHTML=`<div class="empty">${esc(ERR?`Could not load the data: ${ERR}.`:'Loading today…')}</div>`; return; }
  /* pages that fetch run details are async: a slower, older paint must never overwrite a newer page */
  const my=++PAINTS, tab=S.tab, at=location.hash; let html;
  const slow=v.dataset.at!==at&&setTimeout(()=>{ if(my===PAINTS) v.innerHTML='<div class="empty">Loading…</div>'; },350);   // never leave the last page under a new heading
  if(tab==='today') html=await today();
  else if(tab==='markets') html=await markets();
  else if(tab==='stocks') html=await stocksView();
  else if(tab==='trades') html=await trades();
  else if(tab==='record') html=record();
  else if(tab==='learn') html=learn();
  else if(tab==='lab') html=lab();
  else if(tab==='replay') html=await replayView();
  clearTimeout(slow);
  if(my!==PAINTS||tab!==S.tab) return;
  v.dataset.at=at; v.innerHTML=html; if(tab==='markets') drawTree();
  bind();
}

/* ---------------------------------------------------------------- TODAY */
function specialDay(){
  const out=[]; const t=D.ticker?.by||{};
  const exp=Object.entries(t).filter(([u,x])=>x&&x.dte===0).map(([u])=>NAME[u]||u);
  if(exp.length) out.push(`<b>Expiry day</b> for ${esc(exp.join(' and '))} options: today's option trades expire at the close, so the hold book behaves like a day trade.`);
  const sf=wf('sf-intraday'); const r0=sf?.runs?.[0];
  if(r0&&String(r0.started).startsWith(todayIso())&&/to expiry < 1/.test(r0.outcome_reason||'')) out.push('<b>Stock futures paused by expiry:</b> every stock-futures contract the bot tracks expires today, and it never opens an expiring contract. It resumes on the next session.');
  const m=D.desk?.market; if(m&&!m.open){ const det=/not a trading session/i.test(m.detail||'')?'Today is a market holiday':(m.detail||'');
    out.push(`<b>${esc(m.label)}.</b> ${esc(det)}. The cards show the most recent session.`); }
  return out.map(x=>`<div class="note">${x}</div>`).join('');
}
async function indexCard(und){
  const w=wf(`oa-${und}`); const sum=w?.runs?.[0]; const v=D.view?.indices?.[und]||null;
  const vix=D.ticker?.by?.[und]?.vix; const isToday=sum&&String(sum.started).startsWith(todayIso());
  let body, badge='', pnl='', why='';
  if(!sum){ body=`<p class="muted">The bot has not run for ${NAME[und]} yet. It looks for one trade per day from 09:30 IST.</p>`; }
  else{
    const d=await run(sum.run_id); const t=d?.trades?.find(x=>x.book==='intraday')||d?.trade;
    const vo=d?.nodes?.['5-view']?.output, vv=d?.nodes?.['3-volatility'];
    if(vo&&vo.odds) why=`<li>${esc(viewSentence({underlying:und,available:true,odds:vo.odds,call:vo.call,lean:vo.lean}))}${oddsBar(vo.odds,true)}</li>`+
      (vv?.reason?`<li>${esc(volSentence({state:(vv.reason.match(/Volatility (\w+)/)||[])[1],premium:(vv.reason.match(/premium (\w+)/)||[])[1]},vix))}</li>`:'');
    if(t){
      const open=String(t.status).toLowerCase()==='open'; const p=open?t.mark?.pnl_rs:t.net_pnl;
      badge=`<span class="pill ${open?'live':''}">${open?'Open':'Closed'}</span>`;
      pnl=`<div class="pnl ${cls(p)}">${srs(p)}<small>${open?`paper P&L, ${hhmm(t.mark?.at)||'latest'}`:`after costs · ${esc(exitWord(t.exit_reason))}`}</small></div>`;
      body=`<p class="big">${esc(t.label)} <span class="muted">× ${esc(t.lots)} lots</span></p>
        <p>${esc(tradeSentence(t,und))}</p><p class="legs">${esc(legsShort(t))}</p>${tradeChart(t)}${payoff(t,und)}`;
    } else { badge='<span class="pill warn">No trade</span>'; body=`<p class="big">No trade${isToday?' today':''}</p><p>${esc(stopSentence(sum.outcome_reason))}</p>`; }
  }
  if(!why&&v) why=`<li>${esc(viewSentence(Object.assign({underlying:und},v)))}${oddsBar(v.odds,true)}</li><li>${esc(volSentence(v.vol||{},vix))}</li>`;
  if(why) why+=`<li class="muted">Recorded by the agents when they decided${sum?' at '+esc(hhmm(sum.started)):''}.</li>`;
  return `<article class="card idx"><header><h3>${NAME[und]}</h3>${badge}<span class="sp"></span><small class="muted">${sum?when(sum.started):''}</small></header>
    ${pnl}${body}${why?`<details class="why" open><summary>Why</summary><ul>${why}</ul></details>`:''}
    ${sum?`<button class="link" data-replay="${esc(sum.run_id)}" data-wf="oa-${und}">See how the agents decided →</button>`:''}</article>`;
}
/* The intraday paper trade: one rule on NIFTY since 15 December (tracking/opening_range.py). */
function ruleCard(){
  const r=D.book?.intraday_rule, b=D.book?.books?.intraday; if(!r) return '';
  const t=[...(b?.open||[]),...(b?.recent||[])].find(x=>x.rule===r.key&&String(x.date)===todayIso()), o=t&&t.status==='open', p=t?(o?t.mark?.pnl_rs:t.pnl_rs):null, l=t?.legs?.[0];
  return `<article class="card"><header><h3>NIFTY day trade</h3><span class="pill ${t?'live':''}">${t?(o?'Open':'Closed'):r.state==='no_trade'?'No trade':'Waiting'}</span><span class="sp"></span><small class="muted">${esc(r.label)}</small></header>
    ${t?`<p>Bought ${t.lots} lot${t.lots>1?'s':''} of the ${num(l.strike)} ${l.kind==='CE'?'call':'put'} at ${num(l.entry,2)}, ${esc(when(t.opened))}. Signal: ${esc(t.why)}.</p><div class="kpis"><div><span>${o?'Right now, paper':'Result after costs'}</span><b class="${cls(p)}">${srs(p)}</b></div><div><span>Stop</span><b>${srs(t.stop_rs)}</b></div><div><span>Leaves by</span><b>15:00</b></div></div>`:`<p>${esc(r.text)}</p>`}
    <a class="link" href="#markets/strategies">See all the strategies →</a></article>`;
}
function stockCard(){
  const w=wf('sf-intraday'); const rs_=(w?.runs||[]).filter(r=>String(r.started).startsWith(todayIso()));
  const r0=(w?.runs||[])[0]; const trades=rs_.filter(r=>r.has_trade);
  const lastDay=r0?String(r0.started).slice(0,10):null, sess=(w?.runs||[]).filter(r=>String(r.started).startsWith(lastDay));
  return `<article class="card"><header><h3>Stock futures</h3><span class="pill ${trades.length?'live':'warn'}">${trades.length?trades.length+' trade'+(trades.length>1?'s':''):'No trade'}</span></header>
    <p>${rs_.length?`${rs_.length} checks today.`:`No checks yet today${lastDay?`; showing ${esc(day(lastDay))}`:''}.`} ${r0?esc(r0.has_trade?`Latest: ${r0.contract||'trade'} (${r0.outcome==='position_open'?'open':'closed'}).`:stopSentence(r0.outcome_reason)):''}</p>
    ${stageBars(sess)}${tmTodayLine()}
    ${r0?`<button class="link" data-replay="${esc(r0.run_id)}" data-wf="sf-intraday">See the latest check step by step →</button>`:''}</article>`;
}
function alertsFeed(){
  const items=[];
  for(const w of (D.desk?.workflows||[]).filter(x=>x.id.startsWith('oa-')||x.id==='sf-intraday')){
    for(const c of (w.calls||[])){
      if(!['trade','exit','stop'].includes(c.chip)) continue;
      if(c.chip==='trade'&&!/opened/.test(c.text)) continue;
      if(c.chip==='stop'&&!/Run stopped/.test(c.text)) continue;
      items.push({at:c.at, und:w.market, txt:callSentence(c), kind:c.chip});
    }
  }
  items.sort((a,b)=>String(b.at||'').localeCompare(String(a.at||'')));
  const seen=new Set(); const out=items.filter(i=>{const k=i.und+i.txt+String(i.at).slice(0,13); if(seen.has(k)) return false; seen.add(k); return true;}).slice(0,8);
  return `<article class="card"><header><h3>Alerts</h3><small class="muted">what a message on your phone would say</small></header>
    ${out.length?`<ul class="alerts">${out.map(i=>`<li class="a-${i.kind}"><b>${esc(NAME[i.und]||i.und)}</b> ${esc(i.txt)}<time>${esc(when(i.at))}</time></li>`).join('')}</ul>`:'<p class="muted">No alerts yet.</p>'}
    <p class="muted small">In this version alerts appear here; sending them to Telegram is a separate backend step.</p></article>`;
}
function recordMini(){
  const b=D.book?.books?.intraday, h=D.book?.books?.hold; const c=D.conf?.scenarios?.combined;
  return `<article class="card"><header><h3>Track record</h3><a class="link" href="#record">Details →</a></header>
    <div class="kpis">${b?`<div><span>Options · day trades</span><b class="${cls(b.realised_rs)}">${srs(b.realised_rs)}</b><small>${b.trades} trades · ${pct(b.win_rate)} won</small></div>`:''}
    ${h?`<div><span>Options · hold</span><b class="${cls(h.realised_rs)}">${srs(h.realised_rs)}</b><small>${h.trades} trades · ${pct(h.win_rate)} won</small></div>`:''}
    ${c?`<div><span>NIFTY breakout test</span><b class="${cls(c.net_rs)}">${srs(c.net_rs)}</b><small>${c.eligible_sessions} sessions, extra costs included</small></div>`:''}</div>
    ${b?spark(b.curve):''}</article>`;
}
function spark(curve){
  const pts=(curve||[]).map(p=>Array.isArray(p)?p[1]:(p.equity??p.pnl??p.value)).filter(fin); if(pts.length<2) return '';
  const lo=Math.min(...pts), hi=Math.max(...pts), W=300,H=60, X=i=>i/(pts.length-1)*W, Y=v=>H-4-(v-lo)/((hi-lo)||1)*(H-8);
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" role="img" aria-label="Equity curve of the day-trade book"><path d="${pts.map((v,i)=>`${i?'L':'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(' ')}"/></svg>`;
}
async function today(){
  const v=D.view?.indices?.NIFTY;
  const hero=v?viewSentence(Object.assign({underlying:'NIFTY'},v)):'Waiting for the market view.';
  const cards=await Promise.all(['NIFTY','BANKNIFTY','SENSEX'].map(indexCard)), week=await weekSection();
  return `<div class="hero"><p class="eyebrow">${esc(day(todayIso()+'T'))} · paper trading</p><h1>${esc(hero)}</h1>${v?.odds?oddsBar(v.odds):''}
    <p class="muted">${v?esc(volSentence(v.vol||{},D.ticker?.vix)):''} One trade per index per day, at most 1% of a ₹20 lakh paper account at risk.</p>
    <div class="actions"><a class="btn primary" href="#replay">▶ Replay a real day</a><a class="btn" href="#learn">How it works</a></div></div>
    ${window.NAV.shortcuts()}${specialDay()}${pulseStrip()}
    <h2 class="sec">Today's calls</h2>${ruleCard()}<div class="grid3">${cards.join('')}</div>${week}
    <div class="grid3 wide">${stockCard()}${alertsFeed()}${recordMini()}</div>`;
}

/* ---------------------------------------------------------------- MARKETS (from Market Pulse: /live/pulse, read-only) */
const fpc=v=>fin(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(2)+'%':'—';
const cr=v=>fin(v)?(v>0?'+':v<0?'−':'')+'₹'+Math.abs(Math.round(v)).toLocaleString('en-IN')+' cr':'—';
const MOODC=s=>s<40?'down':s<60?'mid':'up';
function pulseStrip(){
  const p=D.pulse; if(!p?.mood?.available) return '';
  const b=p.breadth, s=p.sectors;
  return `<a class="strip card" href="#markets">
    <span><small>Market mood</small><b class="${MOODC(p.mood.score)==='mid'?'':MOODC(p.mood.score)}">${p.mood.score} · ${esc(p.mood.label)}</b></span>
    ${b?.available?`<span><small>Stocks up / down</small><b><i class="up">${b.advancers}</i> / <i class="down">${b.decliners}</i></b></span>`:''}
    ${s?.available&&s.leaders?.[0]?`<span><small>Leading sector</small><b>${esc(s.leaders[0].sector)} <i class="${cls(s.leaders[0].chg_pct)}">${fpc(s.leaders[0].chg_pct)}</i></b></span>`:''}
    ${s?.available&&s.laggards?.[0]?`<span><small>Lagging sector</small><b>${esc(s.laggards[0].sector)} <i class="${cls(s.laggards[0].chg_pct)}">${fpc(s.laggards[0].chg_pct)}</i></b></span>`:''}
    <span class="go">Markets →</span></a>`;
}
function gauge(m){
  const s=Math.max(0,Math.min(100,+m.score||0)), cx=110, cy=104, r=84, pt=v=>[cx+r*Math.cos(Math.PI*(1-v/100)), cy-r*Math.sin(Math.PI*(1-v/100))];
  const arc=(f,t,c)=>{ const [a,b]=pt(f),[x,y]=pt(t); return `<path d="M${a.toFixed(1)} ${b.toFixed(1)}A${r} ${r} 0 0 1 ${x.toFixed(1)} ${y.toFixed(1)}" class="${c}"/>`; };
  const a=Math.PI*(1-s/100), names={breadth:'Breadth',flow:'Money flow',trend:'NIFTY trend',volatility:'Volatility (VIX)',global:'US futures'};
  return `<svg viewBox="0 0 220 120" class="gauge" role="img" aria-label="Market mood ${s} of 100, ${esc(m.label)}">
    ${arc(0,39.3,'g-arc g-down')}${arc(40.7,59.3,'g-arc g-mid')}${arc(60.7,100,'g-arc g-up')}
    <line x1="${cx}" y1="${cy}" x2="${(cx+(r-20)*Math.cos(a)).toFixed(1)}" y2="${(cy-(r-20)*Math.sin(a)).toFixed(1)}" class="g-needle"/><circle cx="${cx}" cy="${cy}" r="5" class="g-hub"/>
    <text x="22" y="118" class="v-lbl">Fearful</text><text x="198" y="118" text-anchor="end" class="v-lbl">Confident</text></svg>
    <div class="gauge-num"><b>${s}</b><span>${esc(m.label)}</span></div>
    <div class="parts">${(m.parts||[]).map(x=>{ const w=Math.min(50,Math.abs(x.value)*50); return `<div class="part" data-tip="${esc(names[x.name]||x.name)}: ${x.value>0?'+':''}${x.value} on a −1 to +1 scale · weight ${Math.round(x.weight*100)}%">
      <span>${esc(names[x.name]||x.name)}</span><span class="dv"><i class="${x.value<0?'neg':'pos'}" style="${x.value<0?'right':'left'}:50%;width:${w}%"></i></span><b class="${cls(x.value)}">${x.value>0?'+':''}${(+x.value).toFixed(2)}</b></div>`; }).join('')}</div>`;
}
function rangeBar(lo,hi,at,lab){ if(!fin(lo)||!fin(hi)||hi<=lo||!fin(at)) return ''; const p=Math.max(0,Math.min(100,(at-lo)/(hi-lo)*100));
  return `<div class="rng" data-tip="${esc(lab)}"><span class="trk"></span><span class="fil" style="width:${p.toFixed(1)}%"></span><span class="dot" style="left:${p.toFixed(1)}%"></span></div>`; }
function glance(p){
  const b=p.breadth, v=p.vix, ix=p.indices||{};
  const idx=(k)=>{ const i=ix[k]; if(!i) return ''; const r=i.range;
    return `<article class="card"><header><h3>${NAME[k]}</h3><span class="sp"></span><span class="pill ${i.chg_pct>=0?'':'warn'}">${fpc(i.chg_pct)}</span></header>
      <div class="big num">${num(i.last,2)}</div><p class="muted small"><span class="${cls(i.chg)}">${fin(i.chg)?(i.chg>0?'+':'')+num(i.chg,2):'—'}</span> today · previous close ${num(i.prev_close,2)}</p>
      ${r&&fin(r.lo)?`${rangeBar(r.lo-r.sigma_pts*.25,r.hi+r.sigma_pts*.25,i.last,`Expected range to ${i.expiry||'expiry'} from India VIX: ${num(r.lo)} – ${num(r.hi)}`)}
        <div class="ends"><span>${num(r.lo)}</span><span>expected range to ${esc(day(i.expiry)||'expiry')}</span><span>${num(r.hi)}</span></div>`:''}</article>`; };
  return `<div class="grid3">
    <article class="card"><header><h3>Market mood</h3><span class="sp"></span><small class="muted">0–100</small></header>${gauge(p.mood)}</article>
    ${b?.available?`<article class="card"><header><h3>Breadth</h3><span class="sp"></span><small class="muted">${b.stocks} F&amp;O stocks</small></header>
      <div class="kpis"><div><span>Up</span><b class="up">${b.advancers}</b></div><div><span>Down</span><b class="down">${b.decliners}</b></div><div><span>Flat</span><b>${b.unchanged}</b></div></div>
      <div class="split" role="img" aria-label="${b.advancers} up, ${b.unchanged} flat, ${b.decliners} down"><span class="o-up" style="flex:${b.advancers}" data-tip="Up: ${b.advancers}"></span><span class="o-sideways" style="flex:${b.unchanged}" data-tip="Flat: ${b.unchanged}"></span><span class="o-down" style="flex:${b.decliners}" data-tip="Down: ${b.decliners}"></span></div>
      <p class="muted small">${fin(b.above_vwap_pct)?`${b.above_vwap_pct}% are trading above their average price for the day (VWAP).`:''}</p></article>`:''}
    ${v&&fin(v.last)?`<article class="card"><header><h3>India VIX</h3><span class="sp"></span>${fin(v.percentile)?`<span class="pill ${v.percentile>70?'warn':''}">higher than ${v.percentile}% of the year</span>`:''}</header>
      <div class="big num">${num(v.last,2)}</div><p class="muted small">The market expects NIFTY to move about ±${num(v.day_move_pct,2)}% on a normal day.</p>
      ${rangeBar(v.low_1y,v.high_1y,v.last,`1-year range ${num(v.low_1y,2)} – ${num(v.high_1y,2)}`)}<div class="ends"><span>${num(v.low_1y,1)}</span><span>1-year range</span><span>${num(v.high_1y,1)}</span></div></article>`:''}
    </div><div class="grid3 wide">${['NIFTY','BANKNIFTY','SENSEX'].map(idx).join('')}</div>`;
}
/* sectors today: diverging horizontal bars, gains to the right, losses (hatched) to the left, sorted best to worst.
   Replaced the turnover treemap on 25 Nov 2026; drawTree() below stays but finds no #tree and does nothing. */
/* Phase 2.2: the same bars for Today / Week (5 sessions) / Month (21 sessions), with NIFTY's move over the
   same window as a dashed line. Week and month: the MEDIAN of the sector's stocks (/live/pulse sectors.ret_1w,
   ret_1m, from the daily history); today: the turnover-weighted average it always was. */
const SECPER={'1d':['Today','today','turnover-weighted average of its stocks'],'1w':['Week','over the last 5 sessions','median of its stocks'],
  '1m':['Month','over the last 21 sessions','median of its stocks']};
const secVal=(x,p)=>p==='1d'?x.chg_pct:x['ret_'+p];
function sectorBars(s){
  if(!s?.available) return `<article class="card"><p class="muted">Sector moves appear once stock data is collected.</p></article>`;
  const hasPer=(s.sectors||[]).some(x=>fin(x.ret_1w)), per=hasPer&&SECPER[S.more.secPer]?S.more.secPer:'1d', [lab,span,how]=SECPER[per];
  const all=(s.sectors||[]).filter(x=>fin(secVal(x,per))).sort((a,b)=>secVal(b,per)-secVal(a,per)), nifty=s.nifty?.[per];
  const mx=Math.max(.5,...all.map(x=>Math.abs(secVal(x,per))),fin(nifty)?Math.abs(nifty):0);
  const up=all.filter(x=>secVal(x,per)>0).length, dn=all.filter(x=>secVal(x,per)<0).length, ahead=fin(nifty)?all.filter(x=>secVal(x,per)>nifty).length:null;
  const nw=fin(nifty)?(Math.abs(nifty)/mx*100).toFixed(1):null;
  const tip=x=>[`${x.sector}: today ${fpc(x.chg_pct)}`,fin(x.ret_1w)?`week ${fpc(x.ret_1w)}`:'',fin(x.ret_1m)?`month ${fpc(x.ret_1m)}`:'',
    fin(x['rel_'+per])?`${x['rel_'+per]>=0?'ahead of':'behind'} NIFTY by ${Math.abs(x['rel_'+per]).toFixed(2)} pts ${span}`:'',`${x.n} stocks`].filter(Boolean).join(' · ');
  return `<article class="card"><header><h3>Sectors · ${esc(lab)}</h3><span class="sp"></span>
      ${hasPer?`<div class="seg" role="group" aria-label="Period">${Object.entries(SECPER).map(([k,[l]])=>`<button data-secper="${k}" aria-pressed="${per===k}">${l}</button>`).join('')}</div>`:''}</header>
    <p class="muted small"><b class="up">${up} up</b> · <b class="down">${dn} down</b> ${esc(span)}${ahead!=null?` · <b>${ahead}</b> of ${all.length} ahead of NIFTY`:''}. Each bar is the ${esc(how)}${fin(nifty)?`; the dashed line is <b>NIFTY ${fpc(nifty)}</b>`:''}. Click or tap a sector to see its stock futures.</p>
    <div class="dvs" role="list">${all.map(x=>{ const v=secVal(x,per), w=(Math.abs(v)/mx*100).toFixed(1), pos=v>=0, r=x['rel_'+per];
      const mark=nw==null?'':nifty>=0?['',`<em class="nmark" style="left:${nw}%"></em>`]:[`<em class="nmark" style="right:${nw}%"></em>`,''];
      return `<div class="dvr" role="listitem link" tabindex="0" data-sector="${esc(x.sector)}" data-tip="${esc(tip(x))}">
        <span class="nm">${esc(x.sector)}<small>${fin(r)?`${r>=0?'+':'−'}${Math.abs(r).toFixed(1)} vs N`:x.n}</small></span>
        <span class="neg">${mark[0]||''}${pos?'':`<i style="width:${w}%"></i><b class="down">${fpc(v)}</b>`}</span>
        <span class="pos">${mark[1]||''}${pos?`<i style="width:${w}%"></i><b class="up">${fpc(v)}</b>`:''}</span></div>`; }).join('')}</div>
    <p class="muted small">Leading: ${all.slice(0,2).map(x=>`<b>${esc(x.sector)}</b> ${fpc(secVal(x,per))}`).join(', ')} · Lagging: ${all.slice(-2).reverse().map(x=>`<b>${esc(x.sector)}</b> ${fpc(secVal(x,per))}`).join(', ')}${per!=='1d'?' · prices adjusted for splits and bonuses':''}</p></article>`;
}
function hex2(c){ c=String(c).trim(); return [1,3,5].map(i=>parseInt(c.slice(i,i+2),16)); }
function mixc(a,b,t){ const A=hex2(a),B=hex2(b); return `rgb(${A.map((v,i)=>Math.round(v+(B[i]-v)*t)).join(',')})`; }
function tokens(){ const cs=getComputedStyle(document.documentElement); return {up:cs.getPropertyValue('--c-up'),down:cs.getPropertyValue('--c-down'),mid:cs.getPropertyValue('--c-heat-mid')}; }
function squarify(items,W,H){
  const tot=items.reduce((a,x)=>a+x.v,0)||1, sc=W*H/tot, out=[]; let rest=items.map(x=>({...x,a:x.v*sc})), box={x:0,y:0,w:W,h:H};
  const worst=(row,len)=>{ const s=row.reduce((a,x)=>a+x.a,0), mx=Math.max(...row.map(x=>x.a)), mn=Math.min(...row.map(x=>x.a)); return Math.max(len*len*mx/(s*s), s*s/(len*len*mn)); };
  while(rest.length){ const len=Math.min(box.w,box.h); let row=[rest[0]], i=1;
    while(i<rest.length&&worst([...row,rest[i]],len)<=worst(row,len)){ row.push(rest[i]); i++; }
    rest=rest.slice(i); const s2=row.reduce((a,x)=>a+x.a,0);
    if(box.w>=box.h){ const w=s2/box.h; let y=box.y; row.forEach(x=>{ const h=x.a/w; out.push({...x,x:box.x,y,w,h}); y+=h; }); box={x:box.x+w,y:box.y,w:box.w-w,h:box.h}; }
    else{ const h=s2/box.w; let x0=box.x; row.forEach(x=>{ const w=x.a/h; out.push({...x,x:x0,y:box.y,w,h}); x0+=w; }); box={x:box.x,y:box.y+h,w:box.w,h:box.h-h}; } }
  return out;
}
function drawTree(){
  const el=$('#tree'), s=D.pulse?.sectors; if(!el||!s?.available) return;
  const W=el.clientWidth||900, H=W<600?Math.round(W*1.25):Math.round(Math.min(460,W*.46)); el.style.height=H+'px';
  const items=(s.sectors||[]).filter(x=>x.turnover_cr>0).map(x=>({...x,v:x.turnover_cr})).sort((a,b)=>b.v-a.v), T=tokens();
  el.innerHTML=squarify(items,W,H).map(r=>{ const t=Math.min(1,Math.abs(r.chg_pct||0)/3), bg=r.chg_pct>=0?mixc(T.mid,T.up,t):mixc(T.mid,T.down,t);
    const top=(r.stocks||[]).slice(0,5).map(x=>`${x.symbol} ${fpc(x.chg_pct)}`).join(' · ');
    return `<div class="tile${t>.5?' strong':''}${r.chg_pct<0?' neg':''}" role="link" data-sector="${esc(r.sector)}" style="left:${r.x.toFixed(1)}px;top:${r.y.toFixed(1)}px;width:${Math.max(0,r.w-2).toFixed(1)}px;height:${Math.max(0,r.h-2).toFixed(1)}px;background:${bg}" tabindex="0"
      data-tip="${esc(`${r.sector} ${fpc(r.chg_pct)} · ${r.n} stocks · turnover ₹${num(r.turnover_cr)} cr${top?' · '+top:''} · click to open`)}">${r.w>64&&r.h>36?`<b>${esc(r.sector)}</b><small>${fpc(r.chg_pct)}</small>`:r.w>40&&r.h>22?`<small>${esc(r.sector.slice(0,6))}</small>`:''}</div>`; }).join('');
  el.querySelectorAll('.tile[data-sector]').forEach(t=>{ const go=()=>{ location.hash='#markets/sector/'+encodeURIComponent(t.dataset.sector); };
    t.onclick=go; t.onkeydown=e=>{ if(e.key==='Enter'||e.key===' '){ e.preventDefault(); go(); } }; });
}
let RZ=null, WASSMALL=innerWidth<700; addEventListener('resize',()=>{ clearTimeout(RZ); RZ=setTimeout(()=>{ if(S.tab!=='markets') return; drawTree();
  const sm=innerWidth<700; if(sm!==WASSMALL&&/^#markets(\/stock\/|$)/.test(location.hash)){ const y=scrollY; paint().then(()=>scrollTo(0,y)); } WASSMALL=sm; },150); });
/* 52-week rows: where the price sits between the year's low and high */
function row52(r,mode){
  const p=Math.max(0,Math.min(100,(r.last-r.lo52)/((r.hi52-r.lo52)||1)*100)), d=mode==='hi'?r.from_high_pct:r.from_low_pct;
  return `<div class="r52" tabindex="0" role="link" data-stock="${esc(r.symbol)}" data-tip="${esc(`${r.symbol} ${num(r.last,2)} · 52-week low ${num(r.lo52,2)}, high ${num(r.hi52,2)} · today ${fpc(r.price_chg_pct)}`)}">
    <span class="nm"><b>${esc(r.symbol)}</b><small class="muted">${esc(r.sector||'')}</small></span>
    <span class="rng"><span class="trk"></span><span class="fil ${mode}" style="width:${p.toFixed(1)}%"></span><span class="dot" style="left:${p.toFixed(1)}%"></span></span>
    <span class="vv">${mode==='hi'?(Math.abs(d)<0.05?'at the high':`${Math.abs(d).toFixed(1)}% below`):(Math.abs(d)<0.05?'at the low':`${Math.abs(d).toFixed(1)}% above`)}</span></div>`;
}
function card52(rows,mode){
  const key=mode==='hi'?'from_high_pct':'from_low_pct', all=rows.filter(r=>fin(r[key])&&fin(r.hi52)&&fin(r.lo52)&&(mode==='hi'?r[key]>=-5:r[key]<=5))
    .sort((a,b)=>mode==='hi'?b[key]-a[key]:a[key]-b[key]), lim=S.more['52'+mode]?all.length:10;
  return `<article class="card"><header><h3>${mode==='hi'?'Near the 52-week high':'Near the 52-week low'}</h3><span class="pill ${mode==='hi'?'':'warn'}">${all.length}</span></header>
    <p class="muted small">Within 5% of the ${mode==='hi'?'high':'low'}. The bar runs from the year's low (left) to its high (right); the dot is today's price.</p>
    ${all.length?`<div class="list52">${all.slice(0,lim).map(r=>row52(r,mode)).join('')}</div>`:'<p class="muted">None right now.</p>'}
    ${all.length>10?`<button class="link" data-more="52${mode}">${lim>10?'Show fewer':`View all ${all.length}`}</button>`:''}</article>`;
}
function movers(rows,k,dir,title,note){
  const all=rows.filter(r=>fin(r[k])&&(dir>0?r[k]>0:r[k]<0)).sort((a,b)=>dir>0?b[k]-a[k]:a[k]-b[k]), id='mv'+k+dir, lim=S.more[id]?all.length:8;
  const mx=Math.max(0.01,...all.slice(0,lim).map(r=>Math.abs(r[k])));
  return `<article class="card"><header><h3>${title}</h3><span class="pill ${dir>0?'':'warn'}">${all.length}</span></header><p class="muted small">${note}</p>
    ${all.length?`<div class="hb">${all.slice(0,lim).map(r=>`<div class="hbr" role="link" tabindex="0" data-stock="${esc(r.symbol)}" data-tip="${esc(`${r.symbol} (${r.sector||''}) ${fpc(r[k])} · last ${num(r.last,2)}`)}"><span>${esc(r.symbol)}</span><span class="t"><i class="${dir>0?'pos':'neg'}" style="width:${(Math.abs(r[k])/mx*100).toFixed(1)}%"></i></span><b class="${cls(r[k])}">${fpc(r[k])}</b></div>`).join('')}</div>`:'<p class="muted">None right now.</p>'}
    ${all.length>8?`<button class="link" data-more="${id}">${lim>8?'Show fewer':`View all ${all.length}`}</button>`:''}</article>`;
}
const READ={'long buildup':['Buyers adding','Price up, open interest up','up'],'short covering':['Sellers exiting','Price up, open interest down','up2'],
  'short buildup':['Sellers adding','Price down, open interest up','down'],'long unwinding':['Buyers exiting','Price down, open interest down','down2'],'neutral':['Little change','','mid']};
function positions(o,rows){
  if(!o?.available) return '';
  const c=o.counts||{}, tot=Object.values(c).reduce((a,b)=>a+b,0)||1, keys=['long buildup','short covering','neutral','long unwinding','short buildup'];
  const topAll=r=>rows.filter(x=>x.read===r&&fin(x.oi_chg_pct)).sort((a,b)=>Math.abs(b.oi_chg_pct)-Math.abs(a.oi_chg_pct)), top=r=>topAll(r).slice(0,S.more['pos'+r]?undefined:5);
  return `<article class="card"><header><h3>Who is building positions</h3><span class="sp"></span><small class="muted">stock futures, ${tot} stocks</small></header>
    <p class="muted small">Open interest is the number of futures contracts still open. Rising open interest with a price move means new money is behind it.</p>
    <div class="split tall" role="img" aria-label="${esc(keys.map(k=>`${READ[k][0]} ${c[k]||0}`).join(', '))}">${keys.filter(k=>c[k]).map(k=>`<span class="rd-${READ[k][2]}" style="flex:${c[k]}" data-tip="${esc(`${READ[k][0]}: ${c[k]} (${READ[k][1]||'small moves'})`)}"></span>`).join('')}</div>
    <div class="odds-key">${keys.map(k=>`<span><i class="rd-${READ[k][2]}"></i>${READ[k][0]} <b>${c[k]||0}</b></span>`).join('')}</div>
    <div class="grid2 tight">${['long buildup','short buildup'].map(k=>`<div><h4>${READ[k][0]} <small class="muted">· ${READ[k][1]}</small></h4><ul class="mini">${top(k).map(r=>`<li role="link" tabindex="0" data-stock="${esc(r.symbol)}"><b>${esc(r.symbol)}</b><span class="${cls(r.price_chg_pct)}">${fpc(r.price_chg_pct)}</span><small class="muted">OI ${fpc(r.oi_chg_pct)}</small></li>`).join('')||'<li class="muted">None</li>'}</ul>${topAll(k).length>5?`<button class="link" data-more="pos${k}">${S.more['pos'+k]?'Show fewer':`View all ${topAll(k).length}`}</button>`:''}</div>`).join('')}</div></article>`;
}
function flows(p){
  const x=p.fii_dii, f=p.flow; if(!x?.available&&!f?.available) return '';
  let chart=''; const h=x?.history||[];
  if(h.length>1){ const W=560,H=170,L=46,R=8,T=10,B=20, vs=h.flatMap(d=>[d.fii_net_cr||0,d.dii_net_cr||0]), tk=niceTicks(Math.min(0,...vs),Math.max(0,...vs),3);
    const yl=Math.min(0,...vs,tk[0]), yh=Math.max(0,...vs,tk[tk.length-1]), Y=scale(yl,yh,H-B,T), slot=(W-L-R)/h.length, bw=Math.max(3,Math.min(16,(slot-6)/2));
    const bar=(x0,v,c,lab,d)=>{ if(!fin(v)) return '';      /* a day NSE published without figures (3 Dec 2026) */
      const y=Y(v), y0=Y(0); return `<rect x="${x0.toFixed(1)}" y="${Math.min(y,y0).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1,Math.abs(y-y0)).toFixed(1)}" rx="2" class="${c}" tabindex="0" data-tip="${esc(`${day(d)} · ${lab} net ${cr(v)}`)}"/>`; };
    chart=`<figure class="viz"><figcaption>Institutional cash flows <span class="muted">· net buying (+) or selling (−) per day, ₹ crore</span></figcaption>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="FII and DII net cash flows, last ${h.length} days">
      ${tk.map(v=>`<line x1="${L}" x2="${W-R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="${v===0?'v-zero':'v-grid'}"/><text x="${L-6}" y="${(Y(v)+4).toFixed(1)}" text-anchor="end" class="v-lbl">${kRs(v)}</text>`).join('')}
      ${h.map((d,i)=>{ const x0=L+slot*i+(slot-2*bw-2)/2; return bar(x0,d.fii_net_cr,'s-fii','FII/FPI',d.date)+bar(x0+bw+2,d.dii_net_cr,'s-dii','DII',d.date); }).join('')}
      <text x="${L}" y="${H-4}" class="v-lbl">${esc(day(h[0].date))}</text><text x="${W-R}" y="${H-4}" text-anchor="end" class="v-lbl">${esc(day(h[h.length-1].date))}</text></svg>
      <div class="odds-key"><span><i class="s-fii"></i>FII / FPI (foreign) <b>${cr(x.cash?.fii?.net_cr)}</b></span><span><i class="s-dii"></i>DII (domestic) <b>${cr(x.cash?.dii?.net_cr)}</b></span><span class="muted">latest day, ${esc(day(x.date))}</span></div></figure>`; }
  const t=f?.available?(f.inflow_cr+f.outflow_cr)||1:0;
  return `<div class="grid2">
    ${x?.available?`<article class="card"><header><h3>Big investors</h3><span class="sp"></span><small class="muted">NSE, after 18:00 IST</small></header>
      <div class="kpis"><div><span>Foreign, last 5 days</span><b class="${cls(x.fii_5d_cr)}">${cr(x.fii_5d_cr)}</b></div><div><span>Domestic, last 5 days</span><b class="${cls(x.dii_5d_cr)}">${cr(x.dii_5d_cr)}</b></div>
      ${x.fii_fo&&fin(x.fii_fo.fut_long_pct)?`<div><span>Foreign index futures</span><b>${Math.round(x.fii_fo.fut_long_pct)}% long</b><small>net ${num(x.fii_fo.fut_net)} contracts${fin(x.fii_fo.fut_net_chg)?` (${x.fii_fo.fut_net_chg>0?'+':''}${num(x.fii_fo.fut_net_chg)} vs last day)`:''}</small></div>`:''}</div><div class="kpis">${x.cash?.fii?`<div><span>Foreign, latest day</span><b class="${cls(x.cash.fii.net_cr)}">${cr(x.cash.fii.net_cr)}</b><small>buy ₹${num(x.cash.fii.buy_cr)} · sell ₹${num(x.cash.fii.sell_cr)} cr</small></div>`:''}${x.cash?.dii?`<div><span>Domestic, latest day</span><b class="${cls(x.cash.dii.net_cr)}">${cr(x.cash.dii.net_cr)}</b><small>buy ₹${num(x.cash.dii.buy_cr)} · sell ₹${num(x.cash.dii.sell_cr)} cr</small></div>`:''}${x.fii_fo&&fin(x.fii_fo.calls_net)?`<div><span>Foreign index options, net</span><b><span class="${cls(x.fii_fo.calls_net)}">calls ${num(x.fii_fo.calls_net)}</span></b><small class="${cls(x.fii_fo.puts_net)}">puts ${num(x.fii_fo.puts_net)} contracts</small></div>`:''}</div>${chart}</article>`:''}
    ${f?.available?`<article class="card"><header><h3>Money flow today</h3><span class="sp"></span><small class="muted">estimate, 200 F&amp;O stocks</small></header>
      <p class="muted small">Turnover on minutes that closed higher (buying) versus lower (selling). An estimate from price and volume, not actual fund flows.</p>
      <div class="kpis"><div><span>Buying</span><b class="up">₹${num(f.inflow_cr)} cr</b></div><div><span>Selling</span><b class="down">₹${num(f.outflow_cr)} cr</b></div><div><span>Net</span><b class="${cls(f.net_cr)}">${cr(f.net_cr)}</b></div></div>
      <div class="split tall"><span class="o-up" style="flex:${f.inflow_cr}" data-tip="Buying ${Math.round(f.inflow_cr/t*100)}%"></span><span class="o-down" style="flex:${f.outflow_cr}" data-tip="Selling ${Math.round(f.outflow_cr/t*100)}%"></span></div>
</article>`:''}</div>${f?.available?`<div class="grid2">${[['top_in','Most net buying today','net_cr'],['top_out','Most net selling today','net_cr'],['fastest_in','Fastest in · last 15 min','recent_cr'],['fastest_out','Fastest out · last 15 min','recent_cr']].map(([k,t,key])=>`<article class="card"><header><h3>${t}</h3><span class="sp"></span><small class="muted">${(f[k]||[]).length} published</small></header><ul class="mini">${(f[k]||[]).map(r=>`<li role="link" tabindex="0" data-stock="${esc(r.symbol)}"><b>${esc(r.symbol)} <small class="muted">${esc(r.sector||'')}</small></b><span class="${cls(r[key])}">${cr(r[key])}</span><small class="${cls(r.chg_pct)}">${fpc(r.chg_pct)}</small></li>`).join('')||'<li class="muted">None</li>'}</ul></article>`).join('')}</div>${ribbons(p.sectors)}`:''}`;
}
/* ---------------------------------------------------------------- POSITIONING: dealer gamma from the public option chain (/live/chain).
   A MODEL ESTIMATE. Dealers are assumed long the calls and short the puts that the public trades; their real books are not observed.
   Gamma exposure per strike = OI (units) x gamma x spot^2 x 1%, in Rs crore for a 1% index move: calls +, puts -. */
let CHAIN=null, CHAINAT=0;
async function chainAll(){ if(CHAIN&&Date.now()-CHAINAT<60000) return CHAIN; try{ CHAIN=await getJ('live/chain'); CHAINAT=Date.now(); }catch(e){} return CHAIN; }
const npdf=x=>Math.exp(-x*x/2)/Math.sqrt(2*Math.PI);
function bsGamma(s,k,iv,t){ if(!(s>0&&k>0&&iv>0&&t>0)) return 0; const v=iv/100, d1=(Math.log(s/k)+.5*v*v*t)/(v*Math.sqrt(t)); return npdf(d1)/(s*v*Math.sqrt(t)); }
function yearsTo(c){ const e=new Date(c.expiry+'T15:30:00+05:30').getTime(), a=new Date(c.as_of||Date.now()).getTime(); return Math.max(1/(365*24),(e-a)/(365*864e5)); }
function chainExps(ch,und){ return Object.values(ch?.[und]||{}).filter(c=>c&&c.expiry&&(c.rows||[]).length).sort((a,b)=>a.expiry<b.expiry?-1:1); }
function gexOf(c){
  const s0=c.spot||c.forward, t=yearsTo(c), k1=.01*s0*s0/1e7, rows=(c.rows||[]).filter(r=>fin(r.strike)).sort((a,b)=>a.strike-b.strike);
  if(!fin(s0)||rows.length<5) return null;
  const iv=x=>x?.iv_used||x?.iv;
  const per=rows.map(r=>{ const ce=r.CE||{}, pe=r.PE||{}, cg=fin(ce.gamma)&&fin(ce.oi)?ce.gamma*ce.oi*k1:0, pg=fin(pe.gamma)&&fin(pe.oi)?pe.gamma*pe.oi*k1:0;
    return {k:r.strike, call:cg, put:-pg, net:cg-pg, coi:+ce.oi||0, poi:+pe.oi||0}; });
  /* total exposure if the index were at level s (each strike's own IV), to find where it changes sign */
  const tot=s=>rows.reduce((a,r)=>a+((+r.CE?.oi||0)*bsGamma(s,r.strike,iv(r.CE),t)-(+r.PE?.oi||0)*bsGamma(s,r.strike,iv(r.PE),t))*.01*s*s,0)/1e7;
  const lo=rows[0].strike, hi=rows[rows.length-1].strike, st=Math.max(1,(c.step||50)/2); let flip=null, prev=null;
  for(let s=lo;s<=hi;s+=st){ const g=tot(s); if(prev&&Math.sign(g)!==Math.sign(prev.g)&&prev.g!==0){ const x=prev.s+(s-prev.s)*Math.abs(prev.g)/(Math.abs(prev.g)+Math.abs(g)); if(flip==null||Math.abs(x-s0)<Math.abs(flip-s0)) flip=x; } prev={s,g}; }
  const above=per.filter(r=>r.k>=s0), below=per.filter(r=>r.k<=s0);
  const callWall=(above.length?above:per).reduce((a,r)=>r.call>a.call?r:a,(above.length?above:per)[0]).k, putWall=(below.length?below:per).reduce((a,r)=>r.put<a.put?r:a,(below.length?below:per)[0]).k;
  let mp=null, best=Infinity; per.forEach(x=>{ const pain=per.reduce((a,r)=>a+r.coi*Math.max(0,x.k-r.k)+r.poi*Math.max(0,r.k-x.k),0); if(pain<best){ best=pain; mp=x.k; } });
  return {c, s0, per, flip, callWall, putWall, maxPain:mp, net:tot(s0), step:c.step||50};
}
function gexRead(g){
  if(!g) return '';
  const pos=g.net>=0, f=fin(g.flip)?num(g.flip):null;
  return pos?`Dealers are estimated to be <b>long gamma</b> at ${num(g.s0)}${f?` (above the flip at ${f})`:''}. Their hedging tends to sell rallies and buy dips, which usually <b>slows moves</b>: range days are more likely.`
            :`Dealers are estimated to be <b>short gamma</b> at ${num(g.s0)}${f?` (below the flip at ${f})`:''}. Their hedging tends to buy rallies and sell dips, which can <b>speed up moves</b>.`;
}
function gexLadder(g,all){
  const near=g.per.filter(r=>Math.abs(r.k-g.s0)<=12*g.step), rows=(all?g.per:near.length>=6?near:g.per).slice().reverse();
  const nar=innerWidth<700, W=nar?360:640, RH=17, T=8, H=T+rows.length*RH+24, L=nar?50:64, R=6, mid=L+(W-L-R)/2, mx=Math.max(1e-9,...rows.map(r=>Math.max(r.call,-r.put))), sx=v=>v/mx*((W-L-R)/2-4);
  const yOf=k=>{ const i=rows.findIndex(r=>r.k<=k); const j=i<0?rows.length-1:i; const r0=rows[Math.max(0,j-1)], r1=rows[j]; const base=T+j*RH+RH/2; if(!r0||r0===r1) return base; return base-(k-r1.k)/((r0.k-r1.k)||1)*RH; };
  const line=(k,c,lab,left)=>fin(k)&&k>=rows[rows.length-1].k&&k<=rows[0].k?`<line x1="${L}" x2="${W-R}" y1="${yOf(k).toFixed(1)}" y2="${yOf(k).toFixed(1)}" class="${c}"/><text x="${left?L+4:W-R}" y="${(yOf(k)-3).toFixed(1)}" text-anchor="${left?'start':'end'}" class="v-lbl strong">${lab}</text>`:'';
  const near2=(a,b)=>fin(a)&&fin(b)&&Math.abs(yOf(a)-yOf(b))<13;   /* two labels this close: put the second one on the left */
  return `<svg viewBox="0 0 ${W} ${H}" class="gex" role="img" aria-label="Estimated dealer gamma by strike: calls to the right, puts to the left">
    <defs>${hatch('gh')}</defs><line x1="${mid}" x2="${mid}" y1="${T}" y2="${H-22}" class="v-zero"/>
    ${rows.map((r,i)=>{ const y=T+i*RH, isW=r.k===g.callWall||r.k===g.putWall;
      return `<g tabindex="0" data-tip="${esc(`Strike ${num(r.k)} · calls +₹${num(r.call,1)} cr, puts −₹${num(-r.put,1)} cr per 1% move · call OI ${num(r.coi)}, put OI ${num(r.poi)}`)}">
        <text x="${L-8}" y="${y+12}" text-anchor="end" class="v-lbl${isW?' strong':''}">${num(r.k)}</text>
        ${r.call>0?`<rect x="${mid}" y="${y+3}" width="${Math.max(1,sx(r.call)).toFixed(1)}" height="${RH-6}" rx="2" class="v-bar-up"/>`:''}
        ${r.put<0?`<rect x="${(mid-Math.max(1,sx(-r.put))).toFixed(1)}" y="${y+3}" width="${Math.max(1,sx(-r.put)).toFixed(1)}" height="${RH-6}" rx="2" fill="url(#gh)" class="v-bar-down"/>`:''}
        <rect x="0" y="${y}" width="${W}" height="${RH}" class="v-hit"/></g>`; }).join('')}
    ${line(g.s0,'v-now',`index ${num(g.s0)}`)}${line(g.flip,'v-ref v-ref-down',`flip ${num(g.flip)}`,near2(g.flip,g.s0))}${line(g.maxPain,'v-ref v-ref-up',`max pain ${num(g.maxPain)}`,near2(g.maxPain,g.s0)||(near2(g.maxPain,g.flip)&&!near2(g.flip,g.s0)))}
    <text x="${mid-6}" y="${H-6}" text-anchor="end" class="v-lbl">← puts${nar?'':' (dealers short)'}</text><text x="${mid+6}" y="${H-6}" class="v-lbl">calls${nar?'':' (dealers long)'} →</text></svg>`;
}
async function positioning(){
  const ch=await chainAll(), unds=['NIFTY','BANKNIFTY','SENSEX'].filter(u=>chainExps(ch,u).length);
  if(!unds.length) return `<article class="card"><p class="muted">The option chain is not published yet, so positioning cannot be estimated.</p></article>`;
  const P=S.pos||(S.pos={}), und=unds.includes(P.und)?P.und:unds[0], exps=chainExps(ch,und), c=exps.find(x=>x.expiry===P.exp)||exps[0], g=gexOf(c);
  if(!g) return `<article class="card"><p class="muted">Not enough strikes in the published chain to estimate positioning.</p></article>`;
  const v=D.view?.indices?.[und], mp=v&&v.expiry===c.expiry&&fin(v.max_pain)?v.max_pain:g.maxPain; g.maxPain=mp;
  const allK=!!S.more.gexall;
  return `<article class="card"><header><h3>Index positioning</h3><span class="sp"></span><span class="pill">model estimate</span></header>
    <div class="choices"><div class="seg" role="group" aria-label="Index">${unds.map(u=>`<button data-posund="${u}" aria-pressed="${u===und}">${NAME[u]}</button>`).join('')}</div>
      <div class="seg" role="group" aria-label="Expiry">${exps.slice(0,3).map(x=>`<button data-posexp="${x.expiry}" aria-pressed="${x.expiry===c.expiry}">${esc(day(x.expiry))}</button>`).join('')}</div></div>
    <p>${gexRead(g)}</p>
    <div class="kpis"><div><span>Call wall</span><b>${num(g.callWall)}</b><small>most call gamma above the index: price often stalls below it</small></div>
      <div><span>Put wall</span><b>${num(g.putWall)}</b><small>most put gamma below the index: price often holds above it</small></div>
      <div><span>Gamma flip</span><b>${fin(g.flip)?num(g.flip):'not in range'}</b><small>above: moves slow · below: moves speed up</small></div>
      <div><span>Max pain</span><b>${num(mp)}</b><small>expiry level where option buyers lose most</small></div>
      <div><span>Net gamma</span><b class="${cls(g.net)}">${g.net>=0?'+':'−'}₹${num(Math.abs(g.net))} cr</b><small>dealer hedging per 1% move</small></div></div>
    ${gexLadder(g,allK)}
    ${g.per.length>25?`<button class="link" data-more="gexall">${allK?'Show strikes near the index':`View all ${g.per.length} strikes`}</button>`:''}
    <p class="muted small">From the published ${NAME[und]} chain for ${esc(day(c.expiry))} (${c.dte} days), ${esc(hhmm(c.as_of))} IST. Open interest is observed; who holds it is assumed (the public buys options, dealers sell them), so treat the walls and flip as estimates, not forecasts.</p></article>`;
}

/* ---------------------------------------------------------------- THIS WEEK: the desk's own model, set out for the week to the next expiry */
const WEEKW={up:'Rise',down:'Fall',sideways:'Range',unclear:'No clear lead'};
function weekCard(und,ch){
  const v=D.view?.indices?.[und], c=chainExps(ch,und)[0], g=c?gexOf(c):null, x=D.pulse?.fii_dii;
  if(!v?.available) return `<article class="card"><header><h3>${NAME[und]}</h3></header><p class="muted">The model has not published a view for ${NAME[und]} yet.</p></article>`;
  const s0=v.spot||v.last, vol=c?.sigma_vol_units||D.view?.vix?.last, wk=fin(vol)&&fin(s0)?s0*vol/100*Math.sqrt(7/365):null;
  const call=v.call||'unclear', st=v.strategies?.[0], dir=call==='up'?1:call==='down'?-1:0;
  const fii=x?.available?x.fii_5d_cr:null, agree=(val)=>!dir||!fin(val)||val===0?'':Math.sign(val)===dir?'<span class="pill live">agrees</span>':'<span class="pill warn">disagrees</span>';
  const walls=g?{up:g.callWall, dn:g.putWall}:{up:v.resistance, dn:v.support};
  const cancel=dir>0?`a close below ${num(Math.min(walls.dn??Infinity, fin(g?.flip)&&g.flip<s0?g.flip:Infinity, s0-(wk||0)))}`
    :dir<0?`a close above ${num(Math.max(walls.up??-Infinity, fin(g?.flip)&&g.flip>s0?g.flip:-Infinity, s0+(wk||0)))}`
    :wk?`a close outside ${num(s0-wk)} – ${num(s0+wk)}`:'a clear break either way';
  return `<article class="card week"><header><h3>${NAME[und]}</h3><span class="pill ${dir>0?'live':dir<0?'warn':''}">${WEEKW[call]||call}</span><span class="sp"></span><small class="muted">to ${esc(day(v.expiry))} expiry</small></header>
    ${v.odds?oddsBar(v.odds,true):''}
    <ul class="mini">
      <li><b>Model direction score</b><span class="${cls(v.direction_score)}">${fin(v.direction_score)?(v.direction_score>0?'+':'')+(+v.direction_score).toFixed(2):'—'}</span><small class="muted">−1 to +1</small></li>
      ${fin(fii)?`<li><b>Foreign investors, 5 days</b><span class="${cls(fii)}">${cr(fii)}</span>${agree(fii)}</li>`:''}
      ${fin(v.pcr_oi)?`<li><b>Put-call OI ratio</b><span>${(+v.pcr_oi).toFixed(2)}</span><small class="muted">${v.pcr_oi>1?'more puts written':'more calls written'}</small></li>`:''}
      ${g?`<li><b>Dealer gamma</b><span class="${cls(g.net)}">${g.net>=0?'long':'short'}</span><small class="muted">${g.net>=0?'moves tend to slow':'moves can speed up'}</small></li>`:''}
    </ul>
    <div class="kpis"><div><span>Week range (1σ)</span><b>${wk?`${num(s0-wk)} – ${num(s0+wk)}`:'—'}</b><small>±${wk?num(wk):'—'} pts from VIX ${fin(vol)?num(vol,1):'—'}</small></div>
      <div><span>Put wall · call wall</span><b>${num(walls.dn)} · ${num(walls.up)}</b><small>${g?'from dealer gamma':'from open interest'}</small></div></div>
    ${st?`<p><b>Model's pick:</b> ${esc(st.label)} × ${esc(st.sizing?.lots??'—')} lots · max loss ${rs(Math.abs(st.max_loss_rs*(st.sizing?.lots||1)))} · chance of profit ${fin(st.pop)?Math.round(st.pop*100)+'%':'—'}</p>`:''}
    <p class="cancel">View cancels on ${esc(cancel)}.</p></article>`;
}
async function weekSection(){
  const ch=await chainAll(), unds=['NIFTY','BANKNIFTY','SENSEX'].filter(u=>D.view?.indices?.[u]||chainExps(ch,u).length);
  if(!unds.length) return '';
  return `<h2 class="sec">This week</h2><p class="muted small">The desk's own model for the days to each index's next expiry: its call and odds, what agrees or disagrees, the expected range and the levels that would cancel the view. Picks are sized so the loss is at most 1% of the ₹20 lakh paper account. Rule-based scores, not probabilities; paper trading only.</p>
    <div class="grid3">${unds.map(u=>weekCard(u,ch)).join('')}</div>`;
}

/* ---------------------------------------------------------------- from the original Market Pulse page: OI filter + full table, sector money ribbons, order blocks */
const READP={'long buildup':['up','Buyers adding'],'short buildup':['down','Sellers adding'],'short covering':['up2','Sellers exiting'],'long unwinding':['down2','Buyers exiting'],'neutral':['mid','Little change']};
function oiTable(o){
  if(!o?.available) return '';
  const c=o.counts||{}, tot=Object.values(c).reduce((a,b)=>a+b,0)||1, f=S.oif||'all';
  const rows=(o.rows||[]).filter(r=>f==='all'||r.read===f).sort((a,b)=>Math.abs(b.oi_chg_pct||0)-Math.abs(a.oi_chg_pct||0));
  const lim=S.more.oitab?rows.length:15;
  return `<article class="card"><header><h3>Every stock future</h3><span class="sp"></span><small class="muted">${f==='all'?`${rows.length} stocks`:`${esc(READP[f][1])} · ${rows.length}`}</small></header>
    <div class="oif">${Object.keys(READP).map(k=>`<button class="oifb rd-b-${READP[k][0]}" data-oif="${esc(k)}" aria-pressed="${f===k}"><span>${esc(READP[k][1])}</span><b>${c[k]||0}</b><small>${Math.round((c[k]||0)/tot*100)}%</small></button>`).join('')}</div>
    <p class="muted small">Tap a group to list only those stocks; tap it again for all. Sorted by the biggest open-interest change today.</p>
    <div class="tblw"><table class="tbl"><thead><tr><th>Stock</th><th>Sector</th><th class="r">Price</th><th class="r">OI change</th><th class="r">Open interest</th><th>Reading</th></tr></thead><tbody>
    ${rows.slice(0,lim).map(r=>`<tr role="link" tabindex="0" data-stock="${esc(r.symbol)}"><td><b>${esc(r.symbol)}</b></td><td class="muted">${esc(r.sector||'')}</td><td class="r ${cls(r.price_chg_pct)}">${fpc(r.price_chg_pct)}</td><td class="r">${fpc(r.oi_chg_pct)}</td><td class="r">${num(r.oi)}</td><td><span class="rd-t rd-${READP[r.read]?.[0]||'mid'}">${esc(READP[r.read]?.[1]||r.read)}</span></td></tr>`).join('')||'<tr><td colspan="6" class="muted">No stocks in this group right now.</td></tr>'}
    </tbody></table></div>
    ${rows.length>15?`<button class="link" data-more="oitab">${S.more.oitab?'Show fewer':`View all ${rows.length}`}</button>`:''}</article>`;
}
function ribbons(s){
  if(!s?.available) return '';
  const all=[...(s.sectors||[])].filter(r=>fin(r.net_cr)).sort((a,b)=>Math.abs(b.net_cr)-Math.abs(a.net_cr)), rows=S.more.rib?all:all.slice(0,10);
  const nar=innerWidth<700, mx=Math.max(1,...rows.map(r=>Math.abs(r.net_cr))), W=nar?360:760, H=26*rows.length+24, inY=H*.3, outY=H*.7, X0=nar?172:250, X1=nar?250:560, X2=nar?268:600;
  const ins=all.filter(r=>r.net_cr>=0).reduce((a,r)=>a+r.net_cr,0), outs=all.filter(r=>r.net_cr<0).reduce((a,r)=>a+r.net_cr,0);
  return `<article class="card"><header><h3>Where the money went</h3><span class="sp"></span><small class="muted">net flow by sector, estimate</small></header>
    <p class="muted small">Ribbon thickness is the size of the net flow. Sectors with net buying flow up to the top bar; net selling flows down to the bottom one.</p>
    <svg viewBox="0 0 ${W} ${H}" class="rib" role="img" aria-label="Net money flow by sector">
    ${rows.map((r,i)=>{ const y=16+i*26, w=Math.max(2,Math.abs(r.net_cr)/mx*14), up=r.net_cr>=0, ty=up?inY:outY, cx=X0+(X2-X0)*.5, d=`M${X0} ${y} C ${cx} ${y}, ${cx} ${ty}, ${X2} ${ty}`;
      return `<g tabindex="0" data-tip="${esc(`${r.sector}: net ${cr(r.net_cr)} · turnover ₹${num(r.turnover_cr)} cr · ${fpc(r.chg_pct)}`)}"><path d="${d}" class="rb ${up?'rb-up':'rb-down'}" stroke-width="${w.toFixed(1)}"/><path d="${d}" stroke="transparent" stroke-width="16" fill="none"/>
        <text x="${X0-8}" y="${y+4}" text-anchor="end" class="v-lbl strong">${esc(r.sector)} <tspan class="${up?'t-up':'t-down'}">${cr(r.net_cr)}</tspan></text></g>`; }).join('')}
    <rect x="${X2}" y="${inY-14}" width="6" height="28" rx="3" class="v-bar-up"/><text x="${X2+12}" y="${inY-1}" class="v-lbl strong">${nar?'Buying':'Net buying'}</text><text x="${X2+12}" y="${inY+14}" class="v-lbl t-up">${cr(ins)}</text>
    <rect x="${X2}" y="${outY-14}" width="6" height="28" rx="3" class="rb-bar-down"/><text x="${X2+12}" y="${outY-1}" class="v-lbl strong">${nar?'Selling':'Net selling'}</text><text x="${X2+12}" y="${outY+14}" class="v-lbl t-down">${cr(outs)}</text></svg>
    ${all.length>10?`<button class="link" data-more="rib">${S.more.rib?'Show top 10':`View all ${all.length} sectors`}</button>`:''}</article>`;
}
const ist5=t=>{ const m=String(t||'').match(/(\d\d):(\d\d)/); if(!m) return t; const x=(+m[1]*60+ +m[2]+330)%1440; return `${String(Math.floor(x/60)).padStart(2,'0')}:${String(x%60).padStart(2,'0')}`; };
function obCandles(c){
  const k=c.candles||[]; if(k.length<2) return '';
  const zs=c.blocks||[], lo=Math.min(...k.map(x=>x[3]),...zs.map(z=>z.lo)), hi=Math.max(...k.map(x=>x[2]),...zs.map(z=>z.hi));
  const W=300,H=120,p=4,y=v=>p+(hi-v)/((hi-lo)||1)*(H-2*p), bw=Math.max(1.5,W/k.length*.6), x=i=>(i+.5)*W/k.length;
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" class="obc" role="img" aria-label="5-minute candles for ${esc(c.symbol)} with order-block zones">
    ${zs.map(b=>`<rect x="0" y="${y(b.hi).toFixed(1)}" width="${W}" height="${Math.max(2,y(b.lo)-y(b.hi)).toFixed(1)}" class="obz ${b.side==='buy'?'obz-buy':'obz-sell'}${b.tested?' tested':''}" data-tip="${esc(`${b.side==='buy'?'Buy':'Sell'} zone ${num(b.lo,2)} – ${num(b.hi,2)} · formed ${/[+]05:30$/.test(String(b.at))?String(b.at).slice(11,16):ist5(String(b.at).slice(11,16))} IST · ${b.tested?'already retested':'not yet retested'}`)}"/>`).join('')}
    ${k.map((d,i)=>{ const up=d[4]>=d[1]; return `<g data-tip="${esc(`${ist5(d[0])} IST · O ${num(d[1],2)} H ${num(d[2],2)} L ${num(d[3],2)} C ${num(d[4],2)}`)}"><line x1="${x(i).toFixed(1)}" x2="${x(i).toFixed(1)}" y1="${y(d[2]).toFixed(1)}" y2="${y(d[3]).toFixed(1)}" class="${up?'ck-up':'ck-down'}"/><rect x="${(x(i)-bw/2).toFixed(1)}" y="${y(Math.max(d[1],d[4])).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1,Math.abs(y(d[1])-y(d[4]))).toFixed(1)}" rx="1" class="${up?'ckb-up':'ckb-down'}"/></g>`; }).join('')}</svg>`;
}
function orderBlocks(cards){
  if(!cards?.length) return `<article class="card"><p class="muted">Order blocks appear once there are enough 5-minute candles for the most active stocks.</p></article>`;
  const f=S.obf||'all', list=f==='all'?cards:cards.filter(c=>c.nearest?.side===f), lim=S.more.ob?list.length:6;
  return `<div class="choices"><div class="seg" role="group" aria-label="Filter order blocks">${[['all','All'],['buy','Near a buy zone'],['sell','Near a sell zone']].map(([k,l])=>`<button data-obf="${k}" aria-pressed="${f===k}">${l}</button>`).join('')}</div></div>
    <p class="muted small">Buy zone: the last down candle before a sharp move up (a close beyond 1.5 × ATR within 3 candles); sell zone: the mirror. Dashed means price has already come back into it. Found by a fixed rule, not a recommendation.</p>
    <div class="obgrid">${list.slice(0,lim).map(c=>{ const z=c.nearest; return `<article class="card ob" role="link" tabindex="0" data-stock="${esc(c.symbol)}"><header><h3>${esc(c.symbol)}</h3><small class="muted">${esc(c.sector||'')}</small><span class="sp"></span><span class="pill ${c.chg_pct<0?'warn':''}">${fpc(c.chg_pct)}</span></header>
      ${obCandles(c)}<p class="muted small">${z?`Nearest untested <b class="${z.side==='buy'?'up':'down'}">${z.side} zone</b> ${num(z.lo,2)} – ${num(z.hi,2)} · last ${num(c.last,2)}`:'No untested zone today'}</p></article>`; }).join('')||'<p class="muted">No stocks match this filter.</p>'}</div>
    ${list.length>6?`<button class="link" data-more="ob">${S.more.ob?'Show fewer':`View all ${list.length}`}</button>`:''}`;
}

/* ---------- Markets › sector › stock future: drill-down from the heatmap (hash routes, so Back works) */
const READW={'long buildup':'buyers adding positions','short buildup':'sellers adding positions','short covering':'sellers exiting','long unwinding':'buyers exiting','neutral':'little change in positions'};
function crumbs(parts){ return `<nav class="crumbs" aria-label="Breadcrumb">${parts.map(([l,h],i)=>i<parts.length-1?`<a href="${h}">${esc(l)}</a><span aria-hidden="true">›</span>`:`<b>${esc(l)}</b>`).join('')}</nav>`; }
function sectorView(name){
  const p=D.pulse, rows=(p?.stock_oi?.rows||[]).filter(r=>(r.sector||'Others')===name&&fin(r.price_chg_pct));
  const agg=(p?.sectors?.sectors||[]).find(s=>s.sector===name);
  if(!rows.length&&!agg) return crumbs([['Markets','#markets'],[name,'']])+`<div class="empty">No stock futures found for ${esc(name)}.</div>`;
  const sk=S.more.secSort||'chg', sorted=rows.slice().sort(sk==='name'?(a,b)=>a.symbol.localeCompare(b.symbol):sk==='oi'?(a,b)=>Math.abs(b.oi_chg_pct||0)-Math.abs(a.oi_chg_pct||0):(a,b)=>b.price_chg_pct-a.price_chg_pct);
  const mx=Math.max(0.01,...rows.map(r=>Math.abs(r.price_chg_pct))), up=rows.filter(r=>r.price_chg_pct>0).length, dn=rows.filter(r=>r.price_chg_pct<0).length;
  const avg=agg?.chg_pct??(rows.reduce((a,r)=>a+r.price_chg_pct,0)/(rows.length||1));
  const wkmo=Object.fromEntries((agg?.stocks||[]).filter(t=>fin(t.ret_1w)||fin(t.ret_1m)).map(t=>[t.symbol,t]));
  return `${crumbs([['Market','#markets'],['Sectors','#markets/sectors'],[name,'']])}
    <div class="hero slim"><p class="eyebrow">Sector · session ${esc(day(p.session))}</p><h1>${esc(name)} <span class="pill ${avg>=0?'':'warn'}">${fpc(avg)}</span></h1>
    <p class="muted">${rows.length} stock futures. Tap one to see its candlestick chart, VWAP and indicators.</p></div>
    <div class="kpis card" style="margin-bottom:14px"><div><span>Up / down</span><b><i class="up">${up}</i> / <i class="down">${dn}</i></b></div>
      ${agg?`<div><span>Turnover today</span><b>₹${num(agg.turnover_cr)} cr</b></div><div><span>Estimated net flow</span><b class="${cls(agg.net_cr)}">${cr(agg.net_cr)}</b></div>`:''}
      ${['1w','1m'].filter(k=>fin(agg?.['ret_'+k])).map(k=>{ const r=agg['rel_'+k]; return `<div><span>${k==='1w'?'This week (5 sessions)':'This month (21 sessions)'}</span><b class="${cls(agg['ret_'+k])}">${fpc(agg['ret_'+k])}</b>
        ${fin(r)?`<small class="${cls(r)}">${r>=0?'ahead of':'behind'} NIFTY (${fpc(p.sectors?.nifty?.[k])}) by ${Math.abs(r).toFixed(2)} pts</small>`:''}</div>`; }).join('')}</div>
    <div class="row-head"><h2 class="sec" style="margin:0">Stock futures</h2><span class="sp"></span>
      <div class="seg" role="group" aria-label="Sort">${[['chg','Change'],['oi','OI change'],['name','Name']].map(([k,l])=>`<button data-secsort="${k}" aria-pressed="${sk===k}">${l}</button>`).join('')}</div></div>
    <div class="card stocklist">${sorted.map(r=>{ const per=wkmo[r.symbol]||{}; return `<a class="srow" href="#markets/stock/${encodeURIComponent(r.symbol)}">
      <span class="sn"><b>${esc(r.symbol)}</b><small class="muted">${num(r.last,2)}${fin(per.ret_1w)?` · W <i class="${cls(per.ret_1w)}">${fpc(per.ret_1w)}</i>`:''}${fin(per.ret_1m)?` · M <i class="${cls(per.ret_1m)}">${fpc(per.ret_1m)}</i>`:''}</small></span>
      <span class="dvb" aria-hidden="true"><i class="${r.price_chg_pct<0?'neg':'pos'}" style="${r.price_chg_pct<0?'right':'left'}:50%;width:${(Math.abs(r.price_chg_pct)/mx*50).toFixed(1)}%"></i></span>
      <b class="sc ${cls(r.price_chg_pct)}">${fpc(r.price_chg_pct)}</b>
      <span class="sr"><span class="pill ${/^(long buildup|short covering)$/.test(r.read)?'':'warn'}">${esc(READW[r.read]||r.read||'—')}</span><small class="muted">OI ${fpc(r.oi_chg_pct)}</small></span>
      <span class="go" aria-hidden="true">›</span></a>`; }).join('')}</div>
    ${Object.keys(wkmo).length?`<p class="muted small">W / M: the stock's cash price over the last 5 / 21 sessions, adjusted for splits and bonuses.</p>`:''}`;
}
/* indicators: one entry each. To add one, add an entry here (calc returns a series aligned to the candles). */
const IND={
  vwap:{label:'VWAP',kind:'line',cls:'i-vwap',def:true,calc:k=>k.vwap||[]},
  ema9:{label:'EMA 9',kind:'line',cls:'i-ema9',calc:k=>ema(k.c,9)},
  ema21:{label:'EMA 21',kind:'line',cls:'i-ema21',calc:k=>ema(k.c,21)},
  sma20:{label:'SMA 20',kind:'line',cls:'i-sma',calc:k=>sma(k.c,20)},
  bb:{label:'Bollinger 20, 2',kind:'band',cls:'i-bb',calc:k=>boll(k.c,20,2)},
  st:{label:'Supertrend 7, 3',kind:'line',cls:'i-st',calc:k=>supertrend(k,7,3)},
  orb:{label:'Opening range (09:15–09:30)',kind:'levels',cls:'i-lvl',calc:k=>k.daily?[]:k.orb?[['OR high',k.orb[0]],['OR low',k.orb[1]]]:k.h.length?[['OR high',k.h[0]],['OR low',k.l[0]]]:[]},
  pdc:{label:'Previous close',kind:'levels',cls:'i-lvl2',calc:(k,r)=>!k.daily&&fin(r?.last)&&fin(r?.price_chg_pct)?[['Prev close',r.last/(1+r.price_chg_pct/100)]]:[]},
  rsi:{label:'RSI 14',kind:'panel',cls:'i-rsi',calc:k=>rsi(k.c,14)}};
function sma(a,n){ return a.map((_,i)=>i<n-1?null:a.slice(i-n+1,i+1).reduce((s,v)=>s+v,0)/n); }
function ema(a,n){ const k=2/(n+1), out=[]; let e=null; a.forEach((v,i)=>{ if(i<n-1){ out.push(null); return; } e=e==null?a.slice(0,n).reduce((s,x)=>s+x,0)/n:v*k+e*(1-k); out.push(e); }); return out; }
function boll(a,n,m){ const mid=sma(a,n); return mid.map((v,i)=>{ if(v==null) return null; const xs=a.slice(i-n+1,i+1), sd=Math.sqrt(xs.reduce((s,x)=>s+(x-v)**2,0)/n); return [v-m*sd,v,v+m*sd]; }); }
function rsi(c,n){ const out=c.map(()=>null); if(c.length<=n) return out; let g=0,l=0;
  for(let i=1;i<=n;i++){ const d=c[i]-c[i-1]; if(d>0) g+=d; else l-=d; } g/=n; l/=n; out[n]=l===0?100:100-100/(1+g/l);
  for(let i=n+1;i<c.length;i++){ const d=c[i]-c[i-1]; g=(g*(n-1)+Math.max(d,0))/n; l=(l*(n-1)+Math.max(-d,0))/n; out[i]=l===0?100:100-100/(1+g/l); } return out; }
function supertrend(k,n,m){ const N=k.c.length, tr=[], out=Array(N).fill(null); for(let i=0;i<N;i++) tr.push(i?Math.max(k.h[i]-k.l[i],Math.abs(k.h[i]-k.c[i-1]),Math.abs(k.l[i]-k.c[i-1])):k.h[i]-k.l[i]);
  let atr=null, fu=null, fl=null, up=true;
  for(let i=0;i<N;i++){ if(i<n-1) continue; atr=atr==null?tr.slice(0,n).reduce((s,x)=>s+x,0)/n:(atr*(n-1)+tr[i])/n;
    const mid=(k.h[i]+k.l[i])/2, bu=mid+m*atr, bl=mid-m*atr;
    fu=fu==null||bu<fu||k.c[i-1]>fu?bu:fu; fl=fl==null||bl>fl||k.c[i-1]<fl?bl:fl;
    if(up&&k.c[i]<fl) up=false; else if(!up&&k.c[i]>fu) up=true; out[i]=up?fl:fu; } return out; }
function indOn(){ try{ const s=JSON.parse(localStorage.getItem('nd-ind')||'null'); if(Array.isArray(s)) return s.filter(x=>IND[x]); }catch(e){} return Object.keys(IND).filter(k=>IND[k].def); }
function setInd(list){ try{ localStorage.setItem('nd-ind',JSON.stringify(list)); }catch(e){} }
/* Phase 2.4: timeframes. `fut` is the original chart (nearest-month future, 15-minute, today). The rest are
   the stock's CASH price: 5m / 15m / 1h built here from the 1-minute bars Smart Money's tape publishes for
   the last five sessions (/ml/bars1m/<KEY>), and Daily from the evening history (/daily/<KEY>), adjusted
   for splits and bonuses. */
const TF={fut:['15m · future','15-minute candles of the nearest-month future, today'],m5:['5m','5-minute candles of the cash price, last 2 sessions'],
  m15:['15m','15-minute candles of the cash price, last 5 sessions'],h1:['1h','1-hour candles of the cash price, last 5 sessions'],
  d1:['Daily','Daily candles of the cash price, about a year, adjusted for splits and bonuses']};
function tfGet(){ try{ const t=localStorage.getItem('nd-tf'); if(TF[t]) return t; }catch(e){} return 'fut'; }
const fbk=s=>String(s).replace(/[.$#[\]/]/g,'_');
const BARS1M={}, DAILYC={};
async function bars1m(sym){ const c=BARS1M[sym]; if(c&&Date.now()-c.at<60000) return c.d;
  try{ const d=await getJ(`ml/bars1m/${encodeURIComponent(fbk(sym))}`); BARS1M[sym]={d,at:Date.now()}; return d; }catch(e){ return c?.d||null; } }
async function dailyCandles(sym){ const c=DAILYC[sym]; if(c&&Date.now()-c.at<3600000) return c.d;
  try{ const d=await getJ(`daily/${encodeURIComponent(fbk(sym))}`); DAILYC[sym]={d,at:Date.now()}; return d; }catch(e){ return c?.d||null; } }
const mm2t=m=>{ const t=555+m; return `${String(Math.floor(t/60)).padStart(2,'0')}:${String(t%60).padStart(2,'0')}`; };   // minute 0 = 09:15
function fromMinutes(days,n,sessions){
  /* days: {date: [[o,h,l,c,v], ...] one per minute from 09:15} (Firebase may hand back an object when bars are missing) */
  const ds=Object.keys(days||{}).sort().slice(-sessions), k={t:[],o:[],h:[],l:[],c:[],vwap:[],tick:[],session:ds[ds.length-1]};
  ds.forEach((d,di)=>{ const raw=days[d], bars=Array.isArray(raw)?raw.map((b,m)=>[m,b]):Object.entries(raw||{}).map(([m,b])=>[+m,b]).sort((a,b)=>a[0]-b[0]);
    let pv=0, vv=0, g=null, gb=-1; const last=di===ds.length-1;
    if(ds.length>1) k.tick.push([k.c.length, day(d)]);
    const push=()=>{ k.t.push(`${day(d)} ${g.t}`); k.o.push(g.o); k.h.push(g.h); k.l.push(g.l); k.c.push(g.c); k.vwap.push(g.vw); };
    for(const [m,b] of bars){ if(!Array.isArray(b)||!fin(b[3])) continue; const [o,h,l,c,v]=b;
      pv+=((h+l+c)/3)*(v||0); vv+=(v||0);
      if(last&&m<15) k.orb=k.orb?[Math.max(k.orb[0],h),Math.min(k.orb[1],l)]:[h,l];
      const bk=Math.floor(m/n); if(bk!==gb){ if(g) push(); gb=bk; g={t:mm2t(bk*n),o,h,l,c}; } else { g.h=Math.max(g.h,h); g.l=Math.min(g.l,l); g.c=c; }
      g.vw=vv?pv/vv:null; }
    if(g) push(); });
  if(ds.length===1) k.tick=k.t.map((t,i)=>[i,t.slice(-5)]).filter(([,t])=>/^(09:15|11:15|13:15|15:15)$/.test(t));
  return k.c.length?k:null;
}
function fromDaily(d,sessions=250){
  if(!d||!(d.c||[]).length) return null;
  const s=Math.max(0,d.c.length-sessions), k={t:d.t.slice(s).map(x=>day(x)+' '+x.slice(0,4)),o:d.o.slice(s),h:d.h.slice(s),l:d.l.slice(s),c:d.c.slice(s),tick:[],daily:true,session:d.t[d.t.length-1],ds:d.t.slice(s)};
  let mo=''; d.t.slice(s).forEach((x,i)=>{ if(x.slice(0,7)!==mo){ mo=x.slice(0,7); k.tick.push([i,MON[+x.slice(5,7)-1]+(x.slice(5,7)==='01'?' '+x.slice(2,4):'')]); } });
  if(k.tick.length>8){ const step=Math.ceil(k.tick.length/8); k.tick=k.tick.filter((_,i)=>i%step===0); }
  k.actions=(d.actions||[]).filter(a=>a.date>=d.t[s]);
  return k;
}
const CANDLES={};
async function candles(sym){ const c=CANDLES[sym]; if(c&&Date.now()-c.at<60000) return c.d; try{ const d=await getJ(`candles/fut/${encodeURIComponent(sym)}`); CANDLES[sym]={d,at:Date.now()}; return d; }catch(e){ return c?.d||null; } }
/* Swing Lab trades on the Daily chart: k.swing = {chart: /swing/sym/<KEY>.chart, rule: index}. Trade prices come
   from the futures backtest; each is scaled by (cash close / futures close) on its entry day so it sits on these
   cash candles (the futures series is adjusted at every monthly roll, so its level drifts from cash over time). */
const RTGT={rr2_20:2,rr3_40:3};
const dmy=d=>`${+d.slice(8)} ${MON[+d.slice(5,7)-1]}`;
function swingBoxes(k){
  const ch=k.swing.chart, ri=k.swing.rule, rule=ch?.rules?.[ri]; if(!rule) return [];
  const idx=d=>{ for(let i=0;i<k.ds.length;i++) if(k.ds[i]>=d) return i; return -1; }, long=rule[0]==='long', R=RTGT[rule[2]];
  return (ch.t||[]).filter(t=>t[0]===ri&&t[1]>=k.ds[0]).map(t=>{ const i=idx(t[1]); if(i<0) return null; const jo=idx(t[2]), j=Math.max(i,jo<0?k.ds.length-1:jo);
    const f=fin(t[6])&&t[6]>0?k.c[i]/t[6]:1, e=t[3]*f, s=t[5]*f;
    return {i,j,long,e,x:t[4]*f,s,g:R?e+(e-s)*R:null,net:t[7],R:t[8],won:t[7]>0,din:t[1],dout:t[2]}; }).filter(Boolean);
}
function swingPick(ch){ try{ const v=localStorage.getItem('nd-swrule'); if(!v||v==='off') return null; const i=(ch?.rules||[]).findIndex(r=>r.join('|')===v); if(i>=0) return i; }catch(e){} return null; }
function candleChart(k,r,on){
  /* a narrower drawing on phones keeps the labels readable instead of shrinking a wide one */
  const N=k.c.length, small=innerWidth<700, W=small?460:900, panel=on.includes('rsi'), H=panel?(small?440:470):(small?330:360), mainB=panel?H-140:H-26, L=small?4:8, R=small?54:64, T=14;
  const lines=on.filter(x=>IND[x].kind==='line').map(x=>({x,v:IND[x].calc(k,r)})), band=on.includes('bb')?IND.bb.calc(k):null;
  const lv=on.filter(x=>IND[x].kind==='levels').flatMap(x=>IND[x].calc(k,r).map(([l,v])=>({x,l,v})));
  const sw=k.daily&&k.swing?swingBoxes(k):[];
  const vals=[...k.h,...k.l,...lines.flatMap(s=>s.v.filter(fin)),...(band||[]).filter(Boolean).flat(),...sw.flatMap(b=>[b.e,b.x,b.s,...(fin(b.g)?[b.g]:[])])]; let lo=Math.min(...vals), hi=Math.max(...vals);
  lv.forEach(o=>{ if(fin(o.v)&&o.v>lo-(hi-lo)*.35&&o.v<hi+(hi-lo)*.35){ lo=Math.min(lo,o.v); hi=Math.max(hi,o.v); } });   // keep far-away levels from squashing the candles
  const pad=(hi-lo)*.04||1; lo-=pad; hi+=pad;
  const slot=(W-L-R)/N, X=i=>L+slot*(i+.5), Y=scale(lo,hi,mainB,T), bw=Math.max(3,Math.min(18,slot*.62)), id='v'+(++VID);
  const tk=niceTicks(lo,hi,4);
  const path=v=>{ let d='',pen=false; v.forEach((y,i)=>{ if(!fin(y)){ pen=false; return; } d+=(pen?'L':'M')+P(X(i),Y(y))+' '; pen=true; }); return d; };
  const endLbl=(v,lab,c)=>{ let i=v.length-1; while(i>=0&&!fin(v[i])) i--; return i<0?'':`<text x="${W-R+4}" y="${(Y(v[i])+4).toFixed(1)}" class="v-lbl ${c}">${esc(lab)}</text>`; };
  let svg=`<svg viewBox="0 0 ${W} ${H}" class="cchart" role="img" aria-label="${esc(k.label||'15-minute candles')} for ${esc(r?.symbol||'')} ${esc(k.session||'')}${on.length?' with '+on.map(x=>IND[x].label).join(', '):''}">`;
  svg+=tk.map(v=>`<line x1="${L}" x2="${W-R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="v-grid"/><text x="${W-R+4}" y="${(Y(v)+4).toFixed(1)}" class="v-lbl axis">${num(v,v<100?2:1)}</text>`).join('');
  if(band){ const top=band.map((b,i)=>b?P(X(i),Y(b[2])):null).filter(Boolean), bot=band.map((b,i)=>b?P(X(i),Y(b[0])):null).filter(Boolean).reverse();
    if(top.length>1) svg+=`<path d="M${top.join(' L')} L${bot.join(' L')} Z" class="i-bb-fill"/><path d="${path(band.map(b=>b?b[2]:null))}" class="i-line i-bb"/><path d="${path(band.map(b=>b?b[0]:null))}" class="i-line i-bb"/>`+endLbl(band.map(b=>b?b[2]:null),'BB','i-bb-t'); }
  svg+=lv.filter(o=>fin(o.v)&&o.v>=lo&&o.v<=hi).map(o=>`<line x1="${L}" x2="${W-R}" y1="${Y(o.v).toFixed(1)}" y2="${Y(o.v).toFixed(1)}" class="i-line ${IND[o.x].cls}"/><text x="${W-R-6}" y="${(Y(o.v)-4).toFixed(1)}" text-anchor="end" class="v-lbl strong">${esc(o.l)} ${num(o.v,2)}</text>`).join('');
  svg+=sw.map(b=>{ const x1=X(b.i)-slot/2, x2=X(b.j)+slot/2, c=b.won?'sw-win':'sw-loss', p=Math.max(0,b.i-1), ty=b.long?Y(k.l[p])+12:Y(k.h[p])-12, tx=X(p), u=b.long?1:-1;
    return `<rect x="${x1.toFixed(1)}" y="${(Math.min(Y(b.e),Y(b.x))-Math.max(0,6-Math.abs(Y(b.e)-Y(b.x)))/2).toFixed(1)}" width="${(x2-x1).toFixed(1)}" height="${Math.max(6,Math.abs(Y(b.e)-Y(b.x))).toFixed(1)}" class="sw-box ${c}"/>`
      +`<line x1="${x1.toFixed(1)}" x2="${x2.toFixed(1)}" y1="${Y(b.s).toFixed(1)}" y2="${Y(b.s).toFixed(1)}" class="sw-stop"/>`
      +(fin(b.g)?`<line x1="${x1.toFixed(1)}" x2="${x2.toFixed(1)}" y1="${Y(b.g).toFixed(1)}" y2="${Y(b.g).toFixed(1)}" class="sw-tgt"/>`:'')
      +`<path d="M${(tx-5).toFixed(1)} ${(ty+5*u).toFixed(1)} L${(tx+5).toFixed(1)} ${(ty+5*u).toFixed(1)} L${tx.toFixed(1)} ${(ty-4*u).toFixed(1)} Z" class="sw-sig"/>`; }).join('');
  for(let i=0;i<N;i++){ const o=k.o[i],c=k.c[i],up=c>=o,x=X(i), y1=Y(Math.max(o,c)), y2=Y(Math.min(o,c));
    svg+=`<line x1="${x.toFixed(1)}" x2="${x.toFixed(1)}" y1="${Y(k.h[i]).toFixed(1)}" y2="${Y(k.l[i]).toFixed(1)}" class="${up?'k-up':'k-dn'}"/><rect x="${(x-bw/2).toFixed(1)}" y="${y1.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1,y2-y1).toFixed(1)}" rx="1.5" class="${up?'k-upb':'k-dnb'}"/>`; }
  svg+=lines.map(s=>`<path d="${path(s.v)}" class="i-line ${IND[s.x].cls}"/>`+endLbl(s.v,IND[s.x].label.split(' (')[0],IND[s.x].cls+'-t')).join('');
  const ticks=k.tick?k.tick.map(([i,t])=>[t,i]).filter((_,j,a)=>!small||a.length<=5||j%2===0)
    :k.t.map((t,i)=>[t,i]).filter(([t])=>(small?/^(09:15|11:15|13:15|15:15)$/:/^(09:15|10:15|11:15|12:15|13:15|14:15|15:15)$/).test(t));
  if(k.tick&&!k.daily&&ticks.length>1) svg+=ticks.slice(1).map(([,i])=>`<line x1="${(X(i)-slot/2).toFixed(1)}" x2="${(X(i)-slot/2).toFixed(1)}" y1="${T}" y2="${mainB}" class="v-grid sess"/>`).join('');
  svg+=ticks.map(([t,i])=>`<text x="${X(i).toFixed(1)}" y="${(panel?H-6:H-6)}" text-anchor="middle" class="v-lbl">${t}</text>`).join('');
  if(panel){ const rv=IND.rsi.calc(k), pT=mainB+26, pB=H-24, RY=scale(0,100,pB,pT);
    svg+=`<text x="${L}" y="${pT-6}" class="v-lbl strong">RSI 14</text>`+[30,50,70].map(v=>`<line x1="${L}" x2="${W-R}" y1="${RY(v).toFixed(1)}" y2="${RY(v).toFixed(1)}" class="${v===50?'v-grid':'v-ref i-rsi-ref'}"/><text x="${W-R+4}" y="${(RY(v)+4).toFixed(1)}" class="v-lbl axis">${v}</text>`).join('');
    let d='',pen=false; rv.forEach((v,i)=>{ if(!fin(v)){ pen=false; return; } d+=(pen?'L':'M')+P(X(i),RY(v))+' '; pen=true; });
    svg+=d?`<path d="${d}" class="i-line i-rsi"/>`:`<text x="${W/2}" y="${(pT+pB)/2}" text-anchor="middle" class="v-lbl">RSI needs 15 bars; ${N} so far</text>`; }
  svg+=`<line class="v-xh" x1="0" x2="0" y1="${T}" y2="${H-24}"/>`;
  svg+=k.t.map((t,i)=>{ const b=sw.find(b=>i>=b.i&&i<=b.j), extra=lines.map(s=>fin(s.v[i])?` · ${IND[s.x].label.split(' (')[0]} ${num(s.v[i],2)}`:'').join('')+(b?` · Swing Lab ${b.long?'long':'short'} ${dmy(b.din)} to ${dmy(b.dout)}: in ${num(b.e,2)}, out ${num(b.x,2)}, stop ${num(b.s,2)}, ${fpc(b.net)} after charges (${rr(b.R)})`:'');
    return `<rect class="v-hit" x="${(X(i)-slot/2).toFixed(1)}" y="${T}" width="${slot.toFixed(1)}" height="${H-24-T}" data-x="${X(i).toFixed(1)}" data-tip="${esc(`${t} · O ${num(k.o[i],2)} H ${num(k.h[i],2)} L ${num(k.l[i],2)} C ${num(k.c[i],2)}${extra}`)}"/>`; }).join('');
  return svg+'</svg>';
}
/* Phases 3a and 3b: the evening Swing Lab (/swing, rules backtested on continuous stock futures, long and
   short, after charges) and a research note per stock (/research/<KEY>: Yahoo, Wikipedia, Market Lab's scoring).
   Both are built by pipeline/lab_nightly.py after the close; a stock page downloads only its own. */
const LABC={};
async function labNode(path){ const c=LABC[path]; if(c&&Date.now()-c.at<3600000) return c.d;
  try{ const d=await getJ(path); LABC[path]={d,at:Date.now()}; return d; }catch(e){ return c?.d||null; } }
const rr=v=>fin(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(2)+'R':'—';
const crn=v=>fin(v)?'₹'+Math.round(v).toLocaleString('en-IN')+' cr':'—';
function researchCard(n){
  if(!n) return `<article class="card"><h3>Research note</h3><p class="muted">No research note for this stock yet. Notes are rebuilt every evening.</p></article>`;
  const sc=Object.entries(n.scores||{}), sw=n.swot||{}, t=n.ttm||{};
  const bars=sc.map(([k,v])=>`<li><span>${esc(k)} <small class="muted">· weight ${n.weights?.[k]??''}</small></span><span class="rn-bar"><i style="width:${fin(v)?v*10:0}%"></i></span><b>${fin(v)?(+v).toFixed(1):'—'}</b></li>`).join('');
  const res=(n.results||[]).map(q=>`<tr><td>${esc(q.label)}</td><td class="r">${crn(q.income)}</td><td class="r ${cls(q.profit)}">${crn(q.profit)}</td></tr>`).join('');
  const peers=(n.peers||[]).map(p=>`<tr data-stock="${esc(p.sym)}" tabindex="0"><td>${esc(p.sym)}</td><td>${esc(p.name)}</td><td class="r">${crn(p.mcap_cr)}</td><td class="r">${fin(p.pe)?(+p.pe).toFixed(1)+'×':'—'}</td></tr>`).join('');
  const econ=(n.economy||[]).map(e=>`<li><b>${esc(e.name)}</b> <span class="muted">${esc(e.why)}</span>${e.reading&&fin(e.reading.chg3m)?(e.factor==='inr'?` · rupee ${e.reading.chg3m<0?'stronger':'weaker'} by ${Math.abs(e.reading.chg3m).toFixed(1)}% in 3 months`:` · ${fpc(e.reading.chg3m)} in 3 months`):''}${e.push===1?' <span class="pill">helping</span>':e.push===-1?' <span class="pill warn">hurting</span>':e.push===0?' <span class="pill warn">big swing</span>':''}</li>`).join('');
  const box=(k,c)=>`<div class="rn-sw ${c}"><h4>${k}</h4><ul>${(sw[k]||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>`;
  return `<article class="card rnote"><div class="row-head"><h3>Research note</h3><span class="sp"></span>${fin(n.total)?`<span class="rn-score"><b>${n.total}</b>/100 · ${esc(n.grade||'')}</span>`:''}</div>
    <p class="small muted">${esc([n.sector,n.industry,n.basic].filter(Boolean).join(' · '))}</p>
    ${(n.summary||[]).map(l=>`<p>${esc(l)}</p>`).join('')}
    ${n.wiki?.text?`<p class="small">${esc(n.wiki.text)} ${n.wiki.url?`<a href="${esc(n.wiki.url)}" target="_blank" rel="noopener">Wikipedia</a>`:''}</p>`:''}
    <div class="kpis"><div><span>Market value</span><b>${crn(n.mcap_cr)}</b></div><div><span>Price ÷ yearly profit</span><b>${fin(n.pe)?(+n.pe).toFixed(1)+'×':'—'}</b><small>${fin(n.sector_pe)?'industry ~'+(+n.sector_pe).toFixed(0)+'×':''}</small></div>
      <div><span>Profit on ₹100 of sales</span><b>${fin(t.margin)?'₹'+(+t.margin).toFixed(1):'—'}</b><small>typical ~₹${t.norm??'—'}</small></div>
      <div><span>Return on equity</span><b>${fin(n.roe)?(+n.roe).toFixed(1)+'%':'—'}</b></div><div><span>Debt ÷ equity</span><b>${n.financial?'n/a':fin(n.de)?(+n.de).toFixed(2):'—'}</b><small>${n.financial?'lenders borrow by design':''}</small></div>
      <div><span>Profit vs a year ago</span><b class="${cls(t.g_pat)}">${fpc(t.g_pat)}</b><small>latest quarter</small></div></div>
    <div class="grid2"><div><h4>How the score is made</h4><ul class="rn-scores">${bars}</ul></div>
      <div><h4>Last four quarters</h4>${res?`<div class="tblw"><table class="tbl keep"><thead><tr><th>Quarter</th><th class="r">Income</th><th class="r">Profit</th></tr></thead><tbody>${res}</tbody></table></div>`:'<p class="muted">Not available.</p>'}</div></div>
    <div class="rn-swot">${box('Strengths','s')}${box('Weaknesses','w')}${box('Opportunities','o')}${box('Threats','t')}</div>
    <div class="grid2"><div><h4>The economy around it</h4>${econ?`<ul class="rn-list">${econ}</ul>`:'<p class="muted">No outside drivers listed for this industry.</p>'}
      ${n.sector_strength&&fin(n.sector_strength.rel)?`<p class="small">Its sector over 3 months: ${fpc(n.sector_strength.sector_3m)} against Nifty ${fpc(n.sector_strength.nifty_3m)}.</p>`:''}</div>
      <div><h4>Peers among F&amp;O stocks</h4>${peers?`<div class="tblw"><table class="tbl keep"><thead><tr><th>Stock</th><th>Name</th><th class="r">Value</th><th class="r">P/E</th></tr></thead><tbody>${peers}</tbody></table></div>`:'<p class="muted">None in the same industry.</p>'}</div></div>
    <p class="small muted">Rules only: every sentence comes from a fixed rule on the numbers, nothing is written by hand. Sources: ${esc((n.sources||[]).join('; '))}. Company data fetched ${n.fetched?esc(new Date(n.fetched*1000).toLocaleDateString('en-IN',{day:'numeric',month:'short'})):'—'}. For information only; not a recommendation.</p></article>`;
}
function swingCard(s,sym){
  const today=(s?.today||[]), stats=(s?.stats||[]), trades=(s?.trades||[]);
  const sig=today.map(x=>`<li><span class="pill ${x.side==='short'?'warn':''}">${x.side==='short'?'Short':'Long'}</span> <b>${esc(x.strat)}</b> · close ${num(x.close,2)}, stop ${num(x.stop,2)} (${(+x.risk_pct).toFixed(1)}% away)
      <small class="muted">${x.oos?`· across all stocks, out of sample: ${x.oos.n} trades, average ${rr(x.oos.avg_R)}, ${x.oos.win}% won${x.holds_up?'':' · not shown to hold up'}`:'· not enough history to judge'}</small></li>`).join('');
  const top=stats.filter(r=>r[3]>=8).sort((a,b)=>b[5]-a[5]).slice(0,6).map(r=>`<tr><td>${r[0]==='short'?'Short':'Long'}</td><td>${esc(r[1])}</td><td>${esc(D.swingExits?.[r[2]]||r[2])}</td><td class="r">${r[3]}</td><td class="r">${r[4]}%</td><td class="r ${cls(r[5])}">${rr(r[5])}</td></tr>`).join('');
  return `<article class="card"><div class="row-head"><h3>Swing Lab</h3><span class="sp"></span><a class="link" href="#markets/swing">All rules →</a></div>
    ${today.length?`<p>Rules that fired on ${esc(sym)} at the last close:</p><ul class="rn-list">${sig}</ul>`:`<p class="muted">No swing rule fired on ${esc(sym)} at the last close.</p>`}
    ${top?`<h4>Best rules on ${esc(sym)} itself <small class="muted">· 8+ trades, after charges</small></h4><div class="tblw"><table class="tbl keep"><thead><tr><th>Side</th><th>Rule</th><th>Exit</th><th class="r">Trades</th><th class="r">Won</th><th class="r">Average</th></tr></thead><tbody>${top}</tbody></table></div>
      <p class="small muted">A handful of trades on one stock is mostly luck; the all-stocks results on the Swing Lab page are the better guide.</p>`:''}
    ${!s?'<p class="small muted">The Swing Lab is rebuilt every evening.</p>':''}
    <p class="small muted">Backtest on continuous futures, research only; not linked to the paper agents and not a recommendation.</p></article>`;
}
async function swingView(){
  const [sm,rd]=await Promise.all([labNode('swing/summary'),labNode('swing/radar')]);
  const head='';
  if(!sm) return head+`<div class="empty">The Swing Lab has not been published yet. It is rebuilt every evening after the close.</div>`;
  D.swingExits=sm.exits;
  const ok=(sm.rules||[]).filter(r=>r.status==='ok'), held=ok.filter(r=>r.holds_up);
  const side=S.swingSide||'all', rows=ok.filter(r=>side==='all'||r.side===side).slice(0,40);
  const ci=c=>c?`${rr(c[0])} to ${rr(c[1])}`:'—';
  const tr=rows.map(r=>`<tr><td>${r.side==='short'?'Short':'Long'}</td><td>${esc(r.strat)}</td><td>${esc(r.exit_name)}</td>
    <td class="r">${r.is.n||0}</td><td class="r ${cls(r.is.avg_R)}">${rr(r.is.avg_R)}</td><td class="r">${r.oos.n||0}</td><td class="r ${cls(r.oos.avg_R)}">${rr(r.oos.avg_R)}</td><td class="r">${fin(r.oos.win)?r.oos.win+'%':'—'}</td><td class="r small">${ci(r.oos.ci90)}</td><td>${r.holds_up?'<span class="pill">both halves</span>':''}</td></tr>`).join('');
  const radar=(rd||[]).slice().sort((a,b)=>a.sym.localeCompare(b.sym)).map(x=>`<tr data-stock="${esc(x.sym)}" tabindex="0"><td>${esc(x.sym)}</td><td>${x.side==='short'?'Short':'Long'}</td><td>${esc(x.strat)}</td><td class="r">${num(x.close,2)}</td><td class="r">${num(x.stop,2)}</td><td class="r">${(+x.risk_pct).toFixed(1)}%</td><td class="r ${cls(x.oos?.avg_R)}">${x.oos?rr(x.oos.avg_R):'—'}</td><td>${x.holds_up?'<span class="pill">held up</span>':''}</td></tr>`).join('');
  const all=sm.rules||[], L=ok.filter(r=>r.side==='long'), Sh=ok.filter(r=>r.side==='short');
  const avg=a=>a.length?a.reduce((s,r)=>s+(r.all.avg_R||0),0)/a.length:null;
  return head+`<div class="hero slim"><p class="eyebrow">Research · built ${sm.built?esc(new Date(sm.built*1000).toLocaleString('en-IN',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})):''}</p><h1>Swing Lab</h1>
    <p class="muted">Market Lab's ${new Set(all.map(r=>r.strat)).size} swing rules and ${Object.keys(sm.exits||{}).length} ways out, tested on every F&amp;O stock's futures from ${esc(day(sm.first))} ${esc((sm.first||'').slice(0,4))} to ${esc(day(sm.last))} ${esc((sm.last||'').slice(0,4))}, buying and selling short, after ${(+sm.cost_pct).toFixed(3)}% charges and slippage a round trip (plus one more for each monthly roll held through).</p></div>
    <div class="card"><h3>What the test says</h3>
      <p>${sm.trades.toLocaleString('en-IN')} trades. On average a rule lost ${rr(avg(L))} per trade buying and ${rr(avg(Sh))} selling short, after charges (1R is the distance to the stop). Only <b>${held.length}</b> of ${ok.length} rule-and-exit pairs made money in both the first ${Math.round(100*0.6)}% of the period and the rest after <b>${esc(day(sm.split))} ${esc((sm.split||'').slice(0,4))}</b>; with this many pairs tested, some will do that by luck.</p>
      <p class="small muted">The rules are fixed (nothing was tuned on this data). "Out of sample" is the later part of the period, which was not used to rank anything. The 90% range shows how far the true average could plausibly be from the one measured. Pairs with fewer than ${sm.min_trades} trades, or ${sm.min_oos} in the later part, are left out as not enough data.</p></div>
    <div class="row-head"><h2 class="sec">Rules, best later-period result first</h2><span class="sp"></span><div class="seg" role="group" aria-label="Side">${[['all','Both'],['long','Long'],['short','Short']].map(([k,l])=>`<button data-swside="${k}" aria-pressed="${side===k}">${l}</button>`).join('')}</div></div>
    <div class="card"><div class="tblw"><table class="tbl keep"><thead><tr><th>Side</th><th>Rule</th><th>Exit</th><th class="r">Trades, first part</th><th class="r">Average</th><th class="r">Trades, later part</th><th class="r">Average</th><th class="r">Won</th><th class="r">90% range</th><th></th></tr></thead><tbody>${tr}</tbody></table></div>
      <p class="small muted">Top 40 shown.</p></div>
    <h2 class="sec">Radar: rules that fired at the last close <small class="muted">· ${(rd||[]).length}</small></h2>
    <div class="card">${radar?`<div class="tblw"><table class="tbl keep"><thead><tr><th>Stock</th><th>Side</th><th>Rule</th><th class="r">Close</th><th class="r">Stop</th><th class="r">Risk</th><th class="r">Rule's later-period average</th><th></th></tr></thead><tbody>${radar}</tbody></table></div>`:'<p class="muted">Nothing fired.</p>'}
      <p class="small muted">Tap a stock for its chart, research note and its own Swing Lab history. Futures prices, adjusted at each monthly roll.</p></div>
    <p class="small"><a href="#markets/backtest">Test a rule of your own on any stock →</a></p>
    <p class="small muted">Rules, exits and indicators from Market Lab (MIT). Research only: not linked to the paper agents and not a recommendation.</p>`;
}
async function stockView(sym){
  const p=D.pulse, r=(p?.stock_oi?.rows||[]).find(x=>x.symbol===sym), sec=r?.sector||'Others', on=indOn(), tf=tfGet();
  const notesP=Promise.all([labNode(`research/${encodeURIComponent(fbk(sym))}`),labNode(`swing/sym/${encodeURIComponent(fbk(sym))}`),D.swingExits?null:labNode('swing/summary')]);
  const kf=await candles(sym);                                  // the future's 15-minute day: always, for the Today card
  let kc=kf;
  if(tf==='m5'||tf==='m15'||tf==='h1'){ kc=fromMinutes(await bars1m(sym),{m5:5,m15:15,h1:60}[tf],tf==='m5'?2:5); }
  else if(tf==='d1'){ kc=fromDaily(await dailyCandles(sym)); }
  if(kc) kc.label=TF[tf][1];
  let swCtl='';
  if(tf==='d1'&&kc){ const [,swd,smm]=await notesP, ch=swd?.chart, sel=swingPick(ch); if(smm) D.swingExits=smm.exits;
    if(ch?.rules?.length){ const cnt=ri=>(ch.t||[]).filter(t=>t[0]===ri&&t[1]>=kc.ds[0]).length;
      const opts=ch.rules.map((r,i)=>[i,r,cnt(i)]).filter(x=>x[2]>0).sort((a,b)=>b[2]-a[2]);
      if(sel!=null) kc.swing={chart:ch,rule:sel};
      const bx=sel!=null?swingBoxes(kc):[], w=bx.filter(b=>b.won).length, tot=bx.reduce((a,b)=>a+(b.R||0),0);
      swCtl=`<div class="swbar"><label>Swing Lab trades <select id="swrule"><option value="off">Off</option>${opts.map(([i,r,n])=>`<option value="${esc(r.join('|'))}" ${sel===i?'selected':''}>${esc(r[1])} · ${r[0]} · ${n} trade${n>1?'s':''}</option>`).join('')}</select></label>
        ${sel!=null?`<span class="small">${bx.length} trade${bx.length===1?'':'s'} on ${esc(sym)} in this window, ${w} won, ${rr(tot)} in total after charges · exit: ${esc(D.swingExits?.[ch.rules[sel][2]]||ch.rules[sel][2])}</span>`:`<span class="small muted">Pick a rule to see its past trades on this chart.</span>`}</div>`; } }
  const k=kf&&(kf.c||[]).length?kf:kc;                         // Today card falls back to the chart's data
  const head=`${crumbs([['Stocks','#stocks'],[sec,`#markets/sector/${encodeURIComponent(sec)}`],[sym,'']])}
    <div class="hero slim"><p class="eyebrow">Stock future · ${esc(sec)}${k?.session?` · session ${esc(day(k.session))}`:''}</p>
    <h1>${esc(sym)} ${r?`<span class="num">${num(r.last,2)}</span> <span class="pill ${r.price_chg_pct>=0?'':'warn'}">${fpc(r.price_chg_pct)}</span>`:''}</h1></div>`;
  const tfBar=`<div class="seg tfbar" role="group" aria-label="Timeframe">${Object.entries(TF).map(([key,[l]])=>`<button data-tf="${key}" aria-pressed="${tf===key}">${l}</button>`).join('')}</div>`;
  if(!k||!(k.c||[]).length){ const [note,sw]=await notesP; return head+`<div class="card chartcard">${tfBar}<div class="empty">No candles are published for ${esc(sym)} yet${tf!=='fut'?' in this timeframe':''}.</div></div><h2 class="sec">Research</h2>${researchCard(note)}${swingCard(sw,sym)}`; }
  const n=k.c.length, last=k.c[n-1], vw=(k.vwap||[]).filter(fin).slice(-1)[0], dayH=Math.max(...k.h), dayL=Math.min(...k.l), pdc=r&&fin(r.price_chg_pct)?r.last/(1+r.price_chg_pct/100):null;
  const vsV=fin(vw)?(last-vw)/vw*100:null;
  const plain=`${sym} is ${r?(r.price_chg_pct>=0?'up ':'down ')+Math.abs(r.price_chg_pct).toFixed(2)+'% today':'trading'}${fin(vsV)?`, ${vsV>=0?'above':'below'} its VWAP by ${Math.abs(vsV).toFixed(2)}%`:''}${r?.read?`, with ${READW[r.read]||r.read}`:''}.`;
  const pos52=r&&fin(r.hi52)&&fin(r.lo52)?rangeBar(r.lo52,r.hi52,r.last,`52-week low ${num(r.lo52,2)}, high ${num(r.hi52,2)}`):'';
  return head+`<p class="lead">${esc(plain)}</p>
    <div class="card chartcard"><div class="row-head"><h3>${esc({fut:'15-minute candles · future',m5:'5-minute candles',m15:'15-minute candles',h1:'Hourly candles',d1:'Daily candles'}[tf])}</h3><span class="sp"></span>${tfBar}</div>
      <div class="indbar" role="group" aria-label="Indicators">${Object.entries(IND).filter(([key])=>!(tf==='d1'&&['vwap','orb','pdc'].includes(key))).map(([key,o])=>`<button class="ichip" data-ind="${key}" aria-pressed="${on.includes(key)}"><i class="sw ${o.cls}"></i>${esc(o.label)}</button>`).join('')}</div>
      ${swCtl}${kc&&(kc.c||[]).length?candleChart(kc,r,tf==='d1'?on.filter(x=>!['vwap','orb','pdc'].includes(x)):on):`<div class="empty">No ${esc(TF[tf][0])} candles published for ${esc(sym)} yet.</div>`}
      <p class="small muted">${esc(TF[tf][1])}. Solid candles closed lower than they opened; hollow candles closed higher. Hover or tap a candle for its prices. Indicators are computed in your browser from these candles.${tf==='d1'&&(kc?.actions||[]).length?` Earlier prices adjusted for a split, bonus or demerger on ${kc.actions.map(a=>`${day(a.date)} ${a.date.slice(0,4)} (×${+(+a.factor).toFixed(4)})`).join(', ')}.`:''}${kc?.swing?' Swing Lab boxes run from entry to exit (green won, red lost); red dashes are the stop, green dashes the target where the exit has one, and the triangle marks the day the rule fired. Trades come from the futures backtest, placed on these cash candles.':''}</p></div>
    <div class="grid2">
      <article class="card"><h3>Today</h3><div class="kpis">
        <div><span>Open</span><b>${num(k.o[0],2)}</b></div><div><span>High</span><b>${num(dayH,2)}</b></div><div><span>Low</span><b>${num(dayL,2)}</b></div>
        <div><span>Previous close</span><b>${num(pdc,2)}</b></div><div><span>Gap at open</span><b class="${cls(r?.gap_pct)}">${fpc(r?.gap_pct)}</b></div><div><span>Since the open</span><b class="${cls(r?.intraday_pct)}">${fpc(r?.intraday_pct)}</b></div>
        <div><span>VWAP</span><b>${num(vw,2)}</b><small class="${cls(vsV)}">${fin(vsV)?(vsV>=0?'price above':'price below')+' by '+Math.abs(vsV).toFixed(2)+'%':''}</small></div></div></article>
      <article class="card"><h3>Positions and the year</h3><div class="kpis">
        <div><span>Open interest</span><b>${num(r?.oi)}</b></div><div><span>OI change today</span><b>${fpc(r?.oi_chg_pct)}</b></div>
        <div><span>Reading</span><b>${esc(READW[r?.read]||'—')}</b></div></div>
        ${pos52?`${pos52}<div class="ends"><span>${num(r.lo52,2)}</span><span>52-week range · ${fin(r.from_high_pct)?Math.abs(r.from_high_pct).toFixed(1)+'% below the high':''}</span><span>${num(r.hi52,2)}</span></div>`:''}</article></div>
    ${await (async()=>{ const [note,sw,sm]=await notesP; if(sm) D.swingExits=sm.exits; return `<h2 class="sec">Research</h2>${researchCard(note)}${swingCard(sw,sym)}`; })()}
    <p class="small muted">Nearest-month future, 15-minute candles from the latest session. For information only; not a recommendation.</p>`;
}
/* ---------------------------------------------------------------- MARKET: one page per question (they were eight sections of one page) */
const MPAGE={sectors:['Sectors','Which sectors lead and which lag. Open one to see its stocks.'],index:['Index levels','The levels that option positions may be defending. A model estimate.'],
  buildup:['Build-up','Where futures positions are being added or closed.'],movers:['Movers','The biggest moves today, and stocks near their 52-week highs and lows.'],
  flow:['Money flow','What the big investors did, and where money moved today.'],blocks:['Order blocks','Zones where large orders may be waiting, for the 24 most active stocks.']};
async function marketPage(k){
  const p=D.pulse; if(!p) return `<div class="empty">Market data is not published yet.</div>`;
  const rows=(p.stock_oi?.rows||[]).filter(r=>fin(r.price_chg_pct));
  const body=k==='sectors'?sectorBars(p.sectors):k==='index'?await positioning():k==='buildup'?positions(p.stock_oi,rows)+oiTable(p.stock_oi)
    :k==='movers'?`<div class="grid2">${movers(rows,'price_chg_pct',1,'Top gainers','% change from yesterday’s close')}${movers(rows,'price_chg_pct',-1,'Top losers','% change from yesterday’s close')}</div><h2 class="sec">52-week highs and lows</h2><div class="grid2">${card52(rows,'hi')}${card52(rows,'lo')}</div><p class="muted small">The 52-week range comes from NSE's daily files and is not adjusted for splits or bonuses.</p>`
    :k==='flow'?flows(p):orderBlocks(p.order_blocks);
  return `<div class="hero slim"><p class="eyebrow">${esc(day(p.session))}${p.generated?' · updated '+esc(hhmm(p.generated))+' IST':''}</p><h1>${MPAGE[k][0]}</h1><p class="muted">${MPAGE[k][1]}</p></div>${body}<p class="muted small">For information only; not a recommendation.</p>`;
}
/* the overview's tiles: one number from each page, and the way in */
async function marketTiles(p){
  const s=(p.sectors?.sectors||[]).filter(x=>fin(x.chg_pct)).sort((a,b)=>b.chg_pct-a.chg_pct), rows=(p.stock_oi?.rows||[]).filter(r=>fin(r.price_chg_pct)).sort((a,b)=>b.price_chg_pct-a.price_chg_pct), c=p.stock_oi?.counts||{}, f=p.fii_dii?.cash||{}, fl=p.flow;
  let g=null; try{ const ch=await chainAll(), e=chainExps(ch,'NIFTY')[0]; g=e&&gexOf(e); }catch(e){}
  const t=(k,big,small)=>`<a class="card mtile" href="#markets/${k}"><span class="muted">${MPAGE[k][0]}</span><b>${big}</b><small class="muted">${small}</small></a>`, mv=(n,v)=>`${esc(n)} <i class="${cls(v)}">${fpc(v)}</i>`;
  return `<h2 class="sec">Look closer</h2><div class="grid3">
    ${s.length?t('sectors',mv(s[0].sector,s[0].chg_pct),`Weakest: ${mv(s[s.length-1].sector,s[s.length-1].chg_pct)}`):''}
    ${g?t('index',`NIFTY ${num(g.putWall)} to ${num(g.callWall)}`,'Between the put wall and the call wall'):''}
    ${t('buildup',`${c['long buildup']||0} buying, ${c['short buildup']||0} selling`,'Stocks with fresh futures positions')}
    ${rows.length?t('movers',mv(rows[0].symbol,rows[0].price_chg_pct),`Biggest fall: ${mv(rows[rows.length-1].symbol,rows[rows.length-1].price_chg_pct)}`):''}
    ${t('flow',f.fii?`Foreign <i class="${cls(f.fii.net_cr)}">${cr(f.fii.net_cr)}</i>`:'Money flow',f.dii?`Domestic ${cr(f.dii.net_cr)}, ${esc(day(p.fii_dii.date))}`:'')}
    ${t('blocks',`${(p.order_blocks||[]).length} stocks`,'The most active, with their price zones')}</div>`;
}
/* ---------------------------------------------------------------- STOCKS: find one of the F&O stocks */
const STK={q:'',sec:'',read:'',by:'symbol',dir:1};
const READS=[['long buildup','Buyers adding'],['short buildup','Sellers adding'],['short covering','Sellers exiting'],['long unwinding','Buyers exiting'],['neutral','Little change']];
function stockRows(){
  const q=STK.q.trim().toUpperCase(), k=STK.by, v=r=>k==='symbol'||k==='sector'?String(r[k]||''):(fin(r[k])?+r[k]:-1e9);
  return (D.pulse?.stock_oi?.rows||[]).filter(r=>(!q||r.symbol.includes(q))&&(!STK.sec||r.sector===STK.sec)&&(!STK.read||r.read===STK.read)).sort((a,b)=>{ const x=v(a),y=v(b); return (x<y?-1:x>y?1:0)*STK.dir||(a.symbol<b.symbol?-1:1); });
}
const stockTrs=()=>stockRows().map(r=>`<tr data-stock="${esc(r.symbol)}" tabindex="0"><td><b>${esc(r.symbol)}</b></td><td>${esc(r.sector||'Others')}</td><td class="r">${num(r.last,2)}</td><td class="r ${cls(r.price_chg_pct)}">${fpc(r.price_chg_pct)}</td><td class="r">${fpc(r.oi_chg_pct)}</td><td>${esc((READS.find(x=>x[0]===r.read)||['','—'])[1])}</td><td class="r">${fin(r.from_high_pct)?Math.abs(r.from_high_pct).toFixed(1)+'%':'—'}</td></tr>`).join('')||`<tr><td colspan="7" class="muted">No stock matches. Clear a filter to see more.</td></tr>`;
async function stocksView(){
  if(location.hash.startsWith('#stocks/odds')) await tmIndex();
  if(location.hash.startsWith('#stocks/odds')) return `<div class="hero slim"><h1>Breakout odds</h1><p class="muted">The Time Machine replays the rest of the day thousands of times from a stock's own history.</p></div>${tmSection()}${tmExplorer()}`;
  const p=D.pulse, all=p?.stock_oi?.rows||[]; if(!all.length) return `<div class="empty">Stock data is not published yet.</div>`;
  const secs=[...new Set(all.map(r=>r.sector||'Others'))].sort(), o=(v,l,s)=>`<option value="${esc(v)}" ${v===s?'selected':''}>${esc(l)}</option>`;
  const H=[['symbol','Stock'],['sector','Sector'],['last','Price','r'],['price_chg_pct','Today','r'],['oi_chg_pct','Open interest','r'],['read','Positions'],['from_high_pct','Below 52-week high','r']];
  return `<div class="hero slim"><p class="eyebrow">${esc(day(p.session))}${p.generated?' · updated '+esc(hhmm(p.generated))+' IST':''}</p><h1>All F&amp;O stocks</h1><p class="muted">Open a stock for its chart, company note and strategy signals.</p></div>
    <div class="stkbar"><input id="stk-q" type="search" placeholder="Find a stock" aria-label="Find a stock" value="${esc(STK.q)}" autocomplete="off"><select id="stk-sec" aria-label="Sector">${o('','All sectors',STK.sec)}${secs.map(s=>o(s,s,STK.sec)).join('')}</select><select id="stk-read" aria-label="Positions">${o('','Any positions',STK.read)}${READS.map(([v,l])=>o(v,l,STK.read)).join('')}</select><span class="muted" id="stk-n">${stockRows().length} stocks</span></div>
    <div class="card"><div class="tblw"><table class="tbl stk"><thead><tr>${H.map(([k,l,c])=>k==='read'?`<th>${l}</th>`:`<th class="${c||''}" aria-sort="${STK.by===k?(STK.dir>0?'ascending':'descending'):'none'}"><button data-stksort="${k}">${l}${STK.by===k?(STK.dir>0?' ▲':' ▼'):''}</button></th>`).join('')}</tr></thead><tbody id="stk-rows">${stockTrs()}</tbody></table></div></div>`;
}
function bindStocks(){
  const q=$('#stk-q'); if(!q) return;
  const fill=()=>{ $('#stk-rows').innerHTML=stockTrs(); $('#stk-n').textContent=`${stockRows().length} stocks`; openRows(); };
  const openRows=()=>$$('#stk-rows [data-stock]').forEach(el=>{ const go=()=>{ location.hash='#markets/stock/'+encodeURIComponent(el.dataset.stock); }; el.onclick=go; el.onkeydown=e=>{ if(e.key==='Enter') go(); }; });
  q.oninput=()=>{ STK.q=q.value; fill(); }; q.onkeydown=e=>{ if(e.key==='Enter'){ const r=stockRows()[0]; if(r) location.hash='#markets/stock/'+encodeURIComponent(r.symbol); } };
  $('#stk-sec').onchange=e=>{ STK.sec=e.target.value; fill(); }; $('#stk-read').onchange=e=>{ STK.read=e.target.value; fill(); };
  $$('[data-stksort]').forEach(b=>b.onclick=()=>{ const k=b.dataset.stksort; if(STK.by===k) STK.dir*=-1; else{ STK.by=k; STK.dir=k==='symbol'||k==='sector'?1:-1; } paint(); });
}
async function markets(){
  const sub=location.hash.slice(1).split('/');
  if(sub[1]==='sector'&&sub[2]) return sectorView(decodeURIComponent(sub[2]));
  if(sub[1]==='stock'&&sub[2]) return await stockView(decodeURIComponent(sub[2]));
  if(sub[1]==='swing') return await swingView();
  if(MPAGE[sub[1]]) return await marketPage(sub[1]);
  if(sub[1]==='strategies') return window.stratView?await window.stratView():`<div class="empty">The strategies page did not load. Reload the page.</div>`;
  if(sub[1]==='backtest') return window.btView?await window.btView():`<div class="empty">The backtest page did not load. Reload the page.</div>`;
  const p=D.pulse; if(!p) return `<div class="empty">Market data is not published yet.</div>`;
  return `<div class="hero slim"><p class="eyebrow">${esc(day(p.session))}${p.generated?' · updated '+esc(hhmm(p.generated))+' IST':''}</p><h1>Market overview</h1>
    <p class="muted">How the market feels right now, and where to look next.</p></div>
    ${glance(p)}${await marketTiles(p)}
    <div class="card cta"><div><b>Smart Money</b><p class="muted">Every F&amp;O stock on one live screen, with replay of past days.</p></div><a class="btn" href="ml/smart.html">Open Smart Money</a></div>
    <p class="muted small">Nearest-month stock futures and NSE cash-market data. For information only; not a recommendation.</p>`;
}

/* ---------------------------------------------------------------- REPLAY (recorded events, not a simulation) */
const STEP_ORDER={oa:['scheduler','1-market-data','2-direction','3-volatility','4-range','5-view','6-strategy-selection','7-card-choice','8-entry-intraday','8-entry-hold','9-position-monitor','10-paper-exit'],
  sf:['scheduler','1-market-regime','2-sector-ranking','3-stock-screening','4-desk-verification','5-futures-entry','paper_broker','6-position-monitor','7-paper-exit','notifier']};
function replayChoices(){
  const out=[];
  for(const w of (D.desk?.workflows||[]).filter(x=>x.id.startsWith('oa-')||x.id==='sf-intraday')){
    for(const r of (w.runs||[]).filter(r=>r.detail).slice(0,8)) out.push({wf:w.id, und:w.market, r});
  }
  out.sort((a,b)=>(b.r.has_trade-a.r.has_trade)||String(b.r.started).localeCompare(String(a.r.started)));
  return out.slice(0,12);
}
async function replayView(){
  const parts=(location.hash.slice(1).split('/'));
  const id=parts[1]?decodeURIComponent(parts[1]):null, wfid=parts[2]||null;
  const choices=replayChoices();
  const pick=id?{wf:wfid,r:{run_id:id}}:choices[0];
  const list=`<div class="choices">${choices.map(c=>`<a class="chip ${pick&&c.r.run_id===pick.r.run_id?'on':''}" href="#replay/${encodeURIComponent(c.r.run_id)}/${c.wf}">${esc(NAME[c.und]||c.und)} · ${esc(when(c.r.started))}${c.r.has_trade?' · trade':''}</a>`).join('')}</div>`;
  if(!pick) return `<div class="empty">No recorded runs to replay yet.</div>`;
  const d=await run(pick.r.run_id); if(!d) return list+`<div class="empty">Could not load this run.</div>`;
  const kind=d.workflow.split('-')[0]; const w=wf(d.workflow);
  const order=(STEP_ORDER[kind]||[]).filter(a=>(w?.agents||[]).some(x=>x.id===a));
  const tl=(d.timeline||[]).filter(t=>t.agent&&t.at).map(t=>({agent:t.agent, at:t.at, text:callSentence(t)}));
  S.replay={d,order,tl,i:0,timer:null};
  return `<div class="hero slim"><p class="eyebrow">Replay of recorded events · ${esc(NAME[d.market]||d.market)} · ${esc(when(d.started))}</p>
     <h1>Watch how the agents decided</h1><p class="muted">Every step below happened and was recorded. Nothing is simulated.</p>
     <div class="actions"><a class="btn" href="ml/smart.html?replay=latest">▶ Market tape replay: every F&amp;O stock, any of the last 60 days →</a></div></div>
    ${list}
    <div class="replay card"><div class="steps" id="steps">${order.map((a,i)=>`<div class="step" data-a="${esc(a)}"><span class="n">${i+1}</span><b>${esc((w?.agents||[]).find(x=>x.id===a)?.name||a)}</b><small>${esc(AGENT_PLAIN[a]||'')}</small><em></em></div>`).join('')}</div>
      <div class="narr" id="narr" aria-live="polite">Press play to watch ${tl.length} recorded steps.</div>
      <div class="actions"><button class="btn primary" id="rp-play">▶ Play</button><button class="btn" id="rp-step">Next step</button><button class="btn" id="rp-reset">Restart</button></div>
      <div class="outcome muted">${d.trade?esc(`${d.trade.label||d.trade.contract} · ${String(d.trade.status).toLowerCase()==='open'?'open':'result '+srs(d.trade.net_pnl)}`):esc('No trade: '+stopSentence(d.outcome_reason))}</div></div>`;
}
function replayStep(){
  const R=S.replay; if(!R||R.i>=R.tl.length){ stopReplay(); return false; }
  const t=R.tl[R.i++]; const el=$(`.step[data-a="${CSS.escape(t.agent)}"]`,$('#steps'));
  $$('.step.now').forEach(x=>x.classList.remove('now'));
  if(el){ el.classList.add('done','now'); const em=$('em',el); if(em) em.textContent=t.text; }
  $('#narr').innerHTML=`<time>${esc(hhmm(t.at))}</time> <b>${esc((wf(R.d.workflow)?.agents||[]).find(x=>x.id===t.agent)?.name||t.agent)}</b> ${esc(t.text)}`;
  if(R.i>=R.tl.length){ $('#narr').innerHTML+=` <span class="muted">— end of the recorded run.</span>`; stopReplay(); }
  return true;
}
function stopReplay(){ const R=S.replay; if(R&&R.timer){ clearInterval(R.timer); R.timer=null; } const b=$('#rp-play'); if(b) b.textContent='▶ Play'; }

/* ---------------------------------------------------------------- TRADES */
async function trades(){
  const rows=[];
  for(const u of ['NIFTY','BANKNIFTY','SENSEX']){
    const w=wf(`oa-${u}`);
    for(const r of (w?.runs||[]).filter(r=>r.has_trade&&r.detail).slice(0,10)){
      const d=await run(r.run_id); for(const t of (d?.trades||[])) rows.push({src:'Options bot',und:u,t,run:r.run_id,wf:w.id});
    }
  }
  const sf=wf('sf-intraday');
  for(const r of (sf?.runs||[]).filter(r=>r.has_trade&&r.detail).slice(0,10)){ const d=await run(r.run_id); if(d?.trade) rows.push({src:'Stock futures',und:'STOCKS',t:d.trade,run:r.run_id,wf:'sf-intraday'}); }
  const old=[]; for(const b of ['intraday','hold']) for(const t of (D.book?.books?.[b]?.recent||[])) old.push(Object.assign({book:b},t));
  rows.sort((a,b)=>String(b.t.opened).localeCompare(String(a.t.opened)));
  const open=rows.filter(x=>String(x.t.status).toLowerCase()==='open');
  const card=x=>{const t=x.t, o=String(t.status).toLowerCase()==='open', p=o?(t.mark?.pnl_rs??t.mtm):t.net_pnl;
    return `<article class="trade"><div><b>${esc(x.und==='STOCKS'?t.contract:NAME[x.und])}</b> <span class="muted">${esc(t.label||'')}${t.book?` · ${t.book==='hold'?'hold':'day trade'}`:''}</span>
      <p>${esc(x.und==='STOCKS'?`${t.direction==='LONG'?'Bought':'Sold'} ${t.lots} lot of ${t.contract}.`:tradeSentence(t,x.und))}</p>
      <small class="muted">${esc(when(t.opened))}${o?' · open':` · ${exitWord(t.exit_reason)}`}</small></div>
      <div class="pnl ${cls(p)}">${srs(p)}<small>${o?'open, paper':'after costs'}</small></div>
      <a class="link" href="#replay/${encodeURIComponent(x.run)}/${x.wf}">Replay →</a></article>`;};
  return `<div class="hero slim"><h1>Trades</h1><p class="muted">Every paper trade the bots took, with what it bets on in plain words.</p></div>
    <h2 class="sec">Open now</h2>${open.length?open.map(card).join(''):'<p class="muted">No open positions.</p>'}
    <h2 class="sec">Recent</h2>${rows.filter(x=>!open.includes(x)).map(card).join('')||'<p class="muted">No closed trades in the published window yet.</p>'}
    ${old.length?`<h2 class="sec">Options paper book (same rules, longer history)</h2><div class="table"><table><thead><tr><th>Date</th><th>Index</th><th>Strategy</th><th>Book</th><th>Exit</th><th>Result</th></tr></thead><tbody>${
      old.sort((a,b)=>String(b.closed||b.opened||b.date).localeCompare(String(a.closed||a.opened||a.date))).slice(0,20).map(t=>`<tr><td>${esc(day(t.date||t.opened))}</td><td>${esc(NAME[t.underlying]||t.underlying)}</td><td>${esc(t.label)}</td><td>${t.book==='hold'?'Hold':'Day'}</td><td>${esc(exitWord(t.exit_reason)||'open')}</td><td class="${cls(t.pnl_rs)}">${srs(t.pnl_rs)}</td></tr>`).join('')}</tbody></table></div>`:''}`;
}

/* ---------------------------------------------------------------- TIME MACHINE (odds before entry) */
/* one decimal near the ends, so 99.65% never reads as 100% beside a 0.4% */
const pc1=v=>fin(v)?((v>0&&v<0.1)||(v>0.9&&v<1)?(Math.floor(v*1000)/10).toFixed(1):Math.round(v*100))+'%':'—';
const sideWord=s=>s==='SHORT'?'Short':'Long';
function tmOdds(m,compact){
  const seg=[['up','Target first',m.p_target],...(fin(m.p_lock)?[['lock','Profit locked',m.p_lock]]:[]),['down','Stop first',m.p_stop],['sideways',`Still open at ${m.time_exit||'15:15'}`,m.p_neither]];
  return `<div class="odds${compact?' compact':''}" role="img" aria-label="${esc(seg.map(s=>`${s[1]} ${pc1(s[2])}`).join(', '))}">
    <div class="odds-bar">${seg.filter(s=>s[2]>0).map(s=>`<span class="o-${s[0]}" style="flex:${(+s[2]).toFixed(4)}" data-tip="${esc(s[1])}: ${pc1(s[2])}"></span>`).join('')}</div>
    <div class="odds-key">${seg.map(s=>`<span><i class="o-${s[0]}"></i>${esc(s[1])} <b>${pc1(s[2])}</b></span>`).join('')}</div></div>`;
}
/* the fan of 2,000 replayed paths (5-95% and 25-75% bands, median), with the stop, the target and what really happened */
function tmChart(c){
  const m=c.mc, b=m.bands||[], t=m.band_times||[]; if(b.length<2) return '';
  const act=[c.entry,...(c.actual_after_entry||[])].slice(0,b.length);
  const W=320,H=150,L=4,R=4,T=14,B=18;
  const vals=[...b.flat(),c.stop,c.target,...act]; const lo=Math.min(...vals), hi=Math.max(...vals), pad=(hi-lo)*0.06||1;
  const X=scale(0,b.length-1,L,W-R), Y=scale(lo-pad,hi+pad,H-B,T); const xs=b.map((_,i)=>X(i));
  const band=(a,z)=>`M${b.map((r,i)=>P(xs[i],Y(r[a]))).join(' L')} L${b.map((r,i)=>P(xs[i],Y(r[z]))).reverse().join(' L')} Z`;
  /* labels sit above their line, unless that would leave the top of the chart */
  const ref=(v,cl,lbl)=>`<line x1="${L}" x2="${W-R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="v-ref ${cl}"/><text x="${W-R}" y="${(Y(v)<T+12?Y(v)+12:Y(v)-4).toFixed(1)}" text-anchor="end" class="v-lbl">${lbl} ${num(v,2)}</text>`;
  const tips=b.map((r,i)=>`${t[i]||''} · middle ${num(r[2],2)} · 5-95% ${num(r[0],2)} to ${num(r[4],2)}${fin(act[i])?` · actual ${num(act[i],2)}`:''}`);
  return `<figure class="viz"><figcaption>${num(m.band_paths||2000)} replayed paths <span class="muted">· shaded: middle 50% and 90%</span></figcaption>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Replayed price paths from ${num(c.entry,2)}: by ${esc(t[t.length-1]||'')} the middle path is ${num(b[b.length-1][2],2)}, stop ${num(c.stop,2)}, target ${num(c.target,2)}">
    <path d="${band(0,4)}" class="tm-b90"/><path d="${band(1,3)}" class="tm-b50"/>
    <path d="M${b.map((r,i)=>P(xs[i],Y(r[2]))).join(' L')}" class="v-line"/>
    ${act.length>1?`<path d="M${act.map((v,i)=>P(xs[i],Y(v))).join(' L')}" class="tm-actual"/>`:''}
    ${ref(c.target,'v-ref-up','Target')}${ref(c.stop,'v-ref-down','Stop')}
    <text x="${L}" y="${H-4}" class="v-lbl">${esc(c.entry_time)}</text><text x="${W-R}" y="${H-4}" text-anchor="end" class="v-lbl">${esc(t[t.length-1]||'')}</text>
    <line class="v-xh" x1="0" x2="0" y1="${T}" y2="${H-B}"/>${cols(xs,tips,0,H-B,T)}</svg>
    <div class="odds-key"><span><i class="tm-k-mid"></i>Middle replay</span>${act.length>1?'<span><i class="tm-k-act"></i>What really happened</span>':''}</div></figure>`;
}
function tmHistory(h){
  if(!h||!h.triggered) return `<p class="small muted">The same rule never fired in its last ${h?.sessions||0} sessions.</p>`;
  return `<p class="small"><b>Same rule, its last ${h.sessions} sessions:</b> fired ${h.triggered} times: ${h.target} reached the target, ${fin(h.lock)?`${h.lock} were closed by the profit lock, `:''}${h.stop} the stop, ${h.time_exit} were closed at 15:15${fin(h.avg_R)?`; average ${h.avg_R>0?'+':'−'}${Math.abs(h.avg_R).toFixed(2)}R`:''}.${h.stop_cap_rejected?` ${h.stop_cap_rejected} more had a stop beyond the cap and would have been skipped.`:''}</p>`;
}
function tmActual(c){
  const a=c.actual; if(!a) return '';
  const r=fin(a.R)?` (${a.R>0?'+':a.R<0?'−':''}${Math.abs(a.R).toFixed(2)}R)`:'';
  const txt={stop:`hit the stop at ${a.time}`,target:`reached the target at ${a.time}`,lock:`closed by the profit lock at ${num(a.price,2)} at ${a.time}`,
    time_exit:`neither; closed at ${num(a.price,2)} at ${a.time}`,in_progress:'still running, no stop or target yet'}[a.outcome]||a.outcome;
  return `<p class="small"><b>What really happened:</b> ${esc(txt)}${r}. <span class="muted">One day is one draw, not proof either way.</span></p>`;
}
function tmCard(c){
  const v=c.verdict||{}, m=c.mc, cross=c.side==='SHORT'?'below':'above';
  const agent=c.scan_id?`<p class="small muted">Ranked #${(c.rank??0)+1} by the screening agent at ${esc(hhmm(c.scanned_at))}${c.sector?` · ${esc(c.sector)}`:''}${c.entered?' · <b class="tm-entered">the agents entered this scan</b>':''}</p>`:'';
  return `<article class="card tm-card"><header><h3>${esc(c.symbol)}</h3><span class="pill">${sideWord(c.side)}</span><span class="sp"></span><span class="pill tm-${esc(v.tone||'flat')}">${esc(v.head||'')}</span></header>
    <p class="small">Closed ${cross} its opening range (${num(c.opening_range.low,2)} to ${num(c.opening_range.high,2)}) at ${esc(c.entry_time)}. Entry ${num(c.entry,2)}, stop ${num(c.stop,2)} (${num(c.risk_pct,2)}% away), target ${num(c.target,2)} (2R), out by ${esc(m.time_exit||'15:15')}.</p>
    ${agent}${tmOdds(m)}${tmChart(c)}${tmActual(c)}${tmHistory(c.history)}
    <p class="small muted">${esc(v.line||'')}${(v.notes||[]).map(n=>' '+esc(n)).join('')}</p></article>`;
}
/* ---- explorer: every stock future and NIFTY / BANKNIFTY / SENSEX, one card at a time ----
   /timemachine/index (one row per symbol) loads with the Trades tab; /timemachine/sym/<KEY>
   (one card) loads when a symbol is picked. Locally, tm/index.json and tm/sym/<KEY>.json. */
const TMX={index:null,at:0,sym:{}};
const tmKey=s=>String(s).replace(/[^A-Za-z0-9_-]/g,'_');
async function tmGet(fb,local){ const v=await getJ(fb).catch(()=>null); if(v) return v;
  try{ const r=await fetch(local,{cache:'no-store'}); return r.ok?await r.json():null; }catch(e){ return null; } }
async function tmIndex(){ if(TMX.index&&Date.now()-TMX.at<60000) return TMX.index;
  const v=await tmGet('timemachine/index','tm/index.json'); if(v&&Array.isArray(v.rows)){ TMX.index=v; TMX.at=Date.now(); } return TMX.index; }
async function tmSym(sym){ const k=tmKey(sym), c=TMX.sym[k]; if(c&&Date.now()-c.at<60000) return c.d;
  const d=await tmGet(`timemachine/sym/${k}`,`tm/sym/${k}.json`); if(d) TMX.sym[k]={d,at:Date.now()}; return d; }
const IDX_NAME={NIFTY:'NIFTY 50',BANKNIFTY:'BANK NIFTY',SENSEX:'SENSEX'};
const STATUS_WORD={breakout:'Broke out',no_breakout:'No breakout',capped:'Stop beyond cap',no_data:'No bars today'};
function tmQuiet(d){
  const pill={no_breakout:'',capped:'warn',no_data:'warn'}[d.status]||'';
  const why={no_breakout:`It has not closed beyond its opening range${d.opening_range?` (${num(d.opening_range.low,2)} to ${num(d.opening_range.high,2)})`:''} by ${esc(d.last_time&&d.last_time<'15:15'?d.last_time:'15:15')}, so there is no trade to replay today.`,
    capped:'It broke out, but the stop at the far edge of the range is more than 2.5% away, so the agents would skip it.',
    no_data:'No bars for this session yet.'}[d.status]||esc(d.reason||'');
  return `<article class="card tm-card"><header><h3>${esc(IDX_NAME[d.symbol]||d.symbol)}</h3>${d.kind==='index'?'<span class="pill">Index</span>':''}<span class="sp"></span><span class="pill ${pill}">${esc(STATUS_WORD[d.status]||d.status)}</span></header>
    <p class="small">${why}${fin(d.last_price)?` Last ${num(d.last_price,2)} at ${esc(d.last_time)}.`:''}</p>
    ${tmHistory(d.history)}
    <p class="small muted">${d.status==='capped'?'No replay: the agents would not take this trade.':'The replay runs once it breaks out.'} The history above is the same rule on its own last ${d.pool_sessions||d.history?.sessions||0} sessions.</p></article>`;
}
function tmPicked(d){
  if(!d) return '<div class="empty">Could not load that one. Try again in a minute.</div>';
  const note=d.kind==='index'?`<p class="small muted">The agents trade stock futures, not the index. This applies the same breakout rule to ${esc(IDX_NAME[d.symbol]||d.symbol)} itself, without the VWAP check (an index has no volume).</p>`:'';
  return (d.status==='breakout'?tmCard(Object.assign({},d,{symbol:IDX_NAME[d.symbol]||d.symbol})):tmQuiet(d))+note;
}
function tmRows(){
  const ix=TMX.index; if(!ix) return [];
  const q=(S.tmQ||'').trim().toUpperCase(), f=S.tmFilter||'all', so=S.tmSort||'odds';
  let rows=ix.rows.filter(r=>(!q||r.symbol.includes(q)||(IDX_NAME[r.symbol]||'').includes(q))&&
    (f==='all'||(f==='breakout'&&r.status==='breakout')||(f==='long'&&r.side==='LONG')||(f==='short'&&r.side==='SHORT')||(f==='index'&&r.kind==='index')));
  const hit=r=>r.h_fired?r.h_target/r.h_fired:-1;
  const key={odds:r=>r.status==='breakout'?r.p_target:-1,hist:hit,az:null}[so];
  rows=rows.slice().sort((a,b)=>key?(key(b)-key(a))||a.symbol.localeCompare(b.symbol):(a.kind===b.kind?a.symbol.localeCompare(b.symbol):a.kind==='index'?-1:1));
  return rows;
}
function tmList(){
  const rows=tmRows(), all=S.more.tmAll, show=all?rows:rows.slice(0,25);
  if(!rows.length) return '<p class="muted">Nothing matches.</p>';
  return `<div class="table"><table class="tmx-table"><thead><tr><th>Symbol</th><th>Today</th><th>Target first</th><th>Profit locked</th><th>Stop first</th><th>Open at 15:15</th><th>History: target / fired</th></tr></thead><tbody>${
    show.map(r=>`<tr data-tmpick="${esc(r.symbol)}" tabindex="0" class="${S.tmPick===r.symbol?'on':''}"><td><b>${esc(IDX_NAME[r.symbol]||r.symbol)}</b>${r.kind==='index'?' <span class="pill">Index</span>':''}</td>
      <td>${r.status==='breakout'?`${sideWord(r.side)} ${esc(r.entry_time)}`:`<span class="muted">${esc(STATUS_WORD[r.status]||r.status)}</span>`}</td>
      <td>${r.status==='breakout'?pc1(r.p_target):'—'}</td><td>${r.status==='breakout'&&fin(r.p_lock)?pc1(r.p_lock):'—'}</td><td>${r.status==='breakout'?pc1(r.p_stop):'—'}</td><td>${r.status==='breakout'?pc1(r.p_neither):'—'}</td>
      <td>${fin(r.h_fired)?`${r.h_target} / ${r.h_fired}`:'—'}</td></tr>`).join('')}</tbody></table></div>
    ${rows.length>25?`<button class="link" data-more="tmAll">${all?'Show fewer':`Show all ${rows.length}`}</button>`:''}`;
}
function tmExplorer(){
  const ix=TMX.index; if(!ix) return '';
  const demo=String(ix.source||'').includes('demo'), f=S.tmFilter||'all', so=S.tmSort||'odds';
  const chip=(k,l)=>`<button class="chip${f===k?' on':''}" data-tmfilter="${k}">${l}</button>`;
  return `<h2 class="sec" id="tm-explore">Time Machine: any stock future or index <span class="pill ${demo?'warn':'live'}">${demo?'Local demo':'Live'}</span></h2>
    <p class="muted">${esc(day(ix.date))}: ${ix.counts?.symbols||ix.rows.length} symbols, ${ix.counts?.breakouts||0} broke out of their opening range. Pick one to see its odds; every symbol shows how the same rule did on its own recent sessions.${demo?'':` Updated ${esc(hhmm(ix.created_at))} IST, about every 12 minutes.`}</p>
    <div class="tmx-bar">
      ${Object.keys(IDX_NAME).map(s=>`<button class="chip${S.tmPick===s?' on':''}" data-tmpick="${s}">${IDX_NAME[s]}</button>`).join('')}
      <input id="tmx-q" list="tmx-names" placeholder="Search a stock, e.g. RELIANCE" value="${esc(S.tmQ||'')}" aria-label="Search a stock future" autocomplete="off">
      <datalist id="tmx-names">${ix.rows.map(r=>`<option value="${esc(r.symbol)}">`).join('')}</datalist>
    </div>
    <div class="tmx-bar">${chip('all','All')}${chip('breakout','Broke out')}${chip('long','Long')}${chip('short','Short')}${chip('index','Indices')}
      <span class="sp"></span><label class="small muted">Sort <select id="tmx-sort"><option value="odds"${so==='odds'?' selected':''}>Target first today</option><option value="hist"${so==='hist'?' selected':''}>History hit rate</option><option value="az"${so==='az'?' selected':''}>A to Z</option></select></label></div>
    <div id="tmx-card">${S.tmPick?'<div class="empty">Loading…</div>':'<p class="muted small">Tap a row or an index to open its card.</p>'}</div>
    <div id="tmx-list">${tmList()}</div>`;
}
async function tmPick(sym,scroll=true){
  S.tmPick=sym; const box=$('#tmx-card'); if(!box) return;
  $$('[data-tmpick]').forEach(x=>x.classList.toggle('on',x.dataset.tmpick===sym));
  if(scroll) box.innerHTML='<div class="empty">Loading…</div>';
  const d=await tmSym(sym); if(S.tmPick!==sym||!box.isConnected) return;
  box.innerHTML=tmPicked(d);
  if(scroll) box.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'nearest'});
}
function tmRelist(){ const w=$('#tmx-list'); if(w){ w.innerHTML=tmList(); bindTM(w); } }
function bindTM(root){
  $$('[data-tmpick]',root).forEach(el=>{ el.onclick=()=>tmPick(el.dataset.tmpick); el.onkeydown=e=>{ if(e.key==='Enter'){ e.preventDefault(); tmPick(el.dataset.tmpick); } }; });
  $$('[data-more="tmAll"]',root).forEach(b=>b.onclick=()=>{ S.more.tmAll=!S.more.tmAll; tmRelist(); });
}

/* one line on Today's stock-futures card: the latest replayed candidate's odds, linking to the full cards */
function tmTodayLine(){
  const d=D.tm, c=d?.candidates?.[0]; if(!c||String(d.source||'').includes('demo')) return '';
  return `<p class="small"><b>Time Machine:</b> ${esc(c.symbol)} ${sideWord(c.side).toLowerCase()} at ${esc(c.entry_time)}: target first ${pc1(c.mc.p_target)},${fin(c.mc.p_lock)?` profit locked ${pc1(c.mc.p_lock)},`:''} stop first ${pc1(c.mc.p_stop)}, still open at 15:15 ${pc1(c.mc.p_neither)}. <a class="link" href="#trades">All ${d.candidates.length} →</a></p>`;
}
function tmSection(){
  const d=D.tm; if(!d||!Array.isArray(d.candidates)) return '';
  const cs=d.candidates, top=cs.slice(0,4), rest=cs.slice(4), demo=String(d.source||'').includes('demo');
  return `<h2 class="sec">Time Machine: the odds before entry <span class="pill ${demo?'warn':'live'}">${demo?'Local demo':'Live'}</span></h2>
    <p class="muted">For each ${demo?'breakout':'candidate the agents shortlisted'}, the rest of the session replayed ${num(cs[0]?.mc?.replays||10000)} times from the stock's own last ${cs[0]?.mc?.pool_sessions||60} sessions, plus the same rule on every one of those days. ${esc(day(d.date))}: ${demo?`${cs.length} breakout${cs.length===1?'':'s'} out of ${d.scanned} stocks scanned`:`${cs.length} candidate${cs.length===1?'':'s'} replayed`}. ${demo?'':'Advisory only: it never changes what the agents do. '}A simulation, not a prediction.</p>
    ${cs.length?`<div class="grid2">${top.map(tmCard).join('')}</div>`:'<p class="muted">No breakouts to replay for this session.</p>'}
    ${rest.length?`<div class="table" style="margin-top:12px"><table><thead><tr><th>Stock</th><th>Side</th><th>Entry</th><th>Target first</th><th>Profit locked</th><th>Stop first</th><th>Open at 15:15</th><th>History (target / fired)</th><th>Verdict</th></tr></thead><tbody>${
      rest.map(c=>`<tr><td><b>${esc(c.symbol)}</b>${c.entered?' <span class="pill live">entered</span>':''}</td><td>${sideWord(c.side)}</td><td>${esc(c.entry_time)} · ${num(c.entry,2)}</td><td>${pc1(c.mc.p_target)}</td><td>${fin(c.mc.p_lock)?pc1(c.mc.p_lock):'—'}</td><td>${pc1(c.mc.p_stop)}</td><td>${pc1(c.mc.p_neither)}</td><td>${c.history.target} / ${c.history.triggered}</td><td>${esc(c.verdict.head)}</td></tr>`).join('')}</tbody></table></div>`:''}
    ${(d.skipped||[]).length?`<details class="small muted" style="margin-top:8px"><summary>${d.skipped.length} stock${d.skipped.length===1?'':'s'} not replayed</summary><ul>${d.skipped.map(s=>`<li>${esc(s.reason)}</li>`).join('')}</ul></details>`:''}
    <p class="small muted">${esc(d.note||'')}</p>`;
}

/* ---------------------------------------------------------------- TRACK RECORD (two featured strategies) */
function meter(n,target){ const p=Math.min(1,n/target); return `<div class="meter" role="img" aria-label="${n} of ${target} sessions"><span style="width:${Math.round(p*100)}%"></span></div><small class="muted">${n} of ${target} sessions needed before judging</small>`; }
function record(){
  const b=D.book?.books||{}; const c=D.conf||{}; const sc=c.scenarios||{};
  const bookCard=(k,title,blurb)=>{const x=b[k]; if(!x) return ''; return `<article class="card"><header><h3>${title}</h3><span class="pill">${x.trades} trades</span></header>
    <p class="muted">${blurb}</p><div class="kpis"><div><span>Result after costs</span><b class="${cls(x.realised_rs)}">${srs(x.realised_rs)}</b></div><div><span>Won</span><b>${pct(x.win_rate)}</b><small>${x.wins} of ${x.trades}</small></div>
    <div><span>Worst dip</span><b class="down">${rs(-Math.abs(x.max_drawdown_rs||0))}</b></div><div><span>Open now</span><b class="${cls(x.open_pnl_rs)}">${srs(x.open_pnl_rs)}</b></div></div>
    ${equityChart(x.curve,x.capital,'Growth of the paper account')}${tradeBars(x.recent,'Trade by trade')}${meter(x.trades,40)}</article>`;};
  return `<div class="hero slim"><h1>Track record</h1><p class="muted">Two strategies are featured. The others are experiments and live in the Lab. All results are paper trades after estimated costs.</p></div>
    <div class="grid2">
      ${bookCard('intraday','Options bot · day trades','Since 15 December: one NIFTY option a day, bought when the opening range breaks, with a 35% stop and out by 15:00. Before that: one option spread per index a day.')}${D.book?.books?.intraday?.recent?.some(t=>fin(t.booked_pnl_rs))?`<div class="note"><b>Costs corrected.</b> Trades before 15 December were charged brokerage on every lot and a flat guess for slippage. They now carry real charges and the recorded bid and ask. The old figures are kept with each trade.</div>`:''}
      ${bookCard('hold','Options bot · hold to expiry','The same entry, held until its target, stop or expiry day.')}
      ${sc.combined?`<article class="card"><header><h3>NIFTY breakout test</h3><span class="pill">${sc.combined.eligible_sessions} sessions</span></header>
        <p class="muted">Buys one NIFTY call or put after the opening range breaks and the move continues. Rules frozen before testing.</p>
        <div class="kpis"><div><span>Result (with extra slippage and delay)</span><b class="${cls(sc.combined.net_rs)}">${srs(sc.combined.net_rs)}</b></div><div><span>Won</span><b>${sc.combined.wins} of ${sc.combined.eligible_sessions}</b></div>
        <div><span>Worst dip</span><b class="down">${rs(-Math.abs(sc.combined.max_drawdown_rs||0))}</b></div><div><span>As quoted</span><b class="${cls(sc.quoted?.net_rs)}">${srs(sc.quoted?.net_rs)}</b></div></div>
        ${meter(c.recorded_sessions||0,40)}<p class="muted small">${esc(c.note||'')}</p></article>`:''}
    </div>
    <div class="note"><b>Read this honestly.</b> These samples are small and mostly from a rising market (NIFTY gained about 13% from late October to mid-November). A strategy should show results across falling and sideways markets, and at least about 40 sessions, before anyone relies on it. Past paper results do not guarantee anything.</div>`;
}

/* ---------------------------------------------------------------- LEARN */
function learn(){
  const g=[['Call option','The right to buy at a price. Selling a call earns if the market stays below that price.'],
    ['Put option','The right to sell at a price. Selling a put earns if the market stays above that price.'],
    ['Spread','Selling one option and buying another further away, so the most you can lose is capped.'],
    ['Lot','The fixed quantity an option is traded in (NIFTY 65, BANK NIFTY 30, SENSEX 20 units today).'],
    ['Expiry','The day an option ends. On expiry day, prices can move fast.'],
    ['Stop-loss / target','Pre-set points where the bot closes a trade to cap the loss or keep the profit.'],
    ['Volatility (VIX)','How nervous the market is. High volatility means options are more expensive.'],
    ['Paper trading','Trades are recorded as if real, using real market prices, but no money is used.']];
  return `<div class="hero slim"><h1>How it works</h1><p class="muted">In plain words, without trading jargon.</p></div>
   <div class="grid2"><article class="card"><h3>What the bot does each day</h3><ol class="plain">
     <li>From 09:30 it reads the market: direction, momentum, how nervous it is, and where big option positions sit.</li>
     <li>It forms a view: likely to rise, fall or stay in a range, scored out of 100. A score is not a guarantee.</li>
     <li>It picks a defined-risk option strategy that fits the view, sized so at most 1% of the ₹20 lakh paper account is at risk.</li>
     <li>It opens two paper copies: a day trade (closed by 15:15) and a hold (until expiry).</li>
     <li>Every minute it checks the profit target and the stop-loss, and closes when one is hit.</li>
     <li>When it does not trade, it says why.</li></ol></article>
   <article class="card"><h3>The agents</h3><p class="muted">Each step is done by a small, rule-based program (an "agent") that hands its result to the next. No AI makes the trading decisions.</p>
     <ul class="plain">${['1-market-data','2-direction','3-volatility','5-view','7-card-choice','8-entry-intraday','9-position-monitor','10-paper-exit'].map(a=>`<li><b>${esc((wf('oa-NIFTY')?.agents||[]).find(x=>x.id===a)?.name||a)}</b> — ${esc(AGENT_PLAIN[a])}</li>`).join('')}</ul></article></div>
   <article class="card"><h3>Words you will see</h3><dl class="gloss">${g.map(([k,v])=>`<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl></article>
   <div class="note"><b>Important.</b> This is paper trading and education. It is not investment advice and it does not place real orders. In India, giving paid buy/sell recommendations requires SEBI registration.</div>`;
}

/* ---------------------------------------------------------------- LAB (everything advanced, in the current site) */
function lab(){
  return `<div class="hero slim"><h1>All pages</h1><p class="muted">Everything on this site, grouped by what you want to do.</p></div>
    <div class="dirs">${window.NAV.directory()}</div>
    <article class="card"><h3>All paper experiments</h3><p class="muted">Kept running for research; only two are featured on the Track record page.</p>
    <ul class="plain"><li>Options bot (agents) and the original paper book — <b>featured</b></li><li>NIFTY breakout confirmation test — <b>featured</b></li>
      <li>Stock futures, Intraday and Swing — collecting evidence</li><li>NIFTY opening spread v1 — break-even so far</li>
      <li>Daily-signal shadow books — losing so far</li><li>NIFTY 09:20 straddle — a control, losing</li></ul></article>`;
}

/* ---------------------------------------------------------------- events */
function bind(){
  $$('[data-replay]').forEach(b=>b.onclick=()=>{ location.hash=`#replay/${encodeURIComponent(b.dataset.replay)}/${b.dataset.wf}`; });
  $$('[data-jump]').forEach(a=>a.onclick=e=>{ e.preventDefault(); const t=document.getElementById(a.dataset.jump); if(t) t.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'}); });
  $$('.dvr[data-sector]').forEach(el=>{ const go=()=>{ location.hash='#markets/sector/'+encodeURIComponent(el.dataset.sector); };
    el.onclick=go; el.onkeydown=e=>{ if(e.key==='Enter'||e.key===' '){ e.preventDefault(); go(); } }; });
  bindStocks();
  if(window.btBind) window.btBind();
  if(window.stratBind) window.stratBind();
  $$('[data-swside]').forEach(b=>b.onclick=()=>{ S.swingSide=b.dataset.swside; paint(); });
  const swr=$('#swrule'); if(swr) swr.onchange=()=>{ try{ localStorage.setItem('nd-swrule',swr.value); }catch(e){} paint(); };
  $$('[data-stock]').forEach(el=>{ const go=()=>{ location.hash='#markets/stock/'+encodeURIComponent(el.dataset.stock); };
    el.onclick=go; el.onkeydown=e=>{ if(e.key==='Enter'){ e.preventDefault(); go(); } }; });
  $$('[data-tf]').forEach(b=>b.onclick=()=>{ try{ localStorage.setItem('nd-tf',b.dataset.tf); }catch(e){} const y=scrollY; paint().then(()=>scrollTo(0,y)); });
  $$('[data-secper]').forEach(b=>b.onclick=()=>{ S.more.secPer=b.dataset.secper; const y=scrollY; paint().then(()=>scrollTo(0,y)); });
  $$('[data-secsort]').forEach(b=>b.onclick=()=>{ S.more.secSort=b.dataset.secsort; const y=scrollY; paint().then(()=>scrollTo(0,y)); });
  $$('[data-ind]').forEach(b=>b.onclick=()=>{ const on=indOn(), k=b.dataset.ind; setInd(on.includes(k)?on.filter(x=>x!==k):[...on,k]); const y=scrollY; paint().then(()=>scrollTo(0,y)); });
  const keep=f=>{ const y=scrollY; f(); paint().then(()=>scrollTo(0,y)); };
  $$('[data-posund]').forEach(b=>b.onclick=()=>keep(()=>{ S.pos={und:b.dataset.posund}; }));
  $$('[data-posexp]').forEach(b=>b.onclick=()=>keep(()=>{ S.pos=Object.assign({},S.pos,{exp:b.dataset.posexp}); }));
  $$('[data-oif]').forEach(b=>b.onclick=()=>keep(()=>{ const k=b.dataset.oif; S.oif=S.oif===k?'all':k; S.more.oitab=false; }));
  $$('[data-obf]').forEach(b=>b.onclick=()=>keep(()=>{ S.obf=b.dataset.obf; }));
  $$('[data-more]').forEach(b=>b.onclick=()=>{ const y=scrollY; S.more[b.dataset.more]=!S.more[b.dataset.more]; paint().then(()=>scrollTo(0,y)); });
  const play=$('#rp-play'); if(play) play.onclick=()=>{ const R=S.replay; if(!R) return;
    if(R.timer){ stopReplay(); return; }
    if(R.i>=R.tl.length) resetReplay();
    if(matchMedia('(prefers-reduced-motion: reduce)').matches){ replayStep(); return; }
    play.textContent='❚❚ Pause'; replayStep(); R.timer=setInterval(()=>{ if(!replayStep()) stopReplay(); },1400); };
  const st=$('#rp-step'); if(st) st.onclick=()=>{ stopReplay(); replayStep(); };
  const rr=$('#rp-reset'); if(rr) rr.onclick=resetReplay;
  if($('#tm-explore')){
    bindTM(document);
    $$('[data-tmfilter]').forEach(b=>b.onclick=()=>{ S.tmFilter=b.dataset.tmfilter; $$('[data-tmfilter]').forEach(x=>x.classList.toggle('on',x===b)); tmRelist(); });
    const so=$('#tmx-sort'); if(so) so.onchange=()=>{ S.tmSort=so.value; tmRelist(); };
    const q=$('#tmx-q'); if(q){
      q.oninput=()=>{ S.tmQ=q.value; const hit=(TMX.index?.rows||[]).find(r=>r.symbol===q.value.trim().toUpperCase()); tmRelist(); if(hit) tmPick(hit.symbol); };
      q.onkeydown=e=>{ if(e.key==='Enter'){ e.preventDefault(); const r=tmRows()[0]; if(r) tmPick(r.symbol); } }; }
    if(S.tmPick) tmPick(S.tmPick,false);          /* a repaint keeps the open card */
  }
}
function resetReplay(){ const R=S.replay; if(!R) return; stopReplay(); R.i=0; $$('.step').forEach(x=>{x.classList.remove('done','now'); const em=$('em',x); if(em) em.textContent='';}); $('#narr').textContent=`Press play to watch ${R.tl.length} recorded steps.`; }

/* ---------------------------------------------------------------- start */
async function tick(){ await load(); if(!document.activeElement?.closest?.('#view input,#view select')&&!['replay','desk','labframe'].includes(S.tab)&&!/^#markets\/(backtest|strategies)/.test(location.hash)) await paint(); else paintStatus(); }   // the backtest form and the strategies list are not repainted under the visitor's fingers
document.addEventListener('visibilitychange',()=>{ if(!document.hidden) tick(); });
(async()=>{ await load(); route(); setInterval(()=>{ if(!document.hidden) tick(); },30000); setInterval(paintStatus,15000); })();
window.NDNEXT={S,get D(){return D;}};
/* shared with bt.js (Backtest) and strat.js (Strategies), which are loaded as their own files */
window.NDH={$,$$,esc,fin,num,rs,srs,labNode,day,MON,cls,crumbs,dailyCandles,bars1m,paint,get D(){return D;}};
})();
