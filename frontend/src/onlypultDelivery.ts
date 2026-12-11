export type DeliveryItem={id:string;name:string;serverPath?:string;caption:string;originFlow?:string};
export type DeliveryLane={items:DeliveryItem[];nowCount:number;remaining:'schedule'|'hold';
 scheduleStyle?:'days'|'hours';gapHours?:1|2;dailyCount?:number;dailyTime?:string;startDay:string;days:number[]};

const pad=(n:number)=>String(n).padStart(2,'0');
export const localMinute=(d:Date)=>[d.getFullYear(),pad(d.getMonth()+1),pad(d.getDate())].join('-')+'T'+pad(d.getHours())+':'+pad(d.getMinutes());

export function buildDelivery(lane:DeliveryLane,clock=new Date()){
 const total=lane.items.length;
 const immediate=Math.max(0,Math.min(total,Math.floor(lane.nowCount)||0));
 const rest=total-immediate;
 const scheduled=lane.remaining==='schedule'?rest:0;
 const paths=lane.items.slice(0,immediate+scheduled);
 if(!paths.length)throw new Error('Nenhum Reel foi escolhido para o envio.');
 const slots:string[]=[];
 if(scheduled){
  if(lane.scheduleStyle==='hours'){
   const gap=lane.gapHours===2?2:1;
   for(let i=0;i<scheduled;i++){
    const date=new Date(clock.getTime()+(i+1)*gap*3600000);
    date.setSeconds(0,0);
    slots.push(localMinute(date));
   }
  }else{
   const perDay=Math.max(1,Math.min(50,Math.floor(lane.dailyCount||5)));
   if(perDay>5)throw new Error('A mLabs permite até 5 Reels por dia neste modo. Ajuste a quantidade diária.');
   const start=new Date((lane.startDay||'')+'T12:00:00');
   if(Number.isNaN(start.getTime()))throw new Error('Escolha uma data válida para começar o agendamento.');
   const time=/^([01]\d|2[0-3]):[0-5]\d$/.test(lane.dailyTime||'')?lane.dailyTime!:'09:00';
   const days=Array.isArray(lane.days)?lane.days:[0,1,2,3,4,5,6];
   for(let i=0;i<365&&slots.length<scheduled;i++){
    const day=new Date(start);day.setDate(start.getDate()+i);
    if(!days.includes(day.getDay()))continue;
    for(let j=0;j<perDay&&slots.length<scheduled;j++)
     slots.push([day.getFullYear(),pad(day.getMonth()+1),pad(day.getDate())].join('-')+'T'+time);
   }
   if(slots.length!==scheduled)throw new Error('Não há dias suficientes para distribuir os Reels.');
  }
 }
 const min=clock.getTime()+15*60000;
 if(slots.some(v=>new Date(v).getTime()<min))throw new Error('Os horários agendados precisam de pelo menos 15 minutos de antecedência.');
 const mode=immediate&&scheduled?'mixed':immediate?'now':'scheduled';
 return {mode,paths,slots,immediate,scheduled,held:rest-scheduled};
}
