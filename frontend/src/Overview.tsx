import {useEffect,useMemo,useState} from 'react';
import {ArrowRight,CalendarDays,CheckCircle2,CircleAlert,Clapperboard,Clock3,Compass,Download,Send,Sparkles,UsersRound} from 'lucide-react';
import {getOverviewSummary,type OverviewCalendarState,type OverviewEditorState,type OverviewMlabsBatch,type OverviewMlabsState,type OverviewPerformanceState,type OverviewProductionFlow} from './api/client';
import {deriveCalendarScheduleDays,getCalendarScheduleSource,isCalendarDateVerified} from './api/calendarCoverage';
import MultiProfileBatch from './MultiProfileBatch';
import ExpiringCard, {type ExpiringCardProfile,type MissingTab} from './ExpiringCard';
import CoverageBasketCollector from './CoverageBasketCollector';
import {progressValue,type ProcessMonitorState} from './ProcessMonitor';
import {isProductionActive,PRODUCTION_ACTIVE_EVENT,readProductionOverrides,type ProductionOverrides} from './productionProfiles';
import {getMlabsAccessIssue} from './api/mlabsAccess';
import './overview.css';

type StudioJob={id:string;title:string;state:string;done:number;total:number;info:string};
type StudioState={
 total:number;
 videos:{id:string}[];
 jobs:StudioJob[];
 context:{query:string;mode:string;network?:string}|null;
 status:string;
 download_queue?:{id:string;count:number}[];
};
type ActivityRow={id:string;kind:'download'|'render'|'mlabs';title:string;detail:string;status:string;progress?:number;view:string;priority?:number;profileId?:string;channel?:'instagram'|'facebook_page'};

const compact=(value:number)=>new Intl.NumberFormat('pt-BR',{notation:'compact',maximumFractionDigits:1}).format(value);
const normHandle=(value:string)=>'@'+String(value||'').replace(/^@/,'').trim().toLocaleLowerCase();
const dateKey=(date:Date)=>date.getFullYear()+'-'+String(date.getMonth()+1).padStart(2,'0')+'-'+String(date.getDate()).padStart(2,'0');
const plusDays=(date:Date,n:number)=>{const next=new Date(date);next.setDate(date.getDate()+n);return next};
const confirmed=(status:string)=>{const value=String(status||'').toLocaleLowerCase();return value.includes('agendado na mlabs')||value.includes('conferido por você')};
const needsReview=(status:string)=>String(status||'').toLocaleLowerCase().includes('conferir resultado');
const isDownloadActive=(status:string)=>status==='Na fila'||status==='Baixando';
const greeting=()=>{const hour=new Date().getHours();return hour<12?'Bom dia':hour<18?'Boa tarde':'Boa noite'};

function confirmedByDay(calendar:OverviewCalendarState|null){
 const days=new Map<string,Set<string>>();
 const add=(day:string,handle:string)=>{
  if(!/^\d{4}-\d{2}-\d{2}$/.test(day))return;
  const normalized=normHandle(handle);
  if(normalized==='@')return;
  if(!days.has(day))days.set(day,new Set());
  days.get(day)!.add(normalized);
 };
 for(const row of Array.isArray(calendar?.confirmed_days)?calendar.confirmed_days:[])add(String(row.day||''),row.handle);
 if(Array.isArray(calendar?.confirmed_days))return days;
 for(const row of Array.isArray(calendar?.external_schedule)?calendar.external_schedule:[]){
  if(Number(row.count)>0)add(String(row.day||''),row.handle);
 }
 for(const batch of Array.isArray(calendar?.batches)?calendar.batches:[]){
  if(batch.publish_mode!=='scheduled'||!batch.publish_at)continue;
  let slots:unknown;
  try{slots=JSON.parse(batch.publish_at)}catch{continue}
  if(!Array.isArray(slots))continue;
  slots.forEach((slot,index)=>{
   const status=Array.isArray(batch.items)?batch.items[index]?.status:'';
   if(typeof slot==='string'&&confirmed(status||''))add(slot.slice(0,10),batch.handle);
  });
 }
 return days;
}

function reservedByDay(calendar:OverviewCalendarState|null){
 const days=new Map<string,Set<string>>();
 for(const row of Array.isArray(calendar?.reserved_days)?calendar.reserved_days:[]){
  if(!/^\d{4}-\d{2}-\d{2}$/.test(String(row.day||'')))continue;
  const handle=normHandle(row.handle);
  if(handle==='@')continue;
  if(!days.has(row.day))days.set(row.day,new Set());
  days.get(row.day)!.add(handle);
 }
 return days;
}

function Status({value}:{value:string}){
 const normalized=String(value||'').toLocaleLowerCase();
 const tone=needsReview(value)?'review':/falhou|pausado|cancelado|reconex|expirad/.test(normalized)?'failed':/andamento|baixando|renderizando|enviando/.test(normalized)?'running':/fila|aguardando/.test(normalized)?'queued':confirmed(value)?'done':'neutral';
 return <span className={'overview-badge '+tone}><i/>{value}</span>;
}

function Kpi({label,value,hint,subHint,tone,onClick}:{label:string;value:string|number;hint:string;subHint?:string;tone:string;onClick:()=>void}){
 return <button type="button" className={'overview-kpi '+tone} onClick={onClick}>
  <span className="overview-kpi-label"><i/>{label}</span>
  <strong>{value}</strong>
  <small>{hint}</small>
  {subHint&&<small>{subHint}</small>}
 </button>;
}

export default function Overview({studio,monitor,onNavigate,onProfileAction,isVisible=true}:{studio:StudioState|null;monitor:ProcessMonitorState;onNavigate:(view:string)=>void;onProfileAction:(action:'search'|'recycle'|'calendar',profile:{id:string;handle:string;name:string})=>void;isVisible?:boolean}){
 const [editor,setEditor]=useState<OverviewEditorState|null>(null);
 const [mlabs,setMlabs]=useState<OverviewMlabsState|null>(null);
 const [calendar,setCalendar]=useState<OverviewCalendarState|null>(null);
 const [performance,setPerformance]=useState<OverviewPerformanceState|null>(null);
  const [productionFlows,setProductionFlows]=useState<OverviewProductionFlow[]>([]);
 const [expiringTab,setExpiringTab]=useState<MissingTab>('unconfirmed');
 const [batchSeed,setBatchSeed]=useState<string[]>([]);
 const [batchDate,setBatchDate]=useState<string|null>(null);
 const [batchOpen,setBatchOpen]=useState(false);
 const [collectorOpen,setCollectorOpen]=useState(false);
 const [collectorIds,setCollectorIds]=useState<string[]>([]);
 const [collectorManualExploreOnly,setCollectorManualExploreOnly]=useState(false);
 const [collectorDate,setCollectorDate]=useState<string>(dateKey(plusDays(new Date(),1)));
 const [productionOverrides,setProductionOverrides]=useState<ProductionOverrides>(readProductionOverrides);

 useEffect(()=>{
  const refresh=()=>setProductionOverrides(readProductionOverrides());
  const custom=(event:Event)=>{
   const detail=(event as CustomEvent<ProductionOverrides>).detail;
   setProductionOverrides(detail&&typeof detail==='object'?detail:readProductionOverrides());
  };
  window.addEventListener('storage',refresh);
  window.addEventListener(PRODUCTION_ACTIVE_EVENT,custom);
  return()=>{window.removeEventListener('storage',refresh);window.removeEventListener(PRODUCTION_ACTIVE_EVENT,custom)};
 },[]);

 useEffect(()=>{
  if(!isVisible)return;
  let live=true;let timer:ReturnType<typeof setTimeout>;const controller=new AbortController();
  const poll=async()=>{
   const next=await getOverviewSummary(controller.signal);
   if(!live)return;
   if(next){
    // The overview endpoint already carries the backend's persistent calendar
    // occupancy. Only consult the legacy source when an older server omitted
    // those canonical day arrays; otherwise a cached calendar response could
    // overwrite newer dates from the summary.
    if(next.calendar&&(!Array.isArray(next.calendar.confirmed_days)||!Array.isArray(next.calendar.reserved_days))){
     const source=await getCalendarScheduleSource(controller.signal);
     if(!live)return;
     if(source)next.calendar={...next.calendar,...deriveCalendarScheduleDays(source)};
    }
     setEditor(next.editor);setMlabs(next.mlabs);setCalendar(next.calendar);setPerformance(next.performance);
     setProductionFlows(Array.isArray(next.production_flows)?next.production_flows:[]);
   }
   timer=setTimeout(poll,10000);
  };
  void poll();
  return()=>{live=false;clearTimeout(timer);controller.abort()};
 },[isVisible]);

 const today=new Date();today.setHours(12,0,0,0);
 const todayKey=dateKey(today),tomorrowKey=dateKey(plusDays(today,1));
 const calendarAvailable=!!calendar&&Array.isArray(calendar.profiles)&&Array.isArray(calendar.confirmed_days)&&Array.isArray(calendar.reserved_days)&&!!calendar.schedule_sync;
 const profiles=calendarAvailable?calendar.profiles||[]:[];
 const confirmedDays=useMemo(()=>confirmedByDay(calendar),[calendar]);
 const reservedDays=useMemo(()=>reservedByDay(calendar),[calendar]);
 const followers=useMemo(()=>{
  const result=new Map<string,number>();
  for(const profile of Array.isArray(performance?.profiles)?performance.profiles:[]){
   if(profile.latest?.status==='ok'&&typeof profile.latest.followers==='number')result.set(normHandle(profile.handle),profile.latest.followers);
  }
  return result;
 },[performance]);
 const todayHandles=confirmedDays.get(todayKey)||new Set<string>();
 const tomorrowHandles=confirmedDays.get(tomorrowKey)||new Set<string>();
 const tomorrowReservedHandles=reservedDays.get(tomorrowKey)||new Set<string>();
 const productionProfiles=profiles.filter(profile=>isProductionActive(profile,productionOverrides));
 const blockedAccessProfiles=productionProfiles.filter(profile=>getMlabsAccessIssue(profile,mlabs?.access_status).blocked);
 const expiring=productionProfiles.filter(profile=>!getMlabsAccessIssue(profile,mlabs?.access_status).blocked).map(profile=>({
  id:profile.id,name:profile.name||profile.handle,handle:normHandle(profile.handle),
  followers:followers.get(normHandle(profile.handle))??null,expires_on:profile.expires_on,
 })).filter(profile=>profile.handle!=='@');
 const byAudience=(a:ExpiringCardProfile,b:ExpiringCardProfile)=>(b.followers??-1)-(a.followers??-1)||a.handle.localeCompare(b.handle);
 const freshTomorrowHandles=new Set(Object.entries(calendar?.schedule_sync||{}).filter(([,meta])=>isCalendarDateVerified(meta,tomorrowKey)).map(([handle])=>normHandle(handle)));
 const freshTomorrowProfiles=expiring.filter(profile=>freshTomorrowHandles.has(profile.handle));
 const missingTomorrowProfiles=freshTomorrowProfiles.filter(profile=>!tomorrowReservedHandles.has(profile.handle)).sort(byAudience);
 const endsToday=expiring.filter(profile=>todayHandles.has(profile.handle)&&!tomorrowHandles.has(profile.handle)).sort(byAudience);
 const missingTomorrow=calendarAvailable&&freshTomorrowProfiles.length?missingTomorrowProfiles.length:null;
 const coveragePct=freshTomorrowProfiles.length?Math.round((freshTomorrowProfiles.length-missingTomorrowProfiles.length)/freshTomorrowProfiles.length*100):null;
 const coverage=calendarAvailable?Array.from({length:7},(_,index)=>{
  const date=plusDays(today,index);
  const handles=confirmedDays.get(dateKey(date))||new Set<string>();
  return {key:dateKey(date),label:date.toLocaleDateString('pt-BR',{weekday:'short'}).replace('.',''),day:String(date.getDate()).padStart(2,'0'),count:expiring.filter(profile=>handles.has(profile.handle)).length};
 }):[];
 const nextThreeDays=coverage.slice(1,4);
 const uncoveredNextThree=calendarAvailable?nextThreeDays.reduce((total,day)=>total+Math.max(0,expiring.length-day.count),0):null;
 const coverageDeclining=calendarAvailable&&nextThreeDays.length===3&&nextThreeDays[0].count>0&&nextThreeDays.slice(1).filter(day=>day.count<nextThreeDays[0].count*0.5).length>=2;

 const jobs=Array.isArray(studio?.jobs)?studio.jobs:[];
 const renders=Array.isArray(editor?.render_queue)?editor.render_queue:[];
 const editorProfiles=Array.isArray(editor?.profiles)?editor.profiles:[];
 const batchProfiles=editorProfiles.filter(profile=>!profile.archived&&typeof profile.id==='string'&&typeof profile.handle==='string'&&!getMlabsAccessIssue(profile,mlabs?.access_status).blocked).map(profile=>({id:profile.id!,name:profile.name||profile.handle!,handle:profile.handle!}));
 const missingProfileIds=missingTomorrowProfiles.map(profile=>profile.id).filter(id=>batchProfiles.some(profile=>profile.id===id&&isProductionActive(profile,productionOverrides))).slice(0,10);
 const coverageDeclineDay=coverageDeclining?nextThreeDays.slice(1).find(day=>day.count<nextThreeDays[0].count*0.5):undefined;
 const coverageDeclineIds=coverageDeclineDay?expiring.filter(profile=>!(confirmedDays.get(coverageDeclineDay.key)||new Set<string>()).has(profile.handle)).map(profile=>profile.id).filter(id=>batchProfiles.some(profile=>profile.id===id&&isProductionActive(profile,productionOverrides))):[];
 const batches=Array.isArray(mlabs?.batches)?mlabs.batches:[];
 const runningIds=new Set(Array.isArray(mlabs?.running_batches)?mlabs.running_batches:[]);
 const reviewCount=batches.reduce((n,batch)=>n+(Array.isArray(batch.items)?batch.items.filter(item=>needsReview(item.status)).length:0),0);
 const failedDownloads=jobs.filter(job=>job.state==='Falhou').length;
 const pending=reviewCount+failedDownloads;
 const exported=editorProfiles.reduce((n,profile)=>n+(Number(profile.count)||0),0);
 const completedDownloads=jobs.filter(job=>job.state==='Concluído'||job.state==='Já baixado').length;
 const queuedDownloads=(studio?.download_queue?.length||0)+jobs.filter(job=>job.state==='Na fila').length;
 const accepted=batches.reduce((n,batch)=>n+(Array.isArray(batch.items)?batch.items.filter(item=>confirmed(item.status)).length:0),0);

 const action=failedDownloads?{
  title:failedDownloads+' download'+(failedDownloads===1?' falhou':'s falharam'),
  detail:'Confira a falha e tente novamente a partir da fila de downloads.',button:'Abrir downloads',view:'downloads'
 }:calendarAvailable&&freshTomorrowProfiles.length===0?{
  title:'Escolha perfis para buscar no Explorar',
  detail:'Selecione os perfis, ajuste uma palavra-chave para cada um e abra as buscas sem consultar datas.',button:'Selecionar perfis',view:'unverified'
 }:missingTomorrow!==null&&missingTomorrow>0?{
  title:missingTomorrow+' de '+expiring.length+' perfis sem Reel confirmado amanhã',
  detail:'Veja a agenda real e escolha quais perfis precisam de novos vídeos.',button:'Abrir agenda',view:'calendar'
 }:reviewCount?{
  title:reviewCount+' Reel'+(reviewCount===1?' precisa':'s precisam')+' de conferência',
  detail:'Confirme o resultado na mLabs antes de reenviar qualquer Reel.',button:'Revisar mLabs',view:'mlabs'
 }:!calendarAvailable?{
  title:'Escolha perfis para buscar no Explorar',
  detail:'Selecione os perfis, ajuste uma palavra-chave para cada um e abra as buscas sem consultar datas.',button:'Selecionar perfis',view:'unverified'
 }:{
  title:'Pronto para o próximo lote',
  detail:'A agenda conhecida está coberta. Encontre novos vídeos para os seus perfis.',button:'Explorar vídeos',view:'explore'
 };
 const heroAction=coverageDeclining?{
  ...action,
  title:'Atenção: Cobertura caindo nos próximos dias',
  detail:'Prepare novos vídeos para os perfis descobertos e evite que a agenda fique sem Reels.',
  button:'Preparar lote',
 }:action;

 const queueRows:ActivityRow[]=[
  ...jobs.filter(job=>isDownloadActive(job.state)||job.state==='Falhou'||job.state==='Cancelado').map(job=>({
   id:'download:'+job.id,kind:'download' as const,title:job.title||'Download',detail:'Download · '+(job.info||job.state),status:job.state,
   progress:job.total>0?Math.round(job.done/job.total*100):undefined,view:'downloads',
   priority:job.state==='Falhou'||job.state==='Cancelado'?0:isDownloadActive(job.state)?1:3,
  })),
  ...(studio?.download_queue||[]).map((item,index)=>({id:'download-queue:'+(item.id||index),kind:'download' as const,title:'Próximo lote de downloads',detail:(item.count||0)+' vídeo(s) aguardando a fila atual.',status:'Aguardando',view:'downloads',priority:2})),
  ...(monitor.activity?.render_queue||[]).filter(render=>['Renderizando','Na fila','Pausado','Concluído com falhas','Cancelado'].includes(render.status)).map(render=>({
   id:'render:'+render.id,kind:'render' as const,title:render.handle||'Renderização',
   detail:'Editor · '+(typeof render.completed==='number'?render.completed+' de '+render.count+' concluídos':render.count+' Reels')+(render.current?.name?' · '+render.current.name:''),
   status:render.status,progress:progressValue(render)??undefined,view:'editor',
   priority:/falha|cancelado|pausado/i.test(render.status)?0:render.status==='Renderizando'?1:2,
  })),
  ...batches.filter(batch=>{
   const text=(batch.status||'').toLocaleLowerCase();
   return runningIds.has(batch.id)||text==='aguardando vaga'||text.startsWith('pausado')||text==='falhou'||text.includes('com falhas')||batch.items?.some(item=>needsReview(item.status)||/^falhou:/i.test(item.status));
  }).map(batch=>{
   const text=(batch.status||'').toLocaleLowerCase();
   const needsAttention=text.startsWith('pausado')||text==='falhou'||text.includes('com falhas')||batch.items?.some(item=>needsReview(item.status)||/^falhou:/i.test(item.status));
   return {id:'mlabs:'+batch.id,kind:'mlabs' as const,title:batch.handle||'Publicação mLabs',detail:'mLabs · '+(batch.items?.length||0)+' Reel(s)',status:runningIds.has(batch.id)?'Em andamento':batch.status,view:'mlabs',priority:needsAttention?0:runningIds.has(batch.id)?1:2};
  }),
  ...Object.entries(mlabs?.access_status||{}).flatMap(([handle,meta])=>{
   const status=String(meta.status||'').toLowerCase();
   const message=String(meta.message||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
   const futureSubscription=!!meta.expires_on&&meta.expires_on>=todayKey;
   const socialExpired=message.includes('redes sociais')&&message.includes('expir');
   if(!['expired','login_required','reconnect'].includes(status)||(status==='expired'&&futureSubscription&&!socialExpired))return [];
   const channel=meta.platform==='facebook_page'?'facebook_page' as const:'instagram' as const;
   return [{id:'access:'+meta.profile_id,kind:'mlabs' as const,title:'Reconexão necessária · '+handle,detail:meta.message||'Valide novamente o acesso à mLabs.',status:status==='expired'?'Acesso expirado':'Login necessário',view:channel==='facebook_page'?'facebook-reels':'mlabs',priority:0,profileId:meta.profile_id,channel}];
  }),
 ].sort((a,b)=>(a.priority??3)-(b.priority??3));
 const running=queueRows.slice(0,8);
 const activity:ActivityRow[]=[
  ...jobs.slice(-4).reverse().map(job=>({id:'download:'+job.id,kind:'download' as const,title:job.title||'Download',detail:'Download · '+job.state,status:job.state,view:'downloads'})),
  ...renders.slice(-3).reverse().map(render=>({id:'render:'+render.id,kind:'render' as const,title:render.handle||'Renderização',detail:'Editor · '+render.count+' Reel(s)',status:render.status,view:'editor'})),
  ...batches.slice(0,4).map(batch=>({id:'mlabs:'+batch.id,kind:'mlabs' as const,title:batch.handle||'Lote mLabs',detail:'mLabs · '+(batch.items?.length||0)+' Reel(s)',status:batch.status,view:'mlabs'})),
 ].slice(0,10);
 const dateLabel=today.toLocaleDateString('pt-BR',{weekday:'long',day:'numeric',month:'long'});

 return <section className="overview-root" aria-label="Visão geral do Wallace Studio">
  <header className={'overview-hero'+(coverageDeclining?' coverage-declining':'')}>
   <div className="overview-hero-main">
    <span className="overview-overline"><Sparkles size={14}/>{greeting()}, Wallace · {dateLabel}</span>
    <h1>{heroAction.title}</h1>
    <p>{heroAction.detail}</p>
    <div className="overview-actions">
     <button className="button primary" onClick={()=>{if(action.view==='unverified'){setExpiringTab('unverified');document.getElementById('overview-expiring')?.scrollIntoView({behavior:'smooth',block:'center'})}else if(action.view==='batch'){setBatchSeed(batchProfiles.filter(profile=>isProductionActive(profile,productionOverrides)).slice(0,10).map(profile=>profile.id));setBatchDate(null);setBatchOpen(true)}else if(coverageDeclining){setBatchSeed(coverageDeclineIds);setBatchDate(coverageDeclineDay?.key||null);setBatchOpen(true)}else onNavigate(action.view)}}>{heroAction.button}<ArrowRight size={15}/></button>
     <button className="button secondary" onClick={()=>{try{sessionStorage.setItem('wallace-open-niche-experiment-v1','1')}catch{}onNavigate('explore')}}><Sparkles size={15}/> Testar nicho · 5 agora + 2 dias</button>
     {action.view==='unverified'&&batchProfiles.some(profile=>isProductionActive(profile,productionOverrides))&&<button className="button secondary" onClick={()=>{setBatchSeed(batchProfiles.filter(profile=>isProductionActive(profile,productionOverrides)).slice(0,10).map(profile=>profile.id));setBatchDate(null);setBatchOpen(true)}}><Sparkles size={15}/>Preparar lote automático</button>}
     {missingProfileIds.length>0&&<button className="button secondary" onClick={()=>setBatchOpen(true)}><Sparkles size={15}/>Preparar reposição de {missingProfileIds.length} perfil{missingProfileIds.length===1?'':'s'}</button>}
     {blockedAccessProfiles.length>0&&<button className="button secondary" onClick={()=>onNavigate('accounts')}>Corrigir {blockedAccessProfiles.length} acesso(s) mLabs</button>}
     <button className="button secondary" onClick={()=>onNavigate('calendar')}><CalendarDays size={15}/>Ver calendário</button>
    </div>
   </div>
   <div className="overview-coverage" aria-label={coveragePct===null?'Cobertura indisponível':'Cobertura confirmada de amanhã: '+coveragePct+'%'}>
    <div className="overview-ring"><svg viewBox="0 0 80 80" aria-hidden="true"><circle className="track" cx="40" cy="40" r="33"/>{coveragePct!==null&&<circle className="fill" cx="40" cy="40" r="33" style={{strokeDashoffset:207.35*(1-coveragePct/100)}}/>}</svg><strong>{coveragePct===null?'—':coveragePct+'%'}</strong></div>
   <div><span>Agenda mLabs de amanhã</span><strong>{coveragePct===null?'A conferir':(freshTomorrowProfiles.length-missingTomorrowProfiles.length)+' de '+freshTomorrowProfiles.length+' perfis'}</strong><small>com agenda sincronizada</small></div>
   </div>
  </header>

  <div className="overview-kpis">
   <Kpi label="SEM REEL AMANHÃ" value={missingTomorrow??'—'} hint={calendarAvailable?'sem confirmação na agenda':'agenda indisponível'} tone="orange" onClick={()=>onNavigate('calendar')}/>
   <Kpi label="TERMINAM HOJE" value={calendarAvailable?endsToday.length:'—'} hint="último dia conhecido" subHint={uncoveredNextThree===null?'Próximos 3 dias: sem dados':'Próximos 3 dias: '+uncoveredNextThree+' descobertos'} tone="gold" onClick={()=>{setExpiringTab('ends');document.getElementById('overview-expiring')?.scrollIntoView({behavior:'smooth',block:'center'})}}/>
   <Kpi label="REELS EXPORTADOS" value={editor?compact(exported):'—'} hint="nos perfis do Editor" tone="blue" onClick={()=>onNavigate('editor')}/>
   <Kpi label="PENDÊNCIAS" value={pending} hint={reviewCount+' para conferir · '+failedDownloads+' downloads com falha'} tone="red" onClick={()=>onNavigate(reviewCount?'mlabs':'downloads')}/>
  </div>

   <ExpiringCard profiles={expiring} calendar={calendar} confirmedDays={confirmedDays} reservedDays={reservedDays} productionFlows={productionFlows}
     tab={expiringTab} setTab={setExpiringTab}
     onOpenCalendar={handle=>{try{if(handle)sessionStorage.setItem('wallace-calendar-prefilter',handle);else sessionStorage.removeItem('wallace-calendar-prefilter')}catch{}onNavigate('calendar')}}
      onOpenProduction={flow=>onNavigate(/mlabs|public|agend/i.test(flow.status)?'mlabs':/render|editor/i.test(flow.status)?'editor':'downloads')}
     onProfileAction={onProfileAction}
     onCollect={(ids,date,manualExploreOnly=false)=>{setCollectorIds(ids);setCollectorDate(date);setCollectorManualExploreOnly(manualExploreOnly);setCollectorOpen(true)}}
     onPrepare={(ids,date)=>{setBatchSeed(ids);setBatchDate(date);setBatchOpen(true)}}/>
  <div className="overview-mid">
   <article className="overview-panel overview-coverage-panel">
    <div className="overview-panel-head"><div className="overview-panel-icon blue"><CalendarDays size={16}/></div><div className="overview-panel-title"><h2>Cobertura · próximos 7 dias</h2><p>{calendarAvailable?expiring.length+' perfis ativos':'Sem dados do calendário'}</p></div><button className="overview-head-link" onClick={()=>onNavigate('calendar')}>Agenda completa<ArrowRight size={13}/></button></div>
    {!calendarAvailable?<div className="overview-empty">Sem dados reais para desenhar a cobertura.</div>:expiring.length===0?<div className="overview-empty">Nenhum perfil ativo na agenda.</div>:<div className="overview-chart">{coverage.map((day,index)=><div className="overview-bar-wrap" key={day.key} title={day.count+' de '+expiring.length+' perfis com Reel confirmado em '+day.key}>
     <strong>{day.count}</strong><div className={'overview-bar '+(index===1?'tomorrow':'')} style={{height:Math.max(4,day.count/expiring.length*96)}}/><span>{day.label} {day.day}</span>
    </div>)}</div>}
    <p className="overview-chart-note">Cada barra mostra perfis com pelo menos um Reel confirmado naquele dia.</p>
   </article>
   <article className="overview-panel overview-plan">
    <div className="overview-panel-head"><div className="overview-panel-icon violet"><CheckCircle2 size={16}/></div><div className="overview-panel-title"><h2>Plano de hoje</h2><p>O que merece atenção agora</p></div></div>
    <button className="overview-plan-row" onClick={()=>onNavigate('downloads')}><Download size={16}/><span>Downloads concluídos<small>{queuedDownloads?'Fila: '+queuedDownloads+' aguardando':'Fila vazia'}</small></span><strong>{completedDownloads}</strong></button>
    <button className="overview-plan-row" onClick={()=>onNavigate('mlabs')}><CircleAlert size={16}/><span>Reels para conferir<small>Confira na mLabs antes de reenviar</small></span><strong>{reviewCount}</strong></button>
    <button className="overview-plan-row" onClick={()=>onNavigate('calendar')}><UsersRound size={16}/><span>Perfis sem Reel amanhã<small>Agendamento ainda não confirmado</small></span><strong>{missingTomorrow??'—'}</strong></button>
   </article>
  </div>

  <div className="overview-mid overview-bottom">
   <article className="overview-panel">
    <div className="overview-panel-head"><div className="overview-panel-icon blue"><Clapperboard size={16}/></div><div className="overview-panel-title"><h2>Fila e pendências</h2><p>{queueRows.length} item{queueRows.length===1?'':'s'} · atenção, execução e próximos</p></div></div>
    {!running.length?<div className="overview-empty">Nenhuma tarefa pendente ou em execução.</div>:<div className="overview-activity-list">{running.map(row=><button className="overview-activity-row" key={row.id} onClick={()=>{if(row.profileId)try{sessionStorage.setItem('wallace-mlabs-recovery-profile-v1',JSON.stringify({profile:row.profileId,channel:row.channel}))}catch{}onNavigate(row.view)}}>
     <span className={'overview-rail '+row.kind}/><div className="overview-activity-copy"><strong>{row.title}</strong><small>{row.detail}</small>{row.progress!==undefined&&<div className="overview-progress"><i style={{width:Math.max(0,Math.min(100,row.progress))+'%'}}/></div>}</div><Status value={row.status}/>
    </button>)}</div>}
   </article>
   <article className="overview-panel">
    <div className="overview-panel-head"><div className="overview-panel-icon green"><Send size={16}/></div><div className="overview-panel-title"><h2>Atividade recente</h2><p>{activity.length} registros visíveis · {accepted} Reels aceitos nos lotes recentes</p></div></div>
    {!activity.length?<div className="overview-empty">Ainda não há atividade registrada nesta sessão.</div>:<div className="overview-activity-list">{activity.map(row=><button className="overview-activity-row" key={row.id} onClick={()=>onNavigate(row.view)}>
     <span className={'overview-rail '+row.kind}/><div className="overview-activity-copy"><strong>{row.title}</strong><small>{row.detail}</small></div><Status value={row.status}/>
    </button>)}</div>}
   </article>
  </div>
  <CoverageBasketCollector open={collectorOpen} manualExploreOnly={collectorManualExploreOnly} lastScheduledDay={collectorDate} profiles={collectorIds.map(id=>batchProfiles.find(p=>p.id===id)).filter((p):p is typeof batchProfiles[number]=>!!p)}
   onClose={()=>setCollectorOpen(false)}
   onGenerated={(lotId,mode='library',editOptions)=>{
    const key=mode==='review'?'wallace-open-generated-review-v1':mode==='now'?'wallace-open-generated-now-v1':mode==='mlabs'?'wallace-open-generated-mlabs-v1':'wallace-open-generated-lot-v1';
    try{sessionStorage.setItem(key,lotId);if(editOptions)sessionStorage.setItem('wallace-open-generated-edit-options-v1',JSON.stringify(editOptions))}
    catch{window.alert('Nao foi possivel abrir o lote automaticamente. Acesse Explorar > Importar lote.');return}
    setCollectorOpen(false);onNavigate('explore');
   }}
   onGoToExplore={rows=>{try{sessionStorage.setItem('wallace-coverage-explore-handoff-v1',JSON.stringify(rows))}catch{window.alert('Não foi possível abrir as buscas: armazenamento temporário indisponível.');return}setCollectorOpen(false);onNavigate('explore')}}/>
  <MultiProfileBatch open={batchOpen} onClose={()=>setBatchOpen(false)} profiles={batchProfiles} initialProfiles={batchSeed.length?batchSeed:missingProfileIds} prefillQueries requestedDay={batchDate||undefined}/>
 </section>;
}
