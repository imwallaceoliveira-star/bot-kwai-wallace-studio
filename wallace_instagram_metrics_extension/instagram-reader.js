(() => {
  const ownHandle = () => {
    const parts = location.pathname.split('/').filter(Boolean);
    return (parts[0] || '').toLowerCase();
  };

  const cleanText = (value) => String(value || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const { parseCount, readNumber, readExactNumber, hasAbbreviatedNumber, readAbbreviatedLabel } = globalThis.WallaceMetricsParser;

  const profileRoot = () => document.querySelector('main') || document.querySelector('header');

  const profileHeader = (root) => root?.querySelector('header') || document.querySelector('main header') || root;

  const followerControl = (header) => {
    const controls = Array.from(header?.querySelectorAll('a,button,[role="button"],[tabindex]') || []);
    return controls.find((node) => {
      const text = [node.innerText, node.textContent, node.getAttribute('aria-label'), node.getAttribute('title')].filter(Boolean).join(' ');
      return /followers?\b|seguidor(?:es)?\b/i.test(text) && /\d/.test(text);
    }) || null;
  };

  let hoveredFollowerControl = null;
  const revealFollowerTooltip = (control) => {
    if (!control || hoveredFollowerControl === control) return;
    hoveredFollowerControl = control;
    try {
      if (typeof PointerEvent === 'function') {
        control.dispatchEvent(new PointerEvent('pointerover', { bubbles: true, pointerType: 'mouse' }));
        control.dispatchEvent(new PointerEvent('pointerenter', { bubbles: false, pointerType: 'mouse' }));
      }
      control.dispatchEvent(new MouseEvent('mouseover', { bubbles: true, view: window }));
      control.dispatchEvent(new MouseEvent('mouseenter', { bubbles: false, view: window }));
    } catch {}
  };

  const tooltipText = (control) => {
    if (!control) return [];
    const references = [control.getAttribute('aria-describedby'), control.getAttribute('aria-controls')]
      .filter(Boolean).join(' ').split(/\s+/).filter(Boolean);
    const referenced = references
      .map((id) => document.getElementById(id)).filter(Boolean);
    const controlId = control.id;
    const linked = controlId ? Array.from(document.querySelectorAll('[role="tooltip"]')).filter((node) =>
      (node.getAttribute('aria-labelledby') || '').split(/\s+/).includes(controlId)
    ) : [];
    // Instagram may portal the hover tooltip outside the profile header without
    // linking it through aria-describedby/aria-labelledby. Include visible
    // tooltips; the follower-label parser below keeps unrelated overlays out.
    const visible = [...new Set([...referenced, ...linked, ...document.querySelectorAll('[role="tooltip"]')])].filter((node) => {
      const rect = node.getBoundingClientRect();
      const style = getComputedStyle(node);
      return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
    });
    return visible.map((node) => node.innerText || node.textContent || '').filter(Boolean);
  };

  const metricText = (root, control) => {
    const meta = Array.from(document.querySelectorAll('meta[name="description"], meta[property="og:description"]'))
      .map((node) => node.getAttribute('content') || '').filter(Boolean);
    const header = profileHeader(root);
    const labeled = Array.from(header?.querySelectorAll('a,button,[role="button"],[aria-label],[title]') || [])
      .flatMap((node) => {
        const values = [node.getAttribute('aria-label'), node.getAttribute('title'), node.innerText || node.textContent];
        return values.filter(Boolean);
      });
    const scopedText = header?.innerText || root?.innerText || '';
    return [...tooltipText(control), ...labeled, ...meta, scopedText.slice(0, 6000)].map(cleanText).filter(Boolean);
  };

  const exactMetric = (sources, labels, allowBareNumber = false) => {
    for (const source of sources) {
      const value = readExactNumber(source, labels);
      if (value !== null) return value;
      if (allowBareNumber && /^[0-9][0-9.,]*$/.test(cleanText(source))) {
        const bare = parseCount(source);
        if (bare !== null) return bare;
      }
    }
    return null;
  };

  const profileData = () => {
    const root = profileRoot();
    const header = profileHeader(root);
    const control = followerControl(header);
    revealFollowerTooltip(control);
    const sources = metricText(root, control);
    const followerLabels = ['followers?\\b', 'seguidor(?:es)?\\b'];
    const hoverSources = tooltipText(control);
    // Never treat an unlabelled number from a tooltip as the follower count.
    // Instagram renders several unrelated bare numbers in the same portal
    // (carousel position, notifications and accessibility controls); the old
    // allowBareNumber fallback turned those into false readings such as 0/1.
    // A value is accepted only when it is associated with the followers label.
    const followers = exactMetric(hoverSources, followerLabels) ?? exactMetric(sources, followerLabels);
    const followersAbbreviated = followers === null && sources.some((source) => hasAbbreviatedNumber(source, followerLabels));
    const followersLabel = followersAbbreviated
      ? hoverSources.map((source) => readAbbreviatedLabel(source, followerLabels)).find(Boolean) ||
        sources.map((source) => readAbbreviatedLabel(source, followerLabels)).find(Boolean) || null
      : null;
    const text = sources.join(' · ');
    return {
      handle: ownHandle(),
      followers,
      followersAbbreviated,
      followersLabel,
      following: readNumber(text, ['following\\b', 'seguindo\\b']),
      posts: readNumber(text, ['posts?\\b', 'publica(?:ções|coes)\\b', 'publicaciones\\b'])
    };
  };

  const needsAttention = () => {
    const path = location.pathname.toLowerCase();
    const visible = (document.body?.innerText || '').slice(0, 5000);
    return path.includes('/accounts/login') || path.includes('/challenge') || path.includes('/checkpoint') ||
      /captcha|confirm(?:e|\s+your) (?:your )?identity|login to continue|log in to instagram|try again later|temporarily blocked|verify it.?s you/i.test(visible);
  };

  const collectReels = () => {
    const links = Array.from(document.querySelectorAll('a[href]'));
    const seen = new Set();
    const reels = [];
    for (const link of links) {
      let url;
      try { url = new URL(link.getAttribute('href'), location.origin); } catch { continue; }
      if (url.hostname !== 'www.instagram.com' && url.hostname !== 'instagram.com') continue;
      const match = url.pathname.match(/^\/(?:reel|reels)\/([A-Za-z0-9_-]{3,100})\/?$/i);
      if (!match || seen.has(match[1])) continue;
      seen.add(match[1]);

      const rawLinkText = link.innerText || link.textContent || '';
      const linkText = cleanText(rawLinkText);
      const labels = Array.from(link.querySelectorAll('[aria-label],[title]')).flatMap((node) => [
        node.getAttribute('aria-label') || '', node.getAttribute('title') || ''
      ]).join(' · ');
      const signals = `${labels} · ${linkText}`;
      let views = readNumber(signals, ['views?\\b', 'visualiza(?:ções|coes)\\b', 'reprodu(?:ções|coes)\\b', 'plays?\\b']);
      if (views === null) {
        const candidates = rawLinkText.split(/[\n\r]+/).map(cleanText)
          .filter((line) => /^[0-9][0-9.,]*(?:\s*(?:milh(?:ão|ões)|milhoes|million|millions|mil|mi|k|m))?$/i.test(line))
          .map(parseCount).filter((value) => value !== null);
        if (candidates.length) views = Math.max(...candidates);
      }

      const captionLines = rawLinkText.split(/[\n\r]+/).map(cleanText)
        .filter((line) => line && !/^[0-9][0-9.,]*(?:\s*(?:milh(?:ão|ões)|milhoes|million|millions|mil|mi|k|m))?$/i.test(line));
      const imageAlt = link.querySelector('img')?.getAttribute('alt') || '';
      const caption = cleanText(captionLines.join(' ').replace(labels, '')) || cleanText(imageAlt);
      const likes = readNumber(signals, ['likes?\\b', 'curtidas?\\b']);
      const comments = readNumber(signals, ['comments?\\b', 'comentários?\\b', 'comentarios\\b']);
      reels.push({ shortcode: match[1], caption: caption.slice(0, 1000), views, likes, comments, publishedAt: '' });
      if (reels.length >= 30) break;
    }
    return reels;
  };

  const wait = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

  const scanPerformance = async (base) => {
    const reels = new Map();
    const merge = () => {
      for (const reel of collectReels()) {
        const previous = reels.get(reel.shortcode);
        if (!previous || previous.views === null && reel.views !== null) reels.set(reel.shortcode, reel);
      }
    };
    merge();
    for (let page = 0; page < 2 && reels.size < 30; page += 1) {
      window.scrollBy({ top: Math.max(500, Math.floor(window.innerHeight * 1.35)), left: 0, behavior: 'instant' });
      await wait(700);
      merge();
    }
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' });
    const values = Array.from(reels.values()).slice(0, 30);
    const hasMetrics = base.followers !== null || base.posts !== null || values.some((reel) => reel.views !== null);
    const hasExactFollowers = base.followers !== null;
    return {
      ...base,
      reelsCount: values.length,
      reels: values,
      status: hasExactFollowers ? 'ok' : 'missing',
      message: hasExactFollowers ? '' : base.followersAbbreviated
        ? 'O Instagram só exibiu uma contagem abreviada de seguidores; outros dados podem ter sido salvos, mas seguidores ficaram sem valor para evitar estimativa.'
        : hasMetrics
          ? 'O Instagram não exibiu a contagem exata de seguidores; outros dados públicos podem ter sido salvos.'
          : 'O Instagram não exibiu números públicos neste perfil.'
    };
  };

  let sent = false;
  const started = Date.now();
  const startPolling = (mode, followersOnly) => {
    const poll = () => {
      if (sent) return;
      if (needsAttention()) {
        sent = true;
        const result = { ...profileData(), status: 'needs_attention', message: 'O Instagram pediu login ou verificação. Resolva na aba aberta e retome pelo Studio.' };
        chrome.runtime.sendMessage({ type: mode === 'performance' ? 'PERFORMANCE_PROFILE_RESULT' : 'PROFILE_METRICS', result });
        return;
      }
      const result = profileData();
      const ready = result.followers !== null && (followersOnly || result.posts !== null);
      if (mode === 'performance' ? ready || Date.now() - started >= 12000 : ready || Date.now() - started >= 12000) {
        sent = true;
        if (mode === 'performance') {
          void scanPerformance(result).then((performance) => {
            chrome.runtime.sendMessage({ type: 'PERFORMANCE_PROFILE_RESULT', result: performance });
          }).catch(() => {
            chrome.runtime.sendMessage({ type: 'PERFORMANCE_PROFILE_RESULT', result: {
              ...result,
              reels: [],
              reelsCount: 0,
              status: result.followers !== null ? 'ok' : 'missing',
              message: result.followers === null
                ? 'O Instagram não exibiu a contagem exata de seguidores; os Reels não puderam ser lidos nesta tentativa.'
                : 'Não foi possível percorrer os Reels visíveis nesta tentativa.'
            } });
          });
        } else {
          chrome.runtime.sendMessage({ type: 'PROFILE_METRICS', result: {
            ...result,
            following: followersOnly ? null : result.following,
            posts: followersOnly ? null : result.posts,
            status: result.followers !== null ? 'ok' : result.followersLabel ? 'approximate' : 'missing',
            message: result.followers === null ? result.followersLabel
              ? `Seguidores exibidos como ${result.followersLabel} (aproximado); o preço deve ser manual.`
              : 'O Instagram não exibiu a contagem exata de seguidores.' : ''
          } });
        }
        return;
      }
      window.setTimeout(poll, 900);
    };
    window.setTimeout(poll, 900);
  };

  chrome.runtime.sendMessage({ type: 'GET_METRICS_MODE' }, (response) => {
    startPolling(response?.mode || 'metrics', response?.followersOnly === true);
  });
})();
