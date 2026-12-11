import {isCalendarDateVerified,type CalendarScheduleSync} from './calendarCoverage';

export type PlannerProfile={id:string;handle:string;expires_on?:string|null};

export function normalizePlannerHandle(value:string){
 return '@'+String(value||'').replace(/^@/,'').trim().toLocaleLowerCase();
}

/** Shared candidate pool for the Overview and Calendar next-Reels planners. */
export function getUnconfirmedPlannerProfiles<T extends PlannerProfile>(
 profiles:readonly T[],
 target:string,
 scheduleSync:Record<string,CalendarScheduleSync|undefined>|undefined,
 reservedHandles:ReadonlySet<string>,
 confirmedHandles:ReadonlySet<string>,
 blockedProfileIds:ReadonlySet<string>=new Set(),
 isActive:(profile:T)=>boolean=()=>true,
):T[]{
 const syncByHandle=new Map(Object.entries(scheduleSync||{}).map(([handle,meta])=>[normalizePlannerHandle(handle),meta]));
 return profiles.filter(profile=>{
  const handle=normalizePlannerHandle(profile.handle);
  return isActive(profile)&&!blockedProfileIds.has(profile.id)&&
   isCalendarDateVerified(syncByHandle.get(handle),target)&&
   !reservedHandles.has(handle)&&!confirmedHandles.has(handle);
 }).sort((a,b)=>normalizePlannerHandle(a.handle).localeCompare(normalizePlannerHandle(b.handle))||a.id.localeCompare(b.id));
}

export function isPlannerProfileAutoEligible(profile:PlannerProfile,target:string){
 return !profile.expires_on||profile.expires_on>target;
}
