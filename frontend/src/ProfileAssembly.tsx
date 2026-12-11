import {useEffect,useRef,useState} from 'react';
import {ArrowRight,CheckCircle2,LoaderCircle,Pause,Play,ShieldCheck,TriangleAlert} from 'lucide-react';
import './profile-assembly.css';

type Profile={id:string;name:string;handle:string;bio?:string;platform?:'instagram'|'facebook_page';archived?:boolean;avatar?:string};
type AssemblyState={profile:string;status:string;stage:string;message:string;updated?:string;target?:Record<string,string>};
const empty:AssemblyState={profile:'',status:'idle',stage:'',message:''};

async function request(path:string,body?:unknown){
 const response=await fetch('/api/account-assembly/'+path,{method:body===undefined?'GET':'POST',credentials:'same-origin',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},...(body===undefined?{}:{body:JSON.stringify(body)})});
 const raw=await response.text();
 let data:Record<string,unknown>={};
 try{data=JSON.parse(raw) as Record<string,unknown>}catch{
  if(response.status===404)throw new Error('O backend ainda não carregou a montagem de perfil. Reinicie o Studio quando não houver filas ativas.');
  throw new Error('O backend respondeu em um formato inesperado. Atualize a tela e tente novamente.');
 }
 if(!response.ok)throw new Error(typeof data.error==='string'?data.error:'Não foi possível continuar a montagem.');
 return data as AssemblyState;
}

export default function ProfileAssembly({profile,dirty,active,onNavigate}: {profile:Profile;dirty:boolean;active:boolean;onNavigate?:(view:string)=>void}){
 const [state,setState]=useState<AssemblyState>(empty);
 const [instagramUsername,setInstagramUsername]=useState(profile.handle.replace(/^@/,'')),[instagramPassword,setInstagramPassword]=useState(''),[outlookEmail,setOutlookEmail]=useState(''),[outlookPassword,setOutlookPassword]=useState(''),[mlabsEmail,setMlabsEmail]=useState(''),[mlabsPassword,setMlabsPassword]=useState('');
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[backendReady,setBackendReady]=useState(false),[backendMissing,setBackendMissing]=useState(false),[backendRetry,setBackendRetry]=useState(0);
 const navigated=useRef(false);
 const profileId=profile.id;
 useEffect(()=>{setInstagramUsername(profile.handle.replace(/^@/,''));setInstagramPassword('');setOutlookEmail('');setOutlookPassword('');setMlabsEmail('');setMlabsPassword('');setError('');setNotice('');setState(empty)},[profileId,profile.handle]);
 useEffect(()=>{if(!active||!profileId)return;let live=true;let timer:number|undefined;const load=async()=>{try{const next=await request('state?profile='+encodeURIComponent(profileId));if(!live)return;setState(next);if(next.status!=='running')setNotice('');setBackendReady(true);setBackendMissing(false);setError('');if(timer===undefined)timer=window.setInterval(()=>void load(),1800)}catch(e){if(!live)return;const message=(e as Error).message;if(message.startsWith('O backend ainda não carregou')){setBackendReady(false);setBackendMissing(true);setError('')}else setError(message)}};void load();return()=>{live=false;if(timer!==undefined)window.clearInterval(timer)}},[active,profileId,backendRetry]);
 useEffect(()=>{if(state.status==='completed'&&!navigated.current){navigated.current=true;setNotice('Montagem concluída. Voltando ao Explorar…');window.setTimeout(()=>onNavigate?.('explore'),800)}if(state.status!=='completed')navigated.current=false},[state.status,onNavigate]);
 async function start(){
  if(!profileId||dirty||busy)return;
  setBusy(true);setError('');setNotice('');
  try{
   const pending=request('start',{profile:profileId,secrets:{instagram_username:instagramUsername,instagram_password:instagramPassword,outlook_email:outlookEmail,outlook_password:outlookPassword,mlabs_email:mlabsEmail,mlabs_password:mlabsPassword}});
   setInstagramPassword('');setOutlookPassword('');setMlabsPassword('');
   const next=await pending;
   setState(next);setNotice('Montagem iniciada. As senhas foram enviadas apenas para esta execução.');
  }catch(e){setError((e as Error).message)}finally{setBusy(false)}
 }
 async function continueFlow(){setBusy(true);setError('');setNotice('');try{setState(await request('continue',{profile:profileId}));setNotice('Continuando a montagem.')}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function stop(){setBusy(true);setError('');setNotice('');try{setState(await request('stop',{profile:profileId}));setNotice('Montagem parada.')}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function checkBackend(){setBusy(true);setError('');try{const next=await request('state?profile='+encodeURIComponent(profileId));setState(next);setBackendReady(true);setBackendMissing(false);setBackendRetry(value=>value+1);setNotice('Backend da montagem conectado.')}catch(e){const message=(e as Error).message;if(message.startsWith('O backend ainda não carregou'))setBackendMissing(true);else setError(message)}finally{setBusy(false)}}
 const running=['running','waiting_verification','waiting_ml_abs'].includes(state.status);
 const canStart=!!profileId&&!profile.archived&&!dirty&&profile.platform!=='facebook_page'&&!running&&backendReady;
 return <section className="profile-assembly" aria-label="Montagem do perfil Instagram">
  <div className="profile-assembly-heading"><span className="profile-assembly-icon"><ShieldCheck size={18}/></span><div><strong>Montar perfil existente</strong><small>Aplica no Instagram o nome, @, bio e logo salvos nesta conta do Studio.</small></div><span className={'profile-assembly-state '+(state.status==='completed'?'done':running?'active':'')}>{state.status==='completed'?'Concluído':state.status==='waiting_verification'?'Aguardando você':state.status==='waiting_ml_abs'?'Vínculo mLabs':state.status==='running'?'Em andamento':state.status==='failed'?'Falhou':state.status==='interrupted'?'Interrompido':'Pronto'}</span></div>
  {dirty&&<p className="profile-assembly-hint">Salve nome, @, bio e logo antes de iniciar a montagem.</p>}
  {profile.platform==='facebook_page'&&<p className="profile-assembly-hint">Esta automação é para perfis Instagram existentes.</p>}
  {backendMissing&&<div className="profile-assembly-backend" role="status"><span>O Studio precisa carregar o backend da montagem antes de liberar o botão.</span><button type="button" disabled={busy} onClick={()=>void checkBackend()}>{busy?'Verificando…':'Verificar novamente'}</button></div>}
  {backendReady&&profileId&&!profile.avatar&&<p className="profile-assembly-hint">Este perfil não tem logo salva no Studio; a montagem atualizará nome, @ e bio, mantendo a foto atual do Instagram.</p>}
  {profileId&&<div className="profile-assembly-target"><span>Destino</span><strong>{profile.handle||'@ não definido'}</strong><span>{profile.name||'Nome não definido'}</span><span>{(profile.bio||'').length}/150 caracteres na bio</span><span>Logo: {profile.avatar?'salva no Studio':'não cadastrada'}</span></div>}
  {!running&&<details className="profile-assembly-access"><summary>{state.status==='interrupted'?'Acessos para retomar':'Acessos usados nesta execução'}</summary><div className="profile-assembly-fields">
   <label>Usuário atual do Instagram<input autoComplete="off" value={instagramUsername} onChange={e=>setInstagramUsername(e.target.value)} disabled={!canStart||busy} placeholder="Login que já acessa a conta"/></label>
   <label>Senha do Instagram<input type="password" autoComplete="new-password" value={instagramPassword} onChange={e=>setInstagramPassword(e.target.value)} disabled={!canStart||busy} placeholder="Não será salva"/></label>
   <label>E-mail Outlook<input type="email" autoComplete="off" value={outlookEmail} onChange={e=>setOutlookEmail(e.target.value)} disabled={!canStart||busy} placeholder="E-mail que recebe os códigos"/></label>
   <label>Senha Outlook<input type="password" autoComplete="new-password" value={outlookPassword} onChange={e=>setOutlookPassword(e.target.value)} disabled={!canStart||busy} placeholder="Não será salva"/></label>
   <label>E-mail mLabs<input type="email" autoComplete="off" value={mlabsEmail} onChange={e=>setMlabsEmail(e.target.value)} disabled={!canStart||busy} placeholder="Conta mLabs existente"/></label>
   <label>Senha mLabs<input type="password" autoComplete="new-password" value={mlabsPassword} onChange={e=>setMlabsPassword(e.target.value)} disabled={!canStart||busy} placeholder="Não será salva"/></label>
  </div><small>As senhas são usadas apenas em memória durante a montagem e não ficam no banco do Studio. Códigos devem ser digitados na janela oficial.</small></details>}
  {state.message&&<p className={'profile-assembly-message '+(state.status==='failed'?'danger':'')} role="status">{state.status==='waiting_verification'?<TriangleAlert size={15}/>:state.status==='completed'?<CheckCircle2 size={15}/>:null}{state.message}</p>}
  {state.status==='waiting_verification'&&<p className="profile-assembly-hint">Resolva o código ou conclua a etapa na janela oficial. Depois clique em Continuar.</p>}
  {state.status==='waiting_ml_abs'&&<p className="profile-assembly-hint">Conclua ou confira o vínculo do Instagram na mLabs nesta mesma janela, depois confirme abaixo.</p>}
  {backendReady&&!running&&<p className="profile-assembly-hint">Antes de iniciar, feche uma janela Chrome já aberta pelo Studio para este mesmo perfil; o Chrome não permite controlar duas sessões simultâneas do mesmo perfil.</p>}
  {error&&<p className="profile-assembly-message danger" role="alert">{error}</p>}{notice&&<p className="profile-assembly-message" role="status">{notice}</p>}
  <div className="profile-assembly-actions">
   {!running&&<button type="button" className="profile-assembly-start" disabled={!canStart||busy||!instagramUsername.trim()||!instagramPassword||!outlookEmail||!outlookPassword||!mlabsEmail||!mlabsPassword} onClick={()=>void start()}>{busy?<LoaderCircle className="profile-assembly-spin" size={15}/>:<Play size={15}/>} {state.status==='interrupted'?'Retomar montagem':'Montar perfil'}</button>}
   {state.status==='waiting_verification'&&<button type="button" className="profile-assembly-continue" disabled={busy} onClick={()=>void continueFlow()}>{busy?<LoaderCircle className="profile-assembly-spin" size={15}/>:<ArrowRight size={15}/>} Continuar</button>}
   {state.status==='waiting_ml_abs'&&<button type="button" className="profile-assembly-continue" disabled={busy} onClick={()=>void continueFlow()}>{busy?<LoaderCircle className="profile-assembly-spin" size={15}/>:<CheckCircle2 size={15}/>} Já vinculei na mLabs</button>}
   {running&&<button type="button" className="profile-assembly-stop" disabled={busy} onClick={()=>void stop()}><Pause size={15}/> Parar montagem</button>}
  </div>
 </section>
}
