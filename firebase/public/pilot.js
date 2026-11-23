/* Agent Pilot: a simple, immersive view of your agents (a separate tab beside the
   Index Agent Desk, which is unchanged). One constellation of agents, a live feed
   of every recorded call saying WHICH AGENT decided what, a slide-in inspector,
   and a dock of views. Original implementation; the layout idea (constellation +
   call feed + inspector + dock) is inspired by a reference project, no code or
   assets copied.

   READ-ONLY, like the desk: it only fetches the same data (/api/agentdesk, or
   Firebase /agentdesk on the public site). It never starts a run, never places or
   changes an order and never calls a model. Everything shown is a recorded event. */
(function(){
'use strict';
const q=(s,r=document)=>r.querySelector(s), qa=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fin=v=>v!=null&&v!==''&&isFinite(v);
const rs=v=>fin(v)?(v<0?'−':'')+'₹'+Math.abs(Math.round(v)).toLocaleString('en-IN'):'—';
const srs=v=>fin(v)?(v>0?'+':'')+rs(v):'—';
const num=(v,d=2)=>fin(v)?Number(v).toLocaleString('en-IN',{maximumFractionDigits:d}):(v??'—');
const MON=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function ist(s,withDate=true,sec=false){
  if(!s) return '—'; const m=String(s).match(/^(\d{4})-(\d\d)-(\d\d)(?:T(\d\d):(\d\d)(?::(\d\d))?)?/); if(!m) return String(s);
  const t=m[4]?`${m[4]}:${m[5]}${sec&&m[6]?':'+m[6]:''}`:''; return (withDate?`${+m[3]} ${MON[+m[2]-1]}`+(t?' ':''):'')+(t?t+' IST':'');
}
const REDUCED=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
const NARROW=()=>matchMedia('(max-width: 640px)').matches;
const fbMode=()=>typeof SRC!=='undefined'&&SRC.mode==='firebase';
const apiMode=()=>!fbMode()&&typeof get==='function';
const PALETTE=['#06b6d4','#8b5cf6','#a855f7','#ec4899','#10b981','#f59e0b','#3b82f6','#14b8a6','#f43f5e','#84cc16','#f97316','#0ea5e9'];
const CHIP={ok:['ok','ok'],fail:['fail','fail'],stop:['stop','stop'],trade:['trade','trade'],exit:['exit','exit'],error:['err','error'],wait:['wait','waiting']};
const STATUS={completed:['ok','Done'],running:['run','Working'],waiting:['wait','Waiting'],rejected:['stop','No trade'],skipped:['idle','Idle'],
  error:['err','Error'],unknown:['idle','No record'],not_reached:['idle','Not reached'],notrun:['idle','Not run yet']};
const chip=(c)=>{const x=CHIP[c]||CHIP.ok;return `<span class="ap-chip ap-c-${x[0]}">${esc(x[1])}</span>`;};
const stChip=(s)=>{const x=STATUS[s]||STATUS.unknown;return `<span class="ap-chip ap-c-${x[0]}">${esc(x[1])}</span>`;};

/* ---------------------------------------------------------------- section + nav */
const main=q('main'); if(!main) return;
const sec=document.createElement('section'); sec.id='agentpilot'; sec.setAttribute('aria-label','Agent Pilot');
sec.innerHTML=`<div class="ap-shell">
  <header class="ap-top">
    <div class="ap-brand"><span class="ap-mark" aria-hidden="true"></span><div><b>AGENT PILOT</b><small>your agents, call by call</small></div></div>
    <span class="ap-pill ap-paper">PAPER</span>
    <div class="ap-seg" id="ap-mk" role="tablist" aria-label="Market"></div>
    <div class="ap-seg" id="ap-in" role="tablist" aria-label="Instrument"></div>
    <select id="ap-wf" aria-label="Workflow" hidden></select>
    <span class="ap-spacer"></span>
    <div class="ap-clock" id="ap-clock" aria-live="off"></div>
    <div class="ap-seg ap-mode" role="group" aria-label="Detail level"><button data-mode="beginner">Beginner</button><button data-mode="pro">Pro</button></div>
  </header>
  <div class="ap-ticker" id="ap-ticker" role="status" aria-live="polite"></div>
  <div class="ap-stage" id="ap-stage"></div>
  <nav class="ap-dock" aria-label="Agent Pilot views">
    ${[['sky','Constellation','M12 2l2.2 6.8H21l-5.6 4.1 2.1 6.9L12 15.6 6.5 19.8l2.1-6.9L3 8.8h6.8z'],
       ['calls','Agent calls','M4 6h16M4 12h16M4 18h10'],
       ['signals','Signals','M13 2L4 14h7l-1 8 9-12h-7z'],
       ['chart','Chart','M4 19V5M4 19h16M8 15l3-4 3 2 4-6'],
       ['trades','Paper trades','M6 3h9l3 3v15H6zM9 9h6M9 13h6M9 17h4'],
       ['about','How it works','M12 22a10 10 0 110-20 10 10 0 010 20zM12 16v-4M12 8h.01']]
      .map(([k,l,d])=>`<button data-view="${k}" aria-label="${l}" title="${l}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg><span>${l}</span></button>`).join('')}
  </nav></div>`;
main.append(sec);
const btn=document.createElement('button'); btn.dataset.t='agentpilot'; btn.textContent='Agent Pilot'; btn.setAttribute('aria-label','Agent Pilot');
const after=q('nav button[data-t="agentdesk"]')||q('nav button[data-t="sfut"]');
after?after.after(btn):(q('nav .chapters')||q('nav')).append(btn);
function show(){
  qa('nav button[data-t]').forEach(x=>{x.classList.toggle('on',x===btn);x.setAttribute('aria-current',x===btn?'page':'false');});
  qa('main section').forEach(s=>s.classList.toggle('on',s===sec));
  writeHash(); refresh(true);
}
btn.addEventListener('click',()=>{ if(!btn.isConnected) return; show(); });
/* the desk script may insert its own button later: keep Agent Pilot right after it */
setTimeout(()=>{const d=q('nav button[data-t="agentdesk"]'); if(d&&d.nextSibling!==btn) d.after(btn);},0);

/* ---------------------------------------------------------------- state */
let MODE='beginner'; try{MODE=localStorage.getItem('ap-mode')||'beginner';}catch(e){}
const S={market:'NIFTY',inst:'options',wf:null,run:null,pinned:false,agent:null,view:'sky',allMarkets:false};
let IDX=null, LASTOK=0, ERR=null, TIMER=null, SEEN={}, CLOCK=null;
const DET={};
const RE=/^#agentpilot(?:\/(NIFTY|BANKNIFTY|SENSEX|STOCKS))?(?:\/(futures|options))?(?:\/([^/]+))?$/;
function fromHash(){ const m=location.hash.match(RE); if(!m) return false; S.market=m[1]||S.market; S.inst=S.market==='STOCKS'?'futures':(m[2]||S.inst);
  if(m[3]){S.run=decodeURIComponent(m[3]);S.pinned=true;} return true; }
if(fromHash()){ show(); addEventListener('load',()=>[50,400,1200].forEach(ms=>setTimeout(()=>{if(location.hash.startsWith('#agentpilot')&&!sec.classList.contains('on'))show();},ms)),{once:true}); }
addEventListener('hashchange',()=>{ if(!location.hash.startsWith('#agentpilot')||!fromHash()) return; S.agent=null; sec.classList.contains('on')?paint():show(); });
function writeHash(){ if(!sec.classList.contains('on')) return;
  history.replaceState(null,'','#agentpilot/'+S.market+'/'+S.inst+(S.pinned&&S.run?'/'+encodeURIComponent(S.run):'')); }

/* ---------------------------------------------------------------- data (GET only, same as the desk) */
async function fetchIndex(){
  if(fbMode()){ const r=await fetch(`${SRC.db}/agentdesk/index.json`,{cache:'no-store'}); if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); }
  if(apiMode()) return get('/api/agentdesk');
  throw new Error('no data source');
}
async function fetchRun(id){
  if(fbMode()){ const k=String(id).replace(/[.$#[\]/]/g,'_'); const r=await fetch(`${SRC.db}/agentdesk/runs/${encodeURIComponent(k)}.json`,{cache:'no-store'}); if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); }
  if(apiMode()) return get('/api/agentdesk/run?id='+encodeURIComponent(id));
  return null;
}
async function runData(id,sum){
  if(!id) return null; const c=DET[id];
  if(!c||(sum&&JSON.stringify(sum.states)!==JSON.stringify(c.states))){
    try{ const d=await fetchRun(id); DET[id]=d&&d.run_id?{data:d,states:sum?.states}:{missing:true}; }catch(e){ DET[id]={err:e.message}; }
  }
  return DET[id];
}
async function refresh(force){
  if(!sec.classList.contains('on')) return;
  if(force||Date.now()-LASTOK>25000){
    try{ const v=await fetchIndex(); if(v&&v.schema){IDX=v;LASTOK=Date.now();ERR=null;} else if(!IDX) ERR='no desk data published yet'; }
    catch(e){ ERR=e.message; }
  }
  await paint();
  clearTimeout(TIMER); TIMER=setTimeout(()=>refresh(false),30000);
  clearInterval(CLOCK); CLOCK=setInterval(tickClock,15000); tickClock();
}
document.addEventListener('visibilitychange',()=>{ if(!document.hidden&&sec.classList.contains('on')) refresh(true); });

/* ---------------------------------------------------------------- selection helpers */
const MARKETS=[['NIFTY','NIFTY 50'],['BANKNIFTY','BANK NIFTY'],['SENSEX','SENSEX'],['STOCKS','Stock Futures']];
const wfsFor=()=>((IDX?.workflows)||[]).filter(w=>w.market===S.market&&w.instrument===S.inst);
function curWf(){ const ws=wfsFor(); return ws.find(w=>w.id===S.wf)||ws[0]||null; }
function colorOf(w,id){ const i=(w?.agents||[]).findIndex(a=>a.id===id); return PALETTE[(i<0?0:i)%PALETTE.length]; }
function curRun(w){ const rs=w?.runs||[]; if(!rs.length) return null; if(S.pinned&&S.run) return rs.find(r=>r.run_id===S.run)||{run_id:S.run}; return rs[0]; }
function feedCalls(){
  const ws=S.allMarkets?(IDX?.workflows||[]):wfsFor();
  const out=[]; ws.forEach(w=>(w.calls||[]).forEach(c=>out.push(Object.assign({wf:w.id,wfName:w.name,market:w.market},c))));
  out.sort((a,b)=>String(b.at||'').localeCompare(String(a.at||''))); return out;
}
function agentName(wfId,id){ const w=(IDX?.workflows||[]).find(x=>x.id===wfId); return (w?.agents||[]).find(a=>a.id===id)?.name||id; }

/* ---------------------------------------------------------------- paint */
async function paint(){
  paintTop(); paintTicker();
  const st=q('#ap-stage',sec);
  qa('.ap-dock [data-view]',sec).forEach(b=>b.setAttribute('aria-current',b.dataset.view===S.view?'true':'false'));
  if(!IDX){ st.innerHTML=`<div class="ap-empty">${esc(ERR?`Agent data unavailable: ${ERR}.`:'Connecting to your agents…')}</div>`; return; }
  const w=curWf(); const sum=curRun(w); const det=sum?await runData(sum.run_id,sum):null; const run=det?.data||null;
  const v=S.view;
  st.innerHTML= v==='calls'?callsView() : v==='signals'?signalsView(w) : v==='chart'?chartView(run) : v==='trades'?tradesView(w,run) : v==='about'?aboutView(w) : skyView(w,run,sum,det);
  bind(w,run);
  if(v==='sky'&&run) animateNew(run);
  if(v==='chart'&&run) drawChart(run);
}
function paintTop(){
  q('#ap-mk',sec).innerHTML=MARKETS.map(([id,l])=>`<button role="tab" aria-selected="${id===S.market}" data-mk="${id}">${esc(l)}</button>`).join('');
  q('#ap-in',sec).innerHTML=S.market==='STOCKS'?`<span class="ap-pill">Stock futures</span>`:
    ['futures','options'].map(i=>`<button role="tab" aria-selected="${i===S.inst}" data-in="${i}">${i==='futures'?'Futures':'Options'}</button>`).join('');
  const ws=wfsFor(), wf=q('#ap-wf',sec), w=curWf();
  wf.hidden=ws.length<2; wf.innerHTML=ws.map(x=>`<option value="${esc(x.id)}" ${x.id===w?.id?'selected':''}>${esc(x.name)}</option>`).join('');
  qa('[data-mode]',sec).forEach(b=>b.setAttribute('aria-pressed',b.dataset.mode===MODE?'true':'false'));
}
function tickClock(){
  const el=q('#ap-clock',sec); if(!el) return;
  const t=new Date(Date.now()+(330+new Date().getTimezoneOffset())*60000);
  const hh=String(t.getHours()).padStart(2,'0'), mm=String(t.getMinutes()).padStart(2,'0');
  el.innerHTML=`<span class="ap-dot ${IDX?.market?.open?'ap-on':''}"></span><b>${IDX?.market?.label||'—'}</b><small>${hh}:${mm} IST</small>`;
}
function paintTicker(){
  const el=q('#ap-ticker',sec); const w=curWf();
  const age=IDX?.generated?Math.round((Date.now()-Date.parse(IDX.generated))/60000):null;
  const conn=ERR&&IDX?`stream disconnected, showing data from ${ist(IDX.generated,true)}`:ERR?'not connected':
    age!=null&&age>5&&IDX?.market?.open?`updates delayed ${age} min`:'connected';
  const feed=w?IDX?.feeds?.[w.feed]:null;
  el.innerHTML=`<span class="ap-dot ${ERR?'':'ap-on'}"></span> PAPER · reading recorded agent calls · ${esc(conn)}`+
    (feed?` · market data: ${esc(feed.label)}`:'')+(IDX?.generated?` · updated ${esc(ist(IDX.generated,false))}`:'');
}

/* ---------------------------------------------------------------- the constellation (main view) */
const LAYOUT={
  sf:{scheduler:[70,250],'1-market-regime':[200,150],'2-sector-ranking':[340,110],'3-stock-screening':[480,160],'4-desk-verification':[560,300],
      '5-futures-entry':[410,360],paper_broker:[620,420],'6-position-monitor':[760,300],'7-paper-exit':[880,180],notifier:[880,400]},
  pb:{'options-view':[100,240],'card-selection':[300,240],'entry-intraday':[510,140],'entry-hold':[510,350],marking:[720,240],exit:[900,240]},
  dt:{'session-data':[120,240],'entry-rule':[370,240],'stop-target':[630,240],'exit-scoring':[880,240]},
  oa:{scheduler:[60,250],'1-market-data':[170,250],'2-direction':[300,130],'3-volatility':[300,380],'4-range':[440,130],'5-view':[530,270],
      '6-strategy-selection':[650,150],'7-card-choice':[740,300],'8-entry-intraday':[880,170],'8-entry-hold':[880,400],
      '9-position-monitor':[700,440],'10-paper-exit':[530,440]}
};
const layoutFor=w=>LAYOUT[(w?.id||'').split('-')[0]]||{};
function path(a,b,bend){ const mx=(a[0]+b[0])/2,my=(a[1]+b[1])/2,dx=b[0]-a[0],dy=b[1]-a[1],L=Math.hypot(dx,dy)||1;
  const cx=mx-dy/L*bend, cy=my+dx/L*bend, t=30/L; return `M${(a[0]+dx*t).toFixed(1)},${(a[1]+dy*t).toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${(b[0]-dx*t).toFixed(1)},${(b[1]-dy*t).toFixed(1)}`; }
function sky(w,states,handoffs){
  const P=layoutFor(w); const ev=new Set((handoffs||[]).map(h=>h.from+'>'+h.to)); const pairs=new Set((w.edges||[]).map(e=>e.from+'>'+e.to));
  const edges=(w.edges||[]).filter(e=>P[e.from]&&P[e.to]).map(e=>{const k=e.from+'>'+e.to;
    return `<path class="ap-link ${ev.has(k)?'ap-link-ev':''}" d="${path(P[e.from],P[e.to],pairs.has(e.to+'>'+e.from)?24:10)}" style="--c:${colorOf(w,e.from)}" data-key="${esc(k)}"><title>${esc(ev.has(k)?'recorded hand-off: ':'configured link: ')}${esc(e.via)}</title></path>`;}).join('');
  const orbs=(w.agents||[]).filter(a=>P[a.id]).map((a,i)=>{const [x,y]=P[a.id]; const s=states[a.id]||'unknown'; const st=STATUS[s]||STATUS.unknown; const sel=S.agent===a.id;
    return `<g class="ap-orb ap-s-${st[0]}${sel?' ap-sel':''}" transform="translate(${x},${y})" style="--c:${colorOf(w,a.id)}" tabindex="0" role="button" data-agent="${esc(a.id)}" aria-pressed="${sel}" aria-label="${esc(a.name)}: ${esc(st[1])}">
      <circle class="ap-ring" r="30"/><circle class="ap-core" r="21"/><circle class="ap-shine" r="7" cx="-6" cy="-7"/>
      <text class="ap-nm" y="44" text-anchor="middle">${esc(a.name)}</text><text class="ap-role" y="58" text-anchor="middle">${esc(st[1].toUpperCase())}</text></g>`;}).join('');
  return `<svg class="ap-sky" viewBox="0 0 960 500" role="group" aria-label="Agents of ${esc(w.name)}">${edges}<g class="ap-pulses"></g>${orbs}</svg>`;
}
function orbList(w,states){
  return `<ol class="ap-orblist">${(w.agents||[]).map(a=>{const s=states[a.id]||'unknown';return `<li><button data-agent="${esc(a.id)}" style="--c:${colorOf(w,a.id)}" aria-pressed="${S.agent===a.id}"><span class="ap-odot"></span><b>${esc(a.name)}</b> ${stChip(s)}</button></li>`;}).join('')}</ol>`;
}
function skyView(w,run,sum,det){
  if(!w) return noAgents();
  const flow=(w.agents||[]).map(a=>a.name).join(' → ');
  const states=run?Object.fromEntries(Object.entries(run.nodes||{}).map(([k,v])=>[k,v.status])):
    Object.fromEntries((w.agents||[]).map(a=>[a.id,sum?.states?.[a.id]||'notrun']));
  const head=`<div class="ap-skyhead"><h2>Agent constellation</h2><p>${esc(flow)} · click an agent to see what it decided</p>
     <div class="ap-runline">${sum?`${esc(ist(sum.started,true))} · ${esc(outcome(sum))}${S.pinned?` <button class="ap-link-btn" data-live>back to latest</button>`:''}`:'No run recorded yet for this workflow'}</div></div>`;
  const feed=grouped(feedCalls()).slice(0,7);
  const feedHtml=`<div class="ap-feed" aria-label="Latest agent calls"><h3 class="ap-feedh">Latest calls</h3>${feed.length?feed.map(callLine).join(''):`<div class="ap-callline ap-quiet">No agent calls recorded yet${w.id.startsWith('oa-')?': the options agents start at 10:15 IST on trading days':''}.</div>`}
     ${feed.length?`<button class="ap-link-btn" data-view="calls">all calls →</button>`:''}</div>`;
  const insp=S.agent?inspector(w,run,S.agent):'';
  return `<div class="ap-sky-wrap">${head}<div class="ap-skygrid">${feedHtml}<div class="ap-skycell">${NARROW()?orbList(w,states):sky(w,states,run?.handoffs)}${insp}</div></div></div>`;
}
function outcome(r){ return r.outcome==='trade'?'paper trade recorded':r.outcome==='position_open'?'position open':r.status==='RUNNING'?'running':'no trade'+(r.outcome_reason?': '+r.outcome_reason:''); }
const wfShort=id=>({oa:'agents',pb:'paper book',dt:'journal',sf:String(id).split('-')[1]||''})[String(id).split('-')[0]]||id;
function grouped(cs){
  /* consecutive calls by the same agent, run and outcome become one line: "Verification fail x5" */
  const out=[];
  for(const c of cs){ const g=out[out.length-1];
    if(g&&g.agent===c.agent&&g.run_id===c.run_id&&g.chip===c.chip){ g.n++; g.texts.push(c.text); continue; }
    out.push(Object.assign({n:1,texts:[c.text]},c)); }
  return out.map(g=>g.n>1?Object.assign(g,{text:`${g.n} calls: `+g.texts.map(t=>t.replace(/^.*\sfor\s+/,'')).slice(0,6).join(', ')+(g.n>6?'…':'')}):g);
}
function callLine(c){
  return `<button class="ap-callline" title="${esc(agentName(c.wf,c.agent)+': '+c.text)}" data-call-run="${esc(c.run_id)}" data-call-wf="${esc(c.wf)}" data-call-agent="${esc(c.agent)}">
    <span class="ap-odot" style="--c:${colorOf((IDX.workflows||[]).find(x=>x.id===c.wf),c.agent)}"></span>
    <b>${esc(agentName(c.wf,c.agent))}</b>${chip(c.chip)}<span class="ap-ctext">${esc(c.text)}</span>
    <time>${esc(ist(c.at,false))}</time>${S.allMarkets?`<span class="ap-tag">${esc(c.market)}</span>`:wfsFor().length>1?`<span class="ap-tag">${esc(wfShort(c.wf))}</span>`:''}</button>`;
}
function noAgents(){
  const cap=IDX?.capabilities?.[`${S.market}:${S.inst}`]||{};
  return `<div class="ap-empty"><h2>No agents run for this selection</h2><p>${esc(Object.values(cap).map(c=>c.detail).filter(Boolean)[2]||'')}</p>
    <ul class="ap-caps">${Object.entries({contract:'Contract',market_data:'Market data',strategy:'Strategy',agent_decisions:'Agent decisions',paper_execution:'Paper execution'})
      .map(([k,l])=>`<li>${cap[k]?.ok?chip('ok'):chip('stop')} <b>${l}</b> <span>${esc(cap[k]?.detail||'')}</span></li>`).join('')}</ul></div>`;
}

/* ---------------------------------------------------------------- inspector */
function inspector(w,run,id){
  const a=(w.agents||[]).find(x=>x.id===id); if(!a) return '';
  const n=run?.nodes?.[id]||{status:run?'unknown':'notrun'};
  const calls=(w.calls||[]).filter(c=>c.agent===id).slice(0,8);
  const pro=MODE==='pro';
  const conds=(n.conditions||[]).slice(0,pro?40:6);
  return `<aside class="ap-insp" aria-label="${esc(a.name)} details">
    <div class="ap-ihead"><span class="ap-bigdot" style="--c:${colorOf(w,id)}"></span><div><h3>${esc(a.name)}</h3><small>${esc(id)}</small></div>
      <button class="ap-x" data-close aria-label="Close">✕</button></div>
    <p class="ap-desc">${esc(a.description)}</p>
    <div class="ap-tiles"><div><span>Status</span>${stChip(n.status)}</div><div><span>Decided</span><b>${esc(ist(n.completed_at,false,true))}</b></div>
      <div><span>Input</span><b>${esc(ist(n.input_at,false,true))}</b></div></div>
    <h4>What it decided</h4><div class="ap-reason">${esc(n.reason||(run?'No record of this agent for this run.':'Not run yet.'))}</div>
    ${conds.length?`<h4>Checks ${pro?'':'(Pro shows values)'}</h4><ul class="ap-checks">${conds.map(c=>`<li>${chip(String(c.result).toUpperCase()==='PASS'||['USED','INSIDE','ABOVE'].includes(String(c.result).toUpperCase())?'ok':String(c.result).toUpperCase()==='FAIL'?'fail':'ok')}<span>${esc(c.name)}</span>${pro?`<em>${esc(c.observed??'')}${c.op!=null?' '+esc(c.op)+' '+esc(c.threshold??''):''}</em>`:''}</li>`).join('')}</ul>`:''}
    ${pro&&(n.candidates||[]).length?`<h4>Stocks screened</h4><ul class="ap-checks">${n.candidates.slice(0,12).map(c=>`<li>${chip(c.qualified?'ok':'fail')}<span>${esc(c.symbol)} ${esc(c.direction||'')}</span><em>${esc(c.reason||'')}</em></li>`).join('')}</ul>`:''}
    ${pro&&n.output?`<h4>Output</h4><pre class="ap-pre">${esc(JSON.stringify(n.output,null,1).slice(0,1500))}</pre>`:''}
    <h4>Recent calls by this agent</h4>${calls.length?`<ul class="ap-mini">${calls.map(c=>`<li><time>${esc(ist(c.at,true))}</time>${chip(c.chip)} ${esc(c.text)}</li>`).join('')}</ul>`:'<p class="ap-dim">None recorded.</p>'}
    ${run&&(run.trade||(run.trades||[]).length)?`<button class="ap-btn" data-view="trades">Open the paper trade</button>`:''}
  </aside>`;
}

/* ---------------------------------------------------------------- dock views */
function callsView(){
  const cs=feedCalls();
  return `<div class="ap-panel"><div class="ap-phead"><h2>Agent calls</h2><label class="ap-toggle"><input type="checkbox" data-all ${S.allMarkets?'checked':''}> all markets</label></div>
    <p class="ap-dim">Every recorded decision, newest first, with the agent that made it. Click one to open its run.</p>
    <div class="ap-calls">${cs.length?cs.map(callLine).join(''):'<p class="ap-dim">No calls recorded yet for this selection.</p>'}</div></div>`;
}
function signalsView(w){
  const ws=wfsFor(); const runs=[]; ws.forEach(x=>(x.runs||[]).forEach(r=>runs.push(Object.assign({wfName:x.name,wf:x.id},r))));
  runs.sort((a,b)=>String(b.started).localeCompare(String(a.started)));
  const open=runs.filter(r=>r.outcome==='position_open');
  const card=r=>{const k=r.outcome==='trade'?'trade':r.outcome==='position_open'?'trade':'stop';
    return `<button class="ap-sig" data-call-run="${esc(r.run_id)}" data-call-wf="${esc(r.wf)}">${chip(r.outcome==='position_open'?'wait':k)}
      <div><b>${esc(r.market==='STOCKS'?(r.contract||'Stock futures scan'):r.market)}</b> <small>${esc(ist(r.started,true))} · ${esc(r.wfName)}</small>
      <p>${esc(r.has_trade?(r.contract||'paper trade')+' · '+outcome(r):outcome(r))}</p></div></button>`;};
  return `<div class="ap-panel"><h2>Open positions · paper</h2>${open.length?`<div class="ap-sigs">${open.map(card).join('')}</div>`:'<p class="ap-dim">Flat. Positions opened by your agents appear here.</p>'}
    <h2>Signal feed</h2><p class="ap-dim">Every run: a paper trade taken, or why there was no trade.</p><div class="ap-sigs">${runs.slice(0,60).map(card).join('')||'<p class="ap-dim">No runs recorded.</p>'}</div></div>`;
}
function tradesView(w,run){
  const ts=run?(run.trades||(run.trade?[run.trade]:[])):[];
  const list=(w?.runs||[]).filter(r=>r.has_trade).slice(0,30);
  return `<div class="ap-panel"><h2>Paper trade${ts.length>1?'s':''} of the selected run</h2>${ts.length?ts.map(t=>tradeCard(t,run)).join(''):`<p class="ap-dim">${run?'This run has no paper trade: '+esc(run.outcome_reason||''):'Select a run with a trade below.'}</p>`}
    <h2>Runs with a paper trade</h2>${list.length?`<div class="ap-sigs">${list.map(r=>`<button class="ap-sig" data-call-run="${esc(r.run_id)}" data-call-wf="${esc(w.id)}" data-goview="trades">${chip(r.outcome==='position_open'?'wait':'trade')}<div><b>${esc(r.contract||r.market)}</b><small>${esc(ist(r.started,true))}</small><p>${esc(outcome(r))}</p></div></button>`).join('')}</div>`:'<p class="ap-dim">None recorded in the published window.</p>'}</div>`;
}
function tradeCard(t,run){
  const open=String(t.status).toLowerCase()==='open';
  return `<div class="ap-trade"><div class="ap-thead"><b>${esc(t.label||t.contract||t.trade_id)}</b>${chip(open?'wait':'trade')}${t.book?`<span class="ap-tag">${esc(t.book)} book</span>`:''}</div>
    <dl class="ap-kv"><dt>Market signal</dt><dd>${esc(run?.signal?.direction||t.direction||'—')}</dd>
     <dt>Contract</dt><dd>${esc(t.contract||'—')}</dd>${t.entry_side?`<dt>Order sides</dt><dd>entry ${esc(t.entry_side)} · exit ${esc(t.exit_side||'—')}</dd>`:''}
     <dt>Size</dt><dd>${esc(t.lots??'—')} lot(s)${t.lot_size?' × '+esc(t.lot_size):''}</dd><dt>Opened</dt><dd>${esc(ist(t.opened,true,true))}</dd>
     <dt>${open?'Unrealised':'Realised'} P&amp;L</dt><dd class="${(open?(t.mark?.pnl_rs??t.mtm):t.net_pnl)>=0?'ap-up':'ap-dn'}">${open?srs(t.mark?.pnl_rs??t.mtm):srs(t.net_pnl)}</dd>
     <dt>Exit</dt><dd>${esc(t.exit_reason||(open?'still open':'—'))}${t.closed?' · '+esc(ist(t.closed,true)):''}</dd></dl>
    ${(t.legs||[]).length?`<ul class="ap-mini">${t.legs.map(l=>`<li>${chip(l.side==='BUY'?'trade':'exit')} ${esc(l.side)} ${esc(l.contract)} @ ${esc(num(l.entry_premium))}</li>`).join('')}</ul>`:''}
    ${MODE==='pro'&&(t.fills||[]).length?`<ul class="ap-mini">${t.fills.map(f=>`<li><time>${esc(ist(f.ts,false,true))}</time> ${esc(f.side)} ${esc(f.purpose)} ${esc(f.qty)} @ ${esc(num(f.price))}</li>`).join('')}</ul>`:''}</div>`;
}
function aboutView(w){
  return `<div class="ap-panel"><h2>How Agent Pilot works</h2>
    <p>Each orb is one of your agents. Lines are the hand-offs between them: <b>solid</b> when the agents' records prove the hand-off, faint when it is only configured. A dot travels along a line when a new hand-off is recorded.</p>
    <p>The feed on the left lists every recorded decision with the agent that made it. Nothing is simulated: on a closed market the agents are idle and the feed shows the last session.</p>
    <p><b>Beginner</b> shows plain sentences; <b>Pro</b> adds the measured values, thresholds and raw outputs. Opening this page never starts a run or places an order. Paper trading only.</p>
    ${w?`<h2>${esc(w.name)}</h2><ul class="ap-mini">${(w.agents||[]).map(a=>`<li><span class="ap-odot" style="--c:${colorOf(w,a.id)}"></span><b>${esc(a.name)}</b> ${esc(a.description)}</li>`).join('')}</ul>`:''}
    <p class="ap-dim">The full evidence view (checks tables, timeline, versions) stays in the Index Agent Desk.</p></div>`;
}

/* ---------------------------------------------------------------- chart (same sources as the desk) */
function chartView(run){ return `<div class="ap-panel"><h2>Chart</h2><div id="ap-chart">${run?'<p class="ap-dim">Loading…</p>':'<p class="ap-dim">Select a run first.</p>'}</div></div>`; }
const CH={};
const hm=s=>{const m=String(s||'').match(/(\d\d):(\d\d)/);return m?(+m[1])*60+(+m[2]):null;};
async function drawChart(run){
  const el=q('#ap-chart',sec); if(!el) return; const day=String(run.started||'').slice(0,10);
  try{
    if(run.workflow.startsWith('sf-')){
      const t=run.trade; if(!t){ el.innerHTML='<p class="ap-dim">This run has no traded contract to chart.</p>'; return; }
      const k='f:'+t.underlying+day; let v=CH[k];
      if(v===undefined){ v=null;
        if(fbMode()){ const r=await fetch(`${SRC.db}/candles/fut/${encodeURIComponent(t.underlying)}.json`,{cache:'no-store'}); v=r.ok?await r.json():null; if(v&&v.session!==day) v={err:`candles are published for the newest session only (${v.session})`}; }
        else if(apiMode()){ try{ v=await get('/api/pulse/candles?symbol='+encodeURIComponent(t.underlying)+'&day='+day); }catch(e){ v={err:e.message}; } }
        CH[k]=v; }
      if(!v||v.err||!(v.c||[]).length){ el.innerHTML=`<p class="ap-dim">Contract chart unavailable for ${esc(t.contract)}: ${esc(v?.err||'no candles')}.</p>`; return; }
      el.innerHTML=`<p class="ap-dim">Derivative contract <b>${esc(t.contract)}</b> · 15-minute candles with VWAP · dots are the recorded paper fills</p>`+candles(v,t); return;
    }
    const pn=(run.trades||[]).filter(t=>(t.mark_history||[]).length>1);
    if(pn.length){ el.innerHTML=pn.map(pnlLine).join(''); return; }
    el.innerHTML='<p class="ap-dim">No per-minute series is recorded for this run. The Index Agent Desk shows the underlying chart where available.</p>';
  }catch(e){ el.innerHTML=`<p class="ap-dim">Chart failed: ${esc(e.message)}</p>`; }
}
function candles(v,t){
  const N=v.c.length,W=900,H=300,pl=58,pr=12,pt=14,pb=24,M=v.minutes||15; const ts=v.t.map(hm); const fp=(t.fills||[]).map(f=>f.price).filter(fin);
  const lo=Math.min(...v.l,...fp), hi=Math.max(...v.h,...fp), t0=Math.min(...ts), t1=Math.max(...ts)+M;
  const X=m=>pl+(m-t0)/((t1-t0)||1)*(W-pl-pr), Y=p=>pt+(hi-p)/((hi-lo)||1)*(H-pt-pb), bw=Math.max(2,(W-pl-pr)/N*0.6);
  const body=v.c.map((c,i)=>{const o=v.o[i],x=X(ts[i]+M/2),u=c>=o;return `<line x1="${x}" x2="${x}" y1="${Y(v.h[i])}" y2="${Y(v.l[i])}" class="${u?'ap-up':'ap-dn'}"/><rect x="${x-bw/2}" y="${Y(Math.max(o,c))}" width="${bw}" height="${Math.max(1,Math.abs(Y(o)-Y(c)))}" class="${u?'ap-upf':'ap-dnf'}"/>`;}).join('');
  const vw=(v.vwap||[]).map((x,i)=>fin(x)?`${X(ts[i]+M/2).toFixed(1)},${Y(x).toFixed(1)}`:'').filter(Boolean).join(' ');
  const fills=(t.fills||[]).map(f=>{const m=hm(String(f.ts).slice(11));if(m==null)return'';const x=X(m),y=Y(f.price),r=x>W-200;
    return `<circle cx="${x}" cy="${y}" r="6" class="ap-fill"/><text x="${r?x-10:x+10}" y="${y-10}" text-anchor="${r?'end':'start'}" class="ap-ax ap-lbl">${esc(f.purpose==='OPEN'?'entry':'exit')} ${esc(f.side)} ${esc(num(f.price))}</text>`;}).join('');
  return `<svg class="ap-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Candles of ${esc(t.contract)}">${[lo,hi].map(p=>`<text x="4" y="${Y(p)+4}" class="ap-ax">${esc(num(p))}</text>`).join('')}${body}<polyline points="${vw}" class="ap-vwap"/>${fills}</svg>`;
}
function pnlLine(t){
  const h=t.mark_history.filter(x=>fin(x[1])), W=900,H=200,pl=70,pr=12,pt=12,pb=22, ts=h.map(x=>hm(String(x[0]).slice(11))), ys=h.map(x=>x[1]);
  const lo=Math.min(0,...ys,t.stop_rs??0), hi=Math.max(0,...ys,t.target_rs??0), t0=Math.min(...ts), t1=Math.max(...ts);
  const X=m=>pl+(m-t0)/((t1-t0)||1)*(W-pl-pr), Y=p=>pt+(hi-p)/((hi-lo)||1)*(H-pt-pb);
  const lvl=(v,l)=>fin(v)?`<line x1="${pl}" x2="${W-pr}" y1="${Y(v)}" y2="${Y(v)}" class="ap-lvl"/><text x="${pl+4}" y="${Y(v)-3}" class="ap-ax">${esc(l)} ${esc(rs(v))}</text>`:'';
  return `<p class="ap-dim"><b>${esc(t.label||'')}</b> (${esc(t.book)} book) · paper P&amp;L in rupees, marked each minute (not a price)</p>
    <svg class="ap-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="P&L of ${esc(t.trade_id)}">${lvl(0,'zero')}${lvl(t.target_rs,'target')}${lvl(t.stop_rs,'stop')}<path class="ap-pnl" d="${h.map((x,i)=>`${i?'L':'M'}${X(ts[i]).toFixed(1)},${Y(x[1]).toFixed(1)}`).join(' ')}"/></svg>`;
}

/* ---------------------------------------------------------------- motion (only for recorded, new hand-offs) */
function animateNew(run){
  const ids=(run.handoffs||[]).map(h=>h.event_id+'|'+h.to);
  if(!SEEN[run.run_id]){ SEEN[run.run_id]=new Set(ids); return; }
  const fresh=(run.handoffs||[]).filter(h=>!SEEN[run.run_id].has(h.event_id+'|'+h.to)); ids.forEach(i=>SEEN[run.run_id].add(i));
  if(!REDUCED()) fresh.slice(-6).forEach((h,i)=>setTimeout(()=>pulse(h.from+'>'+h.to),i*350));
}
function pulse(k){
  const p=qa('#agentpilot .ap-link').find(x=>x.dataset.key===k), g=q('#agentpilot .ap-pulses'); if(!p||!g) return;
  const c=document.createElementNS('http://www.w3.org/2000/svg','circle'); c.setAttribute('r','5'); c.setAttribute('class','ap-travel');
  const am=document.createElementNS('http://www.w3.org/2000/svg','animateMotion'); am.setAttribute('dur','1s'); am.setAttribute('fill','freeze'); am.setAttribute('path',p.getAttribute('d'));
  c.append(am); g.append(c); try{am.beginElement();}catch(e){} setTimeout(()=>c.remove(),1200);
}

/* ---------------------------------------------------------------- events */
function bind(w,run){
  qa('[data-mk]',sec).forEach(b=>b.onclick=()=>{S.market=b.dataset.mk; S.inst=S.market==='STOCKS'?'futures':S.inst; reset();});
  qa('[data-in]',sec).forEach(b=>b.onclick=()=>{S.inst=b.dataset.in; reset();});
  const wf=q('#ap-wf',sec); wf.onchange=()=>{S.wf=wf.value; S.pinned=false; S.run=null; S.agent=null; writeHash(); paint();};
  qa('[data-mode]',sec).forEach(b=>b.onclick=()=>{MODE=b.dataset.mode; try{localStorage.setItem('ap-mode',MODE);}catch(e){} paint();});
  qa('[data-view]',sec).forEach(b=>b.onclick=()=>{S.view=b.dataset.view; paint();});
  qa('[data-close]',sec).forEach(b=>b.onclick=()=>{S.agent=null; paint();});
  qa('[data-live]',sec).forEach(b=>b.onclick=()=>{S.pinned=false; S.run=null; writeHash(); paint();});
  qa('[data-all]',sec).forEach(b=>b.onchange=()=>{S.allMarkets=b.checked; paint();});
  qa('[data-call-run]',sec).forEach(b=>b.onclick=()=>{ const wfid=b.dataset.callWf; const wx=(IDX.workflows||[]).find(x=>x.id===wfid);
    if(wx){ S.market=wx.market; S.inst=wx.instrument; S.wf=wx.id; }
    S.run=b.dataset.callRun; S.pinned=true; S.agent=b.dataset.callAgent||null; S.view=b.dataset.goview||'sky'; writeHash(); paint(); });
  const orbs=qa('.ap-orb,[data-agent]',sec).filter(x=>x.closest('.ap-sky,.ap-orblist'));
  orbs.forEach((o,i)=>{
    o.onclick=()=>{S.agent=S.agent===o.dataset.agent?null:o.dataset.agent; paint().then(()=>q(`#agentpilot [data-agent="${CSS.escape(o.dataset.agent)}"]`)?.focus());};
    o.onkeydown=e=>{ if(e.key==='Enter'||e.key===' '){e.preventDefault();o.onclick();}
      else if(/Arrow/.test(e.key)){e.preventDefault(); const d=/Right|Down/.test(e.key)?1:-1; orbs[(i+d+orbs.length)%orbs.length].focus();}
      else if(e.key==='Escape'){S.agent=null;paint();} };
  });
}
function reset(){ S.wf=null; S.run=null; S.pinned=false; S.agent=null; writeHash(); paint(); }
let RZ=null, WN=NARROW(); addEventListener('resize',()=>{clearTimeout(RZ);RZ=setTimeout(()=>{if(NARROW()!==WN){WN=NARROW();if(sec.classList.contains('on'))paint();}},200);});
window.AGENTPILOT={_state:S,refresh};
})();
