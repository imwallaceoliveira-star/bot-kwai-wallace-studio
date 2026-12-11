const { chromium } = require('playwright');
const path = require('path');
const assert = require('assert/strict');

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    args: ['--no-first-run'],
  });
  try {
    const page = await browser.newPage();
    await page.setContent(['<!doctype html><html lang="pt-BR"><head>',
      '<style>.grid {display:flex;gap:12px}.card{display:block;width:152px;height:262px;background:#101727;color:white}</style>',
      '</head><body><h1>Ladroes pillados</h1><div class="grid">',
      '<a class="card" href="https://www.facebook.com/reel/12345678901"><img alt="capa" src="data:," />16 mil</a>',
      '<a class="card" href="https://www.facebook.com/reel/98765432109"><img alt="capa" src="data:," />22 mil</a>',
      '<a class="card" href="https://example.org/not-reel">nao é Reel</a>',
      '</div></body></html>'].join(''));
    await page.evaluate(() => {
      window.__wallace_messages = [];
      window.chrome = {
        runtime: {
          onMessage: {addListener(fn){window.__wallace_listener = fn}},
          async sendMessage(msg){window.__wallace_messages.push(msg);return {ok:true,requestId:'qa'}},
        }
      };
    });
    const folder=path.join(__dirname,'..','wallace_facebook_reels_extension');
    await page.addStyleTag({path:path.join(folder,'collector.css')});
    await page.addScriptTag({path:path.join(folder,'collector.js')});
    await page.waitForSelector('.wallace-fb-choice');
    assert.equal(await page.locator('.wallace-fb-choice').count(),2);
    await page.locator('.wallace-fb-choice').first().click();
    assert.equal(await page.locator('#wallace-fb-count').innerText(),'1 selecionado(s)');
    assert.equal((await page.locator('a.card').first().getAttribute('href'))?.includes('12345678901'),true);
    await page.locator('.wallace-fb-choice').nth(1).click();
    await page.locator('#wallace-fb-send').click();
    await page.waitForFunction(() => window.__wallace_messages.length === 1);
    const messages=await page.evaluate(() => window.__wallace_messages);
    assert.equal(messages[0].type,'FB_IMPORT_SELECTED');
    assert.equal(messages[0].reels.length,2);
    assert.equal(messages[0].reels[0].url,'https://www.facebook.com/reel/12345678901');
    await page.evaluate(()=>window.__wallace_listener({type:'FB_IMPORT_FINISHED',ok:true,imported:2}));
    assert.equal(await page.locator('#wallace-fb-count').innerText(),'0 selecionado(s)');
    await page.locator('.grid').evaluate(root=>{
      const card = document.createElement('a');
      card.href='https://www.facebook.com/reel/22222222222';
      card.className='card';
      card.innerText='3,6 mil';
      root.appendChild(card);
    });
    await page.waitForFunction(() => document.querySelectorAll('.wallace-fb-choice').length === 3);
    console.log('PASS UI: checkboxes, selection, transfer, confirmation, dynamic cards');
  } finally { await browser.close(); }
})().catch(error => {console.error(error);process.exit(1)});
