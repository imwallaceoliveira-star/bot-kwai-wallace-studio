import {useEffect,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import type {Dispatch,SetStateAction} from 'react';
import {Bookmark,BookmarkPlus,CalendarDays,Check,Copy,Download,ExternalLink,Eye,FileSpreadsheet,Heart,LoaderCircle,Play,Plus,Scissors,Search,ShoppingBasket,User,Film,Trash2,Zap,X,Sparkles,Send,ShieldCheck} from 'lucide-react';
import HoverPreview from './HoverPreview';
import MultiProfileBatch from './MultiProfileBatch';
import ExploreBasketLab,{type BulkBasketSaveBatch,type BulkBasketSaveRequest,type BulkBasketSaveResult,type BasketLabVideo} from './ExploreBasketLab';
import KwaiMiningPanel from './KwaiMiningPanel';
import BatchEditOptions,{DEFAULT_BATCH_EDIT_OPTIONS,type BatchEditOptionsValue} from './BatchEditOptions';
import {keywordForKwai} from './kwaiKeywords';
import {durationLabel,matchesDuration} from './duration';
import {releaseRadarProductionProfiles} from './radar-pending-queue';
import './explore-modern.css';
import './explore-layout-refresh.css';
import './explore-redesign.css';
import './explore-floating-dock.css';

type Video={
 id:string;title:string;author:string;url:string;cover:boolean;
 views:number|null;likes:number|null;comments:number|null;shares:number|null;
 velocity:number|null;published:number|null;duration:number|null;search_queries?:string[];
};
type StudioState={
 videos:Video[];total:number;more:boolean;pages?:number;source:string;busy:boolean;search_busy?:boolean;search_error?:string;operation:string;
 clear_videos_supported?:boolean;
  revision?:number;
 context:{query:string;mode:string;network?:string;provider?:string}|null;
 history?:{id:string;query:string;mode:string;network:string;requested:number;executed:number;result_count:number;unique_added:number;duplicates:number;failures:number;status:string;started:number;completed:number|null;error:string}[];
 active_run?:{id:string;query:string;mode:string;network:string;requested:number;executed:number;result_count:number;unique_added:number;duplicates:number;failures:number;status:string}|null;
};
type SearchTab={id:string;query:string;mode:string;network:string;profileId?:string;profileHandle?:string;autoStatus?:'queued'|'searching'|'done'|'error';autoError?:string;legacy?:boolean;snapshot:StudioState|null;selected:string[];filter:string;order:string;age:string;minimum:string;durationPreset:string;customDuration:string;collectionLimit:number};
let searchTabSerial=0;
const makeSearchTab=(query='',mode='Palavra-chave',network='Kwai',legacy=false):SearchTab=>({id:globalThis.crypto?.randomUUID?.()||`explore-${Date.now()}-${++searchTabSerial}`,query,mode,network,legacy,snapshot:null,selected:[],filter:'',order:'views',age:'0',minimum:'',durationPreset:'all',customDuration:'120',collectionLimit:20});
type Props={
 isVisible?:boolean;
 searchRequest?:{requestId:number;query:string;mode:string;network:string}|null;
 facebookImportRequest?:{requestId:number;query:string}|null;
 tiktokImportRequest?:{requestId:number;query:string;mode:string}|null;
 targetProfile?:{id:string;handle:string;name?:string;search_keyword?:string;requestId?:number}|null;
 onTargetConsumed?:()=>void;
 state:StudioState|null;
 query:string;setQuery:(v:string)=>void;
 mode:string;setMode:(v:string)=>void;
 network:string;setNetwork:(v:string)=>void;
 filter:string;setFilter:(v:string)=>void;
 order:string;setOrder:(v:string)=>void;
 age:string;setAge:(v:string)=>void;
 minimum:string;setMinimum:(v:string)=>void;
 durationPreset:string;setDurationPreset:(v:string)=>void;
 customDuration:string;setCustomDuration:(v:string)=>void;
 filtered:Video[];
 selected:Set<string>;setSelected:Dispatch<SetStateAction<Set<string>>>;
 toggle:(id:string)=>void;
 hover:string;setHover:(id:string)=>void;
 busy:boolean;
 searchBusy:boolean;
 searchDisabled:boolean;
 downloadDisabled:boolean;
 prepareDisabled:boolean;
 downloadQueueCount:number;
 queueActive:boolean;
 onSearch:()=>void;
 onSaveTerm:()=>void;
 onExportCsv:(videos?:Video[])=>void;
 onStageDownload:(ids:string[],context:StudioState['context'],videos:Video[],toEditor?:boolean)=>void;
 onPrepareStarted:(autoPublish?:boolean,deliveryMode?:'schedule'|'now',distributionDraft?:{profile:string;dailyGoal:number;nowCount:number})=>void;
 onLoadMore:()=>Promise<unknown>|void;
 onGoOverview:()=>void;
 onOpenHeadlines:(seed:{series:string;scene:string;profileId:string;profileHandle:string;videos:Video[];viralMode:''|'shorten'|'multiply';deliveryMode:'schedule'|'now';facebookDailyLimit:number})=>void;
};

const compact=(n:number|null)=>n===null?'—':Intl.NumberFormat('pt-BR',{notation:'compact',maximumFractionDigits:1}).format(n);

async function post(path:string,data:unknown){
 const r=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify(data)});
 const json=await r.json();if(!r.ok)throw Error(json.error||'Não foi possível concluir.');return json;
}

export default function ExploreModern(props:Props){
 const {
  state:globalState,query:globalQuery,setQuery:parentSetQuery,mode:globalMode,setMode:parentSetMode,network:globalNetwork,setNetwork:parentSetNetwork,
  filter:globalFilter,setFilter:parentSetFilter,order:globalOrder,setOrder:parentSetOrder,age:globalAge,setAge:parentSetAge,minimum:globalMinimum,setMinimum:parentSetMinimum,
  durationPreset:globalDurationPreset,setDurationPreset:parentSetDurationPreset,customDuration:globalCustomDuration,setCustomDuration:parentSetCustomDuration,
  selected:parentSelected,setSelected:parentSetSelected,toggle:_toggle,hover,setHover,busy:globalBusy,searchBusy:globalSearchBusy,
  searchDisabled,downloadDisabled:globalDownloadDisabled,prepareDisabled:globalPrepareDisabled,
  downloadQueueCount,queueActive,onSearch:_onSearch,onSaveTerm,onExportCsv,onStageDownload,onPrepareStarted,onLoadMore,onOpenHeadlines,isVisible=true
 }=props;
 const [tabs,setTabs]=useState<SearchTab[]>(()=>{
  try{
   const saved=JSON.parse(localStorage.getItem('wallace-explore-tabs-v2')||sessionStorage.getItem('wallace-explore-tabs-v1')||'null');
   if(Array.isArray(saved)&&saved.length)return saved.filter((t):t is SearchTab=>!!t&&typeof t.id==='string').map(t=>({...makeSearchTab(),...t,snapshot:t.network==='Facebook'&&t.snapshot?.context?.network==='Facebook'?t.snapshot:null,selected:Array.isArray(t.selected)?t.selected:[]}));
  }catch{}
  return [makeSearchTab(globalQuery,globalMode,globalNetwork,true)];
 });
 const [activeId,setActiveId]=useState(()=>{try{const saved=localStorage.getItem('wallace-explore-active-tab-v2')||sessionStorage.getItem('wallace-explore-active-tab-v1');if(saved&&tabs.some(t=>t.id===saved))return saved;}catch{}return tabs[0]?.id||'';});
 useEffect(()=>{try{if(activeId)localStorage.setItem('wallace-explore-active-tab-v2',activeId);}catch{}},[activeId]);
 const activeTab=tabs.find(t=>t.id===activeId)||tabs[0];
 const activeIndex=Math.max(0,tabs.findIndex(t=>t.id===activeTab?.id));
 const query=activeTab?.query??globalQuery,mode=activeTab?.mode??globalMode,network=activeTab?.network??globalNetwork;
 const filter=activeTab?.filter??globalFilter,order=activeTab?.order??globalOrder,age=activeTab?.age??globalAge,minimum=activeTab?.minimum??globalMinimum;
 const durationPreset=activeTab?.durationPreset??globalDurationPreset,customDuration=activeTab?.customDuration??globalCustomDuration;
 const collectionLimit=Math.max(1,Math.min(2000,Number(activeTab?.collectionLimit)||20));
 const selected=new Set(activeTab?.selected||[]);
 const sessionSnapshot=activeTab?.snapshot||(activeTab?.legacy?globalState:null);
 const state=sessionSnapshot;
 const busy=globalBusy;
 const searchBusy=!!sessionSnapshot?.search_busy||(!!activeTab?.legacy&&globalSearchBusy);
 const collectionLimitReached=!!state&&state.videos.length>=collectionLimit;
 const searchDisabledNow=searchDisabled||searchBusy||collectionLimitReached||activeTab?.autoStatus==='queued'||activeTab?.autoStatus==='searching';
 const downloadDisabled=globalDownloadDisabled&&!queueActive;
 const prepareDisabled=globalPrepareDisabled&&!queueActive;
 function updateTab(patch:Partial<SearchTab>){if(!activeTab)return;setTabs(old=>old.map(t=>t.id===activeTab.id?{...t,...patch}:t));}
 function changeQuery(value:string){updateTab({query:value});parentSetQuery(value)}
 function changeMode(value:string){updateTab({mode:value});parentSetMode(value)}
 function changeNetwork(value:string){
  if(value===network)return;
  // Nova rede = nova aba e fonte. Nunca reutilizar resultados do Facebook no Instagram.
  const nextMode=value==='YouTube Shorts'?'Canal':value==='Facebook'||value==='Instagram'?'Perfil':'Palavra-chave';
  const tab=makeSearchTab('',nextMode,value,false);
  setTabs(old=>[...old,tab].slice(-30));activateTab(tab);
 }
 function changeSelection(next:Set<string>|((old:Set<string>)=>Set<string>)){
  const value=typeof next==='function'?next(new Set(activeTab?.selected||[])):next;
  updateTab({selected:[...value]});parentSetSelected(value);
 }
 function changeFilter(value:string){updateTab({filter:value});parentSetFilter(value)}
 function changeOrder(value:string){updateTab({order:value});parentSetOrder(value)}
 function changeAge(value:string){updateTab({age:value});parentSetAge(value)}
 function changeMinimum(value:string){updateTab({minimum:value});parentSetMinimum(value)}
 function changeDurationPreset(value:string){updateTab({durationPreset:value});parentSetDurationPreset(value)}
 function changeCustomDuration(value:string){updateTab({customDuration:value});parentSetCustomDuration(value)}
 function activateTab(target:SearchTab){setActiveId(target.id);parentSetQuery(target.query);parentSetMode(target.mode);parentSetNetwork(target.network);parentSetFilter(target.filter);parentSetOrder(target.order);parentSetAge(target.age);parentSetMinimum(target.minimum);parentSetDurationPreset(target.durationPreset);parentSetCustomDuration(target.customDuration);parentSetSelected(new Set(target.selected));}
 const setQuery=changeQuery,setMode=changeMode,setNetwork=changeNetwork,setFilter=changeFilter,setOrder=changeOrder,setAge=changeAge,setMinimum=changeMinimum,setDurationPreset=changeDurationPreset,setCustomDuration=changeCustomDuration,setSelected=changeSelection;
 const toggle=(id:string)=>changeSelection(old=>{const next=new Set(old);next.has(id)?next.delete(id):next.add(id);return next});
 const lastTargetRequest=useRef<number|null>(null);
 const lastSearchRequest=useRef<number|null>(null);
 const lastFacebookImport=useRef<number|null>(null);
 const lastTikTokImport=useRef<number|null>(null);
 const lastInstagramImport=useRef<string|null>(null);
 const exploreRevision=useRef<number|null>(null);
 useEffect(()=>{
  if(!isVisible)return;
  const request=props.facebookImportRequest;
  if(!request||lastFacebookImport.current===request.requestId)return;
   // Congelar a seleção e os Reels do lote importado em uma aba só de Facebook.
   // Nunca usar o globalState como snapshot vivo após trocar para Instagram.
   if(globalState?.context?.network!=='Facebook')return;
   lastFacebookImport.current=request.requestId;
  const importedIds=globalState.videos.map(video=>video.id);
  const next={...makeSearchTab(request.query,'Perfil','Facebook',false),
    snapshot:{...globalState,videos:[...globalState.videos],context:{...globalState.context}},
    selected:importedIds};
  setTabs(previous=>[...previous,next].slice(-30));
  setActiveId(next.id);
  parentSetQuery(next.query);parentSetMode('Perfil');parentSetNetwork('Facebook');
  parentSetSelected(new Set(importedIds));
 },[isVisible,props.facebookImportRequest?.requestId,globalState?.source]);
 useEffect(()=>{
  if(!isVisible)return;
  const request=props.tiktokImportRequest;
  if(!request||lastTikTokImport.current===request.requestId||globalState?.context?.network!=='TikTok')return;
  lastTikTokImport.current=request.requestId;
  const importedIds=globalState.videos.map(video=>video.id);
  const next={...makeSearchTab(request.query,request.mode,'TikTok',false),
   snapshot:{...globalState,videos:[...globalState.videos],context:{...globalState.context}},selected:importedIds};
  setTabs(previous=>[...previous,next].slice(-30));
  setActiveId(next.id);parentSetQuery(next.query);parentSetMode(next.mode);parentSetNetwork('TikTok');
  parentSetSelected(new Set(importedIds));
 },[isVisible,props.tiktokImportRequest?.requestId,globalState?.source]);
 useEffect(()=>{
  if(!isVisible||globalState?.context?.network!=='Instagram'||globalState.context.provider!=='extension'||!globalState.videos.length)return;
  const importKey=[globalState.source,globalState.context.query,...globalState.videos.map(video=>video.id)].join('|');
  if(lastInstagramImport.current===importKey)return;
  lastInstagramImport.current=importKey;
  const importedIds=globalState.videos.map(video=>video.id);
  const next={...makeSearchTab(globalState.context.query,globalState.context.mode,'Instagram',false),
   snapshot:{...globalState,videos:[...globalState.videos],context:{...globalState.context}},selected:importedIds};
  setTabs(previous=>[...previous,next].slice(-30));
  setActiveId(next.id);parentSetQuery(next.query);parentSetMode(next.mode);parentSetNetwork('Instagram');
  parentSetSelected(new Set(importedIds));
 },[isVisible,globalState?.source,globalState?.context?.network,globalState?.context?.provider,globalState?.context?.query,globalState?.context?.mode,globalState?.videos]);
 useEffect(()=>{
  if(!isVisible)return;
  const request=props.searchRequest;
  if(!request||lastSearchRequest.current===request.requestId)return;
  lastSearchRequest.current=request.requestId;
  const next=makeSearchTab(request.query,request.mode,request.network,false);
  setTabs(previous=>[...previous,next].slice(-30));
  setActiveId(next.id);
  parentSetQuery(next.query);parentSetMode(next.mode);parentSetNetwork(next.network);
 },[isVisible,props.searchRequest?.requestId]);
 useEffect(()=>{if(!isVisible)return;const p=props.targetProfile;if(!p?.id||!activeId)return;
   const requestId=p.requestId||0;
   if(lastTargetRequest.current===requestId)return;
   lastTargetRequest.current=requestId;
   const keyword=keywordForKwai(p);
   // Open a dedicated KEYWORD tab; old persisted/legacy account searches may
   // otherwise overwrite this request when /api/state updates.
   const next=makeSearchTab(keyword,'Palavra-chave','Kwai',false);
   setTabs(previous=>[...previous,next].slice(-10));
   setActiveId(next.id);
   parentSetQuery(keyword);parentSetMode('Palavra-chave');parentSetNetwork('Kwai');
   props.onTargetConsumed?.();
 },[isVisible,props.targetProfile?.requestId,props.targetProfile?.id]);
 const filtered=useMemo(()=>{const now=Date.now()/1000;return (state?.videos||[]).filter(v=>matchesDuration(v.duration,durationPreset,customDuration)&&(!filter||(v.title+' '+v.author+' '+(v.search_queries||[]).join(' ')).toLocaleLowerCase().includes(filter.toLocaleLowerCase()))&&(!minimum||v.views!==null&&v.views>=Number(minimum))&&(!Number(age)||v.published!==null&&v.published<=now+300&&v.published>=now-Number(age)*86400)).sort((a,b)=>((b[order as keyof Video] as number|null)??-1)-((a[order as keyof Video] as number|null)??-1));},[state?.videos,filter,minimum,age,order,durationPreset,customDuration]);
 const filterSummary:string[]=[];
 if(filter.trim())filterSummary.push('Texto: '+filter.trim());
 if(durationPreset==='custom')filterSummary.push('Duração até '+durationLabel(Number(customDuration)));
 else if(durationPreset==='under120')filterSummary.push('Duração abaixo de 2 min');
 else if(durationPreset!=='all')filterSummary.push('Duração até '+durationLabel(Number(durationPreset)));
 const ageLabels:Record<string,string>={'1':'Últimas 24 horas','7':'Últimos 7 dias','30':'Últimos 30 dias'};
 if(ageLabels[age])filterSummary.push(ageLabels[age]);
 if(minimum)filterSummary.push('Mín. '+compact(Number(minimum))+' views');
 function clearFilters(){setFilter('');setAge('0');setMinimum('');setDurationPreset('all');setCustomDuration('120');setSelected(new Set())}

 function addSearchTab(){
  const tab=makeSearchTab('',mode,network,false);
  setTabs(old=>[...old,tab]);activateTab(tab);
 }
 function openTikTokSearch(){
  const term=query.trim();if(!term)return;
  const url=/^@[\w.]{1,64}$/.test(term)?`https://www.tiktok.com/${term}`:`https://www.tiktok.com/search/video?q=${encodeURIComponent(term)}`;
  window.open(url,'_blank','noopener,noreferrer');
 }
 async function closeSearchTab(id:string){
  const closed=tabs.find(t=>t.id===id);if(!closed)return;
  void post('explore/close',{session_id:id}).catch(()=>{});
  if(tabs.length===1){const fresh=makeSearchTab('',closed.mode,closed.network,false);setTabs([fresh]);activateTab(fresh);return;}
  const remaining=tabs.filter(t=>t.id!==id);setTabs(remaining);
  if(id===activeTab?.id)activateTab(remaining[Math.max(0,activeIndex-1)]);
 }
 function clearSearchTabs(){
  if(!tabs.length)return;
  const running=tabs.filter(tab=>!!tab.snapshot?.search_busy||tab.autoStatus==='queued'||tab.autoStatus==='searching'||!!(tab.legacy&&globalSearchBusy));
  for(const tab of tabs){if(!running.some(item=>item.id===tab.id))void post('explore/close',{session_id:tab.id}).catch(()=>{});}
  const next=running.length?running:[makeSearchTab('',activeTab?.mode||mode,activeTab?.network||network,false)];
  setTabs(next);
  if(running.length){
   const target=running.find(tab=>tab.id===activeTab?.id)||running[0];
   activateTab(target);
   setFlash(`Limpei ${tabs.length-running.length} aba(s). ${running.length} busca(s) em andamento foram mantidas.`);
  }else{
   activateTab(next[0]);
   setFlash(`Todas as ${tabs.length} abas de busca foram limpas.`);
  }
  setTimeout(()=>setFlash(''),3600);
 }
 async function runSearch(limit=collectionLimit){
  if(!activeTab||!query.trim()||isExtension)return;
  if(isTikTok){openTikTokSearch();return;}
  if(state?.videos.length&&state.videos.length>=limit){setFlash(`Esta aba já tem ${state.videos.length} vídeos. Clique em “Limpar vídeos” para iniciar outra coleção.`);return;}
  const context={query:query.trim(),mode,network};
   exploreRevision.current=null;
   const accumulate=!!state?.videos.length;
  const existing=state;
  updateTab({legacy:false,autoStatus:'done',autoError:'',snapshot:existing?{...existing,source:`Somando resultados de “${context.query}”…`,search_busy:true,search_error:'',context}: {videos:[],total:0,more:false,pages:0,source:`Buscando no ${network}…`,busy:false,search_busy:true,search_error:'',operation:'',context}});
  try{await post('explore/search',{session_id:activeTab.id,...context,accumulate,max_videos:limit,operations:Math.min(200,Math.max(1,Math.ceil(limit/20)+2))});}
  catch(error){updateTab({snapshot:{videos:[],total:0,more:false,source:'Busca não iniciada',busy:false,search_busy:false,search_error:(error as Error).message,operation:'',context}});setFlash((error as Error).message);setTimeout(()=>setFlash(''),3600)}
 }
 async function clearCollectedVideos(){
  if(!activeTab||!state?.videos.length||searchBusy||state.clear_videos_supported!==true)return;
  try{
   const result=await post('explore/clear-videos',{session_id:activeTab.id});
   setTabs(old=>old.map(tab=>tab.id===activeTab.id?{...tab,legacy:false,snapshot:result.snapshot,selected:[]}:tab));
   parentSetSelected(new Set());
  }catch(error){setFlash((error as Error).message);setTimeout(()=>setFlash(''),3600)}
 }
 async function controlSearch(action:'pause'|'resume'|'cancel'){
  if(!activeTab)return;
  try{await post('explore/control',{session_id:activeTab.id,action});}
  catch(error){setFlash((error as Error).message);setTimeout(()=>setFlash(''),3600)}
 }
 useEffect(()=>{try{localStorage.setItem('wallace-explore-tabs-v2',JSON.stringify(tabs.map(({snapshot,legacy,...tab})=>({...tab,snapshot:tab.network==='Facebook'&&snapshot?.context?.network==='Facebook'?snapshot:null}))))}catch{}},[tabs]);
 useEffect(()=>{
  if(activeTab?.legacy&&globalState?.context){
   setTabs(old=>old.map(t=>t.id===activeTab.id&&t.legacy?{...t,query:globalState.context!.query,mode:globalState.context!.mode,network:globalState.context!.network||'Kwai',snapshot:globalState}:t));
  }
 },[globalState?.source]);
 useEffect(()=>{
  if(!isVisible||!activeTab||activeTab.legacy||activeTab.network==='Facebook'||activeTab.network==='Instagram'||activeTab.network==='TikTok')return;
  let live=true;
   exploreRevision.current=null;
   const poll=()=>{
    const known=exploreRevision.current;
    const query=known===null?'':`?revision=${encodeURIComponent(String(known))}`;
    fetch('/api/explore/session/'+encodeURIComponent(activeTab.id)+query,{cache:'no-store'})
     .then(response=>{
      if(response.status===304)return null;
      return response.ok?response.json():null;
     })
     .then(snapshot=>{
      if(live&&snapshot){
       exploreRevision.current=Number.isFinite(Number(snapshot.revision))?Number(snapshot.revision):null;
       const available=new Set<string>((snapshot.videos||[]).map((video:Video)=>video.id));
       setTabs(old=>old.map(t=>t.id===activeTab.id?{...t,snapshot,selected:t.selected.filter(id=>available.has(id))}:t));
      }
     }).catch(()=>{});
   };
   void poll();const timer=setInterval(poll,1200);return()=>{live=false;clearInterval(timer)};
 },[isVisible,activeTab?.id,activeTab?.legacy]);
 const [profiles,setProfiles]=useState<{id:string;name:string;handle:string;archived?:boolean;platform?:'instagram'|'facebook_page'}[]>([]);
 const [basketProfile,setBasketProfile]=useState('');
 const [facebookDailyLimit,setFacebookDailyLimit]=useState(10);
 const [customDailyGoal,setCustomDailyGoal]=useState(25);
 const [customNowCount,setCustomNowCount]=useState(0);
 const [profileSearch,setProfileSearch]=useState('');
 const [viralMode,setViralMode]=useState<'shorten'|'multiply'|''>(()=>{try{const saved=localStorage.getItem('wallace-viral-mode');return saved==='shorten'||saved==='multiply'?saved:''}catch{return ''}});
 const [deliveryMode,setDeliveryMode]=useState<'schedule'|'now'>('schedule');
 const [flash,setFlash]=useState('');
 const [multiBatchOpen,setMultiBatchOpen]=useState(false);
 const [kwaiMiningOpen,setKwaiMiningOpen]=useState(false);
 const [nicheExperimentOpen,setNicheExperimentOpen]=useState(false);
 const [nicheExperimentArmed,setNicheExperimentArmed]=useState(false);
 const [nicheExperimentReady,setNicheExperimentReady]=useState(false);
 const [nicheExperimentStart,setNicheExperimentStart]=useState(()=>{const d=new Date();d.setDate(d.getDate()+1);return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')});
 const [basketSaveRequest,setBasketSaveRequest]=useState(0);
 const [editOptions,setEditOptions]=useState<BatchEditOptionsValue>(DEFAULT_BATCH_EDIT_OPTIONS);
  const [bulkBasketRequest,setBulkBasketRequest]=useState<BulkBasketSaveRequest|null>(null);
  const [bulkBasketBusy,setBulkBasketBusy]=useState(false);
  const bulkBasketRequestSerial=useRef(0);
 const coverageRunning=useRef(new Set<string>());
 const [multiBatchAvailable,setMultiBatchAvailable]=useState(false);
 const [moreRequesting,setMoreRequesting]=useState(false);
 const moreLock=useRef(false),moreBusySeen=useRef(false),moreTimer=useRef<ReturnType<typeof setTimeout>|null>(null),searchBusyRef=useRef(searchBusy);
 useEffect(()=>{
  searchBusyRef.current=searchBusy;
  if(searchBusy&&moreLock.current)moreBusySeen.current=true;
  else if(!searchBusy&&moreBusySeen.current){
   moreBusySeen.current=false;moreLock.current=false;setMoreRequesting(false);
   if(moreTimer.current)clearTimeout(moreTimer.current);
  }
 },[searchBusy]);
 useEffect(()=>()=>{if(moreTimer.current)clearTimeout(moreTimer.current)},[]);
 async function loadMore(){
  if(!state?.more||searchBusy||moreLock.current)return;
  moreLock.current=true;setMoreRequesting(true);moreBusySeen.current=false;
  try{
   const result=activeTab?.legacy?await onLoadMore():await post('explore/more',{session_id:activeTab?.id,max_videos:collectionLimit});
   if(!result){moreLock.current=false;setMoreRequesting(false);return;}
   if(moreTimer.current)clearTimeout(moreTimer.current);
   moreTimer.current=setTimeout(()=>{
    if(moreLock.current&&!searchBusyRef.current){moreLock.current=false;setMoreRequesting(false)}
   },5000);
  }catch{
   moreLock.current=false;setMoreRequesting(false);
  }
 }
 useEffect(()=>{try{if(viralMode)localStorage.setItem('wallace-viral-mode',viralMode);else localStorage.removeItem('wallace-viral-mode')}catch{}},[viralMode]);
 useEffect(()=>{
  if(!isVisible)return;
  let live=true;
  let timer:ReturnType<typeof setTimeout>;
  const load=async()=>{try{const r=await fetch('/api/editor/catalog');const s=r.ok?await r.json():null;if(live&&s?.profiles)setProfiles(s.profiles)}catch{}finally{if(live)timer=setTimeout(load,10000)}};
  void load();return()=>{live=false;clearTimeout(timer)};
 },[isVisible]);
 useEffect(()=>{
  if(!isVisible)return;
  let live=true;
  const check=()=>fetch('/api/baskets/niche-experiment',{cache:'no-store'}).then(response=>response.ok?response.json():null).then(value=>{if(live)setNicheExperimentReady(value?.available===true&&value?.days===3&&value?.videos_per_day===5&&value?.mode==='direct_originals')}).catch(()=>{if(live)setNicheExperimentReady(false)});
  void check();const timer=setInterval(check,5000);return()=>{live=false;clearInterval(timer)};
 },[isVisible]);
 useEffect(()=>{
  if(!isVisible)return;
  try{if(sessionStorage.getItem('wallace-open-niche-experiment-v1')==='1'){sessionStorage.removeItem('wallace-open-niche-experiment-v1');setNicheExperimentArmed(true)}}catch{}
 },[isVisible]);
 useEffect(()=>{
  if(nicheExperimentReady&&nicheExperimentArmed&&selected.size===5&&basketProfile&&profiles.find(profile=>profile.id===basketProfile)?.platform==='instagram'){
   setNicheExperimentArmed(false);setNicheExperimentOpen(true);
  }
 },[nicheExperimentReady,nicheExperimentArmed,selected.size,basketProfile,profiles]);
 useEffect(()=>{if(!isVisible)return;let live=true;const check=()=>fetch('/api/multi-batch/health').then(response=>response.ok?response.json():null).then(value=>{if(live)setMultiBatchAvailable(value?.available===true)}).catch(()=>{if(live)setMultiBatchAvailable(false)});void check();const timer=setInterval(check,5000);return()=>{live=false;clearInterval(timer)}},[isVisible]);
 // Recebe as pesquisas selecionadas na Cobertura de Reels. Cada aba guarda a identidade
 // da conta, sem transferir a seleção de vídeos para outra conta.
 useEffect(()=>{
  // Explore fica montado em segundo plano quando a aba já foi aberta. Só
  // procurar o handoff na montagem inicial fazia os próximos lotes sumirem.
  if(!isVisible)return;
  let raw:string|null=null;
  try{raw=sessionStorage.getItem('wallace-coverage-explore-handoff-v1');sessionStorage.removeItem('wallace-coverage-explore-handoff-v1')}catch{return}
  if(!raw)return;
  try{
   const payload:unknown=JSON.parse(raw);
   if(!Array.isArray(payload))return;
   const used=new Set<string>();
   const requests=payload.filter((item):item is {profile:string;handle:string;name:string;query:string}=>
    !!item&&typeof item==='object'&&typeof item.profile==='string'&&typeof item.handle==='string'&&typeof item.query==='string'&&item.query.trim().length>0&&item.query.length<=200)
    .filter(item=>{if(used.has(item.profile))return false;used.add(item.profile);return true});
   if(!requests.length)return;
   const next=requests.map(item=>({...makeSearchTab(item.query.trim(),'Palavra-chave','Kwai'),profileId:item.profile,profileHandle:item.handle,autoStatus:'queued' as const}));
   setTabs(old=>[...old,...next]);
   setActiveId(next[0].id);
   parentSetQuery(next[0].query);parentSetMode('Palavra-chave');parentSetNetwork('Kwai');
   setBasketProfile(next[0].profileId||'');setProfileSearch(next[0].profileHandle||'');
   setFlash(next.length+' buscas abertas por perfil. Selecione os vídeos em cada aba e guarde na cesta.');
  }catch{setFlash('Não foi possível recuperar as palavras-chave da Cobertura de Reels.')}
 },[isVisible]);

 // Duas buscas Kwai simultâneas, usando exatamente o backend de Explorar.
 // Se o usuário sair da página, as abas pendentes ficam na sessão e podem
 // retomar a fila ao voltar. Uma busca já iniciada é apenas consultada.
 useEffect(()=>{
  const waiting=tabs.filter(tab=>(tab.autoStatus==='queued'||tab.autoStatus==='searching')&&!coverageRunning.current.has(tab.id));
  const capacity=Math.max(0,2-coverageRunning.current.size);
  if(!capacity||!waiting.length)return;
  for(const tab of waiting.slice(0,capacity)){
   coverageRunning.current.add(tab.id);
   void (async()=>{
    try{
     if(tab.autoStatus==='queued'){
      setTabs(old=>old.map(t=>t.id===tab.id?{...t,autoStatus:'searching',autoError:''}:t));
      await post('explore/search',{session_id:tab.id,query:tab.query,mode:'Palavra-chave',network:'Kwai',max_videos:tab.collectionLimit||20,operations:Math.min(200,Math.max(1,Math.ceil((tab.collectionLimit||20)/20)+2))});
     }
      let snapshot:StudioState|null=null;
      let revision:number|null=null;
     for(let tries=0;tries<120;tries++){
      await new Promise(resolve=>setTimeout(resolve,1100));
       const query=revision===null?'':`?revision=${encodeURIComponent(String(revision))}`;
       const response=await fetch('/api/explore/session/'+encodeURIComponent(tab.id)+query,{cache:'no-store'});
       if(response.status===304)continue;
      if(!response.ok)throw Error('Falha ao consultar a busca do Kwai.');
      snapshot=await response.json() as StudioState;
       revision=Number.isFinite(Number(snapshot.revision))?Number(snapshot.revision):null;
      if(!snapshot.search_busy)break;
     }
     if(!snapshot||snapshot.search_busy)throw Error('A busca demorou demais. Clique em Buscar para tentar novamente.');
     if(snapshot.search_error&&!snapshot.videos.length)throw Error(snapshot.search_error);
     setTabs(old=>old.map(t=>t.id===tab.id?{...t,autoStatus:'done',autoError:'',snapshot}:t));
    }catch(error){
     setTabs(old=>old.map(t=>t.id===tab.id?{...t,autoStatus:'error',autoError:(error as Error).message}:t));
    }finally{coverageRunning.current.delete(tab.id);
      // O componente só dispara a próxima pesquisa quando muda a lista de abas.
      setTabs(old=>[...old]);
    }
   })();
  }
 },[tabs]);
 useEffect(()=>{
  if(!activeTab?.profileId)return;
  setBasketProfile(activeTab.profileId);
  setProfileSearch(activeTab.profileHandle||'');
 },[activeTab?.id,activeTab?.profileId]);

 const activeProfiles=profiles.filter(p=>!p.archived);
 const distributionPlatform=profiles.find(profile=>profile.id===basketProfile)?.platform||'instagram';
 const profileNeedle=profileSearch.trim().toLocaleLowerCase().replace(/^@/,'');
 const visibleProfiles=profileNeedle?activeProfiles.filter(p=>(p.handle.replace(/^@/,'')+' '+(p.name||'')).toLocaleLowerCase().includes(profileNeedle)):activeProfiles;
 function searchProfile(value:string){
  setProfileSearch(value);
  const needle=value.trim().toLocaleLowerCase().replace(/^@/,'');
  if(!needle)return;
  const matches=activeProfiles.filter(p=>(p.handle.replace(/^@/,'')+' '+(p.name||'')).toLocaleLowerCase().includes(needle));
  const exact=matches.find(p=>p.handle.replace(/^@/,'').toLocaleLowerCase()===needle||(p.name||'').trim().toLocaleLowerCase()===needle);
  if(exact)setBasketProfile(exact.id);
  else if(needle.length>=3&&matches.length===1)setBasketProfile(matches[0].id);
  else setBasketProfile('');
 }
 async function prepareBatch(autoPublish=false,includeDistributionDraft=true){
  if(!basketProfile||!selected.size)return;
  try{
   const label=viralMode==='multiply'?'Multiplicador':viralMode==='shorten'?'Encurtador':'';
   setFlash(autoPublish?'Automação iniciada · baixar, editar, renderizar e agendar…':label?`Preparando lote · ${label}…`:'Preparando lote…');
   await post('baskets/add',{profile:basketProfile,ids:[...selected]});
    await post(autoPublish?'baskets/auto-publish':'baskets/prepare',{profile:basketProfile,ids:[...selected],viral_mode:viralMode,delivery_mode:deliveryMode,facebook_daily_limit:facebookDailyLimit,edit_options:editOptions});
    const acceptedProfile=profiles.find(profile=>profile.id===basketProfile);
    if(acceptedProfile)releaseRadarProductionProfiles([acceptedProfile.id]);
   setSelected(new Set());
   setFlash(autoPublish
    ?(deliveryMode==='schedule'?'Automação na fila: baixar → editar → renderizar → agendar todos nos próximos horários livres. Nenhum Reel será publicado agora.':'Automação na fila: baixar → editar → renderizar → publicar até 5 agora e agendar o restante nos próximos horários livres.')
   :queueActive?(label?`Seleção adicionada à fila · ${label}.`:'Seleção adicionada à fila para o Editor e o Personalizado mLabs.'):(label?`Lote enviado ao Editor · ${label}.`:'Seleção enviada ao Editor. Após o render, “Levar à Publicação mLabs” abre o mesmo cardápio personalizado.'));
  onPrepareStarted(autoPublish,deliveryMode,autoPublish||!includeDistributionDraft?undefined:{profile:basketProfile,dailyGoal:customDailyGoal,nowCount:Math.min(selected.size,customNowCount)});
   setTimeout(()=>setFlash(''),3200);
  }catch(e){setFlash((e as Error).message);setTimeout(()=>setFlash(''),3600)}
 }
 async function startNicheExperiment(){
  if(!nicheExperimentReady||selected.size!==5||!basketProfile||distributionPlatform!=='instagram')return;
  const ids=[...selected];
  const times=['09:00','11:00','14:00','17:00','20:00'];
  setFlash('Baixando os 5 Reels originais para envio direto à mLabs…');
  try{
   await post('baskets/add',{profile:basketProfile,ids});
   await post('baskets/auto-publish',{profile:basketProfile,ids,delivery_mode:'now',facebook_daily_limit:5,niche_experiment:{days:3,start_date:nicheExperimentStart,times}});
   const acceptedProfile=profiles.find(profile=>profile.id===basketProfile);
   if(acceptedProfile)releaseRadarProductionProfiles([acceptedProfile.id]);
   setSelected(new Set());setNicheExperimentOpen(false);setNicheExperimentArmed(false);
   setFlash('Teste iniciado: baixar os originais → enviar 5 à mLabs agora → agendar os mesmos 5 nos próximos 2 dias. Sem edição nem render.');
   onPrepareStarted(true,'schedule');setTimeout(()=>setFlash(''),6000);
  }catch(e){setFlash((e as Error).message);setTimeout(()=>setFlash(''),6000)}
 }
 function selectFirst(n:number){setSelected(new Set(filtered.slice(0,n).map(v=>v.id)))}
  function videosForTab(tab:SearchTab):Video[]{
   const tabState=tab.snapshot||(tab.legacy?globalState:null);
   const tabFilter=tab.filter||'',tabMinimum=tab.minimum||'',tabAge=tab.age||'0';
   const tabDuration=tab.durationPreset||'all',tabCustomDuration=tab.customDuration||'120',tabOrder=tab.order||'views';
   const now=Date.now()/1000;
   return (tabState?.videos||[]).filter(video=>matchesDuration(video.duration,tabDuration,tabCustomDuration)&&
    (!tabFilter||(video.title+' '+video.author+' '+(video.search_queries||[]).join(' ')).toLocaleLowerCase().includes(tabFilter.toLocaleLowerCase()))&&
    (!tabMinimum||video.views!==null&&video.views>=Number(tabMinimum))&&
    (!Number(tabAge)||video.published!==null&&video.published<=now+300&&video.published>=now-Number(tabAge)*86400))
    .sort((a,b)=>((b[tabOrder as keyof Video] as number|null)??-1)-((a[tabOrder as keyof Video] as number|null)??-1));
  }
  const selectableProfileTabs=tabs.filter(tab=>!!tab.profileId&&activeProfiles.some(profile=>profile.id===tab.profileId)&&!!(tab.snapshot||(tab.legacy?globalState:null)));
  const bulkSelectedBatches:BulkBasketSaveBatch[]=tabs.flatMap(tab=>{
   if(!tab.profileId||!activeProfiles.some(profile=>profile.id===tab.profileId)||!tab.selected.length)return [];
   const tabState=tab.snapshot||(tab.legacy?globalState:null),selectedIds=new Set(tab.selected);
   const videos=(tabState?.videos||[]).filter(video=>selectedIds.has(video.id)).map(video=>({
    id:video.id,title:video.title,author:video.author,views:video.views,cover:video.cover,url:video.url,
    likes:video.likes,comments:video.comments,shares:video.shares,published:video.published,duration:video.duration,velocity:video.velocity,
    network:tab.network,query:tab.query,searchMode:tab.mode,savedAt:0,
   } satisfies BasketLabVideo));
   return videos.length?[{tabId:tab.id,profile:tab.profileId,videos}]:[];
  });
  const bulkSelectedVideoCount=bulkSelectedBatches.reduce((sum,batch)=>sum+batch.videos.length,0);
  const bulkSelectedProfileCount=new Set(bulkSelectedBatches.map(batch=>batch.profile)).size;
  const selectedTabsWithoutDestination=tabs.filter(tab=>tab.selected.length&&(!tab.profileId||!activeProfiles.some(profile=>profile.id===tab.profileId))).length;
  function selectTenPerProfileTab(){
   let chosenVideos=0,chosenTabs=0,waitingTabs=0;
   const next=tabs.map(tab=>{
    if(!tab.profileId||!activeProfiles.some(profile=>profile.id===tab.profileId))return tab;
    const tabState=tab.snapshot||(tab.legacy?globalState:null);
    if(tabState?.search_busy||tab.autoStatus==='queued'||tab.autoStatus==='searching'){waitingTabs++;return tab}
    const chosen=videosForTab(tab).slice(0,10).map(video=>video.id);
    chosenVideos+=chosen.length;if(chosen.length)chosenTabs++;
    return {...tab,selected:chosen};
   });
   setTabs(next);
   const activeSelection=next.find(tab=>tab.id===activeTab?.id)?.selected;
   if(activeSelection)parentSetSelected(new Set(activeSelection));
   if(!chosenVideos){setFlash(waitingTabs?'As buscas ainda estão carregando. Tente novamente quando terminarem.':'Nenhuma aba com perfil tem vídeos disponíveis para selecionar.');}
   else setFlash(`${chosenVideos} vídeo(s) selecionado(s) em ${chosenTabs} aba(s), até 10 por perfil${waitingTabs?`; ${waitingTabs} busca(s) ainda carregando foram mantidas`:''}.`);
   setTimeout(()=>setFlash(''),4200);
  }
  function saveSelectionsFromAllTabs(){
   if(bulkBasketBusy)return;
   if(!bulkSelectedBatches.length){setFlash('Nenhuma seleção com destino de perfil salvo. Use “Selecionar até 10 por aba” ou associe um destino.');setTimeout(()=>setFlash(''),4200);return;}
   const requestId=++bulkBasketRequestSerial.current;
   setBulkBasketBusy(true);
   setBulkBasketRequest({requestId,batches:bulkSelectedBatches});
   setFlash(`Guardando ${bulkSelectedVideoCount} vídeo(s) nas cestas de ${bulkSelectedProfileCount} perfil(is)…`);
  }
  function onBulkBasketSaved(result:BulkBasketSaveResult){
   setBulkBasketBusy(false);
   if(result.error){setFlash(result.error);setTimeout(()=>setFlash(''),5000);return;}
   const savedIds=new Set(result.savedTabIds);
   setTabs(current=>current.map(tab=>savedIds.has(tab.id)?{...tab,selected:[]}:tab));
   if(activeTab&&savedIds.has(activeTab.id))parentSetSelected(new Set());
   setFlash(`${result.newVideoCount} vídeo(s) novo(s) guardado(s) em ${result.profileCount} cesta(s)${result.duplicateCount?`; ${result.duplicateCount} repetido(s) ignorado(s)`:''}. Nenhum download, render ou envio à mLabs foi iniciado.`);
   setTimeout(()=>setFlash(''),5200);
  }
 const isTikTok=network==='TikTok';
 const isInstagram=network==='Instagram';
 const isFacebook=network==='Facebook';
 const isExtension=isInstagram||isFacebook;
 const networkLabel=isTikTok?'TikTok':network==='Instagram'?'Instagram':network==='Facebook'?'Facebook Reels':network==='Dailymotion'?'Dailymotion':network==='YouTube Shorts'?'YouTube Shorts':'Kwai';

 if(kwaiMiningOpen)return <KwaiMiningPanel onBack={()=>{setKwaiMiningOpen(false);parentSetNetwork('Kwai');updateTab({network:'Kwai'})}}/>;

 return <div className={'explore-v5 explore-layout-refresh'+(activeTab?.profileId?' has-profile-collection':'')}>
  <div className="explore-v5-head">
   <div>
    <div className="explore-v5-eyebrow">Wallace Studio <span>{networkLabel}</span></div>
    <h1>Explorar</h1>
    <p>{isTikTok?'Busque vídeos no TikTok aberto no navegador e envie os escolhidos para Cestas.':isFacebook?'Facebook: Reels importados manualmente da extensão, em aba separada.':isInstagram?'Instagram: receba Reels pela extensão, sem misturar com Facebook.':'Descubra vídeos por palavra-chave ou perfil e prepare um lote no Studio.'}</p>
   </div>
 <div className="explore-head-actions"><button className="btn btn-sm explore-multi-batch" disabled={!selected.size||!basketProfile||prepareDisabled} title="Cria uma headline individual para cada vídeo selecionado e abre a revisão antes de iniciar o fluxo." onClick={()=>onOpenHeadlines({series:query.trim(),scene:(filtered.find(video=>selected.has(video.id))||filtered[0])?.title||'',profileId:basketProfile,profileHandle:profiles.find(profile=>profile.id===basketProfile)?.handle||'',videos:filtered.filter(video=>selected.has(video.id)),viralMode,deliveryMode,facebookDailyLimit})}><Sparkles size={14}/>{selected.size?`Headlines · ${selected.size}`:'Headlines dos selecionados'}</button><button className="btn btn-sm explore-multi-batch" onClick={()=>setKwaiMiningOpen(true)}><Film size={14}/>Mineração Kwai</button>{multiBatchAvailable&&<button className="btn btn-sm explore-multi-batch" onClick={()=>setMultiBatchOpen(true)}><CalendarDays size={14}/>Agendar vários perfis</button>}<button className="btn btn-sm explore-csv" onClick={()=>onExportCsv(filtered)} disabled={!filtered.length}><FileSpreadsheet size={13}/>CSV</button></div>
  </div>

  <nav className="explore-flow-guide" aria-label="Etapas para preparar vídeos">
   <span className="complete"><b>1</b> Pesquise um tema</span><i aria-hidden="true"/>
   <span className={state?.videos.length?'complete':''}><b>2</b> Escolha os vídeos</span><i aria-hidden="true"/>
   <span className={selected.size?'current':''}><b>3</b> Guarde ou prepare</span>
   {activeTab?.profileHandle&&<small>Busca para <strong>{activeTab.profileHandle}</strong></small>}
  </nav>

  <section className="card explore-search-card">
   <div className="explore-search-line">
    <div className="seg explore-network-seg">
     {['Kwai','TikTok','Dailymotion','YouTube Shorts','Instagram','Facebook'].map(n=><button key={n} type="button" className={'seg-item '+(network===n?'active':'')} onClick={()=>setNetwork(n)} title={n}>{n==='YouTube Shorts'?'Shorts':n}</button>)}
    </div>
     {!isExtension&&!isTikTok&&<div className="seg explore-mode-seg">
      {!isTikTok&&<button type="button" className={'seg-item '+(mode==='Palavra-chave'?'active':'')} onClick={()=>setMode('Palavra-chave')}><Search size={13}/>Palavra-chave</button>}
      <button type="button" className={'seg-item '+((mode==='Perfil'||mode==='Canal')?'active':'')} onClick={()=>setMode(network==='YouTube Shorts'?'Canal':'Perfil')}><User size={13}/>{network==='YouTube Shorts'?'Canal':'Perfil'}</button>
     </div>}
    <form className="explore-query" onSubmit={e=>{e.preventDefault();if(!isExtension)void runSearch()}}>
     <Search size={14}/>
     <input value={query} onChange={e=>setQuery(e.target.value)} disabled={isExtension} placeholder={isFacebook?'Importe manualmente pela extensão Facebook Reels':isInstagram?'Importe pela extensão Instagram':isTikTok?'Tema ou @perfil para buscar no TikTok':mode==='Canal'?'@canal ou link do canal':mode==='Perfil'?'@perfil':'cortes engraçados, receitas, novelas…'} maxLength={200}/>
    </form>
    <button className="btn btn-primary explore-search-btn" disabled={!query.trim()||(isTikTok?false:searchDisabledNow||isExtension)} title={collectionLimitReached?'Limite atingido. Limpe os vídeos ou escolha um limite maior.':undefined} onClick={()=>isTikTok?openTikTokSearch():void runSearch(collectionLimit)}>
     {isTikTok?<ExternalLink size={14}/>:searchBusy?<LoaderCircle className="spin" size={14}/>:<Search size={14}/>} {isTikTok?'Abrir TikTok':isExtension?'Via extensão':searchBusy?'Buscando…':`Buscar até ${collectionLimit}`}
    </button>
    <button className="icon-btn explore-save" aria-label="Salvar termo" title="Salvar termo" disabled={busy||!query.trim()} onClick={onSaveTerm}><Bookmark size={15}/></button>
   </div>
  </section>
  {!isTikTok&&!isExtension&&<section className="explore-search-collection" aria-label="Busca acumulativa e histórico">
   <div className="explore-search-collection-copy"><strong>{state?.videos.length?`${state.videos.length} vídeos únicos na coleção`:'Coleção acumulativa desta aba'}</strong><span>Limite desta aba: <b>{collectionLimit} vídeos</b> · {state?.history?.length?`${state.history.length} pesquisas registradas · novas palavras-chave somam resultados até o limite`:'Pesquisas e resultados ficam salvos após reiniciar o Studio.'}</span></div>
   <button type="button" className="explore-clear-videos" disabled={!state?.videos.length||searchBusy||state?.clear_videos_supported!==true} onClick={()=>void clearCollectedVideos()} title={state?.clear_videos_supported===true?'Remove os vídeos coletados nesta aba e mantém as palavras-chave no histórico':'Reinicie o backend para ativar esta ação com segurança'}><Trash2 size={13}/>Limpar vídeos</button>
   <div className="explore-search-budget" role="group" aria-label="Quantidade de operações de busca">
    {[20,50,100,200].map(amount=><button key={amount} type="button" disabled={!query.trim()||searchDisabled||searchBusy||activeTab?.autoStatus==='queued'||activeTab?.autoStatus==='searching'} className={amount===collectionLimit?'primary':''} onClick={()=>{updateTab({collectionLimit:amount});void runSearch(amount)}}>{amount} vídeos</button>)}
   </div>
   {searchBusy&&<div className="explore-search-progress" role="status">
    <span><LoaderCircle size={13} className="spin"/>{state?.active_run?.status==='Pausada'?'Busca pausada':`Consulta “${state?.active_run?.query||query}” · ${state?.active_run?.executed||0}/${state?.active_run?.requested||0} operações`}</span>
    {state?.active_run&&<small>{state.active_run.result_count} resultados consultados · {state.active_run.unique_added} novos · {state.active_run.duplicates} duplicados</small>}
    <div><button type="button" onClick={()=>void controlSearch(state?.active_run?.status==='Pausada'?'resume':'pause')}>{state?.active_run?.status==='Pausada'?'Continuar':'Pausar'}</button><button type="button" onClick={()=>void controlSearch('cancel')}>Cancelar</button></div>
   </div>}
   {!!state?.history?.length&&<details className="explore-search-history"><summary>Histórico de palavras-chave · {state.history.length}</summary><div>{state.history.map(run=><button type="button" key={run.id} title={`Solicitadas ${run.requested}; executadas ${run.executed}; ${run.unique_added} únicas; ${run.duplicates} duplicadas`} onClick={()=>setQuery(run.query)}><strong>{run.query}</strong><small>{run.status} · {run.executed}/{run.requested} buscas · +{run.unique_added} únicas · {run.duplicates} duplicadas</small></button>)}</div></details>}
  </section>}
   {tabs.some(tab=>!!tab.profileId)&&<section className="explore-multi-basket" aria-label="Guardar vídeos de várias abas nas cestas">
    <div className="explore-multi-basket-copy"><strong>Guardar várias abas nas cestas</strong><small>{selectableProfileTabs.length} aba(s) com perfil associado · {bulkSelectedVideoCount} vídeo(s) selecionado(s) em {bulkSelectedProfileCount} destino(s). Somente organiza as cestas; não inicia produção.</small></div>
    <div className="explore-multi-basket-actions">
     <button type="button" className="btn btn-sm" disabled={!selectableProfileTabs.length} onClick={selectTenPerProfileTab}><Check size={13}/>Selecionar até 10 por aba</button>
     <button type="button" className="btn btn-sm btn-primary" disabled={!bulkSelectedVideoCount||bulkBasketBusy} onClick={saveSelectionsFromAllTabs}><BookmarkPlus size={13}/>{bulkBasketBusy?'Guardando…':`Guardar ${bulkSelectedVideoCount} em ${bulkSelectedProfileCount} cesta(s)`}</button>
    </div>
    {selectedTabsWithoutDestination>0&&<small className="explore-multi-basket-warning">{selectedTabsWithoutDestination} aba(s) com seleção não têm destino associado e serão ignoradas para evitar misturar perfis.</small>}
   </section>}
   <div className="explore-tabs" role="tablist" aria-label="Buscas abertas">
   {tabs.map((tab,index)=>{
    const active=tab.id===activeTab?.id,tabState=tab.snapshot||(tab.legacy?globalState:null);
    return <div className={'explore-tab '+(active?'active':'')} key={tab.id} role="presentation">
     <button type="button" role="tab" aria-selected={active} onClick={()=>activateTab(tab)} title={(tab.profileHandle?tab.profileHandle+' · ':'')+(tab.query||`Busca ${index+1}`)}>
      <span className="explore-tab-network">{tab.network==='TikTok'?'TT':tab.network==='Dailymotion'?'DM':tab.network==='Instagram'?'IG':tab.network==='Facebook'?'FB':tab.network==='YouTube Shorts'?'YT':'KW'}</span>
      <span className="explore-tab-label">{tab.profileHandle||tab.query||`Nova busca ${index+1}`}</span>
      <span className="explore-tab-count">{tabState?.videos.length||0}</span>
      {tab.selected.length>0&&<span className="explore-tab-selected">{tab.selected.length} sel.</span>}
      {(tabState?.search_busy||tab.autoStatus==='queued'||tab.autoStatus==='searching')&&<LoaderCircle size={12} className="spin explore-tab-spinner"/>}
     </button>
     <button type="button" className="explore-tab-close" aria-label={`Fechar busca ${tab.query||index+1}`} onClick={e=>{e.stopPropagation();void closeSearchTab(tab.id)}}><X size={13}/></button>
    </div>;
   })}
   <button type="button" className="explore-tab-add" onClick={addSearchTab}><Plus size={14}/>Nova busca</button>
   <button type="button" className="explore-tab-clear" onClick={clearSearchTabs} disabled={!tabs.length} title="Limpar todas as abas de busca"><Trash2 size={13}/>Limpar abas</button>
  </div>
  {activeTab?.autoError&&<div className="explore-flash"><Film size={13}/>{activeTab.autoError}</div>}
  {activeTab?.autoStatus==='queued'&&<div className="explore-flash"><LoaderCircle size={13} className="spin"/>Busca de {activeTab.profileHandle} aguardando sua vez (até 2 simultâneas).</div>}
   {activeTab?.profileId&&<div className="explore-flash" role="status"><BookmarkPlus size={15}/> Coleta para {activeTab.profileHandle}. O destino já vem preenchido na barra fixa; selecione os vídeos e escolha entre guardar, preparar, automatizar ou só baixar.</div>}

  {network==='YouTube Shorts'&&<div className="explore-instagram-bridge"><span>Busca pública do YouTube</span><strong>No modo Canal, consulta a aba Shorts. Por palavra-chave, combina resultados gerais e #shorts com até 3 minutos; confira o formato antes de preparar o lote.</strong></div>}
   {isTikTok&&<div className="explore-instagram-bridge" role="status"><span>TikTok · Busca no navegador</span><strong>Digite um tema ou @perfil e abra a busca. No TikTok, marque os vídeos carregados com os botões do coletor e envie o lote ao Studio. A extensão lê apenas vídeos e metadados visíveis na página; não usa API nem acessa cookies.</strong></div>}
   {isFacebook&&<div className="explore-instagram-bridge" role="status"><span>Facebook Reels · Seleção manual</span><strong>Os vídeos desta aba vêm somente da extensão do Facebook. São {state?.videos.length||0} Reels recebidos. Para encontrar outros, volte à página do Facebook, marque os vídeos e envie outro lote. Não existe busca automática aqui.</strong></div>}
   {isInstagram&&<div className="explore-instagram-bridge"><span>Instagram · Fonte separada</span><strong>Importe pela extensão do Instagram. Os Reels selecionados no Facebook não entram nas buscas do Instagram.</strong></div>}

  <section className="explore-filter-row">
   <label><span className="label">Filtrar</span><div className="explore-filter-input"><Search size={13}/><input value={filter} onChange={e=>setFilter(e.target.value)} placeholder="nesta lista…"/></div></label>
   <label><span className="label">Ordenar</span><select className="select" value={order} onChange={e=>setOrder(e.target.value)}><option value="published">Mais recentes</option><option value="views">Mais visualizações</option><option value="likes">Mais curtidas</option><option value="duration">Maior duração</option></select></label>
   {!isFacebook&&<label><span className="label">Data</span><select className="select" value={age} onChange={e=>setAge(e.target.value)}><option value="0">Qualquer data</option><option value="1">Últimas 24 horas</option><option value="7">Últimos 7 dias</option><option value="30">Últimos 30 dias</option></select></label>}
   {!isFacebook&&<label><span className="label">Duração</span><select className="select" value={durationPreset} onChange={e=>{setDurationPreset(e.target.value);setSelected(new Set())}}><option value="all">Qualquer duração</option><option value="30">Até 30 segundos</option><option value="60">Até 1 minuto</option><option value="under120">Menos de 2 minutos</option><option value="180">Até 3 minutos</option><option value="custom">Personalizado</option></select></label>}
   {!isFacebook&&durationPreset==='custom'&&<label className="explore-custom"><span className="label">Segundos</span><input className="input" type="number" min="1" value={customDuration} onChange={e=>{setCustomDuration(e.target.value);setSelected(new Set())}}/></label>}
   <label><span className="label">Visualizações mín.</span><input className="input explore-minimum" type="number" min="0" placeholder="0" value={minimum} onChange={e=>setMinimum(e.target.value)}/></label>
   <div className="explore-filter-actions">
    <button className="text-button" onClick={clearFilters}>Limpar filtros</button>
   </div>
  </section>

  {state&&state.videos.length>0&&<div className="explore-result-context" role="status">
   <span>Exibindo <strong>{filtered.length}</strong> de <strong>{state.videos.length}</strong> vídeos carregados{filterSummary.length>0&&<small>Filtros ativos: {filterSummary.join(' · ')}</small>}</span>
   {filterSummary.length>0&&<button type="button" onClick={clearFilters}>Mostrar todos</button>}
  </div>}
  <div className="explore-results-head">
   <div><h2>Vídeos encontrados <span>{filtered.length}</span></h2><p>{state?.source||'Faça uma busca para começar.'}{order==='views'&&state?.videos.length?` · maiores visualizações entre os ${state.videos.length} carregados`:''}</p></div>
   <div className="explore-results-meta">
    <small>{filtered.length} visíveis · {state?.videos.length||0} carregados</small>
    {state?.more&&<button className="btn btn-sm explore-load-more-top" disabled={searchBusy||moreRequesting} onClick={()=>void loadMore()} title="Buscar a próxima leva de resultados para ampliar a lista ordenada por visualizações">
     {searchBusy||moreRequesting?<LoaderCircle size={13} className="spin"/>:<Search size={13}/>} {searchBusy||moreRequesting?'Buscando mais…':'Buscar mais vídeos'}
    </button>}
   </div>
  </div>

   {!!state?.videos.length&&<div className="explore-bulk-selection" role="group" aria-label="Selecionar vídeos em lote">
    <button className="btn btn-sm" disabled={!filtered.length} onClick={()=>setSelected(new Set([...selected,...filtered.map(v=>v.id)]))}>{isFacebook?'Marcar todos os Reels disponíveis ('+filtered.length+')':'Selecionar exibidos ('+filtered.length+')'}</button>
    {!isFacebook&&<><button className="btn btn-sm" disabled={!filtered.length} onClick={()=>selectFirst(5)}>Selecionar {Math.min(5,filtered.length)} primeiros</button>
    <button className="btn btn-sm" disabled={!filtered.length} onClick={()=>selectFirst(10)}>Selecionar {Math.min(10,filtered.length)} primeiros</button></>}
    <button className="text-button" disabled={!selected.size} onClick={()=>setSelected(new Set())}>Limpar seleção</button>
    <span aria-live="polite">{selected.size} selecionado(s) de {filtered.length} disponíveis nesta {isFacebook?'importação':'busca'}</span>
   </div>}

  <ExploreBasketLab
   isVisible={isVisible}
   profiles={activeProfiles}
   videos={(state?.videos||[]).filter(v=>selected.has(v.id)).map(v=>({id:v.id,title:v.title,author:v.author,url:v.url,views:v.views,likes:v.likes,comments:v.comments,shares:v.shares,published:v.published,duration:v.duration,velocity:v.velocity,cover:v.cover,network,query,searchMode:mode,savedAt:0}))}
  suggestedProfile={basketProfile||activeTab?.profileId||''}
   processingMode={viralMode}
   onGoOverview={props.onGoOverview}
   saveRequest={basketSaveRequest}
    bulkSaveRequest={bulkBasketRequest}
   onSaved={ids=>{const kept=new Set(ids);setSelected(old=>new Set([...old].filter(id=>!kept.has(id))))}}
    onBulkSaved={onBulkBasketSaved}
   onChooseProfile={p=>{setBasketProfile(p.id);setProfileSearch(p.handle)}}
   onPrepareStarted={()=>onPrepareStarted(false,'schedule')}
  />
  {flash&&<div className="explore-flash"><Check size={13}/>{flash}</div>}
  {state?.search_error&&<div className="explore-flash"><Film size={13}/>{state.search_error}</div>}

   {isVisible&&(selected.size>0||!!activeTab?.profileId)&&typeof document!=='undefined'&&createPortal(<div className="explore-floating-portal"><section className="explore-floating-actions explore-prepare-dock" aria-label={activeTab?.profileId?'Coleta de vídeos para perfil':'Ações dos vídeos selecionados'}>
    <div className="explore-dock-header">
     <div className="explore-prepare-copy"><strong>{selected.size} vídeo{selected.size===1?' selecionado':'s selecionados'}</strong><span>{activeTab?.profileId?`Destino pré-selecionado: ${activeTab.profileHandle||'perfil da coleta'} · você pode guardar, enviar ao Personalizado mLabs ou só baixar.`:queueActive?`${downloadQueueCount?`${downloadQueueCount} lote(s) aguardando. `:''}Pode buscar outro perfil e enfileirar o próximo download.`:'Escolha o perfil e envie a seleção ao Personalizado mLabs; após o render, escolha datas, horários, capa e legenda.'}</span></div>
     <div className={'explore-profile-picker '+(basketProfile?'has-profile':'')}><input className="input explore-profile-search" type="search" value={profileSearch} onChange={e=>searchProfile(e.target.value)} aria-label="Buscar perfil de destino" placeholder="Buscar @ ou nome"/><select className="select explore-profile-select" aria-label="Perfil de destino do lote" value={basketProfile} onChange={e=>setBasketProfile(e.target.value)}><option value="">Escolha o perfil…</option>{visibleProfiles.map(p=><option key={p.id} value={p.id}>{p.platform==='facebook_page'?'Facebook · ':''}{p.handle}{p.name&&p.name!==p.handle?` · ${p.name}`:''}</option>)}</select></div>
     <button className="text-button explore-clear-selection" disabled={!selected.size} onClick={()=>setSelected(new Set())}>Limpar seleção</button>
    </div>
     <div className="explore-dock-actions">
      <button className="btn btn-sm explore-basket-lab-save" type="button" disabled={!selected.size} onClick={()=>setBasketSaveRequest(n=>n+1)}><BookmarkPlus size={13}/> Guardar seleção</button>
      <button className="btn btn-sm btn-primary explore-prepare-btn" title="Mantém o fluxo normal de preparação no Editor." disabled={!selected.size||!basketProfile||prepareDisabled} onClick={()=>prepareBatch(false,false)}><ShoppingBasket size={13}/>{queueActive?'Enfileirar seleção':'Preparar lote'}</button>
      <button className="btn btn-sm explore-mlabs-custom-btn" title="Prepara os vídeos e leva a meta interna e a quantidade para publicar agora ao painel completo da mLabs." disabled={!selected.size||!basketProfile||prepareDisabled} onClick={()=>prepareBatch(false,true)}><CalendarDays size={13}/>{queueActive?'Enfileirar para mLabs':'Enviar para Personalizado mLabs'}</button>
      <button className="btn btn-sm explore-auto-publish-btn" title="Baixar, aplicar o perfil de edição e renderizar; depois seguir a opção de publicação escolhida abaixo." disabled={!selected.size||!basketProfile||prepareDisabled} onClick={()=>prepareBatch(true)}><Zap size={13}/>{queueActive?'Enfileirar automação':'Baixar · editar · '+(deliveryMode==='schedule'?'agendar':'publicar')}</button>
      <button className="btn btn-sm explore-niche-experiment-btn" title={!nicheExperimentReady?'Disponível depois que o backend receber o reinício do Studio.':'Enviar 5 vídeos originais à mLabs agora e agendar os mesmos 5 nos dois dias seguintes, sem editar ou renderizar.'} disabled={!nicheExperimentReady||selected.size!==5||!basketProfile||distributionPlatform!=='instagram'||prepareDisabled} onClick={()=>setNicheExperimentOpen(true)}><Sparkles size={13}/>{nicheExperimentReady?'Teste de nicho · 5 agora + 2 dias':'Teste de nicho · aguardando backend'}</button>
      <button className="btn btn-sm explore-download-only" disabled={!selected.size||downloadDisabled} onClick={()=>onStageDownload([...selected],state?.context||null,state?.videos||[],false)}><Download size={13}/>{queueActive?'Enfileirar download':'Só baixar'}</button>
    </div>
    <details className="explore-dock-settings">
     <summary><strong>Teste viral e distribuição mLabs</strong><span>{viralMode==='shorten'?'Encurtar':viralMode==='multiply'?'Multiplicar':'Padrão'} · personalizado {customDailyGoal}/dia</span></summary>
     <div className="explore-dock-settings-body">
      <section className="explore-quick-distribution" aria-label="Distribuição personalizada mLabs para este lote">
       <div className="explore-quick-distribution-heading"><strong>Personalizado mLabs · este lote</strong><small>Ao enviar, estes valores seguem para a publicação após o render. Você ainda confere e confirma no painel mLabs.</small></div>
       <div className="explore-quick-distribution-fields">
        <label>Reels para publicar agora<input type="number" min={0} max={selected.size} step={1} value={Math.min(selected.size,customNowCount)} onChange={event=>setCustomNowCount(Math.max(0,Math.min(selected.size,Math.floor(Number(event.target.value)||0))))}/></label>
        <button type="button" className="btn btn-sm" disabled={customNowCount>=selected.size} onClick={()=>setCustomNowCount(selected.size)}>Todos agora</button>
        <label>Meta interna de Reels por dia<input type="number" min={1} max={1000000} step={1} value={customDailyGoal} onChange={event=>setCustomDailyGoal(Math.max(1,Math.min(1000000,Math.floor(Number(event.target.value)||1))))}/></label>
       </div>
       <div className="explore-quick-goals" aria-label="Metas diárias rápidas">{[5,10,20,40,60,80,100].map(goal=><button key={goal} type="button" className="btn btn-sm" aria-pressed={customDailyGoal===goal} onClick={()=>setCustomDailyGoal(goal)}>{goal}/dia</button>)}</div>
       <small className="explore-quick-distribution-note">Meta interna: {customDailyGoal}/dia. {distributionPlatform==='facebook_page'?'Na Página do Facebook, o agendamento é limitado a 30 por perfil por dia.':'No Instagram, o Studio agenda no máximo 25 Reels por perfil por dia.'} O restante é distribuído nos próximos dias livres. Os horários e as datas podem ser conferidos e ajustados na mLabs depois do render; nada é publicado por esta configuração.</small>
      </section>
      <section className="explore-processing-options" aria-label="Tratamento dos vídeos selecionados">
       <div><strong>Tratamento do vídeo</strong><small>Escolha antes de guardar ou preparar. A seleção acompanha a cesta.</small></div>
       <div className="explore-processing-choices" role="group" aria-label="Modo do Teste viral">
        <button type="button" className={!viralMode?'chosen':''} aria-pressed={!viralMode} onClick={()=>setViralMode('')}><strong>Padrão</strong><small>Sem alteração</small></button>
        <button type="button" className={viralMode==='shorten'?'chosen':''} aria-pressed={viralMode==='shorten'} onClick={()=>setViralMode('shorten')}><Scissors size={14}/><span><strong>Encurtar</strong><small>Para cerca de 1:25</small></span></button>
        <button type="button" className={viralMode==='multiply'?'chosen':''} aria-pressed={viralMode==='multiply'} onClick={()=>setViralMode('multiply')}><Copy size={14}/><span><strong>Multiplicar</strong><small>Partes de até 60 s</small></span></button>
       </div>
       <small className="explore-processing-note">“Guardar seleção” só organiza os vídeos. O tratamento é aplicado quando você iniciar a produção.</small>
      </section>
      <BatchEditOptions value={editOptions} onChange={setEditOptions} compact/>
      {profiles.find(p=>p.id===basketProfile)?.platform==='facebook_page'&&<label className="explore-facebook-limit">Limite da Página (Reels por dia)<input type="number" min={1} max={30} value={facebookDailyLimit} onChange={event=>setFacebookDailyLimit(Math.max(1,Math.min(30,Math.floor(Number(event.target.value)||1))))}/><small>Depois do render, o Studio agenda essa quantidade máxima nos horários livres da mLabs.</small></label>}
      <section className="explore-delivery-options">
       <strong>Depois de renderizar</strong>
       <div className="explore-publish-choice" role="group" aria-label="Depois da renderização">
        <button type="button" className={deliveryMode==='schedule'?'chosen':''} aria-pressed={deliveryMode==='schedule'} onClick={()=>setDeliveryMode('schedule')}>Agendar todos nos horários livres</button>
        <button type="button" className={deliveryMode==='now'?'chosen':''} aria-pressed={deliveryMode==='now'} onClick={()=>setDeliveryMode('now')}>Publicar até 5 agora + agendar o restante</button>
       </div>
      </section>
     </div>
    </details>
   </section></div>,document.body)}

  {!filtered.length?<div className="explore-empty">
   <div><Search size={24}/></div>
   <h3>{searchBusy?'Buscando…':state?.videos.length?'Nada com esses filtros':'Nada encontrado ainda'}</h3>
    <p>{isTikTok?'Abra os resultados do TikTok, selecione os vídeos na página e envie a seleção pelo coletor.':isFacebook?'Volte à página do Facebook, selecione Reels na extensão e envie ao Studio. Esta área não pesquisa automaticamente.':state?.videos.length?'Ajuste os filtros ou carregue mais resultados.':'O Studio não inventa resultados: digite um tema ou @perfil e faça uma busca real.'}</p>
  </div>:<div className="explore-video-grid">
   {filtered.map(v=>{
    const on=selected.has(v.id);
    return <button type="button" key={v.id} className={'explore-video '+(on?'selected':'')} onClick={()=>toggle(v.id)} onMouseEnter={()=>setHover(v.id)} onMouseLeave={()=>setHover('')} data-cursor>
     <span className="explore-cover-fallback"><Film size={26}/></span>
     {v.cover&&<img loading="lazy" src={'/api/cover/'+encodeURIComponent(v.id)} alt={v.title||'Vídeo'} onError={e=>e.currentTarget.style.display='none'}/>}
     <HoverPreview id={v.id} active={hover===v.id}/>
     <span className={'check-tile '+(on?'on':'')}><Check size={13} strokeWidth={3}/></span>
     <span className="explore-duration"><Play size={9}/>{durationLabel(v.duration)}</span>
     <span className={'explore-source '+(network==='TikTok'?'tt':network==='Facebook'?'fb':network==='Instagram'?'ig':network==='Dailymotion'?'dm':network==='YouTube Shorts'?'yt':'kwai')}>{network==='TikTok'?'TikTok':network==='Facebook'?'FB Reels':network==='Instagram'?'IG':network==='Dailymotion'?'DM':network==='YouTube Shorts'?'YT Shorts':'Kwai'}</span>
     <span className="explore-scrim"/>
     <span className="explore-meta">
      <strong>{v.title.replace(/[.\s…]/g,'')?v.title:'Vídeo sem legenda'}</strong>
      <span><b>@{v.author.replace(/^@/,'')||'perfil'}</b><i/><span><Eye size={10}/>{compact(v.views)}</span><span><Heart size={10}/>{compact(v.likes)}</span></span>
     </span>
    </button>
   })}
  </div>}

   <div className="explore-more">
    {!isExtension&&<button className="btn btn-sm" disabled={searchBusy||moreRequesting||!state?.more} onClick={()=>void loadMore()}>{searchBusy||moreRequesting?<LoaderCircle size={12} className="spin"/>:null}{state?.more?'Buscar mais vídeos':'Fim dos resultados'}</button>}
   <span>{filtered.length} resultado(s) exibidos</span>
  </div>

  {nicheExperimentOpen&&createPortal(<div className="explore-niche-overlay" role="presentation" onMouseDown={event=>{if(event.target===event.currentTarget)setNicheExperimentOpen(false)}}>
   <section className="explore-niche-dialog" role="dialog" aria-modal="true" aria-labelledby="explore-niche-title">
    <button className="explore-niche-close" type="button" aria-label="Fechar" onClick={()=>setNicheExperimentOpen(false)}><X size={18}/></button>
    <span className="explore-niche-kicker"><Sparkles size={14}/> Wallace Studio · Experimento de nicho</span>
    <h2 id="explore-niche-title">5 Reels agora + 5 por dia nos 2 dias seguintes</h2>
    <p>O Studio baixa os 5 vídeos originais e os envia direto à mLabs, sem aplicar template, editar ou renderizar. Depois agenda esses mesmos 5 Reels nos próximos 2 dias, repetindo os horários.</p>
    <div className="explore-niche-summary"><strong>{selected.size} de 5 vídeos</strong><span>{profiles.find(profile=>profile.id===basketProfile)?.handle||'Escolha o perfil no painel de seleção'}{query.trim()?' · Nicho: '+query.trim():''}</span><small>5 para publicar agora após o download + 10 agendamentos · Instagram</small><ol>{(state?.videos||[]).filter(video=>selected.has(video.id)).map(video=><li key={video.id}>{video.title||'Vídeo sem título'}</li>)}</ol></div>
    <label className="explore-niche-date">Primeiro dia agendado<input type="date" value={nicheExperimentStart} onChange={event=>setNicheExperimentStart(event.target.value)}/></label>
    <div className="explore-niche-times"><strong>Horários repetidos nos 2 dias agendados</strong><span>09:00 · 11:00 · 14:00 · 17:00 · 20:00</span></div>
    <div className="explore-niche-warning"><ShieldCheck size={16}/><span>{nicheExperimentReady?'Os originais vão direto à mLabs: 5 para publicação imediata assim que o download/validação terminar e os mesmos 5 agendados nos 2 dias seguintes. Sem edição ou render. A mLabs confirma os envios; datas ocupadas podem deslocar o bloco para os próximos dias livres.':'O código já está no Studio, mas o backend ainda não confirmou suporte a este experimento. Reinicie o Studio para habilitar; nenhuma produção será iniciada até lá.'}</span></div>
    <div className="explore-niche-actions"><button type="button" onClick={()=>setNicheExperimentOpen(false)}>Voltar</button><button type="button" disabled={!nicheExperimentReady||selected.size!==5||!basketProfile||distributionPlatform!=='instagram'||prepareDisabled} onClick={()=>void startNicheExperiment()}><Send size={15}/> Enviar originais à mLabs</button></div>
   </section>
  </div>,document.body)}
  {nicheExperimentArmed&&<div className="explore-niche-hint" role="status">{nicheExperimentReady?'Selecione exatamente 5 Reels e escolha um perfil Instagram; o teste de envio direto abrirá automaticamente.':'O backend ainda não reconheceu o envio direto de originais à mLabs. Reinicie o Studio para liberar esta automação.'}</div>}
  <MultiProfileBatch open={multiBatchOpen} onClose={()=>setMultiBatchOpen(false)} initialProfiles={props.targetProfile?[props.targetProfile.id]:[]} profiles={activeProfiles}/>
 </div>;
}
