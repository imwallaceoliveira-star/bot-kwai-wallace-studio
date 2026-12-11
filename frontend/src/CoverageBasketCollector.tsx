import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {ArrowRight,AlertTriangle,CalendarDays,CheckCircle2,Search,RefreshCw,Sparkles,X} from 'lucide-react';
import {topicSearchQueries} from './profile-topic-radar';
import {getProfileSearchTerm,saveProfileSearchTerms} from './radar-profile-memory';
import {pendingForDay,recordRadarPending} from './radar-pending-queue';
import {afterDays,BASKET_STORAGE_KEY,buildAutomatic,readGenerated,storeGenerated} from './auto-lot-generator';
import type {GeneratedEntry} from './auto-lot-generator';
import BatchEditOptions,{DEFAULT_BATCH_EDIT_OPTIONS,type BatchEditOptionsValue} from './BatchEditOptions';
import './coverage-basket-collector.css';

type Profile={id:string;name:string;handle:string;niche?:string|null};
type Row=Profile&{query:string};
export type CoverageSearchRequest={profile:string;handle:string;name:string;query:string};
type Props={
 open:boolean;profiles:Profile[];lastScheduledDay:string;manualExploreOnly?:boolean;onClose:()=>void;
 onGoToExplore:(rows:CoverageSearchRequest[])=>void;onGenerated:(lotId:string,mode?:'library'|'mlabs'|'now'|'review',editOptions?:BatchEditOptionsValue)=>void;
};
const RADAR_COUNT_KEY='wallace-radar-reels-per-profile-v1';
function savedPerProfile():5|10{
 try{return localStorage.getItem(RADAR_COUNT_KEY)==='10'?10:5}catch{return 5}
}
function followingDay(value:string){
 const [y,m,d]=value.split('-').map(Number);
 const next=new Date(y,m-1,d+1,12);
 return [next.getFullYear(),String(next.getMonth()+1).padStart(2,'0'),String(next.getDate()).padStart(2,'0')].join('-');
}
const readable=(value:string)=>value.split('-').reverse().join('/');
function excludedIds():Set<string>{
 const ids=new Set<string>();
 try{
  const entries=JSON.parse(localStorage.getItem(BASKET_STORAGE_KEY)||'[]') as Array<{videos?:Array<{id?:string}>}>;
  if(Array.isArray(entries))for(const b of entries)for(const v of b.videos||[])if(v?.id)ids.add(v.id);
 }catch{}
 for(const entry of readGenerated())for(const basket of entry.baskets)for(const video of basket.videos)ids.add(video.id);
 return ids;
}
export default function CoverageBasketCollector({open,profiles,lastScheduledDay,manualExploreOnly=false,onClose,onGoToExplore,onGenerated}:Props){
 const [rows,setRows]=useState<Row[]>([]);
 const [running,setRunning]=useState(false);
 const [progress,setProgress]=useState('');
 const [currentIndex,setCurrentIndex]=useState(0);
 const [error,setError]=useState('');
 const [draft,setDraft]=useState<GeneratedEntry|null>(null);
 const [recoverable,setRecoverable]=useState<GeneratedEntry|null>(null);
 const [perProfile,setPerProfile]=useState<5|10>(savedPerProfile);
 const [editOptions,setEditOptions]=useState<BatchEditOptionsValue>(DEFAULT_BATCH_EDIT_OPTIONS);
 const cancel=useRef<AbortController|null>(null);
 const targetDay=followingDay(lastScheduledDay);
 const profileKeys=profiles.map(profile=>profile.id).join('|');
 useEffect(()=>{
  if(!open)return;
  const selected=profiles;
  setRows(selected.map(profile=>({...profile,
   query:getProfileSearchTerm(profile,topicSearchQueries(profile)[0]),
  })));
  const selectedIds=new Set(selected.map(profile=>profile.id));
  const pendingIds=new Set(pendingForDay(targetDay,selectedIds).map(item=>item.lotId));
  const incomplete=readGenerated().filter(entry=>{
   const savedTarget=entry.perProfile===5?5:10;
   return entry.lot.title.includes(readable(followingDay(lastScheduledDay)))&&
    entry.baskets.length>0&&entry.lot.videos<selected.length*savedTarget;
  });
  const prior=readGenerated().find(entry=>entry.baskets.length>0&&
   entry.baskets.every(b=>selectedIds.has(b.profile)&&b.videos.length<=10)&&
   (incomplete.some(saved=>saved.lot.id===entry.lot.id)||pendingIds.has(entry.lot.id)))||null;
  setRecoverable(manualExploreOnly?null:incomplete.find(entry=>entry.lot.id!==prior?.lot.id)||null);
  setDraft(manualExploreOnly?null:prior||null);
  setCurrentIndex(0);setError('');setEditOptions(DEFAULT_BATCH_EDIT_OPTIONS);
  setProgress(manualExploreOnly?'Revise as palavras-chave e envie as buscas ao Explorar.':prior?'Lote anterior encontrado. Os vídeos salvos serão mantidos.':'');
 },[open,lastScheduledDay,profileKeys,manualExploreOnly]);
 const stop=()=>{cancel.current?.abort();if(!running)onClose()};
 const foundById=(id:string)=>Math.min(draft?.baskets.find(b=>b.profile===id)?.videos.length||0,perProfile);
 const total=rows.length*perProfile;
 const found=rows.reduce((sum,row)=>sum+foundById(row.id),0);
 const missing=Math.max(0,total-found);
 const complete=draft!==null&&missing===0;
 const readyBasketCount=draft?.baskets.filter(b=>b.videos.length>=perProfile).length||0;
 const clips=draft?.baskets.reduce((sum,b)=>sum+b.videos.filter(v=>typeof v.clipStart==='number').length,0)||0;
 const canSearch=rows.length>0&&!running&&rows.every(row=>row.query.trim().length>=4&&row.query.length<=100);
 const search=async()=>{
  if(!canSearch)return;
  const ctl=new AbortController();cancel.current=ctl;
  setRunning(true);setError('');setCurrentIndex(0);
  const retained=draft;
   const previousVideoCount=retained?.lot.videos||0;
  setProgress(retained?'Continuando com os vídeos já encontrados...':'Consultando o Calendário...');
  try{
   if(targetDay<afterDays(1)||targetDay>afterDays(90))throw Error('Selecione uma data dentro dos próximos 90 dias.');
   const keywords=Object.fromEntries(rows.map(row=>[row.id,row.query.trim()]));
   saveProfileSearchTerms(rows,keywords);
   const capabilities=await fetch('/api/onlypult-flow/capabilities',{credentials:'same-origin',signal:ctl.signal})
    .then(async response=>response.ok?response.json() as Promise<{clip_segments?:boolean}>:null)
    .catch(()=>null);
   if(ctl.signal.aborted)return;
   const nextSearchRound=retained?Math.max(1,retained.searchRound??1)+1:0;
   const build=(seeds:GeneratedEntry|null,retry:boolean,searchRound:number)=>buildAutomatic({
    mode:'noSelectedDay',selectedDay:targetDay,until:targetDay,
    maxProfiles:rows.length,perProfile,
    profiles:rows.map(row=>({id:row.id,handle:row.handle,name:row.name,archived:false})),
    selectedProfileIds:rows.map(row=>row.id),
    preferredKeywords:Object.fromEntries(rows.map(row=>[row.id,row.query.trim()])),
    acceptManualTopics:true,
    allowClipSegments:editOptions.cutSegments&&capabilities?.clip_segments===true,
    seedBaskets:seeds?.baskets,retryMissing:retry,searchRound,
    existingIds:excludedIds(),excludeProfiles:new Set(),
    signal:ctl.signal,
    onUpdate:(done,totalProfiles,_found,handle)=>{
     setCurrentIndex(Math.max(0,Math.min(done,totalProfiles)));
     setProgress(done+'/'+totalProfiles+' contas verificadas · '+handle);
    },
   });
   let result=await build(retained,!!retained,nextSearchRound);
   if(ctl.signal.aborted)return;
   if(retained)result.lot.id=retained.lot.id;
   storeGenerated(result);
   recordRadarPending(rows,targetDay,keywords,result);
   setDraft(result);
   // A single button performs an automatic second pass with alternative queries.
   if(!retained&&result.lot.videos<total&&!ctl.signal.aborted){
    setProgress('Tentando outras palavras-chave para completar o lote...');
    const second=await build(result,true,1);
    if(ctl.signal.aborted)return;
    second.lot.id=result.lot.id;
    storeGenerated(second);
    recordRadarPending(rows,targetDay,keywords,second);
    setDraft(second);
    result=second;
   }
   setCurrentIndex(rows.length);
   setProgress(result.lot.videos===total?
    'Referências completas. Revise os vídeos na Biblioteca antes de produzir.':
    result.lot.videos===previousVideoCount?
     'Esta rodada não encontrou novos vídeos compatíveis. O lote foi preservado; você pode ajustar as palavras-chave e tentar outra rodada.':
     'Busca finalizada. Os novos vídeos foram salvos junto com os anteriores; você pode continuar completando depois.');
  }catch(e){
   if(!ctl.signal.aborted){
    const reason=e instanceof Error?e.message:'Nao foi possivel pesquisar no Kwai.';
    if(reason.includes('Nenhum video validado')){
     try{recordRadarPending(rows,targetDay,Object.fromEntries(rows.map(row=>[row.id,row.query])),
      {lot:{id:'pendentes',title:'Pendentes',asset:'',profiles:0,videos:0,description:''},baskets:[]})}catch{}
    }
    setError(reason);
   }
  }
  finally{cancel.current=null;setRunning(false)}
 };
 if(!open)return null;
 return createPortal(<div className="coverage-basket-backdrop" role="presentation"
  onMouseDown={e=>{if(e.target===e.currentTarget&&!running)stop()}}>
  <section className="coverage-basket-modal coverage-radar" role="dialog" aria-modal="true" aria-labelledby="coverage-basket-title">
   <header className="coverage-basket-head">
    <div><span>{manualExploreOnly?'WALLACE STUDIO · EXPLORAR':'WALLACE STUDIO · RADAR EM LOTE'}</span>
     <h2 id="coverage-basket-title">{manualExploreOnly?'Preparar buscas para '+rows.length+' perfis':'Preparar '+rows.length+' perfis'}</h2>
     <p>{manualExploreOnly?'Confira ou edite a palavra-chave de cada perfil. O Explorar abre uma busca separada para cada um; você escolhe os vídeos e guarda na cesta.':`O Studio pesquisa até 5 palavras-chave por rodada, seleciona vídeos do nicho e ${editOptions.cutSegments?'prepara cortes de até 55 segundos quando necessário.':'mantém a duração original dos vídeos.'}`}</p></div>
    <button type="button" aria-label="Fechar buscas" disabled={running} onClick={stop}><X size={18}/></button>
   </header>
   {!manualExploreOnly&&<div className="coverage-basket-dates">
    <CalendarDays size={17}/><div><strong>Último Reel em {readable(lastScheduledDay)}</strong>
    <span>Preencher a partir de {readable(targetDay)} · Meta: {total} Reels</span></div>
   </div>}
   {!manualExploreOnly&&<div className="coverage-radar-target" role="group" aria-label="Quantidade de Reels por perfil">
    <div><strong>Reels por perfil</strong><small>Escolha quantos vídeos buscar para cada conta.</small></div>
    <div className="coverage-radar-target-options">
     {([5,10] as const).map(count=><button key={count} type="button" aria-pressed={perProfile===count}
      className={perProfile===count?'is-selected':''} onClick={()=>{
       setPerProfile(count);
       try{localStorage.setItem(RADAR_COUNT_KEY,String(count))}catch{}
      }}>{count} Reels</button>)}
    </div>
   </div>}
   {!manualExploreOnly&&<BatchEditOptions value={editOptions} onChange={setEditOptions} disabled={running} compact/>}
   {!manualExploreOnly&&!draft&&recoverable&&<div className="coverage-radar-status partial" role="status">
    <AlertTriangle size={22}/><div>
     <strong>Lote anterior: {recoverable.lot.videos} Reels salvos</strong>
     <small>A selecao de perfis mudou, mas o lote anterior continua disponivel.
      {recoverable.baskets.filter(b=>b.videos.length>=(recoverable.perProfile||10)).length} contas atingiram a meta de {recoverable.perProfile||10} Reels.</small>
     <button type="button" className="coverage-radar-library"
      onClick={()=>onGenerated(recoverable.lot.id,'mlabs',editOptions)}>Preparar contas completas para mLabs</button>
      {recoverable.baskets.some(b=>b.videos.length>=(recoverable.perProfile||10))&&<button type="button" className="coverage-radar-library coverage-radar-now-action"
      onClick={()=>onGenerated(recoverable.lot.id,'now',editOptions)}>Preparar até 5 agora por perfil</button>}
      {recoverable.baskets.some(b=>b.videos.length>=(recoverable.perProfile||10))&&<button type="button" className="coverage-radar-library coverage-radar-review-action"
      onClick={()=>onGenerated(recoverable.lot.id,'review',editOptions)}>Preparar para revisão antes de agendar</button>}
    </div>
   </div>}
   {!manualExploreOnly&&draft&&<div className={'coverage-radar-status '+(complete?'complete':'partial')}>
    {complete?<CheckCircle2 size={23}/>:<AlertTriangle size={23}/>}
    <div><strong>{found} de {total} vídeos selecionados</strong>
     <small>{complete?'Todos os perfis preenchidos. Revisão obrigatória antes de produzir.':
        'Faltam '+missing+' Reels em '+rows.filter(row=>foundById(row.id)<perProfile).length+' perfis. Os '+found+' encontrados estão preservados.'}
       {clips>0?' '+clips+' cortes aguardam download e render.':''}</small></div>
   </div>}
   {!manualExploreOnly&&<div className="coverage-radar-guide">
    <strong>{draft&&!complete?'Completar os perfis pendentes':'Palavras-chave por perfil'}</strong>
    <small>{draft&&!complete?'Edite as palavras-chave dos perfis incompletos ou tente novas buscas. O lote atual será atualizado.':
      'Confira os temas abaixo. O Studio vai fazer a busca e salvar o resultado na Biblioteca.'}</small>
   </div>}
   <div className="coverage-basket-body coverage-radar-list">
    {rows.map((row,i)=>{
     const count=foundById(row.id);
      return <div className={'coverage-keyword-row coverage-radar-row'+(draft?(count>=perProfile?' is-complete':' is-missing'):'')} key={row.id}>
      <span className="coverage-basket-num">{String(i+1).padStart(2,'0')}</span>
      <span className="coverage-keyword-name"><strong>{row.handle}</strong>
       <small>{manualExploreOnly?row.name:draft?(count>=perProfile?'Pronto para revisão':'Faltam '+(perProfile-count)+' vídeos'):row.name}</small></span>
      <span className="coverage-keyword-input"><Search size={15}/>
       <input type="text" maxLength={100} aria-label={'Palavra-chave para '+row.handle}
        disabled={running} value={row.query}
        onChange={e=>setRows(value=>value.map(p=>p.id===row.id?{...p,query:e.target.value}:p))}
        placeholder="Novela, personagem ou assunto"/></span>
       {draft&&count>=perProfile&&<span className="coverage-radar-kept"><CheckCircle2 size={14}/> {perProfile}/{perProfile} salvos</span>}
       {draft&&count<perProfile&&<strong className="coverage-radar-count">{count}/{perProfile}</strong>}
     </div>;
    })}
   </div>
   {draft&&!manualExploreOnly&&<div className="coverage-radar-manual-note" role="status"><Search size={16}/><span><strong>Quer escolher os vídeos manualmente?</strong> Abra uma busca por perfil no Explorar. Os vídeos deste lote continuam salvos na Biblioteca; nada será apagado.</span></div>}
   {running&&<div className="coverage-radar-running" role="status">
    <span className="coverage-basket-spinner"/>
    <span>{progress}</span><div className="coverage-radar-meter"><i style={{width:(rows.length?100*currentIndex/rows.length:0)+'%'}}/></div>
   </div>}
   {!running&&progress&&<div className="coverage-basket-progress" role="status">{progress}</div>}
   {error&&<div className="coverage-basket-error" role="alert">{error}</div>}
   <footer className="coverage-basket-footer coverage-radar-footer">
    <span>{manualExploreOnly?'Este passo só abre as buscas no Explorar; não cria lote de produção nem consulta datas.':'A publicação só começa após a confirmação na tela de produção mLabs.'}</span>
    <div>
     {running?<button type="button" onClick={()=>cancel.current?.abort()}>Cancelar busca</button>:
      <button type="button" onClick={stop}>Fechar</button>}
     {manualExploreOnly&&!running&&<button type="button" className="coverage-basket-primary" disabled={!canSearch}
      onClick={()=>onGoToExplore(rows.map(r=>({profile:r.id,name:r.name,handle:r.handle,query:r.query.trim()})))}><Search size={14}/>Enviar buscas ao Explorar</button>}
     {!manualExploreOnly&&<>
     {!running&&draft&&<button type="button" className="coverage-radar-library"
       onClick={()=>onGenerated(draft.lot.id,undefined,editOptions)}>Ver na Biblioteca <ArrowRight size={14}/></button>}
      {draft&&readyBasketCount>0&&
      <button type="button" className="coverage-basket-primary"
       onClick={()=>{cancel.current?.abort();onGenerated(draft.lot.id,'mlabs',editOptions)}}>
       <ArrowRight size={14}/>
       {running?'Parar busca e preparar ':'Preparar '}
        {readyBasketCount} contas para mLabs
      </button>}
      {draft&&readyBasketCount>0&&
      <button type="button" className="coverage-basket-primary coverage-radar-now-action"
       onClick={()=>{cancel.current?.abort();onGenerated(draft.lot.id,'now',editOptions)}}>
       <ArrowRight size={14}/>
       {running?'Parar busca e preparar ':'Preparar '}
        {readyBasketCount} contas · até 5 agora por perfil
      </button>}
      {draft&&readyBasketCount>0&&
      <button type="button" className="coverage-basket-primary coverage-radar-review-action"
       onClick={()=>{cancel.current?.abort();onGenerated(draft.lot.id,'review',editOptions)}}>
       <CheckCircle2 size={15}/> Preparar e revisar antes de agendar
      </button>}
     {!running&&!complete&&<button type="button" className="coverage-basket-primary" disabled={!canSearch}
       onClick={()=>void search()}>{draft?<RefreshCw size={15}/>:<Sparkles size={15}/>}
       {draft?'Completar '+missing+' Reels':'Buscar e montar lote'}</button>}
     {!running&&<button type="button" className="coverage-radar-manual" onClick={()=>onGoToExplore(rows.map(r=>({
      profile:r.id,name:r.name,handle:r.handle,query:r.query.trim()
     })))} disabled={!canSearch}><Search size={14}/>{draft?'Escolher vídeos manualmente no Explorar':'Busca manual no Explorar'}</button>}
     </>}
    </div>
   </footer>
  </section>
 </div>,document.body);
}
