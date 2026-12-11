import {useEffect,useMemo,useState} from 'react';
import {AtSign,Copy,Eye,EyeOff,ExternalLink,LockKeyhole,Plus,RefreshCw,Save,ShieldCheck,Trash2,UnlockKeyhole} from 'lucide-react';
import './profile-security.css';

type Profile={id:string;name:string;handle:string;archived?:boolean;created_at?:string;folder?:string};
type SecretRecord={email:string;password:string;recoveryEmail:string;twoFactor:string;notes:string};
type Envelope={version:1;salt:string;iv:string;ciphertext:string};
type Saved={profile:string;envelope:Envelope;updated:number};
type State={profiles:Profile[];vault:Saved[]};
type GoogleState={configured:boolean;url:string;last_sync:number;last_error:string;running:boolean};
const empty:SecretRecord={email:'',password:'',recoveryEmail:'',twoFactor:'',notes:''};
const b64=(bytes:Uint8Array)=>{let text='';for(let i=0;i<bytes.length;i+=0x8000)text+=String.fromCharCode(...bytes.subarray(i,i+0x8000));return btoa(text)};
const from64=(value:string)=>{const text=atob(value),bytes=new Uint8Array(text.length);for(let i=0;i<text.length;i++)bytes[i]=text.charCodeAt(i);return bytes};
const asArrayBuffer=(bytes:Uint8Array)=>bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength) as ArrayBuffer;
async function derive(passphrase:string,salt:Uint8Array){
 const material=await crypto.subtle.importKey('raw',new TextEncoder().encode(passphrase),'PBKDF2',false,['deriveKey']);
 return crypto.subtle.deriveKey({name:'PBKDF2',salt:asArrayBuffer(salt),iterations:310000,hash:'SHA-256'},material,{name:'AES-GCM',length:256},false,['encrypt','decrypt']);
}
async function encrypt(value:SecretRecord,key:CryptoKey,salt:string):Promise<Envelope>{
 const iv=crypto.getRandomValues(new Uint8Array(12));
 const encrypted=await crypto.subtle.encrypt({name:'AES-GCM',iv:asArrayBuffer(iv)},key,new TextEncoder().encode(JSON.stringify(value)));
 return {version:1,salt,iv:b64(iv),ciphertext:b64(new Uint8Array(encrypted))};
}
async function decrypt(record:Envelope,key:CryptoKey){
 const bytes=await crypto.subtle.decrypt({name:'AES-GCM',iv:asArrayBuffer(from64(record.iv))},key,asArrayBuffer(from64(record.ciphertext)));
 return {...empty,...JSON.parse(new TextDecoder().decode(bytes))} as SecretRecord;
}
async function api(path:string,body?:unknown){
 const response=await fetch('/api/security/'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});
 const raw=await response.text();let data:any;
 try{data=JSON.parse(raw)}catch{
  throw new Error('O backend do Wallace Studio respondeu uma página HTML em vez da API de Segurança. Reinicie o app quando não houver lotes mLabs, downloads ou renderizações ativos.');
 }
 if(!response.ok)throw new Error(data.error||'Não foi possível concluir.');return data;
}
export default function ProfileSecurity({isVisible=true}:{isVisible?:boolean}){
 const [state,setState]=useState<State>({profiles:[],vault:[]});
 const [search,setSearch]=useState(''),[selected,setSelected]=useState(''),[values,setValues]=useState<SecretRecord>(empty);
 const [key,setKey]=useState<CryptoKey|null>(null),[salt,setSalt]=useState(''),[pass,setPass]=useState(''),[passAgain,setPassAgain]=useState('');
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[revealed,setRevealed]=useState(false);
 const [google,setGoogle]=useState<GoogleState>({configured:false,url:'',last_sync:0,last_error:'',running:false}),[googleUrl,setGoogleUrl]=useState(''),[googleSecret,setGoogleSecret]=useState(''),[googleBusy,setGoogleBusy]=useState(false),[googleMessage,setGoogleMessage]=useState('');
 const refresh=async()=>{const result=await api('state');setState(result);};
 useEffect(()=>{if(!isVisible)return;void refresh().catch(e=>setError(e.message));void loadGoogle();const timer=window.setInterval(()=>void loadGoogle(),15000);return()=>window.clearInterval(timer)},[isVisible]);
 async function loadGoogle(){try{const value=await api('google-sync');setGoogle(value);setGoogleUrl(current=>current||value.url||'')}catch(e){setGoogle(current=>({...current,last_error:(e as Error).message}))}}
 async function saveGoogle(){setGoogleBusy(true);setGoogleMessage('');try{await api('google-config',{url:googleUrl,secret:googleSecret});setGoogleSecret('');await loadGoogle();setGoogleMessage('Conexão salva. A sincronização automática começa em até um minuto.')}catch(e){setGoogleMessage((e as Error).message)}finally{setGoogleBusy(false)}}
 async function syncGoogleNow(){setGoogleBusy(true);setGoogleMessage('Enviando estado e perfis criptografados…');try{await api('google-sync-now');window.setTimeout(()=>void loadGoogle(),3500)}catch(e){setGoogleMessage((e as Error).message)}finally{setGoogleBusy(false)}}
 const visible=useMemo(()=>state.profiles.filter(p=>(p.name+' '+p.handle).toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())),[state.profiles,search]);
 const profile=state.profiles.find(p=>p.id===selected);
 const saved=state.vault.find(v=>v.profile===selected);
 const secured=new Set(state.vault.map(v=>v.profile));
 async function unlock(){
  setBusy(true);setError('');setNotice('');
  try{
   if(!state.vault.length){if(pass.length<12)throw new Error('Crie uma frase mestra com pelo menos 12 caracteres.');if(pass!==passAgain)throw new Error('As frases mestras não coincidem.');const nextSalt=b64(crypto.getRandomValues(new Uint8Array(16)));const nextKey=await derive(pass,from64(nextSalt));setSalt(nextSalt);setKey(nextKey);setValues(empty);setPass('');setPassAgain('');setNotice('Cofre criado. Cadastre os dados do perfil e salve.');return;}
   const nextSalt=state.vault[0].envelope.salt;
   if(state.vault.some(record=>record.envelope.salt!==nextSalt))throw new Error('O cofre tem registros com chaves diferentes.');
   const nextKey=await derive(pass,from64(nextSalt));
   const decoded=await Promise.all(state.vault.map(async record=>[record.profile,await decrypt(record.envelope,nextKey)] as const));
   setSalt(nextSalt);setKey(nextKey);setValues(decoded.find(([id])=>id===selected)?.[1]||empty);setPass('');setNotice('Cofre desbloqueado neste navegador.');
  }catch(e){setError((e as Error).message==='The operation failed for an operation-specific reason.'?'Frase mestra incorreta.':(e as Error).message);}
  finally{setBusy(false);}
 }
 async function save(){if(!key||!selected)return;setBusy(true);setError('');setNotice('');try{const envelope=await encrypt(values,key,salt);await api('save',{profile:selected,envelope});await refresh();setNotice('Dados criptografados e salvos neste computador.');}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function remove(){if(!selected||!saved)return;if(!window.confirm('Apagar o registro criptografado deste perfil? Essa ação não pode ser desfeita.'))return;setBusy(true);try{await api('delete',{profile:selected});await refresh();setValues(empty);setNotice('Registro removido.')}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 function choose(p:Profile){setSelected(p.id);setValues(empty);setRevealed(false);setError('');const record=state.vault.find(v=>v.profile===p.id);if(key&&record){void decrypt(record.envelope,key).then(setValues).catch(()=>setError('Não foi possível abrir este registro com a chave ativa.'));}}
 async function copy(value:string){if(!value)return;await navigator.clipboard.writeText(value);setNotice('Copiado para a área de transferência.');window.setTimeout(()=>setNotice(''),2500)}
 function lock(){setKey(null);setSalt('');setValues(empty);setPass('');setPassAgain('');setSelected('');setRevealed(false);setNotice('Cofre bloqueado.');}
 return <div className="profile-security">
  <section className="security-intro"><span className="security-icon"><ShieldCheck size={22}/></span><div><span className="eyebrow">WALLACE STUDIO · SEGURANÇA</span><h2>Perfis e acessos</h2><p>As credenciais ficam criptografadas neste computador. A frase mestra não é salva pelo Studio.</p></div><span className={'security-lock-state '+(key?'unlocked':'')}>{key?<UnlockKeyhole size={14}/>:<LockKeyhole size={14}/>} {key?'Desbloqueado':'Bloqueado'}</span></section>
  <div className="security-layout">
   <section className="white-panel security-profile-list"><div className="panel-actions"><div><h3>Perfis do Studio</h3><p>Mesmas identidades usadas no calendário e no Editor.</p></div><span className="count-pill">{visible.length}</span></div><input className="input" type="search" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Buscar por nome ou @"/>
    <div className="security-profiles">{visible.map(p=><button key={p.id} type="button" className={'security-profile '+(selected===p.id?'selected':'')} onClick={()=>choose(p)}><span className="security-avatar">{p.name.slice(0,1).toUpperCase()}</span><span><strong>{p.name}</strong><small>{p.handle}</small></span><span className={'security-dot '+(secured.has(p.id)?'saved':'')}>{secured.has(p.id)?'Dados salvos':'Sem dados'}</span></button>)}{!visible.length&&<div className="security-empty">Nenhum perfil corresponde à busca.</div>}</div>
    <button className="button secondary" onClick={()=>window.dispatchEvent(new CustomEvent('wallace-create-profile'))}><Plus size={15}/>Criar perfil no Editor</button>
   </section>
   <section className="white-panel security-detail">
    {!key?<div className="security-unlock"><span className="security-icon"><LockKeyhole size={23}/></span><h3>{state.vault.length?'Desbloquear cofre':'Criar cofre de acessos'}</h3><p>{state.vault.length?'Digite sua frase mestra para abrir os dados protegidos.':'Use uma frase longa que você consiga guardar em um gerenciador de senhas. Se esquecer, o Studio não consegue recuperá-la.'}</p><label className="field-label">Frase mestra<input type="password" autoComplete="new-password" value={pass} onChange={e=>setPass(e.target.value)} onKeyDown={e=>e.key==='Enter'&&void unlock()} placeholder="Pelo menos 12 caracteres"/></label>{!state.vault.length&&<label className="field-label">Repita a frase mestra<input type="password" autoComplete="new-password" value={passAgain} onChange={e=>setPassAgain(e.target.value)} onKeyDown={e=>e.key==='Enter'&&void unlock()}/></label>}<button className="button primary" disabled={busy||!pass} onClick={()=>void unlock()}>{busy?<RefreshCw className="spin" size={15}/>:<UnlockKeyhole size={15}/>} {state.vault.length?'Desbloquear':'Criar cofre'}</button></div>:!profile?<div className="security-empty">Escolha um perfil para ver ou cadastrar seus acessos.</div>:<><div className="panel-actions"><div><span className="eyebrow">ACESSO PROTEGIDO</span><h3>{profile.name}</h3><p>{profile.handle} · perfil {profile.archived?'arquivado':'ativo'}</p></div><div className="security-actions"><button className="icon-btn" onClick={lock} title="Bloquear cofre"><LockKeyhole size={15}/></button>{saved&&<button className="icon-btn danger" onClick={()=>void remove()} title="Apagar acesso"><Trash2 size={15}/></button>}</div></div><div className="security-link-row"><a href={'https://www.instagram.com/'+profile.handle.replace(/^@/,'')+'/'} target="_blank" rel="noreferrer"><AtSign size={14}/>Abrir Instagram<ExternalLink size={12}/></a><span>{saved?'Atualizado '+new Date(saved.updated*1000).toLocaleString('pt-BR'):'Ainda não cadastrado'}</span></div><div className="security-fields"><label className="field-label">E-mail ou telefone<input autoComplete="off" value={values.email} onChange={e=>setValues({...values,email:e.target.value})}/></label><label className="field-label">Senha<input type={revealed?'text':'password'} autoComplete="new-password" value={values.password} onChange={e=>setValues({...values,password:e.target.value})}/></label><label className="field-label">E-mail de recuperação<input autoComplete="off" value={values.recoveryEmail} onChange={e=>setValues({...values,recoveryEmail:e.target.value})}/></label><label className="field-label">2FA / códigos de recuperação<textarea autoComplete="off" value={values.twoFactor} onChange={e=>setValues({...values,twoFactor:e.target.value})} rows={3}/></label><label className="field-label security-notes">Observações privadas<textarea autoComplete="off" value={values.notes} onChange={e=>setValues({...values,notes:e.target.value})} rows={4} placeholder="Datas de criação, e-mail vinculado, cuidados importantes…"/></label></div><div className="panel-actions"><button className="button secondary" onClick={()=>void copy(values.email)} disabled={!values.email}><Copy size={14}/>Copiar e-mail</button><button className="button secondary" onClick={()=>void copy(values.password)} disabled={!values.password}><Copy size={14}/>Copiar senha</button><button className="button primary" onClick={()=>void save()} disabled={busy}>{busy?<RefreshCw className="spin" size={15}/>:<Save size={15}/>}Salvar criptografado</button></div></>}
    {error&&<div className="notice security-notice error">{error}</div>}{notice&&<div className="notice security-notice">{notice}</div>}
   </section>
  </div>
  <section className="white-panel google-sync-card"><div className="panel-actions"><div><span className="eyebrow">ACESSO REMOTO · GOOGLE</span><h3>Painel no celular</h3><p>Envia status do Studio, dados básicos dos perfis e apenas o cofre criptografado para sua planilha.</p></div><span className={'security-lock-state '+(google.configured?'unlocked':'')}>{google.running?'Sincronizando…':google.configured?'Conectado':'Não conectado'}</span></div>
   <div className="google-sync-fields"><label className="field-label">URL do Web App do Apps Script<input type="url" value={googleUrl} onChange={e=>setGoogleUrl(e.target.value)} placeholder="https://script.google.com/macros/s/…/exec"/></label><label className="field-label">Chave de sincronização<input type="password" autoComplete="new-password" value={googleSecret} onChange={e=>setGoogleSecret(e.target.value)} placeholder={google.configured?'Configurada · deixe vazio para manter':'Cole a chave gerada pelo Apps Script'}/></label></div>
   <div className="panel-actions google-sync-actions"><a className="button secondary" href="https://script.google.com/home/start" target="_blank" rel="noreferrer"><ExternalLink size={14}/>Abrir Apps Script</a><button className="button secondary" disabled={!google.configured||googleBusy} onClick={()=>void syncGoogleNow()}><RefreshCw size={14} className={google.running?'spin':''}/>Sincronizar agora</button><button className="button primary" disabled={googleBusy||!googleUrl.trim()} onClick={()=>void saveGoogle()}>{googleBusy?<RefreshCw size={14} className="spin"/>:<Save size={14}/>}Salvar conexão</button></div>
   <div className="google-sync-foot"><span>Última sincronização: {google.last_sync?new Date(google.last_sync*1000).toLocaleString('pt-BR'):'ainda não sincronizado'}</span>{google.last_error&&<span className="google-sync-error">{/assinatura inválida/i.test(google.last_error)?'O Apps Script recusou a assinatura. Confira se a chave salva aqui é igual à SYNC_SECRET atual nas Propriedades do script.':google.last_error}</span>}{googleMessage&&<span>{googleMessage}</span>}{google.configured&&<a href={google.url} target="_blank" rel="noreferrer">Abrir painel protegido ↗</a>}</div>
   <small className="google-sync-warning">A sincronização funciona enquanto o notebook e o Wallace Studio estiverem ligados. O Google marca o painel como offline se não receber contato recente. A planilha não guarda senhas abertas.</small>
  </section>
  <section className="security-note"><ShieldCheck size={15}/><span>Este cofre é local nesta etapa. Não coloque senhas em uma planilha comum. Para acesso remoto, a sincronização deve enviar somente dados criptografados e exigir acesso à sua conta Google.</span></section>
 </div>
}
