/* Nifty Desk Next: runs the embedded copy of the current site inside the host page.
   Opens the section named in the hash (#chain, #sfut, ...) by pressing that section's own
   menu button, and follows the host's light/dark choice. Read-only, like the page it runs. */
(function(){
'use strict';
function go(t,tries){
  if(!t) return;
  const b=document.querySelector('nav button[data-t="'+t+'"]');
  if(b){ b.click(); scrollTo(0,0); return; }
  if((tries||0)<40) setTimeout(()=>go(t,(tries||0)+1),150);   // module sections add their buttons as they load
}
const want=()=>decodeURIComponent((location.hash||'').slice(1)).split('/')[0];
addEventListener('hashchange',()=>go(want()));
if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',()=>go(want())); else go(want());
/* the host writes nd-theme; same origin, so this document hears it */
function theme(t){ if(t!=='light'&&t!=='dark') return; document.documentElement.dataset.theme=t; try{ localStorage.setItem('desk-theme',t); }catch(e){} }
addEventListener('storage',e=>{ if(e.key==='nd-theme') theme(e.newValue); });
addEventListener('message',e=>{ if(e.origin===location.origin&&e.data&&e.data.ndTheme) theme(e.data.ndTheme); });
})();
