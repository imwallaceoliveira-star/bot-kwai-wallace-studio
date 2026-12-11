import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {AlertTriangle, CalendarDays, Camera, Check, CircleHelp, LoaderCircle, RefreshCw, Save, Send, Smartphone, Upload} from 'lucide-react';
import './direct-instagram.css';

type Profile={id:string;name:string;handle:string;headlines:string[]};
type Device={serial:string;status:string;model:string;android?:string;instagram_installed?:boolean;instagram_version?:string;transport?:string;error?:string};
type RecordItem={id:string;created:string;completed?:string;profile_id:string;profile_handle:string;video_name:string;campaign_day:number;headline:string;caption:string;status:string;result:string;device_model:string};
type Data={adb_version:string;devices:Device[];adb_error:string;busy:boolean;instagram_profiles:Profile[];campaign:{days:number;reels_per_day:number;captions:string[]};records:RecordItem[]};

async function request(path:string,body?:unknown){
 const response=await fetch('/api/direct-instagram/'+path,{method:body===undefined?'GET':'POST',credentials:'same-origin',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});
 const data=await response.json().catch(()=>null);
 if(response.status===404)throw new Error('O módulo já está compilado, mas o servidor aberto ainda precisa carregar o novo conector em um reinício seguro.');
 if(!response.ok)throw new Error(data.error||'Não foi possível concluir a ação.');
 return data;
}
const compactDate=(value:string)=>{const parsed=new Date(value);return Number.isNaN(parsed.getTime())?value:parsed.toLocaleString('pt-BR')};
export default function DirectInstagramPublisher(){
 const [data,setData]=useState<Data|null>(null),[loading,setLoading]=useState(true),[working,setWorking]=useState(false),[notice,setNotice]=useState(''),[error,setError]=useState('');
 const reloading=useRef(false);
 const [profileId,setProfileId]=useState(''),[serial,setSerial]=useState(''),[videoPath,setVideoPath]=useState(''),[headline,setHeadline]=useState(''),[caption,setCaption]=useState(''),[day,setDay]=useState(1),[screenshot,setScreenshot]=useState('');
 const profiles=data?.instagram_profiles||[];
 const profile=profiles.find(item=>item.id===profileId)||profiles[0];
 const matchingDevices=(data?.devices||[]).filter(item=>item.status==='device'&&(/S20 FE|SM-G781/i.test(item.model)));
 const device=matchingDevices.find(item=>item.serial===serial)||(!serial?matchingDevices[0]:undefined);
 const phase=day<=7?'Humor visual universal':day<=14?'Refinamento brasileiro':'Convite para seguir';
 const savedCaption=data?.campaign.captions[day-1]||'';
 const reload=useCallback(async()=>{
  if(reloading.current)return;
  reloading.current=true;
  try{const result=await request('state') as Data;setData(result);setError('');setProfileId(current=>current||result.instagram_profiles[0]?.id||'');setSerial(current=>current||result.devices.find(item=>item.status==='device'&&/S20 FE|SM-G781/i.test(item.model))?.serial||'');}
  catch(reason){setError((reason as Error).message)}finally{reloading.current=false;setLoading(false)}
 },[]);
 useEffect(()=>{void reload();const timer=window.setInterval(()=>void reload(),20000);return()=>window.clearInterval(timer)},[reload]);
 useEffect(()=>{if(profile)setHeadline(profile.headlines[0]||'');},[profile?.id]);
 useEffect(()=>{setCaption(savedCaption);},[savedCaption,day]);
 useEffect(()=>()=>{if(screenshot)URL.revokeObjectURL(screenshot)},[screenshot]);
 const timeline=useMemo(()=>[...(data?.records||[])].reverse(),[data?.records]);

 async function chooseVideo(){
  setWorking(true);setError('');setNotice('');
  try{const result=await request('choose-video',{});if(result.paths?.[0]){setVideoPath(result.paths[0]);setNotice('Vídeo selecionado. Confira se o Instagram está na conta desejada antes de publicar.');}}
  catch(reason){setError((reason as Error).message)}finally{setWorking(false)}
 }
 async function saveCaption(){
  if(!data)return;setWorking(true);setError('');
  try{const captions=[...data.campaign.captions];captions[day-1]=caption;const result=await request('campaign',{captions});setData(current=>current?({...current,campaign:result.campaign}):current);setNotice(`Legenda do dia ${day} salva neste computador.`);}
  catch(reason){setError((reason as Error).message)}finally{setWorking(false)}
 }
 async function openInstagram(){
  if(!device)return;setWorking(true);setError('');setNotice('');
  try{const result=await request('open',{serial:device.serial});setNotice(result.message);}
  catch(reason){setError((reason as Error).message)}finally{setWorking(false);void reload()}
 }
 async function takeScreenshot(){
  if(!device)return;setWorking(true);setError('');
  try{const response=await fetch('/api/direct-instagram/screenshot?serial='+encodeURIComponent(device.serial),{credentials:'same-origin'});if(!response.ok){const result=await response.json();throw new Error(result.error||'Não foi possível capturar a tela do celular.')}const image=URL.createObjectURL(await response.blob());setScreenshot(current=>{if(current)URL.revokeObjectURL(current);return image});}
  catch(reason){setError((reason as Error).message)}finally{setWorking(false)}
 }
 async function prepare(){
  if(!profile||!device)return;setWorking(true);setError('');setNotice('');
  try{const result=await request('prepare',{profile_id:profile.id,serial:device.serial,video_path:videoPath,headline,caption:caption.trim()||savedCaption,campaign_day:day});setNotice(result.record.result||'Fluxo automático do Instagram concluído.');setVideoPath('');await reload();}
  catch(reason){setError((reason as Error).message)}finally{setWorking(false)}
 }
 async function markResult(record:RecordItem,result:'publicado'|'nao_publicado'|'incerto'){
  setWorking(true);setError('');
  try{await request('result',{id:record.id,result});await reload();setNotice(result==='publicado'?'Resultado registrado como publicado por confirmação manual.':result==='nao_publicado'?'Registrado como não publicado.':'Resultado marcado como incerto. Confira o Instagram antes de tentar novamente.');}
  catch(reason){setError((reason as Error).message)}finally{setWorking(false)}
 }
 const canPrepare=!!device?.instagram_installed&&!!profile&&!!videoPath&&!!(caption.trim()||savedCaption.trim())&&!working&&!loading;

 return <section className="direct-ig" aria-label="Publicação direta pelo Instagram no Galaxy S20 FE">
  <header className="direct-ig-hero">
   <div className="direct-ig-hero-icon"><Smartphone size={23}/></div>
   <div className="direct-ig-hero-copy"><span className="direct-ig-eyebrow">GLOBAL FIRST BR · PUBLICAÇÃO AUTOMÁTICA</span><h2>Instagram no Galaxy S20 FE</h2><p>Escolha o perfil, o vídeo e a legenda. O Studio conduz o Reel e publica pelo Instagram oficial.</p></div>
   <button type="button" className="direct-ig-button secondary" disabled={working} onClick={()=>void reload()}><RefreshCw size={15}/>Atualizar conexão</button>
  </header>

  <div className="direct-ig-campaign" aria-label="Meta da campanha">
   <div><strong>21 dias</strong><span>campanha</span></div><div><strong>10 Reels</strong><span>meta diária por perfil</span></div><div><strong>210 Reels</strong><span>meta por perfil</span></div>
   <p>Ao clicar em publicar, o Studio transfere o vídeo, abre o Reel, envia a legenda e confirma o compartilhamento. Não agenda publicações futuras.</p>
  </div>

  {(error||notice)&&<div className={'direct-ig-notice '+(error?'is-error':'')} role={error?'alert':'status'}>{error?<AlertTriangle size={17}/>:<Check size={17}/>}<span>{error||notice}</span></div>}

  <div className="direct-ig-grid">
   <section className="direct-ig-card">
    <div className="direct-ig-card-heading"><div><span className="direct-ig-step">1</span><h3>Conectar o celular</h3></div><span className={'direct-ig-status '+(device?.instagram_installed?'online':'offline')}>{loading?'Verificando':device?.instagram_installed?'Pronto':device?'Instagram não encontrado':'Aguardando S20 FE'}</span></div>
    {data?.adb_error&&<p className="direct-ig-muted">{data.adb_error}</p>}
    {!!data?.adb_version&&<small className="direct-ig-muted">{data.adb_version}</small>}
    {(data?.devices||[]).length>0?<label className="direct-ig-field">Aparelho Android<select value={serial} onChange={event=>setSerial(event.target.value)}>{data?.devices.map(item=><option key={item.serial} value={item.serial} disabled={item.status!=='device'||!(/S20 FE|SM-G781/i.test(item.model))}>{item.model} · {item.transport||'ADB'}{item.status!=='device'?' · autorize a depuração':''}{!(/S20 FE|SM-G781/i.test(item.model))?' · não é S20 FE':''}</option>)}</select></label>:<div className="direct-ig-empty"><Smartphone size={19}/><span>Conecte o S20 FE por USB ou Wi‑Fi e autorize a depuração quando o Android perguntar.</span></div>}
    {device&&<div className="direct-ig-device-meta"><span>Android {device.android||'—'}</span><span>Instagram {device.instagram_installed?device.instagram_version||'instalado':'não encontrado'}</span><span>{device.transport}</span></div>}
    {device&&!device.instagram_installed&&<p className="direct-ig-muted">Instale o aplicativo oficial do Instagram no S20 FE para abrir o fluxo assistido.</p>}
    <div className="direct-ig-actions"><button type="button" className="direct-ig-button secondary" disabled={!device?.instagram_installed||working} onClick={()=>void openInstagram()}><Smartphone size={15}/>Abrir Instagram</button><button type="button" className="direct-ig-button secondary" disabled={!device||working} onClick={()=>void takeScreenshot()}><Camera size={15}/>Ver tela do celular</button></div>
   </section>

   <section className="direct-ig-card">
    <div className="direct-ig-card-heading"><div><span className="direct-ig-step">2</span><h3>Montar o Reel</h3></div><span className="direct-ig-private">salvo só neste PC</span></div>
    <label className="direct-ig-field">Perfil do Studio<select value={profile?.id||''} onChange={event=>setProfileId(event.target.value)}>{profiles.map(item=><option key={item.id} value={item.id}>{item.name} · {item.handle}</option>)}</select></label>
    {!profiles.length&&<div className="direct-ig-empty"><CircleHelp size={18}/><span>Cadastre e salve um perfil Instagram no Editor de Reels para ele aparecer aqui.</span></div>}
    <label className="direct-ig-field">Dia da campanha<select value={day} onChange={event=>setDay(Number(event.target.value))}>{Array.from({length:21},(_,index)=><option key={index+1} value={index+1}>Dia {index+1} · {index<7?'Humor visual universal':index<14?'Refinamento brasileiro':'Convite para seguir'}</option>)}</select><small>Fase atual: {phase}.</small></label>
    <div className="direct-ig-field"><span>Vídeo do Reel</span><div className="direct-ig-file"><span title={videoPath}>{videoPath?videoPath.split(/[\\/]/).pop():'Nenhum vídeo selecionado'}</span><button type="button" className="direct-ig-button secondary" disabled={working} onClick={()=>void chooseVideo()}><Upload size={15}/>Escolher vídeo</button></div></div>
    <label className="direct-ig-field">Headline usada no vídeo<select value={headline} onChange={event=>setHeadline(event.target.value)}><option value="">Sem headline salva</option>{profile?.headlines.map((item,index)=><option key={index} value={item}>{item}</option>)}</select><small>Esta escolha fica no registro. O texto só aparece na imagem se já estiver no vídeo selecionado.</small></label>
    <label className="direct-ig-field">Legenda do dia {day}<textarea rows={4} maxLength={2200} value={caption} onChange={event=>setCaption(event.target.value)} placeholder="Escreva a legenda da campanha para este dia."/><small>{caption.length}/2.200 caracteres · sem geração automática.</small></label>
    <div className="direct-ig-actions"><button type="button" className="direct-ig-button secondary" disabled={working||!caption.trim()} onClick={()=>void saveCaption()}><Save size={15}/>Salvar legenda do dia</button><span className="direct-ig-day"><CalendarDays size={14}/>Dia {day} de 21</span></div>
   </section>

   <section className="direct-ig-card direct-ig-confirm-card">
    <div className="direct-ig-card-heading"><div><span className="direct-ig-step">3</span><h3>Publicar Reel</h3></div><span className="direct-ig-private"><Check size={13}/>fluxo automático</span></div>
    {profile?<div className="direct-ig-profile-check"><strong>Registro do Studio: {profile.handle}</strong><span>O Instagram publica na conta que estiver ativa no celular. O Studio não troca de conta.</span></div>:<p className="direct-ig-muted">Escolha um perfil do Studio para continuar.</p>}
    <div className="direct-ig-safety"><AlertTriangle size={17}/><span>Antes de iniciar, deixe aberta no Instagram a conta em que deseja publicar. O Studio transfere o vídeo, abre o Reel, preenche a legenda e só toca em “Compartilhar” quando confirma a tela e o texto.</span></div>
    <button type="button" className="direct-ig-button primary" disabled={!canPrepare} onClick={()=>void prepare()}>{working?<LoaderCircle className="is-spinning" size={17}/>:<Send size={16}/>}Transferir e publicar agora</button>
    {!device&&<small className="direct-ig-block-note">Aguardando o Galaxy S20 FE conectado ao ADB.</small>}{device&&!device.instagram_installed&&<small className="direct-ig-block-note">O aplicativo oficial do Instagram precisa estar instalado.</small>}
   </section>
  </div>

  {screenshot&&<section className="direct-ig-card direct-ig-phone-preview"><div className="direct-ig-card-heading"><h3>Conferência visual do celular</h3><button type="button" className="direct-ig-button secondary" onClick={()=>setScreenshot('')}>Fechar</button></div><img src={screenshot} alt="Captura da tela atual do Galaxy S20 FE"/></section>}

  <section className="direct-ig-card direct-ig-history">
   <div className="direct-ig-card-heading"><div><h3>Atividade recente</h3><p>Cada registro é local. “Preparado” não significa que foi publicado.</p></div><span>{timeline.length} registros</span></div>
   {!timeline.length?<div className="direct-ig-empty"><Send size={18}/><span>Nenhuma publicação preparada. Seus registros aparecerão aqui.</span></div>:timeline.map(record=><article className="direct-ig-record" key={record.id}>
    <div className="direct-ig-record-main"><strong>{record.profile_handle} · {record.video_name}</strong><span>Dia {record.campaign_day} · preparado {compactDate(record.created)}{record.completed?' · concluído '+compactDate(record.completed):''} · {record.device_model}</span><p>{record.status}: {record.result}</p></div>
    <div className="direct-ig-record-actions">{record.status==='Aberto para conferência'||record.status==='Aguardando conferência'?<><button type="button" disabled={working} onClick={()=>void markResult(record,'publicado')}><Check size={14}/>Registrei como publicado</button><button type="button" disabled={working} onClick={()=>void markResult(record,'incerto')}>Ainda vou conferir</button><button type="button" disabled={working} onClick={()=>void markResult(record,'nao_publicado')}>Não publiquei</button></>:<span className="direct-ig-result">{record.status}</span>}</div>
   </article>)}
  </section>
 </section>;
}
