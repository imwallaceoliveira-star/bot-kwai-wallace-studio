import {useCallback,useEffect,useState} from 'react';

export const PLANNER_TARGET_KEY='wallace-missing-reels-target';
const LEGACY_CALENDAR_TARGET_KEY='wallace-calendar-planner-target';
const PLANNER_TARGET_EVENT='wallace-planner-target-change';

function dayKey(date:Date){return date.getFullYear()+'-'+String(date.getMonth()+1).padStart(2,'0')+'-'+String(date.getDate()).padStart(2,'0')}
function addDays(date:Date,count:number){const next=new Date(date);next.setDate(next.getDate()+count);return next}
function validTarget(value:string,today:Date){return /^\d{4}-\d{2}-\d{2}$/.test(value)&&value>=dayKey(today)&&value<=dayKey(addDays(today,6))}
function readTarget(){
 const today=new Date();
 try{
  for(const key of [PLANNER_TARGET_KEY,LEGACY_CALENDAR_TARGET_KEY]){
   const value=localStorage.getItem(key)||'';
   if(validTarget(value,today))return value;
  }
 }catch{}
 return dayKey(addDays(today,2));
}

/** Keeps the Overview and Calendar planner date in the same persistent state. */
export function usePlannerTarget():[string,(value:string)=>void]{
 const [target,setTargetState]=useState(readTarget);
 const setTarget=useCallback((value:string)=>{
  if(!validTarget(value,new Date()))return;
  setTargetState(value);
  try{localStorage.setItem(PLANNER_TARGET_KEY,value)}catch{}
  window.dispatchEvent(new CustomEvent(PLANNER_TARGET_EVENT,{detail:value}));
 },[]);
 useEffect(()=>{
  try{localStorage.setItem(PLANNER_TARGET_KEY,target)}catch{}
 },[target]);
 useEffect(()=>{
  const sync=(value:string|null)=>{if(value&&validTarget(value,new Date()))setTargetState(value)};
  const onCustom=(event:Event)=>sync((event as CustomEvent<string>).detail);
  const onStorage=(event:StorageEvent)=>{if(event.key===PLANNER_TARGET_KEY)sync(event.newValue)};
  window.addEventListener(PLANNER_TARGET_EVENT,onCustom);
  window.addEventListener('storage',onStorage);
  return()=>{window.removeEventListener(PLANNER_TARGET_EVENT,onCustom);window.removeEventListener('storage',onStorage)};
 },[]);
 return [target,setTarget];
}
