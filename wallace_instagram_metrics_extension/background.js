const STORAGE_KEY = 'wallaceStudioMetricsBatch';
const EXTENSION_SOURCE = 'wallace-instagram-extension';
const APP_ORIGINS = new Set(['http://127.0.0.1:8765', 'http://localhost:8765']);
const MAX_PROFILES = 500;
const PERFORMANCE_API = '/api/extension/instagram/performance';
let cachedBatch;

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const safeHandle = (value) => {
  if (typeof value !== 'string') return '';
  return value.trim().replace(/^@/, '').toLowerCase();
};
const profileUrl = (handle, mode = 'metrics') => `https://www.instagram.com/${encodeURIComponent(handle)}/${mode === 'performance' ? 'reels/' : ''}`;

async function getBatch() {
  if (cachedBatch !== undefined) return cachedBatch;
  const stored = await chrome.storage.session.get(STORAGE_KEY);
  cachedBatch = stored[STORAGE_KEY] || null;
  return cachedBatch;
}

async function saveBatch(batch) {
  cachedBatch = batch;
  await chrome.storage.session.set({ [STORAGE_KEY]: batch });
}

function sendToStudio(batch, type, extra = {}) {
  if (!batch || !Number.isInteger(batch.studioTabId)) return;
  const message = {
    source: EXTENSION_SOURCE,
    type,
    requestId: batch.requestId,
    batch: {
      mode: batch.mode || 'metrics',
      status: batch.status,
      index: batch.index,
      total: batch.profiles.length,
      currentHandle: batch.profiles[batch.index]?.handle || '',
      results: batch.mode === 'performance'
        ? batch.results.map(({ id, handle, status, followers, totalViews, message }) => ({ id, handle, status, followers, totalViews, message }))
        : batch.results
    },
    ...extra
  };
  chrome.tabs.sendMessage(batch.studioTabId, message, () => void chrome.runtime.lastError);
}

function senderIsStudio(sender) {
  try { return APP_ORIGINS.has(new URL(sender.url || '').origin); }
  catch { return false; }
}

async function startBatch(message, sender) {
  if (!senderIsStudio(sender) || !Number.isInteger(sender.tab?.id)) return { ok: false, error: 'Abra o Wallace Studio local para iniciar.' };
  const existing = await getBatch();
  if (existing && ['starting', 'running', 'paused'].includes(existing.status)) return { ok: false, error: 'Já existe uma busca de métricas em andamento.' };
  if (typeof message.requestId !== 'string' || !Array.isArray(message.profiles)) return { ok: false, error: 'Lista de perfis inválida.' };

  const profiles = [];
  const seen = new Set();
  for (const profile of message.profiles.slice(0, MAX_PROFILES)) {
    const handle = safeHandle(profile?.handle);
    if (!/^[a-z0-9._]{1,30}$/.test(handle) || seen.has(handle)) continue;
    seen.add(handle);
    profiles.push({ id: String(profile.id || '').slice(0, 100), handle });
  }
  if (!profiles.length) return { ok: false, error: 'Nenhum @ válido foi encontrado nos perfis.' };

  const mode = message.mode === 'performance' ? 'performance' : 'metrics';

  const batch = {
    requestId: message.requestId,
    studioTabId: sender.tab.id,
    tabId: null,
    profiles,
    mode,
    studioOrigin: new URL(sender.url).origin,
    followersOnly: message.followersOnly === true,
    index: 0,
    results: [],
    status: 'starting',
    createdAt: Date.now()
  };
  await saveBatch(batch);
  try {
    const tab = await chrome.tabs.create({ url: profileUrl(profiles[0].handle, mode), active: true });
    batch.tabId = tab.id;
    batch.status = 'running';
    await saveBatch(batch);
    sendToStudio(batch, 'started', { message: `Abrindo o primeiro perfil. A extensão percorrerá ${profiles.length} conta(s) em uma única aba.` });
    return { ok: true, total: profiles.length };
  } catch (error) {
    batch.status = 'error';
    await saveBatch(batch);
    return { ok: false, error: error?.message || 'Não foi possível abrir uma aba do Instagram.' };
  }
}

async function persistPerformanceProfile(batch, profile) {
  const response = await fetch(`${batch.studioOrigin}${PERFORMANCE_API}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(profile)
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `O Studio recusou os dados (${response.status}).`);
  return data;
}

async function handlePerformanceResult(message, sender, sendResponse) {
  let batch = await getBatch();
  if (!batch || batch.mode !== 'performance' || batch.status !== 'running' || sender.tab?.id !== batch.tabId) {
    sendResponse({ ok: false });
    return;
  }
  const expected = batch.profiles[batch.index];
  const raw = message.result || {};
  const handle = safeHandle(raw.handle);
  const status = ['ok', 'missing', 'needs_attention'].includes(raw.status) ? raw.status : 'missing';
  if (!expected || (status !== 'needs_attention' && handle !== expected.handle)) {
    sendResponse({ ok: false });
    return;
  }
  const cleanCount = (value) => Number.isSafeInteger(value) && value >= 0 && value <= 10_000_000_000 ? value : null;
  const reels = (Array.isArray(raw.reels) ? raw.reels : []).slice(0, 60).flatMap((reel) => {
    if (!reel || typeof reel !== 'object') return [];
    const shortcode = typeof reel.shortcode === 'string' ? reel.shortcode.trim().slice(0, 100) : '';
    if (!/^[a-z0-9_-]{3,100}$/i.test(shortcode)) return [];
    return [{
      shortcode,
      caption: typeof reel.caption === 'string' ? reel.caption.slice(0, 1000) : '',
      views: cleanCount(reel.views),
      likes: cleanCount(reel.likes),
      comments: cleanCount(reel.comments),
      publishedAt: typeof reel.publishedAt === 'string' ? reel.publishedAt.slice(0, 40) : ''
    }];
  });
  const capture = {
    profileId: expected.id,
    handle: expected.handle,
    followers: cleanCount(raw.followers),
    following: cleanCount(raw.following),
    postsCount: cleanCount(raw.posts),
    reelsCount: cleanCount(raw.reelsCount) ?? reels.length,
    reels,
    status
  };
  let saved = null;
  let saveError = '';
  try {
    saved = await persistPerformanceProfile(batch, capture);
  } catch (error) {
    saveError = error?.message || 'Falha ao salvar os dados no Studio.';
  }
  const views = reels.reduce((sum, reel) => sum + (reel.views || 0), 0);
  const entry = {
    id: expected.id,
    handle: expected.handle,
    status: saveError ? 'save_failed' : status,
    followers: capture.followers,
    totalViews: saved?.totalViews ?? (views || null),
    reelCount: reels.length,
    message: saveError || (status === 'missing'
      ? (typeof raw.message === 'string' && raw.message.trim()
        ? raw.message.slice(0, 240)
        : 'O Instagram não exibiu a contagem exata de seguidores neste perfil.')
      : '')
  };
  batch.results = [...batch.results.filter((item) => item.handle !== entry.handle), entry];
  if (status === 'needs_attention') {
    batch.status = 'paused';
    await saveBatch(batch);
    sendToStudio(batch, 'paused', { message: raw.message || 'O Instagram pediu login ou verificação. Resolva na aba e retome.', profile: entry, index: batch.index + 1 });
    sendResponse({ ok: true, paused: true, saved: Boolean(saved) });
    return;
  }

  sendToStudio(batch, 'profile', {
    profile: { ...entry, reels },
    index: batch.index + 1,
    message: entry.message
  });
  batch.index += 1;
  if (batch.index >= batch.profiles.length) {
    batch.status = 'complete';
    const updated = batch.results.filter((item) => item.status === 'ok').length;
    const failed = batch.results.length - updated;
    const abbreviated = batch.results.some((item) => /contagem abreviada/i.test(item.message || ''));
    await saveBatch(batch);
    sendToStudio(batch, 'complete', {
      updated,
      missing: failed,
      message: `Sincronização concluída: ${updated} perfil(is) com seguidores exatos${failed ? `; ${failed} sem contagem exata ou com falha ao salvar` : ''}${abbreviated ? '. Contagens abreviadas não foram estimadas' : ''}.`
    });
    sendResponse({ ok: true, complete: true });
    return;
  }

  batch.status = 'running';
  await saveBatch(batch);
  sendToStudio(batch, 'progress', { index: batch.index + 1, message: `Próximo perfil: @${batch.profiles[batch.index].handle}.` });
  await delay(1800);
  batch = await getBatch();
  if (!batch || batch.status !== 'running' || sender.tab?.id !== batch.tabId) {
    sendResponse({ ok: false });
    return;
  }
  try {
    await chrome.tabs.update(batch.tabId, { url: profileUrl(batch.profiles[batch.index].handle, 'performance') });
    sendResponse({ ok: true, index: batch.index + 1 });
  } catch (error) {
    batch.status = 'error';
    await saveBatch(batch);
    sendToStudio(batch, 'error', { message: error?.message || 'Não foi possível abrir o próximo perfil.' });
    sendResponse({ ok: false });
  }
}

async function handleProfileResult(message, sender, sendResponse) {
  let batch = await getBatch();
  if (!batch || batch.status !== 'running' || sender.tab?.id !== batch.tabId) {
    sendResponse({ ok: false });
    return;
  }
  const expected = batch.profiles[batch.index];
  const result = message.result || {};
  const receivedHandle = safeHandle(result.handle);
  if (!expected || (receivedHandle && receivedHandle !== expected.handle && !result.needsAttention)) {
    sendResponse({ ok: false });
    return;
  }

  const cleanCount = (value) => Number.isSafeInteger(value) && value >= 0 && value <= 1_000_000_000 ? value : null;
  const cleanFollowerLabel = (value) => {
    if (typeof value !== 'string') return '';
    const match = value.trim().replace(/\s+/g, ' ').match(/^(\d{1,3}(?:[.,]\d{1,2})?)\s*(mil|mi)$/i);
    return match ? `${match[1].replace('.', ',')} ${match[2].toLowerCase()}`.slice(0, 24) : '';
  };
  const followersLabel = cleanFollowerLabel(result.followersLabel);
  const status = result.status === 'ok' && cleanCount(result.followers) !== null
    ? 'ok'
    : result.status === 'approximate' && cleanCount(result.followers) === null && followersLabel
      ? 'approximate'
      : result.status === 'needs_attention' ? 'needs_attention' : 'missing';
  const entry = {
    id: expected.id,
    handle: expected.handle,
    posts: cleanCount(result.posts),
    followers: status === 'ok' ? cleanCount(result.followers) : null,
    followersLabel: status === 'approximate' ? followersLabel : '',
    following: cleanCount(result.following),
    status,
    message: typeof result.message === 'string' ? result.message.slice(0, 240) : ''
  };
  batch.results = [...batch.results.filter((item) => item.handle !== entry.handle), entry];

  if (entry.status === 'needs_attention') {
    batch.status = 'paused';
    await saveBatch(batch);
    sendToStudio(batch, 'paused', { message: entry.message, profile: entry, index: batch.index + 1 });
    sendResponse({ ok: true, paused: true });
    return;
  }

  sendToStudio(batch, 'profile', { profile: entry, index: batch.index + 1, message: entry.status === 'ok' ? '' : entry.status === 'approximate' ? `Instagram exibiu ${entry.followersLabel} seguidores em @${entry.handle}; o preço deve ser manual.` : `O Instagram não exibiu os números de @${entry.handle}.` });
  batch.index += 1;
  if (batch.index >= batch.profiles.length) {
    batch.status = 'complete';
    const updated = batch.results.filter((item) => item.status === 'ok').length;
    const approximate = batch.results.filter((item) => item.status === 'approximate').length;
    const missing = batch.results.length - updated - approximate;
    await saveBatch(batch);
    sendToStudio(batch, 'complete', { updated, approximate, missing, message: `Lote concluído: ${updated} leitura(s) exata(s)${approximate ? `, ${approximate} abreviada(s) — preço manual` : ''}${missing ? ` e ${missing} sem leitura` : ''}.` });
    sendResponse({ ok: true, complete: true });
    return;
  }

  batch.status = 'running';
  await saveBatch(batch);
  sendToStudio(batch, 'progress', { index: batch.index + 1, message: `Próximo perfil: @${batch.profiles[batch.index].handle}.` });
  await delay(1800);
  batch = await getBatch();
  if (!batch || batch.status !== 'running' || sender.tab?.id !== batch.tabId) {
    sendResponse({ ok: false });
    return;
  }
  try {
    await chrome.tabs.update(batch.tabId, { url: profileUrl(batch.profiles[batch.index].handle) });
    sendResponse({ ok: true, index: batch.index + 1 });
  } catch (error) {
    batch.status = 'error';
    await saveBatch(batch);
    sendToStudio(batch, 'error', { message: error?.message || 'Não foi possível abrir o próximo perfil.' });
    sendResponse({ ok: false });
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === 'START_METRICS') {
    startBatch(message, sender).then(sendResponse, (error) => sendResponse({ ok: false, error: error?.message || 'Erro ao iniciar a extensão.' }));
    return true;
  }

  if (message?.type === 'PROFILE_METRICS') {
    handleProfileResult(message, sender, sendResponse).catch((error) => sendResponse({ ok: false, error: error?.message || 'Erro ao ler o perfil.' }));
    return true;
  }

  if (message?.type === 'PERFORMANCE_PROFILE_RESULT') {
    handlePerformanceResult(message, sender, sendResponse).catch((error) => sendResponse({ ok: false, error: error?.message || 'Erro ao guardar o desempenho do perfil.' }));
    return true;
  }

  if (message?.type === 'GET_METRICS_STATUS') {
    getBatch().then((batch) => sendResponse(batch ? {
      type: 'sync', requestId: batch.requestId, batch: {
        status: batch.status, index: batch.index, total: batch.profiles.length,
        mode: batch.mode || 'metrics', currentHandle: batch.profiles[batch.index]?.handle || '', results: batch.mode === 'performance'
          ? batch.results.map(({ id, handle, status, followers, totalViews, message }) => ({ id, handle, status, followers, totalViews, message }))
          : batch.results
      }
    } : { type: 'sync', batch: null }), () => sendResponse({ type: 'sync', batch: null }));
    return true;
  }

  if (message?.type === 'GET_METRICS_MODE') {
    getBatch().then((batch) => sendResponse({ followersOnly: batch?.followersOnly === true, mode: batch?.mode || 'metrics', reelsLimit: 30 }),
      () => sendResponse({ followersOnly: false }));
    return true;
  }

  if (message?.type === 'CONTINUE_METRICS') {
    getBatch().then(async (batch) => {
      if (!batch || batch.status !== 'paused' || batch.requestId !== message.requestId) return sendResponse({ error: 'Não há lote pausado para retomar.' });
      batch.status = 'running';
      await saveBatch(batch);
      sendToStudio(batch, 'progress', { index: batch.index + 1, message: `Retomando @${batch.profiles[batch.index].handle}.` });
      try {
        await chrome.tabs.update(batch.tabId, { url: profileUrl(batch.profiles[batch.index].handle, batch.mode) });
        sendResponse({ ok: true });
      } catch (error) {
        sendResponse({ error: error?.message || 'Não foi possível retomar a aba.' });
      }
    }, () => sendResponse({ error: 'Não foi possível ler o lote.' }));
    return true;
  }

  if (message?.type === 'STOP_METRICS') {
    getBatch().then(async (batch) => {
      if (!batch || batch.requestId !== message.requestId || !['starting', 'running', 'paused'].includes(batch.status)) return sendResponse({ error: 'Não há lote ativo.' });
      batch.status = 'cancelled';
      await saveBatch(batch);
      if (Number.isInteger(batch.tabId)) await chrome.tabs.remove(batch.tabId).catch(() => {});
      sendToStudio(batch, 'cancelled', { message: 'Busca de métricas parada.' });
      sendResponse({ ok: true });
    }, () => sendResponse({ error: 'Não foi possível parar o lote.' }));
    return true;
  }
  return false;
});

chrome.tabs.onRemoved.addListener((tabId) => {
  getBatch().then(async (batch) => {
    if (!batch || batch.tabId !== tabId || !['starting', 'running', 'paused'].includes(batch.status)) return;
    batch.status = 'cancelled';
    await saveBatch(batch);
    sendToStudio(batch, 'cancelled', { message: 'A aba do Instagram foi fechada; a busca foi interrompida.' });
  }).catch(() => {});
});
