(() => {
  const $ = (selector) => document.querySelector(selector);
  const statusEl = $('#status');
  let reels = [];
  let activeTab = null;
  const selected = new Set();
  const number = (value) => value === null || value === undefined ? '—' : new Intl.NumberFormat('pt-BR').format(value);
  const say = (message, error = false) => {
    statusEl.textContent = message || '';
    statusEl.classList.toggle('error', error);
  };
  const selectedReels = () => reels.filter((item) => selected.has(item.shortcode));
  const sortableValue = (item, field) => field === 'newest' || field === 'oldest'
    ? (item.publishedAt ? new Date(item.publishedAt).getTime() || null : null)
    : item[field];
  const sortReels = () => {
    const field = $('#sortBy').value;
    reels.sort((a, b) => {
      const av = sortableValue(a, field);
      const bv = sortableValue(b, field);
      if (av === null && bv === null) return a.shortcode.localeCompare(b.shortcode);
      if (av === null) return 1;
      if (bv === null) return -1;
      return field === 'oldest' ? av - bv : bv - av;
    });
    render();
  };
  const make = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const render = () => {
    const root = $('#results');
    root.replaceChildren();
    if (!reels.length) {
      root.append(make('div', 'empty', 'Nenhum Reel carregado nesta página.'));
    } else {
      for (const reel of reels) {
        const row = make('article', 'reel');
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.checked = selected.has(reel.shortcode);
        check.setAttribute('aria-label', 'Selecionar Reel ' + reel.shortcode);
        check.addEventListener('change', () => {
          if (check.checked) selected.add(reel.shortcode);
          else selected.delete(reel.shortcode);
          updateButtons();
        });
        row.append(check);
        const img = make('img', 'cover');
        img.alt = '';
        img.loading = 'lazy';
        img.src = reel.coverUrl || '';
        img.onerror = () => { img.removeAttribute('src'); };
        row.append(img);
        const info = make('div', 'details');
        info.append(make('div', 'caption', reel.caption || 'Reel ' + reel.shortcode));
        info.append(make('div', 'metrics', '▶ ' + number(reel.views) + '  ♥ ' + number(reel.likes) + '  ▢ ' + number(reel.comments)));
        info.append(make('span', reel.videoUrl ? 'tag' : 'tag no', reel.videoUrl ? 'MP4 direto disponível' : 'MP4 direto não exposto'));
        row.append(info);
        const open = make('a', 'open', 'Abrir Reel');
        open.href = reel.url;
        open.target = '_blank';
        open.rel = 'noopener';
        row.append(open);
        root.append(row);
      }
    }
    const withViews = reels.filter((item) => item.views !== null).length;
    const direct = reels.filter((item) => Boolean(item.videoUrl)).length;
    document.querySelector("#summaryCount").textContent = reels.length + " Reel(s) · " + withViews + " com visualizações · " + selected.size + " selecionado(s)";
    $('#downloadCount').textContent = direct + ' MP4 direto';
    updateButtons();
  };
  const updateButtons = () => {
    const chosen = selectedReels();
    const downloadable = chosen.filter((item) => item.videoUrl);
    $('#download').disabled = !downloadable.length;
    $('#download').textContent = downloadable.length ? 'Baixar ' + downloadable.length + ' MP4(s) no PC' : 'Baixar selecionados no PC';
    $('#sendStudio').disabled = !chosen.length;
    $('#sendStudio').textContent = chosen.length ? 'Enviar ' + chosen.length + ' ao Explorar do Studio 65' : 'Enviar ao Explorar do Studio 65';
    $('#selectDownloadable').disabled = !reels.some((item) => item.videoUrl);
    document.querySelector("#selectTop5").disabled = !reels.length;
    document.querySelector("#selectTop10").disabled = !reels.length;
    document.querySelector("#selectAll").disabled = !reels.length;
  };
  const getActiveTab = async () => {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    activeTab = tabs[0] || null;
    return activeTab;
  };
  $('#scan').addEventListener('click', async () => {
    say('Lendo Reels carregados…');
    $('#scan').disabled = true;
    try {
      const tab = await getActiveTab();
      if (!tab?.id || !/^https:\/\/(www\.)?instagram\.com\//i.test(tab.url || '')) {
        throw new Error('Abra primeiro o perfil do Instagram ou a aba Reels que deseja analisar.');
      }
      const response = await chrome.tabs.sendMessage(tab.id, { type: 'WALLACE_SCAN_INSTAGRAM_REELS' });
      if (!response?.ok) throw new Error(response?.message || 'Não consegui ler esta página. Atualize a aba do Instagram e tente novamente.');
      reels = response.reels || [];
      selected.clear();
      $('#pageInfo').textContent = (response.handle ? '@' + response.handle : 'Página do Instagram') + ' · ' + new URL(response.pageUrl).pathname;
      $('#pageBadge').textContent = response.handle ? '@' + response.handle : 'Instagram';
      sortReels();
      say(response.message || 'Leitura concluída. Confira a seleção antes de baixar ou enviar ao Studio.');
    } catch (error) {
      say(error?.message || 'Falha ao ler a página.', true);
    } finally {
      $('#scan').disabled = false;
    }
  });
  const selectTop = (count) => {
    selected.clear();
    for (const item of reels.slice(0, count)) selected.add(item.shortcode);
    render();
  };
  document.querySelector("#selectTop5").addEventListener("click", () => selectTop(5));
  document.querySelector("#selectTop10").addEventListener("click", () => selectTop(10));
  document.querySelector("#selectAll").addEventListener("click", () => {
    selected.clear();
    for (const item of reels) selected.add(item.shortcode);
    render();
  });
  $('#sortBy').addEventListener('change', sortReels);
  $('#selectDownloadable').addEventListener('click', () => {
    selected.clear();
    for (const item of reels) if (item.videoUrl) selected.add(item.shortcode);
    render();
  });
  $('#download').addEventListener('click', async () => {
    const items = selectedReels().filter((item) => item.videoUrl);
    if (!items.length) return;
    say('Iniciando ' + items.length + ' download(s)…');
    const response = await chrome.runtime.sendMessage({ type: 'WALLACE_DOWNLOAD_INSTAGRAM_REELS', items });
    if (!response?.ok) return say(response?.error || 'Não foi possível iniciar os downloads.', true);
    say(response.started + ' download(s) iniciado(s) em Downloads/Wallace Studio Reels' + (response.failed ? '; ' + response.failed + ' falharam.' : '.'));
  });
  $('#sendStudio').addEventListener('click', async () => {
    const items = selectedReels();
    if (!items.length) return;
    say('Enviando metadados ao Wallace Studio na porta 8765…');
    try {
      const response = await fetch('http://127.0.0.1:8765/api/extension/instagram/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          profileHandle: items[0].handle || '',
          reels: items.map((item) => ({
            url: item.url,
            title: item.caption || 'Reel ' + item.shortcode,
            views: item.views,
            likes: item.likes,
            comments: item.comments,
            coverUrl: item.coverUrl,
            videoUrl: item.videoUrl || '',
            needsResolve: !item.videoUrl
          }))
        })
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok || !result.ok) throw new Error(result.error || 'O Studio recusou a importação (' + response.status + ').');
      say(result.imported + ' Reel(s) enviados para Explorar no Studio 65. Downloads não foram iniciados.');
    } catch (error) {
      say(error?.message || 'O Wallace Studio 65 não respondeu. Abra o Studio e tente novamente.', true);
    }
  });
  getActiveTab().then((tab) => {
    if (tab?.url && /^https:\/\/(www\.)?instagram\.com\//i.test(tab.url)) {
      try { $('#pageInfo').textContent = new URL(tab.url).pathname + ' · clique para ler os Reels'; } catch {}
    } else {
      $('#pageBadge').textContent = 'Abra Instagram';
      $('#pageInfo').textContent = 'Acesse um perfil do Instagram e abra a aba Reels.';
    }
  });
})();

