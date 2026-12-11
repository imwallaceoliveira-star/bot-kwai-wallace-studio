const ALLOWED_HOST = (hostname) => hostname === 'cdninstagram.com' || hostname.endsWith('.cdninstagram.com') || hostname === 'fbcdn.net' || hostname.endsWith('.fbcdn.net');
const cleanPart = (value) => String(value || "").replace(/[^a-z0-9@._-]+/gi, "_").replace(/^[_\.]+|[_\.]+$/g, "").slice(0, 70) || "instagram";

function startDownload(item) {
  return new Promise((resolve) => {
    let url;
    try { url = new URL(item?.videoUrl || ''); } catch { return resolve({ ok: false, error: 'URL inválida.' }); }
    if (url.protocol !== 'https:' || !ALLOWED_HOST(url.hostname.toLowerCase()) || !/\.mp4$/i.test(url.pathname)) {
      return resolve({ ok: false, error: 'A página não expôs um MP4 direto permitido.' });
    }
    const handle = cleanPart(item.handle ? '@' + String(item.handle).replace(/^@/, '') : '@instagram');
    const shortcode = cleanPart(item.shortcode || 'reel');
    chrome.downloads.download({
      url: url.href,
      filename: 'Wallace Studio Reels/' + handle + '/' + shortcode + '.mp4',
      conflictAction: 'uniquify',
      saveAs: false
    }, (downloadId) => {
      const error = chrome.runtime.lastError;
      resolve(error ? { ok: false, shortcode: item.shortcode, error: error.message } : { ok: true, shortcode: item.shortcode, downloadId });
    });
  });
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type !== 'WALLACE_DOWNLOAD_INSTAGRAM_REELS') return false;
  if (!sender.url?.startsWith(chrome.runtime.getURL(''))) {
    sendResponse({ ok: false, error: 'Pedido de download inválido.' });
    return false;
  }
  const items = Array.isArray(message.items) ? message.items.slice(0, 50) : [];
  if (!items.length) {
    sendResponse({ ok: false, error: 'Selecione pelo menos um MP4 direto.' });
    return false;
  }
  Promise.all(items.map(startDownload)).then((results) => {
    sendResponse({
      ok: results.some((item) => item.ok),
      started: results.filter((item) => item.ok).length,
      failed: results.filter((item) => !item.ok).length,
      errors: results.filter((item) => !item.ok).slice(0, 5).map((item) => item.error)
    });
  }).catch((error) => sendResponse({ ok: false, error: error?.message || 'Erro ao iniciar downloads.' }));
  return true;
});

