import {useEffect,useMemo,useRef,useState} from 'react';
import type {ChangeEvent,DragEvent} from 'react';
import {CalendarDays,Check,CheckCheck,ChevronDown,ChevronUp,Clock3,CloudUpload,Copy,Film,FolderPlus,GripVertical,AtSign,Layers3,LoaderCircle,Minus,Plus,Search,Settings2,ShieldCheck,Trash2,Video, X} from 'lucide-react';
import './onlypult-conveyor-lab.css';
import OnlypultScheduleCard from './OnlypultScheduleCard';
import {buildDelivery} from './onlypultDelivery';

type Profile={id:string;handle:string;name?:string;archived?:boolean};
type MediaItem={id:string;name:string;size:number;caption:string;firstComment:string;customCaption:boolean;shareFeed:boolean;dateTime:string;addedAt:number;serverPath?:string;previewUrl?:string;originFlow?:string};
type Mode='planner'|'custom'|'range';
type Lane={id:string;items:MediaItem[];bulkCaption:string;bulkFirst:string;bulkShare:boolean;nowCount:number;remaining:'schedule'|'hold';scheduleStyle?:'hours'|'days';gapHours?:1|2;dailyCount?:number;dailyTime?:string;mode:Mode;times:string[];days:number[];startDay:string;rangeStart:string;rangeEnd:string;selected:boolean;expanded:boolean;requestedPresetVersion?:string};
const STORE='wallace-onlypult-lab-drafts-v1';
const MAX_BYTES=300*1024*1024;
const WEEK=['Dom','Seg','Ter','Qua','Qui','Sex','Sáb'];
const defaultDay=()=>{const d=new Date();d.setDate(d.getDate()+1);return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')};
const makeLane=(id:string):Lane=>({id,items:[],bulkCaption:'',bulkFirst:'',bulkShare:true,nowCount:0,remaining:'schedule',scheduleStyle:'days',gapHours:1,dailyCount:5,dailyTime:'09:00',mode:'planner',times:['09:00','12:00','15:00','18:00','21:00'],days:[0,1,2,3,4,5,6],startDay:defaultDay(),rangeStart:'09:00',rangeEnd:'21:00',selected:true,expanded:true});
// User-requested schedule: five immediate Reels per profile, then up to five
// per day at 09:00, starting the next calendar day. Draft-only; no mLabs call.
const USER_REQUESTED_PRESET='2026-10-11-five-immediate-five-daily-09';
const USER_REQUESTED_PROFILES=new Set([
 'c79eea4e74c9456090f0f8296c7edd41', // @saidebaixofeed
 '57e2cdff4b4c4c38bc4352e4fd1f441a', // @segundosolcena
 '2c885a25a8c34b599526d4ec1a51c5db', // @quermisterio
]);
const withRequestedPreset=(lane:Lane):Lane=>{
 if(!USER_REQUESTED_PROFILES.has(lane.id)||
    lane.items.length<5||lane.requestedPresetVersion===USER_REQUESTED_PRESET)return lane;
 return {...lane,nowCount:5,remaining:'schedule',scheduleStyle:'days',
  dailyCount:5,dailyTime:'09:00',days:[0,1,2,3,4,5,6],
  startDay:defaultDay(),requestedPresetVersion:USER_REQUESTED_PRESET};
};
const sizeLabel=(n:number)=>n>=1048576?(n/1048576).toFixed(1)+' MB':Math.max(1,Math.round(n/1024))+' KB';
const token=()=>{try{return crypto.randomUUID()}catch{return String(Date.now())+Math.random().toString(36).slice(2)}};
const readDraft=():Lane[]=>{try{const raw=JSON.parse(localStorage.getItem(STORE)||'[]');return Array.isArray(raw)?raw.filter((a:Lane)=>a&&typeof a.id==='string'&&Array.isArray(a.items)).slice(0,20).map(withRequestedPreset):[]}catch{return []}};
function mediaDb():Promise<IDBDatabase>{
 return new Promise((resolve,reject)=>{
  const req=indexedDB.open('wallace-onlypult-lab-media',1);
  req.onupgradeneeded=()=>{if(!req.result.objectStoreNames.contains('media'))req.result.createObjectStore('media')};
  req.onsuccess=()=>resolve(req.result);
  req.onerror=()=>reject(req.error);
 });
}
async function mediaWrite(key:string,file:Blob):Promise<void>{
 const db=await mediaDb();
 return new Promise((resolve,reject)=>{const tx=db.transaction('media','readwrite');tx.objectStore('media').put(file,key);tx.oncomplete=()=>{db.close();resolve()};tx.onerror=()=>{db.close();reject(tx.error)};tx.onabort=()=>{db.close();reject(tx.error)}});
}
async function mediaRead(key:string):Promise<Blob|null>{
 const db=await mediaDb();
 return new Promise((resolve,reject)=>{const tx=db.transaction('media','readonly');const q=tx.objectStore('media').get(key);q.onsuccess=()=>resolve(q.result instanceof Blob?q.result:null);q.onerror=()=>reject(q.error);tx.oncomplete=()=>db.close();tx.onerror=()=>{db.close();reject(tx.error)}});
}
async function mediaDelete(key:string):Promise<void>{
 const db=await mediaDb();
 return new Promise((resolve,reject)=>{const tx=db.transaction('media','readwrite');tx.objectStore('media').delete(key);tx.oncomplete=()=>{db.close();resolve()};tx.onerror=()=>{db.close();reject(tx.error)}});
}

type Flow={id:string;profile:string;handle:string;count:number;status:string;completed:number;failed:number;paths:string[];error?:string};
type Transfer={token:string;profile:string;paths:string[]};
const DISMISSED='wallace-onlypult-lab-dismissed-v1';
const readDismissed=():string[]=>{try{const v=JSON.parse(localStorage.getItem(DISMISSED)||'[]');return Array.isArray(v)?v.filter(x=>typeof x==='string'):[]}catch{return []}};
const basename=(path:string)=>path.split(/[\\/]/).pop()||'Reel renderizado.mp4';
export default function OnlypultConveyorLab({transfer,onTransferConsumed,isVisible=true}:{transfer?:Transfer|null;onTransferConsumed?:()=>void;isVisible?:boolean}){

 const [profiles,setProfiles]=useState<Profile[]>([]);
 const [profileError,setProfileError]=useState('');
 const [lanes,setLanes]=useState<Lane[]>(readDraft);
 const [search,setSearch]=useState('');
 const [chooser,setChooser]=useState(false);
 const [notice,setNotice]=useState('');
 const [uploading,setUploading]=useState<string|null>(null);
 const [review,setReview]=useState(false);
 const [bulkTarget,setBulkTarget]=useState<string|null>(null);
 const [preserve,setPreserve]=useState(true);
 const [flows,setFlows]=useState<Flow[]>([]);
 const [sending,setSending]=useState<string|null>(null);
 const [mlabsRunningHandles,setMlabsRunningHandles]=useState<string[]>([]);
 const [mlabsAlreadyScheduled,setMlabsAlreadyScheduled]=useState<Record<string,number>>({});
 const [mlabsStatusChecked,setMlabsStatusChecked]=useState(false);
 const [dismissed,setDismissed]=useState<string[]>(readDismissed);
 const lastTransfer=useRef('');
 const [previewItem,setPreviewItem]=useState<{id:string;url:string;name:string}|null>(null);
 const picker=useRef<HTMLInputElement|null>(null);
 const pickerLane=useRef('');
 const mediaUrl=useRef<string|null>(null);
 useEffect(()=>{let active=true;fetch('/api/editor/catalog',{credentials:'same-origin'}).then(async r=>{if(!r.ok)throw new Error('Não foi possível consultar o catálogo de contas.');return r.json()}).then(data=>{if(active)setProfiles(Array.isArray(data.profiles)?data.profiles:[])}).catch(e=>{if(active)setProfileError(String((e as Error).message))});return ()=>{active=false}},[]);
 useEffect(()=>{try{localStorage.setItem(STORE,JSON.stringify(lanes))}catch{setNotice('O navegador não conseguiu salvar as configurações locais da esteira.')}},[lanes]);
 useEffect(()=>()=>{if(mediaUrl.current)URL.revokeObjectURL(mediaUrl.current)},[]);
 // Read-only: avoid queueing duplicate publication while mLabs already works on this profile.
 useEffect(()=>{
  if(!isVisible)return;
  let active=true;
  const read=async()=>{
   try{
    const response=await fetch('/api/mlabs/activity',{credentials:'same-origin'});
    if(!response.ok)throw Error('mLabs unavailable');
    const data=await response.json() as {running_batches?:string[];batches?:{id:string;handle?:string;items?:{status?:string}[]}[]};
    const running=new Set(Array.isArray(data.running_batches)?data.running_batches:[]);
    const handles=(Array.isArray(data.batches)?data.batches:[])
     .filter(b=>b&&running.has(b.id)&&typeof b.handle==='string')
     .map(b=>b.handle!).sort();
     // Prevent duplicate scheduling of batches whose items mLabs already accepted.
     // Needs explicit reconciliation, even after no batch remains running.
     const accepted:Record<string,number>={};
     // Only these three batches are being reconciled after the Oct 11 restart.
     // Do not block unrelated accounts with historical scheduled items.
     const unreconciledIds=new Set([
      '1c6ab8315e5f48489c53c830d5c7d89d',
      '514a99f990984b16a4adeb0a9155a01e',
      '567813553d3749ba9e9d54b942569e9f',
     ]);
     for(const batch of Array.isArray(data.batches)?data.batches:[]){
      if(!batch?.handle||!unreconciledIds.has(batch.id))continue;
      const count=(Array.isArray(batch.items)?batch.items:[]).filter(item=>item?.status==='Agendado na mLabs').length;
      if(count)accepted[batch.handle]=(accepted[batch.handle]||0)+count;
     }
     if(active){setMlabsRunningHandles(handles);setMlabsAlreadyScheduled(accepted);setMlabsStatusChecked(true)}
   }catch{if(active)setMlabsStatusChecked(false)}
  };
  void read();
  const timer=setInterval(()=>void read(),12000);
  return()=>{active=false;clearInterval(timer)};
 },[isVisible]);

 useEffect(()=>{if(!isVisible)return;let live=true;
  const poll=async()=>{
   try{
    const response=await fetch('/api/onlypult-flow/state');
    if(!response.ok)return;
    const data=await response.json();
    if(!live||!Array.isArray(data.flows))return;
    const found=data.flows as Flow[];
    setFlows(found);
    const ignored=new Set(readDismissed());
    setLanes(old=>{
     let changed=false;
     const next=[...old];
     for(const flow of found){
      if(!Array.isArray(flow.paths)||!flow.paths.length)continue;
      let idx=next.findIndex(l=>l.id===flow.profile);
      if(idx<0){
       if(next.length>=20)continue;
       next.push(makeLane(flow.profile));idx=next.length-1;changed=true;
      }
      let lane=next[idx];
      const extra:MediaItem[]=[];
      for(let n=0;n<flow.paths.length;n++){
       const file=flow.paths[n];
       if(ignored.has(file)||lane.items.some(v=>v.serverPath===file))continue;
       extra.push({id:'flow-'+flow.id+'-'+n,name:basename(file),size:0,
        caption:lane.bulkCaption,firstComment:'',customCaption:false,shareFeed:true,
        dateTime:'',addedAt:Date.now(),serverPath:file,
        previewUrl:'/api/onlypult-flow/video/'+flow.id+'/'+n,originFlow:flow.id});
      }
      if(extra.length){next[idx]=withRequestedPreset({...lane,items:[...lane.items,...extra]});changed=true}
     }
     return changed?next:old;
    });
   }catch{}
  };
  void poll();
  const timer=setInterval(()=>void poll(),6000);
  return()=>{live=false;clearInterval(timer)};
 },[isVisible]);
 useEffect(()=>{
  if(!transfer||!transfer.paths?.length||lastTransfer.current===transfer.token)return;
  lastTransfer.current=transfer.token;
  const ignored=new Set(readDismissed());
  setLanes(old=>{
   let idx=old.findIndex(l=>l.id===transfer.profile);
   const next=[...old];
   if(idx<0){if(next.length>=20)return old;next.push(makeLane(transfer.profile));idx=next.length-1}
   const lane=next[idx];
   const extra=transfer.paths.filter(path=>path&&!ignored.has(path)&&!lane.items.some(v=>v.serverPath===path)).map((path,i):MediaItem=>({
    id:'editor-'+transfer.token+'-'+i,name:basename(path),size:0,caption:lane.bulkCaption,
    firstComment:'',customCaption:false,shareFeed:true,dateTime:'',
    addedAt:Date.now(),serverPath:path,previewUrl:'/api/onlypult-flow/editor-video?path='+encodeURIComponent(path),
   }));
   next[idx]=withRequestedPreset({...lane,items:[...lane.items,...extra]});
   return next;
  });
  setNotice('Renderização recebida do Editor. Revise a conta e os horários antes de enviar à mLabs.');
  onTransferConsumed?.();
 },[transfer?.token]);
 const markDismissed=(paths:string[])=>{
  if(!paths.length)return;
  const next=[...new Set([...readDismissed(),...paths])].slice(-4000);
  localStorage.setItem(DISMISSED,JSON.stringify(next));
  setDismissed(next);
 };
 const sendLane=async(lane:Lane,skipConfirm=false):Promise<boolean>=>{
  if(sending)return false;
  let plan:ReturnType<typeof buildDelivery>;
  try{plan=buildDelivery(lane)}catch(e){setNotice((e as Error).message);return false}
  if(!lane.id||!profiles.some(p=>p.id===lane.id&&!p.archived)){setNotice('Perfil não encontrado no catálogo ativo.');return false}
  const captions=plan.paths.map(v=>(v.caption||lane.bulkCaption||'').trim());
  if(new Set(captions).size>1){setNotice('Os vídeos têm legendas individuais diferentes. A mLabs deste fluxo usa uma legenda por lote; padronize antes de enviar.');return false}
  const userCount=plan.paths.length;
  const handle=profiles.find(p=>p.id===lane.id)?.handle||lane.id;
  const summary=handle+' — '+plan.immediate+' agora, '+plan.scheduled+' agendados, '+plan.held+' guardados. Total enviado: '+userCount+'.\n\nConfirma o envio REAL destes Reels à fila da mLabs?';
  if(!skipConfirm&&!window.confirm(summary))return false;
  setSending(lane.id);setNotice('');
  try{
   const resolved:string[]=[];
   for(const item of plan.paths){
    if(item.serverPath){resolved.push(item.serverPath);continue}
    const blob=await mediaRead(item.id);
    if(!blob)throw Error('O arquivo '+item.name+' não está mais neste navegador. Reimporte o MP4.');
    const form=new FormData();
    form.set('profile',lane.id);
    form.set('file',blob,item.name);
    const response=await fetch('/api/onlypult-flow/upload',{method:'POST',body:form});
    const data=await response.json();
    if(!response.ok||!data.path)throw Error(data.error||'Falha ao transferir um MP4 local para o Studio.');
    resolved.push(data.path);
    setLanes(old=>old.map(l=>l.id!==lane.id?l:{...l,items:l.items.map(v=>v.id===item.id?{...v,serverPath:data.path,previewUrl:data.preview}:v)}));
   }
   const response=await fetch('/api/mlabs/send',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},
    body:JSON.stringify({profile:lane.id,paths:resolved,mode:plan.mode,
     schedule_variant:'free',publish_at:plan.slots,now_count:plan.immediate,
     caption:captions[0]||''})});
   const data=await response.json();
   if(!response.ok)throw Error(data.error||'A mLabs não recebeu o lote.');
   const sentIds=new Set(plan.paths.map(v=>v.id));
   markDismissed(resolved);
   setLanes(old=>old.map(l=>l.id!==lane.id?l:{
    ...l,nowCount:0,items:l.items.filter(v=>!sentIds.has(v.id))
   }));
   for(const item of plan.paths)if(!item.originFlow)void mediaDelete(item.id).catch(()=>{});
   setNotice('Lote entregue à fila da mLabs para '+handle+'. Confira a confirmação no painel Publicação mLabs; isto ainda NÃO comprova publicação no Instagram.');
   return true;
  }catch(e){setNotice('Envio interrompido: '+(e as Error).message);return false}
  finally{setSending(null)}
 };

 
 const activeProduction=(pid:string)=>!mlabsStatusChecked||
  mlabsRunningHandles.includes(profiles.find(p=>p.id===pid)?.handle||'')||
  (mlabsAlreadyScheduled[profiles.find(p=>p.id===pid)?.handle||'']||0)>0||
  flows.some(f=>f.profile===pid&&
  !['Concluído','Concluído com falhas','Falhou','Cancelado'].includes(f.status));
 const sendSelected=async()=>{
  if(sending||!selected.length)return;
  const pending=selected.filter(l=>activeProduction(l.id));
  if(pending.length){setNotice('Aguarde o fim do render destas contas antes de enviar: '+pending.map(l=>profiles.find(p=>p.id===l.id)?.handle||l.id).join(', '));return}
  const planned:{lane:Lane;plan:ReturnType<typeof buildDelivery>}[]=[];
  try{
   for(const lane of selected){
    const plan=buildDelivery(lane);
    const captions=plan.paths.map(v=>(v.caption||lane.bulkCaption||'').trim());
    if(new Set(captions).size>1)throw Error('Legendas individuais diferentes na conta '+(profiles.find(p=>p.id===lane.id)?.handle||lane.id)+'. Padronize essa conta.');
    planned.push({lane,plan});
   }
  }catch(e){setNotice((e as Error).message);return}
  const summary=planned.map(x=>(profiles.find(p=>p.id===x.lane.id)?.handle||x.lane.id)+
   ': '+x.plan.immediate+' agora, '+x.plan.scheduled+' agendar, '+x.plan.held+' guardar').join('\n');
  if(!window.confirm('Confirma o envio REAL de '+planned.length+' conta(s) à fila da mLabs?\n\n'+summary+
   '\n\nOs horários serão validados pela agenda real da mLabs. Esta ação NÃO poderá ser desfeita automaticamente.'))return;
  setReview(false);
  let ok=0;
  for(const entry of planned){
   if(await sendLane(entry.lane,true))ok++;
   else break;
  }
  if(ok===planned.length)setNotice('Solicitações das '+ok+' contas recebidas pela fila da mLabs. Confira a seção Publicação mLabs para verificar o resultado real de cada uma.');
 };

 const activeProfiles=useMemo(()=>profiles.filter(p=>!p.archived),[profiles]);
 const shownProfiles=useMemo(()=>activeProfiles.filter(p=>(p.handle+' '+(p.name||'')).toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())&&!lanes.some(l=>l.id===p.id)).slice(0,35),[activeProfiles,search,lanes]);
 const total=lanes.reduce((a,b)=>a+b.items.length,0);
 const selected=lanes.filter(l=>l.selected&&l.items.length);
 const now=selected.reduce((a,l)=>a+Math.min(l.nowCount,l.items.length),0);
 const schedule=selected.reduce((a,l)=>a+(l.remaining==='schedule'?Math.max(0,l.items.length-l.nowCount):0),0);
 const hold=selected.reduce((a,l)=>a+(l.remaining==='hold'?Math.max(0,l.items.length-l.nowCount):0),0);
 const update=(id:string,fn:(lane:Lane)=>Lane)=>setLanes(ls=>ls.map(l=>l.id===id?fn(l):l));
 const addLane=(id:string)=>{setLanes(ls=>ls.some(l=>l.id===id)?ls:ls.length>=20?ls:[...ls,makeLane(id)]);setChooser(false);setSearch('');setNotice('')};
 const removeLane=(id:string)=>{const lane=lanes.find(l=>l.id===id);if(!lane)return;if(lane.items.length&&!window.confirm('Remover esta conta da esteira e apagar os arquivos guardados neste rascunho?'))return;markDismissed(lane.items.filter(v=>v.serverPath).map(v=>v.serverPath!));setLanes(ls=>ls.filter(l=>l.id!==id));for(const item of lane.items)void mediaDelete(item.id).catch(()=>{})};
 const addFiles=async(id:string,files:FileList|File[])=>{
  if(uploading)return;
  const list=Array.from(files);
  const valid=list.filter(f=>f.name.toLowerCase().endsWith('.mp4')&&f.size>0&&f.size<=MAX_BYTES);
  if(list.length!==valid.length)setNotice('Apenas MP4 de até 300 MB são aceitos nesta primeira versão.');
  const lane=lanes.find(l=>l.id===id);
  if(!lane)return;
  if(!valid.length)return;
  const allowance=Math.max(0,50-lane.items.length);
  if(valid.length>allowance)setNotice('Limite do laboratório: até 50 vídeos por card.');
  setUploading(id);
  const added:MediaItem[]=[];
  let failed=0;
  for(const file of valid.slice(0,allowance)){
   const key=token();
   try{
    await mediaWrite(key,file);
    added.push({id:key,name:file.name,size:file.size,caption:'',firstComment:'',customCaption:false,shareFeed:lane.bulkShare,dateTime:'',addedAt:Date.now()});
   }catch{failed++}
  }
  if(added.length)setLanes(ls=>ls.map(l=>l.id===id?withRequestedPreset({...l,items:[...l.items,...added]}):l));
  setUploading(null);
  if(failed)setNotice(failed+' arquivo(s) não foram salvos no navegador. Confira espaço livre e permissão de armazenamento.');
 };
 const removeItem=(id:string,itemId:string)=>{const media=lanes.find(l=>l.id===id)?.items.find(v=>v.id===itemId);if(media?.serverPath)markDismissed([media.serverPath]);update(id,l=>({...l,items:l.items.filter(v=>v.id!==itemId),nowCount:Math.min(l.nowCount,l.items.length-1)}));void mediaDelete(itemId).catch(()=>{});if(previewItem?.id===itemId)closePreview()};
 const moveItem=(id:string,index:number,offset:number)=>{
  update(id,l=>{const items=[...l.items],next=index+offset;if(next<0||next>=items.length)return l;[items[index],items[next]]=[items[next],items[index]];return {...l,items}});
 };
 const applyBulk=(id:string)=>{
  update(id,l=>({...l,items:l.items.map(v=>preserve&&v.customCaption?v:{...v,caption:l.bulkCaption,customCaption:false})}));
  setBulkTarget(null);setNotice('Main Form aplicado aos vídeos elegíveis desta conta.');
 };
 const openPreview=async(v:MediaItem)=>{
  try{
   if(v.previewUrl){
    setPreviewItem({id:v.id,url:v.previewUrl,name:v.name});return;
   }
   const blob=await mediaRead(v.id);
   if(!blob){setNotice('O vídeo não está disponível no armazenamento do navegador. Remova e adicione novamente.');return}
   if(mediaUrl.current)URL.revokeObjectURL(mediaUrl.current);
   const url=URL.createObjectURL(blob);mediaUrl.current=url;setPreviewItem({id:v.id,url,name:v.name});
  }catch{setNotice('Não foi possível abrir este vídeo do rascunho local.')}
 };
 const closePreview=()=>{setPreviewItem(null);if(mediaUrl.current){URL.revokeObjectURL(mediaUrl.current);mediaUrl.current=null}};
 const chosenLabels=selected.map(l=>{const p=profiles.find(p=>p.id===l.id);return (p?.handle||l.id)+' · '+l.items.length+' vídeos'});
 return <section className="onlylab" aria-label="Esteira Onlypult LAB">
  <div className="onlylab-intro">
   <div><div className="onlylab-eyebrow"><Layers3 size={14}/> Laboratório isolado · Engenharia reversa Onlypult</div><h2>Esteira de publicação</h2><p>Uma conta por card. Adicione os vídeos, monte as legendas e configure os horários sem mudar de tela.</p></div>
   <div className="onlylab-summary"><span><strong>{lanes.length}</strong> contas</span><span><strong>{total}</strong> vídeos</span><span><strong>{selected.length}</strong> selecionadas</span></div>
  </div>
  <div className="onlylab-safety"><ShieldCheck size={17}/><span><strong>Esteira integrada:</strong> MP4s renderizados chegam automaticamente do Editor. Agendamentos ainda são prévias até você confirmar o envio REAL à mLabs. A mLabs valida vagas e executa a publicação conforme sua própria fila.</span></div>
  {flows.length>0&&<div className="onlylab-flow-monitor"><strong>Produções recebidas do backend</strong><div>{flows.slice(0,12).map(flow=><span key={flow.id}>{flow.handle}: {flow.status} · {flow.completed||0}/{flow.count} Reels{flow.error?' · '+flow.error:''}</span>)}</div></div>}
  {mlabsRunningHandles.length>0&&<div className="onlylab-safety"><ShieldCheck size={17}/><span><strong>mLabs ocupada:</strong> {mlabsRunningHandles.join(', ')}. O envio permanece bloqueado enquanto houver lotes ativos.</span></div>}
  {Object.keys(mlabsAlreadyScheduled).length>0&&<div className="onlylab-safety"><ShieldCheck size={17}/><span><strong>Envio anterior detectado:</strong> {Object.entries(mlabsAlreadyScheduled).map(([handle,count])=>handle+' ('+count+' agendados)').join(', ')}. Para evitar duplicações, o envio dessas contas está bloqueado até conferir a agenda real da mLabs.</span></div>}
  <div className="onlylab-toolbar">
   <div className="onlylab-toolbar-left"><button type="button" className="onlylab-primary" onClick={()=>setChooser(v=>!v)}><Plus size={17}/> Adicionar conta</button><span>Arraste MP4 para o card correspondente</span></div>
   <div className="onlylab-toolbar-right"><button type="button" className="onlylab-subtle" onClick={()=>setLanes(ls=>ls.map(l=>({...l,selected:l.items.length>0})))}><CheckCheck size={15}/> Selecionar com vídeos</button><button type="button" className="onlylab-primary" disabled={!selected.length} onClick={()=>setReview(true)}>Revisar esteira <ChevronDown size={15}/></button></div>
  </div>
  {chooser&&<div className="onlylab-chooser"><div className="onlylab-chooser-top"><strong>Adicionar conta do Editor</strong><button onClick={()=>setChooser(false)} aria-label="Fechar lista de contas"><X size={16}/></button></div><div className="onlylab-search"><Search size={16}/><input autoFocus value={search} onChange={e=>setSearch(e.target.value)} placeholder="Buscar @perfil ou nome" aria-label="Buscar contas para a esteira"/></div>{profileError&&<p className="onlylab-alert">{profileError}</p>}<div className="onlylab-profile-results">{shownProfiles.map(p=><button type="button" key={p.id} onClick={()=>addLane(p.id)}><span className="onlylab-avatar">{p.handle.replace('@','').slice(0,1).toUpperCase()}</span><span><strong>{p.handle}</strong><small>{p.name||'Conta Instagram'}</small></span><Plus size={15}/></button>)}{!shownProfiles.length&&!profileError&&<small>Nenhum perfil adicional encontrado.</small>}</div></div>}
  {!lanes.length?<div className="onlylab-empty"><Layers3 size={34}/><h3>Comece escolhendo a primeira conta</h3><p>Você pode abrir vários cards e alimentar cada um com vídeos diferentes. Nenhum arquivo será publicado sem a integração e confirmação futuras.</p><button className="onlylab-primary" onClick={()=>setChooser(true)}><FolderPlus size={17}/> Escolher conta</button></div>:null}
  <input ref={picker} type="file" accept="video/mp4,.mp4" multiple hidden onChange={(e:ChangeEvent<HTMLInputElement>)=>{if(e.target.files)void addFiles(pickerLane.current,e.target.files);e.target.value=''}}/>
  <div className="onlylab-lanes">
   {lanes.map(lane=>{
    const profile=profiles.find(p=>p.id===lane.id);
    return <article className="onlylab-lane" key={lane.id} aria-label={'Conta '+(profile?.handle||lane.id)}>
     <div className="onlylab-lane-top"><label className="onlylab-lane-check"><input type="checkbox" checked={lane.selected} onChange={e=>update(lane.id,l=>({...l,selected:e.target.checked}))} aria-label={'Selecionar '+(profile?.handle||lane.id)}/></label><span className="onlylab-avatar"><AtSign size={16}/></span><div className="onlylab-lane-name"><strong>{profile?.handle||lane.id}</strong><small>{profile?.name||'Perfil do Studio'} · {lane.requestedPresetVersion===USER_REQUESTED_PRESET?'5 agora + até 5/dia às 09h (rascunho)':'Rascunho local'}</small></div><span className="onlylab-count">{lane.items.length} Reels</span><button className="onlylab-icon" title="Recolher ou expandir" aria-label="Recolher ou expandir card" onClick={()=>update(lane.id,l=>({...l,expanded:!l.expanded}))}>{lane.expanded?<ChevronUp size={17}/>:<ChevronDown size={17}/>}</button><button className="onlylab-icon" title="Remover card" aria-label="Remover conta da esteira" onClick={()=>removeLane(lane.id)}><X size={17}/></button></div>
     {lane.expanded&&<>
      <div className="onlylab-main"><div className="onlylab-section-title"><span><Copy size={15}/> Main Form · legenda em massa</span><button type="button" onClick={()=>{setBulkTarget(lane.id);setPreserve(true)}} disabled={!lane.items.length}>Aplicar aos {lane.items.length} vídeos</button></div>
       <div className="onlylab-fields"><label>Legenda principal<textarea rows={3} value={lane.bulkCaption} onChange={e=>update(lane.id,l=>({...l,bulkCaption:e.target.value}))} placeholder="Escreva uma vez e aplique aos vídeos desta conta..."/></label></div>
      </div>
      <div className="onlylab-drop" role="group" aria-label={'Área de upload '+(profile?.handle||lane.id)} onDragOver={(e:DragEvent<HTMLDivElement>)=>{e.preventDefault();e.currentTarget.classList.add('onlylab-dragging')}} onDragLeave={e=>e.currentTarget.classList.remove('onlylab-dragging')} onDrop={e=>{e.preventDefault();e.currentTarget.classList.remove('onlylab-dragging');void addFiles(lane.id,e.dataTransfer.files)}}>
       <CloudUpload size={23}/><div><strong>{uploading===lane.id?'Guardando os vídeos...':'Solte vários arquivos MP4 aqui'}</strong><span>Até 50 vídeos neste card · 300 MB por arquivo</span></div><button type="button" disabled={!!uploading} onClick={()=>{pickerLane.current=lane.id;picker.current?.click()}}>{uploading===lane.id?<LoaderCircle size={15} className="spin"/>:<Plus size={15}/>} Selecionar vídeos</button>
      </div>
      {!!lane.items.length&&<div className="onlylab-reels"><div className="onlylab-section-title"><span><Video size={15}/> Arquivos deste perfil</span><small>Reordene e edite individualmente</small></div>{lane.items.map((v,index)=><div className="onlylab-reel" key={v.id}>
       <button className="onlylab-reel-thumb" title="Prévia do arquivo" aria-label={'Abrir prévia '+v.name} onClick={()=>void openPreview(v)}><Film size={19}/><span>{String(index+1).padStart(2,'0')}</span></button>
       <div className="onlylab-reel-body"><strong title={v.name}>{v.name}</strong><small>{v.serverPath?'MP4 no disco · pronto':sizeLabel(v.size)+' · rascunho local'} · Vídeo #{index+1}</small><details><summary>Editar legenda e publicação</summary><label>Legenda individual<textarea rows={2} value={v.caption} onChange={e=>update(lane.id,l=>({...l,items:l.items.map(x=>x.id===v.id?{...x,caption:e.target.value,customCaption:true}:x)}))}/></label></details></div>
       <div className="onlylab-reel-actions"><button title="Subir na fila" disabled={index===0} onClick={()=>moveItem(lane.id,index,-1)}><ChevronUp size={15}/></button><button title="Descer na fila" disabled={index===lane.items.length-1} onClick={()=>moveItem(lane.id,index,1)}><ChevronDown size={15}/></button><button title="Remover vídeo" onClick={()=>removeItem(lane.id,v.id)}><Trash2 size={15}/></button></div>
      </div>)}</div>}
      <OnlypultScheduleCard lane={lane} profileName={profile?.handle||lane.id} onUpdate={patch=>update(lane.id,l=>({...l,...patch}))}/>
      {lane.items.length>0&&<div className="onlylab-sendbar"><div><strong>Enviar somente esta conta à mLabs</strong><small>Confirmação obrigatória · horários sujeitos à disponibilidade real</small></div><button className="onlylab-primary" type="button" disabled={sending!==null||activeProduction(lane.id)} onClick={()=>void sendLane(lane)}>{sending===lane.id?'Enviando…':'Revisar e enviar à mLabs'}</button></div>}
     </>}
    </article>
   })}
  </div>
  {notice&&<div className="onlylab-notice" role="status"><span>{notice}</span><button title="Fechar aviso" onClick={()=>setNotice('')}><X size={14}/></button></div>}
  {bulkTarget&&<div className="onlylab-overlay" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)setBulkTarget(null)}}><div className="onlylab-dialog" role="dialog" aria-modal="true" aria-label="Aplicar Main Form"><div className="onlylab-dialog-title"><h3>Aplicar legenda em massa</h3><button onClick={()=>setBulkTarget(null)} aria-label="Fechar"><X size={18}/></button></div><p>As configurações serão aplicadas somente aos vídeos deste card. Outros perfis não serão alterados.</p><label className="onlylab-mini-check"><input type="checkbox" checked={preserve} onChange={e=>setPreserve(e.target.checked)}/> Preservar vídeos que já têm legenda personalizada</label><div className="onlylab-dialog-actions"><button className="onlylab-subtle" onClick={()=>setBulkTarget(null)}>Cancelar</button><button className="onlylab-primary" onClick={()=>applyBulk(bulkTarget)}><Check size={16}/> Aplicar nesta conta</button></div></div></div>}
  {review&&<div className="onlylab-overlay" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)setReview(false)}}><div className="onlylab-dialog onlylab-review" role="dialog" aria-modal="true" aria-label="Revisão da esteira"><div className="onlylab-dialog-title"><div><h3>Revisar esteira</h3><small>Revise quantidades e horários antes de enviar à mLabs</small></div><button onClick={()=>setReview(false)} aria-label="Fechar"><X size={18}/></button></div><div className="onlylab-review-summary"><span><strong>{selected.length}</strong> contas</span><span><strong>{now}</strong> publicar agora</span><span><strong>{schedule}</strong> agendar</span><span><strong>{hold}</strong> guardar</span></div><div className="onlylab-review-list">{chosenLabels.map((s,i)=><div key={s}><Check size={15}/><span>{s}</span><small>{selected[i].nowCount} agora · {selected[i].remaining==='schedule'?selected[i].items.length-selected[i].nowCount:0} agendar · {selected[i].remaining==='hold'?'rascunho':selected[i].scheduleStyle==='hours'?'a cada '+(selected[i].gapHours===2?'2h':'1h'):'próximos dias às '+(selected[i].dailyTime||'09:00')}</small></div>)}</div><p className="onlylab-alert">A mLabs receberá lotes REAIS após sua confirmação. Espere todas as renderizações acabarem e confira as vagas. Enviar à fila não significa publicação concluída no Instagram.</p><div className="onlylab-dialog-actions"><button className="onlylab-subtle" onClick={()=>setReview(false)}>Voltar e editar</button><button className="onlylab-subtle" onClick={()=>setReview(false)}><ShieldCheck size={16}/> Manter rascunhos</button><button className="onlylab-primary" disabled={sending!==null||selected.some(l=>activeProduction(l.id))} onClick={()=>void sendSelected()}><CheckCheck size={16}/> Enviar {selected.length} conta(s) à mLabs</button></div></div></div>}
  {previewItem&&<div className="onlylab-overlay" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)closePreview()}}><div className="onlylab-dialog onlylab-video-preview" role="dialog" aria-modal="true" aria-label="Prévia do vídeo"><div className="onlylab-dialog-title"><h3>{previewItem.name}</h3><button onClick={closePreview} aria-label="Fechar vídeo"><X size={18}/></button></div><video src={previewItem.url} controls playsInline preload="metadata"/></div></div>}
 </section>;
}
