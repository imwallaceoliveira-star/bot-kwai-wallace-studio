import {useCallback,useEffect,useState} from 'react';
import {CheckCircle2, CircleAlert, ExternalLink, ImagePlus, Link2, LoaderCircle, RefreshCw, Save, ShieldCheck, Trash2} from 'lucide-react';
import './mlabs-quick-connect.css';

type Connection = {
  account:string;
  status:string;
  message?:string;
  updated_at?:string;
  last_ok_at?:string;
};
type State = {access_status?:Record<string,Connection>};
type Profile = {id:string;handle:string;name:string;platform?:'instagram'|'facebook_page';archived?:boolean};
type CoverSettings = {cover_path?:string;cover_url?:string;source?:'profile'|'default'|'none'};
type CaptionSettings = {caption?:string;source?:'profile'|'default'|'none'};

async function api(route:string,body?:Record<string,unknown>) {
 const response=await fetch('/api/mlabs/'+route,{
  method:body===undefined?'GET':'POST',
  credentials:'same-origin',
  headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},
  body:body===undefined?undefined:JSON.stringify(body)
 });
 const data=await response.json();
 if(!response.ok)throw Error(data.error||'Não foi possível acessar a mLabs.');
 return data;
}

function statusLabel(status:string) {
 if(status==='connected')return 'Conexão validada';
 if(status==='active')return 'Acesso usado anteriormente';
 if(status==='expired')return 'Acesso expirado';
 if(status==='reconnect')return 'Reconexão pendente';
 if(status==='login_required')return 'Login necessário';
 return 'Aguardando validação';
}

export default function MlabsQuickConnect({profile,dirty,active}:{
 profile:Profile;
 dirty:boolean;
 active:boolean;
}){
 const [connection,setConnection]=useState<Connection|null>(null);
 const [loading,setLoading]=useState<'refresh'|'open'|'verify'|''>('');
 const [error,setError]=useState('');
 const [notice,setNotice]=useState('');
 const [cover,setCover]=useState<CoverSettings>({source:'none'});
 const [caption,setCaption]=useState('');
 const [captionSource,setCaptionSource]=useState<'profile'|'default'|'none'>('none');
 const [defaultsLoading,setDefaultsLoading]=useState(false);
 const [defaultsLoaded,setDefaultsLoaded]=useState(false);
 const [defaultsBusy,setDefaultsBusy]=useState(false);
 const [defaultsError,setDefaultsError]=useState('');
 const [defaultsNotice,setDefaultsNotice]=useState('');
 const profileId=profile.id;
 const handle=profile.handle;

 const refresh=useCallback(async()=>{
  if(!profileId){setConnection(null);return}
  const data=await api('state') as State;
  const match=Object.values(data.access_status||{}).find(item=>item.account===profileId);
  setConnection(match||null);
 },[profileId]);

 useEffect(()=>{
  if(!active||!profileId){setConnection(null);return}
  let live=true;
  setConnection(null);setError('');setNotice('');
  void api('state').then((data:State)=>{
   if(live)setConnection(Object.values(data.access_status||{}).find(item=>item.account===profileId)||null);
  }).catch(e=>{if(live)setError((e as Error).message)});
  return()=>{live=false};
 },[active,profileId]);

 useEffect(()=>{
  if(!active||!profileId||dirty||profile.archived){
   setCover({source:'none'});setCaption('');setCaptionSource('none');setDefaultsLoading(false);setDefaultsLoaded(false);
   return;
  }
  let live=true;
  setCover({source:'none'});setCaption('');setCaptionSource('none');setDefaultsLoaded(false);
  setDefaultsLoading(true);setDefaultsError('');setDefaultsNotice('');
  Promise.all([
   api('cover?profile='+encodeURIComponent(profileId)) as Promise<CoverSettings>,
   api('caption?profile='+encodeURIComponent(profileId)) as Promise<CaptionSettings>,
  ]).then(([coverSettings,captionSettings])=>{
   if(!live)return;
   setCover({cover_path:coverSettings.cover_path||'',cover_url:coverSettings.cover_url||'',source:coverSettings.source||'none'});
   setCaption(captionSettings.caption||'');setCaptionSource(captionSettings.source||'none');
   setDefaultsLoaded(true);
  }).catch(e=>{if(live)setDefaultsError((e as Error).message)}).finally(()=>{if(live)setDefaultsLoading(false)});
  return()=>{live=false};
 },[active,profileId,dirty,profile.archived]);

 async function perform(kind:'open'|'verify'|'refresh'){
  if(!profileId||dirty||loading)return;
  setLoading(kind);setError('');setNotice('');
  try{
   if(kind==='refresh'){
    await refresh();
    setNotice('Situação da conexão atualizada.');
   }else if(kind==='open'){
    await api('open-account',{profile:profileId});
    setNotice('A mLabs foi aberta no Chrome deste perfil. Entre na conta correta e depois clique em Validar acesso.');
    await refresh();
   }else{
    await api('verify-access',{profile:profileId,months:3});
    await refresh();
    setNotice('Acesso validado pela mLabs e calendário sincronizado.');
   }
  }catch(e){setError((e as Error).message)}
  finally{setLoading('')}
 }

 async function uploadCover(file?:File){
  if(!file||!ready||!defaultsLoaded)return;
  if(!/\.(png|jpe?g)$/i.test(file.name)){setDefaultsError('Escolha uma imagem PNG ou JPEG para a capa.');return}
  setDefaultsBusy(true);setDefaultsError('');setDefaultsNotice('');
  try{
   const form=new FormData();form.append('profile',profileId);form.append('file',file);
   const response=await fetch('/api/mlabs/cover',{method:'POST',credentials:'same-origin',headers:{'X-Wallace-App':'1'},body:form});
   const result=await response.json();
   if(!response.ok)throw Error(result.error||'Não foi possível salvar a capa.');
   setCover({cover_path:result.cover_path||'',cover_url:(result.cover_url||'')+'?v='+Date.now(),source:'profile'});
   setDefaultsNotice('Capa padrão salva para este perfil.');
  }catch(e){setDefaultsError((e as Error).message)}finally{setDefaultsBusy(false)}
 }

 async function clearCover(){
  if(!ready||!defaultsLoaded)return;
  setDefaultsBusy(true);setDefaultsError('');setDefaultsNotice('');
  try{
   const response=await fetch('/api/mlabs/cover',{method:'DELETE',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile:profileId})});
   const result=await response.json();
   if(!response.ok)throw Error(result.error||'Não foi possível remover a capa.');
   setCover({source:'none'});setDefaultsNotice('Capa fixa removida deste perfil.');
  }catch(e){setDefaultsError((e as Error).message)}finally{setDefaultsBusy(false)}
 }

 async function saveCaption(value=caption){
  if(!ready||!defaultsLoaded)return;
  if(value.length>2200){setDefaultsError('A legenda pode ter no máximo 2.200 caracteres.');return}
  setDefaultsBusy(true);setDefaultsError('');setDefaultsNotice('');
  try{
   const result=await api('caption',{profile:profileId,caption:value});
   setCaption(result.caption||'');setCaptionSource(result.source||'profile');
   setDefaultsNotice(value.trim()?'Legenda padrão salva para este perfil.':'O texto original da mLabs será usado neste perfil.');
  }catch(e){setDefaultsError((e as Error).message)}finally{setDefaultsBusy(false)}
 }

 const ready=Boolean(profileId&&!dirty&&!profile.archived);
 const status=connection?.status||'unknown';
 const connected=status==='connected'||status==='active';
 return <section id={'mlq-'+(profileId||'new')} className="mlq-card" aria-label="Conexão mLabs do perfil">
  <div className="mlq-heading">
   <div className="mlq-logo"><Link2 size={18}/></div>
   <div className="mlq-title">
    <strong>Conectar na mLabs</strong>
    <small>{profileId?'Acesso separado de '+handle:'Disponível depois de salvar o perfil'}</small>
   </div>
   <span className={'mlq-status '+(connected?'connected':status==='unknown'?'unknown':'attention')}>
    {connected?<CheckCircle2 size={14}/>:<CircleAlert size={14}/>}
    {profileId?statusLabel(status):'Perfil não salvo'}
   </span>
  </div>
  <p className="mlq-description">
   {profile.platform==='facebook_page'
    ? 'Abre a sessão mLabs desta Página do Facebook, sem misturá-la às contas Instagram.'
    : 'Abre a sessão mLabs deste Instagram. Mesmo se a conta estiver vinculada a uma Página do Facebook, escolha o Instagram como destino na mLabs.'}
  </p>
  <div className="mlq-actions">
   <button type="button" className="mlq-main" disabled={!ready||Boolean(loading)}
    onClick={()=>void perform('open')}>
    {loading==='open'?<LoaderCircle className="mlq-spin" size={16}/>:<ExternalLink size={16}/>}
    Abrir mLabs
   </button>
   <button type="button" className="mlq-secondary" disabled={!ready||Boolean(loading)}
    onClick={()=>void perform('verify')}>
    {loading==='verify'?<LoaderCircle className="mlq-spin" size={16}/>:<ShieldCheck size={16}/>}
    {loading==='verify'?'Validando…':'Validar acesso'}
   </button>
   <button type="button" className="mlq-icon-button" aria-label="Atualizar status da mLabs"
    title="Atualizar situação da mLabs" disabled={!ready||Boolean(loading)}
    onClick={()=>void perform('refresh')}><RefreshCw size={16}/></button>
  </div>
  {!profileId&&<p className="mlq-hint">Primeiro salve o nome e o @ da conta. Depois clique em Abrir mLabs nesta mesma tela.</p>}
  {profileId&&dirty&&<p className="mlq-hint">Salve as alterações do perfil antes de abrir ou validar a mLabs.</p>}
  {notice&&<p className="mlq-message" role="status">{notice}</p>}
  {error&&<p className="mlq-error" role="alert">{error}</p>}
  {profileId&&!dirty&&connection?.message&&!notice&&!error&&
    <p className="mlq-hint">{connection.message}</p>}
  {profileId&&<details className="mlq-defaults">
   <summary><span><strong>Capa e legenda deste perfil</strong><small>Preferências padrão usadas ao enviar para a mLabs</small></span></summary>
   {dirty&&<p className="mlq-hint">Salve as alterações do perfil antes de editar estas preferências.</p>}
   {defaultsLoading?<p className="mlq-hint">Carregando preferências…</p>:!defaultsLoaded?<p className="mlq-hint">Não foi possível carregar as preferências. Reabra esta conta antes de editá-las.</p>:<div className="mlq-defaults-grid">
    <div className="mlq-default-card">
     <strong>Capa padrão</strong>
     <p className="mlq-hint">A capa é aplicada aos vídeos enviados para este perfil. Uma capa escolhida na produção pode substituí-la.</p>
     {cover.cover_url&&<img className="mlq-cover-preview" src={cover.cover_url} alt="Capa padrão do perfil"/>}
     <div className="mlq-default-actions">
      <label className="mlq-file-button"><ImagePlus size={15}/> {defaultsBusy?'Salvando…':cover.cover_url?'Trocar capa':'Escolher capa'}<input type="file" accept="image/png,image/jpeg,.png,.jpg,.jpeg" disabled={!ready||!defaultsLoaded||defaultsBusy} onChange={event=>{void uploadCover(event.target.files?.[0]);event.currentTarget.value=''}}/></label>
      {cover.cover_url&&<button type="button" className="mlq-remove-button" disabled={!ready||!defaultsLoaded||defaultsBusy} onClick={()=>void clearCover()}><Trash2 size={14}/> Remover</button>}
     </div>
     <small className="mlq-hint">PNG ou JPEG; a imagem será ajustada para a mLabs.</small>
    </div>
    <div className="mlq-default-card">
     <strong>Legenda padrão</strong>
     <p className="mlq-hint">{captionSource==='profile'&&!caption?'Este perfil está configurado para usar o texto original da mLabs.':captionSource==='default'?'Usando a legenda geral definida na publicação.':'Defina uma legenda reutilizável para este perfil.'}</p>
     <textarea className="mlq-caption-input" value={caption} maxLength={2200} disabled={!ready||!defaultsLoaded||defaultsBusy} placeholder="Legenda padrão para os vídeos deste perfil…" onChange={event=>setCaption(event.target.value)}/>
     <div className="mlq-caption-footer"><small>{caption.length}/2.200 caracteres</small><div className="mlq-default-actions">
      <button type="button" className="mlq-save-button" disabled={!ready||!defaultsLoaded||defaultsBusy||defaultsLoading} onClick={()=>void saveCaption()}><Save size={14}/> Salvar legenda</button>
      <button type="button" className="mlq-secondary" disabled={!ready||!defaultsLoaded||defaultsBusy||defaultsLoading} onClick={()=>{setCaption('');void saveCaption('')}}>Usar texto original</button>
     </div></div>
    </div>
   </div>}
   {defaultsNotice&&<p className="mlq-message" role="status">{defaultsNotice}</p>}
   {defaultsError&&<p className="mlq-error" role="alert">{defaultsError}</p>}
  </details>}
  <small className="mlq-footer">Abrir não conecta automaticamente. Faça login na janela da mLabs e confirme o perfil correto antes de validar. Nenhum Reel é publicado por estes botões.</small>
 </section>;
}
