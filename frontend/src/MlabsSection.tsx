import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import MlabsPanel from './MlabsPanel';

type Channel='instagram'|'facebook_page';
 type StudioProfile={id:string;name?:string;handle:string;archived?:boolean;platform?:Channel};
const RECOVERY_TARGET='wallace-mlabs-recovery-profile-v1';
type ExploreDistributionDraft={profile:string;dailyGoal:number;nowCount:number;token:string};
type ProductionBatch={profile:string;handle:string;paths:string[];platform:Channel};
type ProductionBatchTransfer={token:string;batches:ProductionBatch[]};
const PRODUCTION_QUEUE_KEY='wallace-mlabs-production-queue-v1';
const PRODUCTION_SEEN_KEY='wallace-mlabs-production-seen-v1';
const readProductionQueue=():ProductionBatch[]=>{try{const value=JSON.parse(localStorage.getItem(PRODUCTION_QUEUE_KEY)||'[]');return Array.isArray(value)?value.filter((item:ProductionBatch)=>item&&typeof item.profile==='string'&&Array.isArray(item.paths)&&item.paths.length>0):[]}catch{return []}};
const readProductionSeen=():string[]=>{try{const value=JSON.parse(localStorage.getItem(PRODUCTION_SEEN_KEY)||'[]');return Array.isArray(value)?value.filter((item:unknown)=>typeof item==='string'):[]}catch{return []}};
export default function MlabsSection({busy,transfer,bulkTransfer,isVisible=true,channel='instagram',onTransferConsumed,onBulkTransferConsumed}:{busy:boolean;transfer?:{token:string;profile:string;paths:string[];platform?:Channel;distribution?:ExploreDistributionDraft};bulkTransfer?:ProductionBatchTransfer;isVisible?:boolean;channel?:Channel;onTransferConsumed?:(token:string)=>void;onBulkTransferConsumed?:(token:string)=>void}){
 const [profiles,setProfiles]=useState<StudioProfile[]>([]);
 const [profile,setProfile]=useState(''),[profileQuery,setProfileQuery]=useState(''),[profileListOpen,setProfileListOpen]=useState(false),[folder,setFolder]=useState(''),[paths,setPaths]=useState<string[]>([]),[error,setError]=useState('');
 const profilePickerListRef=useRef<HTMLDivElement|null>(null),profilePickerScrollTop=useRef(0);
 const [productionQueue,setProductionQueue]=useState<ProductionBatch[]>(readProductionQueue),[activeProductionProfile,setActiveProductionProfile]=useState(''),[productionNotice,setProductionNotice]=useState('');
 const productionSeen=useRef(new Set(readProductionSeen())),lastBulkTransfer=useRef(''),lastTransfer=useRef('');
 const [publishCount,setPublishCount]=useState(0);
 const [folderBusy,setFolderBusy]=useState(false);
 const [initialDistribution,setInitialDistribution]=useState<ExploreDistributionDraft>();
 const [executor,setExecutor]=useState<'windows'|'colab'>('windows');
 const [opening,setOpening]=useState(false),[opened,setOpened]=useState(false);
 const [coverPath,setCoverPath]=useState(''),[coverUrl,setCoverUrl]=useState(''),[coverSource,setCoverSource]=useState('none'),[coverBusy,setCoverBusy]=useState(false);
  const [publisherFeaturesReady,setPublisherFeaturesReady]=useState(false);
  const [fiveSlotScheduleReady,setFiveSlotScheduleReady]=useState(false);
  const [freeDistributionReady,setFreeDistributionReady]=useState(false);
  const [captionPerProfileReady,setCaptionPerProfileReady]=useState(false);
  const [testReelsFeatureReady,setTestReelsFeatureReady]=useState(false);
  const [testReelsAvailable,setTestReelsAvailable]=useState(false),[testReelsSaving,setTestReelsSaving]=useState(false),[testReelsBusy,setTestReelsBusy]=useState(false);
  const [testReelsOption,setTestReelsOption]=useState<'Manual'|'Automatico'>('Manual'),[testReelsCount,setTestReelsCount]=useState(0);
 const [caption,setCaption]=useState(''),[captionSource,setCaptionSource]=useState('none'),[captionBusy,setCaptionBusy]=useState(false),[captionLoading,setCaptionLoading]=useState(false);
 const selectedProfile=profiles.find(p=>p.id===profile&&(p.platform||'instagram')===channel);
 const instagramHandle=(selectedProfile?.handle||'').replace(/^@/,'');
 const instagramUrl=/^[A-Za-z0-9._]{1,30}$/.test(instagramHandle)?`https://www.instagram.com/${instagramHandle}/`:'';
 const activeProfiles=profiles.filter(p=>!p.archived&&(p.platform||'instagram')===channel);
 const profileNeedle=profileQuery.trim().toLocaleLowerCase().replace(/^@/,'');
 const visibleProfiles=profileNeedle?activeProfiles.filter(p=>(p.handle.replace(/^@/,'')+' '+(p.name||'')).toLocaleLowerCase().includes(profileNeedle)):activeProfiles;
  useLayoutEffect(()=>{
   if(!profileListOpen)return;
   const list=profilePickerListRef.current;
   if(list)list.scrollTop=profilePickerScrollTop.current;
  },[profileListOpen,visibleProfiles.length]);
 const productionVideoCount=productionQueue.filter(item=>item.platform===channel).reduce((total,item)=>total+item.paths.length,0);
 useEffect(()=>{try{localStorage.setItem(PRODUCTION_QUEUE_KEY,JSON.stringify(productionQueue))}catch{setError('Não foi possível persistir a fila de preparação da produção neste navegador.')}},[productionQueue]);
 function addProductionBatches(batches:ProductionBatch[]){let added=0;const additions:ProductionBatch[]=[];const queued=new Set(productionQueue.flatMap(batch=>batch.paths.map(path=>batch.profile+'\n'+path)));for(const batch of batches.filter(item=>item.platform===channel&&item.paths.length)){const fresh:string[]=[];for(const path of batch.paths){const key=batch.profile+'\n'+path;if(productionSeen.current.has(key)||queued.has(key))continue;productionSeen.current.add(key);queued.add(key);fresh.push(path);added++;}if(fresh.length)additions.push({...batch,paths:fresh});}if(additions.length){try{localStorage.setItem(PRODUCTION_SEEN_KEY,JSON.stringify([...productionSeen.current].slice(-10000)))}catch{}setProductionQueue(current=>{const next=current.map(item=>({...item,paths:[...item.paths]}));for(const batch of additions){const existing=next.find(item=>item.profile===batch.profile&&item.platform===batch.platform);if(existing)existing.paths=[...existing.paths,...batch.paths];else next.push(batch);}return next;});}return {added,additions};}
 function consumeProductionPaths(profileId:string,sentPaths:string[]){if(!profileId||!sentPaths.length)return;const sent=new Set(sentPaths);setProductionQueue(current=>current.map(item=>item.profile===profileId?{...item,paths:item.paths.filter(path=>!sent.has(path))}:item).filter(item=>item.paths.length));if(activeProductionProfile===profileId)setActiveProductionProfile('');setProductionNotice('');}
 function loadProductionBatch(batch:ProductionBatch){if(paths.length&&!(profile===batch.profile&&paths.length===batch.paths.length&&paths.every(path=>batch.paths.includes(path)))&&!window.confirm('Substituir os vídeos carregados no formulário? O lote recebido continua guardado na fila da produção.'))return;setProfile(batch.profile);setProfileQuery('');setProfileListOpen(false);setPaths(batch.paths);setFolder(batch.paths[0]?.replace(/[\\/][^\\/]+$/,'')||'');setActiveProductionProfile(batch.profile);setError('');}
  function searchProfile(value:string){profilePickerScrollTop.current=0;if(profilePickerListRef.current)profilePickerListRef.current.scrollTop=0;setProfileQuery(value);setProfile('');setOpened(false)}

 async function api(path:string,data?:unknown){
  const r=await fetch('/api/'+path,{
   method:data===undefined?'GET':'POST',
   headers:{'Content-Type':'application/json','X-Wallace-App':'1'},
   body:data===undefined?undefined:JSON.stringify(data)
  });
  const s=await r.json();
  if(!r.ok)throw Error(s.error||'Não foi possível concluir.');
  return s;
 }

 useEffect(()=>{
  api('editor/catalog')
   .then(s=>setProfiles(s.profiles))
   .catch(e=>setError(e.message))
 },[]);

 useEffect(()=>{
  if(!isVisible||!profiles.length)return;
  let target:{profile?:string;channel?:Channel}|null=null;
  try{target=JSON.parse(sessionStorage.getItem(RECOVERY_TARGET)||'null')}catch{}
  if(!target?.profile||target.channel!==channel)return;
  const match=profiles.find(item=>item.id===target!.profile&&!item.archived&&(item.platform||'instagram')===channel);
  if(!match){sessionStorage.removeItem(RECOVERY_TARGET);return}
  setProfile(match.id);setProfileQuery('');setProfileListOpen(false);setOpened(false);
  sessionStorage.removeItem(RECOVERY_TARGET);
  let attempts=0;
  const timer=window.setInterval(()=>{
   attempts++;
   const alert=document.getElementById('mlabs-access-profile-'+match.id);
   if(alert){window.clearInterval(timer);alert.scrollIntoView({behavior:'smooth',block:'center'})}
   else if(attempts>=20)window.clearInterval(timer);
  },150);
  return()=>window.clearInterval(timer);
 },[profiles,isVisible,channel]);

 useEffect(()=>{
  setProfile('');setProfileQuery('');setProfileListOpen(false);setPaths([]);setFolder('');setOpened(false);
 },[channel]);

 useEffect(()=>{
 api('mlabs/features')
   .then(s=>{
    setPublisherFeaturesReady(s.publisher_features?.cover_caption===true&&s.publisher_features?.daynight_schedule===true);
     setFreeDistributionReady(s.publisher_features?.free_distribution===true);
     setCaptionPerProfileReady(s.publisher_features?.caption_per_profile===true);
     setTestReelsFeatureReady(s.publisher_features?.test_reels===true);
     setFiveSlotScheduleReady(s.publisher_features?.five_slot_schedule===true);
   })
   .catch(e=>setError(e.message))
 },[]);

  useEffect(()=>{
  let current=true;
  if(!profile){setCoverPath('');setCoverUrl('');setCoverSource('none');return ()=>{current=false}}
  fetch(`/api/mlabs/cover?profile=${encodeURIComponent(profile)}`,{headers:{'X-Wallace-App':'1'}})
   .then(async response=>{const result=await response.json();if(!response.ok)throw Error(result.error||'Não foi possível carregar a capa desta conta.');return result})
   .then(result=>{if(current){setCoverPath(result.cover_path||'');setCoverUrl(result.cover_url||'');setCoverSource(result.source||'none')}})
   .catch(e=>{if(current)setError((e as Error).message)});
  return ()=>{current=false};
 },[profile]);

 useEffect(()=>{
  let current=true;
  setCaption('');setCaptionSource('none');
  if(!profile||!captionPerProfileReady){setCaptionLoading(false);return ()=>{current=false}}
  setCaptionLoading(true);
  fetch(`/api/mlabs/caption?profile=${encodeURIComponent(profile)}`,{headers:{'X-Wallace-App':'1'}})
   .then(async response=>{const result=await response.json();if(!response.ok)throw Error(result.error||'Não foi possível carregar a legenda desta conta.');return result})
   .then(result=>{if(current){setCaption(result.caption||'');setCaptionSource(result.source||'none')}})
   .catch(e=>{if(current)setError((e as Error).message)})
   .finally(()=>{if(current)setCaptionLoading(false)});
  return ()=>{current=false};
  },[profile,captionPerProfileReady]);

  useEffect(()=>{
   let current=true;
   setTestReelsAvailable(false);
   if(channel!=='instagram'||!profile||!testReelsFeatureReady)return ()=>{current=false};
   fetch(`/api/mlabs/test-reels?profile=${encodeURIComponent(profile)}`,{headers:{'X-Wallace-App':'1'}})
    .then(async response=>{const result=await response.json();if(!response.ok)throw Error(result.error||'Não foi possível consultar Reels de teste.');return result})
    .then(result=>{if(current)setTestReelsAvailable(result.available===true)})
    .catch(e=>{if(current)setError((e as Error).message)});
   return ()=>{current=false};
  },[profile,testReelsFeatureReady]);

  useEffect(()=>setTestReelsCount(paths.length),[folder,paths.length]);
  useEffect(()=>setPublishCount(paths.length),[paths]);

 async function uploadCover(file?:File){
  if(!file)return;
  if(!profile){setError('Escolha o perfil para salvar a capa fixa.');return}
  if(!/\.(png|jpe?g)$/i.test(file.name)){
   setError('Escolha uma imagem PNG ou JPEG para a capa.');
   return;
  }
  setCoverBusy(true);setError('');
  try{
   const form=new FormData();form.append('file',file);form.append('profile',profile);
   const response=await fetch('/api/mlabs/cover',{method:'POST',headers:{'X-Wallace-App':'1'},body:form});
   const result=await response.json();
   if(!response.ok)throw Error(result.error||'Não foi possível salvar a capa.');
   setCoverPath(result.cover_path||'');
   setCoverUrl(`${result.cover_url||''}?v=${Date.now()}`);
   setCoverSource('profile');
  }catch(e){setError((e as Error).message)}
  finally{setCoverBusy(false)}
 }

 async function clearCover(){
  if(!profile)return;
  setCoverBusy(true);setError('');
  try{
   const response=await fetch('/api/mlabs/cover',{method:'DELETE',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile})});
   const result=await response.json();
   if(!response.ok)throw Error(result.error||'Não foi possível remover a capa.');
   setCoverPath('');setCoverUrl('');setCoverSource('none');
  }catch(e){setError((e as Error).message)}
  finally{setCoverBusy(false)}
 }

 async function saveCaption(value=caption){
  if(!profile)return;
  setCaptionBusy(true);setError('');
  try{
   const result=await api('mlabs/caption',{profile,caption:value});
   setCaption(result.caption||'');setCaptionSource(result.source||'profile');
  }catch(e){setError((e as Error).message)}
  finally{setCaptionBusy(false)}
 }

 useEffect(()=>{
  if(transfer&&transfer.token!==lastTransfer.current&&transfer.paths.length>0&&(transfer.platform||'instagram')===channel&&profiles.some(p=>p.id===transfer.profile&&(p.platform||'instagram')===channel)){
   lastTransfer.current=transfer.token;
   const selected=profiles.find(p=>p.id===transfer.profile)!;
   const {added,additions}=addProductionBatches([{profile:transfer.profile,handle:selected.handle,paths:transfer.paths,platform:channel}]);
   const queued=productionQueue.find(item=>item.profile===transfer.profile&&item.platform===channel);
   const newPaths=additions.flatMap(item=>item.paths);
   const loadPaths=[...new Set([...(queued?.paths||[]),...newPaths])];
   const canAutoLoad=paths.length===0||activeProductionProfile===transfer.profile;
   if(canAutoLoad&&loadPaths.length){
    setProfile(transfer.profile);setProfileQuery('');setProfileListOpen(false);
    setPaths(loadPaths);setFolder(loadPaths[0].replace(/[\\/][^\\/]+$/,''));
    setActiveProductionProfile(transfer.profile);setInitialDistribution(transfer.distribution);setError('');
   }
   setProductionNotice(added?`${added} MP4(s) de ${selected.handle} chegaram do render. ${canAutoLoad?'O primeiro lote já está carregado no formulário.':'Seu formulário atual foi preservado; o lote está na fila de preparação.'} Nada será agendado até você confirmar.`:loadPaths.length?`${selected.handle} já está na fila e foi carregado para revisão.`:'Este MP4 já foi tratado anteriormente e não foi duplicado.');
   onTransferConsumed?.(transfer.token);
  }
 },[transfer?.token,profiles,channel,productionQueue,paths,activeProductionProfile]);

 useEffect(()=>{
  if(!bulkTransfer||lastBulkTransfer.current===bulkTransfer.token||!profiles.length)return;
  lastBulkTransfer.current=bulkTransfer.token;
  const available=bulkTransfer.batches.filter(batch=>batch.platform===channel&&profiles.some(p=>p.id===batch.profile&&(p.platform||'instagram')===channel));
  const {added,additions}=addProductionBatches(available);
  const skipped=available.reduce((total,batch)=>total+batch.paths.length,0)-added;
  const firstNew=additions[0];
  const firstExisting=firstNew?undefined:available.find(batch=>productionQueue.some(item=>item.profile===batch.profile&&item.platform===channel&&item.paths.some(path=>batch.paths.includes(path))));
  const first=firstNew||firstExisting;
  if(first){
   const existing=productionQueue.find(item=>item.profile===first.profile&&item.platform===channel);
   const sameProfileAdditions=additions.filter(item=>item.profile===first.profile).flatMap(item=>item.paths);
   const loadPaths=[...new Set([...(existing?.paths||[]),...sameProfileAdditions])];
   const canAutoLoad=paths.length===0||activeProductionProfile===first.profile;
   if(canAutoLoad){
    setProfile(first.profile);setProfileQuery('');setProfileListOpen(false);setPaths(loadPaths);
    setFolder(loadPaths[0]?.replace(/[\\/][^\\/]+$/,'')||'');setActiveProductionProfile(first.profile);setInitialDistribution(undefined);setError('');
   }
  }
  const preservedForm=!!first&&paths.length>0&&activeProductionProfile!==first.profile;
  setProductionNotice(added?`${added} vídeo(s) concluído(s) recebidos de ${available.length} perfil(is). ${first?(preservedForm?`${first.handle} entrou na fila; seu formulário atual foi preservado. `:`${first.handle} já está carregado no formulário. `):''}${skipped?`${skipped} já estavam na fila ou foram tratados. `:''}Revise e confirme o envio na mLabs.`:first?(preservedForm?`${first.handle} está na fila. Seu formulário atual foi preservado; use Carregar lote quando quiser.`:`${first.handle} já está carregado no formulário a partir da fila de produção.`):'Os vídeos deste lote já foram tratados ou os perfis não estão disponíveis nesta instância.');
  onBulkTransferConsumed?.(bulkTransfer.token);
 },[bulkTransfer?.token,profiles,channel,productionQueue]);

 async function chooseFolder(){
  if(folderBusy)return;
  setFolderBusy(true);
  try{
   setError('');
   const r=await api('choose-folder',{});
   if(!r.folder)return;

   const found=await api('mlabs/scan',{folder:r.folder});
   setFolder(r.folder);
   setPaths(found.paths);
  }catch(e){
   setPaths([]);
   setError((e as Error).message);
  }finally{
   setFolderBusy(false);
  }
 }

  async function openAccount(){
  if(!profile)return;
  setOpening(true);setError('');setOpened(false);
  try{await api('mlabs/open-account',{profile});setOpened(true)}
  catch(e){setError((e as Error).message)}
  finally{setOpening(false)}
  }

  async function saveTestReelsAvailability(available:boolean){
   if(!profile)return;
   setTestReelsSaving(true);setError('');
   try{
    const result=await api('mlabs/test-reels-availability',{profile,available});
    setTestReelsAvailable(result.available===true);
   }catch(e){setError((e as Error).message)}
   finally{setTestReelsSaving(false)}
  }

  async function publishTestReels(){
   if(!profile)throw Error('Escolha o perfil de destino.');
   if(!testReelsAvailable)throw Error('Confirme que Reels de teste está disponível nesta conta da mLabs.');
   const count=Math.max(0,Math.min(paths.length,Math.floor(testReelsCount)||0));
   if(!count)throw Error('Escolha pelo menos um vídeo da pasta.');
   setTestReelsBusy(true);setError('');
   try{
   const submittedPaths=paths.slice(0,count);
    await api('mlabs/send',{
     profile,
     paths:submittedPaths,
     mode:'test_reels',
     test_reels_option:testReelsOption,
     cover_path:coverPath,
     caption,
     executor
    });
    consumeProductionPaths(profile,submittedPaths);
    setPaths(current=>current.slice(count));
   }catch(e){setError((e as Error).message)}
   finally{setTestReelsBusy(false)}
  }

 return <MlabsPanel
   isVisible={isVisible}
   network={channel}
   profile={profile}
   handle={selectedProfile?.handle||''}
   itemCount={publishCount}
   disabled={busy}
   supportsDaynight={publisherFeaturesReady}
   supportsFiveSlots={fiveSlotScheduleReady}
   supportsFree={freeDistributionReady}
   initialDistribution={initialDistribution}
   setupContent={<>
  {(productionQueue.some(item=>item.platform===channel)||productionNotice)&&<section className="white-panel mlabs-production-bulk-queue">
   <details open={!!productionNotice}>
    <summary><strong>Fila de preparação da produção</strong><span>{productionQueue.filter(item=>item.platform===channel).length} perfil(is) · {productionVideoCount} vídeo(s)</span></summary>
    <p>Os renders foram carregados para revisão. Agendamento e publicação só acontecem quando você confirmar no formulário da mLabs.</p>
    {productionNotice&&<p role="status">{productionNotice}</p>}
    <div className="mlabs-production-bulk-list">{productionQueue.filter(item=>item.platform===channel).map(batch=>{
     const available=activeProfiles.some(item=>item.id===batch.profile);
     return <div className="mlabs-production-bulk-row" key={batch.profile}><span><strong>{batch.handle}</strong><small>{batch.paths.length} vídeo(s) pronto(s)</small></span><button type="button" className="button secondary" disabled={!available||busy} onClick={()=>loadProductionBatch(batch)}>{!available?'Perfil indisponível':profile===batch.profile&&activeProductionProfile===batch.profile?'Carregado no formulário':'Carregar lote'}</button></div>
    })}</div>
   </details>
  </section>}
  <section className="mlabs-publish-setup">
   <div className="mlabs-step-heading"><span>1</span><strong>Conta</strong></div>

   <label className="field-label">
    Perfil de destino
    <div className="mlabs-profile-picker">
     <input aria-label="Buscar perfil de destino" role="combobox" aria-expanded={profileListOpen} aria-controls="mlabs-publisher-profiles" aria-autocomplete="list" type="text" value={profileQuery||selectedProfile?.handle||''} onFocus={()=>setProfileListOpen(true)} onBlur={()=>window.setTimeout(()=>setProfileListOpen(false),120)} onKeyDown={event=>{if(event.key==='Escape'){setProfileListOpen(false);return}if(event.key==='ArrowDown'||event.key==='ArrowUp'){event.preventDefault();const options=Array.from(document.querySelectorAll<HTMLButtonElement>('#mlabs-publisher-profiles [role="option"]'));const current=options.indexOf(document.activeElement as HTMLButtonElement);const next=event.key==='ArrowDown'?Math.min(options.length-1,current+1):Math.max(0,current<0?0:current-1);options[next]?.focus()}}} onChange={e=>{searchProfile(e.target.value);setProfileListOpen(true)}} placeholder="Escolha ou busque um perfil" autoComplete="off"/>
     <button type="button" className="mlabs-profile-picker-toggle" aria-label={profileListOpen?'Fechar lista de perfis':'Abrir lista de perfis'} aria-expanded={profileListOpen} onMouseDown={event=>event.preventDefault()} onClick={()=>setProfileListOpen(open=>!open)}><span aria-hidden="true">{profileListOpen?'⌃':'⌄'}</span></button>
     {profileListOpen&&<div className="mlabs-profile-picker-menu">
      <div className="mlabs-profile-picker-menu-head"><strong>Perfis disponíveis</strong><span>{visibleProfiles.length} {profileQuery?'resultado(s)':'contas'}</span></div>
       <div ref={profilePickerListRef} onScroll={event=>{profilePickerScrollTop.current=event.currentTarget.scrollTop}} className="mlabs-profile-picker-list" id="mlabs-publisher-profiles" role="listbox" aria-label="Perfis disponíveis">
       {visibleProfiles.length?visibleProfiles.map(p=><button type="button" role="option" aria-selected={profile===p.id} className={'mlabs-profile-option '+(profile===p.id?'selected':'')} key={p.id} onMouseDown={event=>event.preventDefault()} onClick={()=>{setProfile(p.id);setProfileQuery('');setProfileListOpen(false);setOpened(false)}}>
        <span className="mlabs-profile-option-avatar">{(p.name||p.handle).replace(/^@/,'').charAt(0).toUpperCase()}</span>
        <span className="mlabs-profile-option-copy"><strong>{p.name||p.handle}</strong><small>{p.handle}</small></span>
        {profile===p.id&&<span className="mlabs-profile-option-check" aria-hidden="true">✓</span>}
       </button>):<div className="mlabs-profile-option-empty">Nenhum perfil corresponde a “{profileQuery}”.</div>}
      </div>
     </div>}
    </div>
   </label>
   <div className="panel-actions" style={{marginTop:8}}>
    <span>{selectedProfile?`${selectedProfile.name||selectedProfile.handle} selecionado`:`${profileQuery?`${visibleProfiles.length} perfil(is) encontrado(s)`:activeProfiles.length+' perfis disponíveis'}`}</span>
    {channel==='instagram'&&instagramUrl&&<a className="button secondary" href={instagramUrl} target="_blank" rel="noopener noreferrer">Ver Instagram ↗</a>}
    <button className="button secondary" type="button" disabled={!profile||opening} onClick={openAccount}>{opening?'Abrindo…':'Abrir mLabs desta conta ↗'}</button>
   </div>
   {opened&&<p role="status">mLabs aberto no Chrome com a sessão salva deste perfil.</p>}

   <label style={{display:"grid",gap:6,maxWidth:420,marginTop:12}}>
    <strong>Onde executar a publicação</strong>
    <select aria-label="Executor da publicação" value={executor} onChange={event=>setExecutor(event.target.value as "windows"|"colab")} disabled={busy}>
     <option value="windows">Este PC · Chrome local</option>
     <option value="colab">Worker Colab · notebook conectado</option>
    </select>
    {executor==="colab"&&<small>Enfileira um vídeo; o Worker prepara e pede confirmação antes de publicar ou agendar.</small>}
   </label>

   <div className="panel-actions">
    <button className="button secondary" type="button" disabled={folderBusy} onClick={chooseFolder}>
     {folderBusy?'Lendo pasta…':folder?'Trocar pasta de vídeos':'Escolher pasta de vídeos'}
    </button>
    <span>{paths.length===0?'Nenhum vídeo selecionado':`${paths.length} vídeo${paths.length===1?'':'s'} disponível${paths.length===1?'':'is'}`}</span>
   </div>

   {folder&&<p style={{overflowWrap:'anywhere',opacity:.72}}>
    Pasta: {folder}
   </p>}

   {paths.length>0&&<details style={{marginTop:8}}>
    <summary style={{cursor:'pointer'}}>
     Ver {paths.length} arquivo{paths.length===1?'':'s'}
    </summary>

    <div style={{marginTop:8}}>
     {paths.map((path,index)=>
      <div className="editor-export-job" key={path}>
       <strong>{index+1}. {path.split(/[\\/]/).pop()}</strong>
      </div>
     )}
    </div>
   </details>}

    <div className="mlabs-step-heading mlabs-quantity-heading"><span>2</span><strong>Quantos Reels</strong></div>
    <p className="mlabs-channel-note">{channel==='facebook_page'?'Destino: Página do Facebook. Ao iniciar, o Studio confirma “Facebook Reels” na mLabs.':'Destino: conta do Instagram. Ao iniciar, o Studio confirma o canal Reels do Instagram na mLabs.'}</p>
   <div className="mlabs-quantity-row">
    <div className="mlabs-quantity-control" aria-label="Quantidade de Reels para publicar">
     <button type="button" aria-label="Diminuir quantidade" disabled={!paths.length||publishCount<=1} onClick={()=>setPublishCount(value=>Math.max(1,value-1))}>−</button>
     <input aria-label="Quantidade de Reels" type="number" min={paths.length?1:0} max={paths.length} step={1} value={publishCount} disabled={!paths.length} onChange={event=>setPublishCount(Math.max(paths.length?1:0,Math.min(paths.length,Math.floor(Number(event.target.value)||0))))}/>
     <button type="button" aria-label="Aumentar quantidade" disabled={!paths.length||publishCount>=paths.length} onClick={()=>setPublishCount(value=>Math.min(paths.length,value+1))}>+</button>
    </div>
    <small>{publishCount} selecionado(s) de {paths.length} vídeo(s) disponíveis na pasta</small>
    {paths.length>0&&publishCount<paths.length&&<button className="text-button" type="button" onClick={()=>setPublishCount(paths.length)}>Selecionar todos</button>}
   </div>

   <details className="mlabs-profile-options">
    <summary>Configurações da conta: capa e legenda</summary>
   {publisherFeaturesReady&&<div className="mlabs-cover-caption-grid" style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(280px,1fr))',gap:14,marginTop:14}}>
    <div style={{border:'1px solid rgba(0,0,0,.1)',borderRadius:12,padding:14,display:'grid',gap:9,alignContent:'start'}}>
      <strong>Capa fixa {selectedProfile?`de ${selectedProfile.handle}`:'da conta'}</strong>
      <span style={{fontSize:12,opacity:.68}}>{coverSource==='default'?'Este perfil está usando a antiga capa padrão. Ao enviar outra imagem, ela ficará exclusiva desta conta.':coverPath?'A imagem fica salva neste perfil e será usada nos próximos Reels agendados ou publicados agora.':'Nenhuma capa fixa nesta conta. Escolha uma imagem para aplicar automaticamente aos próximos Reels.'}</span>
     {coverUrl&&<img src={coverUrl} alt="Prévia da capa dos Reels" style={{width:96,height:144,objectFit:'cover',borderRadius:8,border:'1px solid rgba(0,0,0,.1)'}}/>}
     <div className="panel-actions">
      <label className="button secondary" aria-disabled={!profile||coverBusy} style={{cursor:!profile||coverBusy?'not-allowed':'pointer',display:'inline-flex',alignItems:'center',opacity:!profile||coverBusy?0.48:1}}>
        {coverBusy?'Salvando…':coverPath?'Trocar imagem da capa':'Escolher imagem da capa'}
       <input type="file" accept="image/png,image/jpeg,.png,.jpg,.jpeg" disabled={!profile||coverBusy} onChange={e=>{void uploadCover(e.currentTarget.files?.[0]);e.currentTarget.value=''}} style={{display:'none'}}/>
      </label>
      {coverPath&&<button className="button secondary" type="button" disabled={!profile||coverBusy} onClick={()=>void clearCover()}>Remover capa desta conta</button>}
     </div>
      <small style={{opacity:.65}}>{profile?'Aceita PNG ou JPEG. O PNG é convertido automaticamente para o formato aceito pela mLabs.':'Escolha uma conta de destino para configurar a capa fixa.'}</small>
    </div>

    {captionPerProfileReady&&<div style={{border:'1px solid rgba(0,0,0,.1)',borderRadius:12,padding:14,display:'grid',gap:9,alignContent:'start'}}>
     <strong>Legenda fixa {selectedProfile?`de ${selectedProfile.handle}`:'da conta'}</strong>
     <span style={{fontSize:12,opacity:.68}}>{captionSource==='default'?'Esta conta ainda usa a antiga legenda geral. Ao salvar aqui, a legenda ficará exclusiva deste perfil.':captionSource==='profile'&&caption?'A legenda fica salva neste perfil e substitui o texto do post nos próximos envios. Lotes na fila que ainda não começaram também serão atualizados.':'Sem legenda fixa nesta conta; o texto original do post na mLabs será mantido.'}</span>
     <textarea aria-label="Legenda fixa da conta" value={caption} maxLength={2200} disabled={!profile||captionLoading||captionBusy} onChange={e=>setCaption(e.target.value)} onBlur={()=>{if(profile&&!captionLoading)void saveCaption(caption)}} placeholder={profile?'Digite a legenda que será usada nos próximos Reels':'Escolha uma conta para configurar a legenda fixa'} rows={5} style={{resize:'vertical',width:'100%',boxSizing:'border-box'}}/>
     <small style={{opacity:.65}}>{captionBusy?'Salvando…':captionLoading?'Carregando legenda desta conta…':`${caption.length}/2200 caracteres · salva ao sair do campo.`}</small>
     {caption&&<button className="button secondary" type="button" disabled={!profile||captionBusy||captionLoading} onMouseDown={event=>event.preventDefault()} onClick={()=>{setCaption('');void saveCaption('')}}>Usar texto original da mLabs</button>}
     </div>}
   </div>}
   </details>

   {error&&<p role="alert">{error}</p>}
  </section>

  {channel==='instagram'&&testReelsFeatureReady&&<details className="mlabs-test-reels"><summary>Publicar Reels de teste (opcional)</summary><section className="mlabs-test-reels-content">
   <div style={{display:'flex',justifyContent:'space-between',alignItems:'flex-start',gap:16,flexWrap:'wrap'}}>
    <div>
     <h2 style={{marginBottom:6}}>Reels de teste</h2>
     <p style={{marginTop:0}}>Envie vídeos imediatamente no modo de teste da mLabs. Este lote fica separado do agendamento normal.</p>
    </div>
    <span className="button secondary" style={{pointerEvents:'none',opacity:.85}}>Publicação imediata</span>
   </div>

   <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(230px,1fr))',gap:14,alignItems:'end',marginTop:12}}>
    <label className="field-label" style={{margin:0}}>
     Quantos vídeos desta pasta
     <input aria-label="Quantidade de Reels de teste" type="number" min={1} max={paths.length||1} step={1} value={testReelsCount||''} disabled={!paths.length||testReelsBusy} onChange={event=>setTestReelsCount(Math.max(0,Math.min(paths.length,Number(event.target.value)||0)))} placeholder="Ex.: 15"/>
    </label>
    <label className="field-label" style={{margin:0}}>
     Opção de teste na mLabs
     <select aria-label="Opção dos Reels de teste" value={testReelsOption} onChange={event=>setTestReelsOption(event.target.value as 'Manual'|'Automatico')}>
      <option value="Manual">Manual</option>
      <option value="Automatico">Automático</option>
     </select>
    </label>
    <button className="button primary" type="button" disabled={!profile||!paths.length||!testReelsAvailable||busy||testReelsBusy||testReelsSaving||!testReelsCount} onClick={()=>void publishTestReels()}>
     {testReelsBusy?'Enviando lote…':`Publicar ${Math.min(testReelsCount,paths.length)} como teste agora`}
    </button>
   </div>

   <label style={{display:'flex',alignItems:'flex-start',gap:10,marginTop:16,cursor:!profile||testReelsSaving?'not-allowed':'pointer',opacity:!profile ? 0.72 : 1}}>
    <input type="checkbox" aria-label="Reels de teste está disponível nesta conta" checked={testReelsAvailable} disabled={!profile||testReelsSaving} onChange={event=>void saveTestReelsAvailability(event.target.checked)}/>
    <span>
     <strong>{testReelsSaving?'Salvando confirmação…':testReelsAvailable?'Reels de teste confirmado para esta conta':'Esta conta tem Reels de teste disponível na mLabs'}</strong>
     <small style={{display:'block',opacity:.72,marginTop:4}}>Ative só depois de conferir a opção “Teste” na mLabs para este perfil. O Studio lembra sua confirmação por conta.</small>
    </span>
   </label>
   <p style={{fontSize:12,margin:'12px 0 0',opacity:.72}}>
    O Studio confirma novamente Manual/Automático na tela da mLabs para cada vídeo e interrompe o envio se não conseguir validar o modo. A quantidade também continua sujeita aos limites aplicados pela mLabs e pelo Instagram.
   </p>
   </section></details>}
  </>}
    onExport={async (mode,publish_at,schedule_variant,now_count=0,daily_limit=channel==='facebook_page'?10:5)=>{
    if(!profile)throw Error('Escolha o perfil de destino.');
    if(publishCount < 1)throw Error('Escolha pelo menos 1 vídeo MP4 para publicar.');

    const submittedPaths=paths.slice(0,publishCount);
    await api('mlabs/send',{
     profile,
     paths:submittedPaths,
     mode,
     publish_at,
     schedule_variant,
     now_count,
      daily_limit,
     cover_path:coverPath,
     caption,
     executor
    });

    consumeProductionPaths(profile,submittedPaths);
    setPaths(current=>current.slice(publishCount));
    if(publishCount>=paths.length)setFolder('');
   }}
  />
}
