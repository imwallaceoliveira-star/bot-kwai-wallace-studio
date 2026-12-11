(() => {
  const appOrigin = location.origin;
  const pageSource = 'wallace-studio-app';
  const extensionSource = 'wallace-instagram-extension';

  if (!['127.0.0.1', 'localhost'].includes(location.hostname) || location.port !== '8765') return;

  const publish = (detail) => window.postMessage({ source: extensionSource, ...detail }, appOrigin);

  window.addEventListener('message', (event) => {
    if (event.source !== window || event.origin !== appOrigin || event.data?.source !== pageSource) return;
    const message = event.data;
    if (message.type === 'START_METRICS') {
      chrome.runtime.sendMessage({
        type: 'START_METRICS',
        requestId: message.requestId,
        profiles: message.profiles,
        mode: message.mode === 'performance' ? 'performance' : 'metrics',
        followersOnly: message.followersOnly === true
      }, (response) => {
        const error = chrome.runtime.lastError;
        publish({
          type: 'start_ack',
          requestId: message.requestId,
          ok: Boolean(response?.ok),
          error: response?.error || error?.message || ''
        });
      });
    } else if (message.type === 'CONTINUE_METRICS' || message.type === 'STOP_METRICS' || message.type === 'GET_METRICS_STATUS') {
      chrome.runtime.sendMessage({ type: message.type, requestId: message.requestId }, (response) => {
        const error = chrome.runtime.lastError;
        if (error) publish({ type: 'extension_error', requestId: message.requestId, error: error.message });
        else if (message.type === 'GET_METRICS_STATUS' && response) publish({ type: 'sync', ...response });
        else if (response?.error) publish({ type: 'extension_error', requestId: message.requestId, error: response.error });
      });
    }
  });

  chrome.runtime.onMessage.addListener((message) => {
    if (message?.source === extensionSource) publish(message);
  });

  chrome.runtime.sendMessage({ type: 'GET_METRICS_STATUS' }, (response) => {
    if (!chrome.runtime.lastError && response) publish({ type: 'sync', ...response });
  });
})();
