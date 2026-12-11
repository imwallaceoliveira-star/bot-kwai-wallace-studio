(() => {
  if (window.__wallaceFacebookCollectorV1) return;
  window.__wallaceFacebookCollectorV1 = true;

  const parseViews = globalThis.WallaceFBViews?.fromCard || (() => null);
  const catalog = new Map();        // Metadados somente dos Reels vistos nesta pagina.
  const selected = new Map();       // No maximo 100 itens confirmados pelo usuario.
  const MAX_FOUND = 1500;
  let activePage = location.pathname.split('/').filter(Boolean).slice(0,2).join('/');
  let scanScheduled = false, busy = false, statusTimer = null;
  let order = 'views', minViews = 0, searchText = '', topLimit = 10;

  const canonical = raw => {
    try {
      const url = new URL(raw, location.href);
      if (url.protocol !== 'https:' ||
          !['www.facebook.com','web.facebook.com','m.facebook.com'].includes(url.hostname)) return null;
      let id = url.pathname.match(/\/(?:reel|reels|videos)\/(\d{5,30})(?:\/|$)/i)?.[1];
      if (!id && url.pathname === '/watch/') id = url.searchParams.get('v');
      return /^\d{5,30}$/.test(id || '') ? 'https://www.facebook.com/reel/' + id : null;
    } catch { return null; }
  };
  const clean = text => String(text || '').replace(/\s+/g, ' ').trim();
  const countLabel = count => count === null ? 'Views não exibidas' :
    new Intl.NumberFormat('pt-BR',{notation:'compact',maximumFractionDigits:1}).format(count) + ' views';
  const pageName = () => {
    const heading = [...document.querySelectorAll('h1,h2')].map(node => clean(node.innerText))
      .find(name => name && !/^(reels?|facebook|início|videos?)$/i.test(name) && name.length < 100);
    return heading || location.pathname.split('/').filter(Boolean)[0] || 'Facebook';
  };
  function reelData(url, card) {
    const title = clean(card?.innerText).replace(/^(?:\d+[.,]?\d*)\s*(?:mil|mi|k|m)\b/i, '')
      .replace(/(?:\+ Selecionar|✓ Selecionado)$/i,'').trim().slice(0,230) || ('Facebook Reel ' + url.split('/').pop());
    const img = card?.querySelector('img');
    const coverUrl = img?.currentSrc || img?.src || '';
    return {url, title, coverUrl:/^https:\/\//i.test(coverUrl) ? coverUrl : '',
      views:card ? parseViews(card) : null};
  }
  function showStatus(message, kind = '') {
    const node = document.getElementById('wallace-fb-status');
    if (!node) return;
    node.textContent = message;
    node.dataset.kind = kind;
    clearTimeout(statusTimer);
    statusTimer = setTimeout(() => { if (node.textContent === message) node.textContent = ''; },9000);
  }
  function getRanked() {
    const term = searchText.toLocaleLowerCase();
    const matching = [...catalog.values()].filter(item => {
      if (term && !String(item.title || '').toLocaleLowerCase().includes(term)) return false;
      if (minViews > 0 && (item.views === null || item.views < minViews)) return false;
      return true;
    });
    return matching.sort((a,b) => order === 'views'
      ? ((b.views ?? -1) - (a.views ?? -1) || a.position-b.position)
      : b.position-a.position);
  }
  function buttonState() {
    for(const button of document.querySelectorAll('.wallace-fb-choice')){
      const chosen = selected.has(button.dataset.reel);
      button.classList.toggle('wallace-fb-picked',chosen);
      if (button.dataset.picked !== String(chosen)) {
        button.textContent = chosen ? '✓ Selecionado' : '+ Selecionar';
        button.dataset.picked = String(chosen);
      }
      button.setAttribute('aria-pressed',String(chosen));
    }
    const count = document.getElementById('wallace-fb-count');
    if (count) count.textContent = selected.size + ' selecionado(s)';
    const send = document.getElementById('wallace-fb-send');
    if (send) send.disabled = busy || !selected.size;
  }
  function refreshRank() {
    const found = document.getElementById('wallace-fb-found');
    const readable = [...catalog.values()].filter(item => item.views !== null).length;
    if (found) found.textContent = catalog.size+' encontrados · '+readable+' com views';
    const rank = getRanked(), list = document.getElementById('wallace-fb-ranking');
    const eligible = rank.filter(item => item.views !== null);
    const top = document.getElementById('wallace-fb-top');
    if (top) { top.disabled = busy || !eligible.length || selected.size===100;
      top.textContent = 'Selecionar Top '+topLimit; }
    if (!list) return;
    list.replaceChildren();
    for(const [index,item] of rank.slice(0,8).entries()){
      const line=document.createElement('li');
      const action=document.createElement('button');
      action.type='button';
      action.className='wallace-fb-rank-pick';
      action.title=selected.has(item.url)?'Remover da seleção':'Adicionar à seleção';
      action.textContent=selected.has(item.url)?'✓':'+';
      action.setAttribute('aria-label',(selected.has(item.url)?'Remover':'Adicionar')+' Reel '+(index+1));
      action.addEventListener('click',()=>toggle(item.url));
      const link=document.createElement('a');
      link.href=item.url;
      link.target='_blank';
      link.rel='noopener noreferrer';
      link.title=item.title;
      link.textContent=(index+1)+'. '+(item.title||'Reel').slice(0,38);
      const views=document.createElement('small');
      views.textContent=countLabel(item.views);
      line.append(action,link,views);
      list.append(line);
    }
    const hint=document.getElementById('wallace-fb-ranking-hint');
    if (hint) hint.textContent=rank.length
      ? 'Top '+Math.min(8,rank.length)+' de '+rank.length+' resultados filtrados. Contagens abreviadas são estimadas.'
      : 'Nenhum Reel atende ao filtro. Role a página para encontrar mais.';
  }
  function updateUI() { buttonState(); refreshRank(); }
  function toggle(url, card) {
    if (selected.has(url)) selected.delete(url);
    else if (selected.size >= 100) {
      showStatus('Limite de 100 Reels por envio. Envie esse lote primeiro.','warn');
      return;
    } else {
      const item = catalog.get(url) || (card ? reelData(url,card) : {url,title:'Facebook Reel',coverUrl:'',views:null});
      selected.set(url, {url:item.url,title:item.title,coverUrl:item.coverUrl,views:item.views});
    }
    updateUI();
  }
  function cardFor(anchor) {
    let node=anchor;
    for(let i=0;i<7 && node && node!==document.body;i++,node=node.parentElement){
      if(!(node instanceof HTMLElement)) continue;
      const rect=node.getBoundingClientRect();
      if(rect.width>=85 && rect.width<=680 && rect.height>=115 && rect.height<=1150 &&
         rect.height>=rect.width*.85) return node;
    }
    return null;
  }
  function injectButton(card,url){
    let button=card.querySelector(':scope > .wallace-fb-choice');
    if (!button){
      if(getComputedStyle(card).position === 'static') card.style.position='relative';
      button=document.createElement('button');
      button.type='button';
      button.className='wallace-fb-choice';
      button.setAttribute('aria-label','Selecionar Reel para o Wallace Studio');
      button.addEventListener('click',ev=>{
        ev.preventDefault(); ev.stopPropagation(); ev.stopImmediatePropagation();
        toggle(button.dataset.reel);
      },true);
      card.appendChild(button);
    }
    button.dataset.reel=url;
  }
  function scan(){
    scanScheduled=false;
    const page=location.pathname.split('/').filter(Boolean).slice(0,2).join('/');
    if(page !== activePage){
      activePage=page;
      catalog.clear(); selected.clear();
      showStatus('Página mudou. Ranking reiniciado para não misturar perfis.');
    }
    let changed=false;
    for(const anchor of document.querySelectorAll('a[href]')){
      if(catalog.size>=MAX_FOUND) break;
      if(anchor.closest('#wallace-fb-panel')) continue;
      const url=canonical(anchor.getAttribute('href'));
      if(!url) continue;
      const card=cardFor(anchor);
      if(!card) continue;
      injectButton(card,url);
      const data=reelData(url,card);
      const previous=catalog.get(url);
      if(!previous){
        catalog.set(url,{...data,position:catalog.size});
        changed=true;
      } else {
        const next={...previous,
          title:data.title && !data.title.startsWith('Facebook Reel ') ? data.title : previous.title,
          coverUrl:data.coverUrl || previous.coverUrl,
          views:data.views ?? previous.views
        };
        if(next.views !== previous.views || next.title !== previous.title || next.coverUrl !== previous.coverUrl){
          catalog.set(url,next);changed=true;
        }
      }
      if(selected.has(url)){
        const item=catalog.get(url);
        selected.set(url,{url:item.url,title:item.title,coverUrl:item.coverUrl,views:item.views});
      }
    }
    if(changed) updateUI();
    else buttonState();
  }
  function scheduleScan(){
    if(scanScheduled)return;
    scanScheduled=true;
    setTimeout(scan,350);
  }
  function addLink(){
    const input=window.prompt('Cole o link direto de um Reel do Facebook:');
    if(input===null)return;
    const url=canonical(input);
    if(!url){showStatus('O link precisa identificar um Reel (ex.: /reel/123456789).','warn');return;}
    if(!catalog.has(url) && catalog.size<MAX_FOUND){
      catalog.set(url,{url,title:'Facebook Reel '+url.split('/').pop(),coverUrl:'',views:null,position:catalog.size});
    }
    if(!selected.has(url))toggle(url);
    showStatus('Link adicionado à seleção.');
  }
  function selectTop(){
    const ranked=getRanked().filter(item=>item.views!==null).slice(0,topLimit);
    let added=0;
    for(const item of ranked){
      if(selected.size >= 100)break;
      if(selected.has(item.url))continue;
      selected.set(item.url,{url:item.url,title:item.title,coverUrl:item.coverUrl,views:item.views});
      added++;
    }
    showStatus(added+' dos mais vistos adicionados. Revise antes de enviar.','ok');
    updateUI();
  }
  async function send(){
    if(!selected.size || busy)return;
    busy=true;updateUI();showStatus('Enviando links ao Studio…');
    try {
      const reply=await chrome.runtime.sendMessage({type:'FB_IMPORT_SELECTED',reels:[...selected.values()],pageName:pageName()});
      if(!reply?.ok)throw Error(reply?.error || 'Falha na comunicação.');
      showStatus('Aguardando confirmação do Wallace Studio…');
    } catch(e) {
      busy=false;updateUI();showStatus(e.message||'Erro no envio.','warn');
    }
  }
  const panel=document.createElement('aside');
  panel.id='wallace-fb-panel';
  const heading=document.createElement('div');heading.className='wallace-fb-heading';
  const title=document.createElement('strong');title.textContent='Wallace Studio · Facebook';
  const minimize=document.createElement('button');minimize.type='button';minimize.textContent='Minimizar';
  minimize.addEventListener('click',()=>{
    const hidden=panel.classList.toggle('wallace-fb-minimized');
    minimize.textContent=hidden?'Expandir':'Minimizar';
  });
  heading.append(title,minimize);
  const count=document.createElement('span');count.id='wallace-fb-count';
  const found=document.createElement('span');found.id='wallace-fb-found';
  const filterBox=document.createElement('input');
  filterBox.id='wallace-fb-filter';filterBox.type='search';
  filterBox.placeholder='Filtrar títulos carregados…';
  filterBox.setAttribute('aria-label','Buscar nos Reels encontrados');
  filterBox.addEventListener('input',()=>{searchText=filterBox.value.trim();refreshRank();});
  const tools=document.createElement('div');tools.className='wallace-fb-tools';
  const min=document.createElement('select');min.id='wallace-fb-min';min.title='Visualizações mínimas';
  for(const [value,label] of [['0','Todas as views'],['1000','1 mil+'],['10000','10 mil+'],['50000','50 mil+'],['100000','100 mil+'],['1000000','1 milhão+']]){
    const opt=document.createElement('option');opt.value=value;opt.textContent=label;min.appendChild(opt);
  }
  min.addEventListener('change',()=>{minViews=Number(min.value)||0;refreshRank();});
  const sort=document.createElement('select');sort.id='wallace-fb-sort';sort.title='Ordenar resultados encontrados';
  for(const [value,label] of [['views','Mais visualizados'],['recent','Ordem de carregamento']]){
    const opt=document.createElement('option');opt.value=value;opt.textContent=label;sort.appendChild(opt);
  }
  sort.addEventListener('change',()=>{order=sort.value;refreshRank();});
  const limit=document.createElement('select');limit.id='wallace-fb-limit';limit.title='Quantidade a selecionar';
  for(const n of [5,10,20,50]){
    const opt=document.createElement('option');opt.value=String(n);opt.textContent='Top '+n;limit.appendChild(opt);
  }
  limit.value='10';limit.addEventListener('change',()=>{topLimit=Number(limit.value);refreshRank();});
  tools.append(min,sort,limit);
  const rankingTitle=document.createElement('b');rankingTitle.textContent='Ranking da página carregada';
  const list=document.createElement('ol');list.id='wallace-fb-ranking';
  const rankHint=document.createElement('small');rankHint.id='wallace-fb-ranking-hint';
  const actions=document.createElement('div');actions.className='wallace-fb-actions';
  const top=document.createElement('button');top.type='button';top.id='wallace-fb-top';top.addEventListener('click',selectTop);
  const scroll=document.createElement('button');scroll.type='button';scroll.id='wallace-fb-more';
  scroll.textContent='↓ Carregar mais';
  scroll.title='Rola uma tela; novos Reels visíveis entram no ranking, sem fazer busca automatizada.';
  scroll.addEventListener('click',()=>{
    window.scrollBy({top:Math.max(600,Math.round(window.innerHeight*0.85)),behavior:'smooth'});
    setTimeout(scheduleScan,1300);
    showStatus('Role a página para ampliar a lista. Ranking apenas dos resultados carregados.');
  });
  const add=document.createElement('button');add.type='button';add.textContent='+ Adicionar link';add.addEventListener('click',addLink);
  const clear=document.createElement('button');clear.type='button';clear.textContent='Limpar seleção';
  clear.addEventListener('click',()=>{selected.clear();updateUI();showStatus('Seleção limpa; ranking preservado.')});
  const sendBtn=document.createElement('button');sendBtn.id='wallace-fb-send';sendBtn.type='button';
  sendBtn.textContent='Enviar ao Studio →';sendBtn.addEventListener('click',send);
  actions.append(top,scroll,add,clear,sendBtn);
  const info=document.createElement('small');info.className='wallace-fb-hint';
  info.textContent='Não altera a ordem do Facebook; mostra os melhores entre os Reels carregados nesta página.';
  const status=document.createElement('small');status.id='wallace-fb-status';status.setAttribute('role','status');
  panel.append(heading,count,found,filterBox,tools,rankingTitle,list,rankHint,actions,info,status);
  document.documentElement.appendChild(panel);
  updateUI();
  chrome.runtime.onMessage.addListener(message=>{
    if(message?.type!=='FB_IMPORT_FINISHED')return;
    busy=false;
    if(message.ok){
      const n=Number(message.imported||0);
      selected.clear();
      showStatus(n+' Reel(s) recebidos no Explorar!','ok');
    }else showStatus(message.error || 'Falha ao importar no Studio.','warn');
    updateUI();
  });
  new MutationObserver(scheduleScan).observe(document.body || document.documentElement,
    {subtree:true,childList:true});
  scan();
})();