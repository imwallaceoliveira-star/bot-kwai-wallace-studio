import React, {useEffect, useMemo, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {flushSync} from 'react-dom';
import {Search, Compass, Download, Settings, FolderOpen, ArrowUpRight, Plus, Check, X, LoaderCircle, Eye, Heart, SlidersHorizontal, Bookmark, RefreshCw, RotateCcw, Pause, Play, CheckCheck, CircleAlert, Film, ArrowDownToLine, LayoutDashboard, Send, Clapperboard, CalendarDays, Megaphone, Activity, Users, Scissors, Gauge, FileText, Sparkles, ChevronsUp} from 'lucide-react';
import '@fontsource/inter/400.css';
import '@fontsource/inter/500.css';
import '@fontsource/inter/600.css';
import '@fontsource/inter/700.css';
import './style.css';
import {durationLabel,matchesDuration} from './duration';
import Editor from './Editor';
import MlabsSection from './MlabsSection';
import NotificationCenter from './NotificationCenter';
import {ConfirmProvider} from './ConfirmDialog';
import BasketsPanel from './BasketsPanel';
import HoverPreview from './HoverPreview';
import './productivity.css';

import Overview from './Overview';
import {keywordForKwai} from './kwaiKeywords';
import {ProcessMonitorBadge,useProcessMonitor} from './ProcessMonitor';
import MultiBatchActivity from './MultiBatchActivity';
import ExploreModern from './ExploreModern';
import BatchPreview,{type PreviewItem} from './BatchPreview';
import CalendarSection from './CalendarSection';
import AdBuilder from './AdBuilder';
import Performance from './Performance';
import BulkCaptions from './BulkCaptions';
import SceneCutter from './SceneCutter';
import CharacterHeadlinesSection,{type HeadlineBatchSeed,type HeadlineBatchStart} from './CharacterHeadlinesSection';
import {releaseRadarProductionProfiles} from './radar-pending-queue';
import './alignment-final.css';
import './liquid-shell.css';
import './liquid-pages.css';
import './responsive-audit.css';
import './workspace-tabs.css';
import './downloads-realtime.css';

type Video={id:string; title:string; author:string; url:string; cover:boolean; views:number|null; likes:number|null; comments:number|null; shares:number|null; velocity:number|null; published:number|null;duration:number|null};
type Job={id:string;title:string;state:string;done:number;total:number;info:string;outputs?:string[];viral?:boolean;viral_mode?:'shorten'|'multiply';viral_parts?:number;viral_duration?:number;duration_original?:number;duration_final?:number;duration_operation?:string;processing_warning?:string;profile_handle?:string;batch_id?:string;parallel_batch_id?:string};
type JobHistory={id:string;origin:string;folder:string;count:number;completed:number;failed:number;cancelled:number;timestamp:number};
type State={editor_transfer?:{token:string;ids:string[];profile?:string};videos:Video[];total:number;state_revision?:number;catalog_changed?:boolean;tasks_paused?:boolean;context:{query:string;mode:string;network?:string}|null;more:boolean;pages:number;source:string;status:string;error:string;search_error?:string;search_busy?:boolean;busy:boolean;operation:string;jobs:Job[];batch_folder:string;batch_id?:string;job_history?:JobHistory[];pending_batches?:number;download_profiles?:string[];active_download_profile_known?:boolean;download_queue?:{id:string;profiles:string[];count:number;folder:string}[];settings:{pasta:string;nichos:string[];instagram_cookies_file?:string};provider:{connected:boolean;budget:number;limit:number}};
const number=(n:number|null)=>n===null?'—':Intl.NumberFormat('pt-BR',{notation:'compact',maximumFractionDigits:1}).format(n);
const date=(n:number|null)=>n?new Date(n*1000).toLocaleDateString('pt-BR'):'Data indisponível';
const profileKey=(value:string)=>value.trim().replace(/^@/,'').replace(/\/$/,'').toLocaleLowerCase();
const editorSectionViews=['accounts','video-edit','rendering'];
const normalizeView=(value:string)=>value==='editor'?'accounts':value;
type ExploreDistributionDraft={profile:string;dailyGoal:number;nowCount:number;token:string};
type ProductionBatchTransfer={token:string;batches:Array<{profile:string;handle:string;paths:string[];platform:'instagram'|'facebook_page'}>};
const EXPLORE_DISTRIBUTION_DRAFTS_KEY='wallace-explore-mlabs-distribution-drafts-v1';
function DownloadRealtimePanel({jobs,busy,operation,onRetry}:{jobs:Job[];busy:boolean;operation:string;onRetry:()=>void}){
 const downloading=jobs.filter(job=>job.state==='Baixando');
 const queued=jobs.filter(job=>job.state==='Na fila');
 const failed=jobs.filter(job=>job.state==='Falhou');
 const complete=jobs.filter(job=>['Concluído','Já baixado','Pronto para mLabs'].includes(job.state));
 const groups=new Map<string,Job[]>();
 for(const job of jobs){const key=job.parallel_batch_id||job.batch_id||job.profile_handle||'Lote atual';groups.set(key,[...(groups.get(key)||[]),job]);}
 return <section className="white-panel download-realtime"><div className="panel-actions"><div><h2>Downloads em tempo real</h2><p>{operation|| (busy?'Baixando lotes selecionados':'Aguardando novos downloads')}</p></div><div className="download-realtime-actions"><span className="download-live-indicator"><i/>{busy?'Atualizando a cada segundo':'Atualização ativa'}</span><button className="button secondary" disabled={busy||!failed.length} onClick={onRetry}><RefreshCw size={14}/>Repetir falhas</button></div></div><div className="download-live-stats"><article><small>Em transferência</small><strong>{downloading.length}</strong></article><article><small>Na fila</small><strong>{queued.length}</strong></article><article><small>Concluídos</small><strong>{complete.length}</strong></article><article className={failed.length?'has-failures':''}><small>Falhas</small><strong>{failed.length}</strong></article></div>{!jobs.length?<div className="download-live-empty">Nenhum download ativo ou recente.</div>:<div className="download-live-groups">{[...groups.entries()].map(([key,items])=>{const done=items.filter(job=>['Concluído','Já baixado','Pronto para mLabs'].includes(job.state)).length;return <article className="download-live-group" key={key}><header><strong>{items[0]?.profile_handle?`@${items[0].profile_handle.replace(/^@/,'')}`:key==='Lote atual'?'Lote atual':key}</strong><span>{done}/{items.length} concluídos</span></header>{items.map((job,index)=>{const pct=job.total?Math.min(100,Math.round(job.done/job.total*100)):['Concluído','Já baixado','Pronto para mLabs'].includes(job.state)?100:0;return <div className="download-live-job" key={`${job.parallel_batch_id||job.batch_id||key}-${job.id}-${index}`}><div className="download-live-job-top"><span>{job.title||`Vídeo ${job.id}`}</span><b className={job.state==='Falhou'?'failed-text':''}>{job.state}</b></div><div className="progress-track"><div style={{width:pct+'%'}}/></div><small>{job.state==='Falhou'?job.info:job.done?`${(job.done/1048576).toFixed(1)} MB${job.total?` / ${(job.total/1048576).toFixed(1)} MB`:''}`:job.info||'Aguardando transferência'}</small></div>})}</article>})}</div>}</section>
}
function queueExploreDistributionDraft(draft:Omit<ExploreDistributionDraft,'token'>){
 try{
  const saved=JSON.parse(localStorage.getItem(EXPLORE_DISTRIBUTION_DRAFTS_KEY)||'{}') as Record<string,ExploreDistributionDraft[]>;
  const queue=Array.isArray(saved[draft.profile])?saved[draft.profile]:[];
  queue.push({...draft,token:`${Date.now()}-${Math.random().toString(36).slice(2,8)}`});
  saved[draft.profile]=queue.slice(-20);
  localStorage.setItem(EXPLORE_DISTRIBUTION_DRAFTS_KEY,JSON.stringify(saved));
 }catch{}
}
function takeExploreDistributionDraft(profile:string):ExploreDistributionDraft|undefined{
 try{
  const saved=JSON.parse(localStorage.getItem(EXPLORE_DISTRIBUTION_DRAFTS_KEY)||'{}') as Record<string,ExploreDistributionDraft[]>;
  const queue=Array.isArray(saved[profile])?saved[profile]:[];
  const draft=queue.shift();
  if(queue.length)saved[profile]=queue;else delete saved[profile];
  localStorage.setItem(EXPLORE_DISTRIBUTION_DRAFTS_KEY,JSON.stringify(saved));
  return draft;
 }catch{return undefined}
}
async function api(path:string,body?:unknown){
 const r=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});
 const data=await r.json(); if(!r.ok)throw new Error(data.error||'Não foi possível concluir a solicitação.'); return data;
}

function App(){
 const [targetProfile,setTargetProfile]=useState<{id:string;handle:string;name?:string;search_keyword?:string;requestId:number}|null>(null);
 const [exploreSearchRequest,setExploreSearchRequest]=useState<{requestId:number;query:string;mode:string;network:string}|null>(null);
 const [facebookImportRequest,setFacebookImportRequest]=useState<{requestId:number;query:string}|null>(null);
 const [tiktokImportRequest,setTikTokImportRequest]=useState<{requestId:number;query:string;mode:string}|null>(null);
 const [sceneCutterImportId,setSceneCutterImportId]=useState('');
 const [headlineSeed,setHeadlineSeed]=useState<HeadlineBatchSeed>({requestId:0,series:'',scene:'',profileId:'',profileHandle:'',videos:[],viralMode:'',deliveryMode:'schedule',facebookDailyLimit:10});
 const [headlineBatchStarting,setHeadlineBatchStarting]=useState(false);
 const exploreSearchSerial=useRef(0);
 const [recycleProfileRequest,setRecycleProfileRequest]=useState<{id:string;nonce:number}|null>(null);
  const visibleViews=['overview','performance','explore','downloads','bulk-captions','scene-cutter','character-headlines',...editorSectionViews,'batch-preview','mlabs','facebook-reels','calendar','ads','settings','library'];
 const initialView=(()=>{try{const queryView=new URLSearchParams(window.location.search).get('view');const savedView=sessionStorage.getItem('wallace-studio-active-tab-v1');const candidate=normalizeView(queryView||savedView||'overview');return visibleViews.includes(candidate)?candidate:'overview';}catch{return 'overview';}})();
 const [state,setState]=useState<State|null>(null),[view,setView]=useState(initialView),[query,setQuery]=useState(''),[mode,setMode]=useState('Palavra-chave');
 const [openTabs,setOpenTabs]=useState<string[]>(()=>{try{const saved=JSON.parse(sessionStorage.getItem('wallace-studio-open-tabs-v1')||'[]');const candidates=Array.isArray(saved)?saved.filter((item):item is string=>typeof item==='string').map(normalizeView).filter(item=>visibleViews.includes(item)):[];return [...new Set(['overview',...candidates,initialView])];}catch{return [...new Set(['overview',initialView])];}});
 const [mountedTabs,setMountedTabs]=useState<string[]>(()=>openTabs);
 const tabScrollPositions=useRef(new Map<string,number>());
 const stateRef=useRef<State|null>(null);stateRef.current=state;
 const monitor=useProcessMonitor(state?.jobs||[]);
 const [activeView,setActiveView]=useState(initialView),[viewPhase,setViewPhase]=useState<'enter'|'exit'>('enter');
 const viewTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
 useEffect(()=>()=>{if(viewTimer.current)clearTimeout(viewTimer.current);},[]);
 useEffect(()=>{setActiveView(view);},[view]);
 useEffect(()=>{try{sessionStorage.setItem('wallace-studio-open-tabs-v1',JSON.stringify(openTabs));}catch{}},[openTabs]);
 useEffect(()=>{try{sessionStorage.setItem('wallace-studio-active-tab-v1',view);}catch{}},[view]);
 const [selected,setSelected]=useState<Set<string>>(new Set()),[filter,setFilter]=useState(''),[order,setOrder]=useState('views'),[age,setAge]=useState('0'),[minimum,setMinimum]=useState('');
 const [notice,setNotice]=useState(''),[pending,setPending]=useState(false),[dismissedNotice,setDismissedNotice]=useState(()=>{try{return sessionStorage.getItem('wallace-dismissed-studio-notice-v1')||''}catch{return ''}});
 const [folder,setFolder]=useState(''),[subfolder,setSubfolder]=useState(''),[useSubfolder,setUseSubfolder]=useState(true),[modal,setModal]=useState(false),[prefFolder,setPrefFolder]=useState(''),[cookiesFile,setCookiesFile]=useState('');
 const [downloadContext,setDownloadContext]=useState<State['context']>(null);
 const [hover,setHover]=useState(''),[toEditor,setToEditor]=useState(false),[awaitEditor,setAwaitEditor]=useState(false);
 const awaitEditorFrom=useRef('');
  const [publisherTransfer,setPublisherTransfer]=useState<{token:string;profile:string;paths:string[];platform:'instagram'|'facebook_page';distribution?:ExploreDistributionDraft}>();
  const [publisherBulkTransfer,setPublisherBulkTransfer]=useState<Partial<Record<'instagram'|'facebook_page',ProductionBatchTransfer>>>({});
  const [newProfileRequest,setNewProfileRequest]=useState(0);
  useEffect(()=>{if(awaitEditor&&state?.editor_transfer&&state.editor_transfer.token!==awaitEditorFrom.current&&!state.busy){setAwaitEditor(false);if(state.editor_transfer.ids.length)navigate('video-edit');}},[state?.editor_transfer?.token,state?.busy,awaitEditor]);
 const [stopped,setStopped]=useState(false);
 const [restarting,setRestarting]=useState(false),[taskControlBusy,setTaskControlBusy]=useState(false);
 const [network,setNetwork]=useState('Kwai');
 useEffect(()=>{const n=state?.context?.network;if(n==='Instagram'){setNetwork('Instagram');setMode('Perfil');setQuery(state?.context?.query||'Instagram');setSelected(new Set());}},[state?.source]);
 const [durationPreset,setDurationPreset]=useState('all'),[customDuration,setCustomDuration]=useState('120');
 const dialog=useRef<HTMLDialogElement>(null), folderInitialized=useRef(false);
 const refresh=async()=>{const s:State=await api('state');setState(s);if(!folderInitialized.current){setPrefFolder(s.settings.pasta);setCookiesFile(s.settings.instagram_cookies_file||'');folderInitialized.current=true;}return s;};
 useEffect(()=>{
  const onFacebookImport=(event:MessageEvent)=>{
   if(event.source!==window||event.origin!==window.location.origin)return;
   const payload=event.data;
   if(payload?.source!=='wallace-facebook-collector'||payload.type!=='IMPORT_REELS')return;
   const requestId=String(payload.requestId||'').slice(0,100);
   const reply=(ok:boolean,imported=0,error='')=>window.postMessage({
     source:'wallace-studio-facebook-reply',type:'IMPORT_RESULT',requestId,ok,imported,error
   },window.location.origin);
   if(!Array.isArray(payload.reels)||payload.reels.length<1||payload.reels.length>100){
    reply(false,0,'Selecione de 1 a 100 Reels.');return;
   }
   void (async()=>{
    try{
     const result:{page:string;imported:number}=await api('facebook-collector/import',{
      reels:payload.reels,pageName:payload.pageName
     });
     await refresh();
     setFacebookImportRequest({requestId:++exploreSearchSerial.current,query:result.page||'Facebook'});
     setNotice(result.imported+' Reels recebidos do Facebook. Escolha os videos e guarde em Cestas ou prepare o download.');
     navigate('explore');
     reply(true,result.imported);
    }catch(e){reply(false,0,(e as Error).message)}
   })();
  };
  window.addEventListener('message',onFacebookImport);
  return()=>window.removeEventListener('message',onFacebookImport);
 },[]);
 useEffect(()=>{
  const onTikTokImport=(event:MessageEvent)=>{
   if(event.source!==window||event.origin!==window.location.origin)return;
   const payload=event.data;
   if(payload?.source!=='wallace-tiktok-collector'||payload.type!=='IMPORT_VIDEOS')return;
   const requestId=String(payload.requestId||'').slice(0,100);
   const reply=(ok:boolean,imported=0,error='')=>window.postMessage({
    source:'wallace-studio-tiktok-reply',type:'IMPORT_RESULT',requestId,ok,imported,error
   },window.location.origin);
   if(!Array.isArray(payload.videos)||payload.videos.length<1||payload.videos.length>100){reply(false,0,'Selecione de 1 a 100 vídeos.');return;}
   void (async()=>{
    try{
     const result:{query:string;mode:string;imported:number}=await api('tiktok-collector/import',{
      videos:payload.videos,query:payload.query,mode:payload.mode
     });
     await refresh();
     setTikTokImportRequest({requestId:++exploreSearchSerial.current,query:result.query||'TikTok',mode:result.mode||'Palavra-chave'});
     setNotice(`${result.imported} vídeo(s) recebidos do TikTok. Revise a seleção e guarde em Cestas ou prepare o lote.`);
     navigate('explore');
     reply(true,result.imported);
    }catch(error){reply(false,0,(error as Error).message);}
   })();
  };
  window.addEventListener('message',onTikTokImport);
  return()=>window.removeEventListener('message',onTikTokImport);
 },[]);
 useEffect(()=>{
  const onSceneCutterImport=(event:MessageEvent)=>{
   if(event.source!==window||event.origin!==window.location.origin)return;
   const payload=event.data;
   if(payload?.source!=='wallace-scene-cutter-extension'||payload.type!=='IMPORT_MP4')return;
   const requestId=typeof payload.requestId==='string'?payload.requestId.slice(0,100):'';
   const reply=(ok:boolean,projectId='',detail='')=>window.postMessage({source:'wallace-studio-scene-cutter-reply',type:'IMPORT_MP4_RESULT',requestId,ok,projectId,projectName:ok?detail:'',error:ok?'':detail},window.location.origin);
   const targetPort=String(payload.targetPort||'');
   const currentPort=window.location.port|| (window.location.protocol==='https:'?'443':'80');
   const path=typeof payload.path==='string'?payload.path.trim():'';
   if(!requestId||targetPort!==currentPort||!path||path.length>4096){reply(false,'','A instância ou o caminho recebido pela extensão não é válido.');return;}
   void (async()=>{
    try{
     const normalizedPath=path.replace(/[\\/]+/g,'\\');
     if(!/\\Wallace Studio Imports\\[^\\]+\.mp4$/i.test(normalizedPath))throw new Error('O arquivo não veio da pasta Downloads\\Wallace Studio Imports.');
     const sendPath=async(endpoint:string)=>{
      const response=await fetch('/api/'+endpoint,{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({path})});
      const data=await response.json().catch(()=>({}));
      return {response,data};
     };
     let imported=await sendPath('scene-cutter/import-download');
     if(imported.response.status===404)imported=await sendPath('scene-cutter/projects');
     if(!imported.response.ok)throw new Error(imported.data.error||'O Cortador não conseguiu importar este MP4.');
     const result=imported.data as {project:{id:string;movie_name:string}};
     setSceneCutterImportId(result.project.id);
     setNotice(`${result.project.movie_name} chegou da extensão e foi aberto no Cortador Inteligente.`);
     navigate('scene-cutter');
     reply(true,result.project.id,result.project.movie_name);
    }catch(error){reply(false,'',(error as Error).message);}
   })();
  };
  window.addEventListener('message',onSceneCutterImport);
  return()=>window.removeEventListener('message',onSceneCutterImport);
 },[]);
  useEffect(()=>{const create=()=>{setNewProfileRequest(value=>value+1);navigate('accounts')};window.addEventListener('wallace-create-profile',create);return()=>window.removeEventListener('wallace-create-profile',create)},[]);
 useEffect(()=>{const openReview=()=>navigate('batch-preview');window.addEventListener('wallace-open-batch-preview',openReview);return()=>window.removeEventListener('wallace-open-batch-preview',openReview)},[]);
 useEffect(()=>{if(stopped)return;let active=true,initialized=false;let timer:ReturnType<typeof setTimeout>;const poll=async()=>{try{if(!initialized){const s:State=await api('state');if(active){setState(s);if(!folderInitialized.current){setPrefFolder(s.settings.pasta);setCookiesFile(s.settings.instagram_cookies_file||'');folderInitialized.current=true;}}initialized=true;}else{const revision=stateRef.current?.state_revision??0;const update:State=await api('activity?revision='+encodeURIComponent(String(revision)));if(active)setState(current=>current?({...current,...update,videos:update.catalog_changed?update.videos:current.videos,settings:current.settings}):current);}}catch(e){if(active)setNotice((e as Error).message);}finally{if(active)timer=setTimeout(poll,view==='downloads'?1000:4000);}};void poll();return()=>{active=false;clearTimeout(timer);};},[stopped,view]);
 useEffect(()=>{if(modal)dialog.current?.showModal();else dialog.current?.close();},[modal]);
 async function act(action:string,data:unknown={}){setPending(true);setNotice('');try{const r=await api(action,data);await refresh();return r;}catch(e){setNotice((e as Error).message);return null;}finally{setPending(false);}}
 async function startHeadlineBatch(input:HeadlineBatchStart){
  if(headlineBatchStarting)return;
  setHeadlineBatchStarting(true);setNotice('');
  awaitEditorFrom.current=stateRef.current?.editor_transfer?.token||'';
  try{
   await api('baskets/add',{profile:input.profileId,ids:input.ids});
   const action=input.flowMode==='review'?'prepare':'auto-publish';
   await api('baskets/'+action,{profile:input.profileId,ids:input.ids,headlines:input.headlines,viral_mode:input.viralMode,
    delivery_mode:input.flowMode==='now'?'now':'schedule',facebook_daily_limit:input.facebookDailyLimit});
   releaseRadarProductionProfiles([input.profileId]);
   await refresh();
   setAwaitEditor(input.flowMode==='review');
   setNotice(input.flowMode==='review'
    ?'Headlines salvas por vídeo. O lote entrou no fluxo de download, edição e render; a mLabs só será acionada quando você revisar e confirmar.'
    :input.flowMode==='now'
     ?'Headlines salvas por vídeo. O fluxo começou; após o render, o Studio tentará publicar até 5 e agendar o restante na mLabs.'
     :'Headlines salvas por vídeo. O fluxo começou; após o render, o Studio seguirá o agendamento na mLabs.');
   navigate('downloads');
  }catch(error){setNotice((error as Error).message);throw error;}
  finally{setHeadlineBatchStarting(false);}
 }
 async function restartStudio(){
  const accepted=window.confirm('Parar os lotes e reiniciar o Wallace Studio? Downloads, renderizações e filas pendentes serão cancelados ou pausados. Um Reel já aceito pela mLabs não pode ser desfeito; confira resultados que ficarem incertos antes de reenviar.');
  if(!accepted)return;
  setRestarting(true);setNotice('Parando lotes e reiniciando o Wallace Studio…');
  try{const result=await api('restart',{});const counts=result.stopping||{};const total=(counts.downloads||0)+(counts.downloads_queued||0)+(counts.renders||0)+(counts.renders_queued||0)+(counts.mlabs_active||0);setNotice(`Reinício solicitado. O Studio está parando os lotes${total?` (${total} tarefa(s) ativa(s) ou na fila)`:''} e abrirá novamente em seguida.`);}
  catch(error){setRestarting(false);setNotice((error as Error).message);}
 }
 async function toggleTasksPause(){
  if(taskControlBusy||!state)return;
  setTaskControlBusy(true);
  try{const action=state.tasks_paused?'resume':'pause';const result=await api('tasks/'+action,{});await refresh();setNotice(result.message|| (action==='pause'?'Pausa solicitada.':'Fluxo retomado.'));}
  catch(error){setNotice((error as Error).message);}
  finally{setTaskControlBusy(false);}
 }
 const searchBusy=!!state?.search_busy;
 const busy=!!state?.busy||searchBusy||pending;
 const downloadProfiles=new Set(state?.download_profiles||[]);
 const activeDownload=!!state?.busy&&state.operation==='Baixando vídeos';
 const downloadPipeline=activeDownload||downloadProfiles.size>0;
 const downloadDisabled=searchBusy||pending||(!!state?.busy&&!downloadPipeline);
 const primaryNav=[{id:'overview',name:'Visão geral',icon:LayoutDashboard},{id:'performance',name:'Desempenho',icon:Activity},{id:'explore',name:'Explorar',icon:Compass},{id:'downloads',name:'Downloads',icon:Download},{id:'bulk-captions',name:'Legendas em Lote',icon:FileText},{id:'scene-cutter',name:'Cortador Inteligente',icon:Clapperboard},{id:'character-headlines',name:'Headlines por personagem',icon:Sparkles},{id:'accounts',name:'Contas',icon:Users},{id:'video-edit',name:'Edição de vídeo',icon:Scissors},{id:'rendering',name:'Renderização',icon:Gauge},{id:'batch-preview',name:'Preview em Lote',icon:Film},{id:'mlabs',name:'Publicação mLabs',icon:Send},{id:'facebook-reels',name:'Facebook Página · Reels',icon:Send},{id:'calendar',name:'Calendário',icon:CalendarDays},{id:'ads',name:'Criar anúncio',icon:Megaphone}];
 const navGroups=[
  {title:'OPERAÇÃO',ids:['overview','calendar']},
  {title:'CONTEÚDO',ids:['explore','downloads','bulk-captions','scene-cutter','character-headlines']},
    {title:'PRODUÇÃO',ids:['accounts','video-edit','rendering','batch-preview','mlabs','facebook-reels']},
  {title:'GESTÃO',ids:['performance','ads']},
 ];
 const pageMeta=(
  {
   overview:{tag:'Pulso do estúdio',title:'Visão geral',desc:'Acompanhe o pipeline real do Wallace Studio.'},
   performance:{tag:'INSTAGRAM',title:'Desempenho',desc:'Acompanhe seguidores e visualizações dos Reels em todos os perfis do Studio.'},
   explore:{tag:network.toUpperCase(),title:'Explorar',desc:'Kwai, Dailymotion e Reels enviados pelas extensões do Instagram e Facebook no mesmo fluxo.'},
   'bulk-captions':{tag:'INSTAGRAM · CAPTIONS',title:'Legendas em Lote',desc:'Identifique, revise e atualize a descrição das publicações por perfil.'},
   'scene-cutter':{tag:'VÍDEO LOCAL · OPENCV',title:'Cortador Inteligente',desc:'Localize trechos visualmente semelhantes, revise os cortes e envie ao Editor quando decidir.'},
   'character-headlines':{tag:'HEADLINES · PERSONAGENS',title:'Headlines por personagem',desc:'Crie e salve referências de personagens, descreva a cena e gere alternativas para seus vídeos.'},
   calendar:{tag:'MLABS',title:'Calendário de publicação',desc:'Veja até quando cada perfil está agendado, os horários do mês e acesse Instagram ou mLabs em segundos.'},
   downloads:{tag:'DOWNLOADS',title:'Seus vídeos, a caminho.',desc:'Acompanhe cada arquivo e abra a pasta quando terminar.'},
    accounts:{tag:'PERFIS E TEMPLATES',title:'Contas',desc:'Gerencie perfis de destino, identidade visual, templates e acesso à mLabs.'},
    'video-edit':{tag:'EDIÇÃO',title:'Edição de vídeo',desc:'Escolha os vídeos deste perfil, ajuste o recorte e confira a prévia antes de renderizar.'},
    rendering:{tag:'FILA LOCAL',title:'Renderização',desc:'Defina onde salvar os MP4s, inicie a fila e acompanhe os lotes até concluir.'},
    'batch-preview':{tag:'GALERIA DE RENDERS',title:'Preview em Lote',desc:'Revise os MP4s finais, agrupados por perfil e lote, à medida que forem validados.'},
     mlabs:{tag:'INSTAGRAM · MLABS',title:'Publicação mLabs',desc:'Escolha uma conta do Instagram, defina os horários e acompanhe os envios pela mLabs.'},
     'facebook-reels':{tag:'FACEBOOK · MLABS',title:'Facebook Página · Reels',desc:'Escolha uma Página conectada à mLabs e defina quantos Reels distribuir por dia.'},
   ads:{tag:'COMERCIAL',title:'Criar anúncio',desc:'Monte um anúncio com várias contas e exporte a imagem pronta para compartilhar.'},
   settings:{tag:'AJUSTES',title:'Seu Studio, do seu jeito.',desc:'Escolha onde salvar, organize preferências e mantenha seus atalhos por perto.'},
  } as Record<string,{tag:string;title:string;desc:string}>
 )[view]||{tag:'WALLACE',title:'Do seu jeito.',desc:'Tudo organizado no mesmo lugar.'};
  function navigate(requested:string){
   const next=normalizeView(requested);
  if(!visibleViews.includes(next))return;
  const main=document.querySelector('main');
  if(next===view&&next===activeView){main?.scrollTo({top:0,behavior:'smooth'});return;}
  if(main)tabScrollPositions.current.set(view,main.scrollTop);
  const isNewTab=!openTabs.includes(next);
  if(isNewTab)setOpenTabs(current=>current.includes(next)?current:[...current,next]);
  setMountedTabs(current=>current.includes(next)?current:[...current,next]);
  const nextScroll=isNewTab?0:(tabScrollPositions.current.get(next)||0);
  try{sessionStorage.setItem('wallace-studio-active-tab-v1',next);}catch{}
  if(viewTimer.current)clearTimeout(viewTimer.current);
  setActiveView(next);
  setViewPhase('exit');
  viewTimer.current=setTimeout(()=>{
   setView(next);
   setViewPhase('enter');
   requestAnimationFrame(()=>main?.scrollTo({top:nextScroll,behavior:'auto'}));
  },120);
 }
 function closeTab(tabView:string){
  if(tabView==='overview')return;
  const index=openTabs.indexOf(tabView);
  if(index<0)return;
  const remaining=openTabs.filter(item=>item!==tabView);
  setOpenTabs(remaining.length?remaining:['overview']);
  if(view===tabView||activeView===tabView){
   const next=remaining[Math.max(0,index-1)]||remaining[0]||'overview';
   navigate(next);
  }
 }
 async function openPublisher(profile:string,paths:string[],knownPlatform?:'instagram'|'facebook_page'){
  let platform=knownPlatform;
  if(!platform){try{const catalog=await api('editor/catalog');const match=(catalog.profiles||[]).find((item:{id:string})=>item.id===profile);platform=match?.platform==='facebook_page'?'facebook_page':'instagram'}catch{platform='instagram'}}
  setPublisherTransfer({token:Date.now().toString(),profile,paths,platform,distribution:takeExploreDistributionDraft(profile)});
  navigate(platform==='facebook_page'?'facebook-reels':'mlabs');
 }
 function openPublisherMany(batches:Array<{profile:string;handle:string;paths:string[];platform:'instagram'|'facebook_page'}>){
  const groups={instagram:batches.filter(batch=>batch.platform==='instagram'),facebook_page:batches.filter(batch=>batch.platform==='facebook_page')};
  setPublisherBulkTransfer(current=>{const next={...current};for(const channel of ['instagram','facebook_page'] as const){if(!groups[channel].length)continue;const merged=[...(current[channel]?.batches||[]),...groups[channel]];next[channel]={token:`${Date.now()}-${Math.random().toString(36).slice(2,8)}`,batches:merged};}return next;});
  navigate(groups.instagram.length?'mlabs':'facebook-reels');
 }
 function exploreProfileSearch(term:string){
  const requestId=++exploreSearchSerial.current;
  setExploreSearchRequest({requestId,query:term,mode:'Palavra-chave',network:'Kwai'});
  setQuery(term);
  setMode('Palavra-chave');
  setNetwork('Kwai');
  setFilter('');
  setAge('0');
  setMinimum('');
  setDurationPreset('all');
  setSelected(new Set());
  navigate('explore');
 }
 function handleProfileAction(action:'search'|'recycle'|'calendar',profile:{id:string;handle:string;name:string;search_keyword?:string}){
  if(action==='calendar'){
   try{sessionStorage.setItem('wallace-calendar-prefilter',profile.handle)}catch{}
   navigate('calendar');
  }else if(action==='recycle'){
   setRecycleProfileRequest({id:profile.id,nonce:Date.now()});
   navigate('video-edit');
  }else{
   const keyword=keywordForKwai(profile);
   setQuery(keyword);setFilter('');setAge('0');setMinimum('');setDurationPreset('all');
   setSelected(new Set());setMode('Palavra-chave');setNetwork('Kwai');
   setTargetProfile({id:profile.id,handle:profile.handle,name:profile.name,search_keyword:profile.search_keyword,requestId:Date.now()});
   navigate('explore');
  }
 }
 const filtered=useMemo(()=>{const now=Date.now()/1000;return (state?.videos||[]).filter(v=>matchesDuration(v.duration,durationPreset,customDuration)&&(!filter||(v.title+' '+v.author).toLocaleLowerCase().includes(filter.toLocaleLowerCase()))&&(!minimum||v.views!==null&&v.views>=Number(minimum))&&(!Number(age)||v.published!==null&&v.published<=now+300&&v.published>=now-Number(age)*86400)).sort((a,b)=>((b[order as keyof Video] as number|null)??-1)-((a[order as keyof Video] as number|null)??-1));},[state?.videos,filter,minimum,age,order,durationPreset,customDuration]);
 const toggle=(id:string)=>setSelected(old=>{const next=new Set(old);next.has(id)?next.delete(id):next.add(id);return next;});
 async function search(){if(!query.trim()||state?.search_busy)return;const result=await act('search',{query,mode,network});if(result){navigate('explore');setFilter('');setAge('0');setMinimum('');setSelected(new Set());}}
 function stageDownload(edit=false,ids?:string[],context=state?.context,videos=state?.videos){const chosen=ids||[...selected];setSelected(new Set(chosen));setDownloadContext(context||null);setToEditor(edit);const authors=new Set((videos||[]).filter(v=>chosen.includes(v.id)).map(v=>v.author).filter(Boolean));setFolder(state?.settings.pasta||'');setSubfolder(context?.query||(authors.size===1?'@'+[...authors][0].replace(/^@/,''):''));setUseSubfolder(true);setModal(true);}
 async function chooseFolder(forPrefs=false){const result=await act('choose-folder');if(result?.folder){if(forPrefs)setPrefFolder(result.folder);else setFolder(result.folder);}}
 async function chooseCookies(){const result=await act('choose-files',{kind:'cookies'});if(result?.paths?.[0])setCookiesFile(result.paths[0]);}
 async function confirmDownload(){if(useSubfolder&&!subfolder.trim()){setNotice('Digite o nome da subpasta ou desmarque essa opção.');return;}const r=await act('download',{ids:[...selected],base:folder,name:useSubfolder?subfolder:'',to_editor:toEditor,search_context:downloadContext});if(r){setAwaitEditor(toEditor);setModal(false);navigate('downloads');}}
 async function saveTerm(){if(!query.trim()||!state)return;const r=await act('settings',{nichos:[...new Set([...state.settings.nichos,query.trim()])]});if(r)setNotice('Termo salvo.');}
 function exportCSV(videos:Video[]=filtered){const escape=(s:unknown)=>'"'+String(s??'').replace(/^[=+\-@]/,"'$&").replaceAll('"','""')+'"';const rows=[['id','título','perfil','url','visualizações','curtidas','comentários','compartilhamentos','publicado','crescimento/h','duracao_segundos'],...videos.map(v=>[v.id,v.title,v.author,v.url,v.views,v.likes,v.comments,v.shares,date(v.published),v.velocity,v.duration])];const blob=new Blob(['\uFEFF'+rows.map(r=>r.map(escape).join(';')).join('\r\n')],{type:'text/csv;charset=utf-8'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='wallace-videos.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
 const complete=state?.jobs.filter(j=>!['Na fila','Baixando'].includes(j.state)).length||0;
 const lotItems=state?.jobs.reduce((total,j)=>total+(j.outputs?.length||1),0)||0;
 const activeNotice=notice||state?.error||state?.search_error||'';
 const visibleNotice=activeNotice&&activeNotice!==dismissedNotice;
 const footerStatus=state?.status&&state.status===dismissedNotice?'Pronto para a próxima descoberta.':state?.status;
 // Optional agent integration uses the same visible search action.
 useEffect(()=>{const context=(document as Document&{modelContext?:{registerTool:(tool:unknown,options:unknown)=>unknown}}).modelContext;if(!context)return;const lifecycle=new AbortController();try{void Promise.resolve(context.registerTool({name:'show_wallace_downloads',description:'Abre a fila de downloads existente no Wallace Studio; não inicia downloads.',inputSchema:{type:'object',properties:{},additionalProperties:false},execute:async(input:unknown)=>{if(!input||typeof input!=='object'||Array.isArray(input)||Object.keys(input).length)throw new Error('Nenhum parâmetro esperado.');flushSync(()=>navigate('downloads'));return {view:'downloads'};}},{signal:lifecycle.signal})).catch(()=>{});}catch{}return()=>lifecycle.abort();},[]);
 if(stopped)return <div className="empty" style={{margin:"15vh auto",maxWidth:600}}><div><Check size={30}/></div><h3>Wallace Studio encerrado</h3><p>Pode fechar esta aba. Para voltar, use o atalho Iniciar Wallace App.</p></div>;
 return <div className="app-shell"><div className="app-backdrop"/><div className="app-grain"/>
  <aside className="sidebar">
   <a className="brand" href="/" aria-label="Wallace Studio início"><span className="brand-mark">W</span><span className="brand-copy"><strong>Wallace Studio</strong><span className="brand-sub">v5.0.0 · local</span></span></a>
   <nav className="primary-nav" aria-label="Navegação principal">
     {navGroups.map(group=><div className="nav-group" key={group.title}><span className="nav-group-title">{group.title}</span>{primaryNav.filter(item=>group.ids.includes(item.id)).map(({id,name,icon:Icon})=><button key={id} className={'nav-item '+(activeView===id?'active':'')} disabled={id==='library'&&busy} onClick={async()=>{if(id==='library'){if(await act('library'))navigate(id);}else navigate(id);}}><span className="nav-icon"><Icon size={16}/></span><span className="nav-text">{name}</span>{id==='assistant-lab'&&<span className="nav-beta">BETA</span>}{id==='downloads'&&!!state?.jobs.length&&<span className="nav-count">{state.jobs.length}</span>}</button>)}</div>)}
   </nav>
   <div className="saved"><span className="eyebrow">TERMOS SALVOS</span>{state?.settings.nichos.slice(0,8).map(n=><button key={n} onClick={()=>{setQuery(n);navigate('explore');}}><span className="term-dot"/>{n}</button>)}{!state?.settings.nichos.length&&<p>Salve uma busca para voltar a ela depois.</p>}</div>
   <div className="sidebar-bottom"><div className="local-badge"><span/>Instância local · Python<small>{state?'sessão segura · backend ativo':'conectando ao backend…'}</small></div><button className={'nav-item '+(activeView==='settings'?'active':'')} onClick={()=>navigate('settings')}><span className="nav-icon"><Settings size={16}/></span><span className="nav-text">Preferências</span></button><div className="user"><span>W</span><div>Wallace<small>Meu espaço pessoal</small></div></div></div>
  </aside>
  <nav className="mobile-nav" aria-label="Navegação mobile">
     {primaryNav.map(({id,name,icon:Icon})=><button key={id} className={'mobile-nav-item '+(activeView===id?'active':'')} onClick={()=>navigate(id)}><span className="mobile-nav-icon"><Icon size={17}/></span><span>{name}</span>{id==='downloads'&&!!state?.jobs.length&&<b>{state.jobs.length}</b>}</button>)}
   <button className={'mobile-nav-item '+(activeView==='settings'?'active':'')} onClick={()=>navigate('settings')}><span className="mobile-nav-icon"><Settings size={17}/></span><span>Ajustes</span></button>
  </nav>
  <main>
    <header className="topbar"><div className="topbar-title"><strong>{({overview:'Visão geral',performance:'Desempenho',explore:'Explorar',library:'Biblioteca',downloads:'Downloads','bulk-captions':'Legendas em Lote','scene-cutter':'Cortador Inteligente',accounts:'Contas','video-edit':'Edição de vídeo',rendering:'Renderização','batch-preview':'Preview em Lote',editor:'Contas',mlabs:'Publicação mLabs','facebook-reels':'Facebook Página · Reels',calendar:'Calendário',ads:'Criar anúncio',settings:'Preferências'} as Record<string,string>)[activeView]}</strong><span>{pageMeta.tag}</span></div>{view!=='explore'?<form className="topbar-search" onSubmit={e=>{e.preventDefault();void search();}}><Search size={14}/><input aria-label="Buscar no Explorar" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Buscar no Explorar…"/></form>:<div className="topbar-search-spacer" aria-hidden="true"/>}<div className="topbar-right"><ProcessMonitorBadge monitor={monitor} jobs={state?.jobs||[]} onNavigate={navigate}/><button className={'topbar-pause '+(state?.tasks_paused?'is-paused':'')} type="button" title={state?.tasks_paused?'Retomar tarefas':'Pausar tarefas'} aria-label={state?.tasks_paused?'Retomar todas as tarefas':'Pausar todas as tarefas'} disabled={taskControlBusy||!state} onClick={()=>void toggleTasksPause()}>{state?.tasks_paused?<Play size={15}/>:<Pause size={15}/>}<span>{taskControlBusy?(state?.tasks_paused?'Retomando…':'Pausando…'):state?.tasks_paused?'Retomar':'Pausar tarefas'}</span></button><button className="topbar-restart" type="button" title="Parar lotes e reiniciar o Wallace Studio" aria-label="Parar lotes e reiniciar o Wallace Studio" disabled={restarting||!state} onClick={()=>void restartStudio()}><RotateCcw size={15}/><span>{restarting?'Reiniciando…':'Reiniciar'}</span></button><button className="topbar-refresh" type="button" aria-label="Atualizar" onClick={()=>void refresh()}><RefreshCw size={15} className={pending?'spin':''}/></button><NotificationCenter studio={state} onNavigate={navigate} onPublishReady={(profile,paths)=>{void openPublisher(profile,paths)}}/></div></header>
   <nav className="studio-tabs" aria-label="Abas abertas" role="tablist">
    {openTabs.map(tabView=><div key={tabView} className={'studio-tab '+(activeView===tabView?'is-active':'')} role="presentation">
     <button type="button" role="tab" aria-selected={activeView===tabView} aria-controls={editorSectionViews.includes(tabView)?'studio-panel-editor-workspace':'studio-panel-'+tabView} className="studio-tab-select" onClick={()=>navigate(tabView)} title={tabView}>
       <span>{({overview:'Visão geral',performance:'Desempenho',explore:'Explorar',downloads:'Downloads','bulk-captions':'Legendas em Lote','scene-cutter':'Cortador Inteligente',accounts:'Contas','video-edit':'Edição de vídeo',rendering:'Renderização','batch-preview':'Preview em Lote',editor:'Contas',mlabs:'Publicação mLabs',calendar:'Calendário',ads:'Criar anúncio',settings:'Preferências',library:'Biblioteca','facebook-reels':'Facebook Página · Reels'} as Record<string,string>)[tabView]||tabView}</span>
     </button>
     {tabView!=='overview'&&<button type="button" className="studio-tab-close" aria-label={'Fechar aba '+tabView} title="Fechar aba" onClick={()=>closeTab(tabView)}><X size={13}/></button>}
    </div>)}
   </nav>
   <div className={'workspace page-'+viewPhase+' view-'+view}>
     {!['overview','explore','library'].includes(view)&&<div className="page-heading"><div><div className="eyebrow">WALLACE STUDIO <span className="kwai-tag">{pageMeta.tag}</span></div><h1>{pageMeta.title}</h1><p>{pageMeta.desc}</p></div>{(view==='explore'||view==='library')&&<button className="button secondary" onClick={()=>exportCSV()} disabled={!filtered.length}><ArrowDownToLine size={17}/>Exportar CSV</button>}</div>}
    {visibleNotice&&!modal&&<div className="notice" role="alert"><CircleAlert size={18}/><span>{activeNotice}</span><button aria-label="Fechar aviso" onClick={()=>{setDismissedNotice(activeNotice);try{sessionStorage.setItem('wallace-dismissed-studio-notice-v1',activeNotice)}catch{}setNotice('');if(state)setState({...state,error:'',search_error:''});}}><X size={17}/></button></div>}
    <div className="workspace-tab-panels">
     {mountedTabs.map(tabView=><div key={tabView} id={'studio-panel-'+tabView} className="workspace-tab-panel" hidden={tabView!==view||!openTabs.includes(tabView)}>
      {tabView==='overview'&&<Overview isVisible={view===tabView} studio={state} monitor={monitor} onNavigate={navigate} onProfileAction={handleProfileAction}/>}
      {tabView==='bulk-captions'&&<BulkCaptions/>}
      {tabView==='scene-cutter'&&<SceneCutter active={view===tabView} importProjectId={sceneCutterImportId} onEditorReady={transfer=>{setState(current=>current?{...current,editor_transfer:transfer}:current);navigate('video-edit')}}/>}
      {tabView==='character-headlines'&&<CharacterHeadlinesSection key={headlineSeed.requestId} initialSeries={headlineSeed.series} initialScene={headlineSeed.scene} batch={headlineSeed.videos.length?headlineSeed:null} starting={headlineBatchStarting} onBackToExplore={()=>navigate('explore')} onStartBatch={startHeadlineBatch}/>}
     {tabView==='performance'&&<Performance/>}
     {tabView==='batch-preview'&&<BatchPreview active={view===tabView} onEdit={(item:PreviewItem)=>{setRecycleProfileRequest({id:item.profile,nonce:Date.now()});navigate('video-edit');const review_target=item.origin_label&&item.review_flow_id?{queue_id:item.queue_id,source_id:item.id,flow_id:item.review_flow_id,profile_id:item.profile}:item.origin_label&&item.review_plan_id?{queue_id:item.queue_id,source_id:item.id,plan_id:item.review_plan_id,profile_id:item.review_profile_id}:undefined;void api('editor/import',{paths:[item.path],review_target}).catch(error=>setNotice((error as Error).message));}}/>}
    {(tabView==='explore'||tabView==='library')&&<ExploreModern
     isVisible={view===tabView}
     onGoOverview={()=>navigate('overview')}
     onOpenHeadlines={seed=>{setHeadlineSeed({...seed,requestId:Date.now()});navigate('character-headlines')}}
     targetProfile={targetProfile}
     searchRequest={exploreSearchRequest}
     facebookImportRequest={facebookImportRequest}
     tiktokImportRequest={tiktokImportRequest}
     onTargetConsumed={()=>setTargetProfile(null)}
     state={state}
     query={query} setQuery={setQuery}
     mode={mode} setMode={setMode}
     network={network} setNetwork={setNetwork}
     filter={filter} setFilter={setFilter}
     order={order} setOrder={setOrder}
     age={age} setAge={setAge}
     minimum={minimum} setMinimum={setMinimum}
     durationPreset={durationPreset} setDurationPreset={setDurationPreset}
     customDuration={customDuration} setCustomDuration={setCustomDuration}
     filtered={filtered}
     selected={selected} setSelected={setSelected}
     toggle={toggle}
     hover={hover} setHover={setHover}
     busy={busy}
     searchBusy={searchBusy}
     searchDisabled={searchBusy||pending}
     downloadDisabled={downloadDisabled}
     prepareDisabled={downloadDisabled}
     downloadQueueCount={state?.download_queue?.length||0}
     queueActive={downloadPipeline}
     onSearch={()=>void search()}
     onSaveTerm={()=>void saveTerm()}
     onExportCsv={exportCSV}
     onStageDownload={(ids,context,videos,toEditor=false)=>stageDownload(toEditor,ids,context,videos)}
     onPrepareStarted={(autoPublish=false,deliveryMode='schedule',distributionDraft)=>{awaitEditorFrom.current=state?.editor_transfer?.token||'';if(distributionDraft&&!autoPublish)queueExploreDistributionDraft(distributionDraft);setAwaitEditor(!autoPublish);setNotice(autoPublish?(deliveryMode==='schedule'?'Automação iniciada. O Studio baixa, edita e renderiza. Depois, agenda todos os Reels nos horários livres da mLabs; nenhum será publicado agora.':'Automação iniciada. O Studio baixa, edita e renderiza. Depois, publica até 5 agora e agenda o restante nos horários livres da mLabs.'):'Seleção enviada à preparação do mesmo Editor. Depois do render, use “Levar à Publicação mLabs” para conferir a distribuição personalizada deste lote e ajustar datas, horários, capa e legenda.');navigate('downloads')}}
     onLoadMore={()=>act('more')}
    />}
    {false&&<>
     <section className="search-panel">
      <div className="network-row"><label htmlFor="network">Buscar em</label><select id="network" value={network} disabled={busy} onChange={e=>setNetwork(e.target.value)}><option>Kwai</option><option>Dailymotion</option></select><span className="eyebrow">{network==='Kwai'?'COLETA PÚBLICA':'GRATUITO · SUJEITO A LIMITES DA REDE'}</span></div>
      <div className="search-top"><h2>O que vamos encontrar hoje?</h2><div className="segmented" aria-label="Modo de busca">{['Palavra-chave','Perfil'].map(m=><button aria-pressed={mode===m} key={m} className={mode===m?'chosen':''} onClick={()=>setMode(m)}>{m==='Perfil'?'@ Perfil':m}</button>)}</div></div>
      <form className="search-form" onSubmit={e=>{e.preventDefault();void search();}}><div className="search-input"><Search size={21}/><input aria-label="Palavra-chave ou perfil" value={query} onChange={e=>setQuery(e.target.value)} placeholder={mode==='Perfil'?'Digite o @ exato do perfil':'Busque por Neymar, receitas, humor…'} maxLength={200}/>{query&&<button type="button" aria-label="Limpar busca" onClick={()=>setQuery('')}><X size={17}/></button>}</div><button className="button primary" disabled={busy||!query.trim()}>{state?.operation==='Buscando no Kwai'?<LoaderCircle className="spin" size={18}/>:<Search size={18}/>}Buscar vídeos</button><button type="button" className="button icon-button secondary" title="Salvar termo" aria-label="Salvar termo" disabled={busy||!query.trim()} onClick={saveTerm}><Bookmark size={19}/></button></form>
      <div className="search-foot"><span>{mode==='Perfil'?'Use o @ exato para buscar os vídeos de uma conta.':'Nomes de famosos encontram vídeos sobre a pessoa, não verificam a conta oficial.'}</span><span className="public-label"><span/>Busca pública</span></div>
     </section>
     <section className="results" aria-label="Resultados">
      <div className="results-heading"><div><h2>{tabView==='library'?'Biblioteca':'Vídeos encontrados'} <span className="count-pill">{filtered.length}</span></h2><p>{state?.source||'Preparando a busca…'}</p></div><span className="loaded-count">{state?.videos.length||0} carregados <span>·</span> {state?.total||0} na sessão</span></div>
      <div className="filters"><div className="filter-input"><SlidersHorizontal size={17}/><input aria-label="Filtrar vídeos carregados" placeholder="Filtrar nesta lista…" value={filter} onChange={e=>setFilter(e.target.value)}/></div><select aria-label="Ordenar vídeos" value={order} onChange={e=>setOrder(e.target.value)}><option value="views">Mais visualizações</option><option value="published">Mais recentes</option><option value="likes">Mais curtidas</option></select><select aria-label="Data de publicação" value={age} onChange={e=>setAge(e.target.value)}><option value="0">Qualquer data</option><option value="1">Últimas 24 horas</option><option value="7">Últimos 7 dias</option><option value="30">Últimos 30 dias</option></select><select aria-label="Duração máxima" value={durationPreset} onChange={e=>{setDurationPreset(e.target.value);setSelected(new Set());}}><option value="all">Qualquer duração</option><option value="30">Até 30 segundos</option><option value="60">Até 1 minuto</option><option value="under120">Menos de 2 minutos</option><option value="180">Até 3 minutos</option><option value="custom">Limite personalizado</option></select>{durationPreset==='custom'&&<label className="duration-custom"><input type="number" min="1" step="1" aria-label="Duração máxima em segundos" value={customDuration} onChange={e=>{setCustomDuration(e.target.value);setSelected(new Set());}}/>segundos</label>}<input className="minimum" type="number" min="0" aria-label="Visualizações mínimas" placeholder="Views mín." value={minimum} onChange={e=>setMinimum(e.target.value)}/><button className="text-button" onClick={()=>{setFilter('');setAge('0');setMinimum('');setDurationPreset('all');}}>Limpar</button></div>
      <BasketsPanel ids={[...selected]} busy={busy} onStored={()=>setSelected(new Set())} onStarted={(_profile,mode,review)=>{if(mode==='download'){awaitEditorFrom.current=state?.editor_transfer?.token||'';setAwaitEditor(true);navigate('downloads')}else setNotice(review?'Mineração Kwai: lote em renderização e revisão; nada será enviado à mLabs até você clicar em Agendar lote.':'Lote em preparação. Você pode continuar buscando vídeos para outro perfil.')}}/>
      {durationPreset!=='all'&&<p className="duration-note">O filtro considera a duração exata. {state?.videos.filter(v=>v.duration==null).length||0} vídeo(s) sem duração ficaram fora da lista. Para registros antigos, faça uma nova busca.</p>}<div className="selection-row"><label><input type="checkbox" checked={!!filtered.length&&filtered.every(v=>selected.has(v.id))} onChange={e=>setSelected(old=>{const next=new Set(old);filtered.forEach(v=>e.target.checked?next.add(v.id):next.delete(v.id));return next;})}/>Selecionar exibidos</label><button className="text-button" disabled={!filtered.length} onClick={()=>setSelected(new Set(filtered.slice(0,5).map(v=>v.id)))}>Selecionar primeiros 5</button><button className="text-button" disabled={!filtered.length} onClick={()=>setSelected(new Set(filtered.slice(0,10).map(v=>v.id)))}>Selecionar primeiros 10</button><span>{selected.size?`${selected.size} selecionado(s)`:'Clique nas capas para selecionar'} <span className="dot-separator">·</span> Filtros aplicados aos vídeos carregados</span></div>
      {!filtered.length?<div className="empty"><div><Compass size={32}/></div><h3>{state?.busy?'Buscando sua próxima descoberta…':state?.videos.length?'Nenhum vídeo com esses filtros':'Sua coleção começa com uma busca'}</h3><p>{state?.videos.length?'Limpe os filtros ou carregue mais resultados.':'Digite um tema ou @perfil acima. Os resultados reais aparecerão aqui.'}</p></div>:<div className="video-grid">{filtered.map(v=><article className={'video-card '+(selected.has(v.id)?'selected':'')} key={v.id}>
       <label className="cover-area" onMouseEnter={()=>setHover(v.id)} onMouseLeave={()=>setHover('')}><input type="checkbox" checked={selected.has(v.id)} onChange={()=>toggle(v.id)} aria-label={'Selecionar vídeo de '+v.author+': '+v.title}/><span className="card-check">{selected.has(v.id)&&<Check size={15}/>}</span><span className="cover-fallback"><Film size={30}/><span>Sem capa</span></span>{v.cover&&<img loading="lazy" src={'/api/cover/'+encodeURIComponent(v.id)} alt={'Capa: '+v.title} onError={e=>e.currentTarget.style.display='none'}/>}<HoverPreview id={v.id} active={hover===v.id}/><span className="duration-badge" title={v.duration==null?"Duração não informada pela rede":`${v.duration.toFixed(3)} segundos`}>{durationLabel(v.duration)}</span><span className="cover-bottom"><span><Eye size={14}/>{number(v.views)}</span><span><Heart size={13}/>{number(v.likes)}</span></span></label>
       <div className="card-info"><div className="author-row"><span className="avatar">{(v.author||'K').replace('@','').slice(0,1).toUpperCase()}</span><strong title={v.author}>@{v.author.replace(/^@/,'')||'perfil'}</strong><a href={v.url} target="_blank" rel="noreferrer" title="Ver vídeo na rede" aria-label="Ver vídeo na rede"><ArrowUpRight size={18}/></a></div><p className="caption" title={v.title}>{v.title.replace(/[.\s…]/g,'')?v.title:'Vídeo sem legenda'}</p><div className="card-date"><span>{date(v.published)}</span>{v.velocity!==null&&<span title="Calculado com duas coletas separadas por pelo menos 60 segundos">+{number(v.velocity)}/h</span>}</div><div className="extra-metrics">{number(v.comments)} comentários · {number(v.shares)} compartilhamentos</div></div>
      </article>)}</div>}
      <div className="more-row"><button className="button secondary" disabled={busy||!state?.more} onClick={()=>act('more')}><Plus size={18}/>{state?.busy?'Aguarde…':'Carregar mais vídeos'}</button><span>{state?.more?'Continue a mesma busca, sem repetir os vídeos.':state?.context?'Fim dos resultados disponíveis nesta consulta.':'Uma nova busca consulta a fonte novamente.'}</span></div>
     </section>
    </>}
    {tabView==='downloads'&&<MultiBatchActivity/>}
    {tabView==='downloads'&&<DownloadRealtimePanel jobs={state?.jobs||[]} busy={busy} operation={state?.operation||''} onRetry={()=>void act('retry')}/>}
    {tabView==='downloads'&&<><div className="download-summary"><div className="white-panel"><span>Arquivos no lote</span><strong>{lotItems}</strong></div><div className="white-panel"><span>Processados</span><strong>{complete}</strong></div><div className="white-panel folder-summary"><span>Destino deste lote</span><strong>{state?.batch_folder||'Escolha ao baixar os vídeos'}</strong><button className="text-button" disabled={busy&&!state?.batch_folder} onClick={()=>act('open-folder')}><FolderOpen size={16}/>Abrir pasta</button></div></div><section className="white-panel"><div className="panel-actions"><h2>Fila de downloads</h2><button className="button secondary" disabled={busy||!state?.jobs.some(j=>['Falhou','Cancelado'].includes(j.state))} onClick={()=>act('retry')}><RefreshCw size={16}/>Repetir falhas</button></div>{!state?.jobs.length?<div className="empty"><div><Download size={30}/></div><h3>{state?.download_queue?.length?'Lotes aguardando':'A fila está livre'}</h3><p>{state?.download_queue?.length?'Os próximos lotes começarão automaticamente.':'Selecione os vídeos na galeria e clique em Baixar selecionados.'}</p></div>:<div className="jobs">{state.jobs.map((j,index)=><div className="job" key={`${(j as any).parallel_batch_id||'main'}-${index}-${j.id}`}><div className={'job-icon '+(j.state==='Falhou'?'failed':'')}>{j.state==='Baixando'?<LoaderCircle className="spin"/>:['Na fila','Cancelado','Falhou'].includes(j.state)?<Film/>:<CheckCheck/>}</div><div className="job-content"><strong>{j.title.replace(/[.\s…]/g,'')?j.title:'Vídeo '+j.id}</strong><div className="progress-track"><div style={{width:(j.total?Math.min(100,j.done/j.total*100):!['Na fila','Baixando','Falhou','Cancelado'].includes(j.state)?100:0)+'%'}}/></div>{j.viral&&<small className="job-viral-note">{j.viral_mode==='multiply'?`Teste viral · Multiplicador · ${j.viral_parts||j.outputs?.length||1} parte(s)`:'Teste viral · Encurtador'}</small>}<small>{j.state==='Falhou'?j.info:j.done?(j.done/1048576).toFixed(1)+' MB'+(j.total?' / '+(j.total/1048576).toFixed(1)+' MB':''):j.info||'Aguardando transferência'}</small></div><span className={'job-state '+(j.state==='Falhou'?'failed':'')}>{j.state}</span></div>)}</div>}</section>{!!state?.download_queue?.length&&<section className="white-panel"><div className="panel-actions"><div><h2>Próximos lotes</h2><p>Você pode iniciar um perfil agora no segundo slot; o download ativo continua normalmente. Os outros lotes aguardam.</p></div><span>{state.download_queue.length} na fila</span></div><div className="jobs">{state.download_queue.map((item,index)=><div className="job" key={item.id||index}><div className="job-icon"><Film/></div><div className="job-content"><strong>{item.profiles.length?item.profiles.map(profile=>'@'+profile).join(', '):'Novo perfil'} · {item.count} vídeo(s)</strong><small>{item.folder}</small></div><button className="button secondary" style={{padding:'8px 10px',fontSize:11,whiteSpace:'nowrap'}} disabled={pending||!item.id} title="Iniciar este perfil agora no segundo slot" onClick={async()=>{const result=await act('download-priority',{queue_id:item.id});if(result?.message)setNotice(result.message);}}><ChevronsUp size={15}/>Iniciar agora</button></div>)}</div></section>}</>}
    {tabView==='downloads'&&!!state?.job_history?.length&&<section className="white-panel"><div className="panel-actions"><div><h2>Histórico de lotes</h2><p>Lotes anteriores ficam separados do lote atual.</p></div><span>{state.job_history.length} lote(s)</span></div><div className="jobs">{state.job_history.map(h=><div className="job" key={h.id}><div className="job-content"><strong>{(h.origin==='instagram_extension'?'Instagram · extensão':'Lote anterior')+' · '+h.count+' vídeo(s)'}</strong><small>{(h.folder||'Destino não informado')+' · '+new Date(h.timestamp*1000).toLocaleString('pt-BR')}</small></div><span className="job-state">{h.completed+' concluído(s)'+(h.failed?' · '+h.failed+' falhou':'')}</span></div>)}</div></section>}
    {state&&(tabView==='mlabs'||tabView==='facebook-reels')&&<MlabsSection channel={tabView==='facebook-reels'?'facebook_page':'instagram'} isVisible={view===tabView} busy={busy} transfer={publisherTransfer} bulkTransfer={publisherBulkTransfer[tabView==='facebook-reels'?'facebook_page':'instagram']} onBulkTransferConsumed={token=>setPublisherBulkTransfer(current=>{const channel=tabView==='facebook-reels'?'facebook_page':'instagram';return current[channel]?.token===token?{...current,[channel]:undefined}:current})} onTransferConsumed={token=>setPublisherTransfer(current=>current?.token===token?undefined:current)}/>}
     {tabView==='calendar'&&<CalendarSection isVisible={view===tabView} onNavigate={navigate} onExploreSearch={exploreProfileSearch} onAddProfile={()=>{setNewProfileRequest(value=>value+1);navigate('accounts')}}/>}
    {tabView==='ads'&&<AdBuilder/>}
     {tabView==='settings'&&<div className="settings-grid"><section className="white-panel"><div className="panel-icon"><FolderOpen size={23}/></div><h2>Pasta principal</h2><p>Ao baixar, você também pode criar uma subpasta com o nome do nicho ou @perfil.</p><label className="field-label">Caminho da pasta<input value={prefFolder} onChange={e=>setPrefFolder(e.target.value)}/></label><div className="panel-actions"><button className="button secondary" disabled={busy} onClick={()=>chooseFolder(true)}><FolderOpen size={17}/>Escolher pasta</button><button className="button primary" disabled={busy||!prefFolder.trim()} onClick={async()=>{if(await act('settings',{pasta:prefFolder}))setNotice('Preferências salvas.');}}>Salvar</button></div></section><section className="white-panel"><div className="panel-icon"><Bookmark size={23}/></div><h2>Seus termos salvos</h2><p>Use o marcador ao lado da busca para guardar novos termos.</p><div className="term-list">{state?.settings.nichos.map(n=><span key={n}>{n}<button disabled={busy} aria-label={'Remover '+n} onClick={()=>act('settings',{nichos:state.settings.nichos.filter(x=>x!==n)})}><X size={14}/></button></span>)}</div></section><section className="white-panel"><div className="panel-icon"><Settings size={23}/></div><h2>Sessão do Instagram</h2><p>O Studio tenta usar primeiro a sessão local do Chrome/Edge via yt-dlp. Se o navegador bloquear o banco de cookies, você pode apontar um cookies.txt exportado localmente.</p><label className="field-label">cookies.txt<input value={cookiesFile} onChange={e=>setCookiesFile(e.target.value)} placeholder="Opcional · caminho do cookies.txt"/></label><div className="panel-actions"><button className="button secondary" disabled={busy} onClick={chooseCookies}><FolderOpen size={17}/>Selecionar cookies.txt</button>{cookiesFile&&<button className="text-button" disabled={busy} onClick={()=>setCookiesFile('')}>Limpar</button>}<button className="button primary" disabled={busy} onClick={async()=>{if(await act('settings',{instagram_cookies_file:cookiesFile}))setNotice('Sessão do Instagram salva.');}}>Salvar</button></div></section><section className="white-panel about-panel"><h2>Sobre as buscas</h2><p>As métricas e datas vêm da rede indicada nos resultados. As coleções ficam organizadas por aba: novas palavras-chave na mesma aba somam resultados, e uma nova aba começa outra coleção. Coleção, palavras-chave e histórico ficam guardados neste computador após reiniciar o Studio.</p><p>A busca pública pode limitar, repetir ou encerrar os resultados. Dados indisponíveis aparecem como “—”. Somente os downloads escolhidos e o histórico de arquivos concluídos são mantidos neste computador.</p><button className="button secondary" style={{marginTop:18}} disabled={busy} onClick={async()=>{setPending(true);try{await api("quit",{});setStopped(true);}catch(e){setNotice((e as Error).message);}finally{setPending(false);}}}>Encerrar Wallace Studio</button></section></div>}
     </div>)}
     {state&&mountedTabs.some(item=>editorSectionViews.includes(item))&&<div id="studio-panel-editor-workspace" className="workspace-tab-panel" hidden={!editorSectionViews.includes(view)}><Editor busy={busy} active={editorSectionViews.includes(view)} section={editorSectionViews.includes(view)?view as 'accounts'|'video-edit'|'rendering':'accounts'} onSectionChange={next=>navigate(next)} onNavigate={next=>navigate(next)} monitor={monitor} transfer={state.editor_transfer} createProfileRequest={newProfileRequest} recycleProfileRequest={recycleProfileRequest} folder={state.settings.pasta} onPublish={(profile,paths,platform)=>{void openPublisher(profile,paths,platform)}} onPublishMany={openPublisherMany}/></div>}
    </div>
    <footer className="status-footer" role="status">{state?.busy?<LoaderCircle size={15} className="spin"/>:<span className="status-dot"/>}<span>{footerStatus||'Conectando ao Python local…'}</span>{state?.busy&&<button onClick={()=>act('cancel')} className="text-button">Cancelar tarefa</button>}</footer>
   </div>
   {false&&(view==='explore'||view==='library')&&selected.size>0&&<div className="selection-bar"><div><span className="selection-icon"><CheckCheck size={19}/></span><strong>{selected.size} vídeo(s) selecionado(s)</strong><button className="text-button" onClick={()=>setSelected(new Set())}>Limpar seleção</button></div><button className="button primary" disabled={busy} onClick={()=>stageDownload()}><Download size={18}/>Baixar selecionados</button><button className="button primary" disabled={busy} onClick={()=>stageDownload(true)}><Film size={18}/>Baixar e levar ao editor</button></div>}
  </main>
  <dialog ref={dialog} onCancel={()=>setModal(false)} onClose={()=>setModal(false)} className="download-dialog"><div className="dialog-heading"><div className="panel-icon"><FolderOpen size={24}/></div><button className="icon-button" aria-label="Fechar" onClick={()=>setModal(false)}><X size={20}/></button></div><h2>Um lugar para seus vídeos.</h2><p>Organize os {selected.size} vídeo(s) selecionados antes de baixar.</p>{downloadPipeline&&<div className="notice">Este lote será adicionado à fila e começará quando os downloads anteriores terminarem.</div>}{notice&&<div className="notice" role="alert">{notice}</div>}<label className="field-label">Pasta principal<div className="folder-field"><input value={folder} onChange={e=>setFolder(e.target.value)}/><button className="button secondary" disabled={pending} onClick={()=>chooseFolder()} aria-label="Escolher pasta principal"><FolderOpen size={18}/></button></div></label><label className="checkbox-label"><input type="checkbox" checked={useSubfolder} onChange={e=>setUseSubfolder(e.target.checked)}/>Criar ou usar uma subpasta para este lote</label><label className="field-label">Nome do nicho ou @perfil<input disabled={!useSubfolder} value={subfolder} maxLength={100} onChange={e=>setSubfolder(e.target.value)} placeholder="Ex.: Receitas setembro"/></label><div className="destination-preview"><span>DESTINO DOS VÍDEOS</span><strong>{folder}{useSubfolder?' / '+subfolder:''}</strong></div><div className="panel-actions"><button className="button secondary" onClick={()=>setModal(false)}>Cancelar</button><button className="button primary" disabled={downloadDisabled||!folder.trim()||useSubfolder&&!subfolder.trim()} onClick={confirmDownload}><Download size={17}/>{downloadPipeline?'Colocar na fila':toEditor?'Baixar e levar ao editor':'Baixar nesta pasta'}</button></div></dialog>
 </div>;
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><ConfirmProvider><App/></ConfirmProvider></React.StrictMode>);
