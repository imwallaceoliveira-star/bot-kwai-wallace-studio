(() => {
  const SOURCE = 'wallace-tiktok-collector';
  const REPLY = 'wallace-studio-tiktok-reply';
  if (!['127.0.0.1', 'localhost'].includes(location.hostname) || location.port !== '8765') return;
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (sender.id !== chrome.runtime.id || message?.type !== 'TT_IMPORT_TO_STUDIO') return false;
    window.postMessage({source: SOURCE, type: 'IMPORT_VIDEOS', requestId: message.requestId,
      query: message.query, mode: message.mode, videos: message.videos}, location.origin);
    sendResponse({ok: true});
    return false;
  });
  window.addEventListener('message', event => {
    if (event.source !== window || event.origin !== location.origin) return;
    const message = event.data;
    if (message?.source !== REPLY || message.type !== 'IMPORT_RESULT') return;
    chrome.runtime.sendMessage({type: 'TT_STUDIO_RESULT', requestId: message.requestId,
      ok: message.ok === true, imported: Number(message.imported || 0), error: String(message.error || '').slice(0, 240)});
  });
})();
