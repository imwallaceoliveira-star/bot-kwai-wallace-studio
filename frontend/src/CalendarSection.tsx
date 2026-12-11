import {useEffect,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {Archive,AtSign,CalendarDays,ChevronLeft,ChevronRight,Clock3,ExternalLink,Library,PlayCircle,Plus,RefreshCw,Search,Square,Trash2,X} from 'lucide-react';
import {useConfirm} from './ConfirmDialog';
import {deriveCalendarScheduleDays,isCalendarDateVerified,isCalendarSyncFresh,rememberCalendarScheduleSource} from './api/calendarCoverage';
import {getUnconfirmedPlannerProfiles,isPlannerProfileAutoEligible} from './api/plannerProfiles';
import {usePlannerTarget} from './api/plannerTarget';
import {readRadarProduction,RADAR_PRODUCTION_EVENT,type RadarProduction} from './radar-pending-queue';
import CoverageBasketCollector from './CoverageBasketCollector';
import MultiProfileBatch from './MultiProfileBatch';
import {isProductionActive,PRODUCTION_ACTIVE_EVENT,readProductionOverrides,type ProductionOverrides} from './productionProfiles';
import {getMlabsAccessIssue,type MlabsAccessMap} from './api/mlabsAccess';
import './calendar.css';

type Item={id:string;status:string};
type Network='instagram'|'facebook_page';
type NetworkFilter='all'|Network;
type Batch={
 id:string;
 handle:string;
 status:string;
	network?:Network;
 publish_at?:string;
 publish_mode?:string;
 items:Item[];
};
type Profile={id:string;name:string;handle:string;created_at?:string;platform?:Network;production_active?:boolean;archived?:boolean;expires_on?:string;niche?:string|null};
type ExternalSchedule={handle:string;network?:Network;day:string;count:number;times:string[];synced_at:string};
type ScheduleDay={handle:string;day:string};
type SyncMeta={synced_at?:string;status?:string;error?:string;start_day?:string;end_day?:string;fresh?:boolean};
type SyncAll={running:boolean;total:number;completed:number;succeeded:number;failed:number;cancel_requested?:boolean;cancelled?:boolean;remaining?:number;active_profiles?:{handle:string;waiting?:boolean}[];errors?:{handle:string;error:string}[]};
type State={
 profiles:Profile[];
 batches:Batch[];
 running_batches:string[];
 running_count:number;
 max_parallel:number;
 external_schedule:ExternalSchedule[];
 confirmed_days?:ScheduleDay[];
 reserved_days?:ScheduleDay[];
 schedule_sync:Record<string,SyncMeta>;
 access_status?:MlabsAccessMap;
 sync_all?:SyncAll;
};
type Event={
 id:string;
 batch:string;
 handle:string;
 at:string;
 date:Date;
 day:string;
 time:string;
 itemStatus:string;
 batchStatus:string;
 running:boolean;
	network:Network;
 external?:boolean;
};
type Props={isVisible?:boolean;onNavigate:(view:string)=>void;onExploreSearch:(query:string)=>void;onAddProfile:()=>void};

const emptyState:State={profiles:[],batches:[],running_batches:[],running_count:0,max_parallel:3,external_schedule:[],schedule_sync:{},sync_all:{running:false,total:0,completed:0,succeeded:0,failed:0,active_profiles:[],errors:[]}};

function normHandle(value:string){return '@'+String(value||'').replace(/^@/,'').trim().toLowerCase();}
function safeHandle(value:string){return /^[A-Za-z0-9._]{1,30}$/.test(String(value||'').replace(/^@/,''));}
function dateKey(d:Date){return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');}
function parseLocal(value:string){
 const m=value.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/);
 if(!m)return null;
 const d=new Date(Number(m[1]),Number(m[2])-1,Number(m[3]),Number(m[4]),Number(m[5]),0,0);
 return Number.isNaN(d.getTime())?null:d;
}
function isFutureEvent(event:Event,now:number){
 // Calendar and Overview classify schedules by day. mLabs often supplies only
 // a daily count, so filtering local events by clock time would make the two
 // screens disagree for the current day.
 return event.day>=dateKey(new Date(now));
}
function brDate(d:Date){return d.toLocaleDateString('pt-BR',{day:'2-digit',month:'2-digit'});}
function brDateFull(d:Date){return d.toLocaleDateString('pt-BR',{day:'2-digit',month:'short'}).replace('.','');}
function createdDay(value?:string){return typeof value==='string'&&/^\d{4}-\d{2}-\d{2}/.test(value)?value.slice(0,10):'';}
function createdLabel(value?:string){
 const match=typeof value==='string'&&value.match(/^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/);
 if(!match)return 'Data de cadastro indisponível';
 const date=new Date(Number(match[1]),Number(match[2])-1,Number(match[3]),Number(match[4]||0),Number(match[5]||0));
 return 'Adicionado '+date.toLocaleDateString('pt-BR',{day:'2-digit',month:'2-digit',year:'numeric'})+(match[4]?' · '+date.toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit'}):'');
}
function monthTitle(d:Date){return d.toLocaleDateString('pt-BR',{month:'long',year:'numeric'});}
function statusIsReview(value:string){return value.toLowerCase().includes('conferir resultado');}
function statusIsQueued(value:string){return value.toLowerCase()==='na fila';}
function statusIsScheduled(value:string){return value.toLowerCase().includes('agendado na mlabs');}
function statusIsSending(value:string){const s=value.toLowerCase();return s.includes('enviando')||s.includes('processando');}
function statusIsIgnored(value:string){return ['falhou','cancelado','cancelada'].includes(String(value||'').trim().toLocaleLowerCase());}
function networkLabel(network:Network){return network==='facebook_page'?'Facebook Página':'Instagram';}
function networkShort(network:Network){return network==='facebook_page'?'FB':'IG';}
function networkClass(network:Network){return network==='facebook_page'?'facebook':'instagram';}
function profileNetwork(state:State,handle:string):Network{
 return state.profiles.find(profile=>normHandle(profile.handle)===handle)?.platform||'instagram';
}
function batchNetwork(state:State,batch:Batch):Network{
 return batch.network||profileNetwork(state,normHandle(batch.handle));
}
function batchTone(batch:Batch,running:boolean){
 const review=batch.items.filter(i=>statusIsReview(i.status)).length;
 const queued=batch.items.filter(i=>statusIsQueued(i.status)).length;
 const scheduled=batch.items.filter(i=>statusIsScheduled(i.status)).length;
 if(review)return {label:'Conferir',tone:'review'};
 if(running)return {label:'Rodando',tone:'running'};
 if(batch.status==='Aguardando vaga')return {label:'Na fila',tone:'queued'};
 if(queued)return {label:'Pausado',tone:'paused'};
 if(scheduled||batch.status.toLowerCase().includes('concluído'))return {label:'Agendado',tone:'scheduled'};
 return {label:batch.status||'Aguardando',tone:'neutral'};
}

function buildEvents(state:State){
 const out:Event[]=[];
 const syncByHandle=new Map(Object.entries(state.schedule_sync||{}).map(([handle,meta])=>[normHandle(handle),meta]));
 for(const batch of state.batches){
   if(batch.publish_mode!=='scheduled'||!batch.publish_at||statusIsIgnored(batch.status))continue;
  let slots:unknown=[];
  try{slots=JSON.parse(batch.publish_at)}catch{continue}
  if(!Array.isArray(slots))continue;
  slots.forEach((slot,index)=>{
   if(typeof slot!=='string')return;
   const date=parseLocal(slot);
   if(!date)return;
   const item=batch.items[index];
    const itemStatus=item?.status||batch.status;
    if(statusIsIgnored(itemStatus))return;
   const handle=normHandle(batch.handle);
   const network=batch.network||profileNetwork(state,handle);
   const day=slot.slice(0,10);
   const sync=syncByHandle.get(handle);
   const inRealCoverage=sync?.status==='ok'&&!!sync.start_day&&!!sync.end_day&&day>=sync.start_day&&day<=sync.end_day;
   const alreadyOnMlabs=statusIsScheduled(itemStatus)||itemStatus.toLowerCase().includes('conferido por você');
   if(inRealCoverage&&alreadyOnMlabs)return;
   out.push({
    id:batch.id+':'+index,
    batch:batch.id,
    handle,
    at:slot,
    date,
    day,
    time:slot.slice(11,16),
    itemStatus,
    batchStatus:batch.status,
    running:state.running_batches.includes(batch.id),
    network,
   });
  });
 }

 for(const external of state.external_schedule||[]){
  const handle=normHandle(external.handle);
  const sync=syncByHandle.get(handle);
  // A failed account sync can leave cached rows in older API responses. Match
  // Overview by accepting only rows inside a successful sync's declared range.
  if(sync?.status!=='ok'||!sync.start_day||!sync.end_day||external.day<sync.start_day||external.day>sync.end_day)continue;
  const network=external.network||profileNetwork(state,handle);
  const count=Math.max(0,external.count||0);
  if(!count)continue;
  const times=(external.times||[]).filter(t=>/^\d{2}:\d{2}$/.test(t));
  for(let index=0;index<count;index++){
   const time=times.length?times[index%times.length]:'';
   // mLabs often provides occupancy counts without per-post times; don't invent noon.
   const at=external.day+'T'+(time||'23:59');
   const date=parseLocal(at);
   if(!date)continue;
   out.push({
    id:'external:'+handle+':'+external.day+':'+index,
    batch:'external',
    handle,
    at,
    date,
    day:external.day,
    time,
    itemStatus:'Agendado na mLabs (sincronizado)',
    batchStatus:'mLabs real',
    running:false,
    network,
    external:true,
   });
  }
 }
 return out.sort((a,b)=>a.date.getTime()-b.date.getTime());
}

function startOfCalendar(month:Date){
 const first=new Date(month.getFullYear(),month.getMonth(),1);
 const mondayIndex=(first.getDay()+6)%7;
 const start=new Date(first);
 start.setDate(first.getDate()-mondayIndex);
 start.setHours(12,0,0,0);
 return start;
}

function suggestedExploreQuery(profile:Profile){
 const identity=(profile.name+' '+profile.handle).replace(/([a-z])([A-Z])/g,'$1 $2').toLocaleLowerCase();
 if(/carminha/.test(identity))return 'carminha av brasil';
 const ignored=new Set(['central','oficial','oficials','cenas','novela','novelas','reels','videos','video','perfil','fanpage','tv','blog','real','do','da','de','dos','das','e']);
 const tokens=identity.normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/^@/,'').replace(/[^a-z0-9]+/g,' ').trim().split(/\s+/).filter(token=>token&&!ignored.has(token));
 return [...new Set(tokens)].slice(0,4).join(' ')||profile.handle.replace(/^@/,'');
}

export default function CalendarSection({onNavigate,onExploreSearch,onAddProfile,isVisible=true}:Props){
 const confirm=useConfirm();
 const [state,setState]=useState<State>(emptyState);
 const [productionOverrides,setProductionOverrides]=useState<ProductionOverrides>(readProductionOverrides);
 const [radarProductionRows,setRadarProductionRows]=useState<RadarProduction[]>(()=>readRadarProduction());
 const [collectorOpen,setCollectorOpen]=useState(false);
 const [collectorIds,setCollectorIds]=useState<string[]>([]);
 const [collectorDate,setCollectorDate]=useState(()=>{const tomorrow=new Date();tomorrow.setDate(tomorrow.getDate()+1);return dateKey(tomorrow)});
 const [batchOpen,setBatchOpen]=useState(false);
 const [batchSeed,setBatchSeed]=useState<string[]>([]);
 const [batchDate,setBatchDate]=useState<string|null>(null);
 const [plannerTarget,setPlannerTarget]=usePlannerTarget();
 const [selectedPlannerIds,setSelectedPlannerIds]=useState<Set<string>>(()=>new Set());
 const networkMetadataRef=useRef<{byId:Map<string,Network>;byHandle:Map<string,Network>}|null>(null);
 const calendarRequestRef=useRef<AbortController|null>(null);
 const [month,setMonth]=useState(()=>new Date(new Date().getFullYear(),new Date().getMonth(),1));
 const [selectedDay,setSelectedDay]=useState(()=>dateKey(new Date()));
 const [profileFilter,setProfileFilter]=useState('all');
 const [networkFilter,setNetworkFilter]=useState<NetworkFilter>('all');
 const [showPastDays,setShowPastDays]=useState(false);
 const [query,setQuery]=useState(()=>{try{const v=sessionStorage.getItem('wallace-calendar-prefilter');sessionStorage.removeItem('wallace-calendar-prefilter');return v||''}catch{return ''}});
 const [onlyUnscheduled,setOnlyUnscheduled]=useState(false);
 const [addedFilter,setAddedFilter]=useState('all');
 const [addedOn,setAddedOn]=useState(()=>dateKey(new Date()));
 const [addedFrom,setAddedFrom]=useState(()=>dateKey(new Date()));
 const [addedTo,setAddedTo]=useState(()=>dateKey(new Date()));
 const [error,setError]=useState('');
 const [opening,setOpening]=useState('');
 const [syncingProfile,setSyncingProfile]=useState('');
 const [startingSyncAll,setStartingSyncAll]=useState(false);
 const [stoppingSyncAll,setStoppingSyncAll]=useState(false);
 const [deleting,setDeleting]=useState('');
 const [archiving,setArchiving]=useState('');
 const [refreshing,setRefreshing]=useState(false);
 const [dayOpen,setDayOpen]=useState(false);
 const [showBlockedProfiles,setShowBlockedProfiles]=useState(false);

 const scheduleSyncByHandle=useMemo(()=>new Map(Object.entries(state.schedule_sync||{}).map(([handle,meta])=>[normHandle(handle),meta])),[state.schedule_sync]);
 const plannerMaxDate=useMemo(()=>{const last=new Date();last.setDate(last.getDate()+6);return dateKey(last)},[]);

 useEffect(()=>setSelectedPlannerIds(new Set()),[plannerTarget]);

 useEffect(()=>{
  const refresh=()=>setProductionOverrides(readProductionOverrides());
  const changed=(event:globalThis.Event)=>{
   const detail=(event as CustomEvent<ProductionOverrides>).detail;
   setProductionOverrides(detail&&typeof detail==='object'?detail:readProductionOverrides());
  };
  window.addEventListener('storage',refresh);
  window.addEventListener(PRODUCTION_ACTIVE_EVENT,changed);
  return()=>{window.removeEventListener('storage',refresh);window.removeEventListener(PRODUCTION_ACTIVE_EVENT,changed)};
 },[]);

 useEffect(()=>{
  const refresh=()=>setRadarProductionRows(readRadarProduction());
  const changed=(event:globalThis.Event)=>{
   const rows=(event as unknown as CustomEvent<RadarProduction[]>).detail;
   setRadarProductionRows(Array.isArray(rows)?rows:readRadarProduction());
  };
  window.addEventListener('storage',refresh);
  window.addEventListener(RADAR_PRODUCTION_EVENT,changed);
  return()=>{window.removeEventListener('storage',refresh);window.removeEventListener(RADAR_PRODUCTION_EVENT,changed)};
 },[]);

 async function readNetworkMetadata(signal?:AbortSignal){
  if(networkMetadataRef.current)return networkMetadataRef.current;
  try{
    const response=await fetch('/api/editor/catalog',{signal});
   if(!response.ok)return null;
   const catalog=await response.json();
   const byId=new Map<string,Network>();
   const byHandle=new Map<string,Network>();
   for(const profile of (catalog.profiles||[]) as Profile[]){
    const network=profile.platform==='facebook_page'?'facebook_page':'instagram';
    if(profile.id)byId.set(profile.id,network);
    if(profile.handle)byHandle.set(normHandle(profile.handle),network);
   }
   networkMetadataRef.current={byId,byHandle};
   return networkMetadataRef.current;
   }catch(error){
    if((error as Error).name==='AbortError')throw error;
    return null;
   }
 }

 async function load(showIndicator=true){
  // A background refresh must never cancel a manual refresh (or leave its
  // spinner stuck). Manual refreshes are allowed to supersede a stale poll.
  if(calendarRequestRef.current&&!showIndicator)return;
  calendarRequestRef.current?.abort();
  const controller=new AbortController();
  calendarRequestRef.current=controller;
  if(showIndicator)setRefreshing(true);
  try{
    const r=await fetch('/api/mlabs/calendar?fresh='+Date.now(),{credentials:'same-origin',cache:'no-store',signal:controller.signal});
   if(r.ok){
    const data=await r.json();
    if(!data.access_status){
     try{
       const accessResponse=await fetch('/api/mlabs/state?fresh='+Date.now(),{credentials:'same-origin',cache:'no-store',signal:controller.signal});
      if(accessResponse.ok){const mlabs=await accessResponse.json();data.access_status=mlabs.access_status||{}}
      }catch(error){
       if((error as Error).name==='AbortError')throw error;
      }
    }
    rememberCalendarScheduleSource(data);
    Object.assign(data,deriveCalendarScheduleDays(data));
    if((data.profiles||[]).some((profile:Profile)=>!profile.platform)||(data.batches||[]).some((batch:Batch)=>!batch.network)||(data.external_schedule||[]).some((entry:ExternalSchedule)=>!entry.network)){
      const metadata=await readNetworkMetadata(controller.signal);
     if(metadata){
      data.profiles=(data.profiles||[]).map((profile:Profile)=>({...profile,platform:profile.platform||metadata.byId.get(profile.id)||metadata.byHandle.get(normHandle(profile.handle))||'instagram'}));
      data.batches=(data.batches||[]).map((batch:Batch)=>({...batch,network:batch.network||metadata.byHandle.get(normHandle(batch.handle))||'instagram'}));
      data.external_schedule=(data.external_schedule||[]).map((entry:ExternalSchedule)=>({...entry,network:entry.network||metadata.byHandle.get(normHandle(entry.handle))||'instagram'}));
     }
    }
    setState(data);
    setError('');
    return;
   }
   const [mlabsResponse,editorResponse]=await Promise.all([
      fetch('/api/mlabs/state?fresh='+Date.now(),{signal:controller.signal}),
      fetch('/api/editor/catalog',{signal:controller.signal}),
   ]);
   const mlabs=await mlabsResponse.json();
   const editor=await editorResponse.json();
   if(!mlabsResponse.ok)throw Error(mlabs.error||'Não foi possível carregar o calendário.');
   if(!editorResponse.ok)throw Error(editor.error||'Não foi possível carregar os perfis.');
   setState({
    profiles:(editor.profiles||[]).filter((p:Profile&{archived?:boolean})=>!p.archived).map((p:Profile)=>({id:p.id,name:p.name||p.handle,handle:p.handle,created_at:p.created_at,platform:p.platform||'instagram'})),
    batches:mlabs.batches||[],
    running_batches:mlabs.running_batches||[],
    running_count:mlabs.running_count||0,
    max_parallel:mlabs.max_parallel||3,
    external_schedule:mlabs.external_schedule||[],
    schedule_sync:mlabs.schedule_sync||{},
    access_status:mlabs.access_status||{},
    sync_all:mlabs.sync_all||emptyState.sync_all,
   });
   setError('');
  }catch(e){
   if((e as Error).name!=='AbortError')setError((e as Error).message);
  }
  finally{
   if(calendarRequestRef.current===controller){
    calendarRequestRef.current=null;
    if(showIndicator)setRefreshing(false);
   }
  }
 }

 useEffect(()=>{
  if(!isVisible)return;
  let live=true;let timer:ReturnType<typeof setTimeout>;
  const poll=async()=>{if(live){await load(false);if(live)timer=setTimeout(poll,15000)}};
  void poll();
   return()=>{live=false;clearTimeout(timer);calendarRequestRef.current?.abort()};
 },[isVisible]);
 const reservedPlannerHandles=useMemo(()=>new Set((state.reserved_days||[]).filter(row=>row.day===plannerTarget).map(row=>normHandle(row.handle))),[state.reserved_days,plannerTarget]);
 const confirmedPlannerHandles=useMemo(()=>new Set((state.confirmed_days||[]).filter(row=>row.day===plannerTarget).map(row=>normHandle(row.handle))),[state.confirmed_days,plannerTarget]);
 const events=useMemo(()=>buildEvents(state),[state]);
 const now=Date.now();
 const filteredEvents=useMemo(()=>events.filter(e=>(networkFilter==='all'||e.network===networkFilter)&&(profileFilter==='all'||e.handle===profileFilter)),[events,networkFilter,profileFilter]);
 const futureEvents=filteredEvents.filter(e=>isFutureEvent(e,now));
 const futureHandles=new Set(futureEvents.map(e=>e.handle+'|'+e.network));
 const coverageEnd=futureEvents.length?futureEvents[futureEvents.length-1].date:null;
 const reviewCount=state.batches.filter(b=>networkFilter==='all'||batchNetwork(state,b)===networkFilter).reduce((n,b)=>n+b.items.filter(i=>statusIsReview(i.status)).length,0);
 const networkProfiles=state.profiles.filter(p=>networkFilter==='all'||(p.platform||'instagram')===networkFilter);
 const visibleActivityBatches=state.batches.filter(b=>networkFilter==='all'||batchNetwork(state,b)===networkFilter);
 const syncState=state.sync_all||emptyState.sync_all!;

 const days=useMemo(()=>{
  const start=startOfCalendar(month);
  return Array.from({length:42},(_,i)=>{
   const d=new Date(start);
   d.setDate(start.getDate()+i);
   return d;
  });
 },[month]);

 const eventsByDay=useMemo(()=>{
  const map=new Map<string,Event[]>();
  const today=dateKey(new Date());
  const visibleEvents=showPastDays?filteredEvents:filteredEvents.filter(e=>e.day>=today);
  for(const e of visibleEvents){
   if(!map.has(e.day))map.set(e.day,[]);
   map.get(e.day)!.push(e);
  }
  return map;
 },[filteredEvents,showPastDays]);

 const selectedEvents=eventsByDay.get(selectedDay)||[];
 const selectedProfiles=[...selectedEvents.reduce((map,e)=>{const key=e.handle+'|'+e.network;const arr=map.get(key)||[];arr.push(e);map.set(key,arr);return map;},new Map<string,Event[]>()).entries()];

 const allProfileRows=useMemo(()=>{
  const rows=state.profiles.filter(p=>networkFilter==='all'||(p.platform||'instagram')===networkFilter).map(p=>{
   const handle=normHandle(p.handle);
   const all=events.filter(e=>e.handle===handle&&e.network===(p.platform||'instagram'));
   const future=all.filter(e=>isFutureEvent(e,now));
   const canonicalFutureDays=Array.isArray(state.reserved_days)
    ?[...new Set(state.reserved_days.filter(row=>normHandle(row.handle)===handle&&row.day>=dateKey(new Date(now))).map(row=>row.day))].sort()
    :null;
   const hasFuture=canonicalFutureDays?canonicalFutureDays.length>0:future.length>0;
   const next=future[0]?.date||(canonicalFutureDays?.[0]?parseLocal(canonicalFutureDays[0]+'T23:59'):null);
   const lastFutureDay=canonicalFutureDays?.[canonicalFutureDays.length-1];
   const until=hasFuture?(lastFutureDay?parseLocal(lastFutureDay+'T23:59'):future[future.length-1]?.date||null):null;
   const todayCount=all.filter(e=>e.day===dateKey(new Date())).length;
   const created=createdDay(p.created_at);
    const sync=scheduleSyncByHandle.get(handle);
    const coverageCurrent=isCalendarDateVerified(sync,dateKey(new Date()));
   const accessIssue=getMlabsAccessIssue(p,state.access_status);
   return {...p,handle,all,future,next,until,todayCount,created,coverageCurrent,hasFuture,accessBlocked:accessIssue.blocked,accessReason:accessIssue.reason};
  }).filter(p=>{
   const match=(p.handle+' '+p.name).toLowerCase().includes(query.trim().toLowerCase());
   const dateMatch=addedFilter==='today'?p.created===dateKey(new Date()):
    addedFilter==='last7'?!!p.created&&p.created>=dateKey(new Date(Date.now()-6*86400000)):
    addedFilter==='date'?p.created===addedOn:
    addedFilter==='range'?!!p.created&&(!addedFrom||p.created>=addedFrom)&&(!addedTo||p.created<=addedTo):
    addedFilter==='unknown'?!p.created:true;
    return match&&dateMatch;
  });
  return rows.sort((a,b)=>{
   if(['today','last7','date','range'].includes(addedFilter))return (b.created_at||'').localeCompare(a.created_at||'');
   if(a.hasFuture&&!b.hasFuture)return -1;
   if(!a.hasFuture&&b.hasFuture)return 1;
   return (a.until?.getTime()||0)-(b.until?.getTime()||0);
  });
 },[state.profiles,state.access_status,events,query,now,addedFilter,addedOn,addedFrom,addedTo,networkFilter,scheduleSyncByHandle]);
 const blockedPlannerProfiles=useMemo(()=>state.profiles.filter(profile=>isProductionActive(profile,productionOverrides)&&getMlabsAccessIssue(profile,state.access_status).blocked),[state.profiles,state.access_status,productionOverrides]);
 const profileRows=useMemo(()=>allProfileRows.filter(p=>(showBlockedProfiles||!p.accessBlocked)&&(!onlyUnscheduled||(p.coverageCurrent&&!p.hasFuture))),[allProfileRows,onlyUnscheduled,showBlockedProfiles]);
 const activePlannerProfiles=useMemo(()=>state.profiles.filter(profile=>isProductionActive(profile,productionOverrides)&&!getMlabsAccessIssue(profile,state.access_status).blocked),[state.profiles,state.access_status,productionOverrides]);
 const blockedPlannerIds=useMemo(()=>new Set(radarProductionRows.filter(row=>activePlannerProfiles.some(profile=>profile.id===row.profile)).map(row=>row.profile)),[radarProductionRows,activePlannerProfiles]);
 const plannerCandidates=useMemo(()=>getUnconfirmedPlannerProfiles(
  activePlannerProfiles,plannerTarget,state.schedule_sync,reservedPlannerHandles,confirmedPlannerHandles,blockedPlannerIds,
 ),[activePlannerProfiles,plannerTarget,state.schedule_sync,reservedPlannerHandles,confirmedPlannerHandles,blockedPlannerIds]);
 const plannerAutoCandidates=useMemo(()=>plannerCandidates.filter(profile=>isPlannerProfileAutoEligible(profile,plannerTarget)),[plannerCandidates,plannerTarget]);
 const plannerCandidateIds=useMemo(()=>new Set(plannerCandidates.map(profile=>profile.id)),[plannerCandidates]);
 const selectedPlannerProfiles=useMemo(()=>plannerCandidates.filter(profile=>selectedPlannerIds.has(profile.id)),[plannerCandidates,selectedPlannerIds]);
 const plannerUnverifiedCount=activePlannerProfiles.filter(profile=>
  !isCalendarDateVerified(scheduleSyncByHandle.get(normHandle(profile.handle)),plannerTarget)
 ).length;
 useEffect(()=>setSelectedPlannerIds(current=>{
  const next=new Set([...current].filter(id=>plannerCandidateIds.has(id)));
  return next.size===current.size?current:next;
 }),[plannerCandidateIds]);
 function selectPlannerProfiles(ids:string[]){setSelectedPlannerIds(new Set(ids))}
 function openPlannerCollector(){
  const ids=selectedPlannerProfiles.map(profile=>profile.id);
  if(!ids.length)return;
  setCollectorIds(ids);setCollectorDate(plannerTarget);setCollectorOpen(true);
 }
 function openPlannerBatch(){
  const ids=selectedPlannerProfiles.map(profile=>profile.id);
  if(!ids.length)return;
  setBatchSeed(ids);setBatchDate(plannerTarget);setBatchOpen(true);
 }
  const unverifiedProfileCount=state.profiles.filter(p=>(networkFilter==='all'||(p.platform||'instagram')===networkFilter)&&isProductionActive(p,productionOverrides)&&!isCalendarDateVerified(scheduleSyncByHandle.get(normHandle(p.handle)),dateKey(new Date()))).length;

 async function openMlabs(profile:string){
  setOpening(profile);setError('');
  try{
   const r=await fetch('/api/mlabs/open-account',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile})});
   const data=await r.json();
   if(!r.ok)throw Error(data.error||'Não foi possível abrir a mLabs.');
  }catch(e){setError((e as Error).message)}
  finally{setOpening('')}
 }

 async function syncProfile(profile:string){
  setSyncingProfile(profile);setError('');
  try{
   const r=await fetch('/api/mlabs/sync-calendar',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile,months:3})});
   const data=await r.json();
   if(!r.ok)throw Error(data.error||'Não foi possível sincronizar a agenda real.');
   await load();
  }catch(e){setError((e as Error).message)}
  finally{setSyncingProfile('')}
 }

 async function syncAllProfiles(){
  if(state.sync_all?.running||startingSyncAll||syncingProfile)return;
  setStartingSyncAll(true);setError('');
  try{
   const r=await fetch('/api/mlabs/sync-calendar-all',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({months:3})});
   const data=await r.json();
   if(!r.ok)throw Error(data.error||'Não foi possível sincronizar as agendas.');
   setState(current=>({...current,sync_all:data.sync_all||current.sync_all}));
   await load();
  }catch(e){setError((e as Error).message)}
  finally{setStartingSyncAll(false)}
 }

 async function stopSyncAll(){
  if(!syncState?.running||syncState.cancel_requested||stoppingSyncAll)return;
  setStoppingSyncAll(true);setError('');
  try{
   const r=await fetch('/api/mlabs/stop-sync-calendar-all',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({})});
   const data=await r.json();
   if(!r.ok)throw Error(data.error||'Não foi possível parar a sincronização.');
   setState(current=>({...current,sync_all:data.sync_all||current.sync_all}));
   await load(false);
  }catch(e){setError((e as Error).message)}
  finally{setStoppingSyncAll(false)}
 }

 async function deleteProfile(profile:{id:string;handle:string;future:Event[]}){
  const futureCount=profile.future.length;
  const warning=futureCount
   ? `Há ${futureCount} Reel(s) futuro(s) registrado(s) para este perfil. Remover o cadastro do Studio NÃO cancela publicações que já tenham sido enviadas para a mLabs.`
   : 'O perfil sairá do Studio, das seleções e das cestas salvas. Os arquivos de vídeo no computador serão preservados.';
  const ok=await confirm({
   title:`Excluir ${profile.handle} do Studio?`,
   message:`${warning} Confirme somente se este é realmente o perfil vendido.`,
   confirmLabel:`Excluir ${profile.handle}`,
   danger:true,
  });
  if(!ok)return;
  setDeleting(profile.id);setError('');
  try{
   const r=await fetch('/api/editor/delete-profile',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile:profile.id})});
   const data=await r.json();
   if(!r.ok)throw Error(data.error||'Não foi possível excluir o perfil.');
   if(profileFilter===profile.handle)setProfileFilter('all');
   await load();
  }catch(e){setError((e as Error).message)}
  finally{setDeleting('')}
 }

 async function archiveProfile(profile:{id:string;handle:string;future:Event[]}){
  const futureCount=profile.future.length;
  const ok=await confirm({
   title:`Arquivar ${profile.handle}?`,
   message:futureCount
    ? `${profile.handle} tem ${futureCount} Reel(s) futuro(s) no calendário. O perfil será retirado das seleções de produção e planejamento; os agendamentos já enviados à mLabs continuam preservados.`
    : 'O perfil será retirado das seleções de produção e planejamento. O cadastro, histórico e arquivos serão preservados e ele poderá ser restaurado em Contas.',
   confirmLabel:`Arquivar ${profile.handle}`,
  });
  if(!ok)return;
  setArchiving(profile.id);setError('');
  try{
   const r=await fetch('/api/editor/archive-profile',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile:profile.id})});
   const data=await r.json();
   if(!r.ok)throw Error(data.error||'Não foi possível arquivar o perfil.');
   if(profileFilter===profile.handle)setProfileFilter('all');
   setSelectedPlannerIds(current=>{const next=new Set(current);next.delete(profile.id);return next});
   await load();
  }catch(e){setError((e as Error).message)}
  finally{setArchiving('')}
 }

 function shiftMonth(delta:number){setMonth(m=>new Date(m.getFullYear(),m.getMonth()+delta,1));}
 function goToday(){const d=new Date();setMonth(new Date(d.getFullYear(),d.getMonth(),1));setSelectedDay(dateKey(d));setDayOpen(true);}
 function socialProfileUrl(handle:string,network:Network){const raw=String(handle||'').replace(/^@/,'').trim();if(!raw)return '';if(network==='facebook_page')return 'https://www.facebook.com/'+encodeURIComponent(raw)+'/';return safeHandle(raw)?'https://www.instagram.com/'+raw+'/':'';}
 function openSocialProfile(handle:string,network:Network){const url=socialProfileUrl(handle,network);if(!url){setError(network==='facebook_page'?'Esse perfil não tem o identificador da Página do Facebook salvo.':'Esse perfil não tem um @ do Instagram válido salvo no Studio.');return;}const link=document.createElement('a');link.href=url;link.target='_blank';link.rel='noopener noreferrer';document.body.appendChild(link);link.click();link.remove();}
 function profileIdFor(handle:string,network:Network){const normalized=normHandle(handle);return state.profiles.find(p=>normHandle(p.handle)===normalized&&(p.platform||'instagram')===network)?.id||'';}
 useEffect(()=>{if(!dayOpen)return;const close=(event:KeyboardEvent)=>{if(event.key==='Escape')setDayOpen(false)};document.addEventListener('keydown',close);return()=>document.removeEventListener('keydown',close)},[dayOpen]);
 return <div className="calendar-page">
  <section className="calendar-summary">
   <div className="calendar-kpi card"><span>PERFIS COM AGENDA</span><strong>{futureHandles.size}</strong><small>de {networkProfiles.length} perfis nesta visualização</small></div>
   <div className="calendar-kpi card"><span>REELS FUTUROS</span><strong>{futureEvents.length}</strong><small>registrados no calendário</small></div>
   <div className="calendar-kpi card"><span>AGENDA ATÉ</span><strong>{coverageEnd?brDateFull(coverageEnd):'—'}</strong><small>{coverageEnd?'último dia informado':'nenhum agendamento futuro'}</small></div>
   <div className="calendar-kpi card"><span>ATENÇÃO</span><strong>{reviewCount}</strong><small>{state.running_count}/{state.max_parallel} automações rodando</small></div>
  </section>

  {error&&<div className="notice calendar-error">{error}</div>}

  <section className="calendar-network-filter card" aria-label="Filtrar vídeos por rede social">
   <div><strong>Ver agenda de</strong><small>Escolha a rede para ver apenas os Reels dela.</small></div>
   <div className="calendar-network-options" role="group" aria-label="Rede social">
    {([
     ['all','Todas as redes'],
     ['instagram','Instagram Reels'],
     ['facebook_page','Facebook Página'],
    ] as const).map(([value,label])=><button key={value} type="button" className={'calendar-network-option '+(value==='all'?'all':networkClass(value))+(networkFilter===value?' active':'')} aria-pressed={networkFilter===value} onClick={()=>{setNetworkFilter(value);if(value!=='all'&&profileFilter!=='all'){const profile=state.profiles.find(p=>normHandle(p.handle)===profileFilter);if(profile&&(profile.platform||'instagram')!==value)setProfileFilter('all')}}}>{label}<span>{value==='all'?events.length:events.filter(event=>event.network===value).length}</span></button>)}
   </div>
  </section>

  <section className="calendar-toolbar card">
   <div className="calendar-month-nav">
    <button className="icon-btn" onClick={()=>shiftMonth(-1)} aria-label="Mês anterior"><ChevronLeft size={16}/></button>
    <div><strong>{monthTitle(month)}</strong><span>Calendário da publicação mLabs</span></div>
    <button className="icon-btn" onClick={()=>shiftMonth(1)} aria-label="Próximo mês"><ChevronRight size={16}/></button>
    <button className="btn btn-sm" onClick={goToday}>Hoje</button>
   </div>
   <div className="calendar-toolbar-actions">
   <select className="select" value={profileFilter} onChange={e=>setProfileFilter(e.target.value)}>
    <option value="all">Todos os perfis</option>
    {networkProfiles.map(p=><option key={p.id} value={normHandle(p.handle)}>{p.handle}</option>)}
   </select>
    <label className="calendar-past-toggle" title="Mostra novamente os dias anteriores sem apagar o histórico">
     <input type="checkbox" checked={showPastDays} onChange={e=>setShowPastDays(e.target.checked)}/>
     Mostrar dias anteriores
    </label>
    <button className="icon-btn" aria-label="Atualizar calendário" onClick={()=>void load()}><RefreshCw size={15} className={refreshing?'spin':''}/></button>
    <button className="btn" onClick={()=>onNavigate('mlabs')}><PlayCircle size={14}/>Publicação mLabs</button>
   </div>
  </section>

  <div className="calendar-main-grid">
   <section className="calendar-board card">
    <div className="calendar-network-legend" aria-label="Legenda das redes"><span><i className="instagram"/>Instagram</span><span><i className="facebook"/>Facebook Página</span></div>
    <div className="calendar-weekdays">{['SEG','TER','QUA','QUI','SEX','SÁB','DOM'].map(x=><span key={x}>{x}</span>)}</div>
    <div className="calendar-days">
     {days.map(d=>{
      const key=dateKey(d);
      const list=eventsByDay.get(key)||[];
       const grouped=[...list.reduce((map,e)=>{
       const groupKey=e.handle+'|'+e.network;
       const current=map.get(groupKey)||{handle:e.handle,network:e.network,count:0,times:new Set<string>(),running:false,review:false};
       current.count+=1;current.times.add(e.time);current.running=current.running||e.running;current.review=current.review||statusIsReview(e.itemStatus);
       map.set(groupKey,current);return map;
      },new Map<string,{handle:string;network:Network;count:number;times:Set<string>;running:boolean;review:boolean}>()).values()];
      const currentMonth=d.getMonth()===month.getMonth();
      const isToday=key===dateKey(new Date());
      const selected=key===selectedDay;
      return <button key={key} className={'calendar-day '+(!currentMonth?'outside ':'')+(isToday?'today ':'')+(selected?'selected ':'')} onClick={()=>{setSelectedDay(key);setDayOpen(true)}}>
       <div className="calendar-day-head"><span>{d.getDate()}</span>{list.length>0&&<b>{list.length}</b>}</div>
       <div className="calendar-day-events">
        {grouped.slice(0,4).map(g=><div className={'calendar-event '+networkClass(g.network)+' '+(g.review?'review':g.running?'running':'scheduled')} key={g.handle+'|'+g.network}>
         <strong><i className={'calendar-network-mark '+networkClass(g.network)}>{networkShort(g.network)}</i>{g.handle}</strong><span>{networkLabel(g.network)} · {g.count} Reel{g.count!==1?'s':''} · {[...g.times].filter(Boolean).slice(0,2).join(', ')||'horário não informado pela mLabs'}</span>
        </div>)}
        {grouped.length>4&&<small>+{grouped.length-4} perfil(is)</small>}
       </div>
      </button>;
     })}
    </div>
   </section>
   <aside className="calendar-side">
    <section className="card calendar-day-detail">
     <div className="calendar-side-head"><div><span>DIA SELECIONADO</span><strong>{new Date(selectedDay+'T12:00').toLocaleDateString('pt-BR',{weekday:'long',day:'2-digit',month:'long'})}</strong></div><CalendarDays size={18}/></div>
     {!selectedEvents.length?<div className="calendar-empty-small">Nenhum Reel registrado neste dia.</div>:<div className="calendar-day-list">
      {selectedProfiles.map(([key,list])=>{const {handle,network}=list[0];const profileId=profileIdFor(handle,network);return <div className={'calendar-day-profile '+networkClass(network)} key={key}>
       <div><strong><i className={'calendar-network-mark '+networkClass(network)}>{networkShort(network)}</i>{handle}</strong><span>{list.length} Reel{list.length!==1?'s':''}</span></div>
       <p>{[...new Set(list.map(e=>e.time).filter(Boolean))].join(' · ')||'Horários não informados pela mLabs'}</p>
       <div className="calendar-day-profile-actions">
        <button onClick={()=>openSocialProfile(handle,network)}><ExternalLink size={12}/>{networkLabel(network)}</button>
        {profileId&&<button onClick={()=>void openMlabs(profileId)}><ExternalLink size={12}/>mLabs</button>}
        <button onClick={()=>setDayOpen(true)}>Detalhes</button>
       </div>
      </div>})}
     </div>}
    </section>

    <section className="card quick-access">
     <div className="calendar-side-head"><div><span>ACESSO RÁPIDO</span><strong>Perfis</strong></div><AtSign size={18}/></div>
     <div className={'quick-profile-top-actions '+(syncState?.running?'sync-running':'')}>
      <button className="quick-sync-all" disabled={!state.profiles.length||startingSyncAll||!!syncState?.running||!!syncingProfile} onClick={()=>void syncAllProfiles()}>
       <RefreshCw size={13} className={startingSyncAll||syncState?.running?'spin':''}/>
       {startingSyncAll?'Iniciando…':syncState?.running?(syncState.cancel_requested?'Parando…':`Sincronizando ${syncState.completed}/${syncState.total}`):'Sincronizar todos'}
      </button>
      {syncState?.running&&<button className="quick-stop-sync" disabled={!!syncState.cancel_requested||stoppingSyncAll} onClick={()=>void stopSyncAll()} title="Parar a sincronização do calendário" aria-label="Parar sincronização do calendário"><Square size={11}/>{syncState.cancel_requested||stoppingSyncAll?'Parando…':'Parar'}</button>}
      <button className="quick-add-profile" onClick={onAddProfile}><Plus size={14}/>Adicionar perfil</button>
     </div>
     {syncState?.total>0&&<small className={'calendar-sync-all-meta '+(syncState.running?'running':syncState.failed?'failed':'ok')} role="status">
      {syncState.running?`${syncState.succeeded} atualizados · ${syncState.failed} falhas${syncState.active_profiles?.length?' · '+syncState.active_profiles.map(p=>p.waiting?p.handle+' (aguardando envio)':p.handle).join(', '):''}`:syncState.cancelled?`Interrompido · ${syncState.completed} verificados · ${syncState.remaining||0} pendentes para a próxima sincronização`: `Concluído: ${syncState.succeeded} atualizados · ${syncState.failed} falhas`}
     </small>}
     {!syncState?.running&&!!syncState?.errors?.length&&<small className="calendar-sync-all-error">{syncState.errors.slice(0,2).map(e=>e.handle+': '+e.error).join(' · ')}</small>}
     <div className="quick-search"><Search size={14}/><input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Buscar @ ou nome"/></div>
      <label className="quick-toggle"><input type="checkbox" checked={onlyUnscheduled} onChange={e=>setOnlyUnscheduled(e.target.checked)}/>Só perfis conferidos sem agenda futura</label>
      {onlyUnscheduled&&unverifiedProfileCount>0&&<small className="calendar-unverified-note">{unverifiedProfileCount} perfil(is) sem conferência atual ficam fora desta lista; sincronize para confirmar a agenda.</small>}
     <label className="quick-added-filter">Cadastro no Studio
      <select value={addedFilter} onChange={e=>setAddedFilter(e.target.value)}>
       <option value="all">Todas as datas</option><option value="today">Adicionados hoje</option><option value="last7">Últimos 7 dias</option><option value="date">Data específica</option><option value="range">Intervalo de datas</option><option value="unknown">Data não registrada</option>
      </select>
     </label>
     {addedFilter==='date'&&<label className="quick-added-date">Data de cadastro<input type="date" value={addedOn} onChange={e=>setAddedOn(e.target.value)}/></label>}
     {addedFilter==='range'&&<div className="quick-added-range"><label>De<input type="date" value={addedFrom} onChange={e=>setAddedFrom(e.target.value)}/></label><label>Até<input type="date" value={addedTo} onChange={e=>setAddedTo(e.target.value)}/></label></div>}
     <section className="quick-planner" aria-label="Planejar próximos Reels">
      <div className="quick-planner-head"><strong>Planejar próximos Reels</strong><label>Data alvo<input type="date" value={plannerTarget} min={dateKey(new Date())} max={plannerMaxDate} onChange={event=>{setPlannerTarget(event.target.value);setSelectedPlannerIds(new Set())}}/></label></div>
      <small>{plannerCandidates.length} perfil(is) apto(s) e conferido(s), sem Reel reservado em {plannerTarget.split('-').reverse().join('/')} · {plannerUnverifiedCount} precisam de conferência{blockedPlannerProfiles.length?` · ${blockedPlannerProfiles.length} oculto(s) por acesso mLabs expirado ou pendente`:''}.</small>
      {blockedPlannerProfiles.length>0&&<div className="quick-planner-select-actions"><button type="button" onClick={()=>setShowBlockedProfiles(value=>!value)}>{showBlockedProfiles?'Ocultar perfis bloqueados':'Ver '+blockedPlannerProfiles.length+' perfis bloqueados'}</button><button type="button" onClick={()=>onNavigate('accounts')}>Corrigir acessos mLabs</button></div>}
      <div className="quick-planner-select-actions">
       <button type="button" disabled={!plannerAutoCandidates.length} onClick={()=>{setOnlyUnscheduled(false);selectPlannerProfiles(plannerAutoCandidates.slice(0,10).map(profile=>profile.id))}}>10 primeiros</button>
       <button type="button" disabled={!plannerAutoCandidates.length} onClick={()=>{setOnlyUnscheduled(false);selectPlannerProfiles(plannerAutoCandidates.map(profile=>profile.id))}}>Todos elegíveis ({plannerAutoCandidates.length})</button>
       <button type="button" disabled={!selectedPlannerProfiles.length} onClick={()=>selectPlannerProfiles([])}>Limpar</button>
      </div>
      {!!selectedPlannerProfiles.length&&<div className="quick-planner-submit">
       <strong>{selectedPlannerProfiles.length} selecionado(s)</strong>
       <button type="button" onClick={openPlannerCollector}><Library size={12}/>Montar cestas</button>
       <button type="button" onClick={openPlannerBatch}><PlayCircle size={12}/>Preparar lote</button>
      </div>}
     </section>
     <small className="quick-profile-count">{profileRows.length} perfil(is) neste filtro</small>
     <div className="quick-profile-list">
      {profileRows.map(p=>{
       const network=p.platform||'instagram';
       const socialUrl=socialProfileUrl(p.handle,network);
       const sync=scheduleSyncByHandle.get(normHandle(p.handle));
       const targetVerified=isCalendarDateVerified(sync,plannerTarget);
       const eligible=plannerCandidateIds.has(p.id);
       const hasTargetReservation=reservedPlannerHandles.has(normHandle(p.handle))||confirmedPlannerHandles.has(normHandle(p.handle));
        const targetLabel=brDate(new Date(plannerTarget+'T12:00'));
        const syncEndDay=sync?.end_day;
        const syncLabel=targetVerified
         ?'Agenda conferida para '+targetLabel+(sync?.synced_at?' · '+new Date(sync.synced_at).toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit'}):'')
         :sync?.error?'Falha ao conferir: '+sync.error.slice(0,110)
         :isCalendarSyncFresh(sync)&&syncEndDay&&syncEndDay<plannerTarget?'Conferida até '+brDate(new Date(syncEndDay+'T12:00'))+' · falta conferir '+targetLabel
         :isCalendarSyncFresh(sync)?'Conferência não cobre '+targetLabel
         :sync?.status==='ok'?'Última conferência desatualizada':'mLabs real não verificada';
       return <article className={'quick-profile '+(eligible?'plannable':'')} key={p.id}>
        <label className="quick-profile-select" title={eligible?'Selecionar para montar cestas ou preparar lote':p.accessBlocked?p.accessReason:hasTargetReservation?'Já existe Reel reservado nesta data':!targetVerified?'A agenda precisa ser conferida até essa data':'Ative este perfil para produção antes de planejar'}>
         <input type="checkbox" checked={eligible&&selectedPlannerIds.has(p.id)} disabled={!eligible} onChange={event=>setSelectedPlannerIds(current=>{const next=new Set(current);if(event.target.checked)next.add(p.id);else next.delete(p.id);return next})}/>
        </label>
        <div className="quick-profile-main">
         <button className="quick-profile-handle" onClick={()=>openSocialProfile(p.handle,network)} title={socialUrl?'Abrir '+p.handle+' no '+networkLabel(network):'Identificador não disponível'} disabled={!socialUrl}>{p.handle}<ExternalLink size={11}/></button>
         <small className="calendar-profile-created">{createdLabel(p.created_at)}</small>
         <span>{p.until?'Agendado até '+brDate(p.until):p.coverageCurrent?'Sem agenda futura no período conferido':'Agenda futura não verificada'}</span>
         {p.future.length>0&&<small>{p.future.length} Reel{p.future.length!==1?'s':''} · próximo {p.next?brDate(p.next)+' '+(p.future[0]?.time||'horário não informado pela mLabs'):''}</small>}
         <small className={targetVerified?'calendar-sync-meta ok':'calendar-sync-meta'}>{syncLabel}</small>
         {p.accessBlocked&&<small className="calendar-sync-meta">Oculto do agendamento: {p.accessReason}</small>}
         {!p.hasFuture&&<button className="calendar-profile-explore" title={'Abrir o Explorar com a busca “'+suggestedExploreQuery(p)+'” pronta'} onClick={()=>onExploreSearch(suggestedExploreQuery(p))}><Search size={12}/>Buscar vídeos no Explorar</button>}
        </div>
        <div className="quick-profile-actions">
         <button className={'quick-profile-btn '+networkClass(network)} disabled={!socialUrl} onClick={()=>openSocialProfile(p.handle,network)} title={socialUrl?'Abrir perfil/Página':'Identificador não disponível'}><ExternalLink size={13}/>{networkLabel(network)}</button>
         <button className="quick-profile-btn" title="Abrir esta conta na mLabs" disabled={opening===p.id} onClick={()=>void openMlabs(p.id)}>{opening===p.id?<RefreshCw size={13} className="spin"/>:<ExternalLink size={13}/>}mLabs</button>
         <button className="quick-profile-btn sync" title="Sincronizar calendário real da mLabs" disabled={syncingProfile===p.id||!!syncState?.running||startingSyncAll} onClick={()=>void syncProfile(p.id)}><RefreshCw size={13} className={syncingProfile===p.id?'spin':''}/></button>
         <button className="quick-profile-btn archive" title="Arquivar este perfil dos fluxos ativos" aria-label={'Arquivar '+p.handle} disabled={archiving===p.id||!!syncState?.running||startingSyncAll} onClick={()=>void archiveProfile(p)}>{archiving===p.id?<RefreshCw size={13} className="spin"/>:<Archive size={13}/>}</button>
         <button className="quick-profile-btn danger" title="Excluir este perfil do Studio" disabled={deleting===p.id||!!syncState?.running||startingSyncAll} onClick={()=>void deleteProfile(p)}>{deleting===p.id?<RefreshCw size={13} className="spin"/>:<Trash2 size={13}/>}</button>
        </div>
       </article>;
      })}
      {!profileRows.length&&<div className="calendar-empty-small">Nenhum perfil corresponde ao filtro.</div>}
     </div>
    </section>
   </aside>
  </div>
  {dayOpen&&createPortal(<div className="calendar-detail-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setDayOpen(false)}}>
   <section className="calendar-detail-drawer" role="dialog" aria-modal="true" aria-label={'Detalhes de '+selectedDay}>
    <div className="calendar-detail-head">
     <div><span>AGENDA DO DIA</span><h3>{new Date(selectedDay+'T12:00').toLocaleDateString('pt-BR',{weekday:'long',day:'2-digit',month:'long',year:'numeric'})}</h3><p>{selectedEvents.length?selectedEvents.length+' Reel(s) · '+selectedProfiles.length+' perfil(is)':'Nenhum Reel agendado neste dia.'}</p></div>
     <button className="icon-btn" onClick={()=>setDayOpen(false)} aria-label="Fechar detalhes"><X size={17}/></button>
    </div>
    <div className="calendar-detail-body">
     {!selectedProfiles.length?<div className="calendar-detail-empty"><CalendarDays size={25}/><strong>Dia livre</strong><span>Não há publicações registradas para esta data.</span></div>:selectedProfiles.map(([key,list])=>{
      const {handle,network}=list[0];
      const profileId=profileIdFor(handle,network);
      const hasReview=list.some(e=>statusIsReview(e.itemStatus));
      const isRunning=list.some(e=>e.running);
      const times=[...new Set(list.map(e=>e.time))];
      return <article className={'calendar-detail-profile '+networkClass(network)} key={key}>
       <div className="calendar-detail-profile-top">
        <div><button className="calendar-detail-handle" onClick={()=>openSocialProfile(handle,network)}><i className={'calendar-network-mark '+networkClass(network)}>{networkShort(network)}</i>{handle}<ExternalLink size={12}/></button><span>{networkLabel(network)} · {list.length} Reel{list.length!==1?'s':''}</span></div>
        <span className={'calendar-status '+(hasReview?'review':isRunning?'running':'scheduled')}>{hasReview?'Conferir':isRunning?'Rodando':'Agendado'}</span>
       </div>
       <div className="calendar-detail-times">{times.map(time=><span key={time}><Clock3 size={11}/>{time}</span>)}</div>
       <div className="calendar-detail-actions">
        <button className={'quick-profile-btn '+networkClass(network)} onClick={()=>openSocialProfile(handle,network)}><ExternalLink size={13}/>Abrir {networkLabel(network)}</button>
        {profileId&&<button className="quick-profile-btn" disabled={opening===profileId} onClick={()=>void openMlabs(profileId)}>{opening===profileId?<RefreshCw size={13} className="spin"/>:<ExternalLink size={13}/>}Abrir mLabs</button>}
       </div>
      </article>;
     })}
    </div>
   </section>
  </div>,document.body)}
  <section className="card calendar-activity">
   <div className="calendar-activity-head">
    <div><span>ATIVIDADE MLABS</span><h3>Últimos lotes</h3><p>O calendário combina o histórico do Studio com a última sincronização real da mLabs de cada perfil.</p></div>
    <button className="btn btn-sm" onClick={()=>onNavigate('mlabs')}>Abrir publicação mLabs</button>
   </div>
   <div className="calendar-activity-grid">
    {visibleActivityBatches.slice(0,10).map(b=>{
     const tone=batchTone(b,state.running_batches.includes(b.id));
     const total=b.items.length;
     const scheduled=b.items.filter(i=>statusIsScheduled(i.status)).length;
     const queued=b.items.filter(i=>statusIsQueued(i.status)).length;
     let slots:string[]=[];
     try{const parsed=JSON.parse(b.publish_at||'[]');if(Array.isArray(parsed))slots=parsed.filter((x):x is string=>typeof x==='string')}catch{}
     const last=slots.length?parseLocal(slots[slots.length-1]):null;
     const network=b.network||'instagram';
     return <article className={'calendar-activity-item '+networkClass(network)} key={b.id}>
      <div className="calendar-activity-title"><div><span className={'calendar-network-badge '+networkClass(network)}>{networkLabel(network)}</span><strong>{normHandle(b.handle)}</strong></div><span className={'calendar-status '+tone.tone}>{tone.label}</span></div>
      <div className="calendar-activity-meta"><span>{total} Reel{total!==1?'s':''}</span><span>{scheduled} agendado(s)</span>{queued>0&&<span>{queued} pendente(s)</span>}{last&&<span>até {brDate(last)}</span>}</div>
     </article>;
    })}
    {!visibleActivityBatches.length&&<div className="calendar-empty-small">Ainda não há atividades{networkFilter==='all'?'':` de ${networkLabel(networkFilter)}`} da publicação mLabs.</div>}
   </div>
  </section>
  <CoverageBasketCollector open={collectorOpen} lastScheduledDay={collectorDate}
   profiles={plannerCandidates.filter(profile=>collectorIds.includes(profile.id))} onClose={()=>setCollectorOpen(false)}
   onGenerated={(lotId,mode='library',editOptions)=>{
    const key=mode==='review'?'wallace-open-generated-review-v1':mode==='now'?'wallace-open-generated-now-v1':mode==='mlabs'?'wallace-open-generated-mlabs-v1':'wallace-open-generated-lot-v1';
    try{sessionStorage.setItem(key,lotId);if(editOptions)sessionStorage.setItem('wallace-open-generated-edit-options-v1',JSON.stringify(editOptions))}
    catch{window.alert('Não foi possível abrir o lote automaticamente. Acesse Explorar > Importar lote.');return}
    setCollectorOpen(false);onNavigate('explore');
   }}
   onGoToExplore={rows=>{
    try{sessionStorage.setItem('wallace-coverage-explore-handoff-v1',JSON.stringify(rows))}
    catch{window.alert('Não foi possível abrir as buscas: armazenamento temporário indisponível.');return}
    setCollectorOpen(false);onNavigate('explore');
   }}/>
  <MultiProfileBatch open={batchOpen} onClose={()=>setBatchOpen(false)} profiles={plannerCandidates}
   initialProfiles={batchSeed} prefillQueries requestedDay={batchDate||undefined}/>
 </div>;
}
