import {useEffect,useRef,useState} from 'react';
type Range={start:number;end:number;duration:number;reason:string};
type Crop=Record<string,number>;
type Result={kind:string;status:string;message?:string;crop?:Crop;content_rect?:{confidence?:number};segments?:Range[]};
async function post(action:string,data:unknown){const r=await fetch('/api/editor/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify(data)});const value=await r.json();if(!r.ok)throw Error(value.error);return value;}
function hasCrop(crop?:Crop){return !!crop&&['top','bottom','left','right'].some(key=>Number(crop[key])>=1);}

export default function AutoTools({id,start=0,busy,autoDetect,onCrop,onAutoCrop,onClips}:{id:string;start?:number;busy:boolean;autoDetect:boolean;onCrop:(crop:Crop)=>void;onAutoCrop:(crop:Crop)=>void;onClips:(ids:string[])=>void}){
 const [result,setResult]=useState<Result>(),[maximum,setMaximum]=useState('60'),[minimum,setMinimum]=useState('5'),[sensitivity,setSensitivity]=useState('0.3'),[ranges,setRanges]=useState<Range[]>([]),[checked,setChecked]=useState<number[]>([]),[preview,setPreview]=useState<Range>(),[error,setError]=useState(''),[pending,setPending]=useState(false);
 const requested=useRef(new Set<string>()),phases=useRef(new Map<string,'waiting'|'running'|'done'>()),applied=useRef(new Set<string>()),onAutoCropRef=useRef(onAutoCrop);
 useEffect(()=>{onAutoCropRef.current=onAutoCrop;},[onAutoCrop]);

 // Analisa automaticamente cada vídeo selecionado que ainda não tem um
 // recorte definido. Um resultado detectado é aplicado apenas a este vídeo.
 useEffect(()=>{
  if(!autoDetect||busy||requested.current.has(id))return;
  requested.current.add(id);phases.current.set(id,'waiting');
  setResult({kind:'borders',status:'Analisando',message:'Separando o quadro da cena das tarjas e faixas externas…'});
  void post('analyze-borders',{id}).catch(e=>{requested.current.delete(id);phases.current.delete(id);setError((e as Error).message);});
 },[id,autoDetect,busy]);

 useEffect(()=>{
  let active=true;let timer:ReturnType<typeof setTimeout>;setResult(undefined);setRanges([]);setChecked([]);setPreview(undefined);setError('');let signature='';
  async function poll(){
   try{
    const r=await fetch('/api/editor/analysis/'+encodeURIComponent(id));const s=await r.json();const a=s.result;
    if(active&&a&&JSON.stringify(a)!==signature){
     signature=JSON.stringify(a);setResult(a);
     const phase=phases.current.get(id);
     if(phase==='waiting'&&a.kind==='borders'&&a.status==='Analisando')phases.current.set(id,'running');
     else if(phase==='running'&&a.kind==='borders'&&a.status==='Pronto'){
      phases.current.set(id,'done');
      const movingRectangle=(a.content_rect?.confidence||0)>=.76;
      if(autoDetect&&(!a.faixa_texto_topo&&!a.faixa_texto_rodape||movingRectangle)&&hasCrop(a.crop)&&!applied.current.has(id)){applied.current.add(id);onAutoCropRef.current(a.crop!);}
     }else if((a.status==='Falhou'||a.status==='Cancelado')&&phase&&phase!=='done'){
      phases.current.delete(id);
      if(active)setError('Não consegui detectar a área deste vídeo automaticamente. Você pode tentar de novo.');
     }
     if(a?.segments){setRanges(a.segments);setChecked(a.segments.map((_:unknown,i:number)=>i));}
    }
   }catch{if(active)setError('Não foi possível atualizar a análise. Verifique se o Studio está aberto.');}
   finally{if(active)timer=setTimeout(poll,1000);}
  }
  void poll();return()=>{active=false;clearTimeout(timer);};
 },[id,autoDetect]);

 async function run(action:string,data:unknown){setPending(true);setError('');try{return await post(action,data);}catch(e){setError((e as Error).message);}finally{setPending(false);}}
 async function detectAgain(){requested.current.add(id);phases.current.set(id,'waiting');setResult({kind:'borders',status:'Analisando',message:'Separando o quadro da cena das tarjas e faixas externas…'});await run('analyze-borders',{id});}
 const disabled=busy||pending||result?.status==='Analisando';
 const borderDone=result?.kind==='borders'&&result.status==='Pronto';
 const borderCrop=borderDone&&hasCrop(result.crop);

 return <section className="auto-tools">
  <h3>Ferramentas automáticas</h3>
  <p>O Studio detecta e aplica o recorte ao vídeo selecionado. Confira o resultado na prévia do template.</p>
  {error&&<p role="alert">{error}</p>}
  <button className="button secondary" disabled={disabled} onClick={detectAgain}>{result?.kind==='borders'&&result.status==='Pronto'?'Detectar novamente':'Detectar área do vídeo'}</button>
  {result?.kind==='borders'&&result.status==='Analisando'&&<p role="status">{result.message||'Detectando área do vídeo…'}</p>}
  {borderDone&&<div role="status"><p>{borderCrop?'Recorte detectado e aplicado neste vídeo.':result.message||'Não encontrei faixas para remover; o vídeo foi mantido inteiro.'}</p>{result.crop&&<><p>Acima: {result.crop.top}% · abaixo: {result.crop.bottom}% · esquerda: {result.crop.left}% · direita: {result.crop.right}%</p>{borderCrop&&<p>Para repetir o ajuste nos outros selecionados, use “Aplicar recorte aos selecionados”.</p>}<button className="text-button" disabled={disabled||!borderCrop} onClick={()=>onCrop(result.crop!)}>Aplicar sugestão aos selecionados</button></>}</div>}
  <h3>Dividir em trechos curtos</h3>
  <div className="editor-fields"><label className="field-label">Máximo (segundos)<input type="number" min="1" max="600" value={maximum} onChange={e=>setMaximum(e.target.value)}/></label><label className="field-label">Mínimo desejado (segundos)<input type="number" min="1" max="600" value={minimum} onChange={e=>setMinimum(e.target.value)}/></label></div>
  <label className="field-label">Detecção de mudanças<select value={sensitivity} onChange={e=>setSensitivity(e.target.value)}><option value="0.15">Mais mudanças</option><option value="0.3">Equilibrada</option><option value="0.5">Somente mudanças fortes</option></select></label>
  <button className="button secondary" disabled={disabled} onClick={()=>run('analyze-scenes',{id,maximum:Number(maximum),minimum:Number(minimum),sensitivity:Number(sensitivity)})}>Sugerir trechos</button>
  {result?.kind==='scenes'&&<p role="status">{result.status==='Pronto'?result.message:result.status}</p>}
  {!!ranges.length&&<><p>{checked.length} de {ranges.length} trechos selecionados. Ajuste início/fim se necessário.</p><div className="scene-list">{ranges.map((r,i)=><div key={i}><label><input type="checkbox" checked={checked.includes(i)} onChange={e=>setChecked(old=>e.target.checked?[...old,i]:old.filter(n=>n!==i))}/> {i+1}</label><input aria-label={'Início do trecho '+(i+1)} type="number" min="0" step="0.1" value={r.start} onChange={e=>setRanges(old=>old.map((v,n)=>n===i?{...v,start:Number(e.target.value)}:v))}/><span>até</span><input aria-label={'Fim do trecho '+(i+1)} type="number" min="0" step="0.1" value={r.end} onChange={e=>setRanges(old=>old.map((v,n)=>n===i?{...v,end:Number(e.target.value)}:v))}/><button className="text-button" onClick={()=>setPreview({...r})}>Ouvir/ver</button><small>{(r.end-r.start).toFixed(1)}s · {r.reason}</small></div>)}</div>{preview&&<video key={`${id}-${preview.start}-${preview.end}`} controls autoPlay className="editor-original" src={`/api/editor/video/${id}#t=${start+preview.start},${start+preview.end}`} onLoadedMetadata={e=>{e.currentTarget.currentTime=start+preview.start;}} onTimeUpdate={e=>{if(e.currentTarget.currentTime>=start+preview.end)e.currentTarget.pause();}}/>}<button className="button primary" disabled={disabled||!checked.length} onClick={async()=>{const r=await run('create-clips',{id,ranges:ranges.filter((_,i)=>checked.includes(i))});if(r)onClips(r.ids);}}>Adicionar trechos ao lote</button><p>Os trechos entram no editor sem duplicar arquivos. Ao exportar, recebem o template e contam individualmente na rotação de headlines.</p></>}
 </section>;
}
