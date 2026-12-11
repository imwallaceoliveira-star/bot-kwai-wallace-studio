export function durationLabel(value:number|null|undefined):string {
 if(value==null||!Number.isFinite(value)||value<=0)return 'Duração indisponível';
 const total=Math.floor(value);
 return `${Math.floor(total/60)}:${String(total%60).padStart(2,'0')}`;
}
export function matchesDuration(value:number|null|undefined,preset:string,custom:string):boolean {
 if(preset==='all')return true;
 if(value==null||!Number.isFinite(value)||value<=0)return false;
 if(preset==='under120')return value<120;
 const max=Number(preset==='custom'?custom:preset);
 return Number.isFinite(max)&&max>0&&value<=max;
}
