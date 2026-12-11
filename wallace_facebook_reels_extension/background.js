const FB = new Set(['www.facebook.com', 'web.facebook.com', 'm.facebook.com']);
const STUDIO = new Set(['http://127.0.0.1:8765', 'http://localhost:8765']);
const pending = new Map();

function originOf(url) { try { return new URL(url || '').origin; } catch { return ''; } }
function facebookPage(url) { try { return FB.has(new URL(url || '').hostname); } catch { return false; } }
function studioPage(url) { return STUDIO.has(originOf(url)); }
function notify(tabId, payload) {
  if (!Number.isInteger(tabId)) return;
  chrome.tabs.sendMessage(tabId, payload, () => void chrome.runtime.lastError);
}
async function dispatch(message, sender) {
  if (!facebookPage(sender.tab?.url) || !Number.isInteger(sender.tab?.id))
    return {ok: false, error: 'Envie a partir de uma pagina do Facebook.'};
  if (!Array.isArray(message.reels) || !message.reels.length || message.reels.length > 100)
    return {ok: false, error: 'Selecione entre 1 e 100 Reels.'};
  const candidates = await chrome.tabs.query({url: ['http://127.0.0.1:8765/*','http://localhost:8765/*']});
  const tab = candidates.filter(t => studioPage(t.url)).sort((a,b) => Number(b.active)-Number(a.active))[0];
  if (!tab?.id) return {ok:false,error:'Abra o Wallace Studio pelo atalho no mesmo navegador e tente novamente.'};
  const requestId = crypto.randomUUID();
  const safeReels = message.reels.slice(0,100).map(item => ({
    url: typeof item.url === 'string' ? item.url.slice(0,1800) : '',
    title: typeof item.title === 'string' ? item.title.slice(0,240) : '',
    coverUrl: typeof item.coverUrl === 'string' ? item.coverUrl.slice(0,2000) : '',
    views: Number.isSafeInteger(item.views) ? item.views : null,
  }));
  pending.set(requestId, {fbTabId: sender.tab.id, studioTabId: tab.id, created: Date.now()});
  try {
    const ack = await chrome.tabs.sendMessage(tab.id, {type:'FB_IMPORT_TO_STUDIO', requestId,
      pageName: String(message.pageName || 'Facebook').slice(0,100), reels:safeReels});
    if (!ack?.ok) throw Error('A aba do Studio nao recebeu os dados.');
    return {ok:true, requestId};
  } catch (e) {
    pending.delete(requestId);
    return {ok:false,error:'Atualize a aba do Studio apos instalar a extensao e tente novamente. '+String(e.message || '')};
  }
}
chrome.runtime.onMessage.addListener((message,sender,sendResponse)=>{
  if(message?.type==='FB_IMPORT_SELECTED'){
    dispatch(message,sender).then(sendResponse,e=>sendResponse({ok:false,error:String(e.message||e)}));
    return true;
  }
  if(message?.type==='FB_STUDIO_RESULT'){
    const req=pending.get(message.requestId);
    if (!req || sender.tab?.id !== req.studioTabId || !studioPage(sender.tab?.url)) return;
    pending.delete(message.requestId);
    notify(req.fbTabId, {type:'FB_IMPORT_FINISHED', ok:message.ok, imported:message.imported,
      error:message.error});
  }
});
chrome.tabs.onRemoved.addListener(id => {
  for (const [key,value] of pending) {
    if(value.fbTabId===id||value.studioTabId===id) pending.delete(key);
  }
});