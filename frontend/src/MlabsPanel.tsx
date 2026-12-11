import {useEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import './mlabs.css';
import {useConfirm} from './ConfirmDialog';
import {redistributeFreeScheduleDays,type FreeScheduleDay} from './freeSchedule';

type Item={
 id:string;
 name:string;
 status:string;
};

type Batch={
 id:string;
 handle:string;
 status:string;
 network?:'instagram'|'facebook_page';
 publish_at?:string;
 publish_mode?:string;
 remote_executor?:boolean;
 remote_active?:boolean;
 test_reels?:number;
 test_reels_option?:string;
 items:Item[];
};

type AutoPipeline={
 id:string;
 profile:string;
 handle:string;
 status:string;
 message:string;
 created:string;
 updated:string;
};

type State={
 accounts:{id:string;name:string}[];
 links:Record<string,string>;
 batches:Batch[];
 running:boolean;
 running_count:number;
 running_batches:string[];
 max_parallel:number;
 schedule_usage:Record<string,Record<string,number>>;
 schedule_sync:Record<string,{synced_at?:string;start_day?:string;end_day?:string;months?:string;status?:string;error?:string}>;
 access_status:Record<string,{account?:string;status?:string;updated_at?:string;message?:string;expires_on?:string;last_ok_at?:string}>;
 automation_jobs?:AutoPipeline[];
};

const dateKey=(d:Date)=>
 `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
function distributedHour(index:number,count:number){
 const start=9*60,end=22*60;
 const minute=count<=1?start:start+Math.round((end-start)*index/(count-1));
 return `${String(Math.floor(minute/60)).padStart(2,'0')}:${String(minute%60).padStart(2,'0')}`;
}
const CALENDAR_FRESH_MS=30*60*1000;
const CALENDAR_ERROR_BACKOFF_MS=5*60*1000;
type ScheduleMode='now'|'same'|'spread'|'daynight'|'five_slots'|'free';
const DEFAULT_TIMES=['09:00','12:00','15:00','18:00','21:00'];
const DEFAULT_DAY_NIGHT_TIMES=['09:00','09:00','09:00','09:00','09:00','21:00','21:00','21:00','21:00','21:00'];
const DEFAULT_FIVE_SLOT_TIMES=['09:00','11:00','14:00','17:00','20:00'];
const REELS_PER_SLOT=5;
const MAX_INSTAGRAM_REELS_PER_DAY=25;
const MAX_DAILY_GOAL=1_000_000;
function fiveSlotPattern(times:string[]){return times.flatMap(time=>Array(REELS_PER_SLOT).fill(time));}
function fiveSlotLabels(count:number,times:string[]){let remaining=Math.min(25,Math.max(0,count));return times.flatMap(time=>{const quantity=Math.min(REELS_PER_SLOT,remaining);remaining-=quantity;return quantity>0?[`${time} × ${quantity}`]:[];});}
function defaultFreeTimes(count:number){return Array.from({length:Math.max(0,count)},(_,index)=>distributedHour(index,Math.max(1,count)));}

const tomorrowDate=()=>{
 const d=new Date();
 d.setDate(d.getDate()+1);
 d.setHours(12,0,0,0);
 return d;
};

function nextFreeDay(scheduleUsage:Record<string,Record<string,number>>,handle:string,needed=5,from?:string,dailyLimit=5){
 const used=scheduleUsage[handle]||{};
 const limit=Math.max(1,Math.min(30,Math.floor(dailyLimit)||5));
 const minimum=tomorrowDate();
 const requested=from?new Date(from+'T12:00:00'):minimum;
 const d=Number.isNaN(requested.getTime())||requested<minimum?minimum:requested;

 for(let i=0;i<366;i++){
  const key=dateKey(d);
  if((used[key]||0)+Math.max(1,Math.min(limit,needed))<=limit)return key;
  d.setDate(d.getDate()+1);
 }
 return dateKey(minimum);
}

function formatDateBr(value:string){
 const [year,month,day]=value.split('-');
 return year&&month&&day?`${day}/${month}/${year}`:value;
}

function daysUntilDate(value?:string){
 if(!value||!/^\d{4}-\d{2}-\d{2}$/.test(value))return null;
 const target=new Date(`${value}T00:00:00`);
 if(Number.isNaN(target.getTime()))return null;
 const today=new Date();today.setHours(0,0,0,0);
 return Math.round((target.getTime()-today.getTime())/86400000);
}

function effectiveAccessStatus(meta?:{status?:string;expires_on?:string;message?:string}){
 const days=daysUntilDate(meta?.expires_on);
 if(days!==null&&days<0)return 'expired';
 const normalizedMessage=(meta?.message||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
 const socialNetworksExpired=normalizedMessage.includes('redes sociais')&&normalizedMessage.includes('expirad');
 if(meta?.status==='expired'&&days!==null&&days>=0&&!socialNetworksExpired)return 'active';
 return meta?.status||'unknown';
}

function expiryLabel(value?:string){
 const days=daysUntilDate(value);
 if(days===null)return 'Vencimento não conferido';
 const date=formatDateBr(value!);
 if(days<0)return `Expirou em ${date} · há ${Math.abs(days)} dia(s)`;
 if(days===0)return `Expira hoje · ${date}`;
 if(days===1)return `Expira amanhã · ${date}`;
 return `Expira em ${date} · faltam ${days} dias`;
}

function makeFreeScheduleDays(
 remaining:number,
 scheduleUsage:Record<string,Record<string,number>>,
 handle:string,
 defaultTimes:string[],
 dailyLimit=5,
):FreeScheduleDay[]{
 const used=scheduleUsage[handle]||{};
 const days:FreeScheduleDay[]=[];
 const d=tomorrowDate();
 let pending=Math.max(0,remaining);
 for(let offset=0;offset<366&&pending>0;offset++){
  const date=dateKey(d);
  const capacity=Math.max(0,dailyLimit-Math.max(0,used[date]||0));
  if(capacity>0){
   const count=Math.min(capacity,pending);
   days.push({id:Date.now()+offset,date,count,times:Array.from({length:count},(_,index)=>defaultTimes[index]||'09:00')});
   pending-=count;
  }
  d.setDate(d.getDate()+1);
 }
 return days;
}

function reconcileFreeScheduleDays(
 current:FreeScheduleDay[],
 remaining:number,
 scheduleUsage:Record<string,Record<string,number>>,
 handle:string,
 defaultTimes:string[],
 dailyLimit=5,
):FreeScheduleDay[]{
 const target=Math.max(0,Math.floor(remaining));
 if(!target)return [];
 const minimum=dateKey(tomorrowDate());
 const used=scheduleUsage[handle]||{};
 let days=current
  .filter(day=>/^\d{4}-\d{2}-\d{2}$/.test(day.date)&&day.date>=minimum)
  .map(day=>({...day,count:Math.max(0,Math.min(dailyLimit,Math.floor(day.count)||0)),times:[...day.times]}))
  .filter(day=>day.count>0);

 let total=days.reduce((sum,day)=>sum+day.count,0);
 for(let index=days.length-1;index>=0&&total>target;index--){
  const day=days[index];
  const removed=Math.min(day.count,total-target);
  day.count-=removed;
  day.times=day.times.slice(0,day.count);
  total-=removed;
  if(!day.count)days.splice(index,1);
 }

 const assignedByDate:Record<string,number>={};
 days=days.map(day=>{
  const capacity=Math.max(0,dailyLimit-Math.max(0,used[day.date]||0)-(assignedByDate[day.date]||0));
  const count=Math.min(day.count,capacity);
  assignedByDate[day.date]=(assignedByDate[day.date]||0)+count;
  return {...day,count,times:Array.from({length:count},(_,slot)=>day.times[slot]||defaultTimes[slot]||'09:00')};
 }).filter(day=>day.count>0);

 total=days.reduce((sum,day)=>sum+day.count,0);
 for(let index=0;index<days.length&&total<target;index++){
  const day=days[index];
  const capacity=Math.max(0,dailyLimit-Math.max(0,used[day.date]||0)-(assignedByDate[day.date]||0));
  const added=Math.min(capacity,target-total);
  if(!added)continue;
  const count=day.count+added;
  days[index]={...day,count,times:Array.from({length:count},(_,slot)=>day.times[slot]||defaultTimes[slot]||'09:00')};
  assignedByDate[day.date]=(assignedByDate[day.date]||0)+added;
  total+=added;
 }

 if(total<target){
  const reserved={...used};
  for(const [date,count] of Object.entries(assignedByDate))reserved[date]=(reserved[date]||0)+count;
  const extra=makeFreeScheduleDays(target-total,{...scheduleUsage,[handle]:reserved},handle,defaultTimes,dailyLimit);
  days=[...days,...extra];
 }
 return days;
}

function readableCalendarError(value?:string){
 if(!value)return '';
 try{
  const parsed=JSON.parse(value) as {error?:unknown};
  if(typeof parsed.error==='string')value=parsed.error;
 }catch{}
 if(value==='Perfil salvo da mLabs não encontrado.'){
  return 'Sessão salva da mLabs não encontrada. Use Trocar acesso mLabs e valide o novo acesso para este perfil.';
 }
 return value;
}

function isSent(status:string){
 const s=status.toLowerCase();
 return (
  s.includes('enviado para publicação')||
  s.includes('agendado na mlabs')||
  s.includes('conferido por você')
 );
}

function isPending(status:string){
 return status.toLowerCase()==='na fila';
}

function isFailed(status:string){
 return /^falhou:/i.test(status.trim());
}

function nextPendingTime(batch:Batch){
 try{
  const slots=JSON.parse(batch.publish_at||'[]') as unknown;
  if(!Array.isArray(slots))return '';
  const index=batch.items.findIndex(item=>isPending(item.status));
  const value=index>=0?slots[index]:null;
  if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value))return '';
  return `${value.slice(8,10)}/${value.slice(5,7)}/${value.slice(0,4)} às ${value.slice(11)}`;
 }catch{return ''}
}

function needsReview(status:string){
 return status.toLowerCase().includes('conferir resultado');
}

function friendlyBatchStatus(batch:Batch,batchRunning:boolean){
 const sent=batch.items.filter(i=>isSent(i.status)).length;
 const pending=batch.items.filter(i=>isPending(i.status)).length;
 const review=batch.items.filter(i=>needsReview(i.status)).length;
 const failed=batch.items.filter(i=>isFailed(i.status)).length;
 const allDone=batch.items.length>0&&sent===batch.items.length;

 if(review>0){
  return {
   icon:'!',
   label:'Precisa conferir',
   message:`${sent} enviado(s) · ${pending} pendente(s) · ${review} Reel(s) sem confirmação. Os demais podem continuar.`,
   tone:'#a15c00',
   bg:'#fff7e8',
  };
 }

 if(batch.status.toLowerCase().includes('concluído com falhas')||failed>0&&pending===0){
  return {
   icon:'!',
   label:'Concluído com falhas',
   message:`${sent} de ${batch.items.length} enviados · ${failed} falha${failed===1?'':'s'}. Os demais foram processados.`,
   tone:'#9a5b00',
   bg:'#fff4df',
  };
 }

 if(allDone||batch.status.toLowerCase()==='concluído'){
  return {
   icon:'✓',
   label:'Concluído',
   message:`${sent} de ${batch.items.length} Reels enviados`,
   tone:'#18794e',
   bg:'#edf8f2',
  };
 }

 if(batch.status.toLowerCase().includes('acesso mlabs expirado')){
  return {
   icon:'!',
   label:'mLabs expirado',
   message:`${sent} enviados · ${pending} pendentes · troque o acesso para continuar`,
   tone:'#a53b3b',
   bg:'#fff1f1',
  };
 }

 if(batch.status.toLowerCase().includes('aguardando novo acesso mlabs')){
  return {
   icon:'↻',
   label:'Aguardando novo acesso',
   message:`${pending} Reels preservados para retomar após a reconexão`,
   tone:'#8a5a16',
   bg:'#fff7e8',
  };
 }

 if(batchRunning){
  return {
   icon:'●',
   label:'Em andamento',
   message:`${sent} enviados · ${pending} pendentes`,
   tone:'#1769aa',
   bg:'#eef6ff',
  };
 }

 if(batch.status==='Aguardando vaga'){
  return {icon:'◷',label:'Na fila',message:`${pending} Reels prontos · inicia quando uma vaga liberar`,tone:'#a15c00',bg:'#fff7e8'};
 }

 if(batch.status.toLowerCase().includes('exportando')){
  return {
   icon:'…',
   label:'Preparando',
   message:'Preparando os Reels para envio',
   tone:'#5b6472',
   bg:'#f3f5f7',
  };
 }

 if(pending>0){
  return {
   icon:'Ⅱ',
   label:'Pausado',
   message:`${sent} enviados · ${pending} pendentes`,
   tone:'#7257a8',
   bg:'#f5f1fb',
  };
 }

 return {
  icon:'•',
  label:'Aguardando',
  message:batch.status||'Aguardando próxima etapa',
  tone:'#5b6472',
  bg:'#f3f5f7',
 };
}

async function api(path:string,data?:unknown){
 const r=await fetch('/api/mlabs/'+path,{
  method:data===undefined?'GET':'POST',
  headers:{
   'Content-Type':'application/json',
   'X-Wallace-App':'1',
  },
  body:data===undefined?undefined:JSON.stringify(data),
 });

 const result=await r.json();

 if(!r.ok){
  throw Error(result.error||'Não foi possível concluir.');
 }

 return result;
}

export default function MlabsPanel({
 network='instagram',
 profile,
 handle,
 itemCount,
 isVisible=true,
 disabled,
 supportsDaynight,
 supportsFiveSlots,
 supportsFree,
 initialDistribution,
 setupContent,
 onExport,
}:{
 network?:'instagram'|'facebook_page';
 profile:string;
 handle:string;
 itemCount:number;
 isVisible?:boolean;
 disabled:boolean;
 supportsDaynight:boolean;
 supportsFiveSlots:boolean;
 supportsFree:boolean;
 initialDistribution?:{profile:string;dailyGoal:number;nowCount:number;token:string};
 setupContent?:ReactNode;
 onExport:(mode:'now'|'scheduled'|'mixed',publish_at:string[],schedule_variant:'standard'|'daynight'|'five_slots'|'free',now_count?:number,daily_limit?:number)=>Promise<void>;
}){
 const confirm=useConfirm();
 const [state,setState]=useState<State>({
  accounts:[],
  links:{},
  batches:[],
  running:false,
  running_count:0,
  running_batches:[],
  max_parallel:4,
  schedule_usage:{},
  schedule_sync:{},
  access_status:{},
 });

 const [times,setTimes]=useState(DEFAULT_TIMES);
 const [facebookTimes,setFacebookTimes]=useState(()=>Array.from({length:30},(_,index)=>distributedHour(index,10)));
 const [dayNightTimes,setDayNightTimes]=useState(DEFAULT_DAY_NIGHT_TIMES);
 const [fiveSlotTimes,setFiveSlotTimes]=useState(DEFAULT_FIVE_SLOT_TIMES);
 const [overflowTime,setOverflowTime]=useState('09:00');
 const [facebookDailyLimit,setFacebookDailyLimit]=useState(10);
 const [customDailyGoal,setCustomDailyGoal]=useState(25);
 const [mode,setMode]=useState<ScheduleMode>(network==='facebook_page'?'same':'spread');
 const [datesByHandle,setDatesByHandle]=useState<Record<string,string>>({});
 const [freeNowCount,setFreeNowCount]=useState(0);
 const [freeDays,setFreeDays]=useState<FreeScheduleDay[]>([]);
 const [freeDaysEdited,setFreeDaysEdited]=useState(false);
 const [showSchedule,setShowSchedule]=useState(false);
 const [error,setError]=useState('');
 const [pending,setPending]=useState(false);
 const [syncing,setSyncing]=useState(false);
 const [syncMessage,setSyncMessage]=useState('');
 const [accessBusy,setAccessBusy]=useState('');
 const [accessMessage,setAccessMessage]=useState('');
 const [expiryDrafts,setExpiryDrafts]=useState<Record<string,string>>({});
 const [preferencesLoading,setPreferencesLoading]=useState(false),[preferencesBusy,setPreferencesBusy]=useState(false),[preferencesMessage,setPreferencesMessage]=useState('');
 const appliedExploreDraft=useRef('');
 const freeScheduleLimit=network==='facebook_page'?facebookDailyLimit:Math.min(MAX_INSTAGRAM_REELS_PER_DAY,customDailyGoal);

 useEffect(()=>{
  let live=true;
  const reset=()=>{
   setTimes(DEFAULT_TIMES);setDayNightTimes(DEFAULT_DAY_NIGHT_TIMES);setFiveSlotTimes(DEFAULT_FIVE_SLOT_TIMES);
   setFacebookTimes(Array.from({length:30},(_,index)=>distributedHour(index,10)));
   setFacebookDailyLimit(10);setCustomDailyGoal(25);setMode(network==='facebook_page'?'same':'spread');
  };
  setPreferencesMessage('');
  if(!profile){reset();setPreferencesLoading(false);return()=>{live=false}}
  reset();setPreferencesLoading(true);
  api(`publish-preferences?profile=${encodeURIComponent(profile)}&network=${encodeURIComponent(network)}`)
   .then(value=>{
    if(!live||!value.saved)return;
    if(Array.isArray(value.times)&&value.times.length===5)setTimes(value.times);
    if(Array.isArray(value.daynight_times)&&value.daynight_times.length===10)setDayNightTimes(value.daynight_times);
    if(Array.isArray(value.five_slot_times)&&value.five_slot_times.length===5)setFiveSlotTimes(value.five_slot_times);
    if(Array.isArray(value.facebook_times)&&value.facebook_times.length===30)setFacebookTimes(value.facebook_times);
    if(Number.isFinite(Number(value.daily_limit)))setFacebookDailyLimit(Math.max(1,Math.min(30,Math.floor(Number(value.daily_limit)))));
    if(Number.isFinite(Number(value.daily_limit)))setCustomDailyGoal(Math.max(1,Math.min(MAX_DAILY_GOAL,Math.floor(Number(value.daily_limit)))));
    const allowed=network==='instagram'?['same','spread','daynight','free',...(supportsFiveSlots?['five_slots']:[])]:['same','spread','free'];
    if(allowed.includes(value.mode))setMode(value.mode as ScheduleMode);
   })
   .catch(error=>{if(live)setPreferencesMessage((error as Error).message)})
   .finally(()=>{if(live)setPreferencesLoading(false)});
  return()=>{live=false};
 },[profile,network,supportsFiveSlots]);
 useEffect(()=>{
  const draft=initialDistribution;
  if(!draft||draft.profile!==profile||!itemCount||preferencesLoading||appliedExploreDraft.current===draft.token)return;
  appliedExploreDraft.current=draft.token;
  const goal=Math.max(1,Math.min(MAX_DAILY_GOAL,Math.floor(Number(draft.dailyGoal)||25)));
  const nowCount=Math.max(0,Math.min(itemCount,Math.floor(Number(draft.nowCount)||0)));
  setMode('free');
  setCustomDailyGoal(goal);
  if(network==='facebook_page')setFacebookDailyLimit(Math.max(1,Math.min(30,goal)));
  setFreeNowCount(nowCount);
  setFreeDaysEdited(false);
  setPreferencesMessage('Distribuição personalizada recebida do Explorar. Revise datas e horários antes de confirmar.');
 },[initialDistribution?.token,profile,itemCount,preferencesLoading,network]);
 useEffect(()=>{if(network==='facebook_page'&&(mode==='daynight'||mode==='five_slots'||mode==='spread')||mode==='five_slots'&&!supportsFiveSlots)setMode(network==='facebook_page'?'same':'spread')},[network,supportsFiveSlots,mode]);

 async function savePublishPreferences(){
  if(!profile)return;
  if(mode==='now'){
   setPreferencesMessage('Escolha um modo de agendamento para salvar o padrão deste perfil.');
   return;
  }
  const savedMode=mode;
  setPreferencesBusy(true);setPreferencesMessage('');
  try{
   await api('publish-preferences',{profile,network,mode:savedMode,times,daynight_times:dayNightTimes,five_slot_times:fiveSlotTimes,facebook_times:facebookTimes,daily_limit:network==='facebook_page'?facebookDailyLimit:customDailyGoal});
   setPreferencesMessage('Padrão de horários salvo para este perfil.');
  }catch(error){setPreferencesMessage((error as Error).message)}
  finally{setPreferencesBusy(false)}
 }

 useEffect(()=>{
  if(!isVisible)return;
  let live=true;let timer:ReturnType<typeof setTimeout>;
  const poll=async()=>{
   try{const s=await api('state');if(live)setState(s)}
   catch(e){if(live)setError((e as Error).message)}
   finally{if(live)timer=setTimeout(poll,10000)}
  };
  void poll();
  return()=>{live=false;clearTimeout(timer)};
 },[isVisible]);

 const selectedUsageSignature=JSON.stringify(state.schedule_usage?.[handle]||{});
 useEffect(()=>{
  if(mode!=='free'||freeDaysEdited)return;
  setFreeDays(makeFreeScheduleDays(Math.max(0,itemCount-freeNowCount),state.schedule_usage||{},handle,defaultFreeTimes(Math.min(freeScheduleLimit,Math.max(0,itemCount-freeNowCount))),freeScheduleLimit));
 },[mode,handle,itemCount,freeNowCount,selectedUsageSignature,freeDaysEdited,freeScheduleLimit]);

 async function action(fn:()=>Promise<unknown>){
  setPending(true);
  setError('');

  try{
   await fn();
   setState(await api('state'));
  }catch(e){
   setError((e as Error).message);
  }finally{
   setPending(false);
  }
 }

 async function syncRealCalendar(silent=false){
  if(!profile||!handle||syncing)return;
  setSyncing(true);
  if(!silent)setError('');
  setSyncMessage('Verificando agenda real da mLabs…');
  try{
   await api('sync-calendar',{profile,months:3});
   const fresh=await api('state') as State;
   setState(fresh);
   const meta=fresh.schedule_sync?.[handle];
   setSyncMessage(meta?.status==='ok'?'Agenda real da mLabs sincronizada.':'Agenda atualizada.');
  }catch(e){
   const message=(e as Error).message;
   setSyncMessage('Não foi possível sincronizar a agenda real.');
   if(!silent)setError(message);
  }finally{
   setSyncing(false);
  }
 }

 async function openMlabsAccess(profileId=profile){
  if(!profileId)return;
  setAccessBusy(profileId);setError('');setAccessMessage('');
  try{
   await api('open-account',{profile:profileId});
   setAccessMessage('mLabs aberta no navegador salvo desta conta.');
  }catch(e){setError((e as Error).message)}
  finally{setAccessBusy('')}
 }

 async function replaceMlabsAccess(profileId=profile,label=handle){
  if(!profileId)return;
  const ok=await confirm({
   title:`Trocar acesso mLabs de ${label||'este perfil'}?`,
   message:`O Studio fará backup da sessão atual do navegador, pausará os Reels pendentes e abrirá uma sessão nova. Faça login manualmente em um acesso mLabs válido e conecte ${network==='facebook_page'?'a Página do Facebook correta':'o Instagram correto'}. Nenhum vídeo será apagado.`,
   confirmLabel:'Trocar acesso mLabs',
   danger:true,
  });
  if(!ok)return;
  setAccessBusy(profileId);setError('');setAccessMessage('');
  try{
   await api('reset-access',{profile:profileId});
   setState(await api('state'));
   setAccessMessage(`Nova sessão aberta para ${label}. Faça login/conecte ${network==='facebook_page'?'a Página do Facebook':'o Instagram'} e depois clique em Validar novo acesso.`);
  }catch(e){setError((e as Error).message)}
  finally{setAccessBusy('')}
 }

 async function verifyMlabsAccess(profileId=profile,label=handle){
  if(!profileId)return;
  setAccessBusy(profileId);setError('');setAccessMessage('Validando login e calendário real da mLabs…');
  try{
   await api('verify-access',{profile:profileId,months:3});
   const fresh=await api('state') as State;
   setState(fresh);
   setAccessMessage(`${label} conectado. Agenda real atualizada e dias livres recalculados.`);
  }catch(e){
   setAccessMessage('');
   setError((e as Error).message);
  }finally{setAccessBusy('')}
 }

 async function saveMlabsExpiry(profileId:string,label:string,value:string){
  if(!profileId)return;
  setAccessBusy('expiry:'+profileId);setError('');setAccessMessage('');
  try{
   await api('set-expiry',{profile:profileId,expires_on:value});
   setState(await api('state') as State);
   setExpiryDrafts(current=>{const next={...current};delete next[label];return next});
   setAccessMessage(value
    ?`Validade ${formatDateBr(value)} registrada somente para ${label}.`
    :`Data de validade removida somente de ${label}.`);
  }catch(e){setError((e as Error).message)}
  finally{setAccessBusy('')}
 }

 useEffect(()=>{
  if(!profile||!handle)return;
  const meta=state.schedule_sync?.[handle];
  const ts=meta?.synced_at?new Date(meta.synced_at).getTime():0;
  const age=ts>0?Date.now()-ts:Number.POSITIVE_INFINITY;
  const fresh=meta?.status==='ok'&&age<CALENDAR_FRESH_MS;
  const errorBackoff=meta?.status==='error'&&age<CALENDAR_ERROR_BACKOFF_MS;
  const selectedAccess=state.access_status?.[handle];
  const accessState=effectiveAccessStatus(selectedAccess);
  const accessBlocked=['expired','reconnect','login_required'].includes(accessState||'');
  if(!fresh&&!errorBackoff&&!accessBlocked)void syncRealCalendar(true);
  // Only when the selected profile/account changes; polling must not retrigger it.
  // eslint-disable-next-line react-hooks/exhaustive-deps
 },[profile,handle]);

 const overflowCount=Math.max(0,itemCount-5);
 const dailyLimit=mode==='free'?freeScheduleLimit:network==='facebook_page'?facebookDailyLimit:mode==='five_slots'?25:mode==='daynight'?10:5;
 const firstDayNeed=mode==='now'&&overflowCount>0
  ?Math.min(5,overflowCount)
  :mode==='free'
    ?Math.min(dailyLimit,Math.max(1,itemCount-freeNowCount))
  :Math.min(dailyLimit,Math.max(1,itemCount));

 const autoDate=useMemo(
  ()=>nextFreeDay(state.schedule_usage||{},handle,firstDayNeed,undefined,dailyLimit),
  [state.schedule_usage,handle,firstDayNeed,dailyLimit],
 );

 const startDate=mode==='free'&&freeDays[0]?.date
  ?freeDays[0].date
  :handle
  ?nextFreeDay(state.schedule_usage||{},handle,firstDayNeed,datesByHandle[handle]||autoDate,dailyLimit)
  :autoDate;

 const scheduleTimes=network==='facebook_page'
  ?facebookTimes.slice(0,dailyLimit)
  :times.slice(0,5);
 const fiveTimesPattern=fiveSlotPattern(fiveSlotTimes);
 const publishAt=
  mode==='same'
   ?Array(dailyLimit).fill(`${startDate}T${scheduleTimes[0]}`)
   :mode==='daynight'
    ?dayNightTimes.map(time=>`${startDate}T${time}`)
    :mode==='five_slots'
     ?fiveTimesPattern.map(time=>`${startDate}T${time}`)
    :scheduleTimes.map(time=>`${startDate}T${time}`);

 const overflowPublishAt=Array(dailyLimit).fill(`${startDate}T${overflowTime}`);
 const freeScheduledCount=freeDays.reduce((total,day)=>total+day.count,0);
 const freeExpectedScheduled=Math.max(0,itemCount-freeNowCount);
 const freeUnassigned=freeExpectedScheduled-freeScheduledCount;
 const freePublishAt=freeDays.flatMap(day=>day.times.slice(0,day.count).map(time=>`${day.date}T${time}`));
 const freeDailyUsageValid=freeDays.every(day=>{
  const other=freeDays.filter(candidate=>candidate.date===day.date&&candidate.id!==day.id).reduce((total,candidate)=>total+candidate.count,0);
  return day.count>0&&day.count+(state.schedule_usage?.[handle]?.[day.date]||0)+other<=dailyLimit;
 });
 const syncMeta=state.schedule_sync?.[handle];
 const accessMeta=state.access_status?.[handle];
 const accessDays=daysUntilDate(accessMeta?.expires_on);
 const accessState=effectiveAccessStatus(accessMeta);
 const accessBlocked=['expired','reconnect','login_required'].includes(accessState);
 const accessExpires=accessMeta?.expires_on?formatDateBr(accessMeta.expires_on):'';
 const accessIssueCount=state.accounts.filter(account=>{
  const meta=state.access_status?.[account.name];
  const days=daysUntilDate(meta?.expires_on);
  return ['expired','reconnect','login_required'].includes(effectiveAccessStatus(meta))||(days!==null&&days<0);
 }).length;
 const accessExpirySoonCount=state.accounts.filter(account=>{
  const days=daysUntilDate(state.access_status?.[account.name]?.expires_on);
  return days!==null&&days>=0&&days<=7;
 }).length;
 const accessExpiryUnknownCount=state.accounts.filter(account=>!state.access_status?.[account.name]?.expires_on).length;
 const syncTime=syncMeta?.synced_at?new Date(syncMeta.synced_at):null;
 const syncFresh=!!(syncMeta?.status==='ok'&&syncTime&&!Number.isNaN(syncTime.getTime())&&(Date.now()-syncTime.getTime())<CALENDAR_FRESH_MS);
 const needsRealCalendar=mode==='free'?freeExpectedScheduled>0:mode!=='now'||overflowCount>0;
 const capacityPreview=useMemo(()=>{
  const used=state.schedule_usage?.[handle]||{};
  const days:{key:string;count:number;free:number;fits:boolean}[]=[];
  const d=tomorrowDate();
  for(let i=0;i<7;i++){
   const key=dateKey(d);
   const count=Math.max(0,used[key]||0);
   const free=Math.max(0,dailyLimit-count);
   days.push({key,count,free,fits:free>=firstDayNeed});
   d.setDate(d.getDate()+1);
  }
  return days;
 },[state.schedule_usage,handle,firstDayNeed,dailyLimit]);

  const schedulePreview=useMemo(()=>{
   const days:{date:string;times:string[]}[]=[];
   const push=(date:string,timeList:string[])=>{if(!timeList.length)return;const current=days.find(day=>day.date===date);if(current)current.times.push(...timeList);else days.push({date,times:[...timeList]});};
   if(!itemCount)return days;
   if(mode==='now'){
    push('Agora',[`${Math.min(5,itemCount)} Reel${itemCount===1?'':'s'}`]);
    if(overflowCount>0)push(startDate,Array(Math.min(dailyLimit,overflowCount)).fill(overflowTime));
   }else if(mode==='free'){
    if(freeNowCount>0)push('Agora',[`${freeNowCount} Reel${freeNowCount===1?'':'s'}`]);
    freeDays.forEach(day=>push(day.date,day.times.slice(0,day.count)));
   }else if(mode==='daynight')push(startDate,dayNightTimes.slice(0,Math.min(10,itemCount)));
   else if(mode==='five_slots')push(startDate,fiveSlotLabels(itemCount,fiveSlotTimes));
   else if(mode==='same')push(startDate,Array(Math.min(dailyLimit,itemCount)).fill(scheduleTimes[0]));
   else push(startDate,scheduleTimes.slice(0,Math.min(dailyLimit,itemCount)));
   return days;
  },[mode,itemCount,overflowCount,overflowTime,startDate,freeNowCount,freeDays,dayNightTimes,times,scheduleTimes,dailyLimit]);
  const schedulePreviewRemainder=mode==='now'?Math.max(0,overflowCount-dailyLimit):mode==='same'||mode==='spread'?Math.max(0,itemCount-dailyLimit):mode==='daynight'?Math.max(0,itemCount-10):mode==='five_slots'?Math.max(0,itemCount-25):0;

 function activateFreeDistribution(){
  setMode('free');
  setFreeNowCount(0);
  setFreeDays(makeFreeScheduleDays(itemCount,state.schedule_usage||{},handle,defaultFreeTimes(Math.min(freeScheduleLimit,itemCount)),freeScheduleLimit));
  setFreeDaysEdited(false);
 }

 function changeFreeNowCount(value:number){
  const count=Math.max(0,Math.min(itemCount,Math.floor(value)||0));
  setFreeNowCount(count);
  setFreeDaysEdited(true);
  setFreeDays(current=>reconcileFreeScheduleDays(current,itemCount-count,state.schedule_usage||{},handle,defaultFreeTimes(Math.min(freeScheduleLimit,itemCount-count)),freeScheduleLimit));
 }

 function redistributeFreeDays(remaining=itemCount-freeNowCount){
  setFreeDays(makeFreeScheduleDays(remaining,state.schedule_usage||{},handle,defaultFreeTimes(Math.min(freeScheduleLimit,remaining)),freeScheduleLimit));
  setFreeDaysEdited(false);
 }

 function changeCustomDailyGoal(value:number){
  const goal=Math.max(1,Math.min(MAX_DAILY_GOAL,Math.floor(value)||1));
  const nextLimit=network==='facebook_page'?Math.min(30,goal):Math.min(MAX_INSTAGRAM_REELS_PER_DAY,goal);
  setCustomDailyGoal(goal);
  setFreeDaysEdited(true);
  setFreeDays(current=>redistributeFreeScheduleDays(current,itemCount-freeNowCount,state.schedule_usage||{},handle,defaultFreeTimes(Math.min(nextLimit,Math.max(0,itemCount-freeNowCount))),nextLimit,dateKey(tomorrowDate())));
 }

 function freeDayCapacity(index:number){
  const day=freeDays[index];
  if(!day)return 0;
  const reserved=state.schedule_usage?.[handle]?.[day.date]||0;
  const other=freeDays.filter((candidate,i)=>i!==index&&candidate.date===day.date).reduce((total,candidate)=>total+candidate.count,0);
  return Math.max(0,dailyLimit-reserved-other);
 }

 function updateFreeDay(index:number,changes:Partial<FreeScheduleDay>){
  setFreeDaysEdited(true);
  setFreeDays(current=>current.map((day,i)=>{
   if(i!==index)return day;
   const next={...day,...changes};
   if(changes.count!==undefined){
    next.count=Math.max(1,Math.min(dailyLimit,changes.count));
    next.times=Array.from({length:next.count},(_,slot)=>day.times[slot]||'09:00');
   }
   return next;
  }));
 }

 function addFreeDay(){
  const remaining=Math.max(0,freeExpectedScheduled-freeScheduledCount);
  if(!remaining)return;
  const used=state.schedule_usage?.[handle]||{};
  const d=tomorrowDate();
  for(let offset=0;offset<366;offset++){
   const date=dateKey(d);
   const already=freeDays.filter(day=>day.date===date).reduce((total,day)=>total+day.count,0);
   const capacity=Math.max(0,dailyLimit-(used[date]||0)-already);
   if(capacity>0){
    const count=Math.min(capacity,remaining);
    setFreeDaysEdited(true);
    setFreeDays(current=>[...current,{id:Date.now()+offset,date,count,times:defaultFreeTimes(count)}]);
    return;
   }
   d.setDate(d.getDate()+1);
  }
 }

 const runningBatches=state.running_batches||[];
 const maxParallel=state.max_parallel||4;
 const runningCount=state.running_count||0;
 const channelBatches=state.batches.filter(b=>(b.network||'instagram')===network);

 const handleRunning=channelBatches.some(
  b=>b.handle===handle&&runningBatches.includes(b.id),
 );

 const parallelFull=runningCount>=maxParallel;

 const completedCount=channelBatches.filter(
  b=>b.items.length>0&&b.items.every(i=>isSent(i.status)||isFailed(i.status)),
 ).length;

 const pausedCount=channelBatches.filter(
  b=>
   !runningBatches.includes(b.id)&&
   b.status!=='Aguardando vaga'&&
   b.items.some(i=>isPending(i.status))&&
   !b.items.some(i=>needsReview(i.status)),
 ).length;

 const reviewCount=channelBatches.filter(
  b=>b.items.some(i=>needsReview(i.status)),
 ).length;
 const failedItemCount=channelBatches.reduce(
  (total,b)=>total+b.items.filter(i=>isFailed(i.status)).length,
  0,
 );

 const go=()=>action(async()=>{
  if(!profile){
   throw Error('Escolha o perfil de destino.');
  }
  if(itemCount<1){
   throw Error('Selecione pelo menos um vídeo antes de agendar.');
  }

  if(mode==='free'){
   if(freeNowCount<0||freeNowCount>itemCount){
    throw Error('Escolha uma quantidade válida para publicar agora.');
   }
   if(freeNowCount+freeScheduledCount!==itemCount){
    throw Error(`A distribuição soma ${freeNowCount+freeScheduledCount} de ${itemCount} Reels. Redistribua ou ajuste as quantidades para fechar o lote.`);
   }
   if(!freeDailyUsageValid){
    throw Error(`Uma das datas passou do limite de ${dailyLimit} Reels. Confira as vagas da agenda mLabs.`);
   }
   if(freeDays.some(day=>!/^\d{4}-\d{2}-\d{2}$/.test(day.date)||day.date<dateKey(tomorrowDate()))){
    throw Error('Escolha datas futuras para os Reels agendados.');
   }
   if(freeDays.some(day=>day.times.length<day.count||day.times.slice(0,day.count).some(time=>!/^\d{2}:\d{2}$/.test(time)))){
    throw Error('Confira os horários da distribuição livre.');
   }
   if(freePublishAt.length!==freeExpectedScheduled){
    throw Error('A quantidade de horários não corresponde aos Reels restantes.');
   }
   const deliveryMode=freeNowCount>0&&freeExpectedScheduled>0?'mixed':freeExpectedScheduled>0?'scheduled':'now';
    await onExport(deliveryMode,freePublishAt,'free',freeNowCount,dailyLimit);
   return;
  }

  if(mode==='now'){
   if(overflowCount>0){
    if(!/^\d{2}:\d{2}$/.test(overflowTime)){
     throw Error('Confira o horário dos Reels restantes.');
    }
     await onExport('now',overflowPublishAt,'standard',0,dailyLimit);
   }else{
     await onExport('now',[],'standard',0,dailyLimit);
   }
   return;
  }

  if(mode==='same'){
   if(!/^\d{2}:\d{2}$/.test(scheduleTimes[0])){
    throw Error('Confira o horário.');
   }
    await onExport('scheduled',publishAt,'standard',0,dailyLimit);
   return;
  }

  if(mode==='daynight'){
   if(dayNightTimes.some(t=>!/^[0-9]{2}:[0-9]{2}$/.test(t))){
    throw Error('Confira os cinco horários do dia e os cinco da noite.');
   }
     await onExport('scheduled',publishAt,'daynight',0,dailyLimit);
    return;
   }

  if(mode==='five_slots'){
   if(fiveSlotTimes.some(t=>!/^[0-9]{2}:[0-9]{2}$/.test(t))){
    throw Error('Confira os cinco horários de publicação.');
   }
   await onExport('scheduled',publishAt,'five_slots',0,dailyLimit);
   return;
  }

  if(scheduleTimes.some(t=>!/^\d{2}:\d{2}$/.test(t))){
   throw Error('Confira os cinco horários.');
  }

   await onExport('scheduled',publishAt,'standard',0,dailyLimit);
 });

 const panelStyle={
  display:'flex',
  flexDirection:'column' as const,
  gap:16,
 } as const;

 const summaryGrid={
  display:'grid',
  gridTemplateColumns:'repeat(auto-fit,minmax(150px,1fr))',
  gap:10,
 } as const;

 const metricStyle={
  border:'1px solid rgba(0,0,0,.08)',
  borderRadius:14,
  padding:'12px 14px',
  background:'rgba(255,255,255,.72)',
 } as const;

 const cardStyle={
  border:'1px solid rgba(0,0,0,.09)',
  borderRadius:16,
  padding:16,
  background:'#fff',
  boxShadow:'0 1px 3px rgba(0,0,0,.04)',
 } as const;

 return <section className="editor-studio mlabs-section mlabs-panel" style={panelStyle}>
  <div>
   <span className="eyebrow">PUBLICAÇÃO MLABS</span>
   <h2 style={{marginBottom:6}}>Publique do seu jeito</h2>
   <p style={{margin:0,opacity:.72}}>
    Escolha a conta, os vídeos e o ritmo. Confira a agenda antes de enviar; o Studio valida os horários na mLabs.
   </p>
  </div>

  {!!state.automation_jobs?.length&&<div className="mlabs-activity-card mlabs-automation-card" style={{...cardStyle,display:'grid',gap:8}}>
   <strong>Fluxos automáticos do Explorar</strong>
   {state.automation_jobs.slice(0,4).map(job=><div key={job.id} style={{display:'flex',flexWrap:'wrap',gap:10,alignItems:'center',padding:'7px 0',borderTop:'1px solid rgba(0,0,0,.06)'}}>
    <strong>{job.handle}</strong><span className="queue-status">{job.status}</span><small style={{opacity:.7}}>{job.message}</small>
   </div>)}
  </div>}

  <div className="mlabs-metrics" style={summaryGrid}>
   <div className="mlabs-metric" style={metricStyle}>
    <div style={{fontSize:12,opacity:.62}}>RODANDO AGORA</div>
    <strong style={{fontSize:22}}>{runningCount}/{maxParallel}</strong>
    <div style={{fontSize:13,opacity:.7}}>contas simultâneas · todas as redes</div>
   </div>

   <div className="mlabs-metric" style={metricStyle}>
    <div style={{fontSize:12,opacity:.62}}>CONCLUÍDAS</div>
    <strong style={{fontSize:22}}>{completedCount}</strong>
    <div style={{fontSize:13,opacity:.7}}>lotes finalizados</div>
   </div>

   <div className="mlabs-metric" style={metricStyle}>
    <div style={{fontSize:12,opacity:.62}}>PAUSADAS</div>
    <strong style={{fontSize:22}}>{pausedCount}</strong>
    <div style={{fontSize:13,opacity:.7}}>com Reels pendentes</div>
   </div>

   <div className="mlabs-metric" style={metricStyle}>
    <div style={{fontSize:12,opacity:.62}}>ATENÇÃO</div>
    <strong style={{fontSize:22}}>{reviewCount+accessIssueCount}</strong>
    <div style={{fontSize:13,opacity:.7}}>{accessIssueCount} acesso(s) global(is) · {reviewCount} revisão(ões) · {failedItemCount} falha(s) nesta rede</div>
   </div>
  </div>

  <details className="mlabs-access-manager" open={accessIssueCount>0||accessExpirySoonCount>0||!accessMeta?.expires_on}>
   <summary>
    <span><strong>Acessos mLabs</strong><small>{accessIssueCount
     ?`${accessIssueCount} perfil(is) precisam de atenção`
     :accessExpirySoonCount
      ?`${accessExpirySoonCount} validade(s) nos próximos 7 dias · ${accessExpiryUnknownCount} sem data conferida`
      :`${accessExpiryUnknownCount} sem data de vencimento conferida`}</small></span>
    <b>{state.accounts.length}</b>
   </summary>
   <p className="mlabs-expiry-note">Confira o vencimento no seletor de perfil da mLabs e registre aqui. Cada data fica salva separadamente no perfil correspondente.</p>
   <div className="mlabs-access-list">
    {state.accounts.map(account=>{
     const meta=state.access_status?.[account.name];
     const expiryDays=daysUntilDate(meta?.expires_on);
     const status=effectiveAccessStatus(meta);
     const firstFree=nextFreeDay(state.schedule_usage||{},account.name,dailyLimit,undefined,dailyLimit);
     const issue=['expired','reconnect','login_required'].includes(status);
     const validUntil=meta?.status==='expired'&&status==='active'&&meta.expires_on?`Válido até ${formatDateBr(meta.expires_on)}`:'';
     const statusLabel=validUntil|| (status==='expired'?'Expirado':status==='reconnect'?'Troca pendente':status==='login_required'?'Login necessário':status==='active'?'Ativo':status==='connected'?'Conectado':'Não verificado');
     const savedExpiry=meta?.expires_on||'';
     const expiryValue=Object.prototype.hasOwnProperty.call(expiryDrafts,account.name)?expiryDrafts[account.name]:savedExpiry;
     const expiryChanged=expiryValue!==savedExpiry;
     const expiryTone=expiryDays!==null&&expiryDays<0?'expired':expiryDays!==null&&expiryDays<=7?'soon':'';
     return <div className={'mlabs-access-row '+(issue?'attention ':'')+status} key={account.id}>
      <div className="mlabs-access-row-main">
       <strong>{account.name}</strong>
       <span className={'mlabs-access-pill '+status}>{statusLabel}</span>
       <small>Primeiro dia com {dailyLimit} vagas: {formatDateBr(firstFree)}</small>
       <small className={'mlabs-expiry-label '+expiryTone}>{expiryLabel(savedExpiry)}</small>
       <div className="mlabs-expiry-edit">
        <label>
         <span>Vencimento conferido na mLabs</span>
         <input type="date" value={expiryValue} onChange={event=>setExpiryDrafts(current=>({...current,[account.name]:event.target.value}))}/>
        </label>
        <button type="button" className="button secondary" disabled={!!accessBusy||!expiryChanged} onClick={()=>void saveMlabsExpiry(account.id,account.name,expiryValue)}>
         {accessBusy==='expiry:'+account.id?'Salvando…':'Salvar data'}
        </button>
        {savedExpiry&&<button type="button" className="button secondary" disabled={!!accessBusy} onClick={()=>void saveMlabsExpiry(account.id,account.name,'')}>Limpar</button>}
       </div>
      </div>
      <div className="mlabs-access-row-actions">
       <button type="button" className="button secondary" disabled={!!accessBusy} onClick={()=>void openMlabsAccess(account.id)}>Abrir</button>
       {status==='reconnect'
        ?<button type="button" className="button primary" disabled={!!accessBusy} onClick={()=>void verifyMlabsAccess(account.id,account.name)}>Validar</button>
        :issue&&<button type="button" className="button secondary" disabled={!!accessBusy} onClick={()=>void replaceMlabsAccess(account.id,account.name)}>Trocar acesso</button>}
      </div>
     </div>
    })}
   </div>
  </details>

  <div className="mlabs-account-card" style={{
   ...cardStyle,
   display:'grid',
   gap:12,
   background:'linear-gradient(180deg,#ffffff,#fafbfc)',
  }}>
   {setupContent}
   <div className="mlabs-account-summary" style={{
    display:'flex',
    justifyContent:'space-between',
    gap:16,
    alignItems:'flex-start',
    flexWrap:'wrap',
   }}>
    <div>
     <div style={{fontSize:12,opacity:.58}}>CONTA SELECIONADA</div>
     <strong style={{fontSize:18}}>{handle||'Nenhuma conta selecionada'}</strong>
     <div style={{fontSize:13,opacity:.72,marginTop:3}}>
      {!handle
       ?'Escolha uma conta e selecione os vídeos do lote para continuar.'
       :!itemCount
       ?'Selecione os videos do lote para calcular a publicacao.'
       :mode==='now'
        ?overflowCount>0
         ?`5 Reels agora · ${overflowCount} restante${overflowCount===1?'':'s'} a partir de ${formatDateBr(startDate)} às ${overflowTime}`
         :`${itemCount} Reel${itemCount===1?'':'s'} serão publicado${itemCount===1?'':'s'} agora`
        :mode==='same'
        ?`Próximo lote: ${formatDateBr(startDate)} · ${dailyLimit} Reels juntos às ${scheduleTimes[0]}`
       :mode==='daynight'
        ?`Próximo lote: ${formatDateBr(startDate)} · 5 de dia + 5 à noite`
       :mode==='five_slots'
        ?`Próximo lote: ${formatDateBr(startDate)} · 5 em cada horário (${fiveSlotTimes.join(' · ')})`
       :mode==='free'
        ?'Distribuição personalizada definida abaixo.'
        :`Próximo lote: ${formatDateBr(startDate)} · ${scheduleTimes.join(' · ')}`}
     </div>
    </div>

    <div className={'mlabs-access-pill '+accessState}>
     {accessState==='expired'
      ?'mLabs expirado'
      :accessState==='reconnect'
       ?'Novo acesso pendente'
       :accessState==='login_required'
        ?'Login necessário'
        :accessState==='active'
         ?'mLabs ativo'
         :accessState==='connected'
          ?'mLabs conectado'
          :parallelFull&&!handleRunning
           ?'As 3 vagas estão ocupadas'
           :handleRunning
            ?'Esta conta já está rodando'
            :'Acesso não verificado'}
    </div>
   </div>

   <div className={'mlabs-current-expiry '+(accessDays!==null&&accessDays<0?'expired':accessDays!==null&&accessDays<=7?'soon':'')}>
    <strong>Validade deste perfil</strong>
    <span>{expiryLabel(accessMeta?.expires_on)}</span>
    <small>{accessMeta?.expires_on?'Data registrada separadamente para este perfil mLabs.':'Confira a data na mLabs e registre no bloco “Acessos mLabs”.'}</small>
   </div>

   {profile&&accessBlocked&&<div id={'mlabs-access-profile-'+profile} className={'mlabs-access-alert '+accessState}>
    <div>
     <strong>
      {accessState==='expired'
       ?'mLabs expirado — reconexão necessária'
       :accessState==='login_required'
        ?'Sessão mLabs precisa de login'
        :'Novo acesso mLabs ainda não validado'}
     </strong>
     <small>
      {accessExpires?`Validade registrada: ${accessExpires}. `:''}
      {accessMeta?.message||`Abra um acesso válido, conecte ${network==='facebook_page'?'a Página do Facebook':'o Instagram'} correto e valide novamente.`}
     </small>
    </div>
    <div className="mlabs-access-actions">
     {accessState!=='reconnect'&&<button type="button" className="button secondary" disabled={!!accessBusy||handleRunning} onClick={()=>void replaceMlabsAccess()}>
      {accessBusy===profile?'Abrindo…':'Trocar acesso mLabs'}
     </button>}
     {accessState==='reconnect'&&<>
      <button type="button" className="button secondary" disabled={!!accessBusy} onClick={()=>void openMlabsAccess()}>
       Abrir mLabs
      </button>
      <button type="button" className="button primary" disabled={!!accessBusy} onClick={()=>void verifyMlabsAccess()}>
       {accessBusy===profile?'Validando…':'Validar novo acesso'}
      </button>
     </>}
    </div>
   </div>}

   {accessMessage&&<div className="mlabs-access-message">{accessMessage}</div>}

   <div className="mlabs-date-block" style={{display:'grid',gap:6}}>
    <div className="mlabs-step-heading"><span>3</span><strong>{mode==='free'?'Agenda e vagas':'A partir de'}</strong></div>
    {mode!=='free'&&(mode!=='now'||overflowCount>0)&&<div className="mlabs-date-control">
     <input
      aria-label="Data da primeira publicação"
      type="date"
      value={startDate}
      disabled={!profile||itemCount<1||pending||syncing||(mode==='now'&&overflowCount===0)}
      min={dateKey(tomorrowDate())}
      onChange={e=>{
       if(!handle)return;
       const safe=nextFreeDay(state.schedule_usage||{},handle,firstDayNeed,e.target.value,dailyLimit);
       setDatesByHandle(old=>({...old,[handle]:safe}));
      }}
     />
     <label className="mlabs-first-time"><span>Horário</span><input aria-label="Horário da primeira publicação" type="time" value={mode==='five_slots'?fiveSlotTimes[0]:network==='facebook_page'?facebookTimes[0]:times[0]} disabled={!profile||itemCount<1||pending||syncing} onChange={event=>mode==='five_slots'?setFiveSlotTimes(old=>old.map((time,index)=>index===0?event.target.value:time)):network==='facebook_page'?setFacebookTimes(old=>old.map((time,index)=>index===0?event.target.value:time)):setTimes(old=>old.map((time,index)=>index===0?event.target.value:time))}/></label>
    </div>}
    {mode!=='free'&&<div style={{fontSize:12,opacity:.58}}>
    {!profile
      ?'Escolha uma conta de destino e selecione os vídeos do lote para montar a prévia.'
      :!itemCount
       ?'Escolha uma pasta com vídeos MP4; a prévia mostrará o que será publicado agora ou agendado.'
      :mode==='now'&&overflowCount===0
       ?`${itemCount} Reel${itemCount===1?'':'s'} serão publicado${itemCount===1?'':'s'} agora. Este modo não reserva horários futuros.`
      :mode==='now'
       ?`Primeiro dia com espaço para os próximos Reels. O Studio cruza o histórico local com o calendário real da mLabs.`
       :`O Studio procura o primeiro dia com espaço para até ${dailyLimit} Reels.`}
    </div>}
    {needsRealCalendar&&<div className={'mlabs-calendar-sync '+(syncFresh?'ok':syncMeta?.status==='error'?'error':'pending')}>
     <div>
      <strong>{syncing?'Verificando agenda real…':syncFresh?'Agenda real da mLabs verificada':'Agenda real ainda não verificada'}</strong>
      <small>
       {syncing
        ?'Lendo o calendário salvo desta conta.'
        :syncFresh&&syncTime
         ?`Sincronizado às ${syncTime.toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit'})} · conferido até ${syncMeta?.end_day?formatDateBr(syncMeta.end_day):'os próximos meses'}. O GO reconfere a mLabs antes de gravar o lote.`
         :readableCalendarError(syncMeta?.error)||syncMessage||'Sincronize antes de agendar. O GO também faz uma conferência final na agenda real da mLabs.'}
      </small>
     </div>
     <button type="button" className="button secondary" disabled={syncing||pending||!profile} onClick={()=>void syncRealCalendar(false)}>
      {syncing?'Sincronizando…':'Sincronizar agora'}
     </button>
    </div>}
    {needsRealCalendar&&<div style={{display:'grid',gap:7}}>
     <div style={{display:'flex',justifyContent:'space-between',gap:10,alignItems:'baseline',flexWrap:'wrap'}}>
      <strong style={{fontSize:11}}>Capacidade conferida</strong>
      <small style={{fontSize:9,opacity:.58}}>mLabs real + reservas pendentes do Studio</small>
     </div>
     <div className="mlabs-capacity-preview">
      {capacityPreview.map(day=><div key={day.key} className={'mlabs-capacity-day '+(day.key===startDate?'selected ':'')+(day.free===0?'full':day.fits?'free':'partial')}>
       <span>{formatDateBr(day.key).slice(0,5)}</span>
       <strong>{Math.min(day.count,dailyLimit)}/{dailyLimit}</strong>
       <small>{day.key===startDate?'vai usar':day.free===0?'cheio':day.fits?(day.free+' vaga'+(day.free===1?'':'s')):('só '+day.free+' vaga'+(day.free===1?'':'s'))}</small>
      </div>)}
     </div>
    </div>}
   </div>

   <div className="mlabs-publish-block" style={{display:'grid',gap:8}}>
    <div className="mlabs-step-heading"><span>4</span><strong>Como publicar</strong></div>
    {network==='facebook_page'&&<label className="field-label mlabs-facebook-daily-limit">Limite de Reels por dia na Página<input aria-label="Limite diário de Reels do Facebook" type="number" min={1} max={30} step={1} value={facebookDailyLimit} disabled={pending||syncing} onChange={event=>{const next=Math.max(1,Math.min(30,Math.floor(Number(event.target.value)||1)));setFacebookDailyLimit(next);setFacebookTimes(Array.from({length:30},(_,index)=>distributedHour(index,next)))}}/><small>Escolha de 1 a 30 por dia. Use "Todos no mesmo horário" para agendar o lote inteiro junto no horário definido acima; o Studio confere as vagas reais na mLabs.</small></label>}
    <div className="mlabs-publish-modes" style={{
     display:'grid',
     gap:8,
    }}>
     <button
      type="button"
      className={'mlabs-mode-card '+(mode==='now'?'selected':'')}
      data-mode="now"
      aria-pressed={mode==='now'}
      disabled={pending||syncing}
      onClick={()=>setMode('now')}
     >
      <span className="mlabs-mode-visual" aria-hidden="true"><i/><i/><i/><i/><i/></span>
      <span className="mlabs-mode-copy"><strong>Publicar agora</strong><small>Até 5 Reels agora; o restante segue para a agenda.</small></span>
      {mode==='now'&&<span className="mlabs-mode-check" aria-hidden="true">✓</span>}
     </button>

     <button
      type="button"
      className={'mlabs-mode-card '+(mode==='same'?'selected':'')}
      data-mode="same"
      aria-pressed={mode==='same'}
      disabled={pending||syncing}
      onClick={()=>setMode('same')}
     >
      <span className="mlabs-mode-visual" aria-hidden="true"><i/><i/><i/><i/><i/></span>
      <span className="mlabs-mode-copy"><strong>Todos no mesmo horário</strong><small>Ideal para publicar os vídeos em conjunto.</small></span>
      {mode==='same'&&<span className="mlabs-mode-check" aria-hidden="true">✓</span>}
     </button>

     <button
      type="button"
      className={'mlabs-mode-card '+(mode==='spread'?'selected':'')}
      data-mode="spread"
      aria-pressed={mode==='spread'}
      disabled={pending||syncing}
      onClick={()=>setMode('spread')}
     >
      <span className="mlabs-mode-visual" aria-hidden="true"><i/><i/><i/><i/><i/></span>
      <span className="mlabs-mode-copy"><strong>{network==='facebook_page'?`${facebookDailyLimit} por dia`:'5 por dia'}</strong><small>Distribuídos entre 09h e 22h.</small></span>
      {mode==='spread'&&<span className="mlabs-mode-check" aria-hidden="true">✓</span>}
     </button>

      {network==='instagram'&&supportsDaynight&&<button
      type="button"
      className={'mlabs-mode-card '+(mode==='daynight'?'selected':'')}
      data-mode="daynight"
      aria-pressed={mode==='daynight'}
      disabled={pending||syncing}
      onClick={()=>setMode('daynight')}
     >
      <span className="mlabs-mode-visual" aria-hidden="true"><i/><i/><i/><i/><i/></span>
      <span className="mlabs-mode-copy"><strong>Dia e noite</strong><small>Até 5 durante o dia e 5 à noite.</small></span>
      {mode==='daynight'&&<span className="mlabs-mode-check" aria-hidden="true">✓</span>}
     </button>}

     {network==='instagram'&&supportsFiveSlots&&<button
      type="button"
      className={'mlabs-mode-card '+(mode==='five_slots'?'selected':'')}
      data-mode="five_slots"
      aria-pressed={mode==='five_slots'}
      disabled={pending||syncing}
      onClick={()=>setMode('five_slots')}
     >
      <span className="mlabs-mode-visual" aria-hidden="true"><i/><i/><i/><i/><i/></span>
      <span className="mlabs-mode-copy"><strong>5 em cada horário</strong><small>5 Reels às 09h, 11h, 14h, 17h e 20h · até 25 por dia.</small></span>
      {mode==='five_slots'&&<span className="mlabs-mode-check" aria-hidden="true">✓</span>}
     </button>}

     {supportsFree&&<button
      type="button"
      className={'mlabs-mode-card '+(mode==='free'?'selected':'')}
      data-mode="free"
      aria-pressed={mode==='free'}
      disabled={pending||syncing}
      onClick={activateFreeDistribution}
     >
      <span className="mlabs-mode-visual" aria-hidden="true"><i/><i/><i/><i/><i/></span>
      <span className="mlabs-mode-copy"><strong>{mode==='free'&&network==='instagram'?`Personalizado · meta ${customDailyGoal}/dia`:'Personalizado'}</strong><small>Escolha quantidades, datas e horários.</small></span>
      {mode==='free'&&<span className="mlabs-mode-check" aria-hidden="true">✓</span>}
     </button>}
    </div>
    <div style={{display:'flex',alignItems:'center',justifyContent:'space-between',gap:10,flexWrap:'wrap',padding:'9px 11px',border:'1px solid rgba(44,110,190,.14)',borderRadius:10,background:'rgba(246,250,255,.75)'}}>
     <small style={{flex:'1 1 280px',opacity:.72}}>{preferencesLoading?'Carregando padrão deste perfil…':mode==='now'?'Escolha um modo de agendamento para salvar o padrão deste perfil.':'Salve modo, meta e horários para reutilizá-los neste perfil. Legenda e capa já ficam salvas por perfil nas configurações da conta.'}{preferencesMessage&&<><br/><strong>{preferencesMessage}</strong></>}</small>
     <button type="button" className="button secondary" disabled={!profile||preferencesLoading||preferencesBusy||pending||syncing||mode==='now'} onClick={()=>void savePublishPreferences()}>
      {preferencesBusy?'Salvando padrão…':'Salvar padrão deste perfil'}
     </button>
    </div>
   </div>

   {mode==='free'&&<section className="mlabs-free-distribution" aria-label="Distribuição personalizada">
    <div className="mlabs-free-header"><div><strong>Distribuição personalizada</strong><small>Defina o que sai agora e como dividir o restante.</small></div><strong className="mlabs-free-total">{freeNowCount} agora · {freeScheduledCount} agendados · {itemCount} no lote</strong></div>
    <div className="mlabs-free-quick-fields">
     <label className="field-label">Publicar agora<input aria-label="Reels para publicar agora" type="number" min={0} max={itemCount} step={1} value={freeNowCount} disabled={pending||syncing||itemCount===0} onChange={event=>changeFreeNowCount(Number(event.target.value))}/></label>
     <button type="button" className="button secondary" disabled={pending||syncing||itemCount===0||freeNowCount===itemCount} onClick={()=>changeFreeNowCount(itemCount)}>Todos agora</button>
     {network==='instagram'&&<label className="field-label">Meta interna/dia<input aria-label="Meta interna de Reels por dia" type="number" min={1} max={MAX_DAILY_GOAL} step={1} value={customDailyGoal} disabled={pending||syncing} onChange={event=>changeCustomDailyGoal(Number(event.target.value))}/></label>}
    </div>
    {network==='instagram'&&<div className="mlabs-free-goals" aria-label="Metas diárias rápidas">{[5,10,20,40,60,80,100].map(goal=><button key={goal} type="button" aria-pressed={customDailyGoal===goal} disabled={pending||syncing} onClick={()=>changeCustomDailyGoal(goal)}>{goal}/dia</button>)}</div>}
    <div className="mlabs-free-cap-note" role="note">{network==='instagram'?(customDailyGoal>MAX_INSTAGRAM_REELS_PER_DAY?`Meta interna: ${customDailyGoal}/dia. O Studio agenda até ${MAX_INSTAGRAM_REELS_PER_DAY} por perfil/dia e distribui o restante.`:`A meta soma os Reels já na agenda da mLabs com os deste lote. Limite do Studio: ${MAX_INSTAGRAM_REELS_PER_DAY} por perfil/dia.`):'O limite da Página e as vagas da mLabs são conferidos antes de agendar.'} A publicação só começa quando você confirmar.</div>
    <div className="mlabs-free-status" role="status"><strong>{freeUnassigned===0?'Distribuição completa':freeUnassigned>0?`${freeUnassigned} Reel(s) sem data`:`${Math.abs(freeUnassigned)} Reel(s) a mais que o lote`}</strong><span>{freeDays.length} dia(s) de publicação</span></div>
    <div className="mlabs-free-days">
     {freeDays.map((day,index)=>{
      const capacity=freeDayCapacity(index);
      const used=state.schedule_usage?.[handle]?.[day.date]||0;
      const assignedElsewhere=freeDays.filter((candidate,i)=>i!==index&&candidate.date===day.date).reduce((total,candidate)=>total+candidate.count,0);
      const dateCapacity=Math.max(0,dailyLimit-used-assignedElsewhere);
      return <article key={day.id} className="mlabs-free-day">
       <div className="mlabs-free-day-fields">
        <label className="field-label">Data<input type="date" min={dateKey(tomorrowDate())} value={day.date} disabled={pending||syncing} onChange={event=>updateFreeDay(index,{date:event.target.value})}/></label>
        <label className="field-label">Reels deste lote<select value={day.count} disabled={pending||syncing} onChange={event=>updateFreeDay(index,{count:Number(event.target.value)})}>{Array.from({length:Math.max(day.count,capacity)},(_,slot)=>slot+1).map(count=><option key={count} value={count} disabled={count>capacity}>{count}{count>capacity?' · sem vaga':''}</option>)}</select></label>
        <div className="mlabs-free-day-capacity" data-ok={day.count<=capacity}>{used+assignedElsewhere} já na agenda + {day.count} deste lote = {used+assignedElsewhere+day.count}/{dailyLimit} · {Math.max(0,dailyLimit-used-assignedElsewhere-day.count)} vaga(s) livre(s) após este lote</div>
        <button type="button" className="button secondary mlabs-free-remove-day" disabled={pending||syncing||freeDays.length===1} onClick={()=>{setFreeDaysEdited(true);setFreeDays(current=>current.filter((_,i)=>i!==index))}}>Remover dia</button>
       </div>
       <div className="mlabs-free-times">
        <strong>Horários deste dia</strong>
        <div>{day.times.slice(0,day.count).map((time,slot)=><label className="field-label" key={`${day.id}-${slot}`}><span>{slot+1}</span><input aria-label={`Horário ${slot+1} de ${formatDateBr(day.date)}`} type="time" value={time} disabled={pending||syncing} onChange={event=>{setFreeDaysEdited(true);setFreeDays(current=>current.map((candidate,i)=>i===index?{...candidate,times:candidate.times.map((value,n)=>n===slot?event.target.value:value)}:candidate))}}/></label>)}</div>
       </div>
      </article>;
     })}
    </div>
    <div className="mlabs-free-footer"><button type="button" className="button secondary" disabled={pending||syncing||freeUnassigned<=0} onClick={addFreeDay}>Adicionar dia</button><button type="button" className="button secondary" disabled={pending||syncing||!handle} onClick={()=>redistributeFreeDays()}>Distribuir restante automaticamente</button></div>
   </section>}

   {mode==='now'&&overflowCount>0&&<div className="mlabs-same-note" style={{
    display:'grid',
    gap:8,
    fontSize:13,
    padding:'10px 12px',
    borderRadius:10,
    background:'#fff7e3',
    color:'#7a5400',
   }}>
    <div>
     <strong>Até 5 Reels serão publicados agora.</strong> Os {overflowCount} restantes serão agendados em grupos de até {dailyLimit} por dia,
     começando em <strong>{formatDateBr(startDate)}</strong>.
    </div>
    <label className="field-label" style={{maxWidth:230}}>
     Horário dos próximos dias
     <input type="time" value={overflowTime} onChange={e=>setOverflowTime(e.target.value)}/>
    </label>
   </div>}

   {mode==='same'&&<div className="mlabs-same-note" style={{
    fontSize:13,
    padding:'10px 12px',
    borderRadius:10,
    background:'#fff7e3',
    color:'#7a5400',
   }}>
    Os {dailyLimit} Reels deste dia serão agendados exatamente no mesmo horário: <strong>{scheduleTimes[0]}</strong>.
    Se houver mais vídeos, o próximo grupo irá para o próximo dia com espaço nesse mesmo horário.
   </div>}

   {mode==='daynight'&&<div className="mlabs-same-note" style={{
    fontSize:13,
    padding:'10px 12px',
    borderRadius:10,
    background:'#fff7e3',
    color:'#7a5400',
   }}>
    Padrão: 5 Reels às 09:00 e 5 às 21:00 (horário local). Você pode ajustar cada horário em “Configurar 10 horários”. Lotes maiores continuam nos dias seguintes.
   </div>}

   {mode==='five_slots'&&<div className="mlabs-same-note" style={{fontSize:13,padding:'10px 12px',borderRadius:10,background:'#fff7e3',color:'#7a5400'}}>
    Até 5 Reels em cada horário: <strong>{fiveSlotTimes.join(' · ')}</strong>. São até 25 por dia; os lotes maiores continuam nos próximos dias com espaço na agenda.
   </div>}

   <div className="mlabs-go-row" style={{
    display:'flex',
    gap:8,
    flexWrap:'wrap',
   }}>
    <button
     className="button primary"
     disabled={!profile||itemCount<1||(disabled&&mode==='now')||pending||syncing||accessBlocked||(mode==='now'&&handleRunning)||(needsRealCalendar&&!syncFresh)||(mode==='free'&&(freeUnassigned!==0||!freeDailyUsageValid))}
     onClick={go}
    >
     {!profile
      ?'Escolha uma conta'
      :itemCount<1
       ?'Selecione os vídeos'
       :mode==='now'&&handleRunning
      ?'Rodando agora'
      :handleRunning||parallelFull
         ?'Adicionar à fila de publicação'
        :mode==='now'
         ?overflowCount>0
          ?`GO · 5 agora + ${overflowCount} agendado${overflowCount===1?'':'s'}`
          :'GO · Publicar agora'
         :mode==='same'
          ?`GO · Agendar ${dailyLimit} juntos às ${scheduleTimes[0]}`
         :mode==='daynight'
           ?'GO · Agendar 5 de dia + 5 à noite'
         :mode==='five_slots'
           ?`GO · Agendar ${itemCount} Reels · até 25/dia`
           :mode==='free'
            ?freeNowCount===itemCount&&itemCount>0
             ?`GO · Publicar todos os ${itemCount} agora`
             :freeNowCount>0
              ?`GO · ${freeNowCount} agora + ${freeScheduledCount} agendados`
              :`GO · Agendar ${freeScheduledCount} Reels`
            :`GO · Agendar até ${dailyLimit} distribuídos`}
    </button>

    {mode!=='now'&&mode!=='free'&&<button
     className="button secondary"
     type="button"
     disabled={pending}
     onClick={()=>setShowSchedule(v=>!v)}
    >
     {showSchedule
      ?'Ocultar horário'
      :mode==='same'
       ?'Escolher horário'
       :mode==='daynight'
        ?'Configurar 10 horários'
       :mode==='five_slots'
        ?'Configurar 5 horários'
        :'Configurar horários'}
    </button>}
   </div>

   {showSchedule&&mode==='daynight'&&<div className="mlabs-times" style={{display:'grid',gap:12}}>
    <div>
     <strong>Durante o dia · 5 Reels</strong>
     <div className="mlabs-times" style={{marginTop:8}}>
      {dayNightTimes.slice(0,5).map((time,i)=><label className="field-label" key={`day-${i}`}>
       Reel {i+1}
       <input type="time" value={time} onChange={e=>setDayNightTimes(old=>old.map((t,n)=>n===i?e.target.value:t))}/>
      </label>)}
     </div>
   </div>
    <div>
     <strong>À noite · 5 Reels</strong>
     <div className="mlabs-times" style={{marginTop:8}}>
      {dayNightTimes.slice(5,10).map((time,i)=><label className="field-label" key={`night-${i}`}>
       Reel {i+6}
       <input type="time" value={time} onChange={e=>setDayNightTimes(old=>old.map((t,n)=>n===i+5?e.target.value:t))}/>
      </label>)}
     </div>
    </div>
   </div>}

   {showSchedule&&mode==='five_slots'&&<div className="mlabs-times">
    {fiveSlotTimes.map((time,index)=><label className="field-label" key={`five-slot-${index}`}>
     Horário {index+1} · 5 Reels
     <input type="time" value={time} onChange={event=>setFiveSlotTimes(old=>old.map((value,i)=>i===index?event.target.value:value))}/>
    </label>)}
   </div>}

   {showSchedule&&mode!=='now'&&mode!=='daynight'&&mode!=='five_slots'&&mode!=='free'&&<div className="mlabs-times">
    {(mode==='same'?[0]:Array.from({length:dailyLimit},(_,index)=>index)).map(i=><label className="field-label" key={i}>
     {mode==='same'?`Horário dos ${dailyLimit} Reels`:`Reel ${i+1}`}
     <input
      type="time"
      value={network==='facebook_page'?facebookTimes[i]:times[i]}
      onChange={e=>
       network==='facebook_page'?setFacebookTimes(old=>old.map((t,n)=>n===i?e.target.value:t)):setTimes(old=>old.map((t,n)=>n===i?e.target.value:t))
      }
     />
    </label>)}
   </div>}
  </div>

  <aside className="mlabs-agenda-preview" aria-label="Prévia real da agenda de publicação">
   <div className="mlabs-agenda-preview-head"><div><strong>Prévia da agenda</strong><small>{itemCount} Reel(is) · {schedulePreview.filter(day=>day.date!=='Agora').length} dia(s) agendado(s)</small></div><span className={syncFresh?'verified':'preview-only'}>{syncFresh?'Agenda conferida':'Prévia'}</span></div>
   {!itemCount?<div className="mlabs-agenda-empty">Selecione uma pasta de vídeos para visualizar os horários previstos.</div>:<div className="mlabs-agenda-preview-days">{schedulePreview.map(day=><div className="mlabs-agenda-preview-day" key={day.date}><strong>{day.date==='Agora'?'Publicar agora':formatDateBr(day.date)}</strong><div>{day.times.map((time,index)=><span key={`${day.date}-${index}`}>{time}</span>)}</div></div>)}</div>}
   {schedulePreviewRemainder>0&&<small className="mlabs-agenda-preview-note">+ {schedulePreviewRemainder} Reel(is) nos próximos dias com horário livre.</small>}
   <small className="mlabs-agenda-preview-note">Prévia baseada na agenda salva. O Studio confere a agenda real da mLabs antes de enviar.</small>
  </aside>

   {error&&<div
   role="alert"
   style={{
    border:'1px solid #e7b6b6',
    background:'#fff4f4',
    color:'#8f2f2f',
    padding:'12px 14px',
    borderRadius:12,
   }}
  >
   <strong>Não foi possível continuar.</strong>
   <div style={{marginTop:3}}>{error}</div>
  </div>}

   <div className="mlabs-activity-heading" style={{
   display:'flex',
   justifyContent:'space-between',
   alignItems:'center',
   gap:10,
   flexWrap:'wrap',
  }}>
   <div>
    <strong>Atividade recente · {network==='facebook_page'?'Facebook Página':'Instagram'}</strong>
    <div style={{fontSize:13,opacity:.65}}>
     {network==='facebook_page'?'Facebook Página':'Instagram'} · os nomes dos arquivos ficam escondidos para deixar a tela mais limpa.
    </div>
   </div>

   {state.batches.length>0&&<button
    className="button secondary"
    disabled={pending}
    onClick={async()=>{
     if(await confirm({title:'Limpar atividades de todas as redes?',message:'Remove o histórico concluído de Instagram e Facebook. Lotes vinculados a fluxos automáticos ativos ou pausados serão mantidos para preservar o acompanhamento. Os vídeos do computador serão preservados.',confirmLabel:'Limpar histórico',danger:true})){
      void action(()=>api('clear',{}));
     }
    }}
   >
    Limpar atividades
   </button>}
  </div>

  <div className="mlabs-batch-list" style={{display:'grid',gap:10}}>
   {channelBatches.map(b=>{
    const batchRunning=runningBatches.includes(b.id);
    const friendly=friendlyBatchStatus(b,batchRunning);
    const sent=b.items.filter(i=>isSent(i.status)).length;
    const pendingItems=b.items.filter(i=>isPending(i.status)).length;
    const reviewItems=b.items.filter(i=>needsReview(i.status)).length;
    const failedItems=b.items.filter(i=>isFailed(i.status)).length;
    const total=Math.max(b.items.length,1);
    const progress=Math.round((sent/total)*100);
    const isComplete=sent===b.items.length&&b.items.length>0;
    const batchAccessState=effectiveAccessStatus(state.access_status?.[b.handle]);
    const batchAccessBlocked=['expired','reconnect','login_required'].includes(batchAccessState);
    const batchProfileId=state.accounts.find(account=>account.name===b.handle)?.id||'';

    return <article className="mlabs-activity-card" key={b.id} style={cardStyle}>
     <div style={{
      display:'flex',
      justifyContent:'space-between',
      alignItems:'flex-start',
      gap:12,
      flexWrap:'wrap',
     }}>
      <div style={{minWidth:220,flex:'1 1 280px'}}>
       <div style={{
        display:'flex',
        alignItems:'center',
        gap:8,
        marginBottom:4,
       }}>
        <strong style={{fontSize:17}}>{b.handle}</strong>
        <span className={'mlabs-network-badge '+(b.network==='facebook_page'?'facebook':'instagram')}>{b.network==='facebook_page'?'Facebook Página':'Instagram'}</span>
        {b.test_reels===1&&<span style={{display:'inline-flex',padding:'4px 8px',borderRadius:999,background:'#fff1cc',color:'#8b5700',fontSize:11,fontWeight:700}}>Reels de teste · {b.test_reels_option==='Automatico'?'Automático':'Manual'}</span>}
        <span style={{
         display:'inline-flex',
         alignItems:'center',
         gap:5,
         padding:'4px 8px',
         borderRadius:999,
         background:friendly.bg,
         color:friendly.tone,
         fontSize:12,
         fontWeight:700,
        }}>
         <span>{friendly.icon}</span>
         {friendly.label}
        </span>
       </div>

       <div style={{fontSize:14,opacity:.72}}>
        {friendly.message}
       </div>
       {pendingItems>0&&nextPendingTime(b)&&<div style={{fontSize:12,color:'#8b641e',marginTop:5}}>Próximo Reel pendente: {nextPendingTime(b)}</div>}
      </div>

      <div style={{
       display:'flex',
       gap:8,
       alignItems:'center',
       flexWrap:'wrap',
      }}>
       {batchRunning&&!b.remote_executor&&<button
        className="button secondary"
        disabled={pending}
        onClick={()=>action(()=>api('stop',{batch:b.id}))}
       >
        Parar
       </button>}

       {!batchRunning&&!b.remote_executor&&pendingItems>0&&b.status!=='Aguardando vaga'&&!batchAccessBlocked&&<button
        className="button primary"
        disabled={pending}
        onClick={()=>action(()=>api('start',{batch:b.id}))}
       >
        {reviewItems>0?'Continuar os restantes':b.status.includes('horário expirou')?'Atualizar horários e retomar':'Retomar'} {pendingItems} pendente{pendingItems>1?'s':''}
       </button>}

       {!batchRunning&&!b.remote_executor&&pendingItems>0&&batchAccessBlocked&&batchProfileId&&(
        batchAccessState==='reconnect'
         ?<button className="button primary" disabled={!!accessBusy} onClick={()=>void verifyMlabsAccess(batchProfileId,b.handle)}>Validar novo acesso</button>
         :<button className="button primary" disabled={!!accessBusy} onClick={()=>void replaceMlabsAccess(batchProfileId,b.handle)}>Trocar acesso mLabs</button>
       )}

       {b.status==='Aguardando vaga'&&<button className="button secondary" disabled={pending} onClick={()=>action(()=>api('delete',{batch:b.id}))}>Retirar da fila</button>}

       {!batchRunning&&!(b.remote_executor&&b.remote_active)&&<button
        className="button secondary"
        disabled={pending}
        onClick={async()=>{
         if(await confirm({title:`Excluir atividade de ${b.handle}?`,message:'Esta atividade sairá do histórico. Os arquivos de vídeo continuarão no computador.',confirmLabel:'Excluir atividade',danger:true})){
          void action(()=>api('delete',{batch:b.id}));
         }
        }}
       >
        Excluir atividade
       </button>}
      </div>
     </div>

     <div style={{
      height:7,
      borderRadius:999,
      background:'#edf0f2',
      overflow:'hidden',
      marginTop:13,
     }}>
      <div style={{
       height:'100%',
       width:`${progress}%`,
       borderRadius:999,
       background:isComplete?'#2a8a5b':'#3977b8',
       transition:'width .25s ease',
      }}/>
     </div>

     <div style={{
      display:'flex',
      justifyContent:'space-between',
      marginTop:6,
      fontSize:12,
      opacity:.62,
     }}>
      <span>{sent}/{b.items.length} concluídos</span>
      <span>{progress}%</span>
     </div>

     <details style={{marginTop:12}} open={failedItems>0}>
      <summary style={{
       cursor:'pointer',
       fontSize:13,
       opacity:.76,
       userSelect:'none',
      }}>
       Ver detalhes
      </summary>

      <div style={{
       marginTop:10,
       display:'grid',
       gap:7,
      }}>
       <div style={{
        fontSize:12,
        padding:'8px 10px',
        borderRadius:9,
        background:'#f7f8fa',
        opacity:.75,
       }}>
        Status técnico: {b.status}
       </div>

        {b.items.map((i,index)=><div
        className="editor-export-job"
        key={i.id}
        style={{
         display:'grid',
         gridTemplateColumns:'32px minmax(0,1fr) auto',
         alignItems:'center',
         gap:8,
        }}
       >
        <span style={{opacity:.55}}>{index+1}.</span>

        <strong style={{
         overflow:'hidden',
         textOverflow:'ellipsis',
         whiteSpace:'nowrap',
         fontSize:13,
        }}>
         {i.name}
        </strong>

        <span style={{fontSize:12,opacity:.72}}>
         {isSent(i.status)
          ?'Concluído'
          :isPending(i.status)
           ?'Pendente'
           :needsReview(i.status)
            ?'Conferir'
            :isFailed(i.status)
             ?'Falhou'
            :i.status}
        </span>

        {isFailed(i.status)&&<div
         className="panel-actions"
         style={{gridColumn:'2 / -1',justifyContent:'space-between',alignItems:'center',gap:8}}
        >
         <small style={{flex:'1 1 220px',color:'#8a5700'}}>
          {i.status.replace(/^Falhou:\s*/i,'')}
         </small>
         <button
          className="button secondary"
          disabled={pending||batchRunning}
          onClick={async()=>{
           if(await confirm({
            title:'Tentar este Reel novamente?',
            message:'A falha aconteceu antes da confirmação final. Este Reel voltará para a fila e os outros Reels que ainda estiverem pendentes também continuarão. Os já concluídos não serão repetidos.',
            confirmLabel:'Tentar novamente',
           })){
            void action(()=>api('resolve',{item:i.id,result:'retry_failed'}));
           }
          }}
         >
          Tentar novamente
         </button>
        </div>}

        {needsReview(i.status)&&<div
         className="panel-actions"
         style={{gridColumn:'2 / -1'}}
        >
         <button
          className="button secondary"
          disabled={pending||batchRunning}
          onClick={()=>action(()=>
           api('resolve',{item:i.id,result:'accepted'})
          )}
         >
          Foi aceito
         </button>

         <button
          className="button secondary"
          disabled={pending||batchRunning}
          onClick={async()=>{
           if(await confirm({title:'Reenviar este Reel?',message:'Confirme que você verificou na mLabs que ele não foi aceito. Ele voltará para a fila.',confirmLabel:'Voltar à fila'})){
            void action(()=>
             api('resolve',{item:i.id,result:'retry'})
            );
           }
          }}
         >
          Não foi aceito · reenviar
         </button>
        </div>}
       </div>)}
      </div>
     </details>
    </article>;
   })}
   {!channelBatches.length&&<div className="mlabs-activity-card" style={{...cardStyle,textAlign:'center',opacity:.72}}>
    Ainda não há lotes de {network==='facebook_page'?'Facebook Página':'Instagram'} nesta atividade.
   </div>}
  </div>
 </section>;
}
