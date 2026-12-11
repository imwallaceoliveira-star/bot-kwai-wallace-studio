const STATUS_KEY = 'wallaceSceneCutterMp4Import';
const MAX_BYTES = 20 * 1024 * 1024 * 1024;

function directMp4(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && /\.mp4$/i.test(url.pathname);
  } catch { return false; }
}
function appOrigins(port) {
  return [`http://127.0.0.1:${port}`, `http://localhost:${port}`];
}
async function updateStatus(patch) {
  const { [STATUS_KEY]: job } = await chrome.storage.local.get(STATUS_KEY);
  if (!job) return null;
  const next = {...job, ...patch, updatedAt: Date.now()};
  await chrome.storage.local.set({[STATUS_KEY]: next});
  return next;
}
function safeFileStem(value) {
  const normalized = String(value || 'video').normalize('NFKD').replace(/[\u0300-\u036f]/g, '');
  return normalized.replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 72) || 'video';
}
async function findStudioTab(port) {
  const tabs = await chrome.tabs.query({url: [
    `http://127.0.0.1:${port}/*`, `http://localhost:${port}/*`
  ]});
  return tabs.filter((tab) => {
    try { return appOrigins(port).includes(new URL(tab.url || '').origin); } catch { return false; }
  }).sort((a, b) => Number(b.active) - Number(a.active))[0] || null;
}
async function verifyPublicMp4(urlValue) {
  const url = new URL(urlValue);
  const hasPermission = await chrome.permissions.contains({origins: [`${url.origin}/*`]});
  if (!hasPermission) throw new Error('Conceda a permissão temporária para verificar este domínio.');
  let response;
  try { response = await fetch(url.href, {method: 'HEAD', credentials: 'omit', redirect: 'follow', cache: 'no-store'}); }
  catch { throw new Error('O arquivo não respondeu à verificação direta sem cookies.'); }
  if (!response.ok) throw new Error(`O endereço direto respondeu HTTP ${response.status}.`);
  if (!directMp4(response.url)) throw new Error('O endereço redirecionou para uma fonte que não é um MP4 direto.');
  const mime = (response.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
  if (!['video/mp4', 'application/octet-stream', 'binary/octet-stream'].includes(mime))
    throw new Error('O servidor não confirmou um arquivo MP4 direto. HLS/DASH não são aceitos.');
  const length = Number(response.headers.get('content-length') || 0);
  if (length > MAX_BYTES) throw new Error('Este arquivo ultrapassa o limite local de 20 GB.');
  return {url: response.url, bytes: length};
}
async function startImport(message) {
  if (!['8765', '8766'].includes(String(message.targetPort))) return {ok: false, error: 'Escolha a instância 8765 ou 8766.'};
  const sourceTab = await chrome.tabs.get(Number(message.sourceTabId)).catch(() => null);
  if (!sourceTab || sourceTab.url !== message.pageUrl) return {ok: false, error: 'A aba de origem mudou. Procure o MP4 novamente.'};
  if (!directMp4(message.mediaUrl)) return {ok: false, error: 'Só aceito URL direta terminada em .mp4.'};
  const existing = await chrome.storage.local.get(STATUS_KEY);
  if (existing[STATUS_KEY] && ['downloading', 'transferring'].includes(existing[STATUS_KEY].status))
    return {ok: false, error: 'Já há um MP4 sendo baixado ou transferido.'};
  const studioTab = await findStudioTab(String(message.targetPort));
  if (!studioTab?.id) return {ok: false, error: `Abra o Wallace Studio ${message.targetPort} no mesmo navegador antes de enviar.`};
  let verified;
  try { verified = await verifyPublicMp4(message.mediaUrl); }
  catch (error) { return {ok: false, error: error?.message || 'Não foi possível validar o MP4.'}; }
  const requestId = crypto.randomUUID();
  const filename = `Wallace Studio Imports/${safeFileStem(message.pageTitle || message.mediaLabel)}-${Date.now()}-${requestId.slice(0, 6)}.mp4`;
  let downloadId;
  try {
    downloadId = await chrome.downloads.download({url: verified.url, filename, conflictAction: 'uniquify', saveAs: false});
  } catch (error) {
    return {ok: false, error: error?.message || 'O navegador recusou o download.'};
  }
  await chrome.storage.local.set({[STATUS_KEY]: {
    requestId, downloadId, sourceTabId: sourceTab.id, studioTabId: studioTab.id,
    targetPort: String(message.targetPort), title: String(message.pageTitle || message.mediaLabel || 'MP4').slice(0, 120),
    urlHost: new URL(verified.url).host, bytes: verified.bytes, status: 'downloading', createdAt: Date.now()
  }});
  const [startedItem] = await chrome.downloads.search({id: downloadId});
  if (startedItem?.state === 'complete') void transferCompletedDownload(downloadId);
  else if (startedItem?.state === 'interrupted') await updateStatus({status: 'error', error: 'O navegador interrompeu o download.'});
  return {ok: true, downloadId};
}

async function transferCompletedDownload(downloadId) {
  const { [STATUS_KEY]: job } = await chrome.storage.local.get(STATUS_KEY);
  if (!job || job.downloadId !== downloadId || job.status !== 'downloading') return;
  const [item] = await chrome.downloads.search({id: downloadId});
  if (!item || item.state !== 'complete' || !item.filename) {
    await updateStatus({status: 'error', error: 'O navegador não informou o caminho do download concluído.'});
    return;
  }
  const studioTab = await chrome.tabs.get(job.studioTabId).catch(() => null);
  if (!studioTab?.id) {
    await updateStatus({status: 'error', error: `A aba do Studio ${job.targetPort} foi fechada antes da transferência. O MP4 permanece em Downloads\\Wallace Studio Imports.`});
    return;
  }
  await updateStatus({status: 'transferring', path: item.filename});
  try {
    const ack = await chrome.tabs.sendMessage(studioTab.id, {
      type: 'MP4_IMPORT_TO_STUDIO', requestId: job.requestId, targetPort: job.targetPort,
      path: item.filename, title: job.title
    });
    if (!ack?.ok) throw new Error('A aba do Studio não confirmou o recebimento. Atualize-a e envie o arquivo baixado.');
    await chrome.tabs.update(studioTab.id, {active: true});
  } catch (error) {
    await updateStatus({status: 'error', error: `${error?.message || 'Falha ao enviar para o Studio'} O MP4 continua em Downloads\\Wallace Studio Imports.`});
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === 'SCENE_CUTTER_START_MP4_IMPORT') {
    startImport(message).then(sendResponse, (error) => sendResponse({ok: false, error: error?.message || 'Falha ao iniciar.'}));
    return true;
  }
  if (message?.type === 'SCENE_CUTTER_STUDIO_RESULT') {
    void (async () => {
      const { [STATUS_KEY]: job } = await chrome.storage.local.get(STATUS_KEY);
      if (!job || job.requestId !== message.requestId || sender.tab?.id !== job.studioTabId) return;
      if (message.ok === true) await updateStatus({status: 'complete', projectId: String(message.projectId || ''), projectName: String(message.projectName || job.title)});
      else await updateStatus({status: 'error', error: String(message.error || 'O Studio recusou o arquivo.').slice(0, 500)});
    })();
  }
});

chrome.downloads.onChanged.addListener((delta) => {
  if (delta.state?.current === 'complete') void transferCompletedDownload(delta.id);
  else if (delta.state?.current === 'interrupted') void (async () => {
    const { [STATUS_KEY]: job } = await chrome.storage.local.get(STATUS_KEY);
    if (job?.downloadId === delta.id) await updateStatus({status: 'error', error: `O download foi interrompido: ${delta.error?.current || 'erro do navegador'}.`});
  })();
});
