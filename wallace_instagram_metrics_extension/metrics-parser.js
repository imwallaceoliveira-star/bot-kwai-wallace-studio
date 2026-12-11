(() => {
  const cleanText = (value) => String(value || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const unitPattern = /(?:milh(?:ão|ões)|milhoes|million|millions|mil|mi|k|m)\s*$/i;

  const parseCount = (raw) => {
    if (!raw) return null;
    let text = cleanText(raw).toLowerCase();
    let multiplier = 1;
    if (/\b(?:milh(?:ão|ões)|milhoes|million|millions|mi)\b/.test(text) || /m\s*$/.test(text)) multiplier = 1_000_000;
    else if (/\bmil\b/.test(text) || /k\s*$/.test(text)) multiplier = 1_000;
    text = text.replace(/\b(?:milh(?:ão|ões)|milhoes|million|millions|mi|mil|k|m)\b/g, '').replace(/[kKmM]\s*$/, '').trim();
    text = text.replace(/[^\d.,]/g, '');
    if (!text) return null;
    if (multiplier === 1) {
      text = text.replace(/[.,]/g, '');
    } else if (text.includes('.') && text.includes(',')) {
      const decimal = Math.max(text.lastIndexOf('.'), text.lastIndexOf(','));
      text = text.slice(0, decimal).replace(/[.,]/g, '') + '.' + text.slice(decimal + 1);
    } else {
      text = text.replace(',', '.');
    }
    const count = Math.round(Number(text) * multiplier);
    return Number.isSafeInteger(count) && count >= 0 && count <= 10_000_000_000 ? count : null;
  };

  const countMatches = (text, labels, callback) => {
    for (const label of labels) {
      const pattern = new RegExp('([0-9][0-9.,]*(?:\\s*(?:milh(?:ão|ões)|milhoes|million|millions|mil|mi|k|m))?)\\s*' + label, 'ig');
      let match;
      while ((match = pattern.exec(String(text || ''))) !== null) {
        const value = callback(match[1]);
        if (value !== null) return value;
      }
    }
    return null;
  };

  const readNumber = (text, labels) => countMatches(text, labels, parseCount);
  // Profile headers can expose several labelled follower values at once
  // (accessible text, a portal tooltip and a hidden responsive copy).  The
  // first one is not necessarily the real profile total and used to produce
  // frozen 0/1 readings.  For exact values, collect every labelled candidate
  // and keep the largest one; unlabelled numbers are never considered.
  const readExactNumber = (text, labels) => {
    const values = [];
    for (const label of labels) {
      const pattern = new RegExp('([0-9][0-9.,]*(?:\\s*(?:milh(?:ão|ões)|milhoes|million|millions|mil|mi|k|m))?)\\s*' + label, 'ig');
      let match;
      while ((match = pattern.exec(String(text || ''))) !== null) {
        if (unitPattern.test(cleanText(match[1]))) continue;
        const value = parseCount(match[1]);
        if (value !== null) values.push(value);
      }
    }
    return values.length ? Math.max(...values) : null;
  };
  const hasAbbreviatedNumber = (text, labels) => countMatches(text, labels, (raw) => unitPattern.test(cleanText(raw)) ? 1 : null) !== null;
  const readAbbreviatedLabel = (text, labels) => {
    for (const label of labels) {
      const pattern = new RegExp('([0-9][0-9.,]*(?:\\s*(?:milh(?:ão|ões)|milhoes|million|millions|mil|mi|k|m)))\\s*' + label, 'ig');
      const match = pattern.exec(String(text || ''));
      if (!match) continue;
      const raw = cleanText(match[1]).toLowerCase();
      const number = raw.replace(/\s*(?:milh(?:ão|ões)|milhoes|million|millions|mil|mi|k|m)$/i, '').replace('.', ',');
      const unit = raw.match(/(?:milh(?:ão|ões)|milhoes|million|millions|mil|mi|k|m)$/i)?.[0]?.toLowerCase();
      if (!unit) continue;
      return `${number} ${['mil', 'k'].includes(unit) ? 'mil' : 'mi'}`;
    }
    return null;
  };

  globalThis.WallaceMetricsParser = { parseCount, readNumber, readExactNumber, hasAbbreviatedNumber, readAbbreviatedLabel };
})();
