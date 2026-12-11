import {test} from 'node:test';
import assert from 'node:assert/strict';
import {durationLabel,matchesDuration} from '../src/duration.ts';
test('strict under two minutes and inclusive presets',()=>{
 assert.equal(matchesDuration(119.999,'under120',''),true);
 assert.equal(matchesDuration(120,'under120',''),false);
 assert.equal(matchesDuration(120.001,'under120',''),false);
 assert.equal(matchesDuration(30,'30',''),true);
 assert.equal(matchesDuration(30.01,'30',''),false);
 assert.equal(matchesDuration(45,'custom','45'),true);
 assert.equal(matchesDuration(46,'custom','45'),false);
});
test('unknowns and invalid custom limits',()=>{
 assert.equal(matchesDuration(null,'all',''),true);
 assert.equal(matchesDuration(undefined,'under120',''),false);
 assert.equal(matchesDuration(null,'60',''),false);
 for(const limit of ['','-1','abc','0'])assert.equal(matchesDuration(15,'custom',limit),false);
 assert.equal(durationLabel(null),'Duração indisponível');
 assert.equal(durationLabel(61),'1:01');
 assert.equal(durationLabel(119.999),'1:59');
});
