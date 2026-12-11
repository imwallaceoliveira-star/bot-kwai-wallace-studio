export type CalendarScheduleItem={status?:string};
export type CalendarScheduleBatch={
 account?:string;
 publish_mode?:string;
 publish_at?:string;
 handle?:string;
 status?:string;
 items?:CalendarScheduleItem[];
};
export type CalendarScheduleSync={status?:string;start_day?:string;end_day?:string;synced_at?:string;fresh?:boolean};
export type CalendarScheduleSource={
 profiles?:Array<{id?:string;handle?:string}>;
 external_schedule?:Array<{handle?:string;day?:string;count?:number}>;
 batches?:CalendarScheduleBatch[];
 schedule_sync?:Record<string,CalendarScheduleSync>;
 confirmed_days?:CalendarScheduleDay[];
 reserved_days?:CalendarScheduleDay[];
 sync_all?:{running?:boolean;total?:number;completed?:number;succeeded?:number;failed?:number;automatic?:boolean};
};
export type CalendarScheduleDay={day:string;handle:string};

const normalize=(value:string)=>'@'+String(value||'').replace(/^@/,'').trim().toLocaleLowerCase();
const ignored=(value:string)=>['falhou','cancelado','cancelada'].includes(String(value||'').trim().toLocaleLowerCase());
const confirmed=(value:string)=>{
 const status=String(value||'').toLocaleLowerCase();
 return status.includes('agendado na mlabs')||status.includes('conferido por você');
};
const todayKey=()=>{
 const today=new Date();
 return today.getFullYear()+'-'+String(today.getMonth()+1).padStart(2,'0')+'-'+String(today.getDate()).padStart(2,'0');
};

/** One freshness rule for calendar checks in the Overview and Calendar planners. */
export function isCalendarSyncFresh(meta:CalendarScheduleSync|undefined,now=Date.now()):boolean{
 if(meta?.status!=='ok')return false;
 if(typeof meta.fresh==='boolean')return meta.fresh;
 // Compatibility with older servers that omit the computed `fresh` flag.
 const synced=Date.parse(meta.synced_at||'');
 const age=now-synced;
 return Number.isFinite(synced)&&age>=0&&age<=30*60*1000;
}

export function isCalendarDateVerified(meta:CalendarScheduleSync|undefined,date:string,now=Date.now()):boolean{
 return isCalendarSyncFresh(meta,now)&&!!meta?.start_day&&!!meta.end_day&&meta.start_day<=date&&meta.end_day>=date;
}

let lastSource:CalendarScheduleSource|null=null;
let lastSourceAt=0;
export function rememberCalendarScheduleSource(source:CalendarScheduleSource){
 lastSource=source;
 lastSourceAt=Date.now();
}

export async function getCalendarScheduleSource(signal?:AbortSignal):Promise<CalendarScheduleSource|null>{
 if(lastSource&&Date.now()-lastSourceAt<30_000)return lastSource;
 try{
  const response=await fetch('/api/mlabs/calendar',{headers:{Accept:'application/json'},credentials:'same-origin',signal});
  if(!response.ok)return lastSource;
  const source=await response.json() as CalendarScheduleSource;
  if(!source||typeof source!=='object')return lastSource;
  rememberCalendarScheduleSource(source);
  return source;
 }catch{return lastSource}
}

/** Shared daily occupancy used by Overview and Calendar profile filters. */
export function deriveCalendarScheduleDays(source:CalendarScheduleSource,today=todayKey()):{
 confirmed_days:CalendarScheduleDay[];reserved_days:CalendarScheduleDay[];
}{
 const confirmedSet=new Set<string>();
 const reserved=new Set<string>();
 const handleByAccount=new Map((source.profiles||[]).filter(profile=>profile.id&&profile.handle).map(profile=>[profile.id!,profile.handle!]));
 const add=(target:Set<string>,day:string,handle:string)=>{
  const normalized=normalize(handle);
  if(/^\d{4}-\d{2}-\d{2}$/.test(day)&&day>=today&&normalized!=='@')target.add(day+'\u0000'+normalized);
 };
 const syncByHandle=new Map(Object.entries(source.schedule_sync||{}).map(([handle,meta])=>[normalize(handle),meta]));

 for(const row of source.external_schedule||[]){
  const handle=normalize(row.handle||'');
  const meta=syncByHandle.get(handle);
  const day=String(row.day||'');
  if(Number(row.count)>0&&meta?.status==='ok'&&meta.start_day&&meta.end_day&&meta.start_day<=day&&day<=meta.end_day){
   add(confirmedSet,day,handle);
   add(reserved,day,handle);
  }
 }

 for(const batch of source.batches||[]){
  if(batch.publish_mode!=='scheduled'||!batch.publish_at||ignored(batch.status||''))continue;
  let slots:unknown;
  try{slots=JSON.parse(batch.publish_at)}catch{continue}
  if(!Array.isArray(slots))continue;
  slots.forEach((slot,index)=>{
   if(typeof slot!=='string'||slot.length<10)return;
   const status=batch.items?.[index]?.status||batch.status||'';
   if(ignored(status))return;
   const day=slot.slice(0,10);
   const handle=batch.handle||handleByAccount.get(batch.account||'')||'';
   add(reserved,day,handle);
   if(confirmed(status))add(confirmedSet,day,handle);
  });
 }

 const rows=(set:Set<string>)=>[...set].map(value=>{
  const [day,handle]=value.split('\u0000');
  return {day,handle};
 }).sort((a,b)=>a.day.localeCompare(b.day)||a.handle.localeCompare(b.handle));
 // /api/mlabs/calendar and /api/overview/state now return the canonical,
 // persisted occupancy computed by the backend. Keep it intact so the
 // planner, calendar grid, and profile sidebar use exactly the same dates.
 return {
  confirmed_days:Array.isArray(source.confirmed_days)?source.confirmed_days:rows(confirmedSet),
  reserved_days:Array.isArray(source.reserved_days)?source.reserved_days:rows(reserved),
 };
}
