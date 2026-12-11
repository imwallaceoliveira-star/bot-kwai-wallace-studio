import {useEffect,useMemo,useRef,useState} from 'react';
import {CheckCircle2,Image as ImageIcon,RefreshCw,ShieldAlert} from 'lucide-react';
import './smart-framing.css';

type Band={y0:number;y1:number;confianca:number;amostras:number}|null;
type Analysis={kind:string;status:string;crop?:Record<string,number>;samples?:number;frame_height?:number;
 faixa_texto_topo?:Band;faixa_texto_rodape?:Band;smart_status?:string;message?:string};
export type FrameCrop={left:number;right:number;top:number;bottom:number;x:number;y:number;fit:string};
type Source={id:string;name:string;width:number;height:number;duration:number;start?:number;auto_crop_top?:number;auto_crop_bottom?:number};
type FramePlan={source:Source;current:FrameCrop;crop:FrameCrop;status:'safe'|'review'|'none';reason:string;topBand:Band;bottomBand:Band;topAt:number|null;bottomAt:number|null;zoom:number};
type Card=FramePlan&{before?:string;after?:string};
const baseCrop=(s:Source):FrameCrop=>({left:0,right:0,top:s.auto_crop_top||0,bottom:s.auto_crop_bottom||0,x:50,y:50,fit:'cover'});
const limit=(value:number,min:number,max:number)=>Math.max(min,Math.min(max,value));
const safeNum=(v:unknown)=>typeof v==='number'&&Number.isFinite(v)?v:0;
function calculate(source:Source,existing:FrameCrop,analysis:Analysis,gap:number,offset:number,slotTop:number):FramePlan{
 const band=analysis.faixa_texto_topo||null,footer=analysis.faixa_texto_rodape||null;
 const current={...existing};
 const crop={...existing};
 if(!band||!analysis.frame_height||!source.width||!source.height)
  return {source,current,crop,status:'none',reason:'Sem faixa superior identificada de forma estável. Recorte anterior preservado.',topBand:band,bottomBand:footer,topAt:null,bottomAt:null,zoom:1};
 const automatic=analysis.crop||{};
 for(const key of ['left','right','top','bottom'] as const){
  const detected=safeNum(automatic[key]);
  crop[key]=Math.max(0,Math.min(45,detected));
 }
 crop.fit='cover';
 const slotHeight=1920-slotTop;
 const frameH=analysis.frame_height;
 const transform=(proposed:FrameCrop)=>{
  const t=proposed.top/100,b=proposed.bottom/100,l=proposed.left/100,r=proposed.right/100;
  const keptW=source.width*(1-l-r), keptH=source.height*(1-t-b);
  if(keptW<=0||keptH<=0)return null;
  const factor=Math.max(1080/keptW,slotHeight/keptH);
  const overflow=Math.max(0,keptH*factor-slotHeight);
  const toOutput=(pixel:number)=>((pixel/frameH-t)*source.height)*factor;
  return {factor,overflow,top:toOutput(band.y0),bottom:footer?toOutput(footer.y0):null,footerEnd:footer?toOutput(footer.y1):null};
 };
 let measure=transform(crop);
 if(!measure)return {source,current,crop:current,status:'review',reason:'Geometria do vídeo inválida.',topBand:band,bottomBand:footer,topAt:null,bottomAt:null,zoom:1};
 // No vertical margin: change width crop only when safe, max 1.15×.
 let zoom=1;
 if(measure.overflow<2){
  for(const trial of [1.05,1.10,1.15]){
   const side=(1-1/trial)*50;
   const candidate={...crop,left:Math.max(crop.left,side),right:Math.max(crop.right,side)};
   const m=transform(candidate);
   if(m&&m.overflow>=2){crop.left=candidate.left;crop.right=candidate.right;measure=m;zoom=trial;break}
  }
 }
 const desired=gap+offset;
 if(measure.overflow<2)return {source,current,crop:current,status:'review',reason:'Fonte sem folga para alinhar a frase; recorte mantido.',topBand:band,bottomBand:footer,topAt:null,bottomAt:null,zoom};
 const wanted=(measure.top-desired)/measure.overflow*100;
 if(wanted<0||wanted>100)return {source,current,crop:current,status:'review',reason:'A frase superior não alcança a posição solicitada sem cortar o conteúdo.',topBand:band,bottomBand:footer,topAt:null,bottomAt:null,zoom};
 crop.y=Math.round(limit(wanted,0,100)*100)/100;
 const start=measure.top-measure.overflow*crop.y/100;
 const footStart=measure.bottom===null?null:measure.bottom-measure.overflow*crop.y/100;
 const footEnd=measure.footerEnd===null?null:measure.footerEnd-measure.overflow*crop.y/100;
 const yAbsolute=footStart===null?null:slotTop+footStart;
 const overlapsWatermark=footStart!==null&&footEnd!==null&&
  (slotTop+footStart<1210&&slotTop+footEnd>1104);
 if(start<-1||footStart!==null&&(footStart<0||footEnd===null||footEnd>slotHeight-22||overlapsWatermark)){
  return {source,current,crop:current,status:'review',reason:overlapsWatermark?'Faixa inferior conflita com a região da marca-d’água (@).':'Não cabe preservar as duas faixas no quadro de saída.',topBand:band,bottomBand:footer,topAt:start,bottomAt:yAbsolute,zoom};
 }
 if(band.confianca<.70||(footer&&footer.confianca<.70))
  return {source,current,crop:current,status:'review',reason:'Faixa de texto com confiança insuficiente. É necessária aprovação individual.',topBand:band,bottomBand:footer,topAt:start,bottomAt:yAbsolute,zoom};
 return {source,current,crop,status:'safe',reason:footer?'Texto superior alinhado; texto inferior preservado fora da zona do @.':'Texto superior alinhado; faixa inferior não identificada.',topBand:band,bottomBand:footer,topAt:start,bottomAt:yAbsolute,zoom};
}
const readOffsets=(profileId:string)=>{try{const v=JSON.parse(localStorage.getItem('wallace-smart-offsets:'+profileId)||'{}');return v&&typeof v==='object'?v as Record<string,number>:{} }catch{return {}}};

export default function SmartFraming({profileId,profile,headlines,sources,selected,items,onApply,disabled,gap,setGap}:{
 profileId:string;profile:{name:string;handle:string;theme:string;phrase_enabled?:boolean;template?:string;[k:string]:unknown};
 headlines:string[];
 sources:Source[];selected:string[];items:Record<string,{id:string;crop:FrameCrop;headline:string}>;
 onApply:(id:string,crop:FrameCrop)=>void;disabled:boolean;gap:number;setGap:(value:number)=>void;
}){
 const [offsets,setOffsets]=useState<Record<string,number>>(()=>readOffsets(profileId));
 const [results,setResults]=useState<Record<string,Analysis>>({});
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 const [approved,setApproved]=useState<Record<string,boolean>>({});
 const [cards,setCards]=useState<Record<string,{before?:string;after?:string}>>({});
 const urls=useRef<string[]>([]);
 const stop=useRef(false);
 const relevant=selected.slice(0,12).map(id=>sources.find(s=>s.id===id)).filter((s):s is Source=>!!s);
 const activeId=profileId||'new';
 useEffect(()=>{setOffsets(readOffsets(activeId));setResults({});setApproved({});setCards({});},[activeId]);
 useEffect(()=>{try{localStorage.setItem('wallace-smart-offsets:'+activeId,JSON.stringify(offsets))}catch{}},[offsets,activeId]);
 useEffect(()=>()=>{stop.current=true;urls.current.forEach(url=>URL.revokeObjectURL(url))},[]);
 const slotTop=profile.template?550:profile.phrase_enabled&&headlines[0]?.trim()?550:370;
 const plans=useMemo(()=>relevant.map(s=>{
  const analysis=results[s.id];
  return analysis?.status==='Pronto'?calculate(s,items[s.id]?.crop||baseCrop(s),analysis,gap,offsets[s.id]||0,slotTop):null;
 }),[selected.join(','),sources,results,items,gap,offsets,slotTop]);
 async function inspect(){
  if(disabled||busy)return;
  setError('');setBusy(true);setApproved({});setResults({});stop.current=false;
  try{
   for(const source of relevant){
    if(stop.current)break;
    const resp=await fetch('/api/editor/analyze-borders',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({id:source.id})});
    if(!resp.ok)throw new Error((await resp.json()).error||'Falha ao iniciar detecção');
    let accepted=false;
    for(let attempt=0;attempt<130;attempt++){
     if(stop.current)break;
     await new Promise(r=>setTimeout(r,950));
     const result=await fetch('/api/editor/analysis/'+encodeURIComponent(source.id),{cache:'no-store'});
     if(!result.ok)throw new Error('Análise indisponível');
     const data=(await result.json()).result as Analysis|null;
     if(!data||data.kind!=='borders')continue;
     if(data.status==='Pronto'){setResults(old=>({...old,[source.id]:data}));accepted=true;break}
     if(data.status==='Falhou'||data.status==='Cancelado')throw new Error('Falha na análise de '+source.name);
    }
    if(!accepted&&!stop.current)throw new Error('Tempo limite de análise de '+source.name);
   }
  }catch(e){setError((e as Error).message)}finally{setBusy(false)}
 }
 async function makeContact(){
  if(disabled||busy)return;
  setBusy(true);setError('');
  try{
   for(const plan of plans){
    if(!plan)continue;
    const source=plan.source;
    const offset=selected.indexOf(source.id);
    const before={id:source.id,crop:items[source.id]?.crop||baseCrop(source),headline:items[source.id]?.headline||''};
    const after={...before,crop:plan.crop};
    const request=(item:typeof before)=>fetch('/api/editor/preview',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile:profileId,profile_draft:{...profile,headlines},items:[item],offset:Math.max(0,offset)})});
    const first=await request(before);if(!first.ok)throw new Error((await first.json()).error||'Falha na prévia');
    const beforeUrl=URL.createObjectURL(await first.blob());urls.current.push(beforeUrl);
    const second=await request(after);if(!second.ok)throw new Error((await second.json()).error||'Falha na prévia ajustada');
    const afterUrl=URL.createObjectURL(await second.blob());urls.current.push(afterUrl);
    setCards(old=>({...old,[source.id]:{before:beforeUrl,after:afterUrl}}));
   }
  }catch(e){setError((e as Error).message)}finally{setBusy(false)}
 }
 function apply(plan:FramePlan){
  if(plan.status==='none')return;
  if(plan.status==='review'&&!approved[plan.source.id])return;
  if(plan.status==='review'){setError('Sem folga suficiente: ajuste este vídeo manualmente pelos controles abaixo. O detector manteve o recorte anterior.');return}
  onApply(plan.source.id,plan.crop);
 }
 const available=plans.filter((p):p is FramePlan=>p!==null);
 return <section className="smart-framing-panel">
  <div className="smart-framing-header"><div><strong>Enquadramento inteligente · preservar texto</strong><p>Detecta faixas de alto contraste sem OCR e move o quadro, nunca as letras do vídeo.</p></div><ShieldAlert size={19}/></div>
  <div className="smart-framing-controls"><label>Espaço abaixo da headline <span>{gap}px</span><input type="range" min="0" max="60" value={gap} onChange={e=>setGap(Number(e.target.value))}/></label>
   <button disabled={disabled||busy||!relevant.length} onClick={()=>void inspect()}><RefreshCw size={14}/>{busy?'Analisando…':'Detectar lote ('+relevant.length+')'}</button>
   <button disabled={disabled||busy||!available.length} onClick={()=>void makeContact()}><ImageIcon size={14}/>Gerar contato antes/depois</button>
   <button className="smart-framing-apply" disabled={disabled||busy||!available.some(p=>p.status==='safe')} onClick={()=>available.filter(p=>p.status==='safe').forEach(apply)}>Aplicar em todos os seguros ({available.filter(p=>p.status==='safe').length})</button>
  </div>
  {selected.length>12&&<p>Prévia limitada aos primeiros 12 de {selected.length}. Execute em grupos para manter o Studio responsivo.</p>}
  {error&&<p role="alert" className="smart-framing-error">{error}</p>}
  <div className="smart-framing-contact">
   {available.map(plan=>{
    const item=cards[plan.source.id];
    return <div key={plan.source.id} className="smart-framing-card">
     <div className="smart-framing-card-title"><strong title={plan.source.name}>{plan.source.name}</strong><span className={'smart-framing-state '+plan.status}>{plan.status==='safe'?'Seguro':plan.status==='none'?'Sem texto':'Revisar'}</span></div>
     <p>{plan.reason}</p>
     <div className="smart-framing-pair"><div><small>Antes</small>{item?.before?<img src={item.before} alt={'Antes '+plan.source.name}/>:<span>Aguardando prévia</span>}</div><div><small>Depois</small>{item?.after?<img src={item.after} alt={'Depois '+plan.source.name}/>:<span>Aguardando prévia</span>}</div></div>
     <div className="smart-framing-data">{plan.topBand&&<span>Texto superior {Math.round(plan.topBand.confianca*100)}% confiança</span>}{plan.bottomBand&&<span>Texto inferior {Math.round(plan.bottomBand.confianca*100)}%</span>}{plan.zoom>1&&<span>Zoom {plan.zoom.toFixed(2)}×</span>}</div>
     {plan.status!=='none'&&<label className="smart-framing-offset">Ajuste vertical <b>{offsets[plan.source.id]||0}px</b><input type="range" min="-40" max="40" value={offsets[plan.source.id]||0} onChange={e=>setOffsets(old=>({...old,[plan.source.id]:Number(e.target.value)}))}/></label>}
     {plan.status==='review'&&<label className="smart-framing-approval"><input type="checkbox" checked={!!approved[plan.source.id]} onChange={e=>setApproved(old=>({...old,[plan.source.id]:e.target.checked}))}/> Revisado individualmente — usar os controles manuais de crop</label>}
     <button disabled={disabled||busy||plan.status!=='safe'} onClick={()=>apply(plan)}>Aplicar neste vídeo</button>
    </div>;
   })}
  </div>
  {!available.length&&<p>Selecione vídeos do lote e clique em Detectar lote. Nenhum recorte é aplicado sem a conferência.</p>}
 </section>;
}
