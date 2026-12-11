import SceneContext from './SceneContext';
import {useEffect,useRef,useState} from 'react';
import {Clapperboard,FolderOpen,Plus,Save,ImagePlus,Play,Download,Trash2,LoaderCircle,ArrowRight,UserRound,Film,Send,RotateCw} from 'lucide-react';
import {IconCheck as AccountIconCheck,IconFilm as AccountIconFilm,IconPlus as AccountIconPlus,IconRefresh as AccountIconRefresh,IconSearch as AccountIconSearch,IconTrash as AccountIconTrash,IconUsers as AccountIconUsers,IconX as AccountIconX} from './StudioIcons';
import './editor.css';
import './profiles.css';
import './editor-layout.css';
import AutoTools from './AutoTools';
import SmartFraming from './SmartFraming';
import EditorRawAccount from './EditorRawAccount';
import MlabsQuickConnect from './MlabsQuickConnect';
import ReelStylePicker, {type ReelStyle} from './ReelStylePicker';
import {defaultViralHeaderSettings, type ViralHeaderSettings} from './viral-header-settings';
import EditorTemplateSettings from './EditorTemplateSettings';
import HeadlinesBulk from './HeadlinesBulk';
import './editor-sections.css';
import {progressValue,rowIsStale,type ProcessMonitorState,type RenderMonitorRow} from './ProcessMonitor';
import {useConfirm} from './ConfirmDialog';
type Profile={folder?:string;archived?:boolean;created_at?:string;platform?:'instagram'|'facebook_page';identity_mode?:'template'|'raw_clippers';reel_style?:ReelStyle;viral_header_settings?:ViralHeaderSettings;headline_length_limit?:number|null;search_keyword?:string;id:string;name:string;handle:string;bio?:string;theme:string;headlines:string[];phrase_enabled:boolean;verified:boolean;watermark:boolean;video_tint_strength?:number;background_style?:string;background_start?:string;background_end?:string;background_opacity?:number;background_blur?:number;background_shade?:number;footer_subtitle_enabled?:boolean;footer_subtitle_text?:string;footer_subtitle_size?:'small'|'medium';footer_subtitle_offset_y?:number;footer_subtitle_align?:'left'|'center';identity_logo_scale?:number;identity_name_scale?:number;identity_handle_scale?:number;identity_verified_scale?:number;avatar?:string;background?:string;template?:string;count?:number;completed?:string[]};
type Source={id:string;name:string;width:number;height:number;duration:number;start?:number;auto_crop_top?:number;auto_crop_bottom?:number;auto_crop_left?:number;auto_crop_right?:number;auto_crop_method?:string;auto_clean?:string};
type Crop={left:number;right:number;top:number;bottom:number;x:number;y:number;fit:string};
type Item={id:string;crop:Crop;headline:string};
type Job={id:string;name:string;state:string;headline:string;path:string;error?:string;validated?:boolean;mlabs_status?:string;mlabs_review_status?:string};
type AutoSchedule=Record<string,unknown>&{id?:string;delivery_mode?:string;pipeline_status?:string;pipeline_message?:string;pipeline_batch_ids?:string[]};
type QueueEntry=RenderMonitorRow & {results:Job[];jobs?:Job[];auto_schedule?:AutoSchedule;review_context?:{workflow_mode?:string}|null;review_edit_context?:{applied?:boolean;targets?:Record<string,unknown>}|null};
type PrimaryTransferStatus={is_primary:boolean;state:'primary'|'checking'|'ready'|'exists'|'unavailable';available:boolean;exists:boolean;browser_session_available?:boolean;error?:string;target_handle?:string;target_name?:string;target_archived?:boolean};
const fresh=():Profile=>({id:'',platform:'instagram',identity_mode:'template',reel_style:'standard',viral_header_settings:defaultViralHeaderSettings(),name:'',handle:'',theme:'white',headlines:[''],phrase_enabled:true,verified:false,watermark:true,background_style:'solid',background_start:'#d8b2bd',background_end:'#f5e8e9',background_opacity:28,background_blur:18,background_shade:38,video_tint_strength:6,footer_subtitle_enabled:false,footer_subtitle_text:'Assista completo no link da bio',footer_subtitle_size:'small',footer_subtitle_offset_y:0,footer_subtitle_align:'left',identity_logo_scale:100,identity_name_scale:100,identity_handle_scale:100,identity_verified_scale:100});
const cropDefault=(fit='contain'):Crop=>({left:0,right:0,top:0,bottom:0,x:50,y:50,fit});
async function call(path:string,body?:unknown){const r=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(data.error||'Não foi possível concluir.');return data;}
const inactiveMonitor:ProcessMonitorState={activity:null,mlabs:null,online:false,receivedAt:0,recentUntil:{},progressAt:{},hasActiveWork:false,refreshNow:()=>{}};
type EditorSection='accounts'|'video-edit'|'rendering';
const sectionStep:Record<EditorSection,string>={accounts:'template','video-edit':'videos',rendering:'export'};
const stepSection:Record<string,EditorSection>={template:'accounts',videos:'video-edit',export:'rendering'};
export default function Editor({busy,folder,active=true,section='accounts',onSectionChange,onNavigate,monitor=inactiveMonitor,transfer,createProfileRequest,recycleProfileRequest,onPublish,onPublishMany}:{busy:boolean;folder:string;active?:boolean;section?:EditorSection;onSectionChange?:(section:EditorSection)=>void;onNavigate?:(view:string)=>void;monitor?:ProcessMonitorState;transfer?:{token:string;ids:string[];profile?:string};createProfileRequest?:number;recycleProfileRequest?:{id:string;nonce:number}|null;onPublish?:(profile:string,paths:string[],platform:'instagram'|'facebook_page')=>void;onPublishMany?:(batches:Array<{profile:string;handle:string;paths:string[];platform:'instagram'|'facebook_page'}>)=>void}){
 const confirm=useConfirm();
 const canTransferToPrimary=window.location.port==='8766';
 const [monitorNow,setMonitorNow]=useState(()=>Date.now());
 const [renderRecoveryAvailable,setRenderRecoveryAvailable]=useState(false);
 const [profiles,setProfiles]=useState<Profile[]>([]),[sources,setSources]=useState<Source[]>([]),[jobs,setJobs]=useState<Job[]>([]);
 const [jobsProfile,setJobsProfile]=useState(''),[exportBusy,setExportBusy]=useState(false),[renderQueue,setRenderQueue]=useState<QueueEntry[]>([]);
 const [autoPipelineStates,setAutoPipelineStates]=useState<Record<string,{status:string;message:string;batch_ids:string[]}>>({});
 const renderQueueRef=useRef(renderQueue),queueDetailsRef=useRef(new Set<string>());renderQueueRef.current=renderQueue;
 const [profile,setProfile]=useState<Profile>(fresh),[headlines,setHeadlines]=useState(''),[dirty,setDirty]=useState(false),[selected,setSelected]=useState<string[]>([]),[focus,setFocus]=useState(''),[items,setItems]=useState<Record<string,Item>>({});
 const [pending,setPending]=useState(false),[error,setError]=useState(''),[queueNotice,setQueueNotice]=useState(''),[preview,setPreview]=useState(''),[identityPreview,setIdentityPreview]=useState(''),[identityPreviewBusy,setIdentityPreviewBusy]=useState(false),[identityPreviewError,setIdentityPreviewError]=useState(''),[identityVersion,setIdentityVersion]=useState(0),[base,setBase]=useState(folder),[subfolder,setSubfolder]=useState(''),[tab,setTab]=useState('template');
 const [profileQuery,setProfileQuery]=useState(''),[showArchived,setShowArchived]=useState(false);
 const [primaryTransferStatus,setPrimaryTransferStatus]=useState<PrimaryTransferStatus|null>(null),[transferNotice,setTransferNotice]=useState('');
 const [sourceQuery,setSourceQuery]=useState('');
 const [smartGap,setSmartGap]=useState(16);
 const hasMonitoredRender=!!monitor.activity?.render_queue.some(row=>row.status==='Renderizando');
 useEffect(()=>{
  if(!active||section!=='rendering'){setRenderRecoveryAvailable(false);return;}
  let live=true;
  const check=()=>void call('editor/capabilities').then(result=>{
   if(live)setRenderRecoveryAvailable(result.retry_failed_render===true&&result.durable_flow_recovery===true&&result.resume_interrupted_render===true);
  }).catch(()=>{if(live)setRenderRecoveryAvailable(false)});
  check();
  const timer=window.setInterval(check,15000);
  return()=>{live=false;window.clearInterval(timer)};
 },[active,section]);
 useEffect(()=>{
  if(!active||section!=='rendering')return;
  let live=true;
  void call('mlabs/state').then(result=>{
   if(!live)return;
   const states:Record<string,{status:string;message:string;batch_ids:string[]}>= {};
   for(const pipeline of result.automation_jobs||[])if(pipeline?.id)states[pipeline.id]={status:String(pipeline.status||''),message:String(pipeline.message||''),batch_ids:Array.isArray(pipeline.batch_ids)?pipeline.batch_ids:[]};
   setAutoPipelineStates(states);
  }).catch(()=>{});
  return()=>{live=false};
 },[active,section]);
 const checkPrimaryTransfer=async(profileId=profile.id)=>{
  if(!profileId){setPrimaryTransferStatus(null);return;}
  try{
   const status=await call('editor/primary-transfer-status?profile='+encodeURIComponent(profileId));
   setPrimaryTransferStatus(status as PrimaryTransferStatus);
  }catch(e){setPrimaryTransferStatus({is_primary:false,state:'unavailable',available:false,exists:false,error:(e as Error).message});}
 };
 useEffect(()=>{
  if(!canTransferToPrimary||!active||tab!=='template'||!profile.id||profile.archived){setPrimaryTransferStatus(null);return;}
  let live=true;
  const check=async()=>{try{const status=await call('editor/primary-transfer-status?profile='+encodeURIComponent(profile.id));if(live)setPrimaryTransferStatus(status as PrimaryTransferStatus);}catch(e){if(live)setPrimaryTransferStatus({is_primary:false,state:'unavailable',available:false,exists:false,error:(e as Error).message});}};
  setPrimaryTransferStatus({is_primary:false,state:'checking',available:false,exists:false});
  void check();
  const timer=window.setInterval(()=>void check(),30000);
  return()=>{live=false;window.clearInterval(timer);};
 },[canTransferToPrimary,active,tab,profile.id,profile.archived]);
 useEffect(()=>{
  if(!active||!hasMonitoredRender)return;
  setMonitorNow(Date.now());
  const timer=window.setInterval(()=>setMonitorNow(Date.now()),1000);
  return()=>window.clearInterval(timer);
 },[active&&hasMonitoredRender]);
 useEffect(()=>{
  const key='wallace-smart-gap:'+(profile.id||'new');
  try{const raw=localStorage.getItem(key),value=raw===null?16:Number(raw);setSmartGap(Number.isFinite(value)&&value>=0&&value<=60?value:16)}catch{setSmartGap(16)}
 },[profile.id]);
 function setSmartTemplateGap(value:number){setSmartGap(value);try{localStorage.setItem('wallace-smart-gap:'+(profile.id||'new'),String(value))}catch{}}
  const drafts=useRef<Record<string,{selected:string[];focus:string;items:Record<string,Item>;base:string;subfolder:string}>>({});
  const transferred=useRef('');
  const handledProfileRequest=useRef(0);
 const handledRecycleRequest=useRef(0);
 const goStep=(next:string)=>{setTab(next);onSectionChange?.(stepSection[next]||'accounts')};
 useEffect(()=>{const next=sectionStep[section];if(next&&tab!==next)setTab(next)},[section]);
 const applyState=(s:any,full:boolean)=>{setJobs(s.jobs||[]);setJobsProfile(s.jobs_profile||'');setExportBusy(!!s.export_busy);if(full){setProfiles(s.profiles||[]);setSources(s.sources||[]);const queue=s.render_queue||[];queueDetailsRef.current=new Set(queue.filter((row:QueueEntry)=>row.results?.length).map((row:QueueEntry)=>row.id));setRenderQueue(queue);return;}const previous=renderQueueRef.current;const merged=(s.render_queue||[]).map((row:QueueEntry)=>{const old=previous.find(item=>item.id===row.id);return {...row,results:old?.results||[],jobs:old?.jobs||[],auto_schedule:old?.auto_schedule};});setRenderQueue(merged);for(const row of merged){if(['Renderizando','Na fila','Pausado'].includes(row.status)||row.results.length||queueDetailsRef.current.has(row.id))continue;queueDetailsRef.current.add(row.id);void call('editor/state').then(full=>{const detail=(full.render_queue||[]).find((x:QueueEntry)=>x.id===row.id);if(detail)setRenderQueue(current=>current.map(item=>item.id===row.id?{...item,results:detail.results||[]}:item))}).catch(()=>{});}};
 const refresh=async()=>{const s=await call('editor/state');applyState(s,true);};
 async function refreshAfterHeadlineBulk(){const s=await call('editor/state');applyState(s,true);const updated=(s.profiles||[]).find((item:Profile)=>item.id===profile.id);if(updated){setProfile({...fresh(),...updated});setHeadlines(updated.headlines?.[0]||'');setDirty(false);setIdentityVersion(value=>value+1);}}
 useEffect(()=>{
  if(!active)return;
  let live=true;
  // The Accounts screen only needs profile/template metadata. The full state
  // also includes every saved export fingerprint and up to 500 render lots,
  // which made this first paint grow with the Studio's history.
  const load=section==='accounts'?call('editor/catalog'):call('editor/state');
  void load.then(s=>{
   if(!live)return;
   if(section==='accounts'){
    const incoming=Array.isArray(s.profiles)?s.profiles as Profile[]:[];
    setProfiles(current=>{
     const previous=new Map(current.map(item=>[item.id,item]));
     return incoming.map(item=>({...previous.get(item.id),...item,completed:previous.get(item.id)?.completed}));
    });
   }else applyState(s,true);
  }).catch(()=>{});
  return()=>{live=false};
 },[active,section]);
 useEffect(()=>{if(active&&monitor.activity)applyState(monitor.activity,false);},[active,monitor.activity]);
 useEffect(()=>()=>{if(preview)URL.revokeObjectURL(preview);},[preview]);
 useEffect(()=>()=>{if(identityPreview)URL.revokeObjectURL(identityPreview);},[identityPreview]);
 const [previewBusy,setPreviewBusy]=useState(false),[previewError,setPreviewError]=useState('');
  useEffect(()=>{if(!transfer?.ids.length||transferred.current===transfer.token)return;if(transfer.profile){const target=profiles.find(p=>p.id===transfer.profile);if(!target)return;chooseProfile(target)}transferred.current=transfer.token;setSelected(transfer.ids);setFocus(transfer.ids[0]);goStep('videos');void refresh();},[transfer?.token,profiles]);
  useEffect(()=>{if(!active||!recycleProfileRequest||handledRecycleRequest.current===recycleProfileRequest.nonce)return;
   const candidate=profiles.find(p=>p.id===recycleProfileRequest.id);
   if(!candidate)return;
   handledRecycleRequest.current=recycleProfileRequest.nonce;
   void(async()=>{
    if(dirty&&!(await confirm({title:'Abrir vídeos do perfil?',message:'Você tem alterações não salvas na identidade atual. Descartar o rascunho e abrir os vídeos já importados?',confirmLabel:'Abrir vídeos'})))return;
    chooseProfile(candidate);
     goStep('videos');
    setSourceQuery('');
    setError('');
   })();
  },[active,recycleProfileRequest?.nonce,profiles]);
  useEffect(()=>{if(!createProfileRequest||handledProfileRequest.current===createProfileRequest)return;handledProfileRequest.current=createProfileRequest;void(async()=>{if(dirty&&!(await confirm({title:'Criar outro perfil?',message:'As alterações não salvas da identidade atual serão descartadas.',confirmLabel:'Criar perfil'})))return;setProfileQuery('');setShowArchived(false);chooseProfile(fresh());setTab('template');})();},[createProfileRequest]);
 function navigateBatch(delta:number){if(!selected.length)return;const pos=selected.indexOf(focus);setFocus(selected[(Math.max(0,pos)+delta+selected.length)%selected.length]);}
 useEffect(()=>{if(!active||tab!=='videos')return;const onKey=(e:KeyboardEvent)=>{const target=e.target as HTMLElement;if(e.ctrlKey||e.altKey||e.metaKey||target.closest('input,textarea,select,button,video,[contenteditable=true],[role=dialog]'))return;if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();navigateBatch(e.key==='ArrowRight'?1:-1)}};window.addEventListener('keydown',onKey);return()=>window.removeEventListener('keydown',onKey)},[active,tab,selected,focus]);
 useEffect(()=>{setPreview('');setPreviewError('');if(!active||tab!=='videos'||!focus||!profile.id||busy||pending)return;let live=true;const controller=new AbortController();const timer=setTimeout(()=>{setPreviewBusy(true);void renderPreview(controller.signal).then(blob=>{if(live&&blob)setPreview(URL.createObjectURL(blob))}).catch(e=>{if(live&&e.name!=='AbortError')setPreviewError(e.message)}).finally(()=>{if(live)setPreviewBusy(false)})},450);return()=>{live=false;clearTimeout(timer);controller.abort();setPreviewBusy(false)}},[active,tab,focus,items,profile,headlines,dirty,busy,pending,selected.join(','),sources.map(s=>s.id).join(',')]);
  useEffect(()=>{setIdentityPreviewError('');if(!active||tab!=='template'||profile.identity_mode==='raw_clippers')return;let live=true;const controller=new AbortController();const timer=setTimeout(()=>{setIdentityPreviewBusy(true);void fetch('/api/editor/identity-preview',{signal:controller.signal,method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({...profile,headlines:headlineList})}).then(async r=>{if(!r.ok)throw Error((await r.json()).error||'Não foi possível gerar a prévia.');return r.blob()}).then(blob=>{if(!live)return;const next=URL.createObjectURL(blob);setIdentityPreview(prev=>{if(prev)URL.revokeObjectURL(prev);return next})}).catch(e=>{if(live&&e.name!=='AbortError')setIdentityPreviewError(e.message)}).finally(()=>{if(live)setIdentityPreviewBusy(false)})},250);return()=>{live=false;clearTimeout(timer);controller.abort();setIdentityPreviewBusy(false)}},[active,tab,profile.id,profile.name,profile.handle,profile.theme,profile.phrase_enabled,profile.verified,profile.watermark,profile.background_style,profile.background_start,profile.background_end,profile.background_opacity,profile.background_blur,profile.background_shade,profile.footer_subtitle_enabled,profile.footer_subtitle_text,profile.footer_subtitle_size,profile.footer_subtitle_offset_y,profile.footer_subtitle_align,profile.identity_logo_scale,profile.identity_name_scale,profile.identity_handle_scale,profile.identity_verified_scale,profile.video_tint_strength,profile.viral_header_settings,headlines,identityVersion,profile.identity_mode,profile.reel_style]);
 const cropFit=profile.reel_style==='viral_header'?'cover':'contain';
 const scenePlayer=useRef<HTMLVideoElement|null>(null);
 const current=sources.find(s=>s.id===focus), config=items[focus]||{id:focus,crop:{...cropDefault(cropFit),top:(current&&current.auto_crop_top)||0,bottom:(current&&current.auto_crop_bottom)||0,left:(current&&current.auto_crop_left)||0,right:(current&&current.auto_crop_right)||0},headline:''};
 const saved=profiles.find(p=>p.id===profile.id), count=saved?.count||0, headlineList=headlines.trim()?[headlines.trim()]:[];
 const visibleSources=sources.filter(s=>s.name.toLocaleLowerCase().includes(sourceQuery.trim().toLocaleLowerCase()));
 const profileCards=profiles.filter(p=>(showArchived||!p.archived||p.id===profile.id)&&(!profileQuery||p.id===profile.id||(p.name+' '+p.handle).toLowerCase().includes(profileQuery.toLowerCase())));
 const visibleIds=visibleSources.map(s=>s.id);
 function addVisible(limit:number){const ids=visibleIds.slice(0,limit);setSelected(old=>[...new Set([...old,...ids])]);if(ids.length&&!focus)setFocus(ids[0]);}
 function selectFirstVisible(limit:number){const shown=new Set(visibleIds);const ids=visibleIds.slice(0,limit);setSelected(old=>[...old.filter(id=>!shown.has(id)),...ids]);if(ids.length)setFocus(ids[0]);}
 function removeVisible(){const shown=new Set(visibleIds);setSelected(old=>old.filter(id=>!shown.has(id)));}
 async function action(fn:()=>Promise<void>){setPending(true);setError('');try{await fn();await refresh();}catch(e){setError((e as Error).message);}finally{setPending(false);}}
 async function sendProfileToPrimary(){
  if(!profile.id||dirty||primaryTransferStatus?.state!=='ready')return;
  if(!(await confirm({title:`Enviar ${profile.handle} para a instância 65?`,message:`O Studio vai copiar a identidade, arquivos visuais, legenda e capa padrão. ${primaryTransferStatus.browser_session_available?'Também copiará o perfil isolado do Chrome desta conta, com cookies e logins salvos; feche as janelas Chrome desta conta nas duas instâncias antes de confirmar.':'Não encontrei uma sessão de navegador salva para esta conta; será necessário entrar nos sites pela 65.'} Senhas digitadas somente durante a montagem não ficam salvas pelo Studio. Depois da cópia, este cadastro será arquivado aqui na 66. Filas e publicações não são transferidas.`,confirmLabel:'Enviar e arquivar'})))return;
  setPending(true);setError('');setTransferNotice('');
  try{
   const result=await call('editor/send-to-primary',{profile:profile.id});
   if(result.profile)chooseProfile(result.profile);
   setShowArchived(true);
   setTransferNotice(result.message||`${profile.handle} foi enviado para a 65 e arquivado na 66. Valide o acesso mLabs na 65.`);
   await refresh();
   await checkPrimaryTransfer(profile.id);
  }catch(e){setError((e as Error).message);await checkPrimaryTransfer(profile.id);}
  finally{setPending(false);}
 }
 async function sendBrowserSessionToPrimary(){
  if(!profile.id||dirty||primaryTransferStatus?.state!=='exists'||!primaryTransferStatus.browser_session_available)return;
  if(!(await confirm({title:`Enviar logins salvos de ${profile.handle} para a 65?`,message:'O Studio copiará o perfil isolado do Chrome desta conta, incluindo cookies e logins salvos. A sessão atual da 65 será guardada em backup antes da troca. Feche as janelas Chrome desta conta nas duas instâncias; a operação será bloqueada se houver uma janela ou tarefa ativa. Senhas digitadas apenas na montagem não são armazenadas pelo Studio.',confirmLabel:'Copiar logins salvos'})))return;
  setPending(true);setError('');setTransferNotice('');
  try{
   const result=await call('editor/send-browser-session-to-primary',{profile:profile.id});
   setTransferNotice(result.message||`Os logins salvos de ${profile.handle} foram copiados para a 65.`);
   await checkPrimaryTransfer(profile.id);
  }catch(e){setError((e as Error).message);await checkPrimaryTransfer(profile.id);}
  finally{setPending(false);}
 }
  const disabled=busy||pending;
  const sameProfileExport=exportBusy&&!!profile.id&&profile.id===jobsProfile;
  async function saveTemplate(){if(profile.identity_mode==='template'&&(profile.reel_style||'standard')!=='original'&&profile.phrase_enabled&&!headlines.trim()){setError('Escreva uma headline ou desative a opção de headline padrão.');return;}void action(async()=>{const result=await call('editor/profile',{...profile,id:profile.id||undefined,headlines:headlineList});chooseProfile(result.profile);setIdentityVersion(value=>value+1);});}
 const displayQueue=renderQueue.map(queue=>{const pipelineId=queue.auto_schedule?.id;const pipeline=pipelineId?autoPipelineStates[pipelineId]:undefined;return pipeline?{...queue,auto_schedule:{...queue.auto_schedule,pipeline_status:pipeline.status,pipeline_message:pipeline.message,pipeline_batch_ids:pipeline.batch_ids}}:queue;});
 const canRecoverAutoPipeline=(queue:QueueEntry)=>!!queue.auto_schedule?.id&&queue.auto_schedule.pipeline_status==='Pausado'&&!(queue.auto_schedule.pipeline_batch_ids?.length);
 const finishedQueue=displayQueue.filter(q=>!['Na fila','Renderizando','Pausado'].includes(q.status));
  const clearableFinishedQueue=finishedQueue.filter(q=>!(q.failed||q.results?.some(job=>job.state==='Falhou'))&&!['review','radar_review'].includes(q.review_context?.workflow_mode||'')&&!(q.review_edit_context&&Object.keys(q.review_edit_context).length&&!q.review_edit_context.applied));
 const activeQueues=displayQueue.filter(q=>['Na fila','Renderizando','Pausado'].includes(q.status)||
   ((monitor.recentUntil[q.id]||0)>Date.now()));
 const historyQueues=displayQueue.filter(q=>!activeQueues.includes(q));
 const isReviewQueue=(queue:QueueEntry)=>['review','radar_review'].includes(queue.review_context?.workflow_mode||'');
 const automaticRecoveryBatches=finishedQueue.filter(queue=>canRecoverAutoPipeline(queue)&&!isReviewQueue(queue)&&
  (queue.results||[]).some(job=>job.state==='Concluído'&&job.path&&!job.mlabs_status&&!job.mlabs_review_status));
 const automaticRecoveryVideoCount=automaticRecoveryBatches.reduce((total,queue)=>total+
  (queue.results||[]).filter(job=>job.state==='Concluído'&&job.path&&!job.mlabs_status&&!job.mlabs_review_status).length,0);
 const automaticPipelinePendingCount=finishedQueue.reduce((total,queue)=>total+
  (queue.auto_schedule?.id&&!canRecoverAutoPipeline(queue)&&!isReviewQueue(queue)?(queue.results||[]).filter(job=>job.state==='Concluído'&&job.path&&!job.mlabs_status&&!job.mlabs_review_status).length:0),0);
 const productionBatches=(()=>{
  const grouped=new Map<string,{profile:string;handle:string;paths:string[];platform:'instagram'|'facebook_page'}>();
  for(const queue of finishedQueue){
   // Automatic pipelines and Radar review lots retain their established handoff.
   // Never route them through the manual publisher.
   if(queue.auto_schedule?.id||isReviewQueue(queue))continue;
   const savedProfile=profiles.find(item=>item.id===queue.profile);
   if(!savedProfile||savedProfile.archived)continue;
   const key=queue.profile;
   let batch=grouped.get(key);
   if(!batch){batch={profile:queue.profile,handle:savedProfile.handle||queue.handle,paths:[],platform:savedProfile.platform==='facebook_page'?'facebook_page':'instagram'};grouped.set(key,batch);}
   for(const job of queue.results||[]){
    if(job.state==='Concluído'&&job.path&&!job.mlabs_status&&!job.mlabs_review_status&&!batch.paths.includes(job.path))batch.paths.push(job.path);
   }
  }
  return [...grouped.values()].filter(batch=>batch.paths.length>0);
 })();
 const productionVideoCount=productionBatches.reduce((total,batch)=>total+batch.paths.length,0);
 const alreadyInMlabsCount=finishedQueue.reduce((total,queue)=>total+(queue.results||[]).filter(job=>!!job.mlabs_status).length,0);
 const mlabsReviewCount=finishedQueue.reduce((total,queue)=>total+(queue.results||[]).filter(job=>!!job.mlabs_review_status).length,0);
 const runningCount=renderQueue.filter(q=>q.status==='Renderizando').length;
 const queuedCount=renderQueue.filter(q=>q.status==='Na fila').length;
 const slotLabel=monitor.activity?monitor.activity.active_slots+'/'+monitor.activity.capacity:'indisponível';
 async function removeQueueItem(q:QueueEntry){if(!(await confirm({title:`Remover ${q.handle} da lista?`,message:'Somente o registro desta fila será removido. Os vídeos exportados e o histórico de headlines serão preservados.',confirmLabel:'Remover da lista',danger:true})))return;void action(async()=>{await call('editor/remove-queue-item',{id:q.id});});}
  async function retryFailedQueue(q:QueueEntry){const failed=Number(q.failed||q.results?.filter(job=>job.state==='Falhou').length||0);if(!failed||['Na fila','Renderizando','Pausado'].includes(q.status))return;if(!(await confirm({title:`Tentar novamente ${failed} vídeo(s) de ${q.handle}?`,message:'O Studio repetirá somente os vídeos que falharam. Os MP4s concluídos serão preservados e não serão renderizados de novo. A produção e o agendamento não serão iniciados.',confirmLabel:'Tentar falhas'})))return;void action(async()=>{const result=await call('editor/retry-failed-render',{id:q.id});setQueueNotice(`${result.queued||failed} vídeo(s) com falha voltaram para a fila de renderização.`);});}
 async function resumeInterruptedQueue(q:QueueEntry){const interrupted=q.results?.filter(job=>job.state==='Cancelado').length||0;if(!interrupted||q.status!=='Cancelado')return;const completed=q.results?.filter(job=>job.state==='Concluído'&&job.path).length||0;if(!(await confirm({title:`Retomar o lote de ${q.handle}?`,message:`O Studio continuará os ${interrupted} vídeo(s) incompleto(s) a partir dos resultados salvos. Até ${completed} MP4(s) já concluído(s) serão mantidos. Nada será enviado ou agendado na mLabs.`,confirmLabel:'Retomar renderização'})))return;void action(async()=>{const result=await call('editor/resume-interrupted-render',{id:q.id});setQueueNotice(result.queued?`${result.queued} vídeo(s) incompleto(s) de ${q.handle} voltaram à fila. Os MP4s já concluídos foram preservados.`:`${q.handle}: todos os MP4s já estavam concluídos.`);});}
 async function availableProductionBatches(batches:Array<{profile:string;handle:string;paths:string[];platform:'instagram'|'facebook_page'}>){
  const output=await call('editor/previews');
  const available=new Set<string>((output.items||[]).filter((item:any)=>item.validated===true&&typeof item.path==='string'&&item.path).map((item:any)=>item.path));
  let missing=0;
  const valid=batches.map(batch=>{const paths=batch.paths.filter(path=>available.has(path));missing+=batch.paths.length-paths.length;return {...batch,paths};}).filter(batch=>batch.paths.length>0);
  return {batches:valid,missing};
 }
 async function sendQueueToProduction(q:QueueEntry){
  if(!onPublish)return;
  if(q.auto_schedule?.id||isReviewQueue(q)){
   setQueueNotice(`${q.handle}: este lote pertence a um fluxo automático ou à revisão do Radar. Ele não será desviado para a publicação manual.`);
   return;
  }
  setPending(true);setError('');
  try{
   const already=(q.results||[]).filter(job=>job.mlabs_status);
   const needsReview=(q.results||[]).filter(job=>job.mlabs_review_status);
   const batch={profile:q.profile,handle:q.handle,platform:profiles.find(p=>p.id===q.profile)?.platform==='facebook_page'?'facebook_page' as const:'instagram' as const,paths:(q.results||[]).filter(job=>job.state==='Concluído'&&job.path&&!job.mlabs_status&&!job.mlabs_review_status).map(job=>job.path)};
   if(!batch.paths.length){if(already.length)setQueueNotice(`${already.length} vídeo(s) de ${q.handle} já estão confirmados nos registros da mLabs. Nenhum arquivo foi reenviado.`);else if(needsReview.length)setQueueNotice(`${needsReview.length} vídeo(s) de ${q.handle} aguardam conferência do resultado na mLabs. Confira-os antes de tentar enviar novamente.`);else setError(`${q.handle}: não há MP4s concluídos disponíveis para produção.`);return;}
   const result=await availableProductionBatches([batch]);
   const valid=result.batches[0];
   if(!valid){setError(`${q.handle}: os MP4s deste lote não estão disponíveis para produção. O registro continua no histórico; renderize novamente os arquivos ausentes.`);return;}
   onPublish(valid.profile,valid.paths,valid.platform);
   setQueueNotice(`${valid.paths.length} MP4(s) existentes de ${q.handle} foram levados à Publicação mLabs.${result.missing?` ${result.missing} arquivo(s) ausente(s) ficaram de fora.`:''} Nada foi agendado ainda.`);
  }catch(e){setError(`Não consegui conferir os MP4s deste lote: ${(e as Error).message}`);}
  finally{setPending(false);}
 }
 async function clearFinishedQueue(){const eligible=clearableFinishedQueue.length;if(!eligible||!(await confirm({title:'Limpar exportações concluídas?',message:`${eligible} lote(s) concluído(s) elegível(eis) serão removidos somente desta lista. Os MP4s serão preservados; itens que aguardam revisão serão mantidos.`,confirmLabel:'Limpar concluídos',danger:true})))return;setPending(true);setError('');setQueueNotice('');try{const result=await call('editor/clear-finished-queue',{});await refresh();const removed=Number(result.removed||0);if(removed<eligible)setError(`O Studio informou que removeu ${removed} de ${eligible} lotes elegíveis. Atualize a fila e tente novamente.`);else setQueueNotice(`${removed} lote(s) concluído(s) removido(s) da lista. Os vídeos continuam salvos.`);}catch(e){setError((e as Error).message);}finally{setPending(false);}}
 async function sendAllToProduction(){
  if(!onPublishMany||!productionVideoCount)return;
  setPending(true);setError('');setQueueNotice('');
  try{
   const {batches,missing}=await availableProductionBatches(productionBatches);
   const availableCount=batches.reduce((total,batch)=>total+batch.paths.length,0);
   if(!availableCount){if(alreadyInMlabsCount)setQueueNotice(`${alreadyInMlabsCount} vídeo(s) já estão confirmados nos registros da mLabs. Nenhum arquivo foi reenviado.`);else if(mlabsReviewCount)setQueueNotice(`${mlabsReviewCount} vídeo(s) aguardam conferência na mLabs. Confirme o resultado antes de tentar enviá-los novamente.`);else setError('Nenhum MP4 renderizado está disponível para produção. Os registros do histórico foram preservados; confira os arquivos ausentes antes de renderizar novamente.');return;}
   const failed=finishedQueue.reduce((total,queue)=>total+(queue.results||[]).filter(job=>job.state==='Falhou').length,0);
   if(!(await confirm({title:`Mandar ${availableCount} vídeos para produção?`,message:`Serão preparados ${availableCount} MP4(s) existentes de ${batches.length} perfil(is) na tela Publicação mLabs. ${missing?`${missing} arquivo(s) removido(s) do computador ficarão de fora. `:''}${failed?`${failed} vídeo(s) com falha ficarão de fora. `:''}${mlabsReviewCount?`${mlabsReviewCount} vídeo(s) aguardam conferência na mLabs e ficarão de fora. `:''}Esta ação não publica nem agenda: você ainda revisa cada perfil e confirma o envio na produção.`,confirmLabel:'Mandar para produção'})))return;
   onPublishMany(batches);
   setQueueNotice(`${availableCount} MP4(s) existentes de ${batches.length} perfil(is) foram enviados à fila de preparação da produção.${missing?` ${missing} arquivo(s) ausente(s) ficaram de fora.`:''} Nada foi publicado ou agendado.`);
  }catch(e){setError(`Não consegui conferir os MP4s antes de abrir a produção: ${(e as Error).message}`);}
  finally{setPending(false);}
 }
 async function resumeAutomaticPipeline(queue:QueueEntry){
  if(!canRecoverAutoPipeline(queue)||pending)return;
  setPending(true);setError('');setQueueNotice('');
  try{
   const result=await call('editor/resume-auto-pipeline',{id:queue.id});
   const pipelineId=queue.auto_schedule?.id;
   if(pipelineId)setAutoPipelineStates(current=>({...current,[pipelineId]:{
    status:result.existing?'Na fila mLabs':'Na fila mLabs',message:String(result.message||''),
    batch_ids:Array.isArray(result.batch_ids)?result.batch_ids:[]
   }}));
   setQueueNotice(String(result.message||`O fluxo automático de ${queue.handle} foi retomado.`));
  }catch(e){setError(`${queue.handle}: ${(e as Error).message}`);}
  finally{setPending(false);}
 }
 async function resumeAllAutomaticPipelines(){
  if(!automaticRecoveryBatches.length||pending)return;
  setPending(true);setError('');setQueueNotice('');
  let resumed=0;let failed=0;const messages:string[]=[];
  for(const queue of automaticRecoveryBatches){
   try{
    const result=await call('editor/resume-auto-pipeline',{id:queue.id});
    const pipelineId=queue.auto_schedule?.id;
    if(pipelineId)setAutoPipelineStates(current=>({...current,[pipelineId]:{
     status:'Na fila mLabs',message:String(result.message||''),batch_ids:Array.isArray(result.batch_ids)?result.batch_ids:[]
    }}));
    resumed++;messages.push(String(result.message||`${queue.handle} retomado.`));
   }catch(e){failed++;messages.push(`${queue.handle}: ${(e as Error).message}`);}
  }
  setQueueNotice(`${resumed} fluxo(s) automático(s) retomado(s)${failed?`; ${failed} precisam de atenção`:''}. ${messages.join(' ')}`);
  setPending(false);
 }
 function chooseProfile(p:Profile){const key=profile.id||'new';drafts.current[key]={selected,focus,items,base,subfolder};const next=drafts.current[p.id||'new'];setBase(next?.base||p.folder||folder);setProfile({...fresh(),...p});setHeadlines(p.headlines[0]||'');setDirty(false);setTransferNotice('');setSubfolder(next?.subfolder||p.handle+'_editados');setSelected(next?.selected||[]);setFocus(next?.focus||'');setItems(next?.items||{});}
 const initializedProfileSelection=useRef(false);
 useEffect(()=>{if(initializedProfileSelection.current||!profiles.length)return;initializedProfileSelection.current=true;if(!profile.id){const first=profiles.find(item=>!item.archived)||profiles[0];if(first)chooseProfile(first)}},[profiles,profile.id]);
 async function chooseProfileFromCards(p:Profile){if(p.id===profile.id)return;if(dirty&&!(await confirm({title:'Trocar de perfil?',message:'As alteracoes nao salvas da identidade atual serao perdidas.',confirmLabel:'Trocar perfil'})))return;chooseProfile(p);}
 function change(p:Partial<Profile>){setProfile({...profile,...p});setDirty(true);}
 function changeItem(p:Partial<Item>){setItems(prev=>{const targets=selected.includes(focus)&&selected.length?selected:[focus];const next={...prev};targets.forEach(id=>{const src=sources.find(v=>v.id===id);const old=next[id]||{id,crop:{...cropDefault(cropFit),top:(src&&src.auto_crop_top)||0,bottom:(src&&src.auto_crop_bottom)||0,left:(src&&src.auto_crop_left)||0,right:(src&&src.auto_crop_right)||0},headline:''};next[id]={...old,...p};});return next;});}
 function toggle(sid:string){setSelected(old=>old.includes(sid)?old.filter(i=>i!==sid):[...old,sid]);setFocus(sid);}
 const itemList=()=>selected.map(id=>{const s=sources.find(v=>v.id===id);return items[id]||{id,crop:{...cropDefault(cropFit),top:(s&&s.auto_crop_top)||0,bottom:(s&&s.auto_crop_bottom)||0,left:(s&&s.auto_crop_left)||0,right:(s&&s.auto_crop_right)||0},headline:''};});
  async function pick(kind='videos'){const result=await call('choose-files',{kind:kind==='template'||kind==='background'?'avatar':kind});if(result.paths?.length){if(kind==='avatar'||kind==='template'||kind==='background'){await call('editor/'+kind,{profile:profile.id,path:result.paths[0]});setPreview('');setIdentityVersion(v=>v+1);}else await call('editor/import',{paths:result.paths});}}
  async function clearAsset(kind:'template'|'background'){if(!profile.id)return;await action(async()=>{await call('editor/clear-'+kind,{profile:profile.id});setIdentityVersion(value=>value+1);});}
 async function renderPreview(signal?:AbortSignal){if(!current)return;const offset=selected.slice(0,Math.max(0,selected.indexOf(focus))).filter(id=>!saved?.completed?.includes(id)).length;const profileDraft={...profile,headlines:headlineList};const r=await fetch('/api/editor/preview',{signal,method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile:profile.id,profile_draft:profileDraft,items:[config],offset})});if(!r.ok)throw Error((await r.json()).error);return await r.blob();}
 function monitorQueueItem(q:QueueEntry){
  const value=progressValue(q);
   const queueJobs=q.results?.length?q.results:q.jobs||[];
   const current=q.current||queueJobs.find(job=>job.state==='Renderizando');
   const failedJobs=queueJobs.filter(job=>job.state==='Falhou');
   const err=failedJobs[0]?.error||queueJobs.find(job=>job.error)?.error;
   const failureReport=failedJobs.map(job=>`${job.name}: ${job.error||'Falha sem diagnóstico.'}`).join('\n\n').slice(0,100000);
   const inMlabs=q.results?.filter(job=>job.mlabs_status)||[];
   const needsMlabsReview=q.results?.filter(job=>job.mlabs_review_status)||[];
  const progressAt=monitor.progressAt['render:'+q.id];
  const stale=monitor.online&&rowIsStale(q,monitorNow,progressAt);
  const seconds=typeof progressAt==='number'?Math.max(0,Math.floor((monitorNow-progressAt)/1000)):null;
  return <div className="monitor-lot" key={q.id}>
    <div className="monitor-lot-head"><strong>{q.handle} · {typeof q.completed==='number'&&q.count>0?q.completed+' de '+q.count:'total: '+q.count} {value!==null?'· '+Math.round(value)+'%':''}</strong><span className={'monitor-lot-status '+(q.status==='Concluído'?'done':q.failed||q.status.includes('falha')?'failed':'')}>{q.status}</span></div>
    {value!==null&&<div className="monitor-lot-progress" role="progressbar" aria-label={'Conclusão do lote '+q.handle} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value)}><div style={{width:value+'%'}}/></div>}
    <div className="monitor-lot-info"><span>{current?.name?'Vídeo atual: '+current.name:failedJobs[0]?.name?'Última falha: '+failedJobs[0].name:q.status==='Concluído'?'Lote concluído':['Concluído com falhas','Falhou','Cancelado'].includes(q.status)?'Lote encerrado':'Vídeo atual indisponível'}</span><span>{current&&'index' in current&&current.index?'· Vídeo '+current.index+' de '+q.count:''}</span><span>{q.updated_at?'· Atualizado '+new Date(q.updated_at).toLocaleTimeString('pt-BR'):'· Atualização indisponível'}</span></div>
    {stale&&<div className="monitor-lot-stale"><span>Sem atualização há {seconds!==null?seconds+' s':'tempo indisponível'}. O render pode continuar em andamento.</span><button type="button" onClick={monitor.refreshNow}>Atualizar</button></div>}
    {failedJobs.length>0&&<>
      <div className="monitor-lot-stale"><span>{failedJobs.length} vídeo(s) falharam. Primeiro: {failedJobs[0].name}</span><button type="button" onClick={()=>{void navigator.clipboard?.writeText(failureReport)}}>Copiar diagnósticos</button></div>
      <details className="monitor-lot-failure-details">
       <summary>Ver erro por vídeo ({failedJobs.length})</summary>
       <div className="monitor-lot-failure-list">{failedJobs.slice(0,20).map(job=><article key={job.id}><strong>{job.name}</strong><p>{job.error||'Falha sem diagnóstico.'}</p></article>)}{failedJobs.length>20&&<small>Mostrando os primeiros 20; “Copiar diagnósticos” inclui os demais.</small>}</div>
      </details>
    </>}
    {!failedJobs.length&&err&&<div className="monitor-lot-stale"><span>{err}</span><button type="button" onClick={()=>{void navigator.clipboard?.writeText(err)}}>Copiar erro</button></div>}
    {inMlabs.length>0&&<div className="queue-production-hint">{inMlabs.length} vídeo(s) deste lote já estão confirmados nos registros da mLabs ({[...new Set(inMlabs.map(job=>job.mlabs_status))].join(' · ')}). A cópia local pode ter sido removida após a confirmação; o Studio não vai duplicar esses envios.</div>}
    {needsMlabsReview.length>0&&<div className="monitor-lot-stale">{needsMlabsReview.length} vídeo(s) aguardam conferência do resultado na mLabs. Confirme-os antes de tentar enviar novamente.</div>}
    {canRecoverAutoPipeline(q)&&<div className="queue-production-hint">Este lote já terminou de renderizar. Retome aqui e ele continua pelo fluxo automático de agendamento da mLabs, com a distribuição salva.</div>}
    <div className="queue-job-actions">{renderRecoveryAvailable&&q.status==='Cancelado'&&!!q.results?.some(job=>job.state==='Cancelado')&&<button className="text-button" disabled={pending||busy} onClick={()=>void resumeInterruptedQueue(q)}><RotateCw size={14}/>Retomar {q.results.filter(job=>job.state==='Cancelado').length} vídeo(s)</button>}{renderRecoveryAvailable&&Number(q.failed||0)>0&&!['Na fila','Renderizando','Pausado'].includes(q.status)&&<button className="text-button" disabled={pending||busy} onClick={()=>void retryFailedQueue(q)}><RotateCw size={14}/>Tentar novamente {q.failed} falha(s)</button>}{canRecoverAutoPipeline(q)&&q.results?.some(job=>job.path&&job.state==='Concluído'&&!job.mlabs_status&&!job.mlabs_review_status)&&<button className="text-button" disabled={pending} onClick={()=>void resumeAutomaticPipeline(q)}><RotateCw size={14}/>Retomar fluxo mLabs →</button>}{!q.auto_schedule?.id&&!isReviewQueue(q)&&['Concluído','Concluído com falhas'].includes(q.status)&&q.results?.some(job=>job.path&&job.state==='Concluído'&&!job.mlabs_status&&!job.mlabs_review_status)&&<button className="text-button" disabled={pending} onClick={()=>void sendQueueToProduction(q)}>Levar à Publicação mLabs →</button>}{!['Na fila','Renderizando','Pausado'].includes(q.status)&&<button className="icon-button queue-delete" disabled={pending} title="Remover este lote da lista" aria-label={'Remover '+q.handle+' da fila'} onClick={()=>removeQueueItem(q)}><Trash2 size={16}/></button>}</div>
  </div>;
 }
 
 return <div className={'editor-studio editor-section-'+section}>
  {tab!=='template'&&<div className="editor-section-context"><div className="editor-section-account"><span className="editor-context-avatar">{(profile.name||profile.handle||'@').replace(/^@/,'').slice(0,1).toUpperCase()}</span><div><small>PERFIL DE DESTINO</small><strong>{profile.id?profile.handle:'Escolha uma conta em Contas'}</strong></div><span className="editor-context-network">{profile.platform==='facebook_page'?'Facebook Página':'Instagram'}</span></div><div className="editor-context-summary"><span>{selected.length} vídeo(s) selecionado(s)</span>{section==='video-edit'?<button type="button" className="button secondary" disabled={!profile.id} onClick={()=>goStep('template')}><UserRound size={14}/>Trocar conta</button>:<button type="button" className="button secondary" onClick={()=>goStep('videos')}>Voltar à edição</button>}</div></div>}
  {error&&<div className="notice" role="alert">{error}</div>}
{tab==='template'&&<section className="profile-manager editor-account-manager">
   <div className="profile-top accounts-page-heading">
    <div className="accounts-page-title"><span className="accounts-eyebrow">WALLACE STUDIO · CONTAS</span><h2>Contas e identidades</h2><p>Organize perfis, configure templates e confira a prévia antes de editar os vídeos.</p></div>
    <div className="accounts-heading-actions">{dirty&&<span className="accounts-unsaved"><AccountIconRefresh size={14}/>Alterações não salvas</span>}{canTransferToPrimary&&profile.id&&!profile.archived&&primaryTransferStatus&&!primaryTransferStatus.is_primary&&<div className={'accounts-transfer-status '+primaryTransferStatus.state} role="status"><span>{primaryTransferStatus.state==='checking'?'Conferindo a 65…':primaryTransferStatus.state==='ready'?'Conta ainda não está na 65':primaryTransferStatus.state==='exists'?`Já está na 65${primaryTransferStatus.target_handle?' · '+primaryTransferStatus.target_handle:''}`:'65 indisponível'}</span><button type="button" className="button secondary accounts-transfer-refresh" disabled={pending} onClick={()=>void checkPrimaryTransfer()} aria-label="Conferir novamente se a conta está na 65"><AccountIconRefresh size={13}/></button>{primaryTransferStatus.state==='ready'?<button type="button" className="button primary accounts-transfer-button" disabled={pending||dirty} onClick={()=>void sendProfileToPrimary()}><ArrowRight size={14}/>{pending?'Enviando…':primaryTransferStatus.browser_session_available?'Enviar perfil + login':'Enviar para 65'}</button>:primaryTransferStatus.state==='exists'&&primaryTransferStatus.browser_session_available&&!primaryTransferStatus.target_archived?<button type="button" className="button secondary accounts-transfer-button" disabled={pending||dirty} onClick={()=>void sendBrowserSessionToPrimary()}>{pending?'Copiando…':'Enviar login salvo'}</button>:primaryTransferStatus.state==='exists'&&!primaryTransferStatus.browser_session_available?<small>Sem sessão salva na 66</small>:primaryTransferStatus.state==='unavailable'?<button type="button" className="button secondary accounts-transfer-button" disabled={pending} onClick={()=>void checkPrimaryTransfer()}>Tentar novamente</button>:null}</div>}<button type="button" className="button secondary" disabled={pending} onClick={async()=>{if(dirty&&!(await confirm({title:'Abrir headlines em massa?',message:'As alterações não salvas desta identidade serão descartadas antes de abrir a central.',confirmLabel:'Abrir central'})))return;setDirty(false);setTab('headlines-bulk');}}>Headlines em massa</button><button type="button" className="button primary" disabled={pending} onClick={async()=>{if(dirty&&!(await confirm({title:'Descartar alterações?',message:'As mudanças não salvas desta identidade serão perdidas.',confirmLabel:'Descartar alterações'})))return;chooseProfile(fresh());setTab('template');}}><AccountIconPlus size={15}/>Nova conta</button></div>
   {transferNotice&&<div className="accounts-transfer-notice" role="status">{transferNotice}</div>}
   </div>
   <div className="accounts-stat-grid" aria-label="Resumo das contas">
    <article className="accounts-stat-card"><span><AccountIconUsers size={15}/>Perfis ativos</span><strong>{profiles.filter(p=>!p.archived).length}</strong><small>Instagram e Páginas do Facebook</small></article>
    <article className="accounts-stat-card"><span><AccountIconFilm size={15}/>Templates prontos</span><strong>{profiles.filter(p=>!p.archived&&p.identity_mode!=='raw_clippers'&&(p.reel_style||'standard')!=='original').length}</strong><small>Identidades visuais disponíveis</small></article>
    <article className="accounts-stat-card"><span><AccountIconCheck size={15}/>Reels exportados</span><strong>{profiles.reduce((total,p)=>total+(p.count||0),0).toLocaleString('pt-BR')}</strong><small>Somatório dos perfis cadastrados</small></article>
   </div>
   <div className="editor-profile-strip accounts-selected-profile" aria-live="polite">
    <span className="editor-profile-avatar">{(profile.name||profile.handle||'@').replace(/^@/,'').slice(0,1).toUpperCase()}</span>
    <div className="accounts-selected-copy"><small>CONTA SELECIONADA</small><strong>{profile.id?profile.name||profile.handle:'Nova conta'}</strong><span>{profile.id?profile.handle:'Preencha os dados abaixo para cadastrar um perfil.'}</span></div>
    {profile.id&&<span className="editor-context-network">{profile.platform==='facebook_page'?'Facebook Página':'Instagram'}</span>}
    <span className={'accounts-save-state '+(dirty?'pending':'')}>{dirty?'Alterações não salvas':profile.id?'Dados reais do Studio':'Cadastro em preparação'}</span>
   </div>
   <div className="accounts-library-heading">
    <div><h3>Perfis do Studio <span>{profiles.filter(p=>showArchived||!p.archived||p.id===profile.id).length}</span></h3><p>Selecione uma conta para ajustar sua identidade e o template de Reel.</p></div>
    <div className="profile-manager-tools">
     <label className="accounts-search"><AccountIconSearch size={15}/><input aria-label="Buscar conta" placeholder="Buscar por nome ou @" value={profileQuery} onChange={e=>setProfileQuery(e.target.value)}/>{profileQuery&&<button type="button" aria-label="Limpar busca" onClick={()=>setProfileQuery('')}><AccountIconX size={13}/></button>}</label>
     <label className="accounts-archived-toggle"><input type="checkbox" checked={showArchived} onChange={e=>setShowArchived(e.target.checked)}/>Incluir arquivadas</label>
    </div>
   </div>
   <div className="editor-profile-cards" aria-label="Perfis salvos">{profileCards.map(p=><button type="button" key={p.id} className={'editor-profile-card '+(p.id===profile.id?'selected ':'')+(p.archived?'archived':'')} aria-pressed={p.id===profile.id} onClick={()=>void chooseProfileFromCards(p)}><span className="editor-profile-avatar">{(p.name||p.handle||'@').replace(/^@/,'').slice(0,1).toUpperCase()}{p.id===profile.id&&<i><AccountIconCheck size={10}/></i>}</span><span className="editor-profile-card-copy"><strong>{p.name||p.handle}</strong><small>{p.platform==='facebook_page'?'Facebook Página':'Instagram'} · {p.handle}{p.archived?' · Arquivada':''}</small></span><span className="editor-profile-card-count">{p.count||0}<small>Reels</small></span></button>)}{!profileCards.length&&<div className="editor-profile-cards-empty">Nenhuma conta encontrada. Crie uma nova ou ajuste a busca.</div>}</div>
   <details className="profile-options"><summary>Ações da conta selecionada</summary><div className="panel-actions"><button className="button secondary" disabled={pending||!profile.id} onClick={()=>setTab('template')}>Configurar template</button><button className="button secondary" disabled={pending||!profile.id||dirty} onClick={()=>action(async()=>{const r=await call('editor/duplicate-profile',{profile:profile.id});chooseProfile(r.profile);setTab('template');})}>Duplicar conta</button><button className="button secondary" disabled={pending||sameProfileExport||!profile.id||dirty} onClick={()=>action(async()=>{const r=await call('editor/'+(profile.archived?'restore-profile':'archive-profile'),{profile:profile.id});setProfiles(current=>current.map(item=>item.id===r.profile.id?{...item,...r.profile,count:item.count,completed:item.completed}:item));chooseProfile(r.profile);if(r.profile.archived)setShowArchived(true);})}>{profile.archived?'Restaurar conta':'Arquivar conta'}</button><button className="button secondary profile-delete" disabled={pending||sameProfileExport||!profile.id} onClick={async()=>{if(await confirm({title:'Excluir cadastro '+profile.handle+'?',message:'O cadastro e o contador de exportações serão excluídos. Os vídeos no computador serão preservados.',confirmLabel:'Excluir cadastro',danger:true}))void action(async()=>{await call('editor/delete-profile',{profile:profile.id});chooseProfile(fresh());});}}><AccountIconTrash size={15}/>Excluir conta</button></div>{dirty&&<small>Salve as alterações antes de duplicar ou arquivar.</small>}</details>
  </section>}
  {tab==='headlines-bulk'&&<HeadlinesBulk profiles={profiles} onBack={()=>setTab('template')} onApplied={refreshAfterHeadlineBulk}/>}
  {tab==='template'&&profile.identity_mode!=='raw_clippers'&&<EditorTemplateSettings profile={profile} headlines={headlines} dirty={dirty} disabled={pending||sameProfileExport} preview={identityPreview} previewBusy={identityPreviewBusy} previewError={identityPreviewError} onChange={change} onHeadlinesChange={value=>{setHeadlines(value);setDirty(true)}} onSave={()=>void saveTemplate()} onPickAsset={kind=>void action(()=>pick(kind))} onClearAsset={kind=>void clearAsset(kind)} onVideos={()=>goStep('videos')}/>}
  {tab==='template'&&profile.identity_mode==='raw_clippers'&&<EditorRawAccount
    profile={profile}
    disabled={pending||sameProfileExport}
    dirty={dirty}
    onChange={change}
    onTemplate={()=>change({identity_mode:'template'})}
    onSave={()=>void action(async()=>{
     const r=await call('editor/profile',{...profile,platform:'instagram',identity_mode:'raw_clippers',
      phrase_enabled:false,headlines:[],verified:false,watermark:false,footer_subtitle_enabled:false,video_tint_strength:0});
     chooseProfile(r.profile);
     setHeadlines('');
    })}
    onVideos={()=>goStep('videos')}
    onConnect={()=>document.getElementById('mlq-'+profile.id)?.scrollIntoView({behavior:'smooth',block:'center'})}
   />}
  {tab==='template'&&<MlabsQuickConnect profile={profile} dirty={dirty} active={active}/>}
  {tab==='videos'&&<><section className="white-panel"><div className="panel-actions"><div><h2>Vídeos deste trabalho <span className="count-pill">{sources.length}</span></h2><p>Escolha arquivos locais ou traga o último lote baixado. Os originais ficam intactos.</p></div><div className="editor-actions"><button className="button secondary" disabled={disabled} onClick={()=>action(async()=>{await call('editor/downloads',{});})}><Download size={17}/>Trazer downloads</button><button className="button primary" disabled={disabled} onClick={()=>action(()=>pick())}><Plus size={17}/>Escolher vídeos</button></div></div>
   {!!sources.length&&<div className="editor-bulk-toolbar"><label className="field-label">Filtrar vídeos deste trabalho<input type="search" value={sourceQuery} onChange={e=>setSourceQuery(e.target.value)} placeholder="Digite parte do nome do arquivo" aria-label="Filtrar vídeos do editor"/></label><div className="editor-bulk-actions"><label className="editor-select-visible"><input type="checkbox" checked={visibleIds.length>0&&visibleIds.every(id=>selected.includes(id))} disabled={!visibleIds.length} onChange={e=>e.target.checked?addVisible(visibleIds.length):removeVisible()}/>Selecionar exibidos ({visibleIds.length})</label><button className="button secondary" disabled={!visibleIds.length} onClick={()=>selectFirstVisible(5)}>Primeiros 5</button><button className="button secondary" disabled={!visibleIds.length} onClick={()=>selectFirstVisible(10)}>Primeiros 10</button><button className="text-button" disabled={!selected.length} onClick={()=>setSelected([])}>Limpar seleção</button><span className="count-pill">{selected.length} selecionado(s)</span></div><small>A seleção fica guardada separadamente ao trocar de perfil. O filtro ajuda a escolher só os vídeos deste nicho.</small></div>}
   {!sources.length?<div className="empty"><div><FilmIcon/></div><h3>Seu próximo lote começa aqui.</h3><p>Adicione os vídeos e selecione os que deseja exportar.</p></div>:!visibleSources.length?<div className="empty"><p>Nenhum vídeo corresponde ao filtro. Tente outro nome.</p></div>:<div className="editor-source-list">{visibleSources.map(s=><div key={s.id} className={'editor-source '+(focus===s.id?'focused':'')}><input type="checkbox" checked={selected.includes(s.id)} aria-label={'Selecionar '+s.name} onChange={()=>toggle(s.id)}/><button onClick={()=>setFocus(s.id)}><strong>{s.name}</strong><small>{s.width} × {s.height} · {s.duration.toFixed(1)} s</small></button><button className="icon-button" disabled={disabled} aria-label={'Retirar '+s.name+' do editor'} onClick={()=>action(async()=>{await call('editor/remove',{id:s.id});setSelected(selected.filter(id=>id!==s.id));if(focus===s.id)setFocus('');})}><Trash2 size={16}/></button></div>)}</div>}</section>
   <div className="editor-next-row"><span>{selected.length?`${selected.length} vídeo(s) prontos para conferir.`:'Selecione ao menos um vídeo para continuar.'}{dirty?' Salve primeiro as alterações do template em Contas.':''}</span><button type="button" className="button primary" disabled={!selected.length||!profile.id||dirty||pending} onClick={()=>goStep('export')}>Continuar para renderização <ArrowRight size={16}/></button></div>
   {current&&<div className="editor-workbench"><section className="white-panel"><h2>Recorte e enquadramento</h2><video ref={scenePlayer} key={focus} className="editor-original" controls preload="metadata" src={'/api/editor/video/'+focus+'#t='+(current.start||0)+','+((current.start||0)+current.duration)}/><p>{[config.crop.top,config.crop.bottom,config.crop.left,config.crop.right].some(value=>value>=1)?'Recorte aplicado sem zoom. Confira se a legenda fixa e a ação da cena continuam inteiras no quadro.':'Prévia do original. A análise preserva textos fixos detectados; confira o quadro antes de exportar.'}</p><AutoTools id={focus} start={current.start} busy={disabled} autoDetect={!items[focus]&&![current.auto_crop_top,current.auto_crop_bottom,current.auto_crop_left,current.auto_crop_right].some(value=>Number(value)>=1)} onCrop={crop=>changeItem({crop:{...config.crop,...crop}})} onAutoCrop={crop=>setItems(prev=>{const old=prev[focus]||{id:focus,crop:{...cropDefault(cropFit),top:current.auto_crop_top||0,bottom:current.auto_crop_bottom||0,left:current.auto_crop_left||0,right:current.auto_crop_right||0},headline:''};return {...prev,[focus]:{...old,crop:{...old.crop,...crop}}};})} onClips={ids=>{const next={...items};ids.forEach(id=>next[id]={id,crop:{...config.crop},headline:''});setItems(next);setSelected(old=>[...new Set([...old.filter(id=>id!==focus),...ids])]);void refresh();}}/><SmartFraming profileId={profile.id||'new'} profile={profile} headlines={headlineList} sources={sources} selected={selected.length?selected:[focus]} items={items} gap={smartGap} setGap={setSmartTemplateGap} disabled={disabled}
      onApply={(sid,crop)=>setItems(prev=>{const src=sources.find(s=>s.id===sid);const old=prev[sid]||{id:sid,headline:'',crop:{...cropDefault(cropFit),top:src?.auto_crop_top||0,bottom:src?.auto_crop_bottom||0,left:src?.auto_crop_left||0,right:src?.auto_crop_right||0}};return {...prev,[sid]:{...old,crop:{...crop}}}})}/><label className="field-label">Ajuste no quadro<select value={config.crop.fit} onChange={e=>changeItem({crop:{...config.crop,fit:e.target.value}})}><option value="contain">Mostrar tudo, com espaço livre se necessário</option><option value="cover">Preencher o quadro, recortando sobras</option></select></label><div className="editor-sliders">{(['top','bottom','left','right'] as const).map(k=><label key={k}>{({top:'Cortar em cima',bottom:'Cortar embaixo',left:'Cortar à esquerda',right:'Cortar à direita'})[k]}<span>{config.crop[k]}%</span><input type="range" min="0" max="45" step="1" value={config.crop[k]} onChange={e=>changeItem({crop:{...config.crop,[k]:Number(e.target.value)}})}/></label>)}{config.crop.fit==='cover'&&(['x','y'] as const).map(k=><label key={k}>Posição {k==='x'?'horizontal':'vertical'}<span>{config.crop[k]}%</span><input type="range" min="0" max="100" value={config.crop[k]} onChange={e=>changeItem({crop:{...config.crop,[k]:Number(e.target.value)}})}/></label>)}</div><SceneContext key={focus} player={scenePlayer} headlineLengthLimit={profile.headline_length_limit??60} apply={headline=>changeItem({headline})}/><label className="field-label">Headline só deste vídeo (opcional)<input value={config.headline} maxLength={280} onChange={e=>changeItem({headline:e.target.value})} placeholder="Vazio = headline fixa do perfil"/></label><div className="video-tint-control"><label>Tom azul suave <span>{profile.video_tint_strength??6}%</span><input aria-label="Intensidade do tom azul no vídeo" type="range" min="0" max="15" step="1" value={profile.video_tint_strength??6} onChange={e=>change({video_tint_strength:Number(e.target.value)})}/></label><small>Aplica o tom somente à imagem do vídeo. A intensidade salva na identidade também é usada no fluxo automático. Use 0% para desativar.</small></div><div className="panel-actions"><button className="text-button" onClick={()=>changeItem({crop:{...cropDefault(cropFit),top:(current&&current.auto_crop_top)||0,bottom:(current&&current.auto_crop_bottom)||0,left:(current&&current.auto_crop_left)||0,right:(current&&current.auto_crop_right)||0}})}>Restaurar recorte</button><button className="button secondary" disabled={!selected.length} onClick={()=>setItems(old=>{const next={...old};selected.forEach(id=>next[id]={...(old[id]||{id,headline:''}),crop:{...config.crop}});return next;})}>Aplicar recorte aos selecionados</button></div></section>
    <section className="white-panel editor-preview"><div className="batch-review"><button className="button secondary" aria-label="Vídeo anterior" disabled={selected.length<2||disabled} onClick={()=>navigateBatch(-1)}>←</button><span>{Math.max(0,selected.indexOf(focus)+1)} de {selected.length} · use ← →</span><button className="button secondary" aria-label="Próximo vídeo" disabled={selected.length<2||disabled} onClick={()=>navigateBatch(1)}>→</button></div><div className="panel-actions"><h2>No seu template</h2><span className="count-pill">9:16</span></div>{preview?<img src={preview} alt="Prévia renderizada do vídeo com identidade, headline e recorte"/>:<div className="editor-preview-empty"><Play size={35}/><strong>Confira antes de exportar</strong><span>Escolha uma identidade salva. A prévia aparece automaticamente.</span></div>}<p role="status">{dirty?'Prévia com os ajustes atuais · salve a identidade para mantê-los no perfil.':previewBusy?'Atualizando prévia…':previewError||'Prévia automática'}</p><p>A prévia respeita o estilo escolhido para o perfil. Salve a identidade para reutilizar os ajustes em todos os vídeos do lote.</p><button className="text-button" onClick={()=>goStep('export')}>Continuar para exportação →</button></section></div>}
  </>}
  {tab==='export'&&<><section className="white-panel"><div className="panel-icon"><Download size={24}/></div><h2>{selected.length} vídeo(s) prontos para o lote.</h2><p>{profile.id?`Destino: ${profile.handle}. O estilo salvo deste perfil será aplicado aos vídeos do lote.`:'Escolha e salve a identidade de um perfil primeiro.'}</p><label className="field-label">Pasta principal<div className="folder-field"><input value={base} onChange={e=>setBase(e.target.value)}/><button className="button secondary" disabled={disabled} onClick={()=>action(async()=>{const r=await call('choose-folder',{});if(r.folder)setBase(r.folder);})}><FolderOpen size={17}/></button></div></label><label className="field-label">Subpasta do lote<input value={subfolder} maxLength={100} onChange={e=>setSubfolder(e.target.value)} placeholder="@perfil_editados"/></label><div className="panel-actions"><button className="text-button" onClick={()=>goStep('videos')}>Voltar à seleção</button><button className="button primary" disabled={disabled||!profile.id||profile.archived||dirty||!selected.length||!base.trim()} onClick={()=>action(async()=>{await call('editor/export',{profile:profile.id,items:itemList(),base,name:subfolder});})}><Clapperboard size={18}/>Adicionar lote à fila de exportação</button></div><p>MP4 · H.264 · 1080 × 1920 · áudio original. Os arquivos editados recebem nomes novos.</p>{exportBusy&&<p role="status">Renderização em segundo plano: {slotLabel} vagas usadas. Os próximos lotes começam automaticamente.</p>}</section><section className="white-panel"><div className="panel-actions"><h2>Fila de exportação</h2><div className="queue-summary"><span>{runningCount} renderizando · {queuedCount} aguardando · {slotLabel} vagas</span>{automaticRecoveryVideoCount>0&&<button type="button" className="button primary queue-production-all" disabled={pending} onClick={()=>void resumeAllAutomaticPipelines()}><RotateCw size={15}/>Retomar fluxo automático mLabs · {automaticRecoveryVideoCount}</button>}{productionVideoCount>0&&onPublishMany&&<button type="button" className="button primary queue-production-all" onClick={()=>void sendAllToProduction()}><Send size={15}/>Mandar todos para produção · {productionVideoCount}</button>}{clearableFinishedQueue.length>0&&<button className="text-button queue-clear" disabled={pending} onClick={clearFinishedQueue}>Limpar concluídos</button>}</div></div>{automaticRecoveryVideoCount>0&&<p className="queue-production-hint">{automaticRecoveryVideoCount} Reel(s) terminaram de renderizar, mas o fluxo automático parou antes da fila mLabs. Retomar continua a distribuição automática salva; lotes já existentes não serão duplicados.</p>}{productionVideoCount>0&&<p className="queue-production-hint">{productionVideoCount} vídeo(s) renderizado(s) com sucesso em {productionBatches.length} perfil(is) e ainda não encaminhado(s) para a mLabs. Arquivos ausentes ficam de fora. Este botão só prepara os vídeos na tela mLabs; não agenda nem publica.</p>}{alreadyInMlabsCount>0&&<p className="queue-clear-notice" role="status">{alreadyInMlabsCount} vídeo(s) já estão confirmados nos registros da mLabs. O Studio reconhece os registros e não os reenviará; cópias locais podem ser removidas depois da confirmação.</p>}{mlabsReviewCount>0&&<p className="monitor-lot-stale" role="status">{mlabsReviewCount} vídeo(s) aguardam conferência na mLabs e foram separados da fila para evitar envio duplicado.</p>}{queueNotice&&<div className="queue-clear-notice" role="status">{queueNotice}</div>}{automaticPipelinePendingCount>0&&<p className="queue-production-hint" role="status">{automaticPipelinePendingCount} Reel(s) concluído(s) pertencem a fluxos automáticos ainda ativos na fila mLabs.</p>}{displayQueue.length===0?<p>Nenhum lote na fila.</p>:<><div className="monitor-queue-section"><h3>Em andamento e recentes</h3>{activeQueues.length?activeQueues.map(monitorQueueItem):<p className="monitor-queue-empty">Nenhum lote em andamento.</p>}</div>{historyQueues.length>0&&<details className="monitor-queue-history"><summary>Histórico · {historyQueues.length} lote(s)</summary>{historyQueues.map(monitorQueueItem)}</details>}</>}</section><section className="white-panel"><div className="panel-actions"><h2>Exportações {jobsProfile?`de ${profiles.find(p=>p.id===jobsProfile)?.handle||'outro perfil'}`:'deste lote'}</h2><button className="button secondary" disabled={disabled||!jobs.some(j=>j.state==='Concluído')} onClick={()=>action(async()=>{await call('editor/open-folder',{});})}><FolderOpen size={17}/>Abrir pasta</button>{exportBusy&&<button className="button secondary" onClick={()=>action(async()=>{await call('editor/cancel-export',{});})}>Cancelar os lotes ativos</button>}</div>{!jobs.length?<p>Nenhuma renderização iniciada.</p>:jobs.map((j,i)=><div className="editor-export-job" key={j.id+i}><strong>{j.name}</strong><span>{j.state}</span><p>{j.headline}</p>{(j.error||j.path)&&<small>{j.error||j.path}</small>}</div>)}</section></>}
 </div>;
}
function FilmIcon(){return <Clapperboard size={30}/>;}
