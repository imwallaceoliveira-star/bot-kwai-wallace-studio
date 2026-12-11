import {useEffect, useMemo, useRef, useState} from 'react';
import type {PointerEvent as ReactPointerEvent} from 'react';
import {ArrowDown, ArrowUp, Camera, Check, Copy, Download, ExternalLink, EyeOff, LayoutGrid, List, LoaderCircle, Megaphone, Plus, RotateCcw, Save, Search, Square, Tag, Trash2, X} from 'lucide-react';
import {toPng} from 'html-to-image';
import './ads.css';
import AdProfileInventory from './AdProfileInventory';
import './ad-list.css';
import {getMlabsAccessIssue} from './api/mlabsAccess';
import type {MlabsAccessMap} from './api/mlabsAccess';

type IconKind='page'|'mail'|'check'|'woman'|'man';
type Item={id:string;icon:IconKind;text:string};
type Censor={x:number;y:number;w:number;h:number};
type Account={id:string;profileId:string|null;sourceName:string;sourceHandle:string;avatarDataUrl:string;posts:string;followers:string;followersLabel?:string;followersApproximate?:boolean;following:string;price:string;priceMode?:'auto'|'manual';isNew:boolean;censor:Censor|null};
type Profile={id:string;name:string;handle:string;avatar:boolean;archived:boolean};
type Metrics={posts:number|null;followers:number|null;following:number|null;followersLabel?:string;price:string;capturedAt?:string;captureStatus?:string;captureMessage?:string};
type Listing={id:number;title:string;created:string;viewMode?:'grid'|'list';accounts:Array<Omit<Account,'posts'|'followers'|'following'>&{posts:number|null;followers:number|null;following:number|null}>;cta:string;items:Array<{icon:IconKind;text:string}>;showFollowing:boolean;followersFontSize?:number};
type AdState={profiles:Profile[];metrics:Record<string,Metrics>;listings:Listing[];access_status?:MlabsAccessMap};
type Draft={title:string;accounts:Account[];items:Item[];cta:string;showFollowing:boolean;followersFontSize:number};
type CensorEditor={accountId:string;url:string;rect:Censor|null;dragging:boolean;start:{x:number;y:number}|null;applyAll:boolean};
type SortOrder='manual'|'followers-desc'|'followers-asc';
type PriceBand={max:string;price:string};
type MetricBatch={requestId:string;status:'starting'|'running'|'paused'|'complete'|'cancelled'|'error';current:number;total:number;handle:string;message:string;updated?:number;approximate?:number;missing?:number};
type InstagramMetric={id:string;handle:string;posts:number|null;followers:number|null;following:number|null;followersLabel?:string;status:'ok'|'approximate'|'missing'|'needs_attention';message?:string};
const normalizeHandle=(value:string)=>value.trim().replace(/^@/,'').toLowerCase();
const defaultItems=():Item[]=>[
 {id:'page',icon:'page',text:'Páginas de Instagram disponíveis'},
 {id:'mail',icon:'mail',text:'E-mail de criação'},
 {id:'status',icon:'check',text:'Status verde'},
 {id:'audience',icon:'woman',text:'Público Feminino'},
];
const empty=():Draft=>({title:'Páginas disponíveis',accounts:[],items:defaultItems(),cta:'Interessados chama no pv',showFollowing:false,followersFontSize:29});
const DEFAULT_PRICE_BANDS:PriceBand[]=[
 {max:'399',price:'30'},
 {max:'549',price:'50'},
 {max:'849',price:'60'},
 {max:'999',price:'90'},
 {max:'1599',price:'120'},
 {max:'1899',price:'130'},
 {max:'2999',price:'180'},
 {max:'3999',price:'200'},
 {max:'5999',price:'250'},
 {max:'7999',price:''},
 {max:'',price:'400'},
];
const metric=(n:number|null|undefined)=>n===null||n===undefined?'':String(n);
const numeric=(raw:string):number|null=>{
 const value=raw.trim().toLowerCase().replace(/\s+/g,'');
 if(!value)return null;
 const suffix=value.match(/(mil|milhão|milhões|k|m)$/)?.[1];
 const digits=suffix?value.slice(0,-suffix.length):value;
 if(!/^\d[\d.,]*$/.test(digits))return NaN;
 const factor=suffix?(suffix==='mil'||suffix==='k'?1000:1000000):1;
 const normalized=suffix?digits.replace(',','.'):digits.replace(/[.,]/g,'');
 const number=Number(normalized)*factor;
 return Number.isSafeInteger(Math.round(number))&&number>=0&&number<=1e9?Math.round(number):NaN;
};
const suggestedPrice=(raw:string,bands:PriceBand[])=>{
 const count=numeric(raw);
 if(count===null||Number.isNaN(count))return '';
 let previous=-1;
 for(let index=0;index<bands.length;index++){
  const band=bands[index],last=index===bands.length-1;
  if(last){if(band.max.trim())return '';}
  else{
   if(!band.max.trim())return '';
   const max=Number(band.max);
   if(!Number.isInteger(max)||max<=previous)return '';
   previous=max;
   if(count>max)continue;
  }
  const price=band.price.trim().replace(',','.');
  return price&&Number.isFinite(Number(price))&&Number(price)>=0?price:'';
 }
 return '';
};
const readPriceBands=():PriceBand[]=>{
 try{
  const raw=localStorage.getItem('wallace_ads_price_bands');
  if(!raw)return DEFAULT_PRICE_BANDS;
  const bands=JSON.parse(raw);
  if(Array.isArray(bands)&&bands.length>=2&&bands.length<=20&&bands.every(b=>b&&typeof b.max==='string'&&typeof b.price==='string'))return bands;
 }catch{}
 return DEFAULT_PRICE_BANDS;
};
const profileUrl=(handle:string)=>`https://www.instagram.com/${encodeURIComponent(normalizeHandle(handle))}/`;
const extractInstagramHandle=(raw:string)=>{
 let value=raw.trim();
 if(!value)return '';
 if(/instagram\.com/i.test(value)){
  try{
   const url=new URL(value.startsWith('http')?value:`https://${value}`);
   if(!/(^|\.)instagram\.com$/i.test(url.hostname))return '';
   value=url.pathname.split('/').filter(Boolean)[0]||'';
  }catch{return '';}
 }
 value=normalizeHandle(value.split(/[/?#\s]/)[0]||'');
 return /^[a-z0-9._]{1,30}$/i.test(value)&&!['p','reel','reels','stories','accounts','explore'].includes(value)?value:'';
};
const pretty=(value:string)=>{const n=numeric(value);return n===null||Number.isNaN(n)?'—':Intl.NumberFormat('pt-BR').format(n);};
const normalizeFollowerLabel=(value:string)=>{const match=value.trim().replace(/\s+/g,' ').match(/^(\d{1,3}(?:[.,]\d{1,2})?)\s*(mil|mi)$/i);return match?`${match[1].replace('.',',')} ${match[2].toLowerCase()}`:'';};
const prettyFollowers=(account:Account)=>{
 if(account.followersApproximate&&account.followersLabel)return account.followersLabel;
 const value=numeric(account.followers);
 return value===null||Number.isNaN(value)?'—':new Intl.NumberFormat('pt-BR',{notation:'compact',maximumFractionDigits:1}).format(value);
};
const money=(raw:string)=>{let value=raw.trim().replace(/^R\$\s*/i,'').replace(/\s/g,'');if(!value)return 'R$ —';if(value.includes(','))value=value.replace(/\./g,'').replace(',','.');else if((value.match(/\./g)||[]).length>1)value=value.replace(/\./g,'');else if(value.includes('.')&&value.split('.').at(-1)?.length!==2)value=value.replace('.','');const parsed=Number(value);return Number.isFinite(parsed)&&parsed>=0?Intl.NumberFormat('pt-BR',{style:'currency',currency:'BRL'}).format(parsed):'R$ —';};
const avatarUrl=(account:Account)=>account.avatarDataUrl||(account.profileId?'/api/ads/avatar/'+encodeURIComponent(account.profileId):'');
const uid=()=>globalThis.crypto?.randomUUID?.()||`${Date.now()}-${Math.random()}`;
async function api(path:string,body?:unknown){const r=await fetch('/api/ads/'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});const j=await r.json();if(!r.ok)throw Error(j.error||'Não foi possível concluir.');return j;}
function Icon({kind}:{kind:IconKind}){if(kind==='page')return <span className="ad-page-dot"/>;if(kind==='woman')return <span>👩🏻</span>;if(kind==='man')return <span>👨🏻</span>;return <Check size={25} strokeWidth={3.5} color="#189a5a"/>;}
function Avatar({account}:{account:Account}){const [failed,setFailed]=useState(false);const url=avatarUrl(account);useEffect(()=>setFailed(false),[url]);return url&&!failed?<img src={url} alt="" onError={()=>setFailed(true)}/>:<span className="ad-avatar-fallback"><Camera size={35}/></span>;}
function CensorMask({rect}:{rect:Censor|null}){return rect?<span className="ad-censor-mask" style={{left:`${rect.x*100}%`,top:`${rect.y*100}%`,width:`${rect.w*100}%`,height:`${rect.h*100}%`}}>••••</span>:null;}

export default function AdBuilder(){
 const [data,setData]=useState<AdState>({profiles:[],metrics:{},listings:[]});
 const [draft,setDraft]=useState<Draft>(empty);
 const [viewMode,setViewMode]=useState<'grid'|'list'>(()=>{try{return localStorage.getItem('wallace_ads_view')==='list'?'list':'grid';}catch{return 'grid';}});
 const [inventoryOpen,setInventoryOpen]=useState(false);
 const [priceBands,setPriceBands]=useState<PriceBand[]>(readPriceBands);
 const [listingId,setListingId]=useState<number|null>(null);
 const [selected,setSelected]=useState<string[]>([]);
 const [query,setQuery]=useState('');
 const [bulkHandles,setBulkHandles]=useState('');
 const [sortOrder,setSortOrder]=useState<SortOrder>('manual');
 const [notice,setNotice]=useState('');
 const [copiedText,setCopiedText]=useState(false);
 const [metricBatch,setMetricBatch]=useState<MetricBatch|null>(null);
 const [archivingProfiles,setArchivingProfiles]=useState(false);
 const [saving,setSaving]=useState(false);
 const [exporting,setExporting]=useState(false);
 const [crop,setCrop]=useState<{url:string;file:File;target:string|null;centerX:number;centerY:number;size:number;displayWidth:number;displayHeight:number}|null>(null);
 const [censorEditor,setCensorEditor]=useState<CensorEditor|null>(null);
 const censorImage=useRef<HTMLImageElement>(null);
 const censorFrame=useRef<HTMLDivElement>(null);
 const cropImage=useRef<HTMLImageElement>(null);
 const fileInput=useRef<HTMLInputElement>(null);
 const fileTarget=useRef<string|null>(null);
 const activeMetricRequest=useRef<string|null>(null);
 const metricAck=useRef<string|null>(null);
  // A profile event arrives before the extension advances to the next tab.
  // Keep the writes alive so a final refresh cannot race the last capture.
  const pendingMetricSaves=useRef<Set<Promise<unknown>>>(new Set());
  const refreshAfterCapture=()=>{
   // Completion and the final profile message travel through two independent
   // extension channels. Refresh a few times so the table never lands on the
   // pre-capture snapshot when the browser is opened or refreshed immediately.
   [0,500,1500].forEach(delay=>window.setTimeout(()=>{void Promise.all([...pendingMetricSaves.current]).then(()=>load().catch(()=>{}));},delay));
  };
 const priceBandsRef=useRef(priceBands);
 priceBandsRef.current=priceBands;
 const preview=useRef<HTMLDivElement>(null);
 const previewBox=useRef<HTMLDivElement>(null);
 const [scale,setScale]=useState(.68);
 const [previewHeight,setPreviewHeight]=useState(0);
  const metricsRef=useRef<Record<string,Metrics>>({});
  metricsRef.current=data.metrics;
  const load=async()=>{
   const state=await fetch('/api/ads/state?fresh='+Date.now(),{cache:'no-store'}).then(async response=>{
    const payload=await response.json();
    if(!response.ok)throw Error(payload.error||'Não foi possível atualizar os perfis.');
    return payload as AdState;
   });
  if(!state.access_status){
   try{
     const response=await fetch('/api/mlabs/state?fresh='+Date.now(),{cache:'no-store'});
    if(response.ok){const mlabs=await response.json();state.access_status=mlabs.access_status||{};}
   }catch{/* If mLabs is temporarily unavailable, keep the access state unknown. */}
  }
  setData(state);
 };
 const profileHasExpiredMlabs=(profile:Profile)=>{
  const record=Object.entries(data.access_status||{}).find(([handle])=>normalizeHandle(handle)===normalizeHandle(profile.handle))?.[1]
   ||Object.values(data.access_status||{}).find(item=>item?.profile_id===profile.id);
  const expiry=String(record?.expires_on||'').slice(0,10);
  const today=new Date();
  const todayKey=`${today.getFullYear()}-${String(today.getMonth()+1).padStart(2,'0')}-${String(today.getDate()).padStart(2,'0')}`;
  return getMlabsAccessIssue(profile,data.access_status).blocked&&(record?.status==='expired'||(/^\d{4}-\d{2}-\d{2}$/.test(expiry)&&expiry<todayKey));
 };
 const archiveProfiles=async(ids:string[],scope:'unread'|'expired_mlabs'='unread')=>{
  if(archivingProfiles||['starting','running','paused'].includes(metricBatch?.status||''))return;
  const candidates=[...new Set(ids)].flatMap(id=>{
   const profile=data.profiles.find(item=>item.id===id&&!item.archived);
   const matches=profile&&(scope==='unread'?data.metrics[id]?.captureStatus==='missing':profileHasExpiredMlabs(profile));
   return matches&&profile?[profile]:[];
  });
  if(!candidates.length)return;
  const visibleNames=candidates.slice(0,8).map(profile=>profile.handle).join(', ');
  const names=candidates.length>8?`${visibleNames} e mais ${candidates.length-8}`:visibleNames;
  const reason=scope==='expired_mlabs'?'com acesso mLabs expirado':'cuja última tentativa terminou sem leitura';
  if(!window.confirm(`Arquivar ${candidates.length} perfil(is) ${reason}?\n\n${names}\n\nO perfil sairá das seleções ativas dos fluxos. O arquivamento é reversível em Contas e não apaga métricas, arquivos, anúncios salvos ou filas.`))return;
  setArchivingProfiles(true);
  const archived:string[]=[],failures:string[]=[];
  try{
   for(const profile of candidates){
    try{
     const response=await fetch('/api/editor/archive-profile',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile:profile.id})});
     const result=await response.json();
     if(!response.ok)throw Error(result.error||'Falha ao arquivar');
     archived.push(profile.handle);
    }catch(error){failures.push(profile.handle+': '+(error instanceof Error?error.message:'falha ao arquivar'));}
   }
   await load();
   setNotice(`${archived.length} perfil(is) arquivado(s).${failures.length?' Falhas: '+failures.join(' · '):''}`);
  }catch(error){
   setNotice(`Arquivados ${archived.length} perfil(is), mas não consegui atualizar a lista: ${(error as Error).message}${failures.length?' · Falhas: '+failures.join(' · '):''}`);
  }finally{setArchivingProfiles(false);}
 };
 useEffect(()=>{void load().catch(e=>setNotice((e as Error).message));},[]);
 useEffect(()=>{
  const applyProfile=(profile:InstagramMetric,requestId:string)=>{
   if(!profile||typeof profile.handle!=='string')return;
   const handle=normalizeHandle(profile.handle);
    const prior=profile.id?metricsRef.current[profile.id]:undefined;
    const suspicious=profile.status==='ok'&&Number.isSafeInteger(profile.followers)&&profile.followers!==null&&profile.followers<=1&&prior?.followers!=null&&prior.followers>10;
    if(suspicious){
     setNotice(`Leitura suspeita de @${profile.handle} descartada; o valor salvo (${prior!.followers!.toLocaleString('pt-BR')}) foi preservado. Capture novamente.`);
     return;
    }
    if(profile.id){
     const savePromise=api('capture',{...profile,requestId})
      .then((saved:Metrics)=>setData(old=>({...old,metrics:{...old.metrics,[profile.id]:saved}})))
      .catch(e=>setNotice('Não consegui guardar a leitura: '+(e as Error).message));
     pendingMetricSaves.current.add(savePromise);
     void savePromise.finally(()=>pendingMetricSaves.current.delete(savePromise));
    }
   const posts=Number.isSafeInteger(profile.posts)&&profile.posts!==null&&profile.posts>=0?String(profile.posts):null;
   const followers=profile.status==='ok'&&Number.isSafeInteger(profile.followers)&&profile.followers!==null&&profile.followers>=0?String(profile.followers):null;
   const followersLabel=profile.status==='approximate'&&typeof profile.followersLabel==='string'?normalizeFollowerLabel(profile.followersLabel):'';
   const following=Number.isSafeInteger(profile.following)&&profile.following!==null&&profile.following>=0?String(profile.following):null;
   setDraft(old=>({...old,accounts:old.accounts.map(account=>{
    const sameId=Boolean(profile.id)&&account.profileId===profile.id;
    const sameHandle=handle&&normalizeHandle(account.sourceHandle)===handle;
    if(!sameId&&!sameHandle)return account;
    if(profile.status==='approximate'&&followersLabel){
     const hasManualPrice=account.priceMode==='manual'&&Boolean(account.price.trim());
     return {...account,posts:posts??account.posts,followers:'',followersLabel,followersApproximate:true,following:following??account.following,priceMode:'manual',price:hasManualPrice?account.price:''};
    }
    if(profile.status!=='ok'||followers===null)return {...account,posts:posts??account.posts,following:following??account.following};
    const priceMode=account.priceMode||'auto';
    return {...account,posts:posts??account.posts,followers,followersLabel:undefined,followersApproximate:false,following:following??account.following,priceMode,price:priceMode==='manual'?account.price:suggestedPrice(followers,priceBandsRef.current)};
   })}));
  };
  const handleMessage=(event:MessageEvent)=>{
   if(event.source!==window||event.origin!==window.location.origin||event.data?.source!=='wallace-instagram-extension')return;
   const message=event.data as {type?:string;requestId?:string;ok?:boolean;error?:string;message?:string;profile?:InstagramMetric;updated?:number;approximate?:number;missing?:number;index?:number;batch?:{mode?:string;status:string;index:number;total:number;currentHandle:string;results:InstagramMetric[]}|null};
   const batch=message.batch;
   if(batch?.mode==='performance')return;
   if(message.type==='sync'){
    if(!batch||!message.requestId)return;
    if(!activeMetricRequest.current)activeMetricRequest.current=message.requestId;
    if(activeMetricRequest.current!==message.requestId)return;
    (batch.results||[]).forEach(profile=>applyProfile(profile,message.requestId!));
    const status=batch.status==='paused'?'paused':batch.status==='complete'?'complete':batch.status==='cancelled'?'cancelled':batch.status==='error'?'error':batch.status==='running'||batch.status==='starting'?'running':null;
    if(status)setMetricBatch({requestId:message.requestId,status,current:Math.min(batch.index+1,batch.total),total:batch.total,handle:batch.currentHandle||'',message:status==='paused'?'O Instagram pediu login ou verificação. Resolva na aba aberta e retome por aqui.':status==='complete'?'Busca concluída.':status==='cancelled'?'Busca interrompida.':'A extensão está percorrendo os perfis.'});
    if(status==='complete'){
     // The extension can emit completion immediately after the last profile
     // event; wait for every POST /api/ads/capture before rebuilding the table.
     refreshAfterCapture();
    }
    return;
   }
   if(!message.requestId||activeMetricRequest.current!==message.requestId)return;
   if(message.type==='start_ack'){
    if(message.ok){metricAck.current=message.requestId;return;}
    activeMetricRequest.current=null;
    setMetricBatch({requestId:message.requestId,status:'error',current:0,total:0,handle:'',message:message.error||'A extensão não conseguiu iniciar.'});
    setNotice(message.error||'A extensão não conseguiu iniciar.');
    return;
   }
   if(message.type==='started'){
    metricAck.current=message.requestId;
    const total=batch?.total||metricBatch?.total||0;
    setMetricBatch(old=>old&&old.requestId===message.requestId?{...old,status:'running',total:total||old.total,current:1,handle:'',message:message.message||'Percorrendo os perfis em uma aba do Instagram.'}:old);
   }else if(message.type==='progress'){
    setMetricBatch(old=>old&&old.requestId===message.requestId?{...old,status:'running',current:message.index||old.current,total:batch?.total||old.total,handle:batch?.currentHandle||old.handle,message:message.message||'Lendo o próximo perfil…'}:old);
   }else if(message.type==='profile'&&message.profile){
    applyProfile(message.profile,message.requestId);
    setMetricBatch(old=>old&&old.requestId===message.requestId?{...old,status:'running',current:message.index||old.current,total:batch?.total||old.total,handle:message.profile?.handle||old.handle,message:message.message||`Métricas de @${message.profile?.handle} recebidas.`}:old);
   }else if(message.type==='paused'){
    if(message.profile)applyProfile(message.profile,message.requestId);
    setMetricBatch(old=>old&&old.requestId===message.requestId?{...old,status:'paused',current:message.index||old.current,total:batch?.total||old.total,handle:message.profile?.handle||batch?.currentHandle||old.handle,message:message.message||'O Instagram pediu uma verificação manual.'}:old);
   }else if(message.type==='complete'){
    setMetricBatch(old=>old&&old.requestId===message.requestId?{...old,status:'complete',current:old.total,total:old.total,message:message.message||'Busca concluída.',updated:message.updated,approximate:message.approximate,missing:message.missing}:old);
     refreshAfterCapture();
     if(message.message)setNotice(message.message+' Os números foram atualizados e permanecem salvos após recarregar.');
   }else if(message.type==='cancelled'){
    setMetricBatch(old=>old&&old.requestId===message.requestId?{...old,status:'cancelled',message:message.message||'Busca interrompida.'}:old);
   }else if(message.type==='error'||message.type==='extension_error'){
    setMetricBatch(old=>old&&old.requestId===message.requestId?{...old,status:'error',message:message.error||message.message||'A extensão encontrou um erro.'}:old);
   }
  };
  window.addEventListener('message',handleMessage);
  window.postMessage({source:'wallace-studio-app',type:'GET_METRICS_STATUS'},window.location.origin);
  return()=>window.removeEventListener('message',handleMessage);
 },[]);
  useEffect(()=>{
   if(!metricBatch||!['starting','running','paused'].includes(metricBatch.status))return;
   const timer=window.setInterval(()=>{void load().catch(()=>{});},10000);
   return()=>window.clearInterval(timer);
  },[metricBatch?.status]);
 useEffect(()=>{
  try{localStorage.setItem('wallace_ads_view',viewMode);}catch{}
 },[viewMode]);
 useEffect(()=>{
  try{localStorage.setItem('wallace_ads_price_bands',JSON.stringify(priceBands));}catch{}
  setDraft(old=>({...old,accounts:old.accounts.map(account=>account.priceMode==='manual'?account:{...account,priceMode:'auto',price:suggestedPrice(account.followers,priceBands)})}));
 },[priceBands]);
 useEffect(()=>{if(!previewBox.current||!preview.current)return;const box=previewBox.current,card=preview.current;const measure=()=>{const s=Math.min(.68,(box.clientWidth-2)/1080);setScale(s);setPreviewHeight(card.scrollHeight*s);};const observer=new ResizeObserver(measure);observer.observe(box);observer.observe(card);measure();return()=>observer.disconnect();},[draft.accounts.length,draft.items.length]);
 useEffect(()=>()=>{if(crop)URL.revokeObjectURL(crop.url);},[crop?.url]);
 const visible=useMemo(()=>data.profiles.filter(p=>!p.archived&&(p.name+' '+p.handle).toLocaleLowerCase().includes(query.toLocaleLowerCase())),[data.profiles,query]);
 const orderedAccounts=useMemo(()=>{
  if(sortOrder==='manual')return draft.accounts;
  // Abbreviations are used only as an ordering key. They are never copied into
  // the exact follower field or used for automatic price suggestions.
  const count=(account:Account)=>{const value=numeric(account.followersApproximate?account.followersLabel||'':account.followers);return value!==null&&Number.isFinite(value)?value:null;};
  return draft.accounts.map((account,index)=>({account,index,count:count(account)})).sort((a,b)=>{
   if(a.count===null&&b.count!==null)return 1;
   if(a.count!==null&&b.count===null)return -1;
   if(a.count===null&&b.count===null)return a.index-b.index;
   const order=sortOrder==='followers-desc'?(b.count!-a.count!):(a.count!-b.count!);
   return order||a.index-b.index;
  }).map(item=>item.account);
 },[draft.accounts,sortOrder]);
 const addProfiles=(ids:string[])=>{
  const available=data.profiles.filter(p=>ids.includes(p.id)&&!draft.accounts.some(a=>a.profileId===p.id||normalizeHandle(a.sourceHandle)===normalizeHandle(p.handle)));
  const slots=Math.max(0,30-draft.accounts.length);
  if(available.length>slots)setNotice('O anúncio aceita até 30 contas.');
   setDraft(old=>({...old,accounts:[...old.accounts,...available.slice(0,slots).map(p=>{const m=data.metrics[p.id],suspicious=m?.captureStatus==='ok'&&m.followers!=null&&m.followers<=1,approximate=!suspicious&&Boolean(m?.followersLabel)&&m?.captureStatus!=='ok',followers=approximate||suspicious?'':metric(m?.followers),priceMode:'auto'|'manual'=approximate||suspicious||m?.price?'manual':'auto';return {id:uid(),profileId:p.id,sourceName:p.name,sourceHandle:p.handle,avatarDataUrl:'',posts:metric(m?.posts),followers,followersLabel:approximate?m?.followersLabel:undefined,followersApproximate:approximate,following:metric(m?.following),price:approximate||suspicious?'':m?.price||suggestedPrice(followers,priceBandsRef.current),priceMode,isNew:false,censor:null};})]}));
  setSelected([]);
 };
 const addManualProfiles=()=>{
  const handles=[...new Set(bulkHandles.split(/\r?\n|[,;\s]+/).map(extractInstagramHandle).filter(Boolean))];
  if(!handles.length){setNotice('Cole @s ou links válidos do Instagram, um por linha.');return;}
  const existing=new Set(draft.accounts.map(account=>normalizeHandle(account.sourceHandle)));
  const fresh=handles.filter(handle=>!existing.has(handle));
  const slots=Math.max(0,30-draft.accounts.length);
  const accepted=fresh.slice(0,slots);
  if(!accepted.length){setNotice(fresh.length?'O anúncio aceita até 30 contas.':'Esses perfis já estão na lista.');return;}
  setDraft(old=>({...old,accounts:[...old.accounts,...accepted.map(handle=>({id:uid(),profileId:null,sourceName:'@'+handle,sourceHandle:handle,avatarDataUrl:'',posts:'',followers:'',following:'',price:'',priceMode:'auto' as const,isNew:false,censor:null}))]}));
  setBulkHandles('');
  setNotice(`${accepted.length} perfil(is) adicionado(s) à lista.${fresh.length>accepted.length?' Alguns ficaram de fora porque o limite é 30.':''}`);
 };
 const startMetricBatch=(followersOnly=false,allProfiles?:Profile[])=>{
  const profiles=(allProfiles?allProfiles.map(p=>({id:p.id,handle:p.handle})):draft.accounts.map(account=>({id:account.profileId||'',handle:account.sourceHandle}))).filter(profile=>/^[a-z0-9._]{1,30}$/i.test(normalizeHandle(profile.handle)));
  if(!profiles.length){setNotice('Adicione contas do Editor com um @ válido para buscar os números exibidos no Instagram.');return;}
  const requestId=uid();activeMetricRequest.current=requestId;metricAck.current=null;
  setMetricBatch({requestId,status:'starting',current:0,total:profiles.length,handle:'',message:'Conectando à extensão…'});
  setNotice(followersOnly?'A extensão vai ler somente os seguidores visíveis, perfil por perfil.':'A extensão abrirá uma aba separada e percorrerá os perfis um por vez.');
  window.postMessage({source:'wallace-studio-app',type:'START_METRICS',requestId,profiles,followersOnly},window.location.origin);
  window.setTimeout(()=>{
   if(activeMetricRequest.current!==requestId||metricAck.current===requestId)return;
   activeMetricRequest.current=null;
   const message='Extensão de métricas não detectada. Carregue a pasta wallace_instagram_metrics_extension no Edge/Chrome e atualize o Studio.';
   setMetricBatch({requestId,status:'error',current:0,total:profiles.length,handle:'',message});setNotice(message);
  },5000);
 };
 const continueMetricBatch=()=>{if(!metricBatch)return;setMetricBatch(old=>old?{...old,status:'running',message:'Retomando o perfil…'}:old);window.postMessage({source:'wallace-studio-app',type:'CONTINUE_METRICS',requestId:metricBatch.requestId},window.location.origin);};
 const stopMetricBatch=()=>{if(!metricBatch)return;window.postMessage({source:'wallace-studio-app',type:'STOP_METRICS',requestId:metricBatch.requestId},window.location.origin);setMetricBatch(old=>old?{...old,status:'cancelled',message:'Parando a busca…'}:old);};
 const update=(id:string,patch:Partial<Account>)=>setDraft(old=>({...old,accounts:old.accounts.map(a=>a.id===id?{...a,...patch}:a)}));
 const updateFollowers=(id:string,value:string)=>setDraft(old=>({...old,accounts:old.accounts.map(account=>{
  if(account.id!==id)return account;
  const abbreviated=normalizeFollowerLabel(value);
  if(abbreviated){const hasManualPrice=account.priceMode==='manual'&&Boolean(account.price.trim());return {...account,followers:'',followersLabel:abbreviated,followersApproximate:true,priceMode:'manual',price:hasManualPrice?account.price:''};}
  const priceMode=account.priceMode||'auto';
  return {...account,followers:value,followersLabel:undefined,followersApproximate:false,priceMode,price:priceMode==='manual'?account.price:suggestedPrice(value,priceBandsRef.current)};
 })}));
 const useSuggestedPrice=(account:Account)=>{if(account.followersApproximate){setNotice('Informe a contagem exata de seguidores antes de usar uma sugestão de preço.');return;}update(account.id,{priceMode:'auto',price:suggestedPrice(account.followers,priceBandsRef.current)});};
 const editPriceBand=(index:number,patch:Partial<PriceBand>)=>setPriceBands(old=>old.map((band,i)=>i===index?{...band,...patch}:band));
 const move=(id:string,delta:number)=>setDraft(old=>{const accounts=[...old.accounts];const index=accounts.findIndex(a=>a.id===id),to=index+delta;if(index<0||to<0||to>=accounts.length)return old;[accounts[index],accounts[to]]=[accounts[to],accounts[index]];return {...old,accounts};});
 const editItem=(id:string,patch:Partial<Item>)=>setDraft(old=>({...old,items:old.items.map(i=>i.id===id?{...i,...patch}:i)}));
 const openImage=(target:string|null)=>{fileTarget.current=target;fileInput.current?.click();};
 const openCensor=(account:Account,applyAll=false)=>{const url=avatarUrl(account);if(!url){setNotice('Adicione uma foto da conta antes de selecionar a área de censura.');return;}setCensorEditor({accountId:account.id,url,rect:account.censor,dragging:false,start:null,applyAll});};
 const openBulkCensor=()=>{
  const reference=draft.accounts.find(account=>Boolean(account.avatarDataUrl||(account.profileId&&data.profiles.some(profile=>profile.id===account.profileId&&profile.avatar))));
  if(!reference){setNotice('Adicione ao menos uma foto de perfil ao lote para usar a censura em massa.');return;}
  openCensor(reference,true);
 };
 const censorPoint=(event:ReactPointerEvent<HTMLDivElement>)=>{const rect=censorFrame.current?.getBoundingClientRect();if(!rect)return null;return {x:Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width)),y:Math.max(0,Math.min(1,(event.clientY-rect.top)/rect.height))};};
 const startCensor=(event:ReactPointerEvent<HTMLDivElement>)=>{const point=censorPoint(event);if(!point||!censorEditor)return;event.currentTarget.setPointerCapture(event.pointerId);setCensorEditor(old=>old&&({...old,dragging:true,start:point,rect:{x:point.x,y:point.y,w:0,h:0}}));};
 const dragCensor=(event:ReactPointerEvent<HTMLDivElement>)=>{if(!censorEditor?.dragging||!censorEditor.start)return;const point=censorPoint(event);if(!point)return;const start=censorEditor.start,left=Math.min(point.x,start.x),top=Math.min(point.y,start.y);setCensorEditor(old=>old&&({...old,rect:{x:left,y:top,w:Math.abs(point.x-start.x),h:Math.abs(point.y-start.y)}}));};
 const finishCensor=()=>{setCensorEditor(old=>old&&({...old,dragging:false,start:null}));};
 const saveCensor=()=>{if(!censorEditor?.rect||censorEditor.rect.w<.025||censorEditor.rect.h<.025){setNotice('Arraste sobre a área que quer cobrir.');return;}if(censorEditor.applyAll){setDraft(old=>({...old,accounts:old.accounts.map(account=>({...account,censor:censorEditor.rect}))}));setNotice(`A mesma área foi censurada nas ${draft.accounts.length} fotos. Você ainda pode ajustar cada perfil individualmente.`);}else{update(censorEditor.accountId,{censor:censorEditor.rect});setNotice('Censura aplicada à foto.');}setCensorEditor(null);};
 const selectImage=(file:File|undefined)=>{if(!file)return;if(!file.type.startsWith('image/')){setNotice('Escolha uma imagem.');return;}if(file.size>15*1024*1024){setNotice('Escolha uma imagem com até 15 MB.');return;}setCrop({url:URL.createObjectURL(file),file,target:fileTarget.current,centerX:.5,centerY:.5,size:25,displayWidth:0,displayHeight:0});};
 const applyCrop=async()=>{
  if(!crop||!cropImage.current)return;
  const img=cropImage.current,side=Math.min(img.naturalWidth,img.naturalHeight)*crop.size/100;
  const x=Math.max(0,Math.min(img.naturalWidth-side,crop.centerX*img.naturalWidth-side/2));
  const y=Math.max(0,Math.min(img.naturalHeight-side,crop.centerY*img.naturalHeight-side/2));
  const canvas=document.createElement('canvas');canvas.width=256;canvas.height=256;
  const ctx=canvas.getContext('2d');if(!ctx)return;ctx.drawImage(img,x,y,side,side,0,0,256,256);
  let result=canvas.toDataURL('image/jpeg',.88);
  for(const quality of [.74,.58,.42]){if(result.length<=100000)break;result=canvas.toDataURL('image/jpeg',quality);}
  if(result.length>100000){setNotice('O recorte ficou grande demais. Tente outra imagem.');return;}
  if(crop.target)update(crop.target,{avatarDataUrl:result,censor:null});
  else if(draft.accounts.length<30)setDraft(old=>({...old,accounts:[...old.accounts,{id:uid(),profileId:null,sourceName:'Conta adicionada por imagem',sourceHandle:'Dados manuais',avatarDataUrl:result,posts:'',followers:'',following:'',price:'',priceMode:'auto',isNew:false,censor:null}]}));
  setCrop(null);
 };
 const valid=draft.accounts.length>0&&draft.accounts.every(a=>numeric(a.posts)!==null&&!Number.isNaN(numeric(a.posts))&&(a.followersApproximate?Boolean(normalizeFollowerLabel(a.followersLabel||''))&&a.priceMode==='manual':numeric(a.followers)!==null&&!Number.isNaN(numeric(a.followers)))&&!Number.isNaN(numeric(a.following))&&/^(?:R\$\s*)?\d[\d., ]*$/.test(a.price.trim()));
 const adCopyText=useMemo(()=>[draft.title.trim(),draft.items.filter(item=>item.text.trim()).map(item=>`• ${item.text.trim()}`).join('\n'),draft.cta.trim()].filter(Boolean).join('\n\n'),[draft.title,draft.items,draft.cta]);
 const listCopyText=useMemo(()=>[draft.title.trim(),...orderedAccounts.map((account,index)=>{
  const handle=normalizeHandle(account.sourceHandle);
  const profileLine=`${index+1}. @${handle||account.sourceHandle} · ${prettyFollowers(account)} seguidores${account.followersApproximate?' (aproximado)':''} · ${money(account.price)}`;
  return handle?`${profileLine}\n${profileUrl(handle)}`:profileLine;
 }),draft.cta.trim()].filter(Boolean).join('\n\n'),[draft.title,orderedAccounts,draft.cta]);
 useEffect(()=>setCopiedText(false),[adCopyText,listCopyText]);
 const payload=()=>({...draft,id:listingId,viewMode,accounts:orderedAccounts.map(a=>({...a,posts:numeric(a.posts),followers:a.followersApproximate?null:numeric(a.followers),followersLabel:a.followersApproximate?normalizeFollowerLabel(a.followersLabel||''):'',followersApproximate:a.followersApproximate===true,following:numeric(a.following)})),items:draft.items.map(({icon,text})=>({icon,text}))});
 const copyAdText=async()=>{if(!adCopyText){setNotice('Escreva algum texto antes de copiar.');return;}try{await navigator.clipboard.writeText(adCopyText);}catch{const field=document.createElement('textarea');field.value=adCopyText;field.style.position='fixed';field.style.opacity='0';document.body.appendChild(field);field.select();const copied=document.execCommand('copy');field.remove();if(!copied){setNotice('Não foi possível copiar o texto neste navegador.');return;}}setCopiedText(true);setNotice('Texto copiado. Cole-o separadamente ao publicar o anúncio.');};
 const copyList=async()=>{if(!draft.accounts.length){setNotice('Adicione perfis antes de copiar a lista.');return;}try{await navigator.clipboard.writeText(listCopyText);}catch{const field=document.createElement('textarea');field.value=listCopyText;field.style.position='fixed';field.style.opacity='0';document.body.appendChild(field);field.select();const copied=document.execCommand('copy');field.remove();if(!copied){setNotice('Não foi possível copiar a lista neste navegador.');return;}}setCopiedText(true);setNotice('Lista copiada com @, seguidores, preços e links.');};
 const save=async()=>{if(!draft.accounts.length)return;setSaving(true);try{const j=await api('save',payload());setListingId(j.id);await load();setNotice(`${viewMode==='list'?'Lista':'Anúncio'} #${j.id} salvo. Os dados deste lote poderão ser reutilizados.`);}catch(e){setNotice((e as Error).message);}finally{setSaving(false);}};
 const download=async()=>{if(!preview.current)return;if(!valid){setNotice('Informe posts, seguidores e preço de todas as contas antes de exportar.');return;}setExporting(true);try{const saved=await api('save',payload());setListingId(saved.id);await load();await document.fonts.ready;const imgs=Array.from(preview.current.querySelectorAll('img'));await Promise.all(imgs.map(img=>img.decode().catch(()=>{})));const png=await toPng(preview.current,{pixelRatio:1,width:1080,height:preview.current.scrollHeight,style:{transform:'none',position:'static'},backgroundColor:'#ffffff',cacheBust:true});const link=document.createElement('a');link.href=png;link.download=`anuncio-${draft.accounts.length}-contas-${new Date().toISOString().slice(0,10)}.png`;link.click();setNotice('PNG 1080px baixado e lote salvo.');}catch(e){setNotice('Não foi possível gerar o PNG: '+(e as Error).message);}finally{setExporting(false);}};
 const restore=(listing:Listing)=>{setSortOrder('manual');setListingId(listing.id);setDraft({title:listing.title,accounts:listing.accounts.map(a=>({...a,censor:a.censor||null,posts:metric(a.posts),followers:metric(a.followers),followersLabel:a.followersLabel,followersApproximate:a.followersApproximate===true,following:metric(a.following),priceMode:a.priceMode||'manual'})),items:listing.items.map(i=>({...i,id:uid()})),cta:listing.cta,showFollowing:listing.showFollowing,followersFontSize:listing.followersFontSize||29});setViewMode(listing.viewMode||'grid');setNotice(`${listing.viewMode==='list'?'Lista':'Anúncio'} #${listing.id} carregado.`);};
 const removeListing=async(id:number)=>{try{await api('delete',{id});if(listingId===id)setListingId(null);await load();setNotice(`Anúncio #${id} removido.`);}catch(e){setNotice((e as Error).message);}};
 const priceRulesValid=priceBands.length>=2&&priceBands[priceBands.length-1]?.max===''&&priceBands.slice(0,-1).every((band,index,rows)=>band.max.trim()!==''&&Number.isInteger(Number(band.max))&&Number(band.max)>=0&&(index===0||Number(band.max)>Number(rows[index-1].max)));
 return <div className="ad-builder">
  {!inventoryOpen&&<div className="ad-toolbar"><div><strong>{viewMode==='grid'?'Um anúncio, várias contas':'Lista de perfis'}</strong><p>{viewMode==='grid'?'Monte e revise a arte visual com as fotos e métricas das contas.':'Capture seguidores pela extensão, ajuste preços e copie a lista pronta.'}</p></div><div className="ad-toolbar-actions"><span className="ad-count">{draft.accounts.length} conta(s)</span><button className="button secondary" onClick={()=>{setDraft(empty());setListingId(null);setSelected([]);setSortOrder('manual');setBulkHandles('');setNotice(viewMode==='list'?'Nova lista iniciada.':'Novo anúncio iniciado.')}}><Plus size={16}/>Novo</button><button className="button secondary" disabled={!draft.accounts.length||saving} onClick={()=>void save()}><Save size={16}/>{saving?'Salvando…':viewMode==='list'?'Salvar lista':'Salvar lote'}</button>{viewMode==='list'?<button className="button secondary" disabled={!draft.accounts.length} onClick={()=>void copyList()}><Copy size={15}/>{copiedText?'Lista copiada':'Copiar lista'}</button>:<button className="button primary" disabled={!valid||exporting} onClick={()=>void download()}><Download size={16}/>{exporting?'Gerando…':'Baixar PNG'}</button>}</div></div>}
  <div className="ad-view-switch" role="tablist" aria-label="Formato do anúncio"><button type="button" role="tab" aria-selected={!inventoryOpen&&viewMode==='grid'} className={!inventoryOpen&&viewMode==='grid'?'active':''} onClick={()=>{setInventoryOpen(false);setViewMode('grid');}}><LayoutGrid size={16}/>Grade visual</button><button type="button" role="tab" aria-selected={!inventoryOpen&&viewMode==='list'} className={!inventoryOpen&&viewMode==='list'?'active':''} onClick={()=>{setInventoryOpen(false);setViewMode('list');}}><List size={16}/>Lista</button><button type="button" role="tab" aria-selected={inventoryOpen} className={inventoryOpen?'active':''} onClick={()=>{setInventoryOpen(true);void load().catch(e=>setNotice((e as Error).message));}}><Search size={16}/>Todos os perfis</button><span>{inventoryOpen?'Consulte seguidores de todas as contas':viewMode==='grid'?'Fotos, métricas e imagem PNG':'Tabela editável e texto para copiar'}</span></div>
  {notice&&<div className="ad-notice" role="status"><span>{notice}</span><button onClick={()=>setNotice('')} aria-label="Fechar aviso"><X size={16}/></button></div>}
  {inventoryOpen&&<AdProfileInventory profiles={data.profiles} metrics={data.metrics} accessStatus={data.access_status||{}} included={draft.accounts.map(a=>a.profileId||'')} batch={metricBatch} archiving={archivingProfiles} onCapture={profiles=>startMetricBatch(true,profiles)} onAdd={ids=>{addProfiles(ids);setInventoryOpen(false);}} onArchive={ids=>void archiveProfiles(ids)} onArchiveExpired={ids=>void archiveProfiles(ids,'expired_mlabs')} onStop={stopMetricBatch} onContinue={continueMetricBatch} onRefresh={()=>void load().catch(error=>setNotice('Não consegui atualizar os dados: '+(error as Error).message))} price={followers=>suggestedPrice(followers,priceBands)}/>}
  {!inventoryOpen&&viewMode==='grid'&&<div className="ad-layout"><div className="ad-controls">
   <section className="white-panel ad-panel"><div className="ad-panel-heading"><div className="ad-step">1</div><div><h2>Adicionar contas</h2><p>Use os perfis que já estão no Editor. Nome, @ e foto são importados automaticamente.</p></div></div>
    <div className="ad-picker-search"><Search size={16}/><input aria-label="Buscar perfil por nome ou @" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Buscar perfil por nome ou @"/></div>
    <div className="ad-picker-list">{visible.map(p=><label key={p.id} className="ad-picker-row"><input type="checkbox" checked={selected.includes(p.id)} onChange={e=>setSelected(old=>e.target.checked?[...old,p.id]:old.filter(id=>id!==p.id))}/><span className="ad-picker-avatar">{p.avatar?<img src={'/api/ads/avatar/'+encodeURIComponent(p.id)} alt=""/>:p.name.slice(0,1).toUpperCase()}</span><span className="ad-picker-name"><strong>{p.name}</strong><small>{p.handle}</small></span>{draft.accounts.some(a=>a.profileId===p.id)&&<em>no lote</em>}</label>)}{!visible.length&&<p className="ad-picker-empty">Nenhum perfil encontrado. Crie a identidade no Editor ou adicione uma conta por imagem.</p>}</div>
    <div className="ad-panel-actions"><button className="button primary" disabled={!selected.length||draft.accounts.length>=30} onClick={()=>addProfiles(selected)}><Plus size={15}/>Adicionar {selected.length||''} selecionada(s)</button><button className="button secondary" disabled={!visible.length||draft.accounts.length>=30} onClick={()=>addProfiles(visible.map(p=>p.id))}>Adicionar exibidos</button><button className="button secondary" disabled={draft.accounts.length>=30} onClick={()=>openImage(null)}><Camera size={15}/>Usar print</button></div>
   </section>
   <section className="white-panel ad-panel"><div className="ad-panel-heading"><div className="ad-step">2</div><div><h2>Dados de cada conta</h2><p>Busque posts e seguidores públicos pela extensão ou ajuste os números manualmente. Salve o lote para reutilizá-los.</p></div></div>
    <div className="ad-metric-tools"><div className="ad-metric-actions"><button className="button secondary" disabled={!draft.accounts.length||['starting','running','paused'].includes(metricBatch?.status||'')} onClick={()=>startMetricBatch(false)}><Search size={15}/>Buscar métricas pelo Instagram</button>{metricBatch&&['starting','running','paused'].includes(metricBatch.status)&&<button className="button secondary" onClick={stopMetricBatch}><Square size={14}/>Parar</button>}{metricBatch?.status==='paused'&&<button className="button primary" onClick={continueMetricBatch}><RotateCcw size={15}/>Continuar após login</button>}</div>
     {metricBatch&&<div className={`ad-metric-status is-${metricBatch.status}`} role="status"><span className="ad-metric-status-icon">{['starting','running'].includes(metricBatch.status)?<LoaderCircle size={16}/>:metricBatch.status==='complete'?<Check size={16}/>:<X size={16}/>}</span><div><strong>{metricBatch.status==='starting'?'Conectando à extensão…':metricBatch.status==='running'?`Lendo ${metricBatch.handle?'@'+metricBatch.handle:'perfis'}${metricBatch.total?` · ${metricBatch.current}/${metricBatch.total}`:''}`:metricBatch.status==='paused'?'Ação manual necessária':metricBatch.status==='complete'?`${metricBatch.updated??0} perfil(is) atualizado(s)`:metricBatch.status==='cancelled'?'Busca interrompida':'Não foi possível iniciar'}</strong><small>{metricBatch.message}</small></div></div>}
     <p className="ad-metric-help">Requer a extensão Wallace Studio · Métricas do Instagram no Edge/Chrome. Ela usa uma aba e lê apenas números visíveis; se aparecer login ou CAPTCHA, a busca pausa para você resolver manualmente.</p>
    </div>
    <div className="ad-lot-tools"><button className="button secondary" disabled={!draft.accounts.length} onClick={openBulkCensor}><EyeOff size={15}/>Censurar @ nas fotos do lote</button><label>Ordenar por<select aria-label="Ordenar contas por seguidores" value={sortOrder} disabled={!draft.accounts.length} onChange={e=>setSortOrder(e.target.value as SortOrder)}><option value="manual">Ordem adicionada</option><option value="followers-desc">Seguidores: maior para menor</option><option value="followers-asc">Seguidores: menor para maior</option></select></label></div>
    <p className="ad-sort-help">Na ordenação por seguidores, contas sem número ficam no fim. A ordem escolhida também sai na prévia e no PNG.</p>
    <div className="ad-image-options"><label className="ad-check-toggle"><input type="checkbox" checked={draft.showFollowing} onChange={e=>setDraft(old=>({...old,showFollowing:e.target.checked}))}/>Mostrar número de contas seguidas na arte</label><label className="ad-followers-font">Tamanho da fonte dos seguidores <strong>{draft.followersFontSize}px</strong><span><small>Menor</small><input aria-label="Aumentar ou diminuir fonte dos seguidores" type="range" min="20" max="52" step="1" value={draft.followersFontSize} onChange={e=>setDraft(old=>({...old,followersFontSize:Number(e.target.value)}))}/><small>Maior</small></span></label></div>
    {!draft.accounts.length?<div className="ad-empty">Selecione contas acima para começar.</div>:<div className="ad-account-list">{orderedAccounts.map((a,index)=><div className="ad-edit-account" key={a.id}>
     <div className="ad-edit-head"><span className="ad-edit-index">{index+1}</span><div><strong>{a.sourceName}</strong><small>{a.sourceHandle||'Conta manual'} · dados internos</small></div><div className="ad-row-actions"><button aria-label="Subir conta" title="Subir" disabled={!index||sortOrder!=='manual'} onClick={()=>move(a.id,-1)}><ArrowUp size={15}/></button><button aria-label="Descer conta" title="Descer" disabled={index===orderedAccounts.length-1||sortOrder!=='manual'} onClick={()=>move(a.id,1)}><ArrowDown size={15}/></button><button aria-label="Remover conta" title="Remover" onClick={()=>setDraft(old=>({...old,accounts:old.accounts.filter(x=>x.id!==a.id)}))}><Trash2 size={15}/></button></div></div>
     <div className="ad-edit-grid"><label>Posts<input inputMode="decimal" value={a.posts} onChange={e=>update(a.id,{posts:e.target.value})} placeholder="33"/></label><label>Seguidores<input inputMode="decimal" aria-label={a.followersApproximate?'Seguidores aproximados; informe um número exato para usar uma sugestão de preço':'Seguidores'} value={a.followersApproximate?a.followersLabel||'':a.followers} onChange={e=>updateFollowers(a.id,e.target.value)} placeholder="27,3 mil"/>{a.followersApproximate&&<small>Aproximado · preço manual obrigatório</small>}</label><label>Seguindo (opcional)<input inputMode="decimal" value={a.following} onChange={e=>update(a.id,{following:e.target.value})} placeholder="—"/></label><label>Preço <span className="ad-currency-prefix">R$</span><input inputMode="decimal" value={a.price} onChange={e=>update(a.id,{priceMode:'manual',price:e.target.value})} placeholder="650,00"/></label></div>
     <div className="ad-edit-bottom"><button className="ad-avatar-button" onClick={()=>openImage(a.id)}><Camera size={14}/>{avatarUrl(a)?'Trocar foto':'Adicionar foto'}</button><button className="ad-censor-button" onClick={()=>openCensor(a)}>{a.censor?'Editar censura':'Censurar texto/@'}</button>{a.censor&&<button className="ad-clear-censor" onClick={()=>update(a.id,{censor:null})}>Remover censura</button>}<label><input type="checkbox" checked={a.isNew} onChange={e=>update(a.id,{isNew:e.target.checked})}/>Selo NOVO</label></div>
    </div>)}</div>}
   </section>
   <section className="white-panel ad-panel"><div className="ad-panel-heading"><div className="ad-step">3</div><div><h2>Texto para copiar</h2><p>Título, checklist e chamada ficam separados da arte. Copie e cole no local onde vai publicar.</p></div></div>
    <label className="ad-full-label">Título<input value={draft.title} maxLength={90} onChange={e=>setDraft(old=>({...old,title:e.target.value}))}/></label>
    <label className="ad-full-label">Chamada<input value={draft.cta} maxLength={180} onChange={e=>setDraft(old=>({...old,cta:e.target.value}))}/></label>
    <div className="ad-items">{draft.items.map(i=><div className="ad-item" key={i.id}><select aria-label="Ícone do item" value={i.icon} onChange={e=>editItem(i.id,{icon:e.target.value as IconKind})}><option value="page">●</option><option value="mail">✔</option><option value="check">✓</option><option value="woman">👩🏻</option><option value="man">👨🏻</option></select><input aria-label="Texto do item" value={i.text} maxLength={90} onChange={e=>editItem(i.id,{text:e.target.value})}/><button aria-label="Remover item" onClick={()=>setDraft(old=>({...old,items:old.items.filter(x=>x.id!==i.id)}))}><X size={15}/></button></div>)}</div>
    <button className="button secondary" disabled={draft.items.length>=12} onClick={()=>setDraft(old=>({...old,items:[...old.items,{id:uid(),icon:'check',text:''}]}))}><Plus size={14}/>Adicionar item</button>
    <div className="ad-copy-panel"><div className="ad-copy-head"><div><strong>Prévia do texto</strong><small>Esse bloco não será incluído no PNG.</small></div><button className="button secondary" disabled={!adCopyText.trim()} onClick={()=>void copyAdText()}><Copy size={15}/>{copiedText?'Copiado':'Copiar texto'}</button></div><pre className="ad-copy-output">{adCopyText||'Digite o título, os itens e a chamada para montar o texto.'}</pre></div>
   </section>
  </div><div className="ad-right">
   <section className="white-panel ad-preview-panel"><div className="ad-preview-heading"><div><h2><Megaphone size={18}/>Prévia do anúncio</h2><p>O PNG contém somente as fotos e métricas do lote. O texto fica separado para copiar.</p></div><span>1080 px</span></div>
    <div className="ad-preview-viewport" ref={previewBox}>{draft.accounts.length?<div className="ad-preview-height" style={{height:previewHeight}}><div className="ad-card" ref={preview} style={{transform:`scale(${scale})`}}><div className="ad-card-accounts">{orderedAccounts.map((a,index)=><div className="ad-card-account" key={a.id}><div className="ad-card-avatar"><Avatar account={a}/><CensorMask rect={a.censor}/>{a.isNew&&<b>NOVO</b>}</div><div className="ad-card-stats"><div><strong>{pretty(a.posts)}</strong><span>posts</span></div><div><strong title={!a.followersApproximate&&numeric(a.followers)!==null?`${numeric(a.followers)!.toLocaleString('pt-BR')} seguidores exatos`:undefined} style={{fontSize:draft.followersFontSize}}>{prettyFollowers(a)}</strong><span>seguidores</span></div>{draft.showFollowing&&<div><strong>{pretty(a.following)}</strong><span>seguindo</span></div>}<b className="ad-price">{money(a.price)}</b></div>{index<orderedAccounts.length-1&&<div className="ad-card-separator"/>}</div>)}</div></div></div>:<div className="ad-preview-empty"><Megaphone size={30}/><strong>A prévia aparece aqui</strong><span>Adicione um perfil do Editor ou um print.</span></div>}</div>
    <p className="ad-preview-note">{valid?'Pronto para baixar. Revise os números antes de compartilhar.':'Preencha posts, seguidores e preço de cada conta para habilitar o PNG.'}</p>
   </section>
   <section className="white-panel ad-history"><div className="ad-history-head"><div><h2>Anúncios salvos</h2><p>Reabra um lote para atualizar números ou gerar outro PNG.</p></div><span>{data.listings.length}</span></div>{!data.listings.length?<p className="ad-history-empty">Nenhum anúncio salvo ainda.</p>:<div className="ad-history-list">{data.listings.map(l=><div key={l.id}><button onClick={()=>restore(l)}><strong>{l.title}</strong><small>{l.accounts.length} conta(s) · {new Date(l.created+'Z').toLocaleDateString('pt-BR')}</small></button><button aria-label={`Excluir anúncio ${l.id}`} title="Excluir anúncio salvo" onClick={()=>void removeListing(l.id)}><Trash2 size={15}/></button></div>)}</div>}</section>
  </div></div>}
  {!inventoryOpen&&viewMode==='list'&&<div className="ad-list-layout">
   <div className="ad-list-controls">
    <section className="white-panel ad-panel">
     <div className="ad-panel-heading"><div className="ad-step">1</div><div><h2>Adicionar perfis</h2><p>Escolha contas do Editor ou cole vários @/links. A extensão captura seguidores visíveis.</p></div></div>
     <div className="ad-picker-search"><Search size={16}/><input aria-label="Buscar perfil do Editor" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Buscar perfil por nome ou @"/></div>
     <div className="ad-picker-list">{visible.map(profile=><label key={profile.id} className="ad-picker-row"><input type="checkbox" checked={selected.includes(profile.id)} onChange={e=>setSelected(old=>e.target.checked?[...old,profile.id]:old.filter(id=>id!==profile.id))}/><span className="ad-picker-avatar">{profile.avatar?<img src={'/api/ads/avatar/'+encodeURIComponent(profile.id)} alt=""/>:profile.name.slice(0,1).toUpperCase()}</span><span className="ad-picker-name"><strong>{profile.name}</strong><small>{profile.handle}</small></span>{draft.accounts.some(account=>account.profileId===profile.id)&&<em>na lista</em>}</label>)}{!visible.length&&<p className="ad-picker-empty">Nenhum perfil do Editor corresponde à busca.</p>}</div>
     <div className="ad-panel-actions"><button className="button primary" disabled={!selected.length||draft.accounts.length>=30} onClick={()=>addProfiles(selected)}><Plus size={15}/>Adicionar selecionados</button><button className="button secondary" disabled={!visible.length||draft.accounts.length>=30} onClick={()=>addProfiles(visible.map(profile=>profile.id))}>Adicionar exibidos</button></div>
     <label className="ad-list-bulk-label">Ou cole @s/links do Instagram, um por linha<textarea value={bulkHandles} onChange={e=>setBulkHandles(e.target.value)} placeholder="@perfil1\nhttps://www.instagram.com/perfil2/" rows={4}/></label>
     <button className="button secondary ad-list-add-links" disabled={!bulkHandles.trim()||draft.accounts.length>=30} onClick={addManualProfiles}><Plus size={15}/>Adicionar perfis colados</button>
    </section>
    <section className="white-panel ad-panel">
     <div className="ad-panel-heading"><div className="ad-step">2</div><div><h2>Capturar seguidores</h2><p>A extensão abre uma aba do Instagram e visita cada perfil da lista em sequência.</p></div></div>
     <div className="ad-metric-tools ad-list-capture"><div className="ad-metric-actions"><button className="button primary" disabled={!draft.accounts.length||['starting','running','paused'].includes(metricBatch?.status||'')} onClick={()=>startMetricBatch(true)}><Search size={15}/>Capturar seguidores pela extensão</button>{metricBatch&&['starting','running','paused'].includes(metricBatch.status)&&<button className="button secondary" onClick={stopMetricBatch}><Square size={14}/>Parar</button>}{metricBatch?.status==='paused'&&<button className="button secondary" onClick={continueMetricBatch}><RotateCcw size={15}/>Continuar após login</button>}</div>
      {metricBatch&&<div className={`ad-metric-status is-${metricBatch.status}`} role="status"><span className="ad-metric-status-icon">{['starting','running'].includes(metricBatch.status)?<LoaderCircle size={16}/>:metricBatch.status==='complete'?<Check size={16}/>:<X size={16}/>}</span><div><strong>{metricBatch.status==='starting'?'Conectando à extensão…':metricBatch.status==='running'?`Lendo @${metricBatch.handle||'perfil'} · ${metricBatch.current}/${metricBatch.total}`:metricBatch.status==='paused'?'Login ou verificação necessária':metricBatch.status==='complete'?`${metricBatch.updated??0} perfil(is) lido(s)`:metricBatch.status==='cancelled'?'Captura interrompida':'Não foi possível iniciar'}</strong><small>{metricBatch.message}</small></div></div>}
      <p className="ad-metric-help">Somente o número público de seguidores é lido neste modo. A extensão não usa API paga; login ou verificação ficam sob seu controle.</p>
     </div>
    </section>
    <section className="white-panel ad-panel ad-list-settings">
     <div className="ad-panel-heading"><div className="ad-step">3</div><div><h2>Texto e preços</h2><p>Contagens exatas podem gerar uma sugestão. Se o Instagram mostrar apenas “10,3 mil”, o valor fica aproximado e o preço precisa ser informado manualmente.</p></div></div>
     <label className="ad-full-label">Título da lista<input value={draft.title} maxLength={90} onChange={e=>setDraft(old=>({...old,title:e.target.value}))}/></label>
     <label className="ad-full-label">Chamada final<input value={draft.cta} maxLength={180} onChange={e=>setDraft(old=>({...old,cta:e.target.value}))}/></label>
     <details className="ad-price-rules" open>
      <summary><Tag size={15}/> Faixas para preço sugerido <span>editar regras</span></summary>
      <p>Os valores iniciais foram preenchidos a partir dos exemplos enviados. A faixa sem preço exige revisão manual.</p>
      {!priceRulesValid&&<div className="ad-price-warning">Confira os limites: precisam crescer de cima para baixo, e a última faixa fica sem limite.</div>}
      <div className="ad-price-rule-list">{priceBands.map((band,index)=>{
       const start=index===0?0:(Number(priceBands[index-1]?.max||0)+1);
       return <div className="ad-price-rule" key={index}><span>{Intl.NumberFormat('pt-BR').format(start)}–{band.max?Intl.NumberFormat('pt-BR').format(Number(band.max)):'acima'}</span>{index<priceBands.length-1?<label>Até<input aria-label={`Limite superior da faixa ${index+1}`} type="number" min="0" step="1" value={band.max} onChange={e=>editPriceBand(index,{max:e.target.value})}/></label>:<small>Última faixa</small>}<label>R$<input aria-label={`Preço da faixa ${index+1}`} type="number" min="0" step="10" value={band.price} onChange={e=>editPriceBand(index,{price:e.target.value})} placeholder="Revisar"/></label></div>;
      })}</div>
      <small className="ad-price-rules-note">Preço vazio = pedir revisão manual. Digite o preço como valor em reais.</small>
     </details>
    </section>
   </div>
   <div className="ad-list-results">
    <section className="white-panel ad-panel ad-list-table-panel">
     <div className="ad-list-table-head"><div><div className="ad-panel-heading"><div className="ad-step">4</div><div><h2>Perfis da lista</h2><p>{draft.accounts.length} de 30 · números capturados ou editáveis</p></div></div></div><label>Ordenar por<select aria-label="Ordenar lista por seguidores" value={sortOrder} onChange={e=>setSortOrder(e.target.value as SortOrder)}><option value="manual">Ordem adicionada</option><option value="followers-desc">Maior para menor</option><option value="followers-asc">Menor para maior</option></select></label></div>
     {!orderedAccounts.length?<div className="ad-empty">Adicione perfis ou cole @s acima para começar.</div>:<div className="ad-list-table-scroll"><table className="ad-list-table"><thead><tr><th>Perfil</th><th>Seguidores</th><th>Preço</th><th aria-label="Ações"/></tr></thead><tbody>{orderedAccounts.map((account,index)=>{
      const handle=normalizeHandle(account.sourceHandle),auto=account.priceMode!=='manual';
      return <tr key={account.id}><td><div className="ad-list-profile"><span className="ad-list-profile-index">{index+1}</span><div><strong>{account.sourceName||'@'+handle}</strong>{handle?<a href={profileUrl(handle)} target="_blank" rel="noreferrer">@{handle}<ExternalLink size={12}/></a>:<small>Adicione um @</small>}</div></div></td><td><label className="ad-list-metric"><input inputMode="decimal" aria-label={`Seguidores de @${handle}`} value={account.followersApproximate?account.followersLabel||'':account.followers} onChange={e=>updateFollowers(account.id,e.target.value)} placeholder="Capturar"/><span>{account.followersApproximate?'aproximado · preço manual':'seguidores'}</span></label></td><td><div className="ad-list-price-field"><label><span>R$</span><input inputMode="decimal" aria-label={`Preço de @${handle}`} value={account.price} onChange={e=>update(account.id,{priceMode:'manual',price:e.target.value})} placeholder="Definir"/></label><small className={auto?'suggested':'manual'}>{account.followersApproximate?'Manual obrigatório':auto?(account.price?'Sugerido':'Revisar faixa'):'Manual'}</small>{!auto&&!account.followersApproximate&&<button type="button" onClick={()=>useSuggestedPrice(account)}>Usar sugestão</button>}</div></td><td><button className="ad-list-remove" aria-label={`Remover @${handle||account.sourceHandle}`} title="Remover perfil" onClick={()=>setDraft(old=>({...old,accounts:old.accounts.filter(item=>item.id!==account.id)}))}><Trash2 size={15}/></button></td></tr>;
     })}</tbody></table></div>}
    </section>
    <section className="white-panel ad-panel ad-list-output">
     <div className="ad-copy-head"><div><h2>Texto pronto para copiar</h2><small>Inclui @, seguidores, preço e link de cada perfil.</small></div><button className="button primary" disabled={!draft.accounts.length} onClick={()=>void copyList()}><Copy size={15}/>{copiedText?'Copiado':'Copiar lista'}</button></div>
     <pre className="ad-copy-output">{listCopyText||'Adicione perfis para montar a lista.'}</pre>
    </section>
    <section className="white-panel ad-history"><div className="ad-history-head"><div><h2>Listas e anúncios salvos</h2><p>Ao abrir um anúncio antigo, ele volta para a Grade visual.</p></div><span>{data.listings.length}</span></div>{!data.listings.length?<p className="ad-history-empty">Nenhum lote salvo ainda.</p>:<div className="ad-history-list">{data.listings.map(listing=><div key={listing.id}><button onClick={()=>restore(listing)}><strong>{listing.title}</strong><small>{listing.accounts.length} conta(s) · {new Date(listing.created+'Z').toLocaleDateString('pt-BR')}</small></button><button aria-label={`Excluir anúncio ${listing.id}`} title="Excluir lote salvo" onClick={()=>void removeListing(listing.id)}><Trash2 size={15}/></button></div>)}</div>}</section>
   </div>
  </div>}
  <input ref={fileInput} type="file" accept="image/*" hidden onChange={e=>{selectImage(e.target.files?.[0]);e.target.value='';}}/>
  {crop&&<div className="ad-crop-backdrop" role="dialog" aria-modal="true" aria-label="Recortar foto do perfil"><div className="ad-crop-modal"><div className="ad-crop-title"><div><h2>Recortar foto da conta</h2><p>Clique no centro da foto no print e ajuste o tamanho do recorte.</p></div><button aria-label="Fechar" onClick={()=>setCrop(null)}><X size={18}/></button></div><div className="ad-crop-image" onClick={e=>{const rect=e.currentTarget.getBoundingClientRect();setCrop(old=>old&&({...old,centerX:(e.clientX-rect.left)/rect.width,centerY:(e.clientY-rect.top)/rect.height}));}}><img ref={cropImage} src={crop.url} alt="Imagem para selecionar foto do perfil" onLoad={e=>{const img=e.currentTarget;setCrop(old=>old&&({...old,displayWidth:img.clientWidth,displayHeight:img.clientHeight}));}}/><span style={{left:crop.centerX*crop.displayWidth,top:crop.centerY*crop.displayHeight,width:Math.min(crop.displayWidth,crop.displayHeight)*crop.size/100,aspectRatio:'1'}}/></div><label>Tamanho do recorte<input type="range" min="3" max="75" value={crop.size} onChange={e=>setCrop(old=>old&&({...old,size:Number(e.target.value)}))}/></label><div className="ad-panel-actions"><button className="button secondary" onClick={()=>setCrop(null)}>Cancelar</button><button className="button primary" onClick={()=>void applyCrop()}>Usar foto recortada</button></div></div></div>}
  {censorEditor&&<div className="ad-crop-backdrop" role="dialog" aria-modal="true" aria-label="Marcar área para censura"><div className="ad-crop-modal ad-censor-modal"><div className="ad-crop-title"><div><h2>{censorEditor.applyAll?'Censurar @ em todas as fotos':'Censurar palavra ou @'}</h2><p>{censorEditor.applyAll?'Marque a posição do @ nesta foto de referência. A mesma área será aplicada às fotos do lote, e você poderá ajustar cada perfil depois.':'Arraste sobre o texto ou identificador da foto. A área marcada ficará coberta no anúncio exportado.'}</p></div><button aria-label="Fechar" onClick={()=>setCensorEditor(null)}><X size={18}/></button></div><div className="ad-censor-image" ref={censorFrame} onPointerDown={startCensor} onPointerMove={dragCensor} onPointerUp={finishCensor} onPointerCancel={finishCensor}><img ref={censorImage} src={censorEditor.url} alt="Foto de referência para selecionar texto ou arroba a censurar"/><CensorMask rect={censorEditor.rect}/></div><div className="ad-censor-help">Clique e arraste para desenhar a tarja. Você pode editar ou remover a censura depois.</div><div className="ad-panel-actions"><button className="button secondary" onClick={()=>setCensorEditor(null)}>Cancelar</button><button className="button primary" disabled={!censorEditor.rect||censorEditor.rect.w<.025||censorEditor.rect.h<.025} onClick={saveCensor}>{censorEditor.applyAll?'Aplicar em todas as fotos':'Aplicar censura'}</button></div></div></div>}
 </div>;
}
