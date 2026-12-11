import {useEffect,useMemo,useRef,useState} from 'react';
import type {PointerEvent} from 'react';
import {Check,Clapperboard,Download,ExternalLink,Film,LoaderCircle,Mic2,Play,Plus,ScanFace,Scissors,Search,Sparkles,Subtitles,Trash2} from 'lucide-react';
import './podcast-lab.css';

type Result={id:string;title:string;uploader:string;url:string;duration:number|null;views:number|null;thumbnail:string};
type Output={id:string;name:string;created:number;start:number;duration:number;captions:string;style:string;composition?:string;width?:number;height?:number};
type Profile={id:string;name:string;handle:string;archived?:boolean};
type Roi={x:number;y:number;w:number;h:number};
type ClipRange={key:number;start:string;end:string;selected:boolean;reason?:string};
type Media=Result&{created:number;has_subtitles:boolean;outputs:Output[];partial?:boolean;source_start?:number;source_end?:number};
type State={results:Result[];library:Media[];profiles:Profile[];busy:boolean;operation:string;error:string;progress:number;features?:{webcam_composition?:boolean;context_cuts?:boolean};suggested_ranges?:Array<{start:number;end:number;reason:string}>;suggestions_id?:string};

async function api(action:string,body?:unknown){
 const r=await fetch('/api/podcast/'+action,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});
 const data=await r.json();if(!r.ok)throw Error(data.error||'Não foi possível concluir.');return data;
}
const compact=(n:number|null)=>n==null?'—':Intl.NumberFormat('pt-BR',{notation:'compact',maximumFractionDigits:1}).format(n);
const durationLabel=(n:number|null)=>{if(n==null)return '—';const m=Math.floor(n/60),s=Math.round(n%60);return m?`${m}:${String(s).padStart(2,'0')}`:`${s}s`;};
function rangeTime(value:number){
 const total=Math.max(0,Math.floor(value*10)/10),hours=Math.floor(total/3600),minutes=Math.floor(total/60)%60,seconds=total%60;
 const secondLabel=String(Number.isInteger(seconds)?seconds:seconds.toFixed(1)).padStart(2,'0');
 return hours?`${hours}:${String(minutes).padStart(2,'0')}:${secondLabel}`:`${String(Math.floor(total/60)).padStart(2,'0')}:${secondLabel}`;
}
function parseTime(value:string){
 const parts=value.trim().split(':').map(Number);if(!parts.length||parts.some(n=>!Number.isFinite(n)||n<0))return 0;
 return parts.reduce((total,part)=>total*60+part,0);
}
function splitIntoRanges(duration:number,partSeconds:number):ClipRange[]{
 const rows:ClipRange[]=[];if(!Number.isFinite(duration)||duration<2||!Number.isFinite(partSeconds)||partSeconds<2)return rows;
 for(let start=0;start<duration-.001&&rows.length<21;start+=partSeconds){const end=Math.min(start+partSeconds,duration);if(end-start<2)break;rows.push({key:Date.now()+rows.length,start:rangeTime(start),end:rangeTime(end),selected:true,reason:'Parte fixa'});}
 return rows;
}

export default function PodcastLab({onNavigate,isVisible=true}:{onNavigate:(view:string)=>void;isVisible?:boolean}){
 const [state,setState]=useState<State>({results:[],library:[],profiles:[],busy:false,operation:'',error:'',progress:0});
 const [query,setQuery]=useState(''),[selected,setSelected]=useState<string[]>([]),[active,setActive]=useState('');
 const [start,setStart]=useState('0'),[length,setLength]=useState('60'),[captions,setCaptions]=useState(true),[style,setStyle]=useState('natural');
 const [partialDownload,setPartialDownload]=useState(true),[clipStart,setClipStart]=useState('0:00'),[clipEnd,setClipEnd]=useState('1:00');
 const [batchRanges,setBatchRanges]=useState<ClipRange[]>([]),[batchProfile,setBatchProfile]=useState(''),[partLength,setPartLength]=useState('60');
 const [editingStep,setEditingStep]=useState<1|2>(1),[cutsReady,setCutsReady]=useState(false);
 const [minLength,setMinLength]=useState('20'),[profileQuery,setProfileQuery]=useState('');
 const [composition,setComposition]=useState<'crop'|'webcam'>('crop'),[contentRoi,setContentRoi]=useState<Roi|null>(null),[webcamRoi,setWebcamRoi]=useState<Roi|null>(null);
 const [overlayPosition,setOverlayPosition]=useState('top-right'),[selectingRegion,setSelectingRegion]=useState<'content'|'webcam'|''>('');
 const [draftRoi,setDraftRoi]=useState<Roi|null>(null),[sourceDimensions,setSourceDimensions]=useState({width:0,height:0});
 const [notice,setNotice]=useState(''),[pending,setPending]=useState(false),[searchBusy,setSearchBusy]=useState(false),[batchTarget,setBatchTarget]=useState('');
 const videoRef=useRef<HTMLVideoElement|null>(null),canvasRef=useRef<HTMLCanvasElement|null>(null),stageRef=useRef<HTMLDivElement|null>(null);
 const dragRef=useRef<{kind:'content'|'webcam';x:number;y:number}|null>(null),waitForBatch=useRef(false),batchWasBusy=useRef(false),waitForSuggestions=useRef(false),suggestionSeen=useRef('');
 const current=useMemo(()=>state.library.find(x=>x.id===active)||state.library[0],[state.library,active]);
 const activeProfiles=useMemo(()=>state.profiles.filter(p=>!p.archived),[state.profiles]);
 const filteredProfiles=useMemo(()=>{const q=profileQuery.trim().toLocaleLowerCase();return activeProfiles.filter(p=>!q||`${p.handle} ${p.name}`.toLocaleLowerCase().includes(q));},[activeProfiles,profileQuery]);
 const selectedRanges=useMemo(()=>batchRanges.filter(x=>x.selected),[batchRanges]);
 const validSelectedRanges=useMemo(()=>selectedRanges.length>0&&selectedRanges.every(x=>x.start.trim()&&x.end.trim()&&parseTime(x.end)>parseTime(x.start)),[selectedRanges]);
 const fixedRanges=useMemo(()=>{
  const rows:ClipRange[]=[];const total=current?.duration||0;const part=Number(partLength);
  for(let t=0;t<total-.001&&rows.length<21;t+=part){const end=Math.min(total,t+part);if(end-t>=2)rows.push({key:Date.now()+rows.length,start:rangeTime(t),end:rangeTime(end),selected:true,reason:'Parte fixa'});}
  return rows;
 },[current?.id,current?.duration,partLength]);
 const refresh=async()=>{const s:State=await api('state');setState(s);if(!active&&s.library[0])setActive(s.library[0].id);return s;};
 useEffect(()=>{if(!batchProfile&&activeProfiles.length)setBatchProfile(activeProfiles[0].id);},[activeProfiles,batchProfile]);
 useEffect(()=>{
  if(!isVisible)return;
  let live=true;let timer:ReturnType<typeof setTimeout>;
  async function poll(){
   try{
    const s:State=await api('state');
    if(live){
     setState(s);if(!active&&s.library[0])setActive(s.library[0].id);
     if(waitForBatch.current){if(s.busy)batchWasBusy.current=true;else if(batchWasBusy.current){waitForBatch.current=false;batchWasBusy.current=false;setNotice(s.error||`Cortes preparados e enviados para a fila do Editor de Reels (${batchTarget}).`);}}
     if(waitForSuggestions.current&&!s.busy&&s.suggestions_id&&s.suggestions_id!==suggestionSeen.current){
      waitForSuggestions.current=false;suggestionSeen.current=s.suggestions_id;
      const rows=(s.suggested_ranges||[]).map((row,index)=>({key:Date.now()+index,start:rangeTime(row.start),end:rangeTime(row.end),selected:true,reason:row.reason}));
      setBatchRanges(rows);setCutsReady(rows.length>0);setNotice(s.error||`${rows.length} trecho(s) sugeridos perto de pausas e mudanças de cena. Revise antes de editar.`);
     }
     if(waitForSuggestions.current&&!s.busy&&s.error){waitForSuggestions.current=false;setNotice(s.error);}
    }
   }catch(e){if(live)setNotice((e as Error).message);}
   finally{if(live)timer=setTimeout(poll,1200);}
  }
  void poll();return()=>{live=false;clearTimeout(timer);};
 },[isVisible,active,batchTarget]);
 async function act(action:string,body:unknown){setPending(true);setNotice('');try{const r=await api(action,body);await refresh();return r;}catch(e){setNotice((e as Error).message);return null;}finally{setPending(false);}}
 const busy=state.busy||pending;
 async function search(){
  if(!query.trim()||searchBusy)return;setSearchBusy(true);setNotice('');
  try{const r=await api('search',{query,limit:15});const latest=await refresh();if(r?.results){setSelected([]);setNotice(latest.busy?`${r.results.length} vídeo(s) encontrados. O download atual continua em andamento.`:`${r.results.length} vídeo(s) encontrados.`);}}
  catch(e){setNotice((e as Error).message);}finally{setSearchBusy(false);}
 }
 async function downloadSelected(){if(!selected.length)return;const body:Record<string,unknown>={ids:selected};if(partialDownload){body.clip_start=clipStart;body.clip_end=clipEnd;}const r=await act('download',body);if(r)setNotice(partialDownload?'Baixando somente o trecho escolhido.':'Download completo iniciado no Podcast Lab.');}
 function renderOptions(){return {composition,content_roi:contentRoi,webcam_roi:webcamRoi,overlay_position:overlayPosition};}
 async function sendBatch(){
  if(!current){setNotice('Baixe um vídeo antes de montar o lote.');return;}
  if(!batchProfile){setNotice('Busque e escolha um perfil salvo no Editor de Reels.');return;}
  if(!selectedRanges.length){setNotice('Marque pelo menos um trecho para o lote.');return;}
  if(!validSelectedRanges){setNotice('Confira os tempos dos trechos marcados. O fim precisa ser depois do início.');return;}
  if(composition==='webcam'&&!webcamRoi){setNotice('Marque a webcam ou tente detectá-la automaticamente antes de renderizar.');return;}
  const profile=activeProfiles.find(p=>p.id===batchProfile);
  const r=await act('smart-crop-batch',{id:current.id,ranges:selectedRanges.map(({start,end})=>({start,end})),captions,style,profile:batchProfile,...renderOptions()});
  if(r){setBatchTarget(profile?.handle||'perfil escolhido');setNotice(`Lote iniciado: ${selectedRanges.length} corte(s). O Studio vai preparar e enviar para ${profile?.handle||'o perfil'} no Editor.`);waitForBatch.current=true;batchWasBusy.current=false;}
 }
 async function sendToEditor(output:Output){if(!current)return;const r=await act('to-editor',{id:current.id,output:output.id});if(r){setNotice('Corte enviado ao Editor de Reels.');onNavigate('editor');}}
 function toggle(id:string){setSelected(old=>old.includes(id)?old.filter(x=>x!==id):[...old,id]);}
 function updateRange(key:number,patch:Partial<ClipRange>){setBatchRanges(rows=>rows.map(row=>row.key===key?{...row,...patch}:row));}
 function addRange(){if(batchRanges.length>=20)return;setBatchRanges(rows=>[...rows,{key:Date.now(),start:'',end:'',selected:true}]);setCutsReady(true);}
 async function suggestCuts(){
  if(!current)return;waitForSuggestions.current=true;suggestionSeen.current=state.suggestions_id||'';setCutsReady(false);
  const r=await act('suggest-cuts',{id:current.id,max_seconds:Number(partLength),min_seconds:Number(minLength)});
  if(!r)waitForSuggestions.current=false;else setNotice('Analisando pausas de áudio e mudanças de cena…');
 }
 async function detectWebcam(){
  if(!current)return;
  const r=await act('detect-webcam',{id:current.id,start:Number(start),duration:Number(length)});
  if(r?.detected&&r.roi){setWebcamRoi(r.roi);setComposition('webcam');setNotice(`Webcam localizada (${Math.round((r.confidence||0)*100)}% de confiança). Confira e ajuste se precisar.`);}
  else if(r)setNotice(r.error||'Não localizei a webcam. Marque o retângulo manualmente.');
 }
 function selectMedia(v:Media){setActive(v.id);setStart('0');setLength(String(Math.min(60,Math.max(2,v.duration||60))));setBatchRanges([]);setCutsReady(false);setEditingStep(1);setContentRoi(null);setWebcamRoi(null);setSelectingRegion('');setComposition('crop');setNotice('');}
 function setRoi(kind:'content'|'webcam',roi:Roi){if(kind==='content')setContentRoi(roi);else setWebcamRoi(roi);}
 function pointerDown(e:PointerEvent<HTMLDivElement>){
  if(!selectingRegion||!stageRef.current)return;const rect=stageRef.current.getBoundingClientRect();
  const x=Math.max(0,Math.min(1,(e.clientX-rect.left)/rect.width)),y=Math.max(0,Math.min(1,(e.clientY-rect.top)/rect.height));
  dragRef.current={kind:selectingRegion,x,y};e.currentTarget.setPointerCapture(e.pointerId);setDraftRoi({x,y,w:0,h:0});
 }
 function pointerMove(e:PointerEvent<HTMLDivElement>){
  const drag=dragRef.current;if(!drag||!stageRef.current)return;const rect=stageRef.current.getBoundingClientRect();
  const x=Math.max(0,Math.min(1,(e.clientX-rect.left)/rect.width)),y=Math.max(0,Math.min(1,(e.clientY-rect.top)/rect.height));
  const roi={x:Math.min(x,drag.x),y:Math.min(y,drag.y),w:Math.abs(x-drag.x),h:Math.abs(y-drag.y)};setDraftRoi(roi);setRoi(drag.kind,roi);
 }
 function pointerUp(){dragRef.current=null;setDraftRoi(null);setSelectingRegion('');}
 const profileName=activeProfiles.find(p=>p.id===batchProfile)?.handle||'';

 useEffect(()=>{
  if(editingStep!==2||!selectedRanges[0])return;
  const video=videoRef.current;if(!video)return;
  const seek=()=>{video.currentTime=parseTime(selectedRanges[0].start);setStart(String(parseTime(selectedRanges[0].start)));setLength(String(Math.max(2,parseTime(selectedRanges[0].end)-parseTime(selectedRanges[0].start))));};
  if(video.readyState>=1)seek();else video.addEventListener('loadedmetadata',seek,{once:true});
  return()=>video.removeEventListener('loadedmetadata',seek);
 },[editingStep,current?.id,selectedRanges[0]?.key]);

 useEffect(()=>{
  const video=videoRef.current,canvas=canvasRef.current;if(!video||!canvas)return;
  const ctx=canvas.getContext('2d');if(!ctx)return;
  const outW=540,outH=composition==='webcam'?960:540;canvas.width=outW;canvas.height=outH;
  const draw=()=>{
   ctx.clearRect(0,0,outW,outH);ctx.fillStyle='#101114';ctx.fillRect(0,0,outW,outH);
   if(video.readyState<2||!video.videoWidth||!video.videoHeight)return;
   const vw=video.videoWidth,vh=video.videoHeight,roi=contentRoi||{x:0,y:0,w:1,h:1};
   const sx=Math.max(0,Math.round(roi.x*vw)),sy=Math.max(0,Math.round(roi.y*vh));
   const sw=Math.max(1,Math.min(vw-sx,Math.round(roi.w*vw))),sh=Math.max(1,Math.min(vh-sy,Math.round(roi.h*vh)));
   const drawCover=(dx:number,dy:number,dw:number,dh:number)=>{
    const scale=Math.max(dw/sw,dh/sh),cw=dw/scale,ch=dh/scale,cx=sx+(sw-cw)/2,cy=sy+(sh-ch)/2;
    ctx.drawImage(video,cx,cy,cw,ch,dx,dy,dw,dh);
   };
   if(composition==='webcam'){
    ctx.save();ctx.filter='blur(26px)';drawCover(-26,-26,outW+52,outH+52);ctx.restore();
    ctx.fillStyle='rgba(5,7,10,.24)';ctx.fillRect(0,0,outW,outH);
    const scale=Math.min(outW/sw,outH/sh),fw=sw*scale,fh=sh*scale,fx=(outW-fw)/2,fy=Math.min(40,Math.max(0,outH-fh));
    ctx.drawImage(video,sx,sy,sw,sh,fx,fy,fw,fh);
    if(webcamRoi){
     const wx=Math.max(0,Math.round(webcamRoi.x*vw)),wy=Math.max(0,Math.round(webcamRoi.y*vh));
     const ww=Math.max(1,Math.min(vw-wx,Math.round(webcamRoi.w*vw))),wh=Math.max(1,Math.min(vh-wy,Math.round(webcamRoi.h*vh)));
     const tw=Math.max(90,Math.min(168,fw*.32)),th=Math.max(60,Math.min(220,tw*wh/ww)),pad=14;
     const left=overlayPosition.endsWith('left')?fx+pad:fx+fw-tw-pad,top=overlayPosition.startsWith('top')?fy+pad:fy+fh-th-pad;
     ctx.save();ctx.shadowColor='rgba(0,0,0,.6)';ctx.shadowBlur=14;ctx.beginPath();ctx.roundRect(left,top,tw,th,12);ctx.clip();ctx.drawImage(video,wx,wy,ww,wh,left,top,tw,th);ctx.restore();
     ctx.save();ctx.strokeStyle='#fff';ctx.lineWidth=4;ctx.beginPath();ctx.roundRect(left,top,tw,th,12);ctx.stroke();ctx.restore();
    }
   }else drawCover(0,0,outW,outH);
  };
  let raf=0;const tick=()=>{draw();if(!video.paused&&!video.ended)raf=requestAnimationFrame(tick);};
  const onPlay=()=>{cancelAnimationFrame(raf);raf=requestAnimationFrame(tick);};
  const onFrame=()=>draw();
  video.addEventListener('play',onPlay);video.addEventListener('timeupdate',onFrame);video.addEventListener('seeked',onFrame);video.addEventListener('loadeddata',onFrame);video.addEventListener('loadedmetadata',onFrame);
  draw();if(!video.paused)onPlay();
  return()=>{cancelAnimationFrame(raf);video.removeEventListener('play',onPlay);video.removeEventListener('timeupdate',onFrame);video.removeEventListener('seeked',onFrame);video.removeEventListener('loadeddata',onFrame);video.removeEventListener('loadedmetadata',onFrame);};
 },[current?.id,editingStep,composition,contentRoi,webcamRoi,overlayPosition,sourceDimensions]);

 return <div className="podcast-lab">
  <section className="podcast-hero"><div><span className="eyebrow">FLUXO MANUAL · LOCAL</span><h2>Podcast & YouTube Lab</h2><p>Primeiro separe os trechos; depois configure uma edição para todos e envie ao perfil escolhido.</p></div><div className="podcast-flow"><span>Buscar</span><b>→</b><span>Trechos</span><b>→</b><span>Editar todos</span><b>→</b><span>Editor</span></div></section>
  {(notice||state.error)&&<div className="notice" role="alert">{state.error||notice}{batchTarget&&<button className="text-button" onClick={()=>onNavigate('editor')}>Ver fila no Editor de Reels <Clapperboard size={15}/></button>}</div>}
  {state.busy&&<section className="white-panel podcast-progress"><div><LoaderCircle className="spin" size={18}/><strong>{state.operation}</strong></div><div className="progress-track"><div style={{width:`${Math.round((state.progress||0)*100)}%`}}/></div><button className="text-button" onClick={()=>void act('cancel',{})}>Cancelar</button></section>}

  <section className="white-panel podcast-search">
   <div className="panel-actions"><div><h2>Buscar vídeo</h2><p>Procure por assunto, link, canal ou playlist do YouTube.</p></div><span className="count-pill">yt-dlp</span></div>
   <form onSubmit={e=>{e.preventDefault();void search();}} className="podcast-search-row"><div className="search-input"><Search size={18}/><input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Ex.: podcast humor ou https://youtube.com/…"/></div><button className="button primary" disabled={searchBusy||!query.trim()}>{searchBusy?<LoaderCircle className="spin" size={17}/>:<Search size={17}/>} {searchBusy?'Buscando…':'Buscar vídeos'}</button></form>
   {!!state.results.length&&<><div className="podcast-clip-download"><label className="checkbox-label"><input type="checkbox" checked={partialDownload} onChange={e=>setPartialDownload(e.target.checked)}/> Baixar somente um trecho</label>{partialDownload&&<div className="podcast-clip-fields"><label className="field-label">Início<input value={clipStart} onChange={e=>setClipStart(e.target.value)} placeholder="00:00"/></label><label className="field-label">Fim<input value={clipEnd} onChange={e=>setClipEnd(e.target.value)} placeholder="01:00"/></label><small>Segundos, mm:ss ou hh:mm:ss. O Studio solicita somente esse intervalo.</small></div>}</div>
    <div className="podcast-result-actions"><label><input type="checkbox" checked={state.results.length>0&&state.results.every(x=>selected.includes(x.id))} disabled={searchBusy} onChange={e=>setSelected(e.target.checked?state.results.map(x=>x.id):[])}/> Selecionar todos</label><button className="button secondary" disabled={searchBusy||!state.results.length} onClick={()=>setSelected(state.results.slice(0,5).map(x=>x.id))}>Primeiros 5</button><button className="button secondary" disabled={searchBusy||!state.results.length} onClick={()=>setSelected(state.results.slice(0,10).map(x=>x.id))}>Primeiros 10</button><button className="text-button" disabled={searchBusy||!selected.length} onClick={()=>setSelected([])}>Limpar seleção</button><span>{selected.length} selecionado(s)</span><button className="button primary" disabled={busy||searchBusy||!selected.length} onClick={downloadSelected}><Download size={17}/>{partialDownload?'Baixar trecho':'Baixar vídeo completo'}</button></div>
    <div className="podcast-grid">{state.results.map(v=><article key={v.id} className={'podcast-card '+(selected.includes(v.id)?'selected':'')}><label className="podcast-thumb"><input type="checkbox" checked={selected.includes(v.id)} disabled={searchBusy} onChange={()=>toggle(v.id)}/>{v.thumbnail?<img src={v.thumbnail} alt=""/>:<div><Film size={28}/></div>}<span>{durationLabel(v.duration)}</span></label><div><strong>{v.title}</strong><small>{v.uploader||'Canal não informado'} · {compact(v.views)} views</small><a href={v.url} target="_blank" rel="noreferrer">Abrir no YouTube <ExternalLink size={13}/></a></div></article>)}</div>
   </>}
  </section>

  <section className="white-panel podcast-library"><div className="panel-actions"><div><h2>Vídeos baixados</h2><p>Escolha um vídeo para separar em trechos.</p></div><span className="count-pill">{state.library.length}</span></div>
   {!state.library.length?<div className="empty"><div><Mic2 size={30}/></div><h3>Nenhum vídeo baixado ainda.</h3><p>Busque acima e baixe um vídeo para começar.</p></div>:<div className="podcast-library-strip">{state.library.map(v=><button key={v.id} className={current?.id===v.id?'active':''} onClick={()=>selectMedia(v)}><strong>{v.title}</strong><small>{v.uploader||'YouTube'} · {durationLabel(v.duration)} {v.partial?`· trecho ${durationLabel(v.source_start||0)}–${durationLabel(v.source_end||0)}`:''} {v.has_subtitles?'· legenda disponível':''}</small></button>)}</div>}
  </section>

  {current&&<>
   {editingStep===1&&<section className="white-panel podcast-wizard">
    <div className="podcast-wizard-heading"><div><span>ETAPA 1 DE 2</span><h2>Separar em trechos</h2><p>Gere os cortes automáticos e revise antes de editar.</p></div><span className="count-pill">{selectedRanges.length} selecionado(s)</span></div>
    <div className="podcast-cut-layout">
     <div className="podcast-cut-source"><video ref={videoRef} className="podcast-video" controls preload="metadata" src={'/api/podcast/media/'+encodeURIComponent(current.id)} onLoadedMetadata={e=>setSourceDimensions({width:e.currentTarget.videoWidth,height:e.currentTarget.videoHeight})}/><strong>{current.title}</strong><small>{current.uploader||'YouTube'} · {durationLabel(current.duration)}</small></div>
     <div className="podcast-cut-controls">
      <div className="podcast-auto-split"><div><strong><Sparkles size={16}/> Cortar automaticamente</strong><small>Usa pausas, mudanças de cena e legendas quando disponíveis.</small></div><button className="button primary" disabled={busy||!current.duration||!state.features?.context_cuts} onClick={()=>void suggestCuts()}><Scissors size={16}/>{busy?'Analisando…':'Gerar cortes automáticos'}</button><button className="button secondary" disabled={busy||!fixedRanges.length||fixedRanges.length>20} onClick={()=>{setBatchRanges(fixedRanges);setCutsReady(fixedRanges.length>0);setNotice(fixedRanges.length+' partes iguais criadas.');}}>{fixedRanges.length>20?'Aumente o máximo':'Dividir em partes iguais · '+fixedRanges.length}</button></div>
      <details className="podcast-cut-tuning"><summary>Ajustar duração dos cortes</summary><div><label className="field-label">Máximo (segundos)<input type="number" min="10" max="600" value={partLength} onChange={e=>setPartLength(e.target.value)}/></label><label className="field-label">Mínimo desejado<input type="number" min="2" max="599" value={minLength} onChange={e=>setMinLength(e.target.value)}/></label></div></details>
      <div className="podcast-cut-list-heading"><strong>Trechos encontrados</strong><small>{batchRanges.length?selectedRanges.length+' de '+batchRanges.length+' marcados':'Gere cortes para começar.'}</small></div>
      {!batchRanges.length?<div className="podcast-cut-empty"><Scissors size={22}/><p>Os trechos aparecerão aqui para revisar.</p></div>:<div className="podcast-batch-list">{batchRanges.map((row,index)=><div className={'podcast-batch-row '+(!row.selected?'muted':'')} key={row.key}><label className="podcast-batch-select"><input type="checkbox" checked={row.selected} onChange={e=>updateRange(row.key,{selected:e.target.checked})}/><strong>{String(index+1).padStart(2,'0')}</strong></label><label className="field-label">Início<input value={row.start} onChange={e=>updateRange(row.key,{start:e.target.value})}/></label><label className="field-label">Fim<input value={row.end} onChange={e=>updateRange(row.key,{end:e.target.value})}/></label><small className="podcast-range-reason">{row.reason||'Trecho editável'}</small><button className="text-button" onClick={()=>{if(videoRef.current)videoRef.current.currentTime=parseTime(row.start);setStart(String(parseTime(row.start)));setLength(String(Math.max(2,parseTime(row.end)-parseTime(row.start))));}}>Ver</button><button className="icon-button" disabled={batchRanges.length===1} onClick={()=>setBatchRanges(rows=>rows.filter(x=>x.key!==row.key))}><Trash2 size={16}/></button></div>)}</div>}
      <button className="button secondary" disabled={batchRanges.length>=20} onClick={addRange}><Plus size={16}/>Adicionar trecho manual</button>
     </div>
    </div>
    <div className="podcast-wizard-nav"><span>{cutsReady?'A edição será aplicada a todos os trechos marcados.':'Primeiro gere os cortes automáticos ou divida em partes iguais.'}</span><button className="button primary" disabled={!cutsReady||!validSelectedRanges||busy} onClick={()=>setEditingStep(2)}><Film size={17}/>Avançar para edição</button></div>
   </section>}
   {editingStep===2&&<>
    <div className="podcast-editor-intro"><button className="button secondary" onClick={()=>setEditingStep(1)}>← Voltar aos trechos</button><div><span>ETAPA 2 DE 2</span><h2>Editar todos juntos</h2><p>Uma configuração será aplicada aos {selectedRanges.length} trechos selecionados.</p></div></div>
    <div className="podcast-workbench">
     <section className="white-panel podcast-source-panel">
      <div className="podcast-step-title"><span>1</span><div><h2>Configure a edição do lote</h2><p>Enquadramento, webcam e legenda iguais em todos os cortes.</p></div></div>
      <div className="podcast-preview-range"><strong>Prévia do trecho</strong><div>{selectedRanges.map((row,i)=><button key={row.key} className="text-button" onClick={()=>{if(videoRef.current)videoRef.current.currentTime=parseTime(row.start);setStart(String(parseTime(row.start)));setLength(String(Math.max(2,parseTime(row.end)-parseTime(row.start))));}}>{String(i+1).padStart(2,'0')} · {row.start}–{row.end}</button>)}</div></div>
      <div ref={stageRef} className={'podcast-source-stage '+(selectingRegion?'is-selecting':'')} style={sourceDimensions.width?{aspectRatio:sourceDimensions.width+'/'+sourceDimensions.height,maxWidth:Math.min(780,Math.round(420*sourceDimensions.width/sourceDimensions.height))+'px'}:undefined}>
       <video ref={videoRef} className="podcast-source-video" controls preload="metadata" src={'/api/podcast/media/'+encodeURIComponent(current.id)} onLoadedMetadata={e=>setSourceDimensions({width:e.currentTarget.videoWidth,height:e.currentTarget.videoHeight})}/>
       <div className="podcast-roi-layer" onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp} onPointerCancel={pointerUp}>
        {contentRoi&&<div className="podcast-region-marker content" style={{left:contentRoi.x*100+'%',top:contentRoi.y*100+'%',width:contentRoi.w*100+'%',height:contentRoi.h*100+'%'}}><span>Conteúdo</span></div>}
        {webcamRoi&&<div className="podcast-region-marker webcam" style={{left:webcamRoi.x*100+'%',top:webcamRoi.y*100+'%',width:webcamRoi.w*100+'%',height:webcamRoi.h*100+'%'}}><span>Webcam</span></div>}
        {draftRoi&&<div className={'podcast-region-marker draft '+(selectingRegion==='content'?'content':'webcam')} style={{left:draftRoi.x*100+'%',top:draftRoi.y*100+'%',width:draftRoi.w*100+'%',height:draftRoi.h*100+'%'}}/>}
       </div>
      </div>
      <div className="podcast-composition-picker"><strong>Como quer montar todos os cortes?</strong><div><button className={composition==='crop'?'active':''} onClick={()=>setComposition('crop')}><Scissors size={16}/><span><b>Recorte inteligente</b><small>Enquadra as pessoas em formato quadrado.</small></span></button><button className={composition==='webcam'?'active':''} disabled={!state.features?.webcam_composition} onClick={()=>setComposition('webcam')}><Film size={16}/><span><b>Tela + webcam</b><small>O quadro começa abaixo da headline; webcam sobre o conteúdo.</small></span></button></div></div>
      {composition==='webcam'&&<div className="podcast-region-controls"><div><strong>Marque as áreas uma vez para o lote</strong><small>Arraste no vídeo para selecionar conteúdo e webcam.</small></div><div className="podcast-region-actions"><button className={'button secondary '+(selectingRegion==='content'?'active':'')} onClick={()=>setSelectingRegion(selectingRegion==='content'?'':'content')}>Marcar conteúdo</button><button className={'button secondary '+(selectingRegion==='webcam'?'active':'')} onClick={()=>setSelectingRegion(selectingRegion==='webcam'?'':'webcam')}>Marcar webcam</button><button className="button secondary" disabled={busy||!state.features?.webcam_composition} onClick={()=>void detectWebcam()}><ScanFace size={16}/>{pending?'Analisando…':'Detectar webcam'}</button></div><label className="field-label">Posição da webcam<select value={overlayPosition} onChange={e=>setOverlayPosition(e.target.value)}><option value="top-right">Superior direita</option><option value="top-left">Superior esquerda</option><option value="bottom-right">Inferior direita</option><option value="bottom-left">Inferior esquerda</option></select></label></div>}
      <label className="field-label">Enquadramento automático para todos<select value={style} onChange={e=>setStyle(e.target.value)}><option value="natural">Natural · preserva o grupo</option><option value="close">Mais próximo</option><option value="open">Mais aberto</option></select></label>
      <label className="checkbox-label"><input type="checkbox" checked={captions} onChange={e=>setCaptions(e.target.checked)}/><Subtitles size={16}/> Legenda do YouTube em todos quando disponível</label>
     </section>
     <section className="white-panel podcast-preview-panel"><div className="podcast-step-title"><span>2</span><div><h2>Prévia da edição</h2><p>O mesmo formato e enquadramento será usado nos cortes.</p></div></div><div className={'podcast-preview-frame '+(composition==='webcam'?'portrait':'square')}><canvas ref={canvasRef} aria-label="Prévia da composição do vídeo"/><span className="podcast-preview-badge">{composition==='webcam'?'9:16 · tela + webcam':'1:1 · recorte'}</span></div>{composition==='webcam'&&<p className="podcast-preview-tip">{contentRoi&&webcamRoi?<><Check size={15}/> Áreas marcadas; reproduza o vídeo para conferir.</>:<>Marque o conteúdo e a webcam no vídeo. A configuração vale para todos.</>}</p>}<div className="podcast-preview-key"><span><i className="content"/> Conteúdo selecionado</span>{composition==='webcam'&&<span><i className="webcam"/> Webcam sobreposta</span>}</div>{!!current.outputs?.length&&<details className="podcast-output-list"><summary>Cortes já renderizados ({current.outputs.length})</summary>{current.outputs.map(output=><article className="podcast-output" key={output.id}><video controls preload="metadata" style={{aspectRatio:output.width&&output.height?output.width+'/'+output.height:'1/1'}} src={'/api/podcast/output/'+encodeURIComponent(current.id)+'/'+encodeURIComponent(output.id)}/><div><strong>{output.name}</strong><small>{output.start.toFixed(1)}s → {(output.start+output.duration).toFixed(1)}s · {output.composition==='webcam'?'tela + webcam':output.style} · {output.captions}</small><div className="panel-actions"><button className="button primary" onClick={()=>void sendToEditor(output)}><Film size={16}/>Levar ao Editor</button><button className="icon-button" onClick={()=>void act('remove-output',{id:current.id,output:output.id})}><Trash2 size={16}/></button></div></div></article>)}</details>}</section>
    </div>
    <section className="white-panel podcast-batch"><div className="podcast-step-title"><span>3</span><div><h2>Enviar os {selectedRanges.length} cortes</h2><p>A edição configurada acima será aplicada igualmente a todos.</p></div></div><div className="podcast-batch-options"><div className="podcast-profile-picker"><label className="field-label">Buscar perfil para enviar<input value={profileQuery} onChange={e=>setProfileQuery(e.target.value)} placeholder="Digite @ ou nome do perfil"/></label><div className="podcast-profile-list">{filteredProfiles.length?filteredProfiles.map(p=><button key={p.id} className={batchProfile===p.id?'active':''} onClick={()=>setBatchProfile(p.id)}><span><b>{p.handle}</b><small>{p.name}</small></span>{batchProfile===p.id&&<Check size={17}/>}</button>):<small className="podcast-no-profiles">Nenhum perfil encontrado.</small>}</div></div><div className="podcast-batch-side"><strong>Edição aplicada aos {selectedRanges.length} trechos</strong><p>{profileName?'Selecionado: '+profileName+' · template salvo no Editor':'Escolha o perfil que vai receber estes cortes.'}</p>{!activeProfiles.length&&<small>Crie ou restaure um perfil no Editor de Reels.</small>}</div></div><div className="podcast-batch-submit"><span>{composition==='webcam'?'Saída vertical 1080 × 1920 · composição igual em todos':profileName?'Saída para '+profileName+' · recorte igual em todos':'Escolha o perfil de destino.'}</span><button className="button primary" disabled={busy||!activeProfiles.length||!batchProfile||!validSelectedRanges||(composition==='webcam'&&!webcamRoi)} onClick={()=>void sendBatch()}><Clapperboard size={17}/>Renderizar e enviar todos ao Editor</button></div></section>
   </>}
  </>}
 </div>;
}
