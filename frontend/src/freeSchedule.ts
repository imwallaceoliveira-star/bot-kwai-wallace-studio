export type FreeScheduleDay={
 id:number;
 date:string;
 count:number;
 times:string[];
};

function addDays(value:string,days:number){
 const date=new Date(`${value}T12:00:00`);
 date.setDate(date.getDate()+days);
 return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
}

/** Reapplies the per-day goal to existing dates, keeping their order and times. */
export function redistributeFreeScheduleDays(
 current:FreeScheduleDay[],
 remaining:number,
 scheduleUsage:Record<string,Record<string,number>>,
 handle:string,
 defaultTimes:string[],
 dailyLimit:number,
 earliestDate:string,
 idSeed=Date.now(),
):FreeScheduleDay[]{
 let pending=Math.max(0,Math.floor(remaining));
 if(!pending)return [];

 const limit=Math.max(1,Math.floor(dailyLimit)||1);
 const used=scheduleUsage[handle]||{};
 const byDate=new Map<string,FreeScheduleDay>();
 for(const day of current){
  if(!/^\d{4}-\d{2}-\d{2}$/.test(day.date)||day.date<earliestDate)continue;
  const existing=byDate.get(day.date);
  if(existing){
   existing.times=[...existing.times,...day.times];
   continue;
  }
  byDate.set(day.date,{...day,count:0,times:[...day.times]});
 }

 const planned:FreeScheduleDay[]=[];
 const assignedByDate:Record<string,number>={};
 const allocate=(day:FreeScheduleDay)=>{
  const capacity=Math.max(0,limit-Math.max(0,used[day.date]||0)-(assignedByDate[day.date]||0));
  const count=Math.min(capacity,pending);
  if(count<=0)return;
  planned.push({...day,count,times:Array.from({length:count},(_,index)=>day.times[index]||defaultTimes[index]||'09:00')});
  assignedByDate[day.date]=(assignedByDate[day.date]||0)+count;
  pending-=count;
 };

 const existingDays=[...byDate.values()].sort((a,b)=>a.date.localeCompare(b.date));
 for(const day of existingDays){
  allocate(day);
  if(!pending)break;
 }

 let date=existingDays.length?addDays(existingDays[existingDays.length-1].date,1):earliestDate;
 for(let offset=0;offset<366&&pending>0;offset++,date=addDays(date,1)){
  const capacity=Math.max(0,limit-Math.max(0,used[date]||0));
  if(!capacity)continue;
  const count=Math.min(capacity,pending);
  planned.push({id:idSeed+offset,date,count,times:Array.from({length:count},(_,index)=>defaultTimes[index]||'09:00')});
  pending-=count;
 }

 return planned;
}
