import {useEffect,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {ArrowLeft,BookmarkPlus,Check,ChevronDown,ChevronUp,FileUp,Film,FolderOpen,Layers3,Minus,Search,Send,ShieldCheck,Sparkles,Trash2,X} from 'lucide-react';
import {
 afterDays,BASKET_STORAGE_KEY,buildAutomatic,persistBasketReplacement,readGenerated,
 replaceBasketDrafts,storeGenerated,validateImportedBaskets,type AutomaticSelectionMode,
} from './auto-lot-generator';
import {isProductionActive,readProductionOverrides} from './productionProfiles';
import {releaseRadarProductionProfiles} from './radar-pending-queue';
import {getMlabsAccessIssue,type MlabsAccessMap} from './api/mlabsAccess';
import {durationApprovalKey,qualityApprovalKey,reviewBasketQuality,reviewBasketsQuality} from './basket-quality';
import {archiveVerifiedLegacyLotsOnce,readArchivedLots,recordAcceptedProduction,rememberImportedLot,setArchivedLot} from './lot-library-archive';
import BatchEditOptions,{DEFAULT_BATCH_EDIT_OPTIONS,type BatchEditOptionsValue} from './BatchEditOptions';
import './explore-basket-lab.css';

export type BasketLabProfile={id:string;name?:string;handle:string;archived?:boolean;production_active?:boolean;platform?:'instagram'|'facebook_page'};
export type BasketLabVideo={
 id:string;title:string;author:string;views:number|null;cover?:boolean;
 url?:string;likes?:number|null;comments?:number|null;shares?:number|null;
 published?:number|null;duration?:number|null;velocity?:number|null;
 network:string;query:string;searchMode?:string;savedAt:number;
 clipStart?:number;clipLength?:number;clipSourceId?:string;sourceDuration?:number;
};
export type BulkBasketSaveBatch={tabId:string;profile:string;videos:BasketLabVideo[]};
export type BulkBasketSaveRequest={requestId:number;batches:BulkBasketSaveBatch[]};
export type BulkBasketSaveResult={requestId:number;savedTabIds:string[];profileCount:number;videoCount:number;newVideoCount:number;duplicateCount:number;error?:string};
type BasketProcessing={preset:'original'|'instagram'|'custom';adjust_duration:boolean;minimum:number;maximum:number;target:number;shorten:boolean;multiply:boolean;preserve_short:boolean;preserve_audio:boolean;preserve_scenes:boolean;quality:'studio'|'1080'|'720';exception_policy:'keep_original'|'skip'|'review'};
type DraftBasket={profile:string;handle:string;name:string;videos:BasketLabVideo[];updatedAt:number;viralMode?:'shorten'|'multiply'|'';processing?:BasketProcessing};
type PreparedLot={id:string;title:string;description:string;asset:string;profiles:number;videos:number};
type AutoScheduleVariant='standard'|'daynight'|'five_slots'|'custom';
const DEFAULT_AUTO_SLOTS=['09:00','11:00','14:00','17:00','20:00'];
type Props={
 isVisible?:boolean;
 profiles:BasketLabProfile[];
 videos:BasketLabVideo[];
 suggestedProfile:string;
 processingMode:'shorten'|'multiply'|'';
 saveRequest:number;
 bulkSaveRequest?:BulkBasketSaveRequest|null;
 onSaved:(ids:string[])=>void;
 onBulkSaved?:(result:BulkBasketSaveResult)=>void;
 onChooseProfile:(profile:BasketLabProfile)=>void;
 onGoOverview:()=>void;
 onPrepareStarted:()=>void;
};
const KEY=BASKET_STORAGE_KEY;
const MAX_PER_PROFILE=200;
const defaultProcessing=():BasketProcessing=>({preset:'original',adjust_duration:false,minimum:30,maximum:45,target:38,shorten:false,multiply:false,preserve_short:true,preserve_audio:true,preserve_scenes:true,quality:'studio',exception_policy:'keep_original'});
const processingFromLegacy=(mode:DraftBasket['viralMode']):BasketProcessing=>mode==='shorten'?{...defaultProcessing(),preset:'custom',adjust_duration:true,shorten:true,minimum:1,maximum:90,target:85}:mode==='multiply'?{...defaultProcessing(),preset:'custom',adjust_duration:true,multiply:true,minimum:1,maximum:60,target:60}:{...defaultProcessing()};
const normalizeProcessing=(value:unknown,legacy:DraftBasket['viralMode']):BasketProcessing=>{
 if(!value||typeof value!=='object')return processingFromLegacy(legacy);
 const v=value as Partial<BasketProcessing>,base=defaultProcessing();
 return {...base,...v,preset:['original','instagram','custom'].includes(String(v.preset))?v.preset as BasketProcessing['preset']:'original',
  minimum:Number.isFinite(Number(v.minimum))?Math.max(1,Math.min(600,Number(v.minimum))):base.minimum,
  maximum:Number.isFinite(Number(v.maximum))?Math.max(1,Math.min(600,Number(v.maximum))):base.maximum,
  target:Number.isFinite(Number(v.target))?Math.max(1,Math.min(600,Number(v.target))):base.target,
  quality:['studio','1080','720'].includes(String(v.quality))?v.quality as BasketProcessing['quality']:'studio',
  exception_policy:['keep_original','skip','review'].includes(String(v.exception_policy))?v.exception_policy as BasketProcessing['exception_policy']:'keep_original'};
};
const readBaskets=():DraftBasket[]=>{
 try{
  const parsed:unknown=JSON.parse(localStorage.getItem(KEY)||'[]');
  if(!Array.isArray(parsed))return [];
  return parsed.filter((basket):basket is DraftBasket=>!!basket&&typeof basket==='object'&&typeof basket.profile==='string'&&Array.isArray(basket.videos))
   .slice(0,120).map(b=>({...b,processing:normalizeProcessing(b.processing,b.viralMode),videos:b.videos.filter(v=>v&&typeof v.id==='string').slice(0,MAX_PER_PROFILE)}));
 }catch{return []}
};
const label=(n:number|null)=>typeof n==='number'?Intl.NumberFormat('pt-BR',{notation:'compact',maximumFractionDigits:1}).format(n):'—';
const keyOf=(v:BasketLabVideo)=>(v.network||'Kwai').toLowerCase()+':'+v.id;
export default function ExploreBasketLab({profiles,videos,suggestedProfile,processingMode,saveRequest,bulkSaveRequest,onSaved,onBulkSaved,onChooseProfile,onGoOverview,onPrepareStarted,isVisible=true}:Props){
 const [baskets,setBaskets]=useState<DraftBasket[]>(readBaskets);
 const [drawer,setDrawer]=useState(false);
 const [dialog,setDialog]=useState(false);
 const [target,setTarget]=useState('');
 const [needle,setNeedle]=useState('');
 const [excluded,setExcluded]=useState<string[]>([]);
 const [selectedForFuture,setSelectedForFuture]=useState<string[]>([]);
 const [bulkAction,setBulkAction]=useState('');
 const [expanded,setExpanded]=useState<string[]>([]);
 const [error,setError]=useState('');
 const [notice,setNotice]=useState('');
 const [savedOk,setSavedOk]=useState(true);
 const [approvedQuality,setApprovedQuality]=useState<string[]>(()=>{
  try{
   const parsed:unknown=JSON.parse(localStorage.getItem('wallace-quality-approved-v1')||'[]');
   return Array.isArray(parsed)?parsed.filter((v):v is string=>typeof v==='string').slice(-2000):[];
  }catch{return []}
 });
 const [approvedLongVideos,setApprovedLongVideos]=useState<string[]>(()=>{
  try{
   const parsed:unknown=JSON.parse(localStorage.getItem('wallace-duration-approved-v1')||'[]');
   return Array.isArray(parsed)?parsed.filter((v):v is string=>typeof v==='string').slice(-5000):[];
  }catch{return []}
 });
 const [producing,setProducing]=useState(false);
 const [importing,setImporting]=useState(false);
 const [lotsOpen,setLotsOpen]=useState(false);
 const [lotsLoading,setLotsLoading]=useState(false);
 const [lots,setLots]=useState<PreparedLot[]>([]);
 const [chosenLot,setChosenLot]=useState('');
 const [archivedLotIds,setArchivedLotIds]=useState<string[]>(()=>{
  try{return readArchivedLots(localStorage).map(item=>item.id)}catch{return []}
 });
 const [showArchivedLots,setShowArchivedLots]=useState(false);
 const [autoTab,setAutoTab]=useState(false);
 const [autoMode,setAutoMode]=useState<AutomaticSelectionMode>('otherDays');
 const [autoTargetDay,setAutoTargetDay]=useState(afterDays(1));
 const [autoThrough,setAutoThrough]=useState(afterDays(7));
 const [autoProfiles,setAutoProfiles]=useState(10);
 const [autoCount,setAutoCount]=useState(10);
 const [autoBusy,setAutoBusy]=useState(false);
 const [autoProgress,setAutoProgress]=useState('');
 const autoCancel=useRef<AbortController|null>(null);
 const [flowNotice,setFlowNotice]=useState('');
  const lastBulkSaveRequest=useRef(0);
 const [directDialog,setDirectDialog]=useState(false);
 const [directMlabs,setDirectMlabs]=useState(false);
 const [directMode,setDirectMode]=useState<'now'|'schedule'|'review'>('now');
 const [activeProfileIds,setActiveProfileIds]=useState<string[]|null>(null);
 const [mlabsAccessStatus,setMlabsAccessStatus]=useState<MlabsAccessMap>({});
 const [profileCheckStatus,setProfileCheckStatus]=useState<'loading'|'ready'|'error'>('loading');
 const [ignoreInactiveAccounts,setIgnoreInactiveAccounts]=useState(false);
 const profileCheckLock=useRef(false);
 const [autoScheduleVariant,setAutoScheduleVariant]=useState<AutoScheduleVariant>('standard');
 const [autoInstagramSlots,setAutoInstagramSlots]=useState(DEFAULT_AUTO_SLOTS);
 const [autoDayNightSlots,setAutoDayNightSlots]=useState(['09:00','21:00']);
 const [autoInstagramDailyLimit,setAutoInstagramDailyLimit]=useState(10);
 const [facebookDailyLimit,setFacebookDailyLimit]=useState(10);
  const [facebookPublishTime,setFacebookPublishTime]=useState('09:00');
 const [editOptions,setEditOptions]=useState<BatchEditOptionsValue>(DEFAULT_BATCH_EDIT_OPTIONS);
 const [directReady,setDirectReady]=useState(false);
 const [reviewReady,setReviewReady]=useState(false);
 const [clipReady,setClipReady]=useState(false);
 const fetchActiveProfileIds=async()=>{
  const [response,mlabsResponse]=await Promise.all([
   fetch('/api/editor/catalog',{credentials:'same-origin',cache:'no-store'}),
   fetch('/api/mlabs/state',{credentials:'same-origin',cache:'no-store'}),
  ]);
  const result=response.ok?await response.json() as {profiles?:Array<{id?:string;handle?:string;expires_on?:string;archived?:boolean}>}:null;
  const mlabs=mlabsResponse.ok?await mlabsResponse.json() as {access_status?:MlabsAccessMap}:null;
  if(!result||!Array.isArray(result.profiles))throw Error('Não consegui confirmar quais contas estão ativas no Studio.');
  if(!mlabs||!mlabsResponse.ok)throw Error('Não consegui conferir os acessos mLabs. Nenhuma produção foi iniciada.');
  const accessStatus=mlabs.access_status||{};
  setMlabsAccessStatus(accessStatus);
  return result.profiles.filter(profile=>typeof profile.id==='string'&&!profile.archived&&!getMlabsAccessIssue(profile,accessStatus).blocked).map(profile=>profile.id as string);
 };
 // Drop the old one-time drawer deep-link. A coverage search opens Explorar,
 // never the production drawer automatically.
 useEffect(()=>{try{sessionStorage.removeItem('wallace-open-baskets-on-enter')}catch{}},[]);

 useEffect(()=>{
  try{localStorage.setItem(KEY,JSON.stringify(baskets));setSavedOk(true)}
  catch{setSavedOk(false);setError('Não foi possível salvar no navegador. Libere espaço antes de continuar.')}
 },[baskets]);
 // Older production runs may still have saved references in this browser.
 // New handoffs clear references as soon as the Esteira confirms acceptance;
 // this reconciliation remains a safe fallback for already-running renders.
 useEffect(()=>{
  if(!isVisible)return;
  let live=true;
  const reconcile=async()=>{
   try{
    const response=await fetch('/api/onlypult-flow/state',{credentials:'same-origin'});
    if(!response.ok)return;
    const data=await response.json() as {flows?:Array<{
     profile?:string;created?:number;completed_video_ids?:string[];review_mode?:boolean;
    }>};
    if(!live||!Array.isArray(data.flows))return;
    const completed=new Map<string,Map<string,number>>();
    for(const flow of data.flows){
     if(!flow?.profile||flow.review_mode||!Array.isArray(flow.completed_video_ids))continue;
     const byProfile=completed.get(flow.profile)||new Map<string,number>();
     for(const videoId of flow.completed_video_ids){
      if(typeof videoId!=='string')continue;
      const timestamp=Number(flow.created||0)*1000;
      byProfile.set(videoId,Math.max(byProfile.get(videoId)||0,timestamp));
     }
     completed.set(flow.profile,byProfile);
    }
    if(!completed.size)return;
    setBaskets(current=>{
     let changed=false;
     const next=current.map(b=>{
      const done=completed.get(b.profile);
      if(!done?.size)return b;
      const remaining=b.videos.filter(v=>{
       const finishedAt=done.get(v.id);
       if(finishedAt===undefined)return true;
       // Preserve a video intentionally re-added AFTER a prior production.
       return typeof v.savedAt==='number'&&v.savedAt>finishedAt;
      });
      if(remaining.length===b.videos.length)return b;
      changed=true;
      return {...b,videos:remaining,updatedAt:Date.now()};
     }).filter(b=>b.videos.length);
     return changed?next:current;
    });
   }catch{
    // Keep existing items if the bridge is temporarily unavailable.
   }
  };
  void reconcile();
  const interval=setInterval(()=>void reconcile(),9000);
  return()=>{live=false;clearInterval(interval)};
 },[isVisible]);
 useEffect(()=>{
  if(!isVisible)return;
  let mounted=true;
  const refresh=async()=>{
   try{
    const response=await fetch('/api/onlypult-flow/capabilities',{credentials:'same-origin'});
    const result=response.ok?await response.json() as {direct_mlabs?:boolean;verified_render_cleanup?:boolean;clip_segments?:boolean;review_queue?:boolean}:null;
    if(mounted){
     setDirectReady(result?.direct_mlabs===true&&result?.verified_render_cleanup===true);
     setReviewReady(result?.review_queue===true);
     setClipReady(result?.clip_segments===true);
    }
   }catch{if(mounted){setDirectReady(false);setReviewReady(false);setClipReady(false)}}
   try{
    const ids=await fetchActiveProfileIds();
    if(mounted){setActiveProfileIds(ids);setProfileCheckStatus('ready')}
   }catch{if(mounted)setProfileCheckStatus('error')}
  };
  void refresh();
  const timer=setInterval(()=>void refresh(),12000);
  return()=>{mounted=false;clearInterval(timer)};
 },[isVisible]);
 const activeProfiles=useMemo(()=>profiles.filter(p=>!p.archived),[profiles]);
 const knownActiveProfileIds=new Set(activeProfileIds??activeProfiles.map(p=>p.id));
 const visibleProfiles=useMemo(()=>activeProfiles.filter(p=>(p.handle+' '+(p.name||'')).toLocaleLowerCase().includes(needle.toLocaleLowerCase())).slice(0,70),[activeProfiles,needle]);
 const count=baskets.reduce((sum,b)=>sum+b.videos.length,0);
 const approvedDurationSet=useMemo(()=>new Set(approvedLongVideos),[approvedLongVideos]);
 const qualityReviews=useMemo(()=>reviewBasketsQuality(baskets,new Set(approvedQuality),approvedDurationSet),[baskets,approvedQuality,approvedDurationSet]);
 const qualityProblemCount=qualityReviews.reduce((n,review)=>n+review.problems.length,0);
 const problemsByProfile=useMemo(()=>new Map(qualityReviews.map(review=>[review.profile,review.problems])),[qualityReviews]);
 const selectedDurationProblems=qualityReviews.filter(review=>selectedForFuture.includes(review.profile))
  .flatMap(review=>review.problems.filter(problem=>problem.reasons.includes('Acima de 60 segundos'))
   .map(problem=>({profile:review.profile,video:problem.video})));
 const selectedDurationApprovalKeys=[...new Set(selectedDurationProblems.map(item=>durationApprovalKey(item.profile,item.video)))];
 const selectedLongDurationReviewCount=selectedDurationApprovalKeys.length;
 const selectedTopicProblems=qualityReviews.filter(review=>selectedForFuture.includes(review.profile))
  .flatMap(review=>review.problems.filter(problem=>problem.reasons.some(reason=>reason.startsWith('Assunto nao confirmado')))
   .map(problem=>({profile:review.profile,video:problem.video})));
 const selectedTopicApprovalKeys=[...new Set(selectedTopicProblems.map(item=>qualityApprovalKey(item.profile,item.video)))];
 const selectedReviewableVideoCount=new Set([
  ...selectedTopicProblems.map(item=>item.profile+'|'+keyOf(item.video)),
  ...selectedDurationProblems.map(item=>item.profile+'|'+keyOf(item.video)),
 ]).size;
 const eligible=videos.filter(v=>!excluded.includes(keyOf(v)));
 const activeTarget=activeProfiles.find(p=>p.id===target);
 const selectedProductionEntries=baskets.filter(b=>selectedForFuture.includes(b.profile)&&b.videos.length>0);
 const inactiveSelectedEntries=selectedProductionEntries.filter(b=>!knownActiveProfileIds.has(b.profile));
 const activeSelectedEntries=selectedProductionEntries.filter(b=>knownActiveProfileIds.has(b.profile));
 const activeIncludedTotal=activeSelectedEntries.reduce((sum,b)=>sum+b.videos.length,0);
 const selectedInstagramProfiles=activeProfiles.filter(p=>knownActiveProfileIds.has(p.id)&&(p.platform||'instagram')==='instagram'&&selectedForFuture.includes(p.id)).length;
 const selectedFacebookPages=activeProfiles.filter(p=>knownActiveProfileIds.has(p.id)&&p.platform==='facebook_page'&&selectedForFuture.includes(p.id)).length;
 const autoInstagramLimit=autoScheduleVariant==='five_slots'?25:autoScheduleVariant==='daynight'?10:autoScheduleVariant==='custom'?autoInstagramDailyLimit:5;
 const autoInstagramTimes=autoScheduleVariant==='daynight'?autoDayNightSlots:autoScheduleVariant==='five_slots'||autoScheduleVariant==='custom'?autoInstagramSlots:[autoInstagramSlots[0]];
 const autoInstagramScheduleText=autoScheduleVariant==='daynight'
  ?`até 10 por dia (5 às ${autoDayNightSlots[0]} e 5 às ${autoDayNightSlots[1]})`
  :autoScheduleVariant==='five_slots'
   ?`até 25 por dia (5 em cada: ${autoInstagramSlots.join(', ')})`
   :autoScheduleVariant==='custom'
    ?`até ${autoInstagramDailyLimit} por dia, distribuídos entre ${autoInstagramSlots.join(', ')}`
    :`até 5 por dia às ${autoInstagramSlots[0]}`;
 const duplicateCount=activeTarget?eligible.filter(v=>baskets.find(b=>b.profile===target)?.videos.some(stored=>keyOf(stored)===keyOf(v))).length:0;
 const includedTotal=baskets.filter(b=>selectedForFuture.includes(b.profile)).reduce((sum,b)=>sum+b.videos.length,0);
 const includedPlannedCuts=baskets.filter(b=>selectedForFuture.includes(b.profile))
  .reduce((sum,b)=>sum+b.videos.filter(v=>typeof v.clipStart==='number').length,0);
 const openSave=()=>{
  setTarget(activeProfiles.some(p=>p.id===suggestedProfile)?suggestedProfile:'');
  setExcluded([]);setError('');setNeedle('');setDialog(true);
 };
 const updateProcessing=(profile:string,patch:Partial<BasketProcessing>)=>{
  const current=baskets.find(item=>item.profile===profile);if(!current)return;
  const next={...normalizeProcessing(current.processing,current.viralMode),...patch};
  if(patch.shorten===true){next.multiply=false;next.adjust_duration=true;if(next.preset==='original')next.preset='custom'}
  if(patch.multiply===true){next.shorten=false;next.adjust_duration=true;if(next.preset==='original')next.preset='custom'}
  if(next.preset==='original'){next.adjust_duration=false;next.shorten=false;next.multiply=false}
  if(next.shorten&&next.multiply){setError('Ative apenas um modo de duração por cesta.');return}
  if(next.minimum>next.maximum||next.target<next.minimum||next.target>next.maximum){setError('Confira os limites: o alvo deve ficar entre a duração mínima e a máxima.');return}
  setError('');setBaskets(items=>items.map(b=>b.profile===profile?{...b,processing:next,updatedAt:Date.now()}:b));
 };
 const applyBulkAction=()=>{
  const targets=baskets.filter(b=>selectedForFuture.includes(b.profile));
  if(!targets.length||!bulkAction)return;
  const labels=targets.map(b=>b.handle).join(', ');
  if(!window.confirm('Aplicar esta alteração em '+targets.length+' cesta(s)?\n\n'+labels+'\n\nO ajuste será salvo para produções futuras. Lotes já iniciados mantêm suas configurações.'))return;
  setBaskets(current=>current.map(b=>{
   if(!selectedForFuture.includes(b.profile))return b;
   const p=normalizeProcessing(b.processing,b.viralMode);
   if(bulkAction==='preset-original')return {...b,processing:{...p,preset:'original',adjust_duration:false,shorten:false,multiply:false},updatedAt:Date.now()};
   if(bulkAction==='preset-instagram')return {...b,processing:{...p,preset:'instagram',adjust_duration:true,minimum:30,maximum:45,target:38,multiply:false},updatedAt:Date.now()};
   if(bulkAction==='shorten-on')return {...b,processing:{...p,preset:'custom',adjust_duration:true,shorten:true,multiply:false},updatedAt:Date.now()};
   if(bulkAction==='shorten-off')return {...b,processing:{...p,shorten:false},updatedAt:Date.now()};
   if(bulkAction==='multiply-on')return {...b,processing:{...p,preset:'custom',adjust_duration:true,shorten:false,multiply:true},updatedAt:Date.now()};
   if(bulkAction==='multiply-off')return {...b,processing:{...p,multiply:false},updatedAt:Date.now()};
   return {...b,processing:defaultProcessing(),updatedAt:Date.now()};
  }));
  setNotice('Configuração aplicada a '+targets.length+' cesta(s).');setError('');
 };
 // One import button for all prepared lots. This catalog is static and local.
 // Imports update only browser draft baskets; production and mLabs stay manual.
 const openLots=async(preselectId?:string)=>{
  if(importing||producing)return;
  setLotsOpen(true);setLotsLoading(true);setError('');
  try{
   const response=await fetch('/assets/cestas-lotes-disponiveis.json',{credentials:'same-origin',cache:'no-store'});
   if(!response.ok)throw Error('Não foi possível abrir a Biblioteca de lotes.');
   const data=await response.json() as {lots?:unknown};
   if(!Array.isArray(data.lots))throw Error('O catálogo de lotes está inválido.');
   const verified:PreparedLot[]=data.lots.filter((entry):entry is PreparedLot=>{
    if(!entry||typeof entry!=='object')return false;
    const lot=entry as Partial<PreparedLot>;
    return typeof lot.id==='string'&&/^[a-z0-9_-]{1,36}$/.test(lot.id)&&
     typeof lot.title==='string'&&lot.title.length<100&&
     typeof lot.description==='string'&&lot.description.length<180&&
     typeof lot.asset==='string'&&/^\/assets\/[a-z0-9_-]+\.json$/.test(lot.asset)&&
     typeof lot.profiles==='number'&&lot.profiles>=1&&lot.profiles<=10&&
     typeof lot.videos==='number'&&lot.videos>=1&&lot.videos<=2000;
   });
   const generated=readGenerated().map(x=>x.lot);
   const merged=[...generated,...verified];
   if(!merged.length)throw Error('Nenhum lote válido foi encontrado.');
   const hidden=archiveVerifiedLegacyLotsOnce(localStorage).map(item=>item.id);
   setArchivedLotIds(hidden);
   setLots(merged);
   setShowArchivedLots(false);
   setChosenLot(preselectId&&merged.some(lot=>lot.id===preselectId)?preselectId:merged.find(lot=>!hidden.includes(lot.id))?.id||'');
  }catch(exc){setLots([]);setError((exc as Error).message)}
  finally{setLotsLoading(false)}
 };
 // Generated in Overview: navigate here and open that exact lot for review.
 useEffect(()=>{
  if(!isVisible)return;
  let id='';
  try{id=sessionStorage.getItem('wallace-open-generated-lot-v1')||'';
   if(id)sessionStorage.removeItem('wallace-open-generated-lot-v1')}catch{}
  if(id)void openLots(id);
 },[isVisible]);
 const generateLot=async()=>{
  if(autoBusy||importing||producing)return;
  const controller=new AbortController();
  autoCancel.current=controller;setAutoBusy(true);setError('');setAutoProgress('Conferindo agendas...');
  try{
   const overrides=readProductionOverrides();
   // Saved baskets are draft references, not production. Existing clip IDs
   // still cannot be duplicated, and importing a new lot requires backup.
   const excludedProfiles=new Set<string>();
   const productionProfiles=activeProfiles.filter(profile=>isProductionActive(profile,overrides));
   // Date mapping is presentation-only. Codex eligibility and Kwai search stay untouched.
   const selectedUntil=autoMode==='noSchedulePeriod'?autoThrough:
    autoMode==='noSelectedDay'?autoTargetDay:(()=>{
     const parts=autoTargetDay.split('-').map(Number);
     const date=new Date(parts[0],parts[1]-1,parts[2]+6,12);
     const horizon=[date.getFullYear(),String(date.getMonth()+1).padStart(2,'0'),String(date.getDate()).padStart(2,'0')].join('-');
     return horizon>afterDays(90)?afterDays(90):horizon;
    })();
   const capabilities=await fetch('/api/onlypult-flow/capabilities',
     {credentials:'same-origin'}).then(r=>r.ok?r.json():null).catch(()=>null) as {clip_segments?:boolean}|null;
   const result=await buildAutomatic({
    mode:autoMode,selectedDay:autoTargetDay,until:selectedUntil,maxProfiles:autoProfiles,perProfile:autoCount,
    allowClipSegments:capabilities?.clip_segments===true,
    profiles:productionProfiles,
    excludeProfiles:excludedProfiles,
    existingIds:new Set([...baskets.flatMap(b=>b.videos.map(v=>v.id)),
     ...readGenerated().flatMap(l=>l.baskets.flatMap(b=>b.videos.map(v=>v.id)))]),
    signal:controller.signal,
    onUpdate:(done,total,found,profile)=>setAutoProgress(done+'/'+total+' perfis pesquisados · '+found+' cestas prontas · '+profile),
   });
   storeGenerated(result);
   setLots(old=>[result.lot,...old.filter(x=>x.id!==result.lot.id)]);
   setChosenLot(result.lot.id);
   setAutoTab(false);
   setAutoProgress('');
   setNotice('Lote automático criado: '+result.lot.profiles+' perfis e '+result.lot.videos+' vídeos. Revise e carregue na Biblioteca antes de produzir.');
  }catch(e){setError((e as Error).message)}
  finally{setAutoBusy(false);autoCancel.current=null}
 };
 const importPreparedSelection=async(lot:PreparedLot,onlyProfiles?:Set<string>)=>{
  const assetPath=lot.asset;
  const replacePrevious=true;
  if(importing||producing)return;
  setImporting(true);setError('');
  try{
   let payload:{baskets?:unknown;error?:string};
   if(assetPath.startsWith('local:')){
    const saved=readGenerated().find(x=>x.lot.id===lot.id);
    if(!saved)throw Error('Lote local não encontrado neste navegador.');
    payload={baskets:saved.baskets};
   }else{
    const response=await fetch(assetPath,{credentials:'same-origin'});
    payload=await response.json() as {baskets?:unknown;error?:string};
    if(!response.ok)throw Error(payload.error||'Não foi possível carregar o lote.');
   }
   const all=validateImportedBaskets(payload,lot,activeProfiles,Date.now(),assetPath.startsWith('local:')?10:MAX_PER_PROFILE);
   const imported=onlyProfiles?all.filter(b=>onlyProfiles.has(b.profile)):all;
   if(!imported.length)throw Error('Nenhuma cesta completa para enviar a mLabs.');
   const previousIsDifferent=replacePrevious&&baskets.some(b=>{
    const incoming=imported.find(i=>i.profile===b.profile);
    return !incoming||b.videos.length!==incoming.videos.length||
     b.videos.some(v=>!incoming.videos.some(n=>keyOf(n)===keyOf(v)));
   });
   if(previousIsDifferent){
    const count=baskets.reduce((n,b)=>n+b.videos.length,0);
    if(!window.confirm('Carregar '+lot.title+' com '+imported.length+' contas e '+
      imported.reduce((n,b)=>n+b.videos.length,0)+' vídeos?\n\nAs '+baskets.length+
      ' Cestas anteriores ('+count+' vídeos) serão salvas em um backup deste navegador e substituídas.\n'+
      'Isso não interrompe produções ou publicações já iniciadas.'))return;
   }
   const {baskets:updated,added}=replaceBasketDrafts(baskets,imported,replacePrevious);
   try{persistBasketReplacement(localStorage,baskets,updated,lot.id,previousIsDifferent)}
   catch{throw Error(previousIsDifferent
    ?'Não foi possível salvar o backup ou substituir as Cestas. As Cestas atuais foram mantidas.'
    :'Não foi possível salvar as Cestas. Verifique o espaço do navegador.')}
   try{
    rememberImportedLot(localStorage,lot.id,
     imported.map(b=>({profile:b.profile,ids:b.videos.map(v=>v.id)})));
   }catch{
    setError('Lote carregado, mas nao foi possivel registrar o arquivamento automatico.');
   }
   setBaskets(updated);setSavedOk(true);
   setSelectedForFuture(imported.map(b=>b.profile));
   setLotsOpen(false);setDrawer(true);
   setNotice(added+' vídeo(s) importado(s) para '+imported.length+
    ' perfis. Confira as Cestas antes de iniciar a produção.');
   setError('');setFlowNotice(lot.title+': '+imported.length+' contas, '+
    updated.reduce((n,b)=>n+b.videos.length,0)+
    ' vídeos nas Cestas. Nenhuma publicação foi iniciada.');
  return true;
  }catch(exc){setError((exc as Error).message);return false}
  finally{setImporting(false)}
 };
 // Radar handoff: wait for the asynchronous Editor profile catalog before
 // importing exact baskets. Review mode stops before the mLabs queue.
 useEffect(()=>{
  if(!isVisible)return;
  let lotId='',reviewOnly=false,publishNow=false,pendingHandoffKey='';
  try{
   const rawOptions=sessionStorage.getItem('wallace-open-generated-edit-options-v1');
   if(rawOptions){
    const parsed=JSON.parse(rawOptions) as Partial<BatchEditOptionsValue>;
    setEditOptions({...DEFAULT_BATCH_EDIT_OPTIONS,...Object.fromEntries(Object.keys(DEFAULT_BATCH_EDIT_OPTIONS).map(key=>[key,typeof parsed[key as keyof BatchEditOptionsValue]==='boolean'?parsed[key as keyof BatchEditOptionsValue]:DEFAULT_BATCH_EDIT_OPTIONS[key as keyof BatchEditOptionsValue]]))} as BatchEditOptionsValue);
    sessionStorage.removeItem('wallace-open-generated-edit-options-v1');
   }
   lotId=sessionStorage.getItem('wallace-open-generated-review-v1')||'';
   if(lotId){reviewOnly=true;pendingHandoffKey='wallace-open-generated-review-v1'}
   else{lotId=sessionStorage.getItem('wallace-open-generated-now-v1')||'';
    if(lotId){publishNow=true;pendingHandoffKey='wallace-open-generated-now-v1'}
    else{lotId=sessionStorage.getItem('wallace-open-generated-mlabs-v1')||'';
     if(lotId)pendingHandoffKey='wallace-open-generated-mlabs-v1'}}
  }catch{}
  if(!lotId)return;
  const saved=readGenerated().find(item=>item.lot.id===lotId);
  if(!saved){try{if(pendingHandoffKey)sessionStorage.removeItem(pendingHandoffKey)}catch{};setError('Lote nao encontrado na Biblioteca.');return}
  const ready=saved.baskets.filter(b=>b.videos.length===10);
  if(!ready.length){try{if(pendingHandoffKey)sessionStorage.removeItem(pendingHandoffKey)}catch{};setError('Nenhuma cesta completa neste lote.');return}
  const known=new Set(activeProfiles.map(p=>p.id));
  if(ready.some(b=>!known.has(b.profile))){
   // Keep the handoff token until the Editor profile catalog has loaded.
   return;
  }
  try{if(pendingHandoffKey)sessionStorage.removeItem(pendingHandoffKey)}catch{}
  void(async()=>{
   const ok=await importPreparedSelection(saved.lot,new Set(ready.map(b=>b.profile)));
   if(!ok)return;
   setIgnoreInactiveAccounts(false);
   setDirectMode(reviewOnly?'review':publishNow?'now':'schedule');
   setDrawer(false);
   setDirectDialog(true);
  })();
 },[isVisible,activeProfiles]);
 useEffect(()=>{if(saveRequest>0)openSave()},[saveRequest]);
  useEffect(()=>{
   const request=bulkSaveRequest;
   if(!request||request.requestId<=lastBulkSaveRequest.current)return;
   lastBulkSaveRequest.current=request.requestId;
   const fail=(message:string)=>onBulkSaved?.({requestId:request.requestId,savedTabIds:[],profileCount:0,videoCount:0,newVideoCount:0,duplicateCount:0,error:message});
   try{
    if(!request.batches.length){fail('Nenhuma seleção válida para guardar.');return}
    const grouped=new Map<string,{tabIds:Set<string>;videos:BasketLabVideo[]}>();
    for(const batch of request.batches){
     const profile=activeProfiles.find(item=>item.id===batch.profile);
     if(!profile)throw Error('Um destino não está mais ativo no Studio. Nenhuma cesta foi alterada.');
     const group=grouped.get(profile.id)||{tabIds:new Set<string>(),videos:[]};
     group.tabIds.add(batch.tabId);group.videos.push(...batch.videos);grouped.set(profile.id,group);
    }
    const next=[...baskets];let newVideoCount=0,duplicateCount=0,videoCount=0;
    for(const [profileId,group] of grouped){
     const profile=activeProfiles.find(item=>item.id===profileId)!;
     const existing=next.find(item=>item.profile===profileId);
     const existingKeys=new Set((existing?.videos||[]).map(keyOf));
     const incoming=new Map<string,BasketLabVideo>();
     for(const video of group.videos){
      if(!video||typeof video.id!=='string'||!video.id.trim())throw Error('Uma aba contém um vídeo inválido. Nenhuma cesta foi alterada.');
      const key=keyOf(video);
      if(existingKeys.has(key)||incoming.has(key)){duplicateCount++;continue}
      incoming.set(key,video);
     }
     const fresh=[...incoming.values()];
     if((existing?.videos.length||0)+fresh.length>MAX_PER_PROFILE){
      throw Error(`${profile.handle} ultrapassaria o limite de ${MAX_PER_PROFILE} vídeos na cesta. Nenhuma cesta foi alterada.`);
     }
     videoCount+=group.videos.length;
     newVideoCount+=fresh.length;
     const updated:DraftBasket={profile:profileId,handle:profile.handle,name:profile.name||profile.handle,
      videos:[...(existing?.videos||[]),...fresh.map(video=>({...video,savedAt:Date.now()}))],updatedAt:Date.now(),
      processing:existing?.processing||processingFromLegacy(processingMode),viralMode:existing?.viralMode||''};
     const index=next.findIndex(item=>item.profile===profileId);
     if(index>=0)next[index]=updated;else next.push(updated);
    }
    localStorage.setItem(KEY,JSON.stringify(next));
    setBaskets(next);setSavedOk(true);setError('');
    setNotice(`${newVideoCount} vídeo(s) novo(s) guardado(s) em ${grouped.size} cesta(s)${duplicateCount?`; ${duplicateCount} repetido(s) ignorado(s)`:''}. Nenhum fluxo de produção foi iniciado.`);
    onBulkSaved?.({requestId:request.requestId,savedTabIds:[...new Set(request.batches.map(batch=>batch.tabId))],profileCount:grouped.size,videoCount,newVideoCount,duplicateCount});
   }catch(exc){fail((exc as Error).message||'Não foi possível guardar as seleções.');}
  },[bulkSaveRequest?.requestId]);
 const store=()=>{
  if(!activeTarget){setError('Escolha uma conta de destino para estes vídeos.');return}
  if(!eligible.length){setError('Selecione ao menos um vídeo no popup.');return}
  const existing=baskets.find(b=>b.profile===target);
  const keys=new Set((existing?.videos||[]).map(keyOf));
  const fresh=eligible.filter(v=>!keys.has(keyOf(v)));
  if((existing?.videos.length||0)+fresh.length>MAX_PER_PROFILE){
   setError('Limite de '+MAX_PER_PROFILE+' vídeos por conta no laboratório. Remova vídeos antes de adicionar mais.');return;
  }
  const next:DraftBasket={profile:activeTarget.id,handle:activeTarget.handle,name:activeTarget.name||activeTarget.handle,
   videos:[...(existing?.videos||[]),...fresh.map(v=>({...v,savedAt:Date.now()}))],updatedAt:Date.now(),
   processing:existing?.processing||processingFromLegacy(processingMode),viralMode:existing?.viralMode||''};
  const updated=baskets.some(b=>b.profile===target)?baskets.map(b=>b.profile===target?next:b):[...baskets,next];
  try{localStorage.setItem(KEY,JSON.stringify(updated))}catch{
   setError('Espaço insuficiente no navegador. Nenhum vídeo foi salvo.');setSavedOk(false);return;
  }
  setBaskets(updated);
  setDialog(false);
  setNotice(fresh.length?fresh.length+' vídeo(s) guardado(s) em '+activeTarget.handle+'. Pode continuar buscando outro nicho.':'Esses vídeos já estavam guardados nessa conta; não foram duplicados.');
  onSaved(eligible.map(v=>v.id));
 };
 const removeVideo=(profile:string,id:string,network:string)=>{
  setBaskets(curr=>curr.map(b=>b.profile!==profile?b:{...b,videos:b.videos.filter(v=>!(v.id===id&&v.network===network)),updatedAt:Date.now()}).filter(b=>b.videos.length));
 };
 // Draft-only cleanup: save a backup before removing suspicious references.
 // Allow a person to confirm a scene whose generic title lacks niche keywords.
 // Approval is per profile + video + title; it never overrides duration or duplicates.
 const approveTopicVideo=(basket:DraftBasket,video:BasketLabVideo)=>{
  if(producing)return;
  if(!window.confirm('Voce conferiu este video e confirma que pertence ao nicho de '+
   basket.handle+'?'))return;
  const key=qualityApprovalKey(basket.profile,video);
  const next=[...new Set([...approvedQuality,key])].slice(-2000);
  try{localStorage.setItem('wallace-quality-approved-v1',JSON.stringify(next))}
  catch{setError('Nao foi possivel salvar a aprovacao.');return}
  setApprovedQuality(next);
 };
 const saveLongVideoApprovals=(next:string[])=>{
  const bounded=[...new Set(next)].slice(-5000);
  try{localStorage.setItem('wallace-duration-approved-v1',JSON.stringify(bounded))}
  catch{setError('Não foi possível salvar essa escolha neste navegador.');return false}
  setApprovedLongVideos(bounded);setError('');return true;
 };
 const approveSelectedFlags=(kind:'all'|'duration'|'topic')=>{
  if(producing)return;
  const selectedReviews=qualityReviews.filter(review=>selectedForFuture.includes(review.profile));
  const topicKeys=kind==='duration'?[]:[...new Set(selectedReviews.flatMap(review=>review.problems
   .filter(problem=>problem.reasons.some(reason=>reason.startsWith('Assunto nao confirmado')))
   .map(problem=>qualityApprovalKey(review.profile,problem.video))))];
  const durationKeys=kind==='topic'?[]:[...new Set(selectedReviews.flatMap(review=>review.problems
   .filter(problem=>problem.reasons.includes('Acima de 60 segundos'))
   .map(problem=>durationApprovalKey(review.profile,problem.video))))];
  if(!topicKeys.length&&!durationKeys.length)return;
  const affectedVideos=new Set(selectedReviews.flatMap(review=>review.problems
   .filter(problem=>(kind!=='topic'&&problem.reasons.includes('Acima de 60 segundos'))||
    (kind!=='duration'&&problem.reasons.some(reason=>reason.startsWith('Assunto nao confirmado'))))
   .map(problem=>review.profile+'|'+keyOf(problem.video))));
  const label=kind==='duration'?'aceitar '+durationKeys.length+' vídeo(s) acima de 60 segundos':
   kind==='topic'?'aprovar o assunto de '+topicKeys.length+' vídeo(s)':
   'aprovar '+affectedVideos.size+' vídeo(s) sinalizado(s) ('+durationKeys.length+' de duração e '+topicKeys.length+' de assunto)';
  const detail=kind==='duration'? '\n\nDuplicidade, link inválido e assunto não confirmado continuam exigindo revisão.':
   kind==='topic'? '\n\nIsso confirma que cada vídeo pertence ao nicho do perfil. Duração, duplicidade e link inválido continuam exigindo revisão.':
   '\n\nA aprovação cobre apenas duração acima de 60 s e assunto não confirmado. Duplicidade, duração desconhecida e link inválido continuam bloqueados.';
  if(!window.confirm('Confirmar '+label+' nas cestas selecionadas?'+detail+'\n\nNenhuma produção será iniciada agora.'))return;
  const nextQuality=[...new Set([...approvedQuality,...topicKeys])].slice(-2000);
  const nextDurations=[...new Set([...approvedLongVideos,...durationKeys])].slice(-5000);
  const previousQuality=localStorage.getItem('wallace-quality-approved-v1');
  const previousDurations=localStorage.getItem('wallace-duration-approved-v1');
  try{
   if(topicKeys.length)localStorage.setItem('wallace-quality-approved-v1',JSON.stringify(nextQuality));
   if(durationKeys.length)localStorage.setItem('wallace-duration-approved-v1',JSON.stringify(nextDurations));
  }catch{
   try{
    if(topicKeys.length){if(previousQuality===null)localStorage.removeItem('wallace-quality-approved-v1');else localStorage.setItem('wallace-quality-approved-v1',previousQuality)}
    if(durationKeys.length){if(previousDurations===null)localStorage.removeItem('wallace-duration-approved-v1');else localStorage.setItem('wallace-duration-approved-v1',previousDurations)}
   }catch{/* Keep the original storage error visible below. */}
   setError('Não foi possível salvar as aprovações em massa. Nenhum alerta foi liberado.');return;
  }
  if(topicKeys.length)setApprovedQuality(nextQuality);
  if(durationKeys.length)setApprovedLongVideos(nextDurations);
  setError('');setFlowNotice('Aprovação aplicada: '+label+'. Alertas de duplicidade, duração desconhecida e link inválido continuam pendentes.');
 };
 const approveLongVideo=(basket:DraftBasket,video:BasketLabVideo)=>{
  if(producing||typeof video.duration!=='number'||video.duration<=60)return;
  saveLongVideoApprovals([...approvedLongVideos,durationApprovalKey(basket.profile,video)]);
 };
 const revokeLongVideo=(basket:DraftBasket,video:BasketLabVideo)=>{
  if(producing)return;
  const key=durationApprovalKey(basket.profile,video);
  saveLongVideoApprovals(approvedLongVideos.filter(item=>item!==key));
 };
 const cleanSuspiciousDrafts=(basket:DraftBasket)=>{
  if(producing)return;
  const reviewed=reviewBasketQuality(basket,new Set(approvedQuality),approvedDurationSet);
  if(!reviewed.problems.length)return;
  if(!window.confirm('Remover '+reviewed.problems.length+' video(s) sinalizado(s) de '+
   basket.handle+'? O backup sera salvo neste navegador. Isso NAO altera renders ou arquivos da Esteira.'))return;
  const flaggedObjects=new Set(reviewed.problems.map(item=>item.video));
  const now=Date.now();
  const next=baskets.map(b=>b.profile!==basket.profile?b:
   {...b,videos:b.videos.filter(v=>!flaggedObjects.has(v)),updatedAt:now}).filter(b=>b.videos.length);
  try{
   localStorage.setItem('wallace-quality-basket-backup-'+now+'-'+basket.profile,JSON.stringify(baskets));
   localStorage.setItem(KEY,JSON.stringify(next));
  }catch{
   setError('Nao foi possivel salvar o backup. Nenhuma Cesta foi alterada.');return;
  }
  setBaskets(next);setNotice('Revisao aplicada aos rascunhos de '+basket.handle+'. Backup salvo.');
 };
 const clearBasket=(basket:DraftBasket)=>{
  if(!window.confirm('Esvaziar a cesta de '+basket.handle+'? Isso remove somente os rascunhos do navegador, sem tocar em arquivos já baixados.'))return;
  setBaskets(curr=>curr.filter(b=>b.profile!==basket.profile));
  setSelectedForFuture(current=>current.filter(id=>id!==basket.profile));
 };
 const startProduction=async(deliveryMode:'none'|'now'|'schedule'|'review'='none', directOverride=directMlabs)=>{
  const selectedEntries=baskets.filter(b=>selectedForFuture.includes(b.profile)&&b.videos.length>0);
  if(!selectedEntries.length||producing||profileCheckLock.current)return;
  profileCheckLock.current=true;setProfileCheckStatus('loading');
  let currentActiveIds:Set<string>;
  try{
   currentActiveIds=new Set(await fetchActiveProfileIds());
   setActiveProfileIds([...currentActiveIds]);setProfileCheckStatus('ready');
  }catch(e){
   setProfileCheckStatus('error');setError((e as Error).message+' Nenhuma cesta foi alterada.');
   profileCheckLock.current=false;return;
  }
  profileCheckLock.current=false;
  const ignoredEntries=selectedEntries.filter(b=>!currentActiveIds.has(b.profile));
  if(ignoredEntries.length&&!ignoreInactiveAccounts){
   setError(ignoredEntries.length+' conta(s) selecionada(s) não estão ativas no Studio: '+ignoredEntries.map(b=>b.handle).join(', ')+'. Marque “Ignorar contas inativas” ou retire-as da seleção. Nenhuma cesta ou vídeo foi alterado.');
   return;
  }
  let entries=selectedEntries.filter(b=>currentActiveIds.has(b.profile));
  if(!entries.length){setError('Não há contas ativas para iniciar. As cestas e os vídeos continuam guardados.');return;}
  const failures=reviewBasketsQuality(entries,new Set(approvedQuality),approvedDurationSet).map(review=>{
   const basket=entries.find(entry=>entry.profile===review.profile);
   const processing=normalizeProcessing(basket?.processing,basket?.viralMode);
   if(!processing.adjust_duration||(!processing.shorten&&!processing.multiply))return review;
   const problems=review.problems.filter(problem=>!problem.reasons.includes('Acima de 60 segundos'));
   return {...review,problems};
  }).filter(review=>review.problems.length>0);
  if(failures.length){
   const total=failures.reduce((n,b)=>n+b.problems.length,0);
   setExpanded(old=>[...new Set([...old,...failures.map(b=>b.profile)])]);
   setError('Ainda há '+total+' vídeo(s) com pendências em '+failures.length+
    ' cesta(s): duplicidade, link não validado, duração desconhecida ou assunto não confirmado. '+
    'Vídeos acima de 60 s podem ser liberados individualmente ou em grupo no painel. Nenhum envio foi feito.');
   return;
  }
  const amount=entries.reduce((n,b)=>n+b.videos.length,0);
  const approvedLongCount=entries.reduce((sum,b)=>sum+b.videos.filter(video=>
   typeof video.duration==='number'&&video.duration>60&&approvedDurationSet.has(durationApprovalKey(b.profile,video))).length,0);
  const longVideoNotice=approvedLongCount>0?'\n\nVocê liberou '+approvedLongCount+
   ' vídeo(s) acima de 60 segundos. Eles seguirão pelo fluxo normal de edição; esta escolha não altera limites técnicos da mLabs ou da rede e não garante aceitação.':'';
  const manualReview=deliveryMode==='review';
  const direct=deliveryMode==='now'||deliveryMode==='schedule';
  const directRoute=Boolean(directOverride)&&direct&&!manualReview;
  if(directRoute&&entries.some(b=>b.videos.some(v=>typeof v.clipStart==='number'))){
   setError('A Cesta direta envia somente o MP4 original. Remova os cortes selecionados ou use o fluxo completo para editar.');
   return;
  }
  // A confirmed v4 backend cuts long media into <=55s segments before
  // rendering. The auto-pipeline queues only completed MP4 outputs to mLabs.
  if((direct||manualReview)&&entries.some(b=>b.videos.some(v=>typeof v.clipStart==='number'))&&!clipReady){
   setError('O backend não confirmou suporte aos cortes deste lote. Nada foi iniciado.');
   return;
  }
  if(direct&&!directReady){setError('A ligação mLabs está aguardando a ativação segura do backend. Não foi iniciado nenhum envio.');return}
  if(manualReview&&!reviewReady){setError('A revisão persistente do Radar em Lote ainda não está disponível neste backend. Nada foi iniciado.');return}
  const instruction=directRoute
   ? deliveryMode==='now'
     ? 'A Cesta direta vai baixar ou reutilizar o MP4 original e enviar até 5 Reels por conta para publicação imediata, sem Editor, identidade visual ou renderização. A legenda seguirá como texto da publicação.'
     : 'A Cesta direta vai baixar ou reutilizar o MP4 original e agendar os Reels na mLabs, sem Editor, identidade visual ou renderização. A legenda seguirá como texto da publicação.'
   : direct
   ? deliveryMode==='now'
     ? 'A mLabs vai publicar até 5 Reels agora por conta após o render. '+(selectedInstagramProfiles?`Instagram: ${autoInstagramScheduleText} para o restante. `:'')+(selectedFacebookPages?`Páginas do Facebook: até ${facebookDailyLimit} por dia, todas às ${facebookPublishTime}.`:'')
     : 'A mLabs vai agendar os Reels renderizados. '+(selectedInstagramProfiles?`Instagram: ${autoInstagramScheduleText}. `:'')+(selectedFacebookPages?`Páginas do Facebook: até ${facebookDailyLimit} por dia, todas às ${facebookPublishTime}.`:'')
   : manualReview
    ? 'O Studio vai baixar, editar e renderizar os Reels e parar na revisão. Nada será enviado à mLabs até você clicar em “Agendar lote na mLabs” no Preview em Lote.'
    : 'O Studio vai iniciar downloads e renders, mas NÃO vai publicar nada na mLabs.';
  const plannedCutCount=entries.reduce((sum,b)=>sum+b.videos.filter(v=>typeof v.clipStart==='number').length,0);
  const cutInstruction=plannedCutCount>0?'\n\n'+plannedCutCount+
    ' corte(s) de videos longos serao feitos com ate 55 segundos antes do render.'+
    (manualReview?' Os MP4s ficam aguardando sua revisão.':directRoute?' O modo direto não aplica cortes.':direct?' Apenas MP4s renderizados com sucesso seguirao automaticamente para a mLabs.':' Os MP4s ficam no Editor para você encaminhar depois.') :'';
  const editNotice=directRoute
   ? '\n\nCesta direta: edição, headline, PNG, marca-d’água, recorte e filtros não serão aplicados. O MP4 original será preservado; a legenda será metadado da publicação.'
   : '\n\nEdição deste lote: '+(editOptions.cutSegments?'cortes/limite de duração ativos':'vídeos inteiros')+', '+(editOptions.removeBorders?'limpeza de bordas/legendas externas do original ativa':'bordas/legendas externas do original preservadas')+', '+(editOptions.applyHeadline?'headline do Studio ativa':'sem headline do Studio')+', template do perfil mantido.';
  const ignoredNotice=ignoredEntries.length?'\n\n'+ignoredEntries.length+' conta(s) inativa(s) serão ignoradas: '+ignoredEntries.map(b=>b.handle).join(', ')+'. As cestas e os vídeos delas continuarão guardados.':'';
  if(!window.confirm('Confirmar '+entries.length+' conta(s) ativas com '+amount+' vídeos?\n\n'+instruction+
     cutInstruction+editNotice+longVideoNotice+ignoredNotice+(manualReview?'\n\nA Biblioteca e as cestas permanecerão intactas durante a revisão.':directRoute?'\n\nO envio só será considerado concluído depois da confirmação da mLabs.':direct?'\n\nA mLabs poderá agendar ou publicar automaticamente após o render.':'')))return;
  setProducing(true);setError('');setFlowNotice('');
  try{
   const post=async(path:string,body:unknown)=>{
    const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify(body)});
    const result=await r.json();
    if(!r.ok)throw Error(result.error||'Não foi possível iniciar o lote.');
    return result;
   };
   await post('/api/onlypult-flow/import',{baskets:entries.map(b=>({profile:b.profile,videos:b.videos}))});
    const response=await post('/api/onlypult-flow/prepare',{selections:entries.map(b=>{
     const processing=normalizeProcessing(b.processing,b.viralMode);
     return {profile:b.profile,ids:b.videos.map(v=>v.id),viral_mode:processing.adjust_duration?(processing.shorten?'shorten':processing.multiply?'multiply':''):'',viral_config:processing,edit_options:editOptions};
    }),delivery_mode:manualReview?'review':deliveryMode,direct_mlabs:directRoute,schedule_variant:autoScheduleVariant,instagram_daily_limit:autoInstagramLimit,instagram_times:autoInstagramTimes,facebook_daily_limit:facebookDailyLimit,facebook_publish_time:facebookPublishTime});
   const started=(response.flows||[]).filter((r:{ok:boolean})=>r.ok);
   const rejected=(response.flows||[]).filter((r:{ok:boolean})=>!r.ok);
   if(started.length){
     const acceptedEntries=entries.filter(entry=>started.some((record:{profile:string})=>record.profile===entry.profile));
     releaseRadarProductionProfiles(acceptedEntries.map(entry=>entry.profile));
    const acceptedVideoCount=acceptedEntries.reduce((sum,entry)=>sum+entry.videos.length,0);
    if(!manualReview){
     // Existing flows archive accepted baskets; review mode deliberately keeps
     // the original lot and basket items available until the user schedules.
     try{
      const accepted=acceptedEntries.map(entry=>({profile:entry.profile,ids:entry.videos.map(video=>video.id)}));
      const archived=recordAcceptedProduction(localStorage,accepted);
      if(archived){setArchivedLotIds(readArchivedLots(localStorage).map(item=>item.id));setNotice('Lote recebido pela Esteira e arquivado na Biblioteca. Pode ser restaurado em Arquivados.')}
     }catch{setError('A producao iniciou, mas o historico da Biblioteca nao foi atualizado. O lote permanece visivel.')}
     const acceptedIdsByProfile=new Map(acceptedEntries.map(entry=>[entry.profile,new Set(entry.videos.map(video=>video.id))]));
     setBaskets(current=>current.map(b=>{
      const acceptedIds=acceptedIdsByProfile.get(b.profile);
      if(!acceptedIds)return b;
      const remaining=b.videos.filter(video=>!acceptedIds.has(video.id));
      return remaining.length===b.videos.length?b:{...b,videos:remaining,updatedAt:Date.now()};
     }).filter(b=>b.videos.length>0));
    }
     const completionNotice=manualReview
     ? started.length+' conta(s) em preparação; '+acceptedVideoCount+' vídeo(s) continuam guardados na Biblioteca e nas cestas. Ao terminar, os MP4s ficarão no Preview em Lote com o status “Pendente para agendar no mLabs”. Nada será enviado até você clicar em “Agendar lote na mLabs”.'
     : directRoute
     ? started.length+' conta(s) iniciadas; '+acceptedVideoCount+' vídeo(s) originais enviados ao caminho direto e removidos das cestas. Editor e renderização foram pulados; acompanhe a confirmação da mLabs.'
     : direct
     ? started.length+' conta(s) iniciadas; '+acceptedVideoCount+' vídeo(s) aceitos pela Esteira e removidos das cestas. Downloads → Editor → publicação mLabs após os renders.'
      : started.length+' conta(s) enviadas ao mesmo Editor. Após os renders, abra “Levar à Publicação mLabs” para escolher datas, horários, capa e legenda. '+acceptedVideoCount+' vídeo(s) aceitos foram removidos das cestas.';
     setFlowNotice(completionNotice+(ignoredEntries.length?' '+ignoredEntries.length+' conta(s) inativa(s) foram ignoradas. As cestas e vídeos delas continuam guardados.':''));
    if(!direct||manualReview)onPrepareStarted();
    if(!manualReview)setSelectedForFuture(old=>old.filter(id=>!started.some((r:{profile:string})=>r.profile===id)));
    if(direct||manualReview)setDirectDialog(false);
   }
   if(rejected.length)setError(rejected.map((r:{profile:string;error?:string})=>(baskets.find(b=>b.profile===r.profile)?.handle||r.profile)+': '+(r.error||'Não iniciada')).join(' · '));
  }catch(e){setError((e as Error).message)}
  finally{setProducing(false)}
 };
  const closeDrawer=()=>{setDrawer(false);setSelectedForFuture([]);setIgnoreInactiveAccounts(false);setError('');setFlowNotice('')};
 const closeDirectDialog=()=>{setDirectDialog(false);setDirectMlabs(false);setSelectedForFuture([]);setIgnoreInactiveAccounts(false);setError('');setFlowNotice('')};
 const goOverview=()=>{closeDirectDialog();closeDrawer();onGoOverview()};
 const inactiveAccountsPanel=inactiveSelectedEntries.length>0?<div className="cestaslab-inactive-accounts" role="alert">
  <strong>{inactiveSelectedEntries.length} conta(s) estão inativas ou sem acesso mLabs válido</strong>
  <ul>{inactiveSelectedEntries.slice(0,6).map(entry=>{const profile=activeProfiles.find(item=>item.id===entry.profile);const reason=profile?getMlabsAccessIssue(profile,mlabsAccessStatus).reason:'';return <li key={entry.profile}><span>{entry.handle}{reason&&<small> · {reason}</small>}</span><button type="button" disabled={producing} onClick={()=>setSelectedForFuture(current=>current.filter(id=>id!==entry.profile))}>Retirar desta produção</button></li>})}</ul>
  {inactiveSelectedEntries.length>6&&<small>e mais {inactiveSelectedEntries.length-6} conta(s).</small>}
  {activeSelectedEntries.length>0&&<label><input type="checkbox" checked={ignoreInactiveAccounts} disabled={producing} onChange={event=>setIgnoreInactiveAccounts(event.target.checked)}/> Ignorar as contas bloqueadas e continuar com {activeSelectedEntries.length} conta(s) apta(s)</label>}
  <button type="button" className="cestaslab-inactive-remove-all" disabled={producing} onClick={()=>{const ids=new Set(inactiveSelectedEntries.map(entry=>entry.profile));setSelectedForFuture(current=>current.filter(id=>!ids.has(id)));setIgnoreInactiveAccounts(false)}}>Retirar todas as inativas da seleção</button>
  <small>Isso só as tira deste envio. As cestas, os vídeos e a agenda já registrada continuam salvos.</small>
 </div>:null;
 useEffect(()=>{
  if(!drawer&&!dialog&&!directDialog&&!lotsOpen)return;
  const onKey=(event:KeyboardEvent)=>{
   if(event.key!=='Escape'||producing||importing||autoBusy)return;
   if(lotsOpen){setLotsOpen(false);return}
   if(directDialog){closeDirectDialog();return}
   if(dialog){setDialog(false);return}
   closeDrawer();
  };
  window.addEventListener('keydown',onKey);
  return()=>window.removeEventListener('keydown',onKey);
 },[drawer,dialog,directDialog,lotsOpen,producing,importing,autoBusy]);
 const clearAllBaskets=()=>{
  if(producing||!baskets.length)return;
  const amount=baskets.reduce((sum,b)=>sum+b.videos.length,0);
  if(!window.confirm('Esvaziar TODAS as '+baskets.length+' cestas e remover '+amount+' vídeo(s) guardado(s) neste navegador?\n\nEssa ação não pode ser desfeita neste navegador. NÃO apaga os MP4s, históricos da Esteira, nem agendamentos mLabs.'))return;
  try{localStorage.setItem(KEY,'[]')}
  catch{setError('Não foi possível limpar o armazenamento. As cestas foram mantidas.');return}
  setBaskets([]);setSelectedForFuture([]);setExpanded([]);setError('');setFlowNotice('');
  setNotice('Todas as cestas locais foram esvaziadas. Nenhum MP4 ou agendamento foi apagado.');
 };
 const selectAll=()=>setSelectedForFuture(baskets.map(b=>b.profile));
 const profileEntry=(profile:BasketLabProfile)=>{
  setTarget(profile.id);setNeedle(profile.handle);setError('');
 };
 const openForMore=(b:DraftBasket)=>{
  const p=activeProfiles.find(p=>p.id===b.profile);
  if(p)onChooseProfile(p);
  setDrawer(false);
  setNotice('Destino definido: '+b.handle+'. Continue pesquisando e selecione os próximos vídeos.');
 };
 return <section className="cestaslab" aria-label="Cestas Inteligentes LAB">
  <div className="cestaslab-toolbar">
   <div><span className="cestaslab-kicker"><Layers3 size={13}/> Cestas Inteligentes · LAB</span><strong>Separe seus vídeos por perfil enquanto continua pesquisando</strong><small>Guardar é só organizar a seleção — não baixa, renderiza ou publica.</small></div>
   <div className="cestaslab-buttons">
    <button type="button" className="cestaslab-open" onClick={()=>{setDrawer(true);setNotice('');setError('')}}><FolderOpen size={15}/> Minhas cestas <b>{baskets.length}</b>{count>0&&<span>{count} vídeos</span>}</button>
    <button type="button" className="cestaslab-open cestaslab-import" disabled={importing||producing} onClick={()=>void openLots()}><FileUp size={15}/> Importar lote <ChevronDown size={13}/></button>
    <button type="button" className="cestaslab-save" disabled={!videos.length} onClick={openSave}><BookmarkPlus size={16}/> Guardar {videos.length?videos.length+' selecionados':'seleção'} <ChevronDown size={14}/></button>
   </div>
  </div>
  {notice&&<div className="cestaslab-notice" role="status"><Check size={14}/><span>{notice}</span><button type="button" aria-label="Fechar aviso" onClick={()=>setNotice('')}><X size={14}/></button></div>}
  {flowNotice&&<div className="cestaslab-notice" role="status"><Check size={14}/>{flowNotice}</div>}
  {(error||!savedOk)&&!drawer&&!dialog&&!directDialog&&!lotsOpen&&<div className="cestaslab-warning" role="alert">{error||'Erro ao salvar as Cestas.'}</div>}
  {lotsOpen&&createPortal(<div className="cestaslab-overlay" role="presentation" onMouseDown={e=>{if(e.currentTarget===e.target&&!importing&&!autoBusy)setLotsOpen(false)}}>
   <div className="cestaslab-dialog cestaslab-lots-dialog" role="dialog" aria-modal="true" aria-label="Importar lote">
    <div className="cestaslab-dialog-head">
     <div><span className="cestaslab-kicker"><Layers3 size={13}/> Biblioteca de lotes</span>
      <h3>{autoTab?'Criar lote automático':'Biblioteca de lotes'}</h3><p>{autoTab?'Encontre perfis elegíveis e prepare vídeos curtos para revisar.':'Seus lotes preparados ficam aqui para você revisar e carregar nas Cestas.'}</p></div>
     <button type="button" className="cestaslab-icon" disabled={importing||autoBusy} aria-label="Fechar biblioteca" onClick={()=>setLotsOpen(false)}><X size={19}/></button>
    </div>
    <div className="cestaslab-lots-tabs">
     <button type="button" className={!autoTab?'active':''} disabled={autoBusy} onClick={()=>{setAutoTab(false);setError('')}}><FolderOpen size={15}/> Biblioteca</button>
     <button type="button" className={autoTab?'active':''} disabled={autoBusy} onClick={()=>{setAutoTab(true);setError('')}}><Sparkles size={15}/> Criar automaticamente</button>
    </div>
    {!autoTab&&<div className="cestaslab-lots-list">
     <div className="cestaslab-lots-manage">
      <span>{showArchivedLots?'Arquivados':'Pendentes'}</span>
      <button type="button" disabled={importing||lotsLoading} onClick={()=>{
       const next=!showArchivedLots;
       setShowArchivedLots(next);
       setChosenLot(lots.find(lot=>archivedLotIds.includes(lot.id)===next)?.id||'');
      }}>{showArchivedLots?'Ver pendentes':'Arquivados ('+archivedLotIds.length+')'}</button>
     </div>
     {lotsLoading&&<div className="cestaslab-lots-loading">Carregando lotes...</div>}
     {!lotsLoading&&!lots.some(lot=>archivedLotIds.includes(lot.id)===showArchivedLots)&&
      <div className="cestaslab-lots-loading">{showArchivedLots?'Nenhum lote arquivado.':'Nenhum lote pendente.'}</div>}
     {!lotsLoading&&lots.filter(lot=>archivedLotIds.includes(lot.id)===showArchivedLots).map(lot=><button type="button" key={lot.id} className={'cestaslab-lot-option'+(chosenLot===lot.id?' selected':'')} aria-pressed={chosenLot===lot.id} disabled={importing} onClick={()=>setChosenLot(lot.id)}>
      <span className="cestaslab-lot-icon"><FolderOpen size={17}/></span>
      <span className="cestaslab-lot-content"><strong>{lot.title}</strong><small>{lot.description}</small><small>{lot.profiles} perfis · {lot.videos} vídeos</small></span>
      <span className="cestaslab-lot-check">{chosenLot===lot.id&&<Check size={17}/>}</span>
     </button>)}
     {!lotsLoading&&chosenLot&&lots.some(lot=>lot.id===chosenLot)&&
      <div className="cestaslab-lots-foot">
       <button type="button" disabled={importing} onClick={()=>{
        if(showArchivedLots){
         try{
          setArchivedLot(localStorage,chosenLot,false);
          const next=readArchivedLots(localStorage).map(item=>item.id);
          setArchivedLotIds(next);
          setChosenLot(lots.find(lot=>lot.id!==chosenLot&&next.includes(lot.id))?.id||'');
         }catch{setError('Nao foi possivel restaurar o lote.')}
        }else{
         if(!window.confirm('Arquivar este lote? Ele ficara oculto da lista principal, mas podera ser restaurado. Isso nao remove Cestas nem interrompe producoes.'))return;
         try{
          setArchivedLot(localStorage,chosenLot);
          const next=readArchivedLots(localStorage).map(item=>item.id);
          setArchivedLotIds(next);
          setChosenLot(lots.find(lot=>lot.id!==chosenLot&&!next.includes(lot.id))?.id||'');
         }catch{setError('Nao foi possivel arquivar o lote.')}
        }
       }}>{showArchivedLots?'Restaurar selecionado':'Arquivar selecionado'}</button>
      </div>}
    </div>}
    {autoTab&&<div className="cestaslab-auto-form">
     <fieldset className="cestaslab-auto-modes" disabled={autoBusy}>
      <legend>Quais perfis procurar?</legend>
      {([
       ['otherDays','Com Reels em outros dias, mas livres na data'],
       ['noSelectedDay','Todos os perfis livres na data'],
       ['noSchedulePeriod','Sem Reels durante um período'],
      ] as const).map(([value,title])=>
       <label key={value} className={'cestaslab-auto-choice'+(autoMode===value?' selected':'')}>
        <input type="radio" name="cestaslab-auto-mode" value={value}
         checked={autoMode===value} onChange={()=>setAutoMode(value)}/>
        <span>{title}</span>
       </label>)}
     </fieldset>
     <div className={'cestaslab-auto-date-fields'+(autoMode==='noSchedulePeriod'?' is-range':'')}>
      <label className="cestaslab-auto-label">{autoMode==='noSchedulePeriod'?'Data inicial':'Data desejada'}
       <input type="date" value={autoTargetDay} min={afterDays(1)} max={afterDays(90)}
        disabled={autoBusy} onChange={e=>{
         const value=e.target.value;setAutoTargetDay(value);if(value>autoThrough)setAutoThrough(value);
        }}/>
      </label>
      {autoMode==='noSchedulePeriod'&&
       <label className="cestaslab-auto-label">Data final
        <input type="date" value={autoThrough} min={autoTargetDay} max={afterDays(90)}
         disabled={autoBusy} onChange={e=>setAutoThrough(e.target.value)}/>
       </label>}
     </div>
     <div className="cestaslab-auto-fields">
      <label className="cestaslab-auto-label">Perfis
       <select value={autoProfiles} disabled={autoBusy} onChange={e=>setAutoProfiles(Number(e.target.value))}>
        <option value={5}>5 perfis</option><option value={10}>10 perfis</option>
       </select>
      </label>
      <label className="cestaslab-auto-label">Vídeos por perfil
       <select value={autoCount} disabled={autoBusy} onChange={e=>setAutoCount(Number(e.target.value))}>
        <option value={5}>5 vídeos</option><option value={10}>10 vídeos</option>
       </select>
      </label>
     </div>
     <p className="cestaslab-auto-description">Consulta a agenda da mLabs e busca vídeos no Kwai de até 60 segundos. Contas já em produção são ignoradas.</p>
     {autoBusy&&<div className="cestaslab-auto-progress" role="status"><span className="cestaslab-auto-spinner"/>{autoProgress}</div>}
    </div>}
    <div className="cestaslab-lots-hint"><ShieldCheck size={16}/><span>{autoTab?'O lote será salvo na Biblioteca deste navegador. Criar ou carregar um lote apenas organiza as Cestas: não inicia downloads, produção, renderização nem publicação.':'Ao substituir as Cestas, a seleção anterior será salva em um backup deste navegador.'}</span></div>
    {error&&<div className="cestaslab-warning" role="alert">{error}</div>}
    <div className="cestaslab-dialog-actions">
     {autoBusy?<button type="button" className="cestaslab-secondary" onClick={()=>autoCancel.current?.abort()}>Cancelar busca</button>:
      <button type="button" className="cestaslab-secondary" disabled={importing} onClick={()=>setLotsOpen(false)}>Fechar</button>}
     {autoTab?
      <button type="button" className="cestaslab-save" disabled={autoBusy||lotsLoading||!autoTargetDay||(autoMode==='noSchedulePeriod'&&!autoThrough)} onClick={()=>void generateLot()}><Sparkles size={15}/>{autoBusy?'Criando lote...':'Criar lote'}</button>:
      <button type="button" className="cestaslab-save" disabled={importing||lotsLoading||showArchivedLots||!lots.some(l=>l.id===chosenLot&&!archivedLotIds.includes(l.id))} onClick={()=>{const lot=lots.find(l=>l.id===chosenLot);if(lot)void importPreparedSelection(lot)}}><FileUp size={15}/>{importing?'Importando...':'Carregar lote selecionado'}</button>}
    </div>
   </div>
  </div>,document.body)}
  {dialog&&createPortal(<div className="cestaslab-overlay" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)setDialog(false)}}>
   <div className="cestaslab-dialog" role="dialog" aria-modal="true" aria-label="Guardar vídeos por perfil">
    <div className="cestaslab-dialog-head"><div><span className="cestaslab-kicker"><BookmarkPlus size={13}/> Seleção da busca</span><h3>Guardar {eligible.length} vídeo(s) em uma conta</h3><p>Escolha o perfil, confira os vídeos e volte à busca quando quiser.</p></div><button className="cestaslab-icon" type="button" onClick={()=>setDialog(false)} aria-label="Fechar popup"><X size={19}/></button></div>
    <div className="cestaslab-target">
     <label>Conta de destino</label>
     <div className="cestaslab-search"><Search size={15}/><input aria-label="Buscar conta para guardar" value={needle} onChange={e=>{setNeedle(e.target.value);setTarget('')}} placeholder="Buscar @ ou nome"/></div>
     {activeTarget&&<div className="cestaslab-chosen"><Check size={14}/> {activeTarget.handle} <button type="button" onClick={()=>{setTarget('');setNeedle('')}}>Trocar</button></div>}
     {!activeTarget&&<div className="cestaslab-profile-list">{visibleProfiles.map(p=><button type="button" key={p.id} onClick={()=>profileEntry(p)}><span className="cestaslab-avatar">{p.handle.replace(/^@/,'').slice(0,1).toUpperCase()}</span><span><strong>{p.handle}</strong><small>{p.name||'Perfil do Studio'}</small></span><Check size={13}/></button>)}{!visibleProfiles.length&&<small>Nenhuma conta encontrada.</small>}</div>}
    </div>
    <div className="cestaslab-selected-head"><strong>{eligible.length} de {videos.length} incluído(s)</strong>{duplicateCount>0&&<small>{duplicateCount} já salvo(s) neste perfil — sem duplicar</small>}</div>
    <div className="cestaslab-selected-list">
     {videos.map((v,i)=>{const included=!excluded.includes(keyOf(v));return <div key={keyOf(v)} className={'cestaslab-selected-video '+(!included?'excluded':'')}>
      <span className="cestaslab-video-icon"><Film size={16}/><b>{i+1}</b></span>
      <div><strong title={v.title}>{v.title||'Vídeo sem título'}</strong><small>{v.network} · {v.author||'Perfil'} · {label(v.views)} views</small></div>
      <button type="button" onClick={()=>setExcluded(curr=>included?[...curr,keyOf(v)]:curr.filter(x=>x!==keyOf(v)))} aria-label={(included?'Retirar':'Incluir')+' vídeo '+(i+1)}>{included?<Check size={15}/>:<Minus size={15}/>}</button>
     </div>})}
    </div>
    {error&&<div role="alert" className="cestaslab-warning">{error}</div>}
    <div className="cestaslab-dialog-actions"><button className="cestaslab-secondary" onClick={()=>setDialog(false)}>Cancelar</button><button className="cestaslab-save" disabled={!eligible.length||!activeTarget} onClick={store}><BookmarkPlus size={15}/> Guardar e continuar buscando</button></div>
   </div>
  </div>,document.body)}
  {directDialog&&createPortal(<div className="cestaslab-overlay cestaslab-direct-overlay" role="presentation" onMouseDown={e=>{if(e.currentTarget===e.target&&!producing)closeDirectDialog()}}>
   <div role="dialog" aria-modal="true" aria-label={directMode==='review'?'Preparar lote para revisão':'Preparar publicação mLabs'} className="cestaslab-dialog cestaslab-direct-dialog">
    <div className="cestaslab-dialog-head"><div><span className="cestaslab-kicker">{directMode==='review'?<><Layers3 size={13}/> Radar em Lote</>:<><Send size={13}/> Destino mLabs</>}</span><h3>{directMode==='review'?'Preparar para revisão':'Publicação mLabs'}</h3><p>{selectedProductionEntries.length} cestas selecionadas · {includedTotal} vídeos{inactiveSelectedEntries.length?` · ${inactiveSelectedEntries.length} inativa(s)`:''}</p></div><button type="button" disabled={producing} className="cestaslab-icon" aria-label="Fechar preparação" onClick={()=>closeDirectDialog()}><X size={19}/></button></div>
    {profileCheckStatus==='loading'&&<p className="cestaslab-account-check" role="status">Conferindo quais contas continuam ativas no Studio…</p>}
    {profileCheckStatus==='error'&&<p className="cestaslab-account-check error" role="status">Não consegui atualizar a lista de contas. Tente confirmar novamente; nada será iniciado sem a conferência.</p>}
    {inactiveAccountsPanel}
    <div className="cestaslab-publish-options" role="radiogroup" aria-label="Modo de preparação do lote">
     <label className={!directMlabs?'active':''}><input type="radio" checked={!directMlabs} onChange={()=>setDirectMlabs(false)}/><div><strong>Fluxo completo: baixar → editar → renderizar</strong><small>Mantém o fluxo atual do Studio, com template, headline, cortes e revisão opcional.</small></div></label>
     <label className={directMlabs?'active':''}><input type="radio" checked={directMlabs} onChange={()=>{setDirectMlabs(true);if(directMode==='review')setDirectMode('schedule')}}/><div><strong>Cesta direta → mLabs (sem editar/renderizar)</strong><small>Usa o MP4 original e envia a legenda como texto da publicação. Nenhum job do Editor ou FFmpeg de render é criado.</small></div></label>
    </div>
    {!directMlabs&&<BatchEditOptions value={editOptions} onChange={setEditOptions} disabled={producing}/>} 
    <div className="cestaslab-publish-options" role="radiogroup" aria-label={directMlabs?'Destino do MP4 original':'Como publicar depois do render'}>
     <label className={directMode==='now'?'active':''}><input type="radio" checked={directMode==='now'} onChange={()=>setDirectMode('now')}/><div><strong>Publicar até 5 agora por conta</strong><small>{directMlabs?'Depois do download/validação, envia o MP4 original.':'Após o render, até 5 vão para publicação imediata. Os restantes seguem a distribuição escolhida abaixo.'}</small></div></label>
     <label className={directMode==='schedule'?'active':''}><input type="radio" checked={directMode==='schedule'} onChange={()=>setDirectMode('schedule')}/><div><strong>Agendar todos na mLabs</strong><small>{directMlabs?'Depois do download/validação, consulta as vagas e agenda o MP4 original.':'Após o render, agendar nos próximos dias livres conforme a distribuição escolhida abaixo.'}</small></div></label>
     {!directMlabs&&<label className={directMode==='review'?'active':''}><input type="radio" checked={directMode==='review'} onChange={()=>setDirectMode('review')}/><div><strong>Preparar e revisar antes de agendar</strong><small>Baixa, edita e renderiza, mas para no Preview em Lote. Só entra na fila da mLabs quando você clicar em “Agendar lote na mLabs”.</small></div></label>}
    </div>
    {selectedInstagramProfiles>0&&<section className="cestaslab-auto-schedule" aria-label="Distribuição do Instagram">
     <div className="cestaslab-auto-schedule-head"><strong>Distribuição do Instagram</strong><small>Aplica-se aos {selectedInstagramProfiles} perfil(is) Instagram selecionado(s).</small></div>
     <div className="cestaslab-auto-schedule-modes" role="radiogroup" aria-label="Ritmo de agendamento do Instagram">
      <label className={autoScheduleVariant==='standard'?'active':''}><input type="radio" checked={autoScheduleVariant==='standard'} disabled={producing} onChange={()=>setAutoScheduleVariant('standard')}/><span><strong>5 por dia</strong><small>Um horário diário.</small></span></label>
      <label className={autoScheduleVariant==='daynight'?'active':''}><input type="radio" checked={autoScheduleVariant==='daynight'} disabled={producing} onChange={()=>setAutoScheduleVariant('daynight')}/><span><strong>Dia e noite</strong><small>5 em cada horário · até 10/dia.</small></span></label>
      <label className={autoScheduleVariant==='five_slots'?'active':''}><input type="radio" checked={autoScheduleVariant==='five_slots'} disabled={producing} onChange={()=>setAutoScheduleVariant('five_slots')}/><span><strong>5 em cada horário</strong><small>5 horários · até 25/dia.</small></span></label>
      <label className={autoScheduleVariant==='custom'?'active':''}><input type="radio" checked={autoScheduleVariant==='custom'} disabled={producing} onChange={()=>setAutoScheduleVariant('custom')}/><span><strong>Personalizado</strong><small>Defina o limite e os horários.</small></span></label>
     </div>
     {autoScheduleVariant==='custom'&&<label className="cestaslab-facebook-limit cestaslab-instagram-limit">Limite diário por perfil Instagram<input aria-label="Limite diário do Instagram" type="number" min={1} max={25} step={1} value={autoInstagramDailyLimit} disabled={producing} onChange={event=>setAutoInstagramDailyLimit(Math.max(1,Math.min(25,Math.floor(Number(event.target.value)||1))))}/><small>Máximo do Studio: 25 Reels por perfil ao dia. A mLabs ainda confirma as vagas reais.</small></label>}
     <div className="cestaslab-auto-schedule-times">
      <strong>Horários</strong>
      <div>
       {(autoScheduleVariant==='standard'?[0]:autoScheduleVariant==='daynight'?[0,1]:[0,1,2,3,4]).map(index=>{
        const dayNight=autoScheduleVariant==='daynight';
        const value=dayNight?autoDayNightSlots[index]:autoInstagramSlots[index];
        return <label key={`${autoScheduleVariant}-${index}`}><span>{autoScheduleVariant==='daynight'?(index===0?'Dia':'Noite'):`Horário ${index+1}`}</span><input type="time" value={value} disabled={producing} onChange={event=>dayNight?setAutoDayNightSlots(old=>old.map((time,i)=>i===index?event.target.value:time)):setAutoInstagramSlots(old=>old.map((time,i)=>i===index?event.target.value:time))}/></label>;
       })}
      </div>
      <small>{autoScheduleVariant==='custom'?`Os ${autoInstagramDailyLimit} horários diários serão distribuídos em sequência entre os horários definidos.`:autoScheduleVariant==='five_slots'?'Até 5 Reels serão colocados em cada horário, respeitando o limite diário do Studio.':autoScheduleVariant==='daynight'?'Até 5 Reels no horário diurno e 5 no noturno.':'Os Reels restantes seguem neste horário nos próximos dias livres.'}</small>
     </div>
    </section>}
    {selectedFacebookPages>0&&<label className="cestaslab-facebook-limit">Limite diário para as {selectedFacebookPages} Página(s) selecionada(s)<input type="number" min={1} max={30} step={1} value={facebookDailyLimit} disabled={producing} onChange={event=>setFacebookDailyLimit(Math.max(1,Math.min(30,Math.floor(Number(event.target.value)||1))))}/><small>Instagram mantém seu limite. A Página respeita as vagas reais da agenda mLabs.</small></label>}
    {selectedFacebookPages>0&&<label className="cestaslab-facebook-limit">Horário único de todos os Reels por dia (Facebook)<input aria-label="Horário único de todos os Reels no Facebook" type="time" value={facebookPublishTime} disabled={producing} onChange={event=>setFacebookPublishTime(event.target.value)}/><small>Se enviar 10 Reels com limite de 10 por dia, todos ficam às {facebookPublishTime || '09:00'} no dia escolhido. Se houver mais, repete esse mesmo horário nos próximos dias disponíveis.</small></label>}
    <div className="cestaslab-publish-warning"><ShieldCheck size={18}/><span>{directMode==='review'?<><strong>Nenhum envio automático à mLabs.</strong> Após a confirmação, o Studio baixa, edita e renderiza. Os vídeos e as cestas originais ficam preservados; confira os MP4s no Preview em Lote e só então clique em “Agendar lote na mLabs”.</>:<><strong>Isso é uma automação real.</strong> Após a confirmação, o Studio começará os downloads e renders, e a mLabs poderá publicar ou agendar automaticamente depois. O sistema verificará as vagas da mLabs; não use esta opção se já houver esses Reels agendados.</>}</span></div>
    {includedPlannedCuts>0&&<div className="cestaslab-notice" role="status"><ShieldCheck size={16}/><span><strong>{includedPlannedCuts} cortes automaticos de ate 55 segundos.</strong> Os videos longos serao recortados antes do render. {directMode==='review'?'Os Reels renderizados ficarão aguardando revisão; itens com falha serão sinalizados.': 'Apenas os Reels com render concluido seguirao automaticamente para a mLabs; itens com falha nao serao enviados.'}</span></div>}
    {error&&<div className="cestaslab-warning" role="alert">{error}</div>}
    <div className="cestaslab-dialog-actions"><button type="button" className="cestaslab-secondary" disabled={producing} onClick={()=>closeDirectDialog()}>Cancelar</button><button type="button" className="cestaslab-to-mlabs" disabled={producing||profileCheckStatus==='loading'||!activeIncludedTotal||inactiveSelectedEntries.length>0&&!ignoreInactiveAccounts||directMode==='review'&&!reviewReady} onClick={()=>void startProduction(directMode)}><Send size={15}/> {producing?'Preparando…':ignoreInactiveAccounts&&inactiveSelectedEntries.length?'Continuar com '+activeSelectedEntries.length+' contas ativas':directMode==='review'?'Iniciar preparação para revisão':'Confirmar produção e mLabs'}</button></div>
   </div>
  </div>,document.body)}
  {drawer&&createPortal(<div className="cestaslab-overlay" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)closeDrawer()}}>
   <div className="cestaslab-drawer" role="dialog" aria-modal="true" aria-label="Minhas cestas de produção">
    <div className="cestaslab-dialog-head"><div><span className="cestaslab-kicker"><Layers3 size={13}/> Painel de coleta</span><h3>Cestas por perfil</h3><p>{baskets.length} contas · {count} referências de vídeos guardadas</p></div><button className="cestaslab-icon" onClick={closeDrawer} aria-label="Fechar cestas"><X size={19}/></button></div>
    <div className="cestaslab-navigate"><button type="button" onClick={goOverview}><ArrowLeft size={15}/> Voltar à Visão Geral e escolher perfis</button><small>As cestas ficam guardadas. Nada será enviado.</small></div>
    <details className="cestaslab-drawer-guide">
     <summary><ShieldCheck size={16}/><span>Vídeos salvos neste navegador · <strong>nenhuma publicação automática</strong></span><ChevronDown size={15} className="cestaslab-guide-chevron"/></summary>
     <p>Quando a Esteira confirma o recebimento, os vídeos aceitos saem destas cestas porque a produção já mantém sua própria cópia. Perfis recusados permanecem guardados. O lote fica na Biblioteca para restauração; a opção Esteira não publica nada automaticamente.</p>
    </details>
    <div className="cestaslab-drawer-main">
     {profileCheckStatus==='loading'&&<p className="cestaslab-account-check" role="status">Conferindo quais contas continuam ativas no Studio…</p>}
     {profileCheckStatus==='error'&&<p className="cestaslab-account-check error" role="status">Não consegui atualizar a lista de contas. A preparação ficará bloqueada até a conferência.</p>}
     {inactiveAccountsPanel}
    {qualityProblemCount>0&&
      <div className="cestaslab-quality-warning" role="status">
      <ShieldCheck size={16}/>
       <span><strong>{qualityProblemCount} alerta(s) nas cestas</strong> As ações em massa abaixo valem para as cestas selecionadas. Você pode aceitar todas as durações acima de 60 s e aprovar os assuntos sinalizados; duplicidades, duração desconhecida e links inválidos continuam bloqueados.</span>
      <div className="cestaslab-quality-actions">
       {selectedReviewableVideoCount>0&&<button type="button" className="cestaslab-quality-bulk" disabled={producing} onClick={()=>approveSelectedFlags('all')}>Aprovar sinalizados ({selectedReviewableVideoCount})</button>}
       {selectedLongDurationReviewCount>0&&<button type="button" className="cestaslab-quality-bulk" disabled={producing} onClick={()=>approveSelectedFlags('duration')}>Aceitar tudo &gt;60 s ({selectedLongDurationReviewCount})</button>}
       {selectedTopicApprovalKeys.length>0&&<button type="button" className="cestaslab-quality-bulk" disabled={producing} onClick={()=>approveSelectedFlags('topic')}>Aprovar assuntos ({selectedTopicApprovalKeys.length})</button>}
       <button type="button" onClick={()=>setExpanded(old=>[...new Set([...old,...qualityReviews.map(v=>v.profile)])])}>Ver alertas</button>
      </div>
     </div>}
    {baskets.length>0&&<div className="cestaslab-drawer-actions"><button onClick={selectAll}>Selecionar todas</button><button onClick={()=>{setSelectedForFuture([]);setError("");setFlowNotice("")}}>Limpar seleção</button><button type="button" className="cestaslab-clear-all" disabled={producing} onClick={clearAllBaskets}><Trash2 size={13}/> Esvaziar todas as cestas</button></div>}
    {selectedForFuture.length>0&&<div className="cestaslab-bulk-config"><strong>Configuração em massa · {selectedForFuture.length} selecionada(s)</strong><div><select value={bulkAction} disabled={producing} onChange={e=>setBulkAction(e.target.value)} aria-label="Escolher configuração em massa"><option value="">Escolha uma alteração…</option><option value="preset-original">Preset Original</option><option value="preset-instagram">Preset Instagram recomendado</option><option value="shorten-on">Ativar Encurtador</option><option value="shorten-off">Desativar Encurtador</option><option value="multiply-on">Ativar Multiplicador</option><option value="multiply-off">Desativar Multiplicador</option><option value="reset">Restaurar configuração original</option></select><button type="button" disabled={producing||!bulkAction} onClick={applyBulkAction}>Aplicar</button></div><small>Aplica somente a alteração escolhida. Cada produção iniciada mantém uma cópia das configurações recebidas.</small></div>}
    {error&&<div className="cestaslab-warning" role="alert">{error}</div>}
    {flowNotice&&<div className="cestaslab-notice" role="status">{flowNotice}</div>}
    <div className="cestaslab-baskets">
     {baskets.map(b=>{const expandedBasket=expanded.includes(b.profile),marked=selectedForFuture.includes(b.profile),flagged=problemsByProfile.get(b.profile)||[],processing=normalizeProcessing(b.processing,b.viralMode);return <article className={'cestaslab-basket'+(marked?' is-selected':'')} key={b.profile}>
      <div className="cestaslab-basket-head"><label><input type="checkbox" checked={marked} onChange={e=>setSelectedForFuture(curr=>e.target.checked?[...new Set([...curr,b.profile])]:curr.filter(x=>x!==b.profile))} aria-label={'Selecionar cesta '+b.handle}/><span className="cestaslab-avatar">{b.handle.replace(/^@/,'').slice(0,1).toUpperCase()}</span><span><strong>{b.handle}</strong><small>{b.videos.length} vídeos guardados · {b.name}</small><small className="cestaslab-processing-tag">{processing.preset==='instagram'?'Instagram recomendado · '+processing.minimum+'–'+processing.maximum+' s':processing.preset==='custom'?'Personalizado · até '+processing.maximum+' s': 'Original · duração preservada'}{processing.shorten?' · Encurtador':processing.multiply?' · Multiplicador':''}</small>{flagged.length>0&&<small className="cestaslab-quality-inline">{flagged.length} sinalizado(s) para revisao</small>}</span></label><button type="button" title="Ver vídeos e controles da cesta" aria-label={'Expandir cesta '+b.handle} onClick={()=>setExpanded(curr=>expandedBasket?curr.filter(x=>x!==b.profile):[...curr,b.profile])}>{expandedBasket?<ChevronUp size={16}/>:<ChevronDown size={16}/>}</button></div>
      {expandedBasket&&<div className="cestaslab-processing" aria-label={'Controle avançado de vídeos de '+b.handle}><div className="cestaslab-processing-title"><strong>Controle avançado de vídeos</strong><small>Vale para as próximas produções desta cesta.</small></div><label>Preset<select disabled={producing} value={processing.preset} onChange={e=>{const preset=e.target.value as BasketProcessing['preset'];updateProcessing(b.profile,preset==='original'?{preset,adjust_duration:false,shorten:false,multiply:false}:preset==='instagram'?{preset,adjust_duration:true,minimum:30,maximum:45,target:38}:{preset})}}><option value="original">Original · manter duração</option><option value="instagram">Instagram recomendado · 30–45 s</option><option value="custom">Personalizado</option></select></label><label className="cestaslab-processing-check"><input type="checkbox" disabled={producing||processing.preset==='original'} checked={processing.adjust_duration} onChange={e=>updateProcessing(b.profile,{adjust_duration:e.target.checked})}/>Ativar ajuste de duração</label><div className="cestaslab-duration-fields"><label>Mínima (s)<input type="number" min="1" max="600" disabled={producing} value={processing.minimum} onChange={e=>updateProcessing(b.profile,{preset:'custom',minimum:Number(e.target.value)||1})}/></label><label>Máxima (s)<input type="number" min="1" max="600" disabled={producing} value={processing.maximum} onChange={e=>updateProcessing(b.profile,{preset:'custom',maximum:Number(e.target.value)||1})}/></label><label>Alvo (s)<input type="number" min="1" max="600" disabled={producing} value={processing.target} onChange={e=>updateProcessing(b.profile,{preset:'custom',target:Number(e.target.value)||1})}/></label></div><div className="cestaslab-processing-toggles"><label><input type="checkbox" disabled={producing||!processing.adjust_duration||processing.preset==='original'} checked={processing.shorten} onChange={e=>updateProcessing(b.profile,{shorten:e.target.checked})}/>Encurtador</label><label><input type="checkbox" disabled={producing||!processing.adjust_duration||processing.preset==='original'} checked={processing.multiply} onChange={e=>updateProcessing(b.profile,{multiply:e.target.checked})}/>Multiplicador <small>desativado por padrão</small></label></div><div className="cestaslab-processing-toggles"><label><input type="checkbox" checked={processing.preserve_short} disabled/>Preservar vídeo curto</label><label><input type="checkbox" disabled={producing} checked={processing.preserve_audio} onChange={e=>updateProcessing(b.profile,{preserve_audio:e.target.checked})}/>Preservar áudio original</label><label><input type="checkbox" disabled={producing} checked={processing.preserve_scenes} onChange={e=>updateProcessing(b.profile,{preserve_scenes:e.target.checked})}/>Priorizar cenas completas</label></div><label>Qualidade de saída<select disabled={producing} value={processing.quality} onChange={e=>updateProcessing(b.profile,{quality:e.target.value as BasketProcessing['quality']})}><option value="studio">Padrão atual do Studio · 1080×1920</option><option value="1080">1080×1920</option><option value="720">720×1280</option></select></label><label>Se o ajuste falhar<select disabled={producing} value={processing.exception_policy} onChange={e=>updateProcessing(b.profile,{exception_policy:e.target.value as BasketProcessing['exception_policy']})}><option value="keep_original">Manter original válido</option><option value="skip">Pular este vídeo</option><option value="review">Enviar para revisão</option></select></label><small className="cestaslab-processing-help">Vídeos menores que a faixa não são alongados. O Multiplicador fica desligado até você ativá-lo. Os MP4 originais são preservados.</small></div>}
      {expandedBasket&&<div className="cestaslab-basket-items">{b.videos.map((v,i)=>{const problems=flagged.find(p=>p.video===v)?.reasons||[],isLong=typeof v.duration==='number'&&v.duration>60,longApproved=isLong&&approvedDurationSet.has(durationApprovalKey(b.profile,v)),otherProblems=problems.filter(reason=>reason!=='Acima de 60 segundos');return <div key={keyOf(v)+':'+i} className={problems.length?'cestaslab-quality-item':''}><span>{i+1}. {v.title||'Vídeo sem título'}{typeof v.clipStart==='number'?' [corte '+v.clipStart+'s-'+(v.clipStart+(v.clipLength||0))+'s]':''}</span><small>{isLong?Math.ceil(Number(v.duration))+' s · ':''}{[...otherProblems,...(longApproved?['Duração aceita por você']:[])].join(' | ')||v.network}</small>{problems.some(reason=>reason.startsWith('Assunto nao confirmado'))&&<button type="button" className="cestaslab-quality-approve" title="Confirmar nicho após assistir ao vídeo" onClick={()=>approveTopicVideo(b,v)}>Aprovar assunto</button>}{isLong&&<button type="button" className={longApproved?'cestaslab-quality-revoke':'cestaslab-quality-approve'} disabled={producing} title={longApproved?'Voltar a exigir revisão da duração':'Aceitar este vídeo acima de 60 segundos'} onClick={()=>longApproved?revokeLongVideo(b,v):approveLongVideo(b,v)}>{longApproved?'Revisar duração':'Aceitar >60 s'}</button>}<button type="button" title="Remover da cesta" aria-label={'Remover vídeo '+(i+1)+' de '+b.handle} onClick={()=>removeVideo(b.profile,v.id,v.network)}><X size={13}/></button></div>})}</div>}
      <div className="cestaslab-basket-buttons">{flagged.length>0&&<button type="button" disabled={producing} onClick={()=>cleanSuspiciousDrafts(b)}><ShieldCheck size={13}/> Limpar sinalizados</button>}<button onClick={()=>openForMore(b)}><BookmarkPlus size={13}/> Adicionar mais</button><button onClick={()=>clearBasket(b)}><Trash2 size={13}/> Esvaziar</button></div>
     </article>})}
     {!baskets.length&&<div className="cestaslab-empty"><Layers3 size={30}/><strong>Nenhuma cesta ainda</strong><p>Selecione os Reels no Explorar, escolha a conta e clique em Guardar.</p></div>}
    </div>
    </div>
    <div className="cestaslab-bottom">
     <div className="cestaslab-bottom-summary"><strong>{selectedForFuture.filter(id=>baskets.some(b=>b.profile===id)).length} cestas selecionadas</strong><small>{includedTotal} vídeos • escolha o destino após o render</small></div>
     <div className="cestaslab-bottom-buttons">
       <button type="button" className="cestaslab-to-lab" disabled={producing||profileCheckStatus==='loading'||profileCheckStatus==='error'||!activeIncludedTotal||inactiveSelectedEntries.length>0&&!ignoreInactiveAccounts} title="Preparar pela mesma fila do Editor; escolha distribuição, capa e legenda no painel completo da mLabs após o render." onClick={()=>void startProduction('none')}><Layers3 size={15}/> {producing?'Preparando…':'Enviar para Personalizado mLabs'}</button>
       <button type="button" className="cestaslab-to-mlabs" disabled={producing||profileCheckStatus==='loading'||profileCheckStatus==='error'||!includedTotal||!directReady} title={!directReady?'Aguardando ativação segura do backend':'Automatizar a publicação mantendo edição e renderização'} onClick={()=>{setError('');setIgnoreInactiveAccounts(false);setDirectMlabs(false);setDirectMode('now');setDirectDialog(true)}}><Send size={15}/> Automatizar mLabs</button>
       <button type="button" className="cestaslab-to-mlabs cestaslab-direct-send" disabled={producing||profileCheckStatus==='loading'||profileCheckStatus==='error'||!includedTotal||!directReady} title={!directReady?'Aguardando ativação segura do backend':'Enviar o MP4 original sem edição ou renderização'} onClick={()=>{setError('');setIgnoreInactiveAccounts(false);setDirectMlabs(true);setDirectMode('now');setDirectDialog(true)}}><Send size={15}/> Enviar direto (sem render)</button>
     </div>
    </div>
   </div>
  </div>,document.body)}
 </section>;
}
