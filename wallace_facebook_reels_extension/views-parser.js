/* Somente contagens de visualizacoes visiveis; nenhuma API da plataforma. */
(function(root) {
  'use strict';
  const compact = text => String(text || '').replace(/[\u00a0\u202f]/g, ' ').replace(/\s+/g, ' ').trim();
  const units = {mil:1000, k:1000, milhao:1e6, milhoes:1e6, 'milhão':1e6, 'milhões':1e6, mi:1e6, m:1e6, bilhao:1e9, bilhoes:1e9, 'bilhão':1e9, 'bilhões':1e9, bi:1e9, b:1e9};
  const NUM = '\\d{1,3}(?:[.,]\\d{3})+|\\d+(?:[.,]\\d+)?';
  const UNIT = 'milh(?:ã|a)o(?:es|s)?|milhões|bilh(?:ã|a)o(?:es|s)?|mil|mi|bi|k|m|b';
  const metricPattern = new RegExp('^\\s*(' + NUM + ')\\s*(' + UNIT + ')?\\s*$', 'i');
  const labelPattern = /visualiza|views?|reprodu|plays?/i;

  function parseCount(text) {
    const match = compact(text).match(metricPattern);
    if (!match) return null;
    const unit = (match[2] || '').toLowerCase();
    const multiplier = unit ? units[unit] : 1;
    if (!multiplier) return null;
    let n;
    if (unit) n = Number(match[1].replace(',', '.'));
    else {
      const raw = match[1];
      if (/^\d{1,3}(?:[.,]\d{3})+$/.test(raw)) n = Number(raw.replace(/[.,]/g, ''));
      else n = Number(raw.replace(',', '.'));
      if (!Number.isInteger(n)) return null;
    }
    n = Math.round(n * multiplier);
    return Number.isSafeInteger(n) && n >= 0 && n <= 10000000000 ? n : null;
  }

  function parseLabeled(text) {
    const clean = compact(text);
    if (!labelPattern.test(clean)) return null;
    const before = clean.match(new RegExp('(' + NUM + ')\\s*(' + UNIT + ')?\\s*(?:visualiza\\S*|views?|reprodu\\S*|plays?)', 'i'));
    const after = clean.match(new RegExp('(?:visualiza\\S*|views?|reprodu\\S*|plays?)\\s*:?\\s*(' + NUM + ')\\s*(' + UNIT + ')?', 'i'));
    return parseCount(before ? before[1] + (before[2] || '') : '') ??
      parseCount(after ? after[1] + (after[2] || '') : '');
  }

  function fromCard(card) {
    if (!card) return null;
    for (const node of [card, ...card.querySelectorAll('[aria-label],[title]')].slice(0,70)) {
      for (const value of [node.getAttribute('aria-label'),node.getAttribute('title')]) {
        const count = parseLabeled(value);
        if (count !== null) return count;
      }
    }
    const lines = String(card.innerText || '').split(/\r?\n/).map(compact).filter(Boolean)
      .filter(line => !/^(?:selecionar|selecionado|wallace studio|\+ selecionar|✓ selecionado)/i.test(line));
    for (const line of lines.slice(-8)) {
      const count = parseLabeled(line);
      if (count !== null) return count;
    }
    const candidates = lines.slice(-5).map(parseCount).filter(value => value !== null);
    return candidates.length === 1 ? candidates[0] : null;
  }
  const api = Object.freeze({parseCount, parseLabeled, fromCard});
  root.WallaceFBViews = api;
  if (typeof module === 'object' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
