import {useCallback,useEffect,useRef,useState} from 'react';
import {Activity,ArrowRight,RefreshCw} from 'lucide-react';
import './process-monitor.css';

export type RenderMonitorRow={
 id:string;profile:string;handle:string;count:number;total?:number;
 completed?:number;failed?:number;status:string;updated_at?:string|null;
 current?:{id?:string;index?:number;name?:string;state?:string;encoder?:string;preset?:string}|null;
 encoder?:string;preset?:string;
};
export type RenderMonitorActivity={
 render_queue:RenderMonitorRow[];active_slots:number;capacity:number;
 export_busy:boolean;jobs?:Array<{id:string;name:string;state:string;error?:string}>;
};
type MlabsActivity={batches?:Array<{id:string;handle:string;status:string;items?:Array<{status:string}>}>;
 running_batches?:string[]};
type DownloadMonitorJob={id:string;title?:string;state:string;done:number;total:number;info?:string};
export type ProcessMonitorState={
 activity:RenderMonitorActivity|null;mlabs:MlabsActivity|null;
 online:boolean;receivedAt:number;recentUntil:Record<string,number>;progressAt:Record<string,number>;
 hasActiveWork:boolean;
 refreshNow:()=>void;
};
const ongoing=(s:string)=>s==='Renderizando'||s==='Na fila'||s==='Pausado';
const finished=(s:string)=>!ongoing(s);
const parseTime=(value?:string|null)=>value?Date.parse(value):NaN;
export const rowIsStale=(row:RenderMonitorRow,now=Date.now(),progressAt?:number)=>
 row.status==='Renderizando'&&Number.isFinite(progressAt)&&now-(progressAt as number)>=20000;
export const progressValue=(row:RenderMonitorRow):number|null=>{
 const total=typeof row.total==='number'?row.total:row.count;
 const complete=row.completed;
 if(!Number.isFinite(total)||total<=0||typeof complete!=='number'||!Number.isFinite(complete))return null;
 return Math.min(100,Math.max(0,(complete/total)*100));
};
const safeActivity=(data:unknown):data is RenderMonitorActivity=>{
 if(!data||typeof data!=='object')return false;
 const input=data as Partial<RenderMonitorActivity>;
 return Array.isArray(input.render_queue)&&typeof input.active_slots==='number'&&typeof input.capacity==='number';
};
async function getJson(path:string,signal:AbortSignal){
 const response=await fetch(path,{credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json'},signal});
 if(!response.ok)throw new Error('HTTP '+response.status);
 return response.json() as Promise<unknown>;
}

export function useProcessMonitor(downloadJobs:DownloadMonitorJob[]=[]):ProcessMonitorState{
 const [data,setData]=useState<Omit<ProcessMonitorState,'refreshNow'>>({
   activity:null,mlabs:null,online:false,receivedAt:0,recentUntil:{},progressAt:{},hasActiveWork:false,
 });
 const [refreshSignal,setRefreshSignal]=useState(0);
 const refreshNow=useCallback(()=>setRefreshSignal(v=>v+1),[]);
 const timerRef=useRef<ReturnType<typeof setTimeout>|null>(null);
 const downloadJobsRef=useRef(downloadJobs);downloadJobsRef.current=downloadJobs;
 const progressRef=useRef(new Map<string,{signature:string;changedAt:number}>());
 const fastWorkRef=useRef(false);

 useEffect(()=>{
  let alive=true;
  let failures=0;
  let inFlight=false;
  const controller=new AbortController();
  const schedule=(delay:number)=>{
   if(!alive)return;
   if(timerRef.current)clearTimeout(timerRef.current);
   timerRef.current=setTimeout(()=>void poll(),delay);
  };
  const poll=async()=>{
   if(!alive||inFlight)return;
   if(document.hidden){schedule(fastWorkRef.current?1800:7000);return;}
   inFlight=true;
   try{
    const [editorResult,mlabsResult]=await Promise.allSettled([
     getJson('/api/editor/activity',controller.signal),
     getJson('/api/mlabs/activity',controller.signal),
    ]);
    if(editorResult.status!=='fulfilled'||!safeActivity(editorResult.value))
     throw new Error('Monitor do Editor indisponível');
    if(!alive)return;
    const incoming=editorResult.value;
    const mlabs=mlabsResult.status==='fulfilled'&&mlabsResult.value&&
      typeof mlabsResult.value==='object'?mlabsResult.value as MlabsActivity:null;
    failures=0;
    const current=Date.now();
    const activeRenders=incoming.render_queue.filter(row=>row.status==='Renderizando');
    const activeDownloads=downloadJobsRef.current.filter(job=>job.state==='Baixando'||job.state==='Teste viral');
    const runningBatches=(mlabs?.running_batches||[]).filter(Boolean);
    const nextProgress=new Map<string,{signature:string;changedAt:number}>();
    const progressAt:Record<string,number>={};
    const recordProgress=(key:string,signature:string)=>{
     const previous=progressRef.current.get(key);
     const changedAt=previous?.signature===signature?previous.changedAt:current;
     nextProgress.set(key,{signature,changedAt});progressAt[key]=changedAt;
    };
    for(const row of activeRenders){
     recordProgress('render:'+row.id,JSON.stringify([row.status,row.completed,row.total??row.count,row.current?.id,row.current?.index,row.current?.state]));
    }
    for(const job of activeDownloads){
     recordProgress('download:'+job.id,JSON.stringify([job.state,job.done,job.total,job.info]));
    }
    for(const id of runningBatches){
     const batch=mlabs?.batches?.find(item=>item.id===id);
     recordProgress('mlabs:'+id,JSON.stringify([batch?.status||'Em andamento']));
    }
    progressRef.current=nextProgress;
    const hasActiveWork=activeRenders.length>0||activeDownloads.length>0||runningBatches.length>0;
    const fastWork=activeRenders.length>0||activeDownloads.length>0;
    fastWorkRef.current=fastWork;
    setData(prev=>{
     const old=new Map((prev.activity?.render_queue||[]).map(row=>[row.id,row]));
     const rows=incoming.render_queue.map(row=>{
      const previous=old.get(row.id);
      if(!previous)return row;
      const previousAt=parseTime(previous.updated_at),nextAt=parseTime(row.updated_at);
      if(Number.isFinite(previousAt)&&(!Number.isFinite(nextAt)||nextAt<previousAt))return previous;
      return row;
     });
     const recentUntil=Object.fromEntries(Object.entries(prev.recentUntil).filter(([,until])=>until>current));
     for(const row of rows){
      const previous=old.get(row.id);
      if(previous&&ongoing(previous.status)&&finished(row.status))recentUntil[row.id]=current+8000;
     }
     return {activity:{...incoming,render_queue:rows},mlabs:mlabs||prev.mlabs,
       online:true,receivedAt:current,recentUntil,progressAt,hasActiveWork};
    });
    schedule(fastWork?1800:7000);
   }catch{
    if(!alive)return;
    failures+=1;
    setData(prev=>({...prev,online:false}));
    schedule(fastWorkRef.current?1800:Math.min(10000,1500*Math.pow(2,failures)));
   }finally{
    inFlight=false;
   }
  };
  const onVisible=()=>{if(!document.hidden){if(timerRef.current)clearTimeout(timerRef.current);void poll()}};
  document.addEventListener('visibilitychange',onVisible);
  void poll();
  return()=>{alive=false;controller.abort();if(timerRef.current)clearTimeout(timerRef.current);timerRef.current=null;document.removeEventListener('visibilitychange',onVisible)};
 },[refreshSignal]);
 return {...data,refreshNow};
}

type StudioJob={id:string;title?:string;state:string};
export function ProcessMonitorBadge({monitor,jobs,onNavigate}:{
 monitor:ProcessMonitorState;jobs:StudioJob[];onNavigate:(view:string)=>void;
}){
 const [localNow,setLocalNow]=useState(()=>Date.now());
 const render=monitor.activity?.render_queue||[];
 const activeRenders=render.filter(item=>item.status==='Renderizando');
 const queued=render.filter(item=>item.status==='Na fila');
 const activeDownloads=jobs.filter(item=>item.state==='Baixando'||item.state==='Teste viral');
 const runningMlabs=new Set(monitor.mlabs?.running_batches||[]);
 const mlabs=monitor.mlabs?.batches?.filter(x=>runningMlabs.has(x.id))||[];
 const mlabsAttention=(monitor.mlabs?.batches||[]).filter(batch=>
  batch.status.startsWith('Pausado')||batch.status==='Falhou'||batch.status==='Concluído com falhas'||
  (batch.items||[]).some(item=>item.status==='Conferir resultado'||item.status.startsWith('Falhou:'))
 );
 const activeCount=activeRenders.length+activeDownloads.length+mlabs.length;
 useEffect(()=>{
  if(!activeCount)return;
  setLocalNow(Date.now());
  const timer=window.setInterval(()=>setLocalNow(Date.now()),1000);
  return()=>window.clearInterval(timer);
 },[activeCount>0]);
 const activeProgressAt=[
  ...activeRenders.map(row=>monitor.progressAt['render:'+row.id]),
  ...activeDownloads.map(row=>monitor.progressAt['download:'+row.id]),
  ...mlabs.map(row=>monitor.progressAt['mlabs:'+row.id]),
 ].filter((value):value is number=>typeof value==='number'&&Number.isFinite(value));
 const staleProgress=monitor.online&&monitor.hasActiveWork?activeProgressAt.filter(value=>localNow-value>=20000):[];
 const stale=staleProgress.length>0;
 const status=!monitor.online?'offline':stale?'stale':mlabsAttention.length?'attention':'online';
 const staleSeconds=stale?Math.floor((localNow-Math.min(...staleProgress))/1000):0;
 const items=[
  ...mlabsAttention.map(row=>({id:'attention-'+row.id,label:row.handle||'mLabs',detail:'Precisa conferir · '+row.status,view:'mlabs'})),
  ...activeRenders.map(row=>({id:'render-'+row.id,label:row.handle||'Renderização',detail:'Editor · '+(row.completed??'—')+' de '+(row.total??row.count)+' concluídos',view:'editor'})),
  ...activeDownloads.map(row=>({id:'download-'+row.id,label:row.title||'Download',detail:'Downloads · '+row.state,view:'downloads'})),
  ...mlabs.map(row=>({id:'mlabs-'+row.id,label:row.handle||'mLabs',detail:'Publicação · '+row.status,view:'mlabs'})),
  ...queued.map(row=>({id:'queued-'+row.id,label:row.handle||'Na fila',detail:'Editor · aguardando',view:'editor'})),
 ].slice(0,5);
 const summary=!monitor.online?'Backend desconectado':stale?'Sem atualização há '+staleSeconds+' s':mlabsAttention.length?`mLabs · ${mlabsAttention.length} lote(s) para conferir`:`Python conectado · ${activeCount} tarefas ativas`;
 return <details className={'studio-process-indicator '+status}>
   <summary><span className="studio-process-indicator-dot"/><span>{summary}</span><Activity size={14}/></summary>
   <div className="studio-process-popover">
    <div className="studio-process-popover-head"><strong>{mlabsAttention.length?'Processos e itens para conferir':'Processos reais'}</strong><button type="button" onClick={monitor.refreshNow} title="Atualizar" aria-label="Atualizar monitor"><RefreshCw size={15}/></button></div>
    {!monitor.online?<p>Sem conexão ao monitor do Studio.</p>:items.length===0?<p>Nenhuma tarefa em execução.</p>:items.map(item=><button type="button" key={item.id} className={'studio-process-popover-row '+(item.id.startsWith('attention-')?'needs-attention':'')} onClick={()=>onNavigate(item.view)}><span><strong>{item.label}</strong><small>{item.detail}</small></span><ArrowRight size={14}/></button>)}
    {stale&&<p className="studio-process-stale-note">Sem atualização há {staleSeconds} s. Confira o Editor antes de qualquer ação.</p>}
   </div>
 </details>;
}
