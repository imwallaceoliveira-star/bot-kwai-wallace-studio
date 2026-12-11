import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {Bell,Check,CheckCheck,Clapperboard,Download,ExternalLink,TriangleAlert,X} from 'lucide-react';
import './notifications.css';

type Kind='success'|'warning'|'info';
type Notice={id:string;kind:Kind;title:string;detail:string;view:string;created:number;read:boolean;profileId?:string;channel?:'instagram'|'facebook_page'};
type Studio={busy:boolean;operation:string;error:string;jobs:{state:string}[]};
type Queue={id:string;profile:string;handle:string;count:number;status:string};
type QueueDetails=Queue&{results:{path?:string;state?:string}[]};
type Batch={id:string;handle:string;status:string;items:{status:string}[]};
type EditorState={render_queue:Queue[]};
type MlabsState={batches:Batch[];running_batches:string[];access_status?:Record<string,{profile_id?:string;platform?:'instagram'|'facebook_page';status?:string;message?:string;expires_on?:string;updated_at?:string}>};
type Action={id:string;profile:string;handle:string;count:number;paths:string[];created:number};
const STORE='wallace-notifications-v1';
const ACTION_STORE='wallace-publish-action-v1';
const RECOVERY_TARGET='wallace-mlabs-recovery-profile-v1';

function load():Notice[]{
 try{const data=JSON.parse(localStorage.getItem(STORE)||'[]');return Array.isArray(data)?data.filter((v):v is Notice=>v&&typeof v.id==='string'&&typeof v.title==='string').slice(0,40):[]}catch{return []}
}
function loadActions():Action[]{
 try{const data=JSON.parse(localStorage.getItem(ACTION_STORE)||'[]');return Array.isArray(data)?data.filter((v):v is Action=>v&&typeof v.id==='string'&&Array.isArray(v.paths)).slice(0,2):[]}catch{return []}
}
async function read<T>(path:string):Promise<T>{const response=await fetch('/api/'+path);if(!response.ok)throw Error('Studio indisponível');return response.json() as Promise<T>}

function mlabsStage(batch:Batch,running:Set<string>){
  if(batch.status.startsWith('Pausado')&&/(expir|reconect|redes sociais desconect)/i.test(batch.status))return 'reconnect';
  if(batch.status.startsWith('Pausado'))return 'paused';
  if(batch.items.some(item=>item.status==='Conferir resultado'))return 'review';
  if(batch.status==='Aguardando vaga')return 'queued';
  if(batch.items.length&&batch.items.every(item=>item.status.startsWith('Agendado na mLabs')||item.status.startsWith('Enviado para publica')))return 'done';
  if(batch.status==='Falhou'||(batch.status.startsWith('Conclu')&&batch.status.includes('falhas'))||batch.items.some(item=>item.status.startsWith('Falhou:')))return 'failed';
  if(running.has(batch.id))return 'running';
  return 'other';
}

export default function NotificationCenter({studio,onNavigate,onPublishReady}:{studio:Studio|null;onNavigate:(view:string)=>void;onPublishReady?:(profile:string,paths:string[])=>void}){
 const [notices,setNotices]=useState<Notice[]>(load);
 const [liveNotice,setLiveNotice]=useState<Notice|null>(null);
 const noticeIds=useRef(new Set(load().map(item=>item.id)));
 const toastTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
 const [actions,setActions]=useState<Action[]>(loadActions);
 const [open,setOpen]=useState(false);
 const [desktopPermission,setDesktopPermission]=useState<NotificationPermission|'unsupported'>(()=>typeof Notification==='undefined'?'unsupported':Notification.permission);
 const snapshots=useRef<Map<string,string>|null>(null);
 const lastStudio=useRef<Studio|null>(null);
 const panel=useRef<HTMLDivElement>(null);
 const unread=notices.filter(item=>!item.read).length;

 useEffect(()=>{try{localStorage.setItem(STORE,JSON.stringify(notices.slice(0,40)))}catch{}},[notices]);
 useEffect(()=>{try{localStorage.setItem(ACTION_STORE,JSON.stringify(actions.slice(0,2)))}catch{}},[actions]);
 useEffect(()=>()=>{if(toastTimer.current)clearTimeout(toastTimer.current)},[]);
 useEffect(()=>{if(!open)return;const closeKey=(event:KeyboardEvent)=>{if(event.key==='Escape')setOpen(false)};const closeOutside=(event:PointerEvent)=>{if(panel.current&&!panel.current.contains(event.target as Node))setOpen(false)};const closeViewport=()=>setOpen(false);document.addEventListener('keydown',closeKey);document.addEventListener('pointerdown',closeOutside,true);window.addEventListener('resize',closeViewport);return()=>{document.removeEventListener('keydown',closeKey);document.removeEventListener('pointerdown',closeOutside,true);window.removeEventListener('resize',closeViewport)}},[open]);

 async function enableDesktopNotifications(){
  if(typeof Notification==='undefined'){setDesktopPermission('unsupported');return}
  try{setDesktopPermission(await Notification.requestPermission())}catch{setDesktopPermission('denied')}
 }

 function add(kind:Kind,title:string,detail:string,view:string,noticeId?:string,target?:{profileId:string;channel:'instagram'|'facebook_page'}){
  const item:Notice={id:noticeId||crypto.randomUUID(),kind,title,detail,view,created:Date.now(),read:false,...target};
  const isNew=!noticeIds.current.has(item.id);
  noticeIds.current.add(item.id);
  setNotices(old=>old.some(entry=>entry.id===item.id)?old:[item,...old].slice(0,40));
  const isDesktopCompletion=title==='Reels prontos'||title==='Lote aceito pela mLabs';
  if(isNew&&kind==='success'&&isDesktopCompletion&&typeof Notification!=='undefined'&&Notification.permission==='granted'){
   try{const desktopNotice=new Notification(title,{body:detail,icon:'/favicon.ico',tag:`wallace-studio:${item.id}`});desktopNotice.onclick=()=>{window.focus();setNotices(old=>old.map(entry=>entry.id===item.id?{...entry,read:true}:entry));onNavigate(item.view);desktopNotice.close()}}catch{}
  }
  if(isNew&&kind==='warning'&&view==='mlabs'){
   setLiveNotice(item);
   if(toastTimer.current)clearTimeout(toastTimer.current);
   toastTimer.current=setTimeout(()=>setLiveNotice(current=>current?.id===item.id?null:current),12000);
  }
 }

 useEffect(()=>{
  if(!studio)return;
  const previous=lastStudio.current;
  if(previous?.busy&&!studio.busy&&previous.operation==='Baixando vídeos'){
   const failed=studio.jobs.filter(job=>job.state==='Falhou').length;
   const finished=studio.jobs.filter(job=>job.state==='Concluído'||job.state==='Já baixado').length;
   if(failed)add('warning','Download concluído com falhas',`${finished} pronto(s), ${failed} com falha. Confira o lote.`, 'downloads');
   else if(finished)add('success','Downloads prontos',`${finished} vídeo(s) disponíveis para edição.`, 'downloads');
  }
  lastStudio.current=studio;
 },[studio?.busy,studio?.operation,studio?.jobs,studio?.error]);

 useEffect(()=>{
  let live=true;
  let timer:ReturnType<typeof setTimeout>;
  const poll=async()=>{
   try{
    const [editor,mlabs]=await Promise.all([read<EditorState>('editor/activity'),read<MlabsState>('mlabs/activity')]);
    if(!live)return;
    const next=new Map<string,string>();
    const before=snapshots.current;
    for(const queue of editor.render_queue||[]){
     const key='render:'+queue.id;next.set(key,queue.status);
     if(before&&before.get(key)!==queue.status){
      if(queue.status==='Na fila')add('info','Lote na fila de edição',`${queue.handle} · ${queue.count} vídeo(s).`,'editor');
      else if(queue.status==='Concluído'){
       add('success','Reels prontos',`${queue.handle} · ${queue.count} vídeo(s) exportados.`, 'editor');
       try{const detail=await read<QueueDetails>(`editor/queue/${queue.id}`);const paths=(detail.results||[]).filter(j=>j.path&&(!j.state||j.state==='Concluído')).map(j=>j.path!).filter(Boolean);if(paths.length){const action:Action={id:'publish:'+queue.id,profile:queue.profile,handle:queue.handle,count:paths.length,paths,created:Date.now()};setActions(old=>[action,...old.filter(x=>x.id!==action.id)].slice(0,2));}}catch{}
      }
      else if(queue.status==='Concluído com falhas'||queue.status==='Cancelado')add('warning','Confira a exportação',`${queue.handle} · ${queue.status.toLowerCase()}.`,'editor');
     }
    }
    const running=new Set(mlabs.running_batches||[]);
    const batches=mlabs.batches||[];
    if(!before){
     const attention=batches.filter(batch=>['reconnect','paused','review','failed'].includes(mlabsStage(batch,running)));
     if(attention.length){
      const handles=[...new Set(attention.map(batch=>batch.handle).filter(Boolean))];
      const names=handles.slice(0,4).join(', ')+(handles.length>4?' e outros':'');
      const id='mlabs-startup-attention:'+attention.map(batch=>`${batch.id}:${mlabsStage(batch,running)}`).sort().join('|');
      add('warning','Envios mLabs precisam de atenção',`${attention.length} lote(s) precisam de conferência: ${names}. Confira os itens com falha ou resultado incerto antes de retomar.`,'mlabs',id);
     }
    }
    for(const batch of batches){
     const key='mlabs:'+batch.id;const stage=mlabsStage(batch,running);next.set(key,stage);
     const previous=before?.get(key);
     if(stage==='reconnect'&&(!before||previous!=='reconnect')){
      const pending=batch.items.filter(item=>item.status==='Na fila'||item.status==='Enviando').length;
      const preserved=pending===1?'1 Reel pendente foi preservado.':pending>1?`${pending} Reels pendentes foram preservados.`:'Não havia Reel pendente.';
      const detail=`${batch.handle}: a conexão social expirou. O lote foi pausado. ${preserved} Reconecte a rede na mLabs antes de retomar.`;
      add('warning','Reconexão da mLabs necessária',detail,'mlabs',`mlabs-expired:${batch.id}:${batch.status}`);
     }else if(before&&previous!==stage){
      if(stage==='queued')add('info','Publicação na fila',`${batch.handle} iniciará quando uma vaga liberar.`,'mlabs');
      else if(stage==='running'&&before.get(key)==='queued')add('info','Vaga liberada na mLabs',`${batch.handle} começou a publicar.`,'mlabs');
      else if(stage==='done')add('success','Lote aceito pela mLabs',`${batch.handle} · ${batch.items.length} Reel(s). Clique para conferir no calendário.`,'calendar');
      else if(stage==='review')add('warning','Publicação precisa de conferência',`Verifique o resultado de ${batch.handle} antes de retomar.`,'mlabs',`mlabs-review:${batch.id}:${batch.status}`);
      else if(stage==='paused')add('warning','Produção mLabs pausada',`${batch.handle}: ${batch.status}. Os pendentes foram preservados. Confira o motivo e os itens marcados para conferência antes de retomar.`,'mlabs',`mlabs-paused:${batch.id}:${batch.status}`);
      else if(stage==='failed')add('warning','Falha no envio pela mLabs',`${batch.handle}: o lote terminou com falhas. Confira os detalhes antes de tentar novamente.`,'mlabs',`mlabs-failed:${batch.id}:${batch.status}`);
     }
    }
    for(const [handle,access] of Object.entries(mlabs.access_status||{})){
     const status=String(access.status||'').toLowerCase();
     const message=String(access.message||'');
     const normalized=message.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
     const futureSubscription=!!access.expires_on&&access.expires_on>=new Date().toISOString().slice(0,10);
     const socialExpired=normalized.includes('redes sociais')&&normalized.includes('expir');
     const key='access:'+(access.profile_id||handle);
     const signature=status+'|'+(access.updated_at||'');
     next.set(key,signature);
     if(!['expired','login_required','reconnect'].includes(status)||(status==='expired'&&futureSubscription&&!socialExpired))continue;
     if(before&&before.get(key)===signature)continue;
     const channel=access.platform==='facebook_page'?'facebook_page' as const:'instagram' as const;
     const target=access.profile_id?{profileId:access.profile_id,channel}:undefined;
     const view=channel==='facebook_page'?'facebook-reels':'mlabs';
     const title=status==='expired'?'Acesso da mLabs expirado':status==='login_required'?'Login da mLabs necessário':'Valide o novo acesso da mLabs';
     const detail=`${handle}: ${message||'Reconecte a rede social na mLabs e valide o acesso no Studio.'}`;
     const id='mlabs-access:'+key+':'+signature;
     add('warning',title,detail,view,id,target);
    }
    snapshots.current=next;
  }catch{}finally{if(live)timer=setTimeout(poll,5000)}
  };
  void poll();return()=>{live=false;clearTimeout(timer)};
 },[]);

 function visit(item:Notice){setNotices(old=>old.map(entry=>entry.id===item.id?{...entry,read:true}:entry));setOpen(false);if(item.profileId)try{sessionStorage.setItem(RECOVERY_TARGET,JSON.stringify({profile:item.profileId,channel:item.channel}))}catch{}onNavigate(item.view)}
 function publishAction(item:{id:string;profile:string;paths:string[]}){setActions(old=>old.filter(x=>x.id!==item.id));onPublishReady?.(item.profile,item.paths)}
 return <div className="notification-center" ref={panel}>
  <button type="button" className={'notification-bell '+(open?'active':'')} aria-label={`Notificações${unread?`: ${unread} não lidas`:''}`} aria-expanded={open} onClick={()=>setOpen(v=>!v)}><Bell size={18}/>{unread>0&&<span className="notification-badge">{unread>9?'9+':unread}</span>}</button>
  {open&&<div className="notification-panel"><div className="notification-panel-head"><div><strong>Notificações</strong><span>{unread?`${unread} não lida(s)`:'Tudo em dia'}</span></div><div className="notification-panel-tools">{unread>0&&<button type="button" className="text-button" onClick={()=>setNotices(old=>old.map(item=>({...item,read:true})))}><CheckCheck size={15}/>Marcar lidas</button>}<button type="button" className="notification-desktop-action" disabled={desktopPermission!=='default'} title={desktopPermission==='denied'?'Permita notificações do site nas configurações do navegador.':desktopPermission==='unsupported'?'Este navegador não oferece notificações do sistema.':'Receber aviso quando um lote terminar e quando a mLabs concluir.'} onClick={()=>void enableDesktopNotifications()}>{desktopPermission==='granted'?'Avisos no PC ativos':desktopPermission==='denied'?'Permissão bloqueada':desktopPermission==='unsupported'?'Avisos indisponíveis':'Ativar avisos no PC'}</button></div></div><div className="notification-items">{notices.length?notices.map(item=><button type="button" className={'notification-item '+item.kind+(item.read?' read':'')} key={item.id} onClick={()=>visit(item)}><span className="notification-icon">{item.kind==='warning'?<TriangleAlert size={17}/>:item.view==='downloads'?<Download size={17}/>:item.view==='editor'?<Clapperboard size={17}/>:<Check size={17}/>}</span><span><strong>{item.title}</strong><small>{item.detail}</small><time>{new Date(item.created).toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})}</time></span><ExternalLink size={14}/></button>):<div className="notification-empty">Novos lotes concluídos e itens que precisam de atenção aparecerão aqui.</div>}</div></div>}
  {(actions.length>0||liveNotice)&&createPortal(
   <div className="notification-toasts notification-action-layer" aria-live={liveNotice?'assertive':'polite'}>
    {liveNotice&&<div className="notification-toast warning" role="alert"><span className="notification-icon"><TriangleAlert size={17}/></span><button type="button" onClick={()=>{setNotices(old=>old.map(item=>item.id===liveNotice.id?{...item,read:true}:item));setLiveNotice(null);if(liveNotice.profileId)try{sessionStorage.setItem(RECOVERY_TARGET,JSON.stringify({profile:liveNotice.profileId,channel:liveNotice.channel}))}catch{}onNavigate(liveNotice.view)}}><strong>{liveNotice.title}</strong><small>{liveNotice.detail}</small></button><button type="button" className="notification-dismiss" aria-label="Fechar aviso" onClick={()=>setLiveNotice(null)}><X size={15}/></button></div>}
    {actions.map(item=><div className="notification-action-toast" key={item.id}><div className="notification-action-top"><span className="notification-icon"><Clapperboard size={17}/></span><div><strong>Renderização concluída</strong><small>{item.handle} · {item.count} Reel(s) prontos.</small></div></div><div className="notification-action-buttons"><button type="button" className="notification-later" onClick={()=>setActions(old=>old.filter(x=>x.id!==item.id))}>Agora não</button><button type="button" className="notification-primary-action" onClick={()=>publishAction(item)}>Mandar para mLabs <ExternalLink size={13}/></button></div></div>)}
   </div>,document.body
  )}
 </div>;
}
