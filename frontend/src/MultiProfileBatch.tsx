import {useEffect,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {CalendarDays,ChevronDown,ClipboardPaste,Clock3,Copy,Download,Film,LoaderCircle,Plus,Power,RefreshCw,Search,Sparkles,X,Zap} from 'lucide-react';
import {createMultiBatch,getMultiBatch,getMultiBatchHistory,saveMultiBatchHeadlines,startMultiBatch,type MultiBatchPlan as Plan,type MultiBatchSummary,type MultiBatchSearchFilters} from './api/client';
import {createHeadlineDrafts,createUniqueHeadline,type HeadlineDraftVideo} from './headlineDrafts';
import {keywordForKwai} from './kwaiKeywords';
import './multi-batch-filters.css';
import {isProductionActive,readProductionOverrides,saveProductionOverride} from './productionProfiles';
import {getMlabsAccessIssue,type MlabsAccessMap} from './api/mlabsAccess';
import BatchEditOptions,{DEFAULT_BATCH_EDIT_OPTIONS,type BatchEditOptionsValue} from './BatchEditOptions';

type Profile={id:string;name:string;handle:string;archived?:boolean;production_active?:boolean;avatar?:string|null;bio?:string|null;niche?:string|null;caption?:string|null;search_keyword?:string|null};
type SetupRow={profile:string;profileSearch:string;query:string};

const emptyRow=():SetupRow=>({profile:'',profileSearch:'',query:''});
// Sugestão editável; a palavra-chave nunca inicia uma busca sozinha.
const suggestQuery=(profile:Profile)=>keywordForKwai(profile);
const compact=(value:number|null|undefined)=>value==null?'views indisponíveis':Intl.NumberFormat('pt-BR',{notation:'compact',maximumFractionDigits:1}).format(value)+' views';
const dateLabel=(value:string)=>{const [year,month,day]=value.split('-');return day+'/'+month;};
const normalizeProfileKey=(value:string)=>value.trim().replace(/^@/,'').replace(/\/+$/,'').toLocaleLowerCase();

function ProfileAvatar({profile}:{profile:Profile}){
 const [failed,setFailed]=useState(false);
 const raw=String(profile.avatar||'').trim();
 const src=/^(data:image\/|blob:|https?:\/\/|\/)/i.test(raw)?raw:'';
 return <span className="multi-batch-avatar">{src&&!failed?<img src={src} alt={'Logo de '+(profile.name||profile.handle)} loading="lazy" onError={()=>setFailed(true)}/>:((profile.name||profile.handle||'@').replace(/^@/,'').slice(0,1).toUpperCase())}</span>;
}

function splitProfilePasteLine(line:string){
 const delimiter=line.includes('\t')?'\t':line.includes(';')?';':',';
 const fields:string[]=[];let value='';let quoted=false;
 for(let index=0;index<line.length;index++){
  const character=line[index];
  if(character==='"'){
   if(quoted&&line[index+1]==='"'){value+='"';index++}else quoted=!quoted;
  }else if(character===delimiter&&!quoted){fields.push(value.trim());value=''}
  else value+=character;
 }
 fields.push(value.trim());
 return {fields,delimiter};
}

export default function MultiProfileBatch({open,onClose,profiles,initialProfiles=[],requestedDay}:{open:boolean;onClose:()=>void;profiles:Profile[];initialProfiles?:string[];prefillQueries?:boolean;requestedDay?:string}){
 const [profileMetadata,setProfileMetadata]=useState<Record<string,Partial<Profile>>>({});
 const activeProfiles=useMemo(()=>profiles.filter(profile=>!profile.archived).map(profile=>({...profile,...profileMetadata[profile.id]})),[profiles,profileMetadata]);
 const [profileFilter,setProfileFilter]=useState('');
 const [productionOverrides,setProductionOverrides]=useState<Record<string,boolean>>(readProductionOverrides);
 const [accessStatus,setAccessStatus]=useState<MlabsAccessMap>({});
 const [accessCheck,setAccessCheck]=useState<'loading'|'ready'|'error'>('loading');
 const [showInactiveProfiles,setShowInactiveProfiles]=useState(false);
 const [savingProductionProfile,setSavingProductionProfile]=useState<string|null>(null);
 const blockedAccessProfiles=useMemo(()=>activeProfiles.filter(profile=>isProductionActive(profile,productionOverrides)&&getMlabsAccessIssue(profile,accessStatus).blocked),[activeProfiles,accessStatus,productionOverrides]);
 const inactiveProductionCount=useMemo(()=>activeProfiles.filter(profile=>!isProductionActive(profile,productionOverrides)).length,[activeProfiles,productionOverrides]);
 const productionProfiles=useMemo(()=>activeProfiles.filter(profile=>isProductionActive(profile,productionOverrides)&&!getMlabsAccessIssue(profile,accessStatus).blocked),[activeProfiles,productionOverrides,accessStatus]);
 const visibleProfiles=useMemo(()=>activeProfiles.filter(profile=>!getMlabsAccessIssue(profile,accessStatus).blocked&&(showInactiveProfiles||isProductionActive(profile,productionOverrides))&&(profile.handle+' '+profile.name).toLocaleLowerCase().includes(profileFilter.trim().toLocaleLowerCase())),[activeProfiles,profileFilter,productionOverrides,showInactiveProfiles,accessStatus]);
 const [rows,setRows]=useState<SetupRow[]>([emptyRow()]);
 const [pasteOpen,setPasteOpen]=useState(false);
 const [pasteText,setPasteText]=useState('');
 const [pasteFeedback,setPasteFeedback]=useState('');
 const [keywordFeedback,setKeywordFeedback]=useState('');
 const [setupStep,setSetupStep]=useState<1|2>(1);
 const [days,setDays]=useState(2);
 const [cadence,setCadence]=useState<'standard'|'daynight'>('standard');
 const [maxSizeMb,setMaxSizeMb]=useState(300);
 // Kwai filters are executed on actual collected metadata BEFORE preparing jobs.
 const [maxDuration,setMaxDuration]=useState('all');
 const [customSeconds,setCustomSeconds]=useState('120');
 const [minViews,setMinViews]=useState('');
 const [ageDays,setAgeDays]=useState<0|1|7|30>(0);
 const [resultsLimit,setResultsLimit]=useState<20|50|100>(50);
 const [searchSort,setSearchSort]=useState<'views'|'published'|'likes'>('views');
 const [planId,setPlanId]=useState(()=>{try{return localStorage.getItem('wallace-multi-batch-id')||''}catch{return ''}});
 const [plan,setPlan]=useState<Plan|null>(null);
 const [history,setHistory]=useState<MultiBatchSummary[]>([]);
 const [included,setIncluded]=useState<Set<string>>(new Set());
 const initializedPlan=useRef('');
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [headlinePanelOpen,setHeadlinePanelOpen]=useState(false);
 const [headlinesEnabled,setHeadlinesEnabled]=useState(false);
 const [headlineDrafts,setHeadlineDrafts]=useState<Record<string,string>>({});
 const [headlineLength,setHeadlineLength]=useState(60);
 const [headlineLengthPreset,setHeadlineLengthPreset]=useState('60');
 const [headlineInformal,setHeadlineInformal]=useState(true);
 const [headlineVariant,setHeadlineVariant]=useState(0);
 const [headlineBusy,setHeadlineBusy]=useState(false);
 const [headlineFeedback,setHeadlineFeedback]=useState('');
 const [expandedHeadlineProfile,setExpandedHeadlineProfile]=useState('');
 const [editOptions,setEditOptions]=useState<BatchEditOptionsValue>(DEFAULT_BATCH_EDIT_OPTIONS);
 const initializedHeadlinePlan=useRef('');

 const headlineVideos:HeadlineDraftVideo[]=plan?.rows.filter(row=>row.status==='Pronto').flatMap(row=>row.candidates.map(candidate=>({id:row.profile+'::'+candidate.id,profileId:row.profile,sourceId:candidate.id,headline_override:candidate.headline_override,title:candidate.title||'',author:candidate.author||'',series:row.query})))||[];
 const headlineVideoKey=headlineVideos.map(video=>video.id).join('|');

 async function refreshAccessStatus(){
  try{
   const response=await fetch('/api/mlabs/state',{credentials:'same-origin',cache:'no-store'});
   const value=response.ok?await response.json() as {access_status?:MlabsAccessMap}:null;
   if(!value||!response.ok)throw Error();
   const next=value.access_status||{};
   setAccessStatus(next);setAccessCheck('ready');
   return next;
  }catch{
   setAccessCheck('error');
   throw Error('Não foi possível conferir os acessos mLabs. Nenhuma preparação foi iniciada.');
  }
 }

 useEffect(()=>{
  if(!open)return;
  let alive=true;setAccessCheck('loading');
  fetch('/api/mlabs/state',{credentials:'same-origin',cache:'no-store'}).then(async response=>{
   const value=response.ok?await response.json() as {access_status?:MlabsAccessMap}:null;
   if(!value||!response.ok)throw Error('Não foi possível conferir os acessos mLabs.');
   if(alive){setAccessStatus(value.access_status||{});setAccessCheck('ready')}
  }).catch(()=>{if(alive)setAccessCheck('error')});
  return()=>{alive=false};
 },[open]);

 useEffect(()=>{
  if(!open)return;
  let alive=true;
  const loadProfileContext=async()=>{
   try{
    const [catalogResponse,captionsResponse]=await Promise.all([
     fetch('/api/editor/catalog',{credentials:'same-origin',cache:'no-store'}),
     fetch('/api/mlabs/captions-bulk',{credentials:'same-origin',cache:'no-store'}),
    ]);
    const catalog=catalogResponse.ok?await catalogResponse.json() as {profiles?:Profile[]}:{};
    const captions=captionsResponse.ok?await captionsResponse.json() as {profiles?:Array<{id:string;handle?:string;caption?:string}>}:{};
    if(!alive)return;
    const byHandle=new Map((captions.profiles||[]).map(item=>[normalizeProfileKey(item.handle||''),item]));
    const next:Record<string,Partial<Profile>>={};
    for(const item of catalog.profiles||[]){
     const savedCaption=captions.profiles?.find(candidate=>candidate.id===item.id)||byHandle.get(normalizeProfileKey(item.handle));
     next[item.id]={avatar:item.avatar,bio:item.bio,niche:item.niche,caption:savedCaption?.caption};
    }
    setProfileMetadata(next);
    setRows(current=>current.map(row=>{
     const original=profiles.find(profile=>profile.id===row.profile);
     if(!original||row.query!==suggestQuery(original))return row;
     const enriched={...original,...next[row.profile]};
     return {...row,query:suggestQuery(enriched)};
    }));
   }catch{/* Suggestions still work from saved topic rules and account names. */}
  };
  void loadProfileContext();
  return()=>{alive=false};
 // Parent profile lists can be recreated during polling; load this read-only metadata once per opening.
 // eslint-disable-next-line react-hooks/exhaustive-deps
 },[open]);

 useEffect(()=>{
  if(!open||accessCheck!=='ready')return;
  const unavailable=rows.filter(row=>{
   if(!row.profile)return false;
   const profile=activeProfiles.find(item=>item.id===row.profile);
   return !profile||!isProductionActive(profile,productionOverrides)||getMlabsAccessIssue(profile,accessStatus).blocked;
  });
  if(!unavailable.length)return;
  const ids=new Set(unavailable.map(row=>row.profile));
  const labels=unavailable.map(row=>activeProfiles.find(profile=>profile.id===row.profile)?.handle||row.profile);
  setRows(current=>{const next=current.filter(row=>!ids.has(row.profile));return next.length?next:[emptyRow()]});
  setError(`${labels.length} perfil(is) sem acesso mLabs válido ou desativado(s) foi(ram) retirado(s) desta seleção: ${labels.slice(0,4).join(', ')}${labels.length>4?'…':''}. Nada foi iniciado.`);
 },[open,accessCheck,rows,activeProfiles,productionOverrides,accessStatus]);

 useEffect(()=>{
  if(!open||!initialProfiles.length)return;
  const selected=initialProfiles.map(id=>productionProfiles.find(profile=>profile.id===id)).filter((profile):profile is Profile=>!!profile);
  setRows(selected.length?selected.map(profile=>({profile:profile.id,profileSearch:profile.handle,query:suggestQuery(profile)})):[emptyRow()]);
  setSetupStep(1);
  setPlanId('');setPlan(null);setIncluded(new Set());initializedPlan.current='';setError('');
  try{localStorage.removeItem('wallace-multi-batch-id')}catch{}
 // Only start a fresh draft when the modal is opened from the Overview action.
 // eslint-disable-next-line react-hooks/exhaustive-deps
 },[open]);

 useEffect(()=>{if(!open)return;let alive=true;getMultiBatchHistory().then(value=>{if(alive)setHistory(Array.isArray(value.plans)?value.plans:[])}).catch(()=>{});return()=>{alive=false}},[open,planId]);

 useEffect(()=>{if(!open||!planId)return;let alive=true;let timer:ReturnType<typeof setInterval>|undefined;
  const load=async()=>{try{const next=await getMultiBatch(planId);if(!alive)return;setPlan(next);setError('');if(['Pronto','Pronto com falhas','Falhou'].includes(next.status)&&!next.config.started&&initializedPlan.current!==next.id){initializedPlan.current=next.id;setIncluded(new Set(next.rows.filter(row=>row.status==='Pronto').map(row=>row.profile)))} }catch(e){if(alive)setError((e as Error).message)}};
  void load();timer=setInterval(()=>void load(),1800);return()=>{alive=false;if(timer)clearInterval(timer)};
 },[open,planId]);

 useEffect(()=>{
  if(!plan||initializedHeadlinePlan.current===plan.id)return;
  initializedHeadlinePlan.current=plan.id;
  setHeadlinesEnabled(!!plan.config.headlines_enabled);
  setHeadlinePanelOpen(!!plan.config.headlines_enabled);
  setHeadlineDrafts({});setHeadlineLength(60);setHeadlineLengthPreset('60');setHeadlineInformal(true);setHeadlineVariant(0);setHeadlineFeedback('');setExpandedHeadlineProfile('');
 },[plan?.id]);

 useEffect(()=>{
  if(!plan||!headlineVideos.length)return;
  const generated=createHeadlineDrafts(headlineVideos,'',headlineLength,headlineVariant,headlineInformal);
  const sourceById=new Map(headlineVideos.map(video=>[video.id,video] as const));
  setHeadlineDrafts(current=>{
   const next={...current};
   generated.forEach(item=>{if(!Object.prototype.hasOwnProperty.call(next,item.id)){const saved=sourceById.get(item.id)?.headline_override;next[item.id]=saved||item.text}});
   return next;
  });
 },[plan?.id,headlineVideoKey]);

 function updateRow(index:number,change:Partial<SetupRow>){setKeywordFeedback('');setRows(current=>current.map((row,i)=>i===index?{...row,...change}:row))}
 async function changeProductionStatus(profile:Profile,active:boolean){
  setSavingProductionProfile(profile.id);setError('');
  try{
   const next=saveProductionOverride(profile.id,active);
   setProductionOverrides(next);
   if(!active)setRows(current=>{const next=current.filter(row=>row.profile!==profile.id);return next.length?next:[emptyRow()]});
  }catch{setError('Não consegui salvar a lista de produção neste navegador. Confira o armazenamento local e tente novamente.')}finally{setSavingProductionProfile(null)}
 }
 function importPastedProfiles(){
  const lines=pasteText.split(/\r?\n/).map(line=>line.trim()).filter(Boolean);
  if(!lines.length){setPasteFeedback('Cole uma linha por perfil para importar.');return}
  const next=rows.filter(row=>row.profile);const unknown:string[]=[];const blocked:string[]=[];
  let imported=0,missingQuery=0,tooLong=0,ignoredCounts=0;
  for(const line of lines){
   const {fields,delimiter}=splitProfilePasteLine(line);const rawProfile=fields[0]||'';
   if(/^(perfil|handle|conta|usu[aá]rio|@perfil)$/i.test(rawProfile.replace(/^@/,'')))continue;
   const key=normalizeProfileKey(rawProfile);
   const matches=(item:Profile)=>normalizeProfileKey(item.handle)===key||item.name.trim().toLocaleLowerCase()===rawProfile.replace(/^@/,'').trim().toLocaleLowerCase();
   const profile=productionProfiles.find(matches);
   if(!profile){
    const known=activeProfiles.find(matches);
    if(known&&getMlabsAccessIssue(known,accessStatus).blocked)blocked.push(known.handle);
    else unknown.push(rawProfile||'(linha sem perfil)');
    continue;
   }
   const hasCount=fields.length===3&&/^\d+$/.test(fields[2]);
   if(hasCount)ignoredCounts++;
   const query=fields.slice(1,hasCount?2:undefined).join(delimiter).trim();
   if(!query){missingQuery++;continue}
   if(query.length>200){tooLong++;continue}
   const existing=next.findIndex(row=>row.profile===profile.id);
   const value={profile:profile.id,profileSearch:profile.handle,query};
   if(existing>=0)next[existing]=value;
   else next.push(value);
   imported++;
  }
  setRows(next.length?next:[emptyRow()]);
  const feedback=[imported?`${imported} perfil(is) adicionado(s) ou atualizado(s)`: 'Nenhuma linha válida importada.'];
  if(unknown.length)feedback.push(`Não encontrados: ${unknown.slice(0,3).join(', ')}${unknown.length>3?'…':''}`);
  if(blocked.length)feedback.push(`Acesso mLabs expirado ou pendente; ignorados: ${blocked.slice(0,3).join(', ')}${blocked.length>3?'…':''}`);
  if(missingQuery)feedback.push(`${missingQuery} sem palavra-chave`);
  if(tooLong)feedback.push(`${tooLong} palavra(s)-chave acima de 200 caracteres`);
  if(ignoredCounts)feedback.push(`quantidade individual ignorada; a frequência do lote define os vídeos`);
  setPasteFeedback(feedback.join(' · '));
  if(imported){setPasteOpen(false);setPasteText('');setProfileFilter('')}
 }
 function toggleProfile(profile:Profile){
  setRows(current=>{
   if(current.some(row=>row.profile===profile.id)){
    const next=current.filter(row=>row.profile!==profile.id);
    return next.length?next:[emptyRow()];
   }
  const newRow={profile:profile.id,profileSearch:profile.handle,query:suggestQuery(profile)};
   const blank=current.findIndex(row=>!row.profile);
   return blank>=0?current.map((row,index)=>index===blank?newRow:row):[...current,newRow];
  });
 }
 function suggestAllQueries(){
  const selectedCount=rows.filter(row=>row.profile).length;
  setRows(current=>current.map(row=>{
   const profile=activeProfiles.find(item=>item.id===row.profile);
   return profile?{...row,query:suggestQuery(profile)}:row;
  }));
  setKeywordFeedback(`${selectedCount} sugestão(ões) atualizada(s). Confira e edite qualquer termo antes de avançar; nenhuma busca foi iniciada.`);
 }
 async function createPlan(){
  setError('');setBusy(true);
  try{
   const latestAccess=await refreshAccessStatus();
   const unavailable=rows.filter(row=>{
    if(!row.profile)return false;
    const profile=activeProfiles.find(item=>item.id===row.profile);
    return !profile||!isProductionActive(profile,productionOverrides)||getMlabsAccessIssue(profile,latestAccess).blocked;
   });
   if(unavailable.length){
    const labels=unavailable.map(row=>activeProfiles.find(profile=>profile.id===row.profile)?.handle||row.profile);
    const ids=new Set(unavailable.map(row=>row.profile));
    setRows(current=>{const next=current.filter(row=>!ids.has(row.profile));return next.length?next:[emptyRow()]});
    throw Error(`${labels.length} perfil(is) sem acesso mLabs válido ou desativado(s) foi(ram) retirado(s): ${labels.slice(0,4).join(', ')}${labels.length>4?'…':''}. Confira e avance novamente.`);
   }
   const maximum=maxDuration==='custom'?Number(customSeconds):maxDuration==='all'?0:Number(maxDuration);
   const floor=minViews.trim()?Number(minViews):0;
   if(!Number.isInteger(maximum)||maximum<0||maximum>1800||(maxDuration==='custom'&&maximum===0)){
    throw Error('Escolha uma duração máxima entre 1 e 1.800 segundos.');
   }
   if(!Number.isSafeInteger(floor)||floor<0||floor>100000000000){
    throw Error('Visualizações mínimas inválidas.');
   }
   const filters:MultiBatchSearchFilters={max_duration_seconds:maximum,min_views:floor,age_days:ageDays,results_limit:resultsLimit,sort:searchSort};
   const response=await createMultiBatch(rows.map(row=>({profile:row.profile,query:row.query.trim()})),days,cadence,maxSizeMb,filters);
   setPlanId(response.id);setPlan(null);setIncluded(new Set());initializedPlan.current='';initializedHeadlinePlan.current='';setHeadlineDrafts({});setHeadlinesEnabled(false);setHeadlinePanelOpen(false);setHeadlineFeedback('');try{localStorage.setItem('wallace-multi-batch-id',response.id)}catch{}
  }catch(e){setError((e as Error).message)}finally{setBusy(false)}
 }
 async function startPlan(){
  if(!plan)return;setBusy(true);setError('');
  try{
   const latestAccess=await refreshAccessStatus();
   const requested=[...included];
   const eligible=requested.filter(id=>{
    const profile=activeProfiles.find(item=>item.id===id);
    return !!profile&&isProductionActive(profile,productionOverrides)&&!getMlabsAccessIssue(profile,latestAccess).blocked;
   });
   if(!eligible.length)throw Error('Nenhuma conta selecionada está apta para iniciar. Corrija os acessos mLabs ou selecione perfis válidos.');
   if(eligible.length!==requested.length){
    setIncluded(new Set(eligible));
    const skipped=requested.filter(id=>!eligible.includes(id)).map(id=>activeProfiles.find(profile=>profile.id===id)?.handle||id);
    setError(`${skipped.length} perfil(is) que perderam o acesso mLabs foi(ram) retirado(s) do início: ${skipped.slice(0,4).join(', ')}${skipped.length>4?'…':''}. Confira a seleção e clique novamente para iniciar os aptos.`);
    return;
   }
   const items=headlineVideos.map(video=>({profile:video.profileId||'',id:video.sourceId||video.id,text:(headlineDrafts[video.id]||'').trim()}));
   if(headlinesEnabled){
    if(items.length!==headlineVideos.length||items.some(item=>!item.text||item.text.length>280))throw Error('Preencha uma headline de até 280 caracteres para cada vídeo do lote.');
    if(new Set(items.map(item=>item.text.toLocaleLowerCase('pt-BR'))).size!==items.length)throw Error('Há headlines repetidas. Diferencie cada vídeo antes de iniciar.');
   }
   const result=await startMultiBatch(plan.id,eligible,{enabled:headlinesEnabled,items:headlinesEnabled?items:[]},editOptions);setPlan(result);
  }catch(e){setError((e as Error).message)}finally{setBusy(false)}
 }
 async function savePlanHeadlines(){
  if(!plan)return;setHeadlineBusy(true);setHeadlineFeedback('');
  try{
   const items=headlineVideos.map(video=>({profile:video.profileId||'',id:video.sourceId||video.id,text:(headlineDrafts[video.id]||'').trim()}));
   if(headlinesEnabled&&(items.length!==headlineVideos.length||items.some(item=>!item.text||item.text.length>280)))throw Error('Preencha uma headline de até 280 caracteres para cada vídeo do lote.');
   if(headlinesEnabled&&new Set(items.map(item=>item.text.toLocaleLowerCase('pt-BR'))).size!==items.length)throw Error('Há headlines repetidas. Diferencie cada vídeo antes de salvar.');
   const result=await saveMultiBatchHeadlines(plan.id,{enabled:headlinesEnabled,items:headlinesEnabled?items:[]});setPlan(result);setHeadlineFeedback(headlinesEnabled?'Headlines salvas neste lote. Você pode fechar e retomar a revisão depois.':'Headlines removidas deste lote.');
  }catch(e){setHeadlineFeedback((e as Error).message)}finally{setHeadlineBusy(false)}
 }
 function regeneratePlanHeadlines(nextVariant=headlineVariant+1,nextLength=headlineLength,nextInformal=headlineInformal){setHeadlineVariant(nextVariant);setHeadlineLength(nextLength);setHeadlineInformal(nextInformal);setHeadlineDrafts(Object.fromEntries(createHeadlineDrafts(headlineVideos,'',nextLength,nextVariant,nextInformal).map(item=>[item.id,item.text])));setHeadlineFeedback('Sugestões atualizadas. Confira e edite cada vídeo antes de iniciar.')}
 function newPlan(){setPlanId('');setPlan(null);setIncluded(new Set());setSetupStep(1);initializedPlan.current='';initializedHeadlinePlan.current='';setHeadlineDrafts({});setHeadlinesEnabled(false);setHeadlinePanelOpen(false);setHeadlineFeedback('');setError('');try{localStorage.removeItem('wallace-multi-batch-id')}catch{}}
 function openPlan(id:string){setPlanId(id);setPlan(null);setIncluded(new Set());setSetupStep(2);initializedPlan.current='';initializedHeadlinePlan.current='';setHeadlineDrafts({});setHeadlinesEnabled(false);setHeadlinePanelOpen(false);setHeadlineFeedback('');setError('');try{localStorage.setItem('wallace-multi-batch-id',id)}catch{}}
 if(!open)return null;
 const started=!!plan?.config.started;
 const finished=started&&['Concluído','Concluído com falhas','Falhou'].includes(plan?.status||'');
 const running=started&&!finished;
 const planning=!!plan&&['Planejando'].includes(plan.status);
 const canStart=accessCheck==='ready'&&!!plan&&['Pronto','Pronto com falhas'].includes(plan.status)&&plan.rows.some(row=>row.status==='Pronto'&&included.has(row.profile)&&productionProfiles.some(profile=>profile.id===row.profile));
 const dailyCount=cadence==='daynight'?10:5;
 const readyRows=plan?.rows.filter(row=>row.status==='Pronto'&&included.has(row.profile)&&productionProfiles.some(profile=>profile.id===row.profile))||[];
 const plannedSlots=readyRows.reduce((total,row)=>total+row.planned_slots.length,0);
 const activeStep=started?2:(planId||setupStep===2)?1:0;
 const totalRequestedVideos=rows.filter(row=>row.profile).length*dailyCount*days;
 const statusLabel=(status:string)=>status==='Pronto'?'Agenda e busca prontas':status==='Falhou'?'Precisa revisar':status||'Aguardando';

 return createPortal(<div className="multi-batch-backdrop" role="presentation" onMouseDown={event=>{if(event.target===event.currentTarget)onClose()}}>
  <section className="multi-batch-dialog" role="dialog" aria-modal="true" aria-labelledby="multi-batch-title">
   <header className="multi-batch-header"><div className="multi-batch-mark"><CalendarDays size={19}/></div><div><span className="multi-batch-eyebrow">Wallace Studio · Explorar</span><h2 id="multi-batch-title">Agendar vários perfis</h2><p>Uma busca por perfil → editor → renderização → horários livres da mLabs.</p>{requestedDay&&<small className="multi-batch-target-date">Data que motivou a busca: {requestedDay.slice(8,10)}/{requestedDay.slice(5,7)}. O planejador existente escolherá horários livres; confira a prévia antes de iniciar.</small>}</div><div className="multi-batch-steps" aria-label="Etapas do agendamento">{['Perfis e buscas','Agenda','Processamento'].map((label,index)=><span key={label} className={activeStep===index?'current':activeStep>index?'complete':''}><b>{index+1}</b>{label}</span>)}</div><button className="multi-batch-close" onClick={onClose} aria-label="Fechar"><X size={18}/></button></header>
   <div className="multi-batch-body">
    {!planId&&setupStep===1&&<>
     {history.length>0&&<details className="multi-batch-history"><summary>Lotes anteriores ({history.length})</summary><div>{history.map(item=><button key={item.id} type="button" onClick={()=>openPlan(item.id)}><span><strong>{item.handles.filter(Boolean).slice(0,3).join(', ')||'Lote sem perfis'}{item.handles.length>3?' +'+(item.handles.length-3):''}</strong><small>{item.profiles} perfil(is) · {item.videos} vídeo(s) · {item.created.slice(0,16).replace('T',' ')}</small></span><em>{item.status}</em></button>)}</div></details>}
     <div className="multi-batch-step"><span>1</span><div><strong>Escolha as contas e buscas</strong><small>As sugestões usam assunto salvo, tema conhecido, nicho, bio e legenda padrão. Confira pela foto/logo; o Studio ainda não reconhece personagens automaticamente pela imagem.</small></div></div>
     <div className="multi-batch-picker-layout"><aside className="multi-batch-profile-picker"><div className="multi-batch-picker-head"><strong>Perfis</strong><span>{rows.filter(row=>row.profile).length} selecionados · {productionProfiles.length} aptos na produção</span></div>{accessCheck==='loading'&&<div className="multi-batch-access-note" role="status">Conferindo validade e acesso mLabs… a seleção fica bloqueada até terminar.</div>}{accessCheck==='error'&&<div className="multi-batch-access-note error" role="alert">Não foi possível conferir a mLabs. Recarregue a tela antes de preparar o lote.</div>}{accessCheck==='ready'&&blockedAccessProfiles.length>0&&<div className="multi-batch-access-note" role="status">{blockedAccessProfiles.length} perfil(is) com acesso expirado ou reconexão pendente foram ocultados. Corrija em Contas antes de selecioná-los.</div>}<label className="multi-batch-picker-search"><Search size={14}/><input aria-label="Buscar perfil para agendar" placeholder="Buscar @perfil" value={profileFilter} onChange={event=>setProfileFilter(event.target.value)}/></label><label className="multi-batch-production-filter"><input type="checkbox" checked={showInactiveProfiles} onChange={event=>setShowInactiveProfiles(event.target.checked)}/><span>Mostrar desativados</span><small>{inactiveProductionCount}</small></label>{pasteOpen&&<section className="multi-batch-paste-panel"><strong>Importar perfis e buscas</strong><small>Uma linha por perfil: <code>@perfil; palavra-chave</code>. Aceita tabulação e CSV.</small><textarea aria-label="Lista de perfis e palavras-chave" value={pasteText} onChange={event=>setPasteText(event.target.value)} placeholder={'@perfil1; palavra-chave 1\n@perfil2; palavra-chave 2'} /><div><button type="button" className="multi-batch-paste-cancel" onClick={()=>setPasteOpen(false)}>Fechar</button><button type="button" className="multi-batch-paste-import" disabled={!pasteText.trim()||accessCheck!=='ready'} onClick={importPastedProfiles}><ClipboardPaste size={13}/>Importar lista</button></div></section>}<div className="multi-batch-profile-list">{visibleProfiles.map(profile=>{const active=isProductionActive(profile,productionOverrides);const selected=rows.some(row=>row.profile===profile.id);return <div className={'multi-batch-profile-entry '+(!active?'inactive':'')} key={profile.id}><button type="button" className={'multi-batch-profile-select '+(selected?'selected':'')} aria-pressed={selected} disabled={!active||accessCheck!=='ready'} onClick={()=>toggleProfile(profile)}><span className="multi-batch-profile-check">{selected?'✓':''}</span><ProfileAvatar profile={profile}/><span><strong>{profile.handle}</strong><small>{profile.name}</small></span></button><button type="button" className="multi-batch-production-toggle" disabled={savingProductionProfile===profile.id||accessCheck!=='ready'} title={active?'Tirar este perfil da produção em massa':'Incluir este perfil na produção em massa'} aria-label={active?'Desativar produção para '+profile.handle:'Ativar produção para '+profile.handle} onClick={()=>void changeProductionStatus(profile,!active)}><Power size={11}/>{savingProductionProfile===profile.id?'Salvando':active?'Desativar':'Ativar'}</button></div>})}</div><div className="multi-batch-profile-footer"><button type="button" disabled={accessCheck!=='ready'} onClick={()=>{setPasteOpen(value=>!value);setPasteFeedback('')}} aria-expanded={pasteOpen}><ClipboardPaste size={14}/>{pasteOpen?'Ocultar importação':'Colar lista de perfis'}</button>{pasteFeedback&&<small role="status">{pasteFeedback}</small>}</div></aside><div className="multi-batch-setup-panel"><div className="multi-batch-setup-head"><div><strong>Busca por perfil</strong><span>Kwai · mais visualizações primeiro</span></div><div className="multi-batch-setup-head-actions"><button type="button" title="Recalcula as sugestões para todos os perfis selecionados. As palavras-chave atuais serão substituídas." disabled={!rows.some(row=>row.profile)} onClick={suggestAllQueries}><Sparkles size={12}/>Sugerir para todos</button>{rows.length>1&&rows[0].query.trim()&&rows.some((row,index)=>index>0&&!row.query.trim())&&<button type="button" onClick={()=>setRows(current=>current.map((row,index)=>index>0&&!row.query.trim()?{...row,query:current[0].query}:row))}><Copy size={12}/>Repetir 1ª nos vazios</button>}</div></div>{keywordFeedback&&<small className="multi-batch-keyword-feedback" role="status">{keywordFeedback}</small>}<div className="multi-batch-rows">
      {rows.map((row,index)=>{
       const matchedProfile=activeProfiles.find(profile=>profile.id===row.profile);
       const profileClue=String(matchedProfile?.niche||matchedProfile?.bio||matchedProfile?.caption||'').replace(/\s+/g,' ').trim();
       return <div className="multi-batch-setup-row" key={index}>
        <div className="multi-batch-row-number">{String(index+1).padStart(2,'0')}</div>
        <div className="multi-batch-row-fields">
         <label><span>Perfil do Studio</span><div className="multi-batch-row-profile-field">{matchedProfile&&<ProfileAvatar profile={matchedProfile}/>}<input list={`multi-profiles-${index}`} value={row.profileSearch} placeholder="Buscar por nome ou @" onChange={event=>{const value=event.target.value;const needle=value.trim().replace(/^@/,'').toLocaleLowerCase();const match=productionProfiles.find(profile=>profile.handle.replace(/^@/,'').toLocaleLowerCase()===needle||(profile.name||'').trim().toLocaleLowerCase()===value.trim().toLocaleLowerCase());updateRow(index,{profileSearch:value,profile:match?.id||'',query:match&&match.id!==row.profile?suggestQuery(match):row.query})}} /><datalist id={`multi-profiles-${index}`}>{productionProfiles.map(profile=><option key={profile.id} value={profile.handle}>{profile.name}</option>)}</datalist></div>{row.profile&&<small className="multi-batch-picked">{matchedProfile?.name||'Perfil selecionado'}</small>}{profileClue&&<small className="multi-batch-profile-clue" title={profileClue}>Pista: {profileClue}</small>}</label>
         <label><span>O que buscar para esta conta?</span><input value={row.query} maxLength={200} placeholder="Ex.: carminha avenida brasil" onChange={event=>updateRow(index,{query:event.target.value})}/></label>
        </div>
        <button className="multi-batch-remove" title="Remover perfil" aria-label="Remover perfil" disabled={rows.length===1} onClick={()=>setRows(current=>current.filter((_,i)=>i!==index))}><X size={16}/></button>
       </div>
      })}
     </div>
     <button className="multi-batch-add" disabled={rows.length>=productionProfiles.length} onClick={()=>setRows(current=>[...current,emptyRow()])}><Plus size={15}/>Adicionar perfil <span>{rows.filter(row=>row.profile).length}</span></button>
     <section className="multi-batch-search-filters" aria-label="Filtros da busca em lote">
      <div><strong>Filtros do Kwai para este lote</strong><small>Aplicados a cada palavra-chave, antes de selecionar os vídeos. Não são filtros apenas visuais.</small></div>
      <div className="multi-batch-filters-grid">
       <label>Duração máxima<select aria-label="Duração máxima na busca em lote" value={maxDuration} onChange={e=>setMaxDuration(e.target.value)}>
        <option value="all">Qualquer duração</option><option value="30">Até 30 segundos</option><option value="60">Até 1 minuto</option>
        <option value="120">Até 2 minutos</option><option value="180">Até 3 minutos</option><option value="custom">Personalizada</option></select></label>
       {maxDuration==='custom'&&<label>Segundos<input aria-label="Duração personalizada em segundos" type="number" min="1" max="1800" value={customSeconds} onChange={e=>setCustomSeconds(e.target.value)}/></label>}
       <label>Views mínimas<input aria-label="Views mínimas na busca em lote" type="number" min="0" placeholder="Sem mínimo" value={minViews} onChange={e=>setMinViews(e.target.value)}/></label>
       <label>Data de publicação<select aria-label="Data de publicação na busca em lote" value={ageDays} onChange={e=>setAgeDays(Number(e.target.value) as 0|1|7|30)}>
        <option value={0}>Qualquer data</option><option value={1}>Últimas 24 horas</option><option value={7}>Últimos 7 dias</option><option value={30}>Últimos 30 dias</option></select></label>
       <label>Ordenar resultados<select aria-label="Ordenar busca em lote" value={searchSort} onChange={e=>setSearchSort(e.target.value as typeof searchSort)}>
        <option value="views">Mais visualizações</option><option value="published">Mais recentes</option><option value="likes">Mais curtidas</option></select></label>
       <label>Buscar até quantos por perfil<select aria-label="Máximo de resultados por perfil" value={resultsLimit} onChange={e=>setResultsLimit(Number(e.target.value) as 20|50|100)}>
        <option value={20}>20 vídeos</option><option value={50}>50 vídeos (padrão)</option><option value={100}>100 vídeos</option></select></label>
      </div>
      <p>Vídeos sem duração, views ou data ficam fora apenas quando o filtro correspondente estiver ativo. O máximo de vídeos preparados ainda depende dos dias e das vagas reais na mLabs.</p>
     </section></div></div>
    </>}

    {!planId&&setupStep===2&&<>
     <div className="multi-batch-step"><span>2</span><div><strong>Defina a agenda do lote</strong><small>Não precisa consultar as datas manualmente: o Studio confere as vagas reais de cada conta mLabs durante a preparação e antes de enviar.{requestedDay?' Você selecionou perfis com falta registrada em '+requestedDay.slice(8,10)+'/'+requestedDay.slice(5,7)+'; a data efetiva de publicação depende das vagas reais.':''}</small></div></div>
     <div className="multi-batch-applied-filters">Busca por palavra-chave no Kwai · {resultsLimit} resultados/perfil · {maxDuration==='all'?'Duração livre':maxDuration==='custom'?'Até '+customSeconds+' s':'Até '+maxDuration+' s'} · {minViews?'Mín. '+minViews+' views':'Sem mínimo de views'} · {ageDays?'Últimos '+ageDays+' dias':'Qualquer data'} · {searchSort==='views'?'Mais vistos':searchSort==='published'?'Mais recentes':'Mais curtidos'}</div>
     <div className="multi-batch-schedule-layout">
      <section className="multi-batch-schedule-settings"><div><strong>Quando publicar</strong><small>Escolha a cobertura e a frequência que o pipeline real oferece.</small></div><div className="multi-batch-options">
       <label><span>Dias livres para preencher</span><select value={days} onChange={event=>setDays(Number(event.target.value))}><option value={1}>1 dia</option><option value={2}>2 dias</option><option value={3}>3 dias</option></select></label>
       <div className="multi-batch-cadence"><span>Frequência por perfil</span><div className="multi-batch-cadence-options">
        <button className={cadence==='standard'?'chosen':''} onClick={()=>setCadence('standard')}><strong>5 por dia</strong><small>09:00 · padrão</small></button>
        <button className={cadence==='daynight'?'chosen':''} onClick={()=>setCadence('daynight')}><strong>5 de dia + 5 à noite</strong><small>09:00 e 21:00</small></button>
       </div></div>
      </div><label className="multi-batch-size-filter"><span>Tamanho máximo por Reel (MB)</span><input type="number" min={1} max={300} step={1} value={maxSizeMb} onChange={event=>setMaxSizeMb(Math.max(1,Math.min(300,Number(event.target.value)||1)))}/><small>Arquivos renderizados acima desse limite serão descartados antes da mLabs. Máximo aceito pelo Instagram: 300 MB.</small></label><div className="multi-batch-note"><Sparkles size={15}/><span>Busca de até <b>{dailyCount*days} vídeos por perfil</b>, priorizando mais visualizações. Os horários livres aparecem após a conferência real na mLabs.</span></div></section>
      <section className="multi-batch-schedule-profiles"><div className="multi-batch-schedule-profiles-head"><div><strong>Perfis e buscas deste lote</strong><small>{rows.filter(row=>row.profile).length} perfil(is) · até {totalRequestedVideos} vídeo(s) buscados</small></div><span>Kwai</span></div><div className="multi-batch-schedule-profile-list">{rows.filter(row=>row.profile).map((row,index)=>{const profile=activeProfiles.find(item=>item.id===row.profile);return <div key={row.profile}><span className="multi-batch-avatar">{(profile?.handle||row.profileSearch).replace(/^@/,'').slice(0,1).toUpperCase()}</span><div><strong>{profile?.handle||row.profileSearch}</strong><small>{row.query}</small></div><span>até {dailyCount*days}</span></div>})}</div></section>
     </div>
    </>}

    {planId&&<>
     <div className="multi-batch-plan-summary"><div className="multi-batch-step"><span>{started?'3':'2'}</span><div><strong>{running?'Fluxo automático em andamento':finished?(plan?.status==='Concluído'?'Fluxo concluído':'Fluxo concluído com itens para conferir'):planning?'Buscando vídeos e conferindo agendas':'Revise antes de iniciar'}</strong><small>{running?'Downloads → editor → renderização → horários livres da mLabs.':finished?(plan?.error||'O processamento terminou. Confira o resultado de cada perfil abaixo.'):planning?'A busca de cada perfil é independente. Uma falha não cancela os outros.':`Até ${plan?.config.days||days} dia(s) livre(s), com ${plan?.config.cadence==='daynight'?'5 às 09:00 e 5 às 21:00':'5 às 09:00'} por dia.`}</small></div><span className={'multi-batch-status '+(running?'active':planning?'loading':finished&&plan?.status!=='Concluído'?'warning':'')}>{planning?<LoaderCircle size={13} className="spin"/>:running?<Zap size={13}/>:null}{plan?.status||'Preparando'}</span></div></div>
     {!plan&&<div className="multi-batch-loading"><LoaderCircle className="spin"/><span>Preparando buscas e verificando a agenda das contas…</span></div>}
     {!started&&readyRows.length>0&&<section className="multi-batch-agenda-preview" aria-label="Prévia da agenda"><div className="multi-batch-preview-head"><div><strong>Prévia da agenda</strong><small>{readyRows.length} perfil(is) selecionado(s) · {plannedSlots} horário(s) previstos com a ocupação atual da mLabs. A agenda é conferida novamente antes de enviar.</small></div><CalendarDays size={18}/></div>{readyRows.map(row=><div className="multi-batch-preview-row" key={row.profile}><strong>{row.handle||row.name}</strong><div>{row.planned_slots.slice(0,8).map((slot,index)=><span key={slot+'-'+index}>{slot.slice(8,10)}/{slot.slice(5,7)} {slot.slice(11,16)}</span>)}{row.planned_slots.length>8&&<small>+{row.planned_slots.length-8}</small>}</div></div>)}</section>}
     {!started&&readyRows.length>0&&<section className="multi-batch-headline-review" aria-label="Headlines individuais do lote">
      <div className="multi-batch-headline-review-head"><div><strong><Sparkles size={15}/> Headlines por vídeo <span>Opcional</span></strong><small>Gere e revise uma frase visual diferente para cada Reel antes de iniciar o lote.</small></div><button type="button" className="multi-batch-headline-toggle" aria-expanded={headlinePanelOpen} onClick={()=>setHeadlinePanelOpen(value=>!value)}>{headlinePanelOpen?'Fechar revisão':'Criar headlines individuais'}</button></div>
      {headlinePanelOpen&&<>
       <label className="multi-batch-headline-enable"><input type="checkbox" checked={headlinesEnabled} onChange={event=>{setHeadlinesEnabled(event.target.checked);setHeadlineFeedback('')}}/><span><strong>Aplicar headlines individuais nos vídeos deste lote</strong><small>Usa o título e a palavra-chave de cada busca. Não analisa imagem ou áudio e não altera a legenda do post.</small></span></label>
       {headlinesEnabled&&<>
        <div className="multi-batch-headline-tools">
         <label>Comprimento<select value={headlineLengthPreset} onChange={event=>{const value=event.target.value;setHeadlineLengthPreset(value);if(value!=='custom')regeneratePlanHeadlines(headlineVariant,Number(value),headlineInformal)}}><option value="60">60 caracteres</option><option value="80">80 caracteres</option><option value="100">100 caracteres</option><option value="120">120 caracteres</option><option value="custom">Personalizado</option></select></label>
         {headlineLengthPreset==='custom'&&<label>Limite<input type="number" min={20} max={280} value={headlineLength} onChange={event=>setHeadlineLength(Math.max(20,Math.min(280,Number(event.target.value)||20)))} onBlur={()=>regeneratePlanHeadlines(headlineVariant,headlineLength,headlineInformal)}/></label>}
         <label className="multi-batch-headline-style"><input type="checkbox" checked={headlineInformal} onChange={event=>regeneratePlanHeadlines(headlineVariant,headlineLength,event.target.checked)}/>Estilo Wallace · informal</label>
         <button type="button" className="multi-batch-headline-regenerate" onClick={()=>regeneratePlanHeadlines()}><RefreshCw size={13}/>Gerar outras opções</button>
         <small className="multi-batch-headline-count">{headlineVideos.length} vídeo(s) · cada frase pode ser editada</small>
        </div>
        <div className="multi-batch-headline-profiles">{readyRows.map(row=><details key={row.profile} name={'multi-batch-headlines-'+plan?.id} onToggle={event=>setExpandedHeadlineProfile(event.currentTarget.open?row.profile:current=>current===row.profile?'':current)}>
         <summary><span><strong>{row.handle||row.name}</strong><small>{row.candidates.length} headlines</small></span><ChevronDown size={14}/></summary>
         {expandedHeadlineProfile===row.profile&&<div className="multi-batch-headline-videos">{row.candidates.map((candidate,index)=>{
          const draftId=row.profile+'::'+candidate.id;
          const text=headlineDrafts[draftId]||'';
          return <article key={candidate.id}>
           {candidate.cover?<img src={'/api/cover/'+encodeURIComponent(candidate.id)} alt="" loading="lazy"/>:<span className="multi-batch-headline-thumb"><Film size={18}/></span>}
           <div className="multi-batch-headline-copy"><small>VÍDEO {index+1} · {compact(candidate.views)}</small><strong title={candidate.title}>{candidate.title||'Sem título; usando a busca como referência.'}</strong><textarea aria-label={'Headline do vídeo '+(index+1)+' de '+(row.handle||'perfil')} maxLength={headlineLength} value={text} onChange={event=>setHeadlineDrafts(current=>({...current,[draftId]:event.target.value}))}/><span className="multi-batch-headline-char-count">{text.length}/{headlineLength}</span></div>
           <button type="button" title="Gerar outra headline para este vídeo" aria-label="Outra headline" onClick={()=>setHeadlineDrafts(current=>{const used=new Set(Object.entries(current).filter(([id])=>id!==draftId).map(([,value])=>value.trim().toLocaleLowerCase('pt-BR')));return {...current,[draftId]:createUniqueHeadline({id:draftId,title:candidate.title||'',author:candidate.author||'',series:row.query},index,'',headlineLength,headlineVariant+1,headlineInformal,used)}})}><RefreshCw size={13}/></button>
          </article>;
         })}</div>}
        </details>)}</div>
       </>}
       <div className="multi-batch-headline-save-row"><small role="status">{headlineFeedback|| (headlinesEnabled?'As headlines serão usadas na camada visual do Reel.':'O lote seguirá usando as headlines padrão já salvas nos perfis.')}</small><button type="button" className="btn btn-sm" disabled={headlineBusy||!headlineVideos.length} onClick={()=>void savePlanHeadlines()}>{headlineBusy?<LoaderCircle size={13} className="spin"/>:'Salvar no lote'}</button></div>
      </>}
     </section>}
     {!started&&readyRows.length>0&&<BatchEditOptions value={editOptions} onChange={setEditOptions}/>} 
     {started&&plan&&<div className="multi-batch-live-summary"><strong>Andamento real</strong><span>{plan.rows.filter(row=>row.included&&row.pipeline_status==='Concluído').length} concluído(s)</span><span>{plan.rows.filter(row=>row.included&&['Pausado','Falhou','Concluído com falhas'].includes(row.pipeline_status||'')).length} para conferir</span><span>{plan.rows.filter(row=>row.included&&!['Concluído','Concluído com falhas','Pausado','Falhou'].includes(row.pipeline_status||'')).length} em processamento ou na fila</span></div>}
     {plan?.rows.map((row)=><article className={'multi-batch-result '+(row.status==='Falhou'?'failed':'')} key={row.profile}>
      <div className="multi-batch-result-head">
       {!started&&row.status==='Pronto'&&<label className="multi-batch-include" title="Incluir este perfil no lote"><input type="checkbox" disabled={accessCheck!=='ready'||!productionProfiles.some(profile=>profile.id===row.profile)} checked={included.has(row.profile)&&productionProfiles.some(profile=>profile.id===row.profile)} onChange={event=>setIncluded(current=>{const next=new Set(current);if(event.target.checked)next.add(row.profile);else next.delete(row.profile);return next})}/></label>}
       <div className="multi-batch-avatar">{(row.handle||row.name||'@').replace(/^@/,'').slice(0,1).toUpperCase()}</div>
       <div className="multi-batch-result-title"><strong>{row.handle||row.name||'Perfil'}</strong><span>Busca: {row.query}</span></div>
      <span className={'multi-batch-result-status '+(row.status==='Pronto'?'ready':row.status==='Falhou'||(started&&row.pipeline_status==='Pausado')?'failed':'')}>{started?(row.included===false?'Ignorado':row.pipeline_status||row.pipeline_message||'Na fila'):statusLabel(row.status)}</span>
      </div>
      {planning&&<div className="multi-batch-progress"><span/><small>{row.message||'Aguardando processamento deste perfil…'}</small></div>}
      {row.status==='Falhou'&&<p className="multi-batch-row-error">{row.error||row.message}</p>}
      {row.status==='Pronto'&&!started&&<>
       <div className="multi-batch-dates"><CalendarDays size={14}/><span>{row.selected_ids.length} Reel(s) · {row.planned_days.map(dateLabel).join(' e ')||'dias livres a confirmar'} · {row.planned_slots[0]?.slice(11)||''}{row.planned_slots.some(slot=>slot?.slice(11)==='21:00')?' / 21:00':''}</span></div>
       <details className="multi-batch-candidates"><summary><span><Film size={14}/>{row.selected_ids.length} vídeo(s) em ordem de visualizações</span><ChevronDown size={14}/></summary><div>{row.candidates.map((candidate,videoIndex)=><div key={candidate.id}><span className="multi-batch-rank">{videoIndex+1}</span><strong title={candidate.title}>{candidate.title||'Vídeo sem título'}</strong><small>{compact(candidate.views)}</small></div>)}</div></details>
      </>}
      {started&&<p className="multi-batch-running-message">{row.pipeline_message||row.message||'Aguardando o download deste perfil.'}</p>}
     </article>)}
     {plan?.error&&<div className="multi-batch-note warning">{plan.error}</div>}
    </>}
    {error&&<div className="multi-batch-error" role="alert">{error}</div>}
   </div>
   <footer className="multi-batch-footer">
    {!planId&&setupStep===1&&<><button className="btn btn-sm" onClick={onClose}>Cancelar</button><button className="btn btn-primary" disabled={accessCheck!=='ready'||rows.some(row=>!row.profile||!row.query.trim())} onClick={()=>{setError('');setSetupStep(2)}}>Definir agenda <CalendarDays size={15}/></button></>}
    {!planId&&setupStep===2&&<><button className="btn btn-sm" onClick={()=>{setError('');setSetupStep(1)}}>Voltar</button><button className="btn btn-primary" disabled={busy||accessCheck!=='ready'} onClick={()=>void createPlan()}>{busy?<LoaderCircle size={15} className="spin"/>:<Search size={15}/>}Buscar vídeos e conferir agenda real</button></>}
    {planId&&<>
     {['Pronto','Pronto com falhas','Falhou'].includes(plan?.status||'')&&!running&&<button className="btn btn-sm" onClick={newPlan}>Editar buscas</button>}
     {finished&&<button className="btn btn-sm" onClick={newPlan}>Novo lote</button>}
     {!plan&&error&&<button className="btn btn-sm" onClick={newPlan}>Novo lote</button>}
     {running&&<span className="multi-batch-automatic-note"><Clock3 size={14}/>Quando terminar, os horários livres serão preenchidos automaticamente.</span>}
     {canStart&&<button className="btn btn-primary" disabled={busy||accessCheck!=='ready'} onClick={()=>void startPlan()}>{busy?<LoaderCircle size={15} className="spin"/>:<Download size={15}/>} {headlinesEnabled?'Usar headlines e iniciar lote':'Iniciar download, edição e agenda'}</button>}
     {!running&&!canStart&&<button className="btn btn-sm" onClick={onClose}>Fechar</button>}
    </>}
   </footer>
  </section>
 </div>,document.body);
}
