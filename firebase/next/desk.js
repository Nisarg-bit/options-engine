/* COPY for Nifty Desk Next (firebase/next). The live site's original is firebase/public/agentdesk.js.
   Index Agent Desk: watch the agents and paper books that already run, follow a
   run from its first agent to its recorded outcome, and see the evidence behind
   every decision. READ-ONLY: this file only fetches (GET). It never starts a
   scan or a strategy, never places or changes an order, never calls a model.

   Data: /api/agentdesk (+ /api/agentdesk/run?id=) on the logged-in dashboard, or
   Firebase /agentdesk/index and /agentdesk/runs/<run> on the public site. The
   publisher writes both from the same read-only builder (service/agentdesk_api.py).
   Original implementation; the interaction (constellation, inspector, event
   feed) is inspired by a reference project, no code or assets copied. */
(function(){
'use strict';
const q=(s,r=document)=>r.querySelector(s), qa=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fin=v=>v!=null&&v!==''&&isFinite(v);
const rs=v=>fin(v)?(v<0?'−':'')+'₹'+Math.abs(Math.round(v)).toLocaleString('en-IN'):'—';
const srs=v=>fin(v)?(v>0?'+':'')+rs(v):'—';
const num=(v,d=2)=>fin(v)?Number(v).toLocaleString('en-IN',{maximumFractionDigits:d}):(v??'—');
const MON=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
/* every timestamp the backend records is ISO with +05:30; shown as IST */
function ist(s,withDate=true,sec=false){
  if(!s) return '—'; s=String(s);
  const m=s.match(/^(\d{4})-(\d\d)-(\d\d)(?:T(\d\d):(\d\d)(?::(\d\d))?)?(.*)$/); if(!m) return esc(s);
  const off=m[7]||''; const note=off&&!/\+05:?30/.test(off)&&!/^\s*$/.test(off)?' ('+off+')':'';
  const d=`${+m[3]} ${MON[+m[2]-1]}`; const t=m[4]?`${m[4]}:${m[5]}${sec&&m[6]?':'+m[6]:''}`:'';
  return (withDate?d+(t?' ':''):'')+(t?t+' IST':'')+note;
}
const ST={completed:['ok','Completed'],running:['run','Running'],waiting:['wait','Waiting'],rejected:['rej','Rejected / no trade'],
  skipped:['skip','Skipped / not reached'],error:['err','Error'],unknown:['unk','Unknown'],not_reached:['skip','Not reached'],
  notrun:['unk','Not run yet']};
const stLabel=s=>(ST[s]||ST.unknown)[1], stCls=s=>(ST[s]||ST.unknown)[0];
const badge=(t,k)=>`<span class="ad-b ad-${k||'n'}">${esc(t)}</span>`;
const stBadge=s=>badge(stLabel(s),stCls(s));
const resBadge=r=>badge(r||'—',r==='PASS'?'ok':r==='FAIL'?'rej':r==='UNAVAILABLE'?'wait':'n');
const REDUCED=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
const fbMode=()=>typeof SRC!=='undefined'&&SRC.mode==='firebase';
const apiMode=()=>!fbMode()&&typeof get==='function';

/* ---------------------------------------------------------------- section + nav */
const main=q('main'); if(!main) return;
const sec=document.createElement('section'); sec.id='agentdesk'; sec.setAttribute('aria-labelledby','ad-h1');
sec.innerHTML=`<a class="ad-back" href="#lab">← Back to Lab</a><div class="ad-head"><div><h1 id="ad-h1">Index Agent Desk <span class="ad-b ad-paper">PAPER</span></h1>
  <p class="ad-sub">Your agents and paper books as they actually ran. Read-only: opening, switching or replaying here never places an order or starts a run.</p></div>
  <div class="ad-conn" id="ad-conn" role="status" aria-live="polite">Connecting…</div></div>
 <div class="ad-ctl" id="ad-ctl"></div>
 <div class="ad-ctx" id="ad-ctx"></div>
 <div id="ad-status"></div>
 <div id="ad-body"></div>`;
main.append(sec);
const btn=document.createElement('button'); btn.dataset.t='agentdesk'; btn.textContent='Index Agent Desk'; btn.setAttribute('aria-label','Index Agent Desk');
/* Nifty Desk Next: opened from Lab (#agentdesk); no extra nav button is added */
function show(){
  qa('nav button[data-t]').forEach(x=>{x.classList.toggle('on',x===btn);x.setAttribute('aria-current',x===btn?'page':'false');});
  qa('main section').forEach(s=>s.classList.toggle('on',s===sec));
  writeHash(); refresh(true);
}
btn.addEventListener('click',show);

/* ---------------------------------------------------------------- state */
const S={market:'NIFTY',inst:'options',wf:null,horizon:'intraday',stock:'',run:'latest',pinned:false,node:null,tab:'timeline'};
let IDX=null, IDXAT=0, LASTOK=0, LASTERR=null, TIMER=null, FP='';
const DET={};             // run_id -> {data, at, fp}  (cached details; an inspected run is never replaced by another)
const SEEN={};            // run_id -> Set of hand-off keys already drawn (to animate only new evidence)

const DLRE=/^#agentdesk(?:\/(NIFTY|BANKNIFTY|SENSEX|STOCKS))?(?:\/(futures|options))?(?:\/([^/]+))?$/;
function fromHash(){
  const DL=location.hash.match(DLRE); if(!DL) return false;
  S.market=DL[1]||S.market; S.inst=S.market==='STOCKS'?'futures':(DL[2]||S.inst);
  if(DL[3]){S.run=decodeURIComponent(DL[3]);S.pinned=true;} return true;
}
if(fromHash()){ show(); addEventListener('load',()=>[50,400,1200].forEach(ms=>setTimeout(()=>{if(location.hash.startsWith('#agentdesk')&&!sec.classList.contains('on'))show();},ms)),{once:true}); }
addEventListener('hashchange',()=>{ if(!location.hash.startsWith('#agentdesk')||!fromHash()) return;
  S.node=null; if(sec.classList.contains('on')) paint(); else show(); });
function writeHash(){ if(!sec.classList.contains('on')) return;
  history.replaceState(null,'','#agentdesk/'+S.market+'/'+S.inst+(S.pinned&&S.run&&S.run!=='latest'&&S.run!=='live'?'/'+encodeURIComponent(S.run):'')); }

/* ---------------------------------------------------------------- data (GET only) */
async function fetchIndex(){
  if(fbMode()){ const r=await fetch(`${SRC.db}/agentdesk/index.json`,{cache:'no-store'}); if(!r.ok) throw new Error('HTTP '+r.status); return await r.json(); }
  if(apiMode()) return await get('/api/agentdesk');
  throw new Error('no data source');
}
const fbKey=id=>String(id).replace(/[.$#[\]/]/g,'_');
async function fetchRun(id){
  if(fbMode()){ const r=await fetch(`${SRC.db}/agentdesk/runs/${encodeURIComponent(fbKey(id))}.json`,{cache:'no-store'}); if(!r.ok) throw new Error('HTTP '+r.status); return await r.json(); }
  if(apiMode()) return await get('/api/agentdesk/run?id='+encodeURIComponent(id));
  return null;
}
async function refresh(force){
  if(!sec.classList.contains('on')) return;
  if(force||Date.now()-IDXAT>25000){
    try{ const v=await fetchIndex(); if(v&&v.schema){ IDX=v; IDXAT=Date.now(); LASTOK=Date.now(); LASTERR=null; } else if(!IDX){ LASTERR='no desk data published yet'; } }
    catch(e){ LASTERR=e.message; }
  }
  await paint();
  clearTimeout(TIMER); TIMER=setTimeout(()=>refresh(false),30000);   // one light poll, only while the desk is open
}
document.addEventListener('visibilitychange',()=>{ if(!document.hidden&&sec.classList.contains('on')) refresh(true); });

/* ---------------------------------------------------------------- selection helpers */
const markets=()=>(IDX?.markets)||[{id:'NIFTY',label:'NIFTY 50',kind:'index'},{id:'BANKNIFTY',label:'BANK NIFTY',kind:'index'},{id:'SENSEX',label:'SENSEX',kind:'index'},{id:'STOCKS',label:'Stock Futures',kind:'stocks'}];
const wfsFor=()=>((IDX?.workflows)||[]).filter(w=>w.market===S.market&&w.instrument===S.inst);
function curWf(){
  const ws=wfsFor(); if(!ws.length) return null;
  if(S.market==='STOCKS') return ws.find(w=>w.horizons.includes(S.horizon))||ws[0];
  return ws.find(w=>w.id===S.wf)||ws[0];
}
function runsOf(w){
  let rs=(w?.runs)||[];
  if(S.market==='STOCKS'&&S.stock){ const k=S.stock.toUpperCase(); rs=rs.filter(r=>(r.symbols||[]).includes(k)||String(r.contract||'').startsWith(k)); }
  return rs;
}
function curRunId(w){
  const rs=runsOf(w); if(!rs.length) return null;
  if(S.run==='live') return 'live';
  if(S.pinned&&S.run&&S.run!=='latest') return S.run;
  return rs[0].run_id;
}
async function runData(id,summary){
  if(!id||id==='live') return null;
  const c=DET[id];
  const stale=!c||(summary&&JSON.stringify(summary.states)!==JSON.stringify(c.states));
  if(stale&&!(c&&c.loading)){
    DET[id]=Object.assign(c||{},{loading:true});
    try{ const d=await fetchRun(id); if(d&&d.run_id){ DET[id]={data:d,at:Date.now(),states:summary?.states,loading:false}; }
         else DET[id]=Object.assign(DET[id],{loading:false,missing:true}); }
    catch(e){ DET[id]=Object.assign(DET[id],{loading:false,err:e.message}); }
  }
  return DET[id];
}

/* ---------------------------------------------------------------- paint */
async function paint(){
  paintCtl();
  const w=curWf(); const cap=IDX?.capabilities?.[`${S.market}:${S.inst}`];
  const rid=w?curRunId(w):null; const sum=w?(w.runs||[]).find(r=>r.run_id===rid):null;
  const det=rid&&rid!=='live'?await runData(rid,sum):null;
  const run=det?.data||null;
  paintConn(); paintCtx(w,run,cap); paintStatus(w,run,sum,det);
  const body=q('#ad-body',sec);
  if(!IDX){ body.innerHTML=`<div class="ad-empty">${esc(LASTERR?`Integration unavailable: ${LASTERR}.`:'Loading the desk…')} The desk reads what the publisher writes from the server's records; nothing here runs locally.</div>`; return; }
  const capHtml=capStrip(cap);
  if(!w){ body.innerHTML=capHtml+noWorkflow(); bind(); return; }
  if(rid==='live'){ body.innerHTML=capHtml+liveView(w); bind(); return; }
  if(!rid){
    if(S.stock){ body.innerHTML=capHtml+`<div class="ad-empty">No recorded runs involving ${esc(S.stock)} in the published window.</div>`; bind(); return; }
    const states=Object.fromEntries((w.agents||[]).map(a=>[a.id,'notrun']));
    const alt=wfsFor().filter(x=>x.id!==w.id&&(x.runs||[]).length);
    body.innerHTML=capHtml+`<div class="ad-note ad-n">No run of <b>${esc(w.name)}</b> is recorded yet. ${w.id.startsWith('oa-')?'The options agents start at 09:30 IST on the next trading session; until then the graph shows their structure only.':''}
      ${alt.length?` Recorded runs exist in: ${alt.map(x=>`<button class="ad-link" data-wfgo="${esc(x.id)}">${esc(x.name)}</button>`).join(', ')}.`:''}</div>
      <div class="ad-work"><div class="ad-gwrap"><div class="ad-gbar"><b>${esc(w.name)}</b> · structure (no run yet)</div>${graph(w,states,[],{})}
      <div class="ad-replay">Lines are the configured hand-offs between these agents. They turn solid once a run records them.</div></div>
      <aside class="ad-panel"><h2>The agents</h2><ul class="ad-plain">${(w.agents||[]).map(a=>`<li><b>${esc(a.name)}</b> <code>${esc(a.id)}</code><div class="ad-dim">${esc(a.description)}</div></li>`).join('')}</ul></aside></div>`;
    bind(); return; }
  if(!run){ body.innerHTML=capHtml+`<div class="ad-empty">${det?.loading?'Loading run evidence…':det?.missing||det?.err?
      (sum&&sum.detail===false&&fbMode()?`Full evidence for ${esc(rid)} is not in the published window (only the newest runs and every trade are published). Open the logged-in dashboard to load any run.`:
       `Could not load ${esc(rid)}: ${esc(det?.err||'not found')}.`):'Loading…'}</div>`+(sum?summaryCard(w,sum):''); bind(); return; }
  body.innerHTML=capHtml+workspace(w,run);
  bind(); animateNew(w,run);
}

function paintCtl(){
  const el=q('#ad-ctl',sec); const w=curWf(); const ws=wfsFor();
  const mk=markets().map(m=>`<button role="tab" aria-selected="${m.id===S.market}" data-mk="${esc(m.id)}">${esc(m.label)}</button>`).join('');
  const inst=S.market==='STOCKS'?`<span class="ad-pill">Stock futures</span>`:
    ['futures','options'].map(i=>`<button role="tab" aria-selected="${i===S.inst}" data-in="${i}">${i==='futures'?'Futures':'Options'}</button>`).join('');
  const wfSel=S.market!=='STOCKS'&&ws.length>1?`<label class="ad-lbl">Workflow <select data-wf>${ws.map(x=>`<option value="${esc(x.id)}" ${x.id===w?.id?'selected':''}>${esc(x.name)}</option>`).join('')}</select></label>`:'';
  let hz='';
  if(S.market==='STOCKS') hz=['intraday','swing'].map(h=>`<button role="tab" aria-selected="${h===S.horizon}" data-hz="${h}">${h==='intraday'?'Intraday':'Swing'}</button>`).join('');
  else if(w) hz=`<span class="ad-pill" title="horizons this workflow implements">${(w.id.startsWith('pb-')||w.id.startsWith('oa-'))?'Intraday + hold-to-expiry books (one entry feeds both)':w.horizons.includes('swing')?'Intraday / Swing':'Intraday only'}</span>`;
  const stock=S.market==='STOCKS'?`<label class="ad-lbl">Underlying <input data-stock list="ad-univ" placeholder="all stocks" value="${esc(S.stock)}" autocomplete="off" spellcheck="false" aria-label="Filter runs by underlying stock">
     <datalist id="ad-univ">${((IDX?.stock_universe)||[]).map(s=>`<option value="${esc(s)}">`).join('')}</datalist></label>`:'';
  const rs=runsOf(w); const rid=w?curRunId(w):null;
  const opts=(w&&w.id.startsWith('sf-')?`<option value="live" ${rid==='live'?'selected':''}>Now: every active run</option>`:'')+
    `<option value="latest" ${!S.pinned&&rid!=='live'?'selected':''}>Latest run${rs[0]?` (${ist(rs[0].started)})`:''}</option>`+
    rs.map(r=>`<option value="${esc(r.run_id)}" ${S.pinned&&r.run_id===rid?'selected':''}>${esc(ist(r.started,true,true))} · ${esc(outcomeText(r))}${r.has_trade?' · trade':''}</option>`).join('');
  el.innerHTML=`<div class="ad-tabs" role="tablist" aria-label="Market">${mk}</div>
   <div class="ad-tabs" role="tablist" aria-label="Instrument">${inst}</div>
   ${hz?`<div class="ad-tabs" role="tablist" aria-label="Trading horizon">${hz}</div>`:''}${wfSel}${stock}
   ${w?`<label class="ad-lbl">Run <select data-run aria-label="Run">${opts}</select></label>`:''}
   ${S.pinned?`<button class="ad-btn" data-latest title="Follow the newest run again">Follow latest</button>`:''}`;
}
function outcomeText(r){
  return r.outcome==='trade'?'trade recorded':r.outcome==='position_open'?'position open':r.status==='RUNNING'?'running':
    (r.stopped_at?`stopped at ${r.stopped_at}`:'no trade');
}
function paintConn(){
  const el=q('#ad-conn',sec);
  const src=fbMode()?'public site (Firebase)':apiMode()?'dashboard API':'no source';
  let t,k;
  if(LASTERR&&!IDX){t=`Integration unavailable · ${LASTERR}`;k='err';}
  else if(LASTERR){t=`Stream disconnected · showing data from ${ist(IDX?.generated,true,true)}`;k='err';}
  else{ const age=IDX?.generated?(Date.now()-Date.parse(IDX.generated))/60000:null;
    t=age!=null&&age>5&&IDX?.market?.open?`Updates delayed (${Math.round(age)} min) · ${src}`:`Connected · ${src}`; k=age>5&&IDX?.market?.open?'wait':'ok'; }
  el.className='ad-conn ad-'+k; el.textContent=t;
}
function paintCtx(w,run,cap){
  const el=q('#ad-ctx',sec); const mk=markets().find(m=>m.id===S.market)||{};
  const feed=w?IDX?.feeds?.[w.feed]:(S.market!=='STOCKS'?IDX?.feeds?.[S.inst==='futures'?'IDXFUT':S.market]:IDX?.feeds?.STKFUT);
  const c=mk.contracts||{};
  const contract=run?.contract||run?.trade?.contract||(S.inst==='futures'?c.futures?.tradingsymbol:c.options?`${c.options.segment} options, expiries ${(c.options.expiries||[]).slice(0,2).join(', ')}`:null);
  const strat=run?.strategy;
  el.innerHTML=[
    ['Market',mk.label||S.market],
    ['Instrument / contract',contract||(S.market==='STOCKS'?'stock futures (nearest month)':'not resolved')],
    ['Strategy',strat?`${strat.name||'—'}${strat.version?' · '+strat.version:''}`:(w?w.name:'none for this selection')],
    ['Mode','PAPER (no broker orders)'],
    ['Market data',feed?`${feed.label}${feed.last_file_at?' · last file '+ist(feed.last_file_at,true):''}`:'not collected'],
    ['Session',IDX?.market?`${IDX.market.label}`:'—'],
    ['Last update',IDX?.generated?ist(IDX.generated,true,true):'—']
  ].map(([k,v])=>`<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('');
}
function paintStatus(w,run,sum,det){
  const el=q('#ad-status',sec); const out=[];
  if(!IDX){ el.innerHTML=''; return; }
  const feed=w?IDX.feeds?.[w.feed]:null;
  if(!IDX.market?.open) out.push(['n',`Market closed: ${IDX.market?.detail||''}. Agents run on the next session; the desk shows the recorded runs.`]);
  if(feed&&feed.status==='stale') out.push(['wait',`Data stale: ${feed.label}.`]);
  if(feed&&feed.status==='missing') out.push(['wait',`Market data for this workflow is not present where the desk was built (${feed.series}).`]);
  if(run){
    if(run.outcome==='no_trade') out.push(['rej',`No trade in this run: ${run.outcome_reason||'no reason recorded'}.`]);
    if(run.status==='RUNNING') out.push(['run','This run is still in progress.']);
    if(run.outcome==='position_open') out.push(['run','A paper position from this run is open and being monitored.']);
  }
  if(S.pinned&&w&&!(w.runs||[]).some(r=>r.run_id===S.run)&&det?.data) out.push(['wait','This run has left the published window; showing the last copy received. New runs do not replace it.']);
  if(S.pinned&&w&&(w.runs||[])[0]&&(w.runs[0].run_id!==S.run)) out.push(['n',`You are inspecting an older run. Newer run: ${ist(w.runs[0].started,true)} (press “Follow latest”).`]);
  el.innerHTML=out.map(([k,t])=>`<div class="ad-note ad-${k}">${esc(t)}</div>`).join('');
}
function capStrip(cap){
  if(!cap) return '';
  const lab={contract:'Contract resolved',market_data:'Market data',strategy:'Strategy evaluates it',agent_decisions:'Agent decisions recorded',paper_execution:'Paper execution'};
  return `<div class="ad-caps"><h3>What this selection can do (verified from the server's records)</h3><ul>${Object.entries(lab).map(([k,l])=>{const c=cap[k]||{};
    const s=c.status==='input-only'?['wait','input only']:c.ok?['ok','yes']:['rej','no'];
    return `<li>${badge(s[1],s[0])} <b>${esc(l)}</b> <span>${esc(c.detail||'')}</span></li>`;}).join('')}</ul></div>`;
}
function noWorkflow(){
  const rel=IDX?.related?.[`${S.market}:${S.inst}`];
  const mk=markets().find(m=>m.id===S.market)||{};
  let h=`<div class="ad-card"><h2>No agents run for ${esc(mk.label)} ${S.inst==='futures'?'futures':'options'}</h2>
   <p>Nothing in the application evaluates or paper-trades this selection, so there is no agent graph to show. The list above says exactly which parts exist. No strategy has been invented to fill this view.</p></div>`;
  if(rel){ h+=`<div class="ad-card"><h2>${esc(rel.title)}</h2><p>${esc(rel.text)}</p><table class="ad-t"><thead><tr><th>Run</th><th>Horizon</th><th>Status</th><th>Decision</th></tr></thead><tbody>${
     (rel.items||[]).map(i=>`<tr><td><button class="ad-link" data-open="${esc(i.run_id)}" data-openwf="sf-${esc(i.horizon)}">${esc(ist(i.started,true,true))}</button></td><td>${esc(i.horizon)}</td><td>${stBadge(i.status)}</td><td>${esc(i.reason||'')}${
       (i.conditions||[]).length?`<div class="ad-mini">${i.conditions.map(c=>`${resBadge(c.result)} ${esc(c.name)}: ${esc(c.observed)}`).join('<br>')}</div>`:''}</td></tr>`).join('')}</tbody></table></div>`; }
  return h;
}
function summaryCard(w,s){
  return `<div class="ad-card"><h2>Run summary (from the index)</h2><p>${esc(ist(s.started,true,true))} · ${esc(outcomeText(s))} · ${esc(s.outcome_reason||'')}</p>
   <ul class="ad-plain">${(w.agents||[]).map(a=>`<li>${stBadge(s.states?.[a.id])} ${esc(a.name)}</li>`).join('')}</ul></div>`;
}

/* ---------------------------------------------------------------- graph */
const LAYOUT={
  sf:{scheduler:[70,250],'1-market-regime':[210,140],'2-sector-ranking':[360,95],'3-stock-screening':[510,140],'4-desk-verification':[600,300],
      '5-futures-entry':[440,380],paper_broker:[640,470],'6-position-monitor':[790,330],'7-paper-exit':[900,190],notifier:[870,470]},
  pb:{'options-view':[90,260],'card-selection':[300,260],'entry-intraday':[520,140],'entry-hold':[520,380],marking:[730,260],exit:[910,260]},
  dt:{'session-data':[110,260],'entry-rule':[370,260],'stop-target':[630,260],'exit-scoring':[890,260]},
  oa:{scheduler:[60,280],'1-market-data':[180,280],'2-direction':[320,140],'3-volatility':[320,420],'4-range':[470,140],
      '5-view':[560,300],'6-strategy-selection':[680,170],'7-card-choice':[770,330],'8-entry-intraday':[900,180],
      '8-entry-hold':[900,430],'9-position-monitor':[730,480],'10-paper-exit':[540,480]}
};
const layoutFor=w=>LAYOUT[w.id.split('-')[0]]||{};
function edgePath(a,b,bend){
  const mx=(a[0]+b[0])/2, my=(a[1]+b[1])/2, dx=b[0]-a[0], dy=b[1]-a[1], L=Math.hypot(dx,dy)||1;
  const cx=mx-dy/L*bend, cy=my+dx/L*bend;
  const t=34/L, sx=a[0]+dx*t, sy=a[1]+dy*t, ex=b[0]-dx*t*1.15, ey=b[1]-dy*t*1.15;
  return `M${sx.toFixed(1)},${sy.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${ex.toFixed(1)},${ey.toFixed(1)}`;
}
const NARROW=()=>matchMedia('(max-width: 640px)').matches;
function compactFlow(w,states,handoffs,reasons){
  /* Phone layout: the same agents, statuses and recorded hand-offs as a vertical list. */
  const ag=(w.agents||[]).filter(a=>layoutFor(w)[a.id]);
  const got=new Set((handoffs||[]).map(h=>h.to));
  return `<ol class="ad-flow" aria-label="Agents in ${esc(w.name)}">${ag.map(a=>{const s=states[a.id]||'unknown';
    return `<li><button class="ad-fnode ad-s-${stCls(s)}${S.node===a.id?' ad-sel':''}" data-node="${esc(a.id)}" aria-pressed="${S.node===a.id}">
      <span class="ad-fdot"></span><span><b>${esc(a.name)}</b> ${stBadge(s)}${got.has(a.id)?' <span class="ad-dim">· received a recorded hand-off</span>':''}
      ${reasons?.[a.id]?`<span class="ad-fwhy">${esc(reasons[a.id])}</span>`:''}</span></button></li>`;}).join('')}</ol>`;
}
function graph(w,states,handoffs,reasons){
  if(NARROW()) return compactFlow(w,states,handoffs,reasons);
  const P=layoutFor(w); const ag=w.agents||[];
  const has=new Map(); (handoffs||[]).forEach(h=>{const k=h.from+'>'+h.to; has.set(k,(has.get(k)||[]).concat(h));});
  const pairs=new Set((w.edges||[]).map(e=>e.from+'>'+e.to));
  const edges=(w.edges||[]).filter(e=>P[e.from]&&P[e.to]).map((e,i)=>{
    const ev=has.get(e.from+'>'+e.to)||[]; const back=pairs.has(e.to+'>'+e.from);
    const d=edgePath(P[e.from],P[e.to],back?26:8);
    const kind=ev.length?'ev':'cfg';
    const tip=ev.length?`${ev.length} recorded hand-off(s) (${[...new Set(ev.map(x=>x.evidence))].join(', ')}): ${e.via}`:`configured link (no hand-off recorded in this run): ${e.via}`;
    return `<path id="ad-e-${i}" class="ad-edge ad-edge-${kind}" d="${d}" marker-end="url(#ad-arrow-${kind})" data-key="${esc(e.from+'>'+e.to)}"><title>${esc(tip)}</title></path>`;
  }).join('');
  const nodes=ag.filter(a=>P[a.id]).map((a,i)=>{
    const [x,y]=P[a.id]; const s=states[a.id]||'unknown'; const sel=S.node===a.id;
    return `<g class="ad-node ad-s-${stCls(s)}${sel?' ad-sel':''}" transform="translate(${x},${y})" tabindex="0" role="button" data-node="${esc(a.id)}" data-i="${i}"
       aria-pressed="${sel}" aria-label="${esc(a.name)}: ${esc(stLabel(s))}${reasons?.[a.id]?'. '+esc(reasons[a.id]):''}">
      <circle class="ad-halo" r="38"></circle><circle class="ad-core" r="28"></circle>
      <text class="ad-ico" y="5" text-anchor="middle">${esc((a.id.match(/^(\d+)/)?.[1]||a.name[0]).toUpperCase())}</text>
      <text class="ad-nm" y="50" text-anchor="middle">${esc(a.name)}</text>
      <text class="ad-stt" y="66" text-anchor="middle">${esc(stLabel(s))}</text></g>`;
  }).join('');
  return `<svg class="ad-graph" viewBox="0 0 1000 540" role="group" aria-label="Agent graph: ${esc(w.name)}. Use Tab or arrow keys to move between agents and Enter to inspect one.">
    <defs>${['ev','cfg'].map(k=>`<marker id="ad-arrow-${k}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="ad-arrow-${k}"/></marker>`).join('')}</defs>
    <g class="ad-edges">${edges}</g><g class="ad-pulses"></g><g class="ad-nodes">${nodes}</g></svg>`;
}
function animateNew(w,run){
  /* Animate ONLY hand-offs the backend recorded that this page has not drawn yet.
     First view of a run: nothing animates (use “Replay hand-offs” to watch them in order). */
  const key=run.run_id, seen=SEEN[key];
  const ids=(run.handoffs||[]).map(h=>h.event_id+'|'+h.to);
  if(!seen){ SEEN[key]=new Set(ids); return; }
  const fresh=(run.handoffs||[]).filter(h=>!seen.has(h.event_id+'|'+h.to)); ids.forEach(i=>seen.add(i));
  if(fresh.length&&!REDUCED()) fresh.slice(-6).forEach((h,i)=>setTimeout(()=>pulse(h.from+'>'+h.to),i*350));
}
function pulse(k){
  const p=qa('#agentdesk .ad-edge').find(x=>x.dataset.key===k); const g=q('#agentdesk .ad-pulses'); if(!p||!g) return;
  const c=document.createElementNS('http://www.w3.org/2000/svg','circle'); c.setAttribute('r','6'); c.setAttribute('class','ad-dot');
  const am=document.createElementNS('http://www.w3.org/2000/svg','animateMotion'); am.setAttribute('dur','1.1s'); am.setAttribute('fill','freeze'); am.setAttribute('path',p.getAttribute('d'));
  c.append(am); g.append(c); p.classList.add('ad-edge-hot'); try{am.beginElement();}catch(e){}
  setTimeout(()=>{c.remove();p.classList.remove('ad-edge-hot');},1300);
}
let REPLAY=null;
function replay(run){
  clearInterval(REPLAY); const hs=[...(run.handoffs||[])].sort((a,b)=>String(a.at).localeCompare(String(b.at)));
  const out=()=>q('#ad-replay',sec); let i=0; const rid=run.run_id;
  if(!hs.length){ if(out()) out().textContent='No recorded hand-offs to replay for this run.'; return; }
  const step=()=>{ const o=out(); const w=curWf();
    if(!w||curRunId(w)!==rid){ clearInterval(REPLAY); return; }          // another run was opened: stop
    if(i>=hs.length){clearInterval(REPLAY); if(o) o.textContent=`Replayed ${hs.length} recorded hand-off(s).`; return;}
    const h=hs[i++]; if(!REDUCED()) pulse(h.from+'>'+h.to);
    if(o) o.textContent=`${i}/${hs.length} · ${ist(h.at,false,true)} · ${h.from} → ${h.to} · ${h.type} (evidence: ${h.evidence})`; };
  step(); REPLAY=setInterval(step,REDUCED()?1500:900);
}

/* ---------------------------------------------------------------- workspace */
function workspace(w,run){
  const names=Object.fromEntries((w.agents||[]).map(a=>[a.id,a]));
  const states=Object.fromEntries(Object.entries(run.nodes||{}).map(([k,v])=>[k,v.status]));
  const reasons=Object.fromEntries(Object.entries(run.nodes||{}).map(([k,v])=>[k,v.reason]));
  const tabs=[['timeline','Timeline'],['chart','Chart'],['trade','Paper trade'],['list','List view']];
  const sel=S.node&&names[S.node]?S.node:null;
  return `<div class="ad-work">
    <div class="ad-gwrap"><div class="ad-gbar"><b>${esc(w.name)}</b> · run <code>${esc(run.run_id)}</code> · ${esc(ist(run.started,true,true))}
      <button class="ad-btn" data-replay title="Animate this run's recorded hand-offs in time order">Replay hand-offs</button></div>
      ${graph(w,states,run.handoffs,reasons)}
      <div class="ad-legend">${['completed','running','waiting','rejected','skipped','error','unknown'].map(s=>stBadge(s)).join(' ')}
        <span class="ad-lg"><i class="ad-l-ev"></i> recorded hand-off</span><span class="ad-lg"><i class="ad-l-cfg"></i> configured link only</span></div>
      <div class="ad-replay" id="ad-replay" aria-live="polite">${esc(run.handoff_note||'Lines light up only when the agents\' records prove the hand-off (a consumed event or a shared order/trade id).')}</div></div>
    <aside class="ad-panel" aria-live="polite">${sel?nodePanel(w,run,sel,names):`<div class="ad-hint"><h2>Select an agent</h2><p>Click or press Enter on a node to see what it knew, what it checked and what it decided in this run.</p>
       <p><b>Outcome:</b> ${esc(outcomeText(run))}. ${esc(run.outcome_reason||'')}</p>${run.signal?`<p><b>Market signal:</b> ${esc(run.signal.direction||'—')} <span class="ad-dim">(${esc(run.signal.basis)})</span></p>`:''}</div>`}</aside>
   </div>
   <div class="ad-tabs ad-subtabs" role="tablist" aria-label="Run details">${tabs.map(([k,l])=>`<button role="tab" aria-selected="${S.tab===k}" data-tab="${k}">${l}</button>`).join('')}</div>
   <div class="ad-tabbody" id="ad-tabbody">${tabBody(w,run,names)}</div>`;
}
function kv(o,skip=[]){
  if(o==null) return '<span class="ad-dim">—</span>';
  if(typeof o!=='object') return esc(o);
  if(Array.isArray(o)){ if(!o.length) return '<span class="ad-dim">none</span>';
    if(o.every(x=>x&&typeof x==='object'&&!Array.isArray(x))){ const ks=[...new Set(o.flatMap(x=>Object.keys(x)))].slice(0,9);
      return `<table class="ad-t ad-sm"><thead><tr>${ks.map(k=>`<th>${esc(k)}</th>`).join('')}</tr></thead><tbody>${o.map(x=>`<tr>${ks.map(k=>`<td>${typeof x[k]==='object'&&x[k]!==null?`<code>${esc(JSON.stringify(x[k]).slice(0,160))}</code>`:esc(x[k]??'—')}</td>`).join('')}</tr>`).join('')}</tbody></table>`; }
    return esc(o.join(', ')); }
  return `<dl class="ad-kv">${Object.entries(o).filter(([k])=>!skip.includes(k)).map(([k,v])=>`<dt>${esc(k.replace(/_/g,' '))}</dt><dd>${v==null||v===''?'<span class="ad-dim">—</span>':typeof v==='object'?(Array.isArray(v)?kv(v):`<div class="ad-nest">${kv(v)}</div>`):esc(v)}</dd>`).join('')}</dl>`;
}
function condTable(cs){
  if(!cs||!cs.length) return '<p class="ad-dim">No individual checks recorded for this step.</p>';
  return `<table class="ad-t ad-sm"><thead><tr><th>Check</th><th>Observed</th><th>Rule</th><th>Result</th></tr></thead><tbody>${cs.map(c=>`<tr><td>${esc(c.name)}</td><td>${esc(c.observed??'—')}</td><td>${c.op!=null?esc(c.op+' '+(c.threshold??'')):'<span class="ad-dim">in the observed text</span>'}</td><td>${resBadge(c.result)}</td></tr>`).join('')}</tbody></table>
   <p class="ad-dim">Values are exactly as the agent recorded them; units appear only where the record includes them.</p>`;
}
function nodePanel(w,run,id,names){
  const a=names[id], n=run.nodes?.[id]||{};
  const down=(run.handoffs||[]).filter(h=>h.from===id), up=(run.handoffs||[]).filter(h=>h.to===id);
  const cands=n.candidates||[];
  return `<div class="ad-ph"><h2>${esc(a.name)}</h2>${stBadge(n.status)} <button class="ad-btn ad-x" data-close aria-label="Close agent details">✕</button></div>
   <p class="ad-dim">${esc(a.description)} <code>${esc(id)}</code></p>
   <dl class="ad-kv">
    <dt>Run</dt><dd><code>${esc(run.run_id)}</code></dd>
    <dt>Market / instrument</dt><dd>${esc(run.market)} · ${esc(run.instrument)}${run.contract?' · '+esc(run.contract):''}</dd>
    <dt>Strategy</dt><dd>${esc(run.strategy?.name||'—')}${run.strategy?.version?' · '+esc(run.strategy.version):''}</dd>
    <dt>Input arrived</dt><dd>${esc(ist(n.input_at,true,true))}</dd>
    <dt>Decision recorded</dt><dd>${esc(ist(n.completed_at,true,true))}</dd>
    <dt>Started</dt><dd>${n.started_at?esc(ist(n.started_at,true,true)):'<span class="ad-dim">not recorded (agents log decisions, not start times)</span>'}</dd>
    <dt>Duration</dt><dd>${fin(n.duration_s)?esc(n.duration_s)+' s':'<span class="ad-dim">not measured</span>'}</dd>
   </dl>
   <h3>Result</h3><p class="ad-reason">${esc(n.reason||stLabel(n.status))}</p>
   ${n.note?`<p class="ad-dim">${esc(n.note)}</p>`:''}
   ${n.stop?`<h3>Where the run stopped</h3>${kv(n.stop)}`:''}
   ${n.error?`<h3>Error</h3>${kv(n.error)}`:''}
   ${(n.conditions||[]).length?`<h3>Checks evaluated</h3>${condTable(n.conditions)}`:''}
   ${cands.length?`<h3>Stocks screened in this run</h3><p class="ad-dim">Why each stock qualified or not, from the screener's own record.</p>${cands.map(c=>`<div class="ad-cand${S.stock&&c.symbol===S.stock.toUpperCase()?' ad-hl':''}"><div>${badge(c.qualified?'qualified':'not qualified',c.qualified?'ok':'rej')} <b>${esc(c.symbol)}</b> ${esc(c.direction||'')} ${esc(c.sector||'')}${c.rank!=null?' · rank '+esc(c.rank):''}${c.reason?' · '+esc(c.reason):''}</div>
       ${c.bar_ts?`<p class="ad-dim">Completed bar ${esc(ist(c.bar_ts,true))}, available ${esc(ist(c.available_at,true,true))}</p>`:''}${condTable(c.checks)}</div>`).join('')}`:''}
   ${(n.rejections||[]).length?`<h3>Rejected at entry</h3>${kv(n.rejections)}`:''}
   ${n.output?`<h3>Output</h3>${kv(n.output)}`:''}
   ${up.length?`<h3>Received from</h3><ul class="ad-plain">${up.map(h=>`<li>${esc(names[h.from]?.name||h.from)} · ${esc(h.type)} · ${esc(ist(h.at,false,true))} <span class="ad-dim">(${esc(h.evidence)})</span></li>`).join('')}</ul>`:''}
   ${down.length?`<h3>Handed on to</h3><ul class="ad-plain">${down.map(h=>`<li>${esc(names[h.to]?.name||h.to)} · ${esc(h.type)} · ${esc(ist(h.at,false,true))} <span class="ad-dim">(${esc(h.evidence)})</span></li>`).join('')}</ul>`:''}
   ${(n.trade_id||(run.trade&&['5-futures-entry','paper_broker','6-position-monitor','7-paper-exit','entry-intraday','entry-hold','marking','exit','exit-scoring'].includes(id)))?`<p><button class="ad-btn" data-tab="trade">Open the linked paper trade</button></p>`:''}`;
}
function tabBody(w,run,names){
  if(S.tab==='list') return `<table class="ad-t"><thead><tr><th>Agent</th><th>Status</th><th>Decision recorded</th><th>Result</th></tr></thead><tbody>${
    (w.agents||[]).map(a=>{const n=run.nodes?.[a.id]||{};return `<tr><td><button class="ad-link" data-pick="${esc(a.id)}">${esc(a.name)}</button><div class="ad-dim">${esc(a.description)}</div></td><td>${stBadge(n.status)}</td><td>${esc(ist(n.completed_at,true,true))}</td><td>${esc(n.reason||'')}</td></tr>`;}).join('')}</tbody></table>`;
  if(S.tab==='trade') return tradeView(run);
  if(S.tab==='chart') return `<div id="ad-chart">${chartShell(run)}</div>`;
  const tl=(run.timeline||[]).filter(t=>!S.node||t.agent===S.node);
  return `${S.node?`<p class="ad-dim">Showing events for ${esc(names[S.node]?.name||S.node)} only. <button class="ad-link" data-close>Show all</button></p>`:''}
   ${tl.length?`<ol class="ad-tl">${tl.map(t=>`<li><time>${esc(ist(t.at,true,true))}</time> <span class="ad-chip">${esc(names[t.agent]?.name||t.agent)}</span> ${esc(t.text)}${t.trade_id?` <code>${esc(t.trade_id)}</code>`:''}</li>`).join('')}</ol>`:'<p class="ad-dim">No events recorded for this selection.</p>'}
   ${run.outcome==='no_trade'?`<p class="ad-note ad-rej">The run ended without a trade: ${esc(run.outcome_reason||'no reason recorded')}</p>`:''}`;
}
function tradeView(run){
  const ts=run.trades||(run.trade?[run.trade]:[]);
  if(!ts.length) return `<p class="ad-dim">No paper trade is linked to this run${run.outcome_reason?': '+esc(run.outcome_reason):''}.</p>`;
  return ts.map(t=>{
    const legs=t.legs&&t.legs.length?`<h3>Legs actually selected</h3><table class="ad-t"><thead><tr><th>Contract</th><th>Order side</th><th>Position</th><th>Entry premium</th></tr></thead><tbody>${t.legs.map(l=>`<tr><td>${esc(l.contract)}</td><td>${esc(l.side)}</td><td>${esc(l.position)}</td><td>${esc(num(l.entry_premium))}</td></tr>`).join('')}</tbody></table>`:'';
    const fills=(t.fills||[]).length?`<h3>Paper fills (ledger)</h3><table class="ad-t"><thead><tr><th>Time</th><th>Side</th><th>Purpose</th><th>Units</th><th>Price</th><th>Costs</th></tr></thead><tbody>${t.fills.map(f=>`<tr><td>${esc(ist(f.ts,true,true))}</td><td>${esc(f.side)}</td><td>${esc(f.purpose)}</td><td>${esc(f.qty)}</td><td>${esc(num(f.price))}</td><td>${esc(rs(f.costs_total))}</td></tr>`).join('')}</tbody></table>`
      :(t.fills_note?`<p class="ad-dim">${esc(t.fills_note)}</p>`:'');
    const orders=(t.orders||[]).length?`<h3>Paper orders</h3><table class="ad-t"><thead><tr><th>Order</th><th>Side</th><th>Purpose</th><th>Status</th><th>Filled</th></tr></thead><tbody>${t.orders.map(o=>`<tr><td><code>${esc(o.client_order_id)}</code></td><td>${esc(o.side)}</td><td>${esc(o.purpose)}</td><td>${esc(o.status==='FILLED'?'Filled':o.status==='SUBMITTED'||o.status==='OPEN'?'Submitted':o.status)}</td><td>${esc(o.filled_qty)}/${esc(o.requested_qty)}</td></tr>`).join('')}</tbody></table>`:'';
    const open=t.status==='open'||t.status==='OPEN';
    const sig=run.signal?.direction;
    return `<div class="ad-card"><h2>${esc(t.label||t.contract||t.trade_id)} ${badge(open?'open':t.status,open?'run':'ok')}${t.book?` ${badge(t.book+' book','n')}`:''}</h2>
     <dl class="ad-kv"><dt>Trade</dt><dd><code>${esc(t.trade_id)}</code></dd>
      <dt>Underlying (signal)</dt><dd>${esc(t.underlying||run.market)}</dd>
      <dt>Market signal</dt><dd>${esc(sig||'—')}${run.signal?` <span class="ad-dim">(${esc(run.signal.basis)})</span>`:''}</dd>
      <dt>Contract traded</dt><dd>${esc(t.contract||'—')}${t.expiry?' · expiry '+esc(t.expiry):''}</dd>
      ${t.entry_side?`<dt>Order sides</dt><dd>entry ${esc(t.entry_side)} · exit ${esc(t.exit_side||'—')} <span class="ad-dim">(position ${esc(t.direction)})</span></dd>`:''}
      <dt>Size</dt><dd>${esc(t.lots??'—')} lot(s)${t.lot_size?` × ${esc(t.lot_size)}`:''}${t.units?` = ${esc(t.units)} units`:''}</dd>
      <dt>Opened</dt><dd>${esc(ist(t.opened,true,true))}</dd><dt>Closed</dt><dd>${t.closed?esc(ist(t.closed,true,true)):'not closed'}</dd>
      ${t.entry_avg!=null?`<dt>Entry / exit average</dt><dd>${esc(num(t.entry_avg))} / ${esc(num(t.exit_avg))}</dd>`:''}
      ${t.target_rs!=null?`<dt>Target / stop (Rs)</dt><dd>${esc(rs(t.target_rs))} / ${esc(rs(t.stop_rs))}</dd>`:''}
      <dt>Exit reason</dt><dd>${esc(t.exit_reason||(open?'still open':'—'))}</dd>
      <dt>${open?'Unrealised P&amp;L (latest mark)':'Realised P&amp;L'}</dt><dd>${open?`${esc(srs(t.mark?.pnl_rs??t.mtm))}${t.mark?.at?' at '+esc(ist(t.mark.at,true)):''}`:`net ${esc(srs(t.net_pnl))}${t.gross_pnl!=null?` · gross ${esc(srs(t.gross_pnl))}`:''}${t.costs!=null?` · costs ${esc(rs(t.costs))}`:''}`} <span class="ad-dim">(${esc(t.pnl_basis||'')})</span></dd>
      ${run.strategy?`<dt>Strategy version</dt><dd>${esc(run.strategy.name)} · ${esc(run.strategy.version||'—')}</dd>`:''}</dl>
     ${legs}${orders}${fills}${t.exit_plan?`<h3>Exit plan attached to the position</h3>${kv(t.exit_plan)}`:''}
     <p class="ad-dim">From the paper ledger, as recorded. Opening this view never changes a position or its exit plan.</p></div>`;
  }).join('');
}

/* ---------------------------------------------------------------- chart (existing sources only) */
const CH={};
function chartShell(run){ setTimeout(()=>drawChart(run),0); return '<p class="ad-dim">Loading chart…</p>'; }
async function drawChart(run){
  const el=q('#ad-chart',sec); if(!el) return;
  const day=String(run.started||'').slice(0,10);
  try{
    if(run.workflow.startsWith('sf-')){
      const t=run.trade; const sym=t?.underlying;
      if(!sym){ el.innerHTML='<p class="ad-dim">This run has no traded contract to chart. (The screening bars are in the Stock screening node.)</p>'; return; }
      const k='fut:'+sym+':'+day; let v=CH[k];
      if(v===undefined){ v=null;
        if(fbMode()){ const r=await fetch(`${SRC.db}/candles/fut/${encodeURIComponent(sym)}.json`,{cache:'no-store'}); v=r.ok?await r.json():null; if(v&&v.session!==day) v={wrongSession:v.session}; }
        else if(apiMode()){ try{ v=await get('/api/pulse/candles?symbol='+encodeURIComponent(sym)+'&day='+day); }catch(e){ v={err:e.message}; } }
        CH[k]=v; }
      if(!v||v.err||v.wrongSession||!(v.c||[]).length){
        el.innerHTML=`<p class="ad-note ad-wait">Contract chart unavailable for ${esc(t.contract)} on ${esc(day)}: ${esc(v?.wrongSession?`the public site keeps candles for the newest session only (${v.wrongSession})`:v?.err||'no candles published')}.</p>`+fillTable(t); return; }
      el.innerHTML=`<h3>Derivative contract: ${esc(t.contract)} <span class="ad-dim">(15-minute candles of the nearest-month future, with VWAP)</span></h3>`+svgCandles(v,t,run)+
        `<p class="ad-dim">Markers are the recorded paper fills at their fill time and price. The screening bar is marked by time only, because the screener's price series is not this contract.</p>`;
      return;
    }
    const pnl=run.workflow.startsWith('oa-')?(run.trades||[]).filter(t=>(t.mark_history||[]).length).map(svgPnl).join(''):'';
    const und=run.market; const k='idx:'+und+':'+day; let v=CH[k];
    if(v===undefined){ v=null;
      if(apiMode()){ try{ v=await get('/api/intraday?underlying='+encodeURIComponent(und)+'&session='+day+'&every=2'); }catch(e){ v={err:e.message}; } }
      else if(fbMode()){ const node=SRC.live?.intraday?.[und]; const cand=node?Object.values(node).find(x=>x&&x.session===day&&x.rows):null; v=cand||{err:'the public site publishes this series for the current session only'}; }
      CH[k]=v; }
    if(!v||v.err||!(v.rows||[]).length){ el.innerHTML=`<p class="ad-note ad-wait">Underlying chart unavailable for ${esc(und)} on ${esc(day)}: ${esc(v?.err||'no series')}.</p>`+
      (pnl||`<p class="ad-dim">Option-premium history per leg is not recorded, so no contract chart is drawn; the entry premiums are in the Paper trade tab.</p>`); return; }
    el.innerHTML=`<h3>Underlying: ${esc(und)} parity forward <span class="ad-dim">(per minute, from the front-expiry option chain; not the spot index and not an option premium)</span></h3>`+svgLine(v,run)+
      `<p class="ad-dim">Vertical lines mark the recorded paper entry and exit times. No option-premium level is drawn on this underlying chart.</p>`+pnl;
  }catch(e){ el.innerHTML=`<p class="ad-note ad-err">Chart failed: ${esc(e.message)}</p>`; }
}
function fillTable(t){ return (t.fills||[]).length?`<table class="ad-t ad-sm"><thead><tr><th>Fill time</th><th>Side</th><th>Price</th></tr></thead><tbody>${t.fills.map(f=>`<tr><td>${esc(ist(f.ts,true,true))}</td><td>${esc(f.side)} ${esc(f.purpose)}</td><td>${esc(num(f.price))}</td></tr>`).join('')}</tbody></table>`:''; }
function hm(s){ const m=String(s||'').match(/T?(\d\d):(\d\d)/); return m?(+m[1])*60+(+m[2]):null; }
function svgCandles(v,t,run){
  /* v: the site's candle format {t:[HH:MM], o,h,l,c,vwap:[...]} (quant/market_pulse.fut_candles) */
  const N=v.c.length, W=900,H=300,pl=60,pr=12,pt=14,pb=26, M=v.minutes||15;
  const ts=v.t.map(hm); const fp=(t.fills||[]).map(f=>f.price).filter(fin);
  const lo=Math.min(...v.l,...fp,...(v.vwap||[]).filter(fin)), hi=Math.max(...v.h,...fp,...(v.vwap||[]).filter(fin));
  const t0=Math.min(...ts), t1=Math.max(...ts)+M;
  const X=m=>pl+(m-t0)/((t1-t0)||1)*(W-pl-pr), Y=p=>pt+(hi-p)/((hi-lo)||1)*(H-pt-pb);
  const bw=Math.max(2,(W-pl-pr)/Math.max(N,1)*0.6);
  const body=v.c.map((c,i)=>{const o=v.o[i],x=X(ts[i]+M/2),up=c>=o;return `<line x1="${x.toFixed(1)}" x2="${x.toFixed(1)}" y1="${Y(v.h[i]).toFixed(1)}" y2="${Y(v.l[i]).toFixed(1)}" class="ad-wick ${up?'ad-up':'ad-dn'}"/><rect x="${(x-bw/2).toFixed(1)}" y="${Y(Math.max(o,c)).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1,Math.abs(Y(o)-Y(c))).toFixed(1)}" class="${up?'ad-up':'ad-dn'}"><title>${esc(v.t[i])} O ${num(o)} H ${num(v.h[i])} L ${num(v.l[i])} C ${num(c)}</title></rect>`;}).join('');
  const vw=(v.vwap||[]).map((w,i)=>fin(w)?`${X(ts[i]+M/2).toFixed(1)},${Y(w).toFixed(1)}`:'').filter(Boolean).join(' ');
  const lbl=(x,y,txt)=>{const right=x>W-230;return `<text x="${(right?x-10:x+10).toFixed(1)}" y="${Math.max(pt+10,Math.min(H-pb-4,y)).toFixed(1)}" text-anchor="${right?'end':'start'}" class="ad-ax ad-lbl">${txt}</text>`;};
  const fills=(t.fills||[]).map(f=>{const m=hm(String(f.ts).slice(11));if(m==null||m<t0||m>t1)return'';const x=X(m),y=Y(f.price);const up=f.purpose==='OPEN';
    return `<g><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="6" class="ad-fill ad-fill-${up?'in':'out'}"/>${lbl(x,y+(up?22:-14),`${esc(up?'entry':'exit')} ${esc(f.side)} ${esc(num(f.price))} @ ${esc(String(f.ts).slice(11,16))}`)}</g>`;}).join('');
  const sb=t.signal_bar?hm(String(t.signal_bar).slice(11)):null;
  const sig=sb!=null&&sb>=t0&&sb<=t1?`<line x1="${X(sb).toFixed(1)}" x2="${X(sb).toFixed(1)}" y1="${pt}" y2="${H-pb}" class="ad-vline"/>${lbl(X(sb),H-pb-6,`screening bar ${esc(String(t.signal_bar).slice(11,16))}`)}`:'';
  const ticks=[lo,(lo+hi)/2,hi].map(p=>`<text x="4" y="${(Y(p)+4).toFixed(1)}" class="ad-ax">${esc(num(p))}</text>`).join('');
  const xt=v.t.map((x,i)=>[x,i]).filter(([x])=>/^(09:15|11:15|13:15|15:15)$/.test(x)).map(([x,i])=>`<text x="${X(ts[i]).toFixed(1)}" y="${H-6}" class="ad-ax" text-anchor="middle">${esc(x)}</text>`).join('');
  return `<svg class="ad-chartsvg" viewBox="0 0 ${W} ${H}" role="img" aria-label="15-minute candles of ${esc(t.contract)} with VWAP and the recorded paper fills">${ticks}${xt}${body}${vw?`<polyline points="${vw}" class="ad-vwap"/>`:''}${sig}${fills}</svg>`;
}
function svgPnl(t){
  /* the paper position's P&L as the position monitor recorded it each minute (net of estimated costs) */
  const h=t.mark_history.filter(x=>fin(x[1])); if(h.length<2) return '';
  const W=900,H=180,pl=70,pr=12,pt=12,pb=22; const ts=h.map(x=>hm(String(x[0]).slice(11))); const ys=h.map(x=>x[1]);
  const lo=Math.min(0,...ys,t.stop_rs??0), hi=Math.max(0,...ys,t.target_rs??0); const t0=Math.min(...ts), t1=Math.max(...ts);
  const X=m=>pl+(m-t0)/((t1-t0)||1)*(W-pl-pr), Y=p=>pt+(hi-p)/((hi-lo)||1)*(H-pt-pb);
  const path=h.map((x,i)=>`${i?'L':'M'}${X(ts[i]).toFixed(1)},${Y(x[1]).toFixed(1)}`).join(' ');
  const lvl=(v,l)=>fin(v)?`<line x1="${pl}" x2="${W-pr}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="ad-vline"/><text x="${pl+4}" y="${(Y(v)-3).toFixed(1)}" class="ad-ax">${esc(l)} ${esc(rs(v))}</text>`:'';
  return `<h3>Paper position P&amp;L: ${esc(t.label||'')} (${esc(t.book)} book) <span class="ad-dim">(rupees, net of estimated costs, marked each minute; not a price)</span></h3>
   <svg class="ad-chartsvg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Recorded P&L of ${esc(t.trade_id)}">${lvl(0,'zero')}${lvl(t.target_rs,'target')}${lvl(t.stop_rs,'stop')}<path d="${path}" class="ad-line"/></svg>`;
}
function svgLine(v,run){
  const rows=v.rows.filter(r=>fin(r.forward)); const W=900,H=280,pl=64,pr=12,pt=14,pb=26;
  const ts=rows.map(r=>hm(r.ts)); const ys=rows.map(r=>r.forward); const lo=Math.min(...ys), hi=Math.max(...ys);
  const t0=Math.min(...ts), t1=Math.max(...ts); const X=m=>pl+(m-t0)/((t1-t0)||1)*(W-pl-pr), Y=p=>pt+(hi-p)/((hi-lo)||1)*(H-pt-pb);
  const path=rows.map((r,i)=>`${i?'L':'M'}${X(ts[i]).toFixed(1)},${Y(r.forward).toFixed(1)}`).join(' ');
  const marks=(run.trades||[]).flatMap(t=>[['entry '+(t.book||''),t.opened],['exit '+(t.book||''),t.closed]]).filter(x=>x[1]&&String(x[1]).slice(0,10)===String(run.started).slice(0,10))
    .map(([l,s],i)=>{const m=hm(s);if(m==null||m<t0||m>t1)return'';return `<line x1="${X(m)}" x2="${X(m)}" y1="${pt}" y2="${H-pb}" class="ad-vline"/><text x="${X(m)+4}" y="${pt+12+i*12}" class="ad-ax">${esc(l)} ${esc(String(s).slice(11,16))}</text>`;}).join('');
  const ticks=[lo,(lo+hi)/2,hi].map(p=>`<text x="4" y="${Y(p)+4}" class="ad-ax">${esc(num(p))}</text>`).join('');
  return `<svg class="ad-chartsvg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(run.market)} parity forward for ${esc(v.session)}">${ticks}<path d="${path}" class="ad-line"/>${marks}</svg>`;
}

/* ---------------------------------------------------------------- live view (several runs at once) */
function liveView(w){
  const active=(w.runs||[]).filter(r=>r.status==='RUNNING'||r.outcome==='position_open');
  const states={}, why={};
  const rank={running:6,waiting:5,error:4,completed:3,rejected:2,skipped:1,unknown:0};
  (w.agents||[]).forEach(a=>{ const ss=active.map(r=>r.states?.[a.id]).filter(Boolean); states[a.id]=ss.sort((x,y)=>(rank[y]||0)-(rank[x]||0))[0]||'unknown';
    why[a.id]=active.filter(r=>['running','waiting'].includes(r.states?.[a.id])).map(r=>r.run_id).join(', '); });
  return `<div class="ad-work"><div class="ad-gwrap"><div class="ad-gbar"><b>${esc(w.name)}</b> · every active run at once (${active.length})</div>${graph(w,states,[],why)}
    <div class="ad-replay">Each node shows its busiest state across the active runs below. Click a run to inspect its own evidence; runs never mix.</div></div>
   <aside class="ad-panel"><h2>Active runs</h2>${active.length?`<ul class="ad-plain">${active.map(r=>`<li><button class="ad-link" data-open="${esc(r.run_id)}" data-openwf="${esc(w.id)}">${esc(ist(r.started,true,true))}</button> · ${esc(outcomeText(r))}<div class="ad-mini">${(w.agents||[]).filter(a=>['running','waiting'].includes(r.states?.[a.id])).map(a=>`${stBadge(r.states[a.id])} ${esc(a.name)}`).join(' ')||'—'}</div></li>`).join('')}</ul>`
     :`<p class="ad-dim">No run is active now${IDX?.market?.open?'':' (market closed)'}. Agents are idle until the next scheduled scan; idle is normal, not broken.</p>`}</aside></div>`;
}

/* ---------------------------------------------------------------- events */
function bind(){
  qa('[data-mk]',sec).forEach(b=>b.onclick=()=>{S.market=b.dataset.mk; S.inst=S.market==='STOCKS'?'futures':(S.inst||'options'); resetRun(); });
  qa('[data-in]',sec).forEach(b=>b.onclick=()=>{S.inst=b.dataset.in; resetRun(); });
  qa('[data-hz]',sec).forEach(b=>b.onclick=()=>{S.horizon=b.dataset.hz; resetRun(); });
  const wf=q('[data-wf]',sec); if(wf) wf.onchange=()=>{S.wf=wf.value; resetRun(true); };
  qa('[data-wfgo]',sec).forEach(b=>b.onclick=()=>{S.wf=b.dataset.wfgo; resetRun(true); });
  const st=q('[data-stock]',sec); if(st){ st.onchange=()=>{S.stock=st.value.trim().toUpperCase(); resetRun(); }; }
  const rn=q('[data-run]',sec); if(rn) rn.onchange=()=>{ const v=rn.value; S.run=v; S.pinned=!(v==='latest'||v==='live'); S.node=null; writeHash(); paint(); };
  const lt=q('[data-latest]',sec); if(lt) lt.onclick=()=>{S.run='latest';S.pinned=false;writeHash();paint();};
  qa('[data-tab]',sec).forEach(b=>b.onclick=()=>{S.tab=b.dataset.tab; paint();});
  qa('[data-close]',sec).forEach(b=>b.onclick=()=>{S.node=null; paint();});
  qa('[data-pick]',sec).forEach(b=>b.onclick=()=>{S.node=b.dataset.pick; paint().then(()=>q(`#agentdesk [data-node="${CSS.escape(S.node)}"]`)?.focus());});
  qa('[data-open]',sec).forEach(b=>b.onclick=()=>{ const id=b.dataset.open, wfid=b.dataset.openwf;
    if(wfid&&wfid.startsWith('sf-')){ S.market='STOCKS'; S.inst='futures'; S.horizon=wfid.slice(3); }
    S.run=id; S.pinned=true; S.node=null; writeHash(); paint(); });
  const rp=q('[data-replay]',sec); if(rp) rp.onclick=()=>{ const w=curWf(); const id=curRunId(w); const d=DET[id]?.data; if(d) replay(d); };
  const nodes=qa('.ad-node,.ad-fnode',sec);
  nodes.forEach((g,i)=>{
    g.onclick=()=>{ S.node=S.node===g.dataset.node?null:g.dataset.node; paint().then(()=>q(`#agentdesk [data-node="${CSS.escape(g.dataset.node)}"]`)?.focus()); };
    g.onkeydown=e=>{ if(e.key==='Enter'||e.key===' '){e.preventDefault();g.onclick();}
      else if(['ArrowRight','ArrowDown','ArrowLeft','ArrowUp'].includes(e.key)){e.preventDefault(); const d=['ArrowRight','ArrowDown'].includes(e.key)?1:-1; nodes[(i+d+nodes.length)%nodes.length].focus();}
      else if(e.key==='Escape'){S.node=null;paint();} };
  });
}
function resetRun(keepWf){ S.run='latest'; S.pinned=false; S.node=null; if(!keepWf) S.wf=null; writeHash(); paint(); }

let RZ=null, WASN=NARROW();
addEventListener('resize',()=>{ clearTimeout(RZ); RZ=setTimeout(()=>{ if(NARROW()!==WASN){ WASN=NARROW(); if(sec.classList.contains('on')) paint(); } },200); });
window.AGENTDESK={_state:S,refresh};     // for tests and debugging only (read-only)
})();
