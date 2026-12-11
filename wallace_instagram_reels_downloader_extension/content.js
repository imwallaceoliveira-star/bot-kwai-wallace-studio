(() => {
  const MAX_REELS = 100;
  const clean = (value) => String(value || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const normalizeHandle = (value) => String(value || '').replace(/^@/, '').trim().toLowerCase();
  const digits = (value) => {
    let text = clean(value).toLowerCase().replace(/\s/g, '');
    let multiplier = 1;
    if (/(?:mi|m|million|milh[oã]es?)/i.test(text)) multiplier = 1000000;
    else if (/(?:k|mil)/i.test(text)) multiplier = 1000;
    text = text.replace(/(?:million|milh[oã]es?|mil|mi|k|m)$/i, '').replace(/[^\d.,]/g, '');
    if (!text) return null;
    if (text.includes('.') && text.includes(',')) {
      const decimal = Math.max(text.lastIndexOf('.'), text.lastIndexOf(','));
      text = text.slice(0, decimal).replace(/[.,]/g, '') + '.' + text.slice(decimal + 1);
    } else if (multiplier > 1) text = text.replace(',', '.');
    else text = text.replace(/[.,]/g, '');
    const parsed = Math.round(Number(text) * multiplier);
    return Number.isSafeInteger(parsed) && parsed >= 0 ? parsed : null;
  };
  const extractMetric = (text, labels) => {
    for (const label of labels) {
      const after = new RegExp('([0-9][0-9.,]*(?:\\s*(?:milh[oã]es?|mil|mi|k|m))?)\\s*' + label, 'i').exec(text);
      if (after) return digits(after[1]);
      const before = new RegExp(label + '\\s*([0-9][0-9.,]*(?:\\s*(?:milh[oã]es?|mil|mi|k|m))?)', 'i').exec(text);
      if (before) return digits(before[1]);
    }
    return null;
  };
  const directMp4 = (raw) => {
    if (!raw) return '';
    try {
      const url = new URL(raw, location.href);
      if (url.protocol !== 'https:' || !/\.mp4$/i.test(url.pathname)) return '';
      const host = url.hostname.toLowerCase();
      if (!(host === "cdninstagram.com" || host.endsWith(".cdninstagram.com") || host === "fbcdn.net" || host.endsWith(".fbcdn.net"))) return "";
      return url.href;
    } catch { return ''; }
  };
  const pageHandle = () => {
    const first = location.pathname.split('/').filter(Boolean)[0] || '';
    if (!first || ['reel', 'reels', 'p', 'explore', 'accounts', 'direct'].includes(first.toLowerCase())) return '';
    return /^[a-z0-9._]{1,30}$/i.test(first) ? first : '';
  };
  const pageShortcode = () => {
    const match = location.pathname.match(/^\/(?:reel|reels|p)\/([A-Za-z0-9_-]{3,100})\/?/i);
    return match ? match[1] : '';
  };
  const videoUrlFor = (node) => {
    const sources = [];
    for (const video of Array.from(node.querySelectorAll('video'))) {
      sources.push(video.currentSrc, video.src);
      for (const source of Array.from(video.querySelectorAll('source'))) sources.push(source.src);
    }
    for (const raw of sources) {
      const url = directMp4(raw);
      if (url) return url;
    }
    return '';
  };
  const collect = () => {
    const handle = pageHandle();
    const result = new Map();
    const links = Array.from(document.querySelectorAll('a[href]'));
    for (const link of links) {
      let url;
      try { url = new URL(link.getAttribute('href'), location.origin); } catch { continue; }
      if (!['www.instagram.com', 'instagram.com'].includes(url.hostname)) continue;
      const match = url.pathname.match(/^\/(?:reel|reels)\/([A-Za-z0-9_-]{3,100})\/?$/i);
      if (!match) continue;
      const shortcode = match[1];
      const alt = Array.from(link.querySelectorAll('img[alt]')).map((img) => img.getAttribute('alt')).join(' ');
      const labels = Array.from(link.querySelectorAll('[aria-label],[title]')).flatMap((node) => [node.getAttribute('aria-label'), node.getAttribute('title')]).filter(Boolean).join(' ');
      const linkText = clean([link.getAttribute('aria-label'), labels, link.innerText || link.textContent, alt].filter(Boolean).join(' · '));
      const caption = clean((link.innerText || link.textContent || alt).replace(/\b\d[\d.,]*\s*(?:views?|plays?|visualiza(?:ções|coes)|reprodu(?:ções|coes)|curtidas?|likes?|comments?|comentários?)\b/ig, ''));
      const dateNode = link.querySelector('time[datetime]');
      const publishedAt = dateNode?.getAttribute('datetime') || '';
      const cardVideoUrl = videoUrlFor(link);
      result.set(shortcode, {
        shortcode,
        url: 'https://www.instagram.com/reel/' + shortcode + '/',
        handle,
        caption: caption.slice(0, 500) || 'Reel ' + shortcode,
        views: extractMetric(linkText, ['views?\\b', 'plays?\\b', 'visualiza(?:ções|coes)\\b', 'reprodu(?:ções|coes)\\b', 'visualizaciones\\b']),
        likes: extractMetric(linkText, ['likes?\\b', 'curtidas?\\b']),
        comments: extractMetric(linkText, ['comments?\\b', 'comentários?\\b', 'comentarios\\b']),
        publishedAt,
        coverUrl: link.querySelector('img')?.currentSrc || link.querySelector('img')?.src || '',
        videoUrl: cardVideoUrl
      });
      if (result.size >= MAX_REELS) break;
    }

    const shortcode = pageShortcode();
    if (shortcode) {
      const pageVideo = videoUrlFor(document);
      const ogVideo = directMp4(document.querySelector('meta[property="og:video"]')?.content || document.querySelector('meta[property="og:video:secure_url"]')?.content);
      const existing = result.get(shortcode) || {
        shortcode,
        url: 'https://www.instagram.com/reel/' + shortcode + '/',
        handle,
        caption: clean(document.querySelector('meta[property="og:title"]')?.content || document.title) || 'Reel ' + shortcode,
        views: extractMetric(document.body?.innerText || '', ['views?\\b', 'plays?\\b', 'visualiza(?:ções|coes)\\b', 'reprodu(?:ções|coes)\\b']),
        likes: extractMetric(document.body?.innerText || '', ['likes?\\b', 'curtidas?\\b']),
        comments: extractMetric(document.body?.innerText || '', ['comments?\\b', 'comentários?\\b', 'comentarios\\b']),
        publishedAt: document.querySelector('time[datetime]')?.getAttribute('datetime') || '',
        coverUrl: document.querySelector('meta[property="og:image"]')?.content || '',
        videoUrl: ''
      };
      existing.videoUrl = existing.videoUrl || pageVideo || ogVideo;
      result.set(shortcode, existing);
    }
    return Array.from(result.values());
  };
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const mergeRows = (map, rows) => {
    for (const row of rows) {
      const old = map.get(row.shortcode);
      if (!old) map.set(row.shortcode, row);
      else map.set(row.shortcode, {
        ...old,
        views: old.views ?? row.views,
        likes: old.likes ?? row.likes,
        comments: old.comments ?? row.comments,
        coverUrl: old.coverUrl || row.coverUrl,
        videoUrl: old.videoUrl || row.videoUrl,
        caption: old.caption.length < row.caption.length ? row.caption : old.caption,
        publishedAt: old.publishedAt || row.publishedAt
      });
    }
  };
  const scanPage = async () => {
    const reels = new Map();
    const originalY = window.scrollY;
    mergeRows(reels, collect());
    if (!pageShortcode()) {
      for (let i = 0; i < 8 && reels.size < MAX_REELS; i += 1) {
        window.scrollBy({ top: Math.max(600, Math.floor(window.innerHeight * 1.2)), left: 0, behavior: 'instant' });
        await wait(650);
        mergeRows(reels, collect());
      }
      window.scrollTo({ top: originalY, left: 0, behavior: 'instant' });
    }
    return {
      ok: true,
      handle: pageHandle(),
      reels: Array.from(reels.values()).slice(0, MAX_REELS),
      pageUrl: location.href,
      message: reels.size ? '' : 'Não encontrei links de Reels carregados. Abra a aba Reels do perfil e role a página para carregar conteúdo.'
    };
  };

  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message?.type !== 'WALLACE_SCAN_INSTAGRAM_REELS') return false;
    scanPage().then(sendResponse).catch((error) => sendResponse({ ok: false, message: error?.message || 'Falha ao ler a página atual.' }));
    return true;
  });
})();
