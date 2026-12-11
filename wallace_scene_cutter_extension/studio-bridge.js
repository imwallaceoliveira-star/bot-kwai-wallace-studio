(() => {
  const EXTENSION_SOURCE = 'wallace-scene-cutter-extension';
  const APP_REPLY = 'wallace-studio-scene-cutter-reply';
  if (!['127.0.0.1', 'localhost'].includes(location.hostname) || !['8765', '8766'].includes(location.port)) return;
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (sender.id !== chrome.runtime.id || message?.type !== 'MP4_IMPORT_TO_STUDIO' || String(message.targetPort) !== location.port) return false;
    window.postMessage({source: EXTENSION_SOURCE, type: 'IMPORT_MP4', requestId: message.requestId,
      targetPort: message.targetPort, path: message.path, title: message.title}, location.origin);
    sendResponse({ok: true});
    return false;
  });
  window.addEventListener('message', (event) => {
    if (event.source !== window || event.origin !== location.origin) return;
    const message = event.data;
    if (message?.source !== APP_REPLY || message.type !== 'IMPORT_MP4_RESULT') return;
    chrome.runtime.sendMessage({type: 'SCENE_CUTTER_STUDIO_RESULT', requestId: message.requestId,
      ok: message.ok === true, projectId: String(message.projectId || ''),
      projectName: String(message.projectName || ''), error: String(message.error || '').slice(0, 500)});
  });
})();
