import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const source = await readFile(new URL('../metrics-parser.js', import.meta.url), 'utf8');
const context = {};
runInNewContext(source, context);
const parser = context.WallaceMetricsParser;
const followerLabels = ['followers?\\b', 'seguidor(?:es)?\\b'];

test('lê contagens completas em formatos pt-BR e inglês', () => {
  assert.equal(parser.readExactNumber('9.288 seguidores', followerLabels), 9288);
  assert.equal(parser.readExactNumber('9,288 followers', followerLabels), 9288);
});

test('não converte contagem abreviada em número exato', () => {
  assert.equal(parser.readExactNumber('1,2 mi seguidores', followerLabels), null);
  assert.equal(parser.hasAbbreviatedNumber('1,2 mi seguidores', followerLabels), true);
  assert.equal(parser.readAbbreviatedLabel('10,3 mil seguidores', followerLabels), '10,3 mil');
  assert.equal(parser.readAbbreviatedLabel('10.3K followers', followerLabels), '10,3 mil');
  assert.equal(parser.readAbbreviatedLabel('1,2 mi seguidores', followerLabels), '1,2 mi');
});

test('continua procurando se o primeiro texto estiver abreviado', () => {
  assert.equal(parser.readExactNumber('1,2 mi seguidores · título acessível: 1.234 seguidores', followerLabels), 1234);
});

test('prefere a maior cópia rotulada e ignora números soltos de tooltips', () => {
  assert.equal(parser.readExactNumber('1 seguidores · cabeçalho acessível: 1.605 seguidores · 0', followerLabels), 1605);
});

test('mantém parsing compacto para views dos Reels', () => {
  assert.equal(parser.readNumber('12,5 mil visualizações', ['visualiza(?:ções|coes)\\b']), 12500);
});
