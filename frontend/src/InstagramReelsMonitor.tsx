import { useEffect, useMemo, useState } from 'react';
import { Activity, ArrowRight, CalendarClock, CheckCircle2, CircleAlert, Clock3, Database, Eye, RefreshCw, Search, ShieldAlert, X } from 'lucide-react';
import './instagram-reels-monitor.css';

type Stage = 'explore'|'download'|'edit'|'render'|'review'|'mlabs';
type Status = 'queued'|'downloading'|'preparing'|'rendering'|'ready_review'|'awaiting_schedule'|'sending_mlabs'|'scheduled_confirmed'|'published'|'paused'|'error'|'needs_check';
type Origin = 'explorar'|'preparar_lote'|'avulso';
type Profile = {id:string;handle:string;displayName:string;initials:string;tone:string;workflow:string;archivedAt:string|null;lastActivity:string;inactiveDays:number;mlabs:{status:'valid'|'soon'|'expired'|'unknown';note:string;lastCheckedAt:string}};
type Execution = {id:string;profileId:string;lotId:string;origin:Origin;stage:Stage;status:Status;totalReels:number;completedReels:number;stageTotal:number;stageCompleted:number;lastActivity:string;updatedAt:string;nextSchedule:{at:string;confirmation:'studio_forecast'|'mlabs_confirmed'}|null;confirmedReels?:number;publishedReels?:number;error:{code:string;message:string;recommendedAction:string}|null;ignoredInBatch:boolean;videoNames?:string[];previewOnly?:boolean;message?:string;failureCount?:number};
type Snapshot = {source:'backend';instance:{id:string;environment:string;dataRootFingerprint?:string;backendConnected:boolean;persistence:'persistent'};automationPaused:boolean;lastUpdated:string;profiles:Profile[];executions:Execution[]};
type Props = {active:boolean;onNavigate:(view:string)=>void};

const stages:Stage[]=['explore','download','edit','render','review','mlabs'];
const stageNames:Record<Stage,string>={explore:'Explorar / cesta',download:'Downloads',edit:'Edição',render:'Renderização',review:'Revisão',mlabs:'mLabs'};
const statusNames:Record<Status,string>={queued:'Na fila',downloading:'Baixando',preparing:'Editando',rendering:'Renderizando',ready_review:'Pronto para revisão',awaiting_schedule:'Aguardando agendamento',sending_mlabs:'Enviando à mLabs',scheduled_confirmed:'Confirmado na mLabs',published:'Publicado',paused:'Pausado',error:'Com erro',needs_check:'Precisa conferir'};
const originNames:Record<Origin,string>={explorar:'Explorar · cesta',preparar_lote:'Veio do Preparar Lote',avulso:'Conta avulsa · prévia local'};
const activeStatus = (status:Status) => ['queued','downloading','preparing','rendering','ready_review','awaiting_schedule','sending_mlabs','paused','error','needs_check'].includes(status);
const flowStatuses=Object.entries(statusNames).filter(([status])=>activeStatus(status as Status));

async function request<T>(path:string,body?:unknown):Promise<T>{
  const response=await fetch(`/api/instagram-reels/${path}`,{method:body===undefined?'GET':'POST',credentials:'same-origin',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});
  const raw=await response.text();
  let data:Record<string,unknown>={};
  try{data=JSON.parse(raw) as Record<string,unknown>;}catch{throw new Error('O backend do Studio respondeu em formato inválido. Atualize a página e confira a conexão.');}
  if(!response.ok)throw new Error(typeof data.error==='string'?data.error:'Não foi possível atualizar o monitor.');
  return data as T;
}

function formatSchedule(execution:Execution){
  if(!execution.nextSchedule)return 'Sem data registrada';
  const confirmed=execution.nextSchedule.confirmation==='mlabs_confirmed';
  let value=execution.nextSchedule.at;
  const parsed=new Date(value);
  if(!Number.isNaN(parsed.getTime())) value=parsed.toLocaleString('pt-BR',{dateStyle:'short',timeStyle:'short'});
  return `${confirmed?'Confirmado na mLabs':'Previsto pelo Studio'} · ${value}`;
}

export default function InstagramReelsMonitor({active,onNavigate}:Props){
  const [snapshot,setSnapshot]=useState<Snapshot|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [query,setQuery]=useState('');
  const [stageFilter,setStageFilter]=useState('all');
  const [statusFilter,setStatusFilter]=useState('all');
  const [originFilter,setOriginFilter]=useState('all');
  const [expanded,setExpanded]=useState<string|null>(null);

  const refresh=async()=>{setBusy(true);setError('');try{const next=await request<Snapshot>('state');setSnapshot(next);}catch(e){setError((e as Error).message);}finally{setBusy(false);}};
  useEffect(()=>{if(active&&!snapshot)void refresh();},[active]);
  useEffect(()=>{if(!notice)return;const timer=window.setTimeout(()=>setNotice(''),4000);return()=>window.clearTimeout(timer);},[notice]);

  const profileMap=useMemo(()=>new Map((snapshot?.profiles||[]).map(profile=>[profile.id,profile])),[snapshot?.profiles]);
  const allExecutions=useMemo(()=>snapshot?.executions||[],[snapshot?.executions]);
  const activeExecutions=useMemo(()=>allExecutions.filter(execution=>{const profile=profileMap.get(execution.profileId);return !!profile&&!execution.previewOnly&&execution.origin!=='avulso'&&activeStatus(execution.status);}),[allExecutions,profileMap]);
  const flowExecutions=activeExecutions;
  const filtered=useMemo(()=>flowExecutions.filter(execution=>{
    const profile=profileMap.get(execution.profileId);if(!profile)return false;
    if(stageFilter!=='all'&&execution.stage!==stageFilter)return false;
    if(statusFilter!=='all'&&execution.status!==statusFilter)return false;
    if(originFilter!=='all'&&execution.origin!==originFilter)return false;
    const haystack=[profile.handle,profile.displayName,execution.lotId,originNames[execution.origin],statusNames[execution.status],execution.error?.message,...(execution.videoNames||[])].join(' ').toLocaleLowerCase();
    return haystack.includes(query.trim().toLocaleLowerCase());
  }),[flowExecutions,profileMap,stageFilter,statusFilter,originFilter,query]);
  const totalReels=activeExecutions.reduce((sum,row)=>sum+row.totalReels,0);
  const completedReels=activeExecutions.reduce((sum,row)=>sum+row.completedReels,0);
  async function ignoreExecution(execution:Execution){
    try{const result=await request<{snapshot:Snapshot}>('ignore',{execution_id:execution.id});setSnapshot(result.snapshot);setNotice('Lote ocultado deste monitor; a fila de produção permanece intacta.');}
    catch(e){setError((e as Error).message);}
  }
  async function restoreExecution(execution:Execution){
    try{const result=await request<{snapshot:Snapshot}>('unignore',{execution_id:execution.id});setSnapshot(result.snapshot);setNotice('Item novamente visível no monitor.');}
    catch(e){setError((e as Error).message);}
  }

  return <section className="ir-monitor" aria-label="Monitor Instagram Reels">
    <header className="ir-heading">
      <div><div className="ir-kicker"><Activity size={14}/> MONITORAMENTO · INSTAGRAM</div><h2>Instagram · Reels</h2><p>Acompanhe o fluxo real sem iniciar downloads, renders ou agendamentos nesta tela.</p></div>
      <div className="ir-heading-actions"><span className="ir-connection" title={snapshot?.instance.dataRootFingerprint?`Identificador da base desta instância: ${snapshot.instance.dataRootFingerprint}`:undefined}><Database size={14}/>{snapshot?.instance.backendConnected?'Backend persistente · '+(snapshot.instance.id?`porta ${snapshot.instance.id}`:'local'):'Conectando ao backend'}</span><button className="ir-button" onClick={()=>void refresh()} disabled={busy}><RefreshCw size={15} className={busy?'ir-spin':''}/>Atualizar</button></div>
    </header>
    {error&&<div className="ir-alert ir-alert-error" role="alert"><CircleAlert size={17}/><span>{error}</span><button aria-label="Fechar aviso" onClick={()=>setError('')}><X size={15}/></button></div>}
    {snapshot?.automationPaused&&<div className="ir-alert ir-alert-warn"><ShieldAlert size={17}/>As tarefas do Studio estão pausadas. O monitor só está lendo o estado local.</div>}
    {notice&&<div className="ir-alert ir-alert-ok" role="status"><CheckCircle2 size={17}/>{notice}</div>}
    <div className="ir-summary">
      <article><span>Execuções em andamento</span><strong>{activeExecutions.length}</strong></article>
      <article><span>Reels no fluxo</span><strong>{completedReels}/{totalReels||'—'}</strong></article>
    </div>
    <section className="ir-panel">
      <div className="ir-section-title"><div><span className="ir-kicker">ETAPAS PERSISTIDAS</span><h3>Fluxo de produção</h3><p>Dados lidos das filas locais do Studio e do estado registrado na mLabs.</p></div><span className="ir-last-update">Atualizado manualmente · {snapshot?.lastUpdated||'aguardando'}</span></div>
      <div className="ir-stages">{stages.map((stage,index)=>{const rows=activeExecutions.filter(row=>row.stage===stage);const reels=rows.reduce((sum,row)=>sum+row.totalReels,0);return <div className="ir-stage-wrap" key={stage}><button className={'ir-stage '+(rows.length?'has-items':'')} onClick={()=>{setStageFilter(stage);document.getElementById('ir-lots')?.scrollIntoView({behavior:'smooth',block:'start'});}}><span>{stageNames[stage]}</span><strong>{rows.length} lote(s)</strong><small>{reels?`${reels} Reels`:'Sem Reels registrados'}</small></button>{index<stages.length-1&&<ArrowRight size={14} className="ir-stage-arrow"/>}</div>;})}</div>
      <div className="ir-panel-foot"><span><CheckCircle2 size={13}/>Estado local persistido</span><span>Agenda prevista e confirmação mLabs ficam identificadas separadamente.</span></div>
    </section>
    <section className="ir-panel" id="ir-lots">
      <div className="ir-section-title"><div><span className="ir-kicker">FLUXO EM ANDAMENTO</span><h3>Lotes no fluxo</h3><p>Somente cestas e lotes ativos em fila, edição, renderização, revisão ou envio.</p></div><span className="ir-count">{filtered.length}</span></div>
      <div className="ir-filters"><label className="ir-search"><Search size={15}/><input value={query} onChange={event=>setQuery(event.target.value)} placeholder="Buscar perfil, @, lote ou estado"/><button aria-label="Limpar busca" onClick={()=>setQuery('')}><X size={13}/></button></label><select aria-label="Etapa" value={stageFilter} onChange={event=>setStageFilter(event.target.value)}><option value="all">Todas as etapas</option>{stages.map(stage=><option key={stage} value={stage}>{stageNames[stage]}</option>)}</select><select aria-label="Estado" value={statusFilter} onChange={event=>setStatusFilter(event.target.value)}><option value="all">Todos os estados</option>{flowStatuses.map(([key,label])=><option key={key} value={key}>{label}</option>)}</select><select aria-label="Origem" value={originFilter} onChange={event=>setOriginFilter(event.target.value)}><option value="all">Todas as origens</option><option value="explorar">Explorar · cesta</option><option value="preparar_lote">Preparar Lote</option></select><button className="ir-text-button" onClick={()=>{setQuery('');setStageFilter('all');setStatusFilter('all');setOriginFilter('all');}}>Limpar filtros</button></div>
      {!filtered.length?<div className="ir-empty"><Activity size={20}/>{busy?'Lendo o estado local…':'Nenhum lote em andamento corresponde aos filtros.'}</div>:<div className="ir-executions">{filtered.map(execution=>{const profile=profileMap.get(execution.profileId)!;const percent=execution.totalReels?Math.round(execution.completedReels/execution.totalReels*100):null;const videoNames=execution.videoNames||[];return <article className="ir-execution" key={execution.id}>
        <button className="ir-execution-main" onClick={()=>setExpanded(expanded===execution.id?null:execution.id)} aria-expanded={expanded===execution.id}><span className={`ir-avatar tone-${profile.tone}`}>{profile.initials}</span><span className="ir-execution-profile"><strong>{profile.handle}</strong><small>{profile.displayName} · {execution.lotId==='cesta'?'Cesta salva':`Lote ${execution.lotId}`}</small></span><span className="ir-origin">{originNames[execution.origin]}</span><span className="ir-stage-label">{stageNames[execution.stage]}</span><span className={'ir-status status-'+execution.status}>{statusNames[execution.status]}</span><span className="ir-progress"><i><b style={{width:`${percent??0}%`}}/></i><small>{percent===null?'Progresso indisponível':`${execution.completedReels}/${execution.totalReels} · ${percent}%`}</small></span><span className="ir-schedule"><CalendarClock size={14}/>{formatSchedule(execution)}</span><span className="ir-activity"><Clock3 size={13}/>{execution.lastActivity}</span></button>
        <div className="ir-execution-actions">{execution.error&&<button className="ir-text-button" onClick={()=>onNavigate(execution.stage==='review'?'batch-preview':'rendering')}><Eye size={13}/>Abrir revisão</button>}{['error','needs_check'].includes(execution.status)&&!execution.ignoredInBatch&&<button className="ir-text-button" onClick={()=>void ignoreExecution(execution)}>Ignorar neste lote</button>}{execution.ignoredInBatch&&<><span className="ir-ignored">Ignorado no monitor</span><button className="ir-text-button" onClick={()=>void restoreExecution(execution)}>Mostrar novamente</button></>}</div>
        {expanded===execution.id&&<div className="ir-details"><strong>{execution.message||execution.error?.message||'Detalhes da execução'}</strong><span>{execution.error?.recommendedAction||'Esta tela não controla nem modifica o fluxo.'}</span>{videoNames.length>0&&<div className="ir-video-names">{videoNames.slice(0,30).map((name,index)=><span key={`${name}-${index}`}>{name}</span>)}</div>}{execution.failureCount? <b>{execution.failureCount} item(ns) com falha</b>:null}{execution.nextSchedule&&<span className={execution.nextSchedule.confirmation==='mlabs_confirmed'?'confirmed-text':'forecast-text'}>{formatSchedule(execution)}</span>}</div>}
      </article>;})}</div>}
    </section>
  </section>;
}
