(() => {
  if (window.__wallaceTikTokCollectorV1) return;
  window.__wallaceTikTokCollectorV1 = true;

  const catalog = new Map();
  const selected = new Set();
  const MAX_FOUND = 1000;
  const MAX_SELECTED = 100;
  let lastPage = location.href;
  let scheduled = false;
  let busy = false;
  let panel;

  const clean = value => String(value || '').replace(/\s+/g, ' ').trim();
  function videoUrl(raw) {
    try {
      const url = new URL(raw, location.href);
      if (url.protocol !== 'https:' || !['www.tiktok.com', 'tiktok.com'].includes(url.hostname)) return null;
      const match = url.pathname.match(/^\/@([\w.-]{1,64})\/video\/(\d{8,24})\/?$/i);
      return match ? `https://www.tiktok.com/@${match[1]}/video/${match[2]}` : null;
    } catch { return null; }
  }
  function cardFor(anchor) {
    let node = anchor;
    for (let depth = 0; depth < 8 && node && node !== document.body; depth++, node = node.parentElement) {
      if (!(node instanceof HTMLElement)) continue;
      const rect = node.getBoundingClientRect();
      const ratio = rect.height / Math.max(1, rect.width);
      if (rect.width >= 95 && rect.height >= 150 && rect.height <= 980 && ratio >= .55 && ratio <= 2.6) return node;
    }
    return anchor.parentElement;
  }
  function parseCount(value) {
    const match = clean(value).toLowerCase().replace(/,/g, '.').match(/(\d+(?:\.\d+)?)\s*(k|m|b|mil|mi|bi)?/);
    if (!match) return null;
    const multiplier = ({k:1e3,m:1e6,b:1e9,mil:1e3,mi:1e6,bi:1e9})[match[2]] || 1;
    const number = Math.round(Number(match[1]) * multiplier);
    return Number.isSafeInteger(number) && number >= 0 ? number : null;
  }
  function infoFor(url, card) {
    const title = clean(card?.getAttribute('aria-label') || card?.innerText)
      .replace(/\b(Para você|Seguindo|Amigos|Curtir|Comentar|Compartilhar)\b/gi, ' ').trim().slice(0, 240);
    const image = card?.querySelector('img');
    const coverUrl = image?.currentSrc || image?.src || '';
    const views = card?.querySelector('[data-e2e*="video-views"], [data-e2e*="view-count"]')?.textContent || '';
    return {url, title, coverUrl: /^https:\/\//i.test(coverUrl) ? coverUrl : '', views: parseCount(views)};
  }
  function queryContext() {
    const profile = location.pathname.match(/^\/@([\w.-]{1,64})\/?$/);
    if (profile) return {query: '@' + profile[1], mode: 'Perfil'};
    const params = new URLSearchParams(location.search);
    return {query: clean(params.get('q') || params.get('keyword') || location.pathname.split('/').filter(Boolean).at(-1) || 'TikTok').slice(0, 120), mode: 'Palavra-chave'};
  }
  function updatePanel(message, kind = '') {
    if (!panel) return;
    const count = panel.querySelector('[data-count]');
    const status = panel.querySelector('[data-status]');
    const send = panel.querySelector('[data-send]');
    if (count) count.textContent = `${selected.size} selecionado(s) · ${catalog.size} encontrados`;
    if (send) send.disabled = busy || selected.size === 0;
    if (status && message !== undefined) {
      status.textContent = message || '';
      status.dataset.kind = kind;
    }
    for (const button of document.querySelectorAll('.wallace-tt-choice')) {
      const active = selected.has(button.dataset.url);
      button.textContent = active ? '✓ No lote' : '+ Selecionar';
      button.classList.toggle('wallace-tt-picked', active);
      button.setAttribute('aria-pressed', String(active));
    }
  }
  function toggle(url, card) {
    if (selected.has(url)) selected.delete(url);
    else if (selected.size >= MAX_SELECTED) {
      updatePanel('Limite de 100 vídeos por envio.', 'warn');
      return;
    } else selected.add(url);
    const item = catalog.get(url) || infoFor(url, card);
    catalog.set(url, item);
    updatePanel();
  }
  function injectChoice(card, url) {
    if (!card) return;
    let button = card.querySelector(':scope > .wallace-tt-choice');
    if (!button) {
      if (getComputedStyle(card).position === 'static') card.style.position = 'relative';
      button = document.createElement('button');
      button.type = 'button';
      button.className = 'wallace-tt-choice';
      button.addEventListener('click', event => {
        event.preventDefault(); event.stopPropagation(); event.stopImmediatePropagation();
        toggle(button.dataset.url, card);
      }, true);
      card.appendChild(button);
    }
    button.dataset.url = url;
    button.textContent = selected.has(url) ? '✓ No lote' : '+ Selecionar';
    button.classList.toggle('wallace-tt-picked', selected.has(url));
    button.setAttribute('aria-pressed', String(selected.has(url)));
  }
  function scan() {
    scheduled = false;
    if (location.href !== lastPage) {
      lastPage = location.href;
      catalog.clear(); selected.clear();
      updatePanel('Busca alterada. A seleção anterior foi limpa.');
    }
    for (const anchor of document.querySelectorAll('a[href*="/video/"]')) {
      if (catalog.size >= MAX_FOUND) break;
      if (anchor.closest('#wallace-tt-panel')) continue;
      const url = videoUrl(anchor.getAttribute('href'));
      if (!url) continue;
      const card = cardFor(anchor);
      const data = infoFor(url, card);
      const previous = catalog.get(url);
      catalog.set(url, previous ? {...previous, title: data.title || previous.title, coverUrl: data.coverUrl || previous.coverUrl, views: data.views ?? previous.views} : data);
      injectChoice(card, url);
    }
    updatePanel();
  }
  function scheduleScan() {
    if (scheduled) return;
    scheduled = true;
    setTimeout(scan, 500);
  }
  function makePanel() {
    if (document.getElementById('wallace-tt-panel')) return;
    panel = document.createElement('section');
    panel.id = 'wallace-tt-panel';
    panel.innerHTML = '<header><b>Wallace Studio · TikTok</b><button type="button" data-clear aria-label="Limpar seleção">Limpar</button></header><div data-count>0 selecionados</div><p data-status>Marque os vídeos carregados na página.</p><button type="button" data-send disabled>Enviar seleção ao Studio</button>';
    panel.querySelector('[data-clear]').addEventListener('click', () => { selected.clear(); updatePanel('Seleção limpa.'); });
    panel.querySelector('[data-send]').addEventListener('click', sendSelected);
    document.body.appendChild(panel);
  }
  async function sendSelected() {
    if (!selected.size || busy) return;
    busy = true;
    const videos = [...selected].map(url => catalog.get(url)).filter(Boolean);
    const context = queryContext();
    updatePanel('Enviando vídeos selecionados…');
    try {
      const response = await chrome.runtime.sendMessage({type: 'TT_IMPORT_SELECTED', videos, ...context});
      if (!response?.ok) throw Error(response?.error || 'Não foi possível enviar ao Studio.');
      selected.clear();
      updatePanel('Seleção enviada. Confira a nova aba do Explorar no Studio.', 'ok');
    } catch (error) {
      updatePanel(String(error.message || error), 'error');
    } finally { busy = false; updatePanel(); }
  }
  chrome.runtime.onMessage.addListener(message => {
    if (message?.type !== 'TT_IMPORT_FINISHED') return;
    updatePanel(message.ok ? `${message.imported || 0} vídeo(s) recebidos pelo Studio.` : message.error || 'Falha ao importar.', message.ok ? 'ok' : 'error');
  });
  makePanel();
  new MutationObserver(scheduleScan).observe(document.documentElement, {childList: true, subtree: true});
  window.addEventListener('scroll', scheduleScan, {passive: true});
  setInterval(scheduleScan, 2500);
  scheduleScan();
})();
