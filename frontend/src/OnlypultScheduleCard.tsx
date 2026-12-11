import {CalendarDays,Clock3,FolderPlus,Minus,Plus} from 'lucide-react';

export type ScheduleLane={
 items:Array<{id:string}>;
 nowCount:number;
 remaining:'schedule'|'hold';
 scheduleStyle?:'hours'|'days';
 gapHours?:1|2;
 dailyCount?:number;
 dailyTime?:string;
 startDay:string;
 days:number[];
};
export type ScheduleChanges=Partial<Pick<ScheduleLane,'nowCount'|'remaining'|'scheduleStyle'|'gapHours'|'dailyCount'|'dailyTime'|'startDay'|'days'>>;
const DAYS=['Dom','Seg','Ter','Qua','Qui','Sex','Sáb'];
const tomorrow=()=>{
 const d=new Date();
 d.setDate(d.getDate()+1);
 return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
};
export function previewSchedule(lane:ScheduleLane):string[]{
 const n=Math.max(0,lane.items.length-lane.nowCount);
 if(lane.remaining==='hold'||n===0)return [];
 if(lane.scheduleStyle==='hours'){
  const gap=lane.gapHours===2?2:1;
  return Array.from({length:n},(_,i)=>'Daqui '+(gap*(i+1))+' hora'+(gap*(i+1)===1?'':'s'));
 }
 const requested=new Date((lane.startDay||tomorrow())+'T12:00:00');
 const floor=new Date(tomorrow()+'T12:00:00');
 if(Number.isNaN(requested.getTime()))return [];
 const start=requested<floor?floor:requested;
 const days=Array.isArray(lane.days)?lane.days:DAYS.map((_,i)=>i);
 const perDay=Math.max(1,Math.min(50,lane.dailyCount||5));
 const time=/^([01]\d|2[0-3]):[0-5]\d$/.test(lane.dailyTime||'')?lane.dailyTime:'09:00';
 const result:string[]=[];
 for(let i=0;i<120&&result.length<n;i++){
  const day=new Date(start);
  day.setDate(start.getDate()+i);
  if(!days.includes(day.getDay()))continue;
  const label=day.toLocaleDateString('pt-BR')+' · '+time;
  for(let j=0;j<perDay&&result.length<n;j++)result.push(label);
 }
 return result;
}
export default function OnlypultScheduleCard({lane,profileName,onUpdate}:{lane:ScheduleLane;profileName:string;onUpdate:(v:ScheduleChanges)=>void}){
 const total=lane.items.length;
 const now=Math.max(0,Math.min(total,lane.nowCount));
 const rest=total-now;
 const mode=lane.scheduleStyle||'days';
 const slots=previewSchedule(lane);
 const scheduleCount=lane.remaining==='schedule'?rest:0;
 const holdCount=lane.remaining==='hold'?rest:0;
 const previewMax=8;
 return <div className="onlylab-planner onlylab-guided" aria-label={'Distribuição da conta '+profileName}>
  <div className="onlylab-section-title"><span><CalendarDays size={15}/> Como distribuir estes Reels?</span><small>Simulação · sem enviar à mLabs</small></div>
  <section className="onlylab-flow-step">
   <div className="onlylab-flow-heading"><span className="onlylab-step-number">1</span><div><strong>Quantos publicar imediatamente?</strong><small>Escolha a quantidade exata, de 0 até {total}.</small></div></div>
   <div className="onlylab-count-control">
    <button type="button" disabled={!now} aria-label="Diminuir quantidade imediata" onClick={()=>onUpdate({nowCount:now-1})}><Minus size={15}/></button>
    <input aria-label={'Quantidade para publicar agora '+profileName} type="number" min={0} max={total} value={now} onChange={e=>onUpdate({nowCount:Math.min(total,Math.max(0,Number(e.target.value)||0))})}/>
    <button type="button" disabled={now>=total} aria-label="Aumentar quantidade imediata" onClick={()=>onUpdate({nowCount:now+1})}><Plus size={15}/></button>
    <button type="button" className="onlylab-all-now" disabled={!total} onClick={()=>onUpdate({nowCount:total})}>Todos agora</button>
   </div>
  </section>
  <section className="onlylab-flow-step">
   <div className="onlylab-flow-heading"><span className="onlylab-step-number">2</span><div><strong>{rest?'O que fazer com os '+rest+' restantes?':'Nenhum vídeo restante'}</strong><small>{rest?'Escolha como distribuir apenas os Reels restantes.':'Todos os Reels deste card estão marcados como imediatos.'}</small></div></div>
   {rest>0&&<>
    <div className="onlylab-strategy" role="group" aria-label="Destino dos vídeos restantes">
     <button type="button" className={lane.remaining==='schedule'&&mode==='hours'?'active':''} onClick={()=>onUpdate({remaining:'schedule',scheduleStyle:'hours'})}><Clock3 size={16}/><strong>Em algumas horas</strong><small>Um Reel a cada intervalo</small></button>
     <button type="button" className={lane.remaining==='schedule'&&mode==='days'?'active':''} onClick={()=>onUpdate({remaining:'schedule',scheduleStyle:'days'})}><CalendarDays size={16}/><strong>Próximos dias</strong><small>Mesmo horário todos os dias</small></button>
     <button type="button" className={lane.remaining==='hold'?'active':''} onClick={()=>onUpdate({remaining:'hold'})}><FolderPlus size={16}/><strong>Guardar</strong><small>Continuar no rascunho</small></button>
    </div>
    {lane.remaining==='schedule'&&mode==='hours'&&<div className="onlylab-strategy-settings">
     <label>Intervalo entre os Reels<select aria-label="Intervalo em horas" value={lane.gapHours===2?2:1} onChange={e=>onUpdate({gapHours:Number(e.target.value)===2?2:1})}><option value={1}>A cada 1 hora</option><option value={2}>A cada 2 horas</option></select></label>
     <small>{now} imediato(s). Os demais serão preparados um por intervalo após o início do envio. Isso não garante ausência de limites do Instagram.</small>
    </div>}
    {lane.remaining==='schedule'&&mode==='days'&&<div className="onlylab-strategy-settings onlylab-day-settings">
     <label>Começar em<input type="date" aria-label="Data inicial para os próximos dias" min={tomorrow()} value={lane.startDay||tomorrow()} onChange={e=>onUpdate({startDay:e.target.value})}/></label>
     <label>Mesmo horário<input type="time" aria-label="Horário fixo diário" value={lane.dailyTime||'09:00'} onChange={e=>onUpdate({dailyTime:e.target.value})}/></label>
     <label>Reels por dia<input type="number" aria-label="Reels por dia" min={1} max={50} value={lane.dailyCount||5} onChange={e=>onUpdate({dailyCount:Math.max(1,Math.min(50,Number(e.target.value)||1))})}/></label>
     <div className="onlylab-day-message">{lane.dailyCount||5} Reels/dia, todos às {lane.dailyTime||'09:00'}. A confirmação das vagas e dos conflitos depende da agenda real da mLabs.</div>
     <details className="onlylab-advanced-days"><summary>Escolher dias da semana (opcional)</summary><div className="onlylab-day-row">{DAYS.map((d,i)=><button type="button" key={d} className={(lane.days||[0,1,2,3,4,5,6]).includes(i)?'active':''} onClick={()=>onUpdate({days:(lane.days||[0,1,2,3,4,5,6]).includes(i)?lane.days.filter(x=>x!==i):[...lane.days,i]})}>{d}</button>)}</div></details>
    </div>}
   </>}
  </section>
  <div className="onlylab-distribution"><span><Clock3 size={14}/> {now} imediato(s)</span><span><CalendarDays size={14}/> {scheduleCount} agendar</span><span><FolderPlus size={14}/> {holdCount} guardar</span></div>
  <div className="onlylab-slot-preview onlylab-simple-preview"><strong>Prévia da sequência · {total} Reel(s)</strong><div className="onlylab-schedule-list">
   {lane.items.slice(0,Math.min(now,3)).map((v,i)=><span key={v.id}><b>#{i+1}</b> Publicação imediata após confirmação</span>)}
   {now>3&&<span>+ {now-3} outros Reels imediatos</span>}
   {rest>0&&holdCount>0&&<span>#{now+1}–{total}: guardados no rascunho</span>}
   {rest>0&&scheduleCount>0&&slots.slice(0,Math.max(0,previewMax-Math.min(now,3))).map((slot,i)=><span key={i}><b>#{now+i+1}</b> {slot}</span>)}
   {scheduleCount>0&&slots.length>Math.max(0,previewMax-Math.min(now,3))&&<span>+ {slots.length-Math.max(0,previewMax-Math.min(now,3))} horários no plano</span>}
   {scheduleCount>0&&!slots.length&&<span>Selecione ao menos um dia da semana.</span>}
   {!total&&<span>Adicione vídeos para visualizar a sequência.</span>}
  </div></div>
 </div>;
}
