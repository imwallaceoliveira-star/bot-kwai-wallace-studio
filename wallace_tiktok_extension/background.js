const TIKTOK_HOSTS = new Set(['www.tiktok.com', 'tiktok.com']);
const STUDIO_ORIGINS = new Set(['http://127.0.0.1:8765', 'http://localhost:8765']);
const pending = new Map();

function originOf(value) { try { return new URL(value || '').origin; } catch { return ''; } }
function isTikTok(value) { try { return TIKTOK_HOSTS.has(new URL(value || '').hostname); } catch { return false; } }
function isStudio(value) { return STUDIO_ORIGINS.has(originOf(value)); }
function notify(tabId, payload) {
  if (Number.isInteger(tabId)) chrome.tabs.sendMessage(tabId, payload, () => void chrome.runtime.lastError);
}

async function dispatch(message, sender) {
  if (!Number.isInteger(sender.tab?.id) || !isTikTok(sender.tab?.url))
    return {ok: false, error: 'Envie a partir de uma página pública do TikTok.'};
  if (!Array.isArray(message.videos) || !message.videos.length || message.videos.length > 100)
    return {ok: false, error: 'Selecione entre 1 e 100 vídeos.'};
  const candidates = await chrome.tabs.query({url: ['http://127.0.0.1:8765/*', 'http://localhost:8765/*']});
  const studio = candidates.filter(tab => isStudio(tab.url)).sort((a, b) => Number(b.active) - Number(a.active))[0];
  if (!studio?.id) return {ok: false, error: 'Abra o Wallace Studio neste navegador e tente novamente.'};
  const requestId = crypto.randomUUID();
  const videos = message.videos.slice(0, 100).map(item => ({
    url: typeof item.url === 'string' ? item.url.slice(0, 1800) : '',
    title: typeof item.title === 'string' ? item.title.slice(0, 240) : '',
    coverUrl: typeof item.coverUrl === 'string' ? item.coverUrl.slice(0, 2000) : '',
    views: Number.isSafeInteger(item.views) ? item.views : null
  }));
  const context = {
    query: typeof message.query === 'string' ? message.query.slice(0, 120) : 'TikTok',
    mode: message.mode === 'Perfil' ? 'Perfil' : 'Palavra-chave'
  };
  pending.set(requestId, {sourceTabId: sender.tab.id, studioTabId: studio.id});
  try {
    const ack = await chrome.tabs.sendMessage(studio.id, {
      type: 'TT_IMPORT_TO_STUDIO', requestId, ...context, videos
    });
    if (!ack?.ok) throw Error('A aba do Studio não recebeu os dados.');
    return {ok: true, requestId};
  } catch (error) {
    pending.delete(requestId);
    return {ok: false, error: 'Atualize a aba do Studio após instalar a extensão e tente novamente. ' + String(error.message || '')};
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === 'TT_IMPORT_SELECTED') {
    dispatch(message, sender).then(sendResponse, error => sendResponse({ok: false, error: String(error.message || error)}));
    return true;
  }
  if (message?.type === 'TT_STUDIO_RESULT') {
    const request = pending.get(message.requestId);
    if (!request || sender.tab?.id !== request.studioTabId || !isStudio(sender.tab?.url)) return;
    pending.delete(message.requestId);
    notify(request.sourceTabId, {type: 'TT_IMPORT_FINISHED', ok: message.ok === true,
      imported: Number(message.imported || 0), error: String(message.error || '').slice(0, 240)});
  }
});

chrome.tabs.onRemoved.addListener(tabId => {
  for (const [key, value] of pending) {
    if (value.sourceTabId === tabId || value.studioTabId === tabId) pending.delete(key);
  }
});
