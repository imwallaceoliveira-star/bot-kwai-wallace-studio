const {chromium} = require('playwright');
const assert = require('assert/strict');
const path = require('path');

(async () => {
 const browser = await chromium.launch({
   headless:true, executablePath:'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
   args:['--no-first-run']
 });
 try {
   const page = await browser.newPage({viewport:{width:1280,height:920}});
   await page.setContent(['<!DOCTYPE html><html lang="pt-BR"><head>',
    '<style>.grid{display:flex;gap:10px;flex-wrap:wrap;width:790px}.card{display:block;position:relative;width:142px;height:250px;background:#121b25;color:white;white-space:pre-line}</style></head>',
    '<body><h1>Ladroes pillados</h1><section class="grid">',
    '<a class="card" href="https://www.facebook.com/reel/11111111111">16 mil</a>',
    '<a class="card" href="https://www.facebook.com/reel/22222222222">22 mil</a>',
    '<a class="card" href="https://www.facebook.com/reel/33333333333">625</a>',
    '<a class="card" href="https://www.facebook.com/reel/44444444444" aria-label="1,2 mi visualizações">um vídeo</a>',
    '<a class="card" href="https://www.facebook.com/reel/55555555555">sem numero</a>',
    '</section></body></html>'].join(''));
   await page.evaluate(() => {
     window.__wallace_messages=[];
     window.chrome={runtime:{
       onMessage:{addListener(fn){window.__wallace_listener=fn}},
       async sendMessage(message) {window.__wallace_messages.push(message);return {ok:true,requestId:'test'};}
     }};
   });
   const base=path.resolve(__dirname,'..','wallace_facebook_reels_extension');
   await page.addStyleTag({path:path.join(base,'collector.css')});
   await page.addScriptTag({path:path.join(base,'views-parser.js')});
   await page.addScriptTag({path:path.join(base,'collector.js')});
   await page.waitForFunction(() => document.querySelectorAll('.wallace-fb-choice').length >= 5);
   await page.waitForFunction(() => document.getElementById('wallace-fb-found').textContent.includes('5 encontrados'));
   const lines=await page.locator('#wallace-fb-ranking li').allTextContents();
   assert(/1,2\s*mi/.test(lines[0]), 'Maior numero deve vir primeiro: '+lines[0]);
   assert(/22\s*mil/.test(lines[1]), '22 mil deveria vir em segundo');
   assert(/16\s*mil/.test(lines[2]), '16 mil deveria vir em terceiro');
   assert(lines[3].includes('625'),'625 deve vir depois dos milhares');
   const firstCount=await page.locator('#wallace-fb-found').innerText();
   assert(firstCount.includes('4 com views'),firstCount);
   await page.locator('#wallace-fb-min').selectOption('10000');
   assert.equal(await page.locator('#wallace-fb-ranking li').count(),3);
   await page.locator('#wallace-fb-limit').selectOption('5');
   await page.locator('#wallace-fb-top').click();
   assert.equal(await page.locator('#wallace-fb-count').innerText(),'3 selecionado(s)');
   await page.locator('#wallace-fb-send').click();
   await page.waitForFunction(()=>window.__wallace_messages.length===1);
   const payload=await page.evaluate(()=>window.__wallace_messages[0]);
   assert.equal(payload.type,'FB_IMPORT_SELECTED');
   assert.equal(payload.reels.length,3);
   assert.deepEqual(payload.reels.map(reel=>reel.views),[1200000,22000,16000]);
   await page.evaluate(()=>window.__wallace_listener({type:'FB_IMPORT_FINISHED',ok:true,imported:3}));
   assert.equal(await page.locator('#wallace-fb-count').innerText(),'0 selecionado(s)');
   await page.locator('.grid').evaluate(node=>{
     const card=document.createElement('a'); card.href='https://www.facebook.com/reel/66666666666';
     card.className='card';card.textContent='2,5 mi';node.appendChild(card);
   });
   await page.waitForFunction(()=>document.getElementById('wallace-fb-found').textContent.includes('6 encontrados'));
   assert(/2,5\s*mi/.test(await page.locator('#wallace-fb-ranking li').first().innerText()));
   await page.getByRole('button',{name:'Minimizar'}).click();
   assert(await page.locator('#wallace-fb-panel').evaluate(el=>el.classList.contains('wallace-fb-minimized')));
   await page.getByRole('button',{name:'Expandir'}).click();
   console.log('PASS RANK: 6 cards, views order, filter 10k, top selection, send, dynamic scroll, minimize');
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
