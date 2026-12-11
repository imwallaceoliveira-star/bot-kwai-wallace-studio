(() => {
  const SOURCE = 'wallace-facebook-collector';
  const REPLY = 'wallace-studio-facebook-reply';
  if (!['127.0.0.1', 'localhost'].includes(location.hostname) || location.port !== '8765') return;
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (sender.id !== chrome.runtime.id || message?.type !== 'FB_IMPORT_TO_STUDIO') return false;
    window.postMessage({source: SOURCE, type: 'IMPORT_REELS', requestId: message.requestId,
      reels: message.reels, pageName: message.pageName}, location.origin);
    sendResponse({ok: true});
    return false;
  });
  window.addEventListener('message', (event) => {
    if (event.source !== window || event.origin !== location.origin) return;
    const msg = event.data;
    if (msg?.source !== REPLY || msg.type !== 'IMPORT_RESULT') return;
    chrome.runtime.sendMessage({type: 'FB_STUDIO_RESULT', requestId: msg.requestId,
      ok: msg.ok === true, imported: Number(msg.imported || 0), error: String(msg.error || '').slice(0, 240)});
  });
})();