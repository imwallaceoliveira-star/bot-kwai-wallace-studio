const $ = (id) => document.getElementById(id);
const detectButton = $('detect');
const sourceSelect = $('source');
const sendButton = $('send');
const statusBox = $('status');
const sourceInfo = $('source-info');
let sourceTab = null;
let candidates = [];
const STATUS_KEY = 'wallaceSceneCutterMp4Import';

function showStatus(text, kind = '') {
  statusBox.textContent = text;
  statusBox.className = `status ${kind}`.trim();
}
function isDirectMp4(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && /\.mp4$/i.test(url.pathname);
  } catch { return false; }
}
function renderCandidates() {
  sourceSelect.replaceChildren();
  if (!candidates.length) {
    sourceSelect.add(new Option('Nenhum MP4 direto encontrado', ''));
    sourceSelect.disabled = true;
    sendButton.disabled = true;
    sourceInfo.textContent = 'O player pode usar HLS/DASH, blob ou uma fonte que não expõe um arquivo MP4 direto.';
    return;
  }
  sourceSelect.add(new Option(`Selecione um MP4 (${candidates.length})`, ''));
  candidates.forEach((item, index) => sourceSelect.add(new Option(`${item.label} · ${item.host}`, String(index))));
  sourceSelect.disabled = false;
  sourceInfo.textContent = 'A extensão valida o endereço sem enviar cookies. Só arquivos MP4 diretos são aceitos.';
  sourceSelect.value = '';
  sendButton.disabled = true;
}

detectButton.addEventListener('click', async () => {
  detectButton.disabled = true;
  showStatus('Verificando a página aberta…');
  candidates = [];
  try {
    const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
    if (!tab?.id || !tab.url) throw new Error('Não consegui identificar a aba atual.');
    sourceTab = tab;
    const results = await chrome.scripting.executeScript({
      target: {tabId: tab.id},
      func: () => {
        const found = new Map();
        const add = (raw, label) => {
          try {
            const url = new URL(raw, location.href);
            if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || !/\.mp4$/i.test(url.pathname)) return;
            url.hash = '';
            if (!found.has(url.href)) found.set(url.href, {url: url.href, label: String(label || 'MP4 direto').slice(0, 100), host: url.host});
          } catch {}
        };
        document.querySelectorAll('video').forEach((video, index) => {
          add(video.currentSrc, `Player ${index + 1}`);
          add(video.src, `Player ${index + 1}`);
          video.querySelectorAll('source[src]').forEach((source) => add(source.src, `Player ${index + 1}`));
        });
        document.querySelectorAll('a[href]').forEach((link) => add(link.href, link.textContent.trim() || 'Link MP4'));
        return {pageUrl: location.href, title: document.title, candidates: [...found.values()].slice(0, 20)};
      }
    });
    const result = results?.[0]?.result;
    if (!result || result.pageUrl !== tab.url) throw new Error('A página mudou durante a verificação; tente de novo.');
    candidates = (result.candidates || []).filter((item) => isDirectMp4(item.url));
    sourceTab = {...tab, pageUrl: result.pageUrl, pageTitle: result.title};
    renderCandidates();
    showStatus(candidates.length ? 'MP4 direto encontrado. Selecione o arquivo e a instância.' : 'Não encontrei um arquivo .mp4 direto nesta página.', candidates.length ? 'success' : '');
  } catch (error) {
    renderCandidates();
    showStatus(error?.message || 'Não foi possível verificar a página.', 'error');
  } finally { detectButton.disabled = false; }
});

sourceSelect.addEventListener('change', () => { sendButton.disabled = sourceSelect.value === ''; });

sendButton.addEventListener('click', async () => {
  const selected = candidates[Number(sourceSelect.value)];
  if (!selected || !sourceTab?.id) return;
  sendButton.disabled = true;
  showStatus('Solicitando acesso temporário ao domínio do MP4…');
  try {
    const origin = new URL(selected.url).origin;
    const granted = await chrome.permissions.request({origins: [`${origin}/*`]});
    if (!granted) throw new Error('A permissão temporária para verificar o MP4 não foi concedida.');
    const reply = await chrome.runtime.sendMessage({
      type: 'SCENE_CUTTER_START_MP4_IMPORT',
      sourceTabId: sourceTab.id,
      pageUrl: sourceTab.pageUrl,
      pageTitle: sourceTab.pageTitle || '',
      mediaUrl: selected.url,
      mediaLabel: selected.label,
      targetPort: $('instance').value
    });
    if (!reply?.ok) throw new Error(reply?.error || 'A extensão não conseguiu iniciar o download.');
    showStatus('Download iniciado. O MP4 será aberto no Cortador quando terminar.', 'success');
    void pollStatus();
  } catch (error) {
    showStatus(error?.message || 'Falha ao iniciar o download.', 'error');
    sendButton.disabled = false;
  }
});

async function pollStatus() {
  const { [STATUS_KEY]: job } = await chrome.storage.local.get(STATUS_KEY);
  if (!job) return;
  const messages = {
    downloading: 'Baixando MP4 pelo gerenciador do navegador…',
    transferring: 'Download concluído. Enviando o caminho à instância escolhida…',
    complete: `Importado no Cortador Inteligente · ${job.projectName || 'MP4'}`,
    error: job.error || 'Não foi possível concluir a importação.'
  };
  const finished = job.status === 'complete' || job.status === 'error';
  showStatus(messages[job.status] || 'Preparando download…', job.status === 'complete' ? 'success' : job.status === 'error' ? 'error' : '');
  if (!finished) window.setTimeout(pollStatus, 900);
  else sendButton.disabled = false;
}

void pollStatus();
