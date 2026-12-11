import {useEffect,useState} from 'react';
import {CalendarDays,ChevronDown,RefreshCw} from 'lucide-react';
import {getMultiBatch,getMultiBatchHistory,type MultiBatchPlan,type MultiBatchSummary} from './api/client';
import './multi-batch-activity.css';

const terminal=new Set(['Concluído','Concluído com falhas','Falhou']);
const dateLabel=(value:string)=>value?value.slice(0,16).replace('T',' '):'—';

export default function MultiBatchActivity(){
 const [history,setHistory]=useState<MultiBatchSummary[]>([]);
 const [selected,setSelected]=useState('');
 const [plan,setPlan]=useState<MultiBatchPlan|null>(null);
 const [error,setError]=useState('');
 useEffect(()=>{
  let alive=true;
  const load=async()=>{
   try{
    const next=await getMultiBatchHistory();
    if(!alive)return;
    const plans=Array.isArray(next.plans)?next.plans:[];
    setHistory(plans);
    setSelected(current=>current||plans.find(item=>!terminal.has(item.status))?.id||plans[0]?.id||'');
    setError('');
   }catch(e){if(alive)setError((e as Error).message)}
  };
  void load();const timer=setInterval(load,5000);
  return()=>{alive=false;clearInterval(timer)};
 },[]);
 useEffect(()=>{
  if(!selected){setPlan(null);return}
  let alive=true;
  const load=async()=>{try{const next=await getMultiBatch(selected);if(alive)setPlan(next)}catch(e){if(alive)setError((e as Error).message)}};
  void load();const timer=setInterval(load,2500);
  return()=>{alive=false;clearInterval(timer)};
 },[selected]);
 if(!history.length)return null;
 return <section className="white-panel multi-batch-activity" aria-label="Lotes de vários perfis">
  <div className="panel-actions"><div><h2>Agendamento de vários perfis</h2><p>Histórico salvo no Studio. Os estados abaixo vêm dos trabalhos de download, renderização e mLabs.</p></div><span><CalendarDays size={15}/>{history.length} lote{history.length===1?'':'s'}</span></div>
  <div className="multi-batch-activity-layout">
   <div className="multi-batch-activity-list" role="list">{history.map(item=><button type="button" key={item.id} className={selected===item.id?'selected':''} onClick={()=>setSelected(item.id)}><span><strong>{item.handles.filter(Boolean).slice(0,2).join(', ')||'Lote multi-perfil'}{item.handles.length>2?' +'+(item.handles.length-2):''}</strong><small>{dateLabel(item.created)} · {item.profiles} perfil(is) · {item.videos} vídeo(s)</small></span><em>{item.status}</em><ChevronDown size={13}/></button>)}</div>
   <div className="multi-batch-activity-detail">
    {plan?.id===selected?<><div className="multi-batch-activity-detail-head"><strong>{plan.status}</strong><span>{plan.rows.filter(row=>row.included).length||plan.rows.length} perfil(is) no lote</span></div>{plan.rows.map(row=><div className="multi-batch-activity-row" key={row.profile}><span className="multi-batch-activity-avatar">{(row.handle||row.name||'P').replace(/^@/,'').slice(0,1).toUpperCase()}</span><span className="multi-batch-activity-copy"><strong>{row.handle||row.name||'Perfil'}</strong><small>{row.included===false?'Fora deste lote':row.pipeline_message||row.message||'Aguardando'}</small></span><span className="multi-batch-activity-state">{row.included===false?'Ignorado':row.pipeline_status||row.status}</span></div>)}</>:<div className="multi-batch-activity-loading"><RefreshCw size={15}/>Carregando estado do lote…</div>}
    {error&&<p className="multi-batch-activity-error">{error}</p>}
   </div>
  </div>
 </section>;
}
