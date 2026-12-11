import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import {CheckCircle2,Clapperboard,Music2,RefreshCw,Send,ShieldCheck,UsersRound,Video,CalendarDays,AlertCircle,CloudUpload,FolderOpen} from 'lucide-react';
import './clippers.css';

type Profile={id:string;handle:string;name:string;linked:boolean};
type Asset={id:string;profile:string;filename:string;size:number;created:number;origin?:string};
type State={profiles:Profile[];assets:Asset[];capabilities:{caption:boolean;music:string;collaborator:string;approval_required:boolean;live_tested:boolean}};
type Mode='scheduled'|'now';
async function req(url:string,post?:unknown){
 const res=await fetch(url,{method:post===undefined?'GET':'POST',credentials:'same-origin',
  headers:post===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},
  body:post===undefined?undefined:JSON.stringify(post)});
 const ct=res.headers.get('content-type')||'';
 if(!ct.toLowerCase().includes('application/json')){
  if(res.status===404&&url.includes('/clippers/publish/')){
   throw Error('O servidor Python ainda não carregou o upload dos Clipadores (rota 404). Aguarde as renderizações e publicações atuais terminarem; depois use Reiniciar no Wallace Studio e atualize a página.');
  }
  throw Error('O servidor retornou uma página inesperada (HTTP '+res.status+'). Atualize o Studio e confira se o Python está conectado.');
 }
 let data: any;
 try{data=await res.json()}
 catch{throw Error('A resposta do servidor veio incompleta. Atualize o Studio e tente novamente.')}
 if(!res.ok)throw Error(typeof data.error==='string'?data.error:'Não foi possível concluir (HTTP '+res.status+').');
 return data;
}
const niceSize=(bytes:number)=>(bytes/1024/1024).toLocaleString('pt-BR',{maximumFractionDigits:1})+' MB';
const futureDate=()=>{
 const d=new Date(Date.now()+86400000);d.setMinutes(0,0,0);d.setHours(15);
 return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')+'T15:00';
};
export default function ClippersSection({active=true}:{active?:boolean}){
 const [data,setData]=useState<State>({profiles:[],assets:[],capabilities:{caption:true,music:'experimental',collaborator:'experimental',approval_required:true,live_tested:false}});
 const [selectedProfile,setSelectedProfile]=useState('');
 const fileInput=useRef<HTMLInputElement|null>(null);
 const [dragging,setDragging]=useState(false);
 const [uploading,setUploading]=useState(false);
 const [uploadPercent,setUploadPercent]=useState(0);
 const [uploadAvailable,setUploadAvailable]=useState<boolean|null>(null);
 const [audioRemixAvailable,setAudioRemixAvailable]=useState<boolean|null>(null);
 const [selectedAsset,setSelectedAsset]=useState('');
 const [audioSwapEnabled,setAudioSwapEnabled]=useState(false);
 const [audioReference,setAudioReference]=useState('');
 const [durationMode,setDurationMode]=useState<'shortest'|'loop'>('shortest');
 const [buildingAudio,setBuildingAudio]=useState(false);
 const [caption,setCaption]=useState('');
 const [music,setMusic]=useState('');
 const [collab,setCollab]=useState('');
 const [mode,setMode]=useState<Mode>('scheduled');
 const [when,setWhen]=useState(futureDate);
 const [sending,setSending]=useState(false);
 const [loading,setLoading]=useState(false);
 const [notice,setNotice]=useState('');
 const [error,setError]=useState('');
 const [lastBatch,setLastBatch]=useState('');
 const [advanced,setAdvanced]=useState(true);
 const load=useCallback(async()=>{
  setLoading(true);
  try{
   const next=await req('/api/clippers/publish/state') as State;
   setData(next);
   setSelectedProfile(old=>next.profiles.some(p=>p.id===old)?old:(next.profiles[0]?.id||''));
   setError('');
  }catch(e){setError((e as Error).message)}
  finally{setLoading(false)}
 },[]);
 useEffect(()=>{void load()},[load]);
 useEffect(()=>{
  if(!active)return;
  let live=true;
  const check=()=>{void fetch('/api/clippers/publish/upload/init',{credentials:'same-origin',cache:'no-store'})
   .then(response=>{if(live)setUploadAvailable(response.status===405)})
   .catch(()=>{if(live)setUploadAvailable(false)});
   void fetch('/api/clippers/publish/audio/remix',{credentials:'same-origin',cache:'no-store'})
    .then(response=>{if(live)setAudioRemixAvailable(response.status===405)})
    .catch(()=>{if(live)setAudioRemixAvailable(false)});
  };
  check();
  const checkTimer=window.setInterval(check,15000);
  return()=>{live=false;window.clearInterval(checkTimer)};
 },[active]);
 useEffect(()=>{
  if(!active)return;
  try{
   const raw=sessionStorage.getItem('wallace-clippers-handoff-v1');
   if(!raw)return;
   sessionStorage.removeItem('wallace-clippers-handoff-v1');
   const value=JSON.parse(raw) as {profile?:string;count?:number};
   if(value.profile)setSelectedProfile(value.profile);
   if(value.count)setNotice(value.count+' vídeo(s) enviados do Explorar para download. Eles aparecerão aqui quando o download terminar.');
  }catch{/* Ignore stale handoff state */}
 },[active]);
 useEffect(()=>{
  if(!active)return;
  const timer=window.setInterval(()=>{
   void req('/api/clippers/publish/state').then((next:State)=>setData(next)).catch(()=>{});
  },6000);
  return()=>window.clearInterval(timer);
 },[active]);
 async function uploadFile(input:File){
  if(uploading)return;
  if(uploadAvailable===false){setError('O backend do Clipadores ainda não está atualizado. Aguarde as tarefas atuais terminarem e reinicie o Wallace Studio antes de enviar o MP4.');return;}
  if(!selectedProfile){setError('Primeiro escolha o perfil Instagram de destino.');return;}
  if(!input.name.toLowerCase().endsWith('.mp4')||input.size<1024||input.size>300_000_000){
   setError('Arraste um MP4 de até 300 MB.');return;
  }
  setUploading(true);setUploadPercent(0);setError('');setNotice('');
  let token='';
  try{
   const init=await req('/api/clippers/publish/upload/init',{profile:selectedProfile,filename:input.name,size:input.size}) as {token:string;chunk_size:number};
   token=init.token;
   for(let offset=0;offset<input.size;offset+=init.chunk_size){
    const chunk=input.slice(offset,Math.min(input.size,offset+init.chunk_size));
    const response=await fetch('/api/clippers/publish/upload/'+token+'/chunk',{
     method:'POST',credentials:'same-origin',
     headers:{'Content-Type':'application/octet-stream','X-Wallace-App':'1','X-Chunk-Offset':String(offset)},
     body:chunk
    });
    if(!response.ok){
     const failure=await response.json().catch(()=>null) as {error?:string}|null;
     throw Error(failure?.error||'Falha na transferência do vídeo (HTTP '+response.status+'). Tente novamente após atualizar o Studio.');
    }
    setUploadPercent(Math.round(Math.min(input.size,offset+chunk.size)*100/input.size));
   }
   const done=await req('/api/clippers/publish/upload/'+token+'/finish',{}) as {asset_id:string};
   await load();
   setSelectedAsset(done.asset_id);
   setNotice('MP4 recebido. Confira a prévia e a legenda antes de publicar.');
   token='';
  }catch(e){setError((e as Error).message)}
  finally{
   if(token)void req('/api/clippers/publish/upload/'+token+'/cancel',{}).catch(()=>{});
   setUploading(false);
   if(fileInput.current)fileInput.current.value='';
  }
 }
 const profile=data.profiles.find(p=>p.id===selectedProfile);
 const files=useMemo(()=>data.assets.filter(a=>a.profile===selectedProfile),[data.assets,selectedProfile]);
 useEffect(()=>{if(!files.some(a=>a.id===selectedAsset))setSelectedAsset(files[0]?.id||'')},[files,selectedAsset]);
 const file=files.find(a=>a.id===selectedAsset);
 const audioReferenceAsset=files.find(a=>a.id===audioReference);
 const audioChoices=files.filter(a=>a.id!==selectedAsset);
 useEffect(()=>{
  if(audioReference&&!audioChoices.some(a=>a.id===audioReference))setAudioReference('');
 },[audioReference,audioChoices]);
 async function renderWithReferenceAudio(){
  if(!selectedProfile||!selectedAsset||!audioReference||selectedAsset===audioReference||buildingAudio)return;
  setBuildingAudio(true);setError('');setNotice('');
  try{
   const data=await req('/api/clippers/publish/audio/remix',{
    profile:selectedProfile,video:selectedAsset,audio_source:audioReference,
    duration_mode:durationMode
   }) as {asset:{id:string;filename:string;audio_looped:boolean;video_trimmed:boolean;audio_trimmed:boolean;final_duration:number}};
   await load();
   setSelectedAsset(data.asset.id);
   setAudioSwapEnabled(false);
   setAudioReference('');
   setMusic('');
   setNotice('MP4 novo criado: '+data.asset.filename+'. O áudio original do vídeo principal foi removido.'
    +' Dura??o final: '+data.asset.final_duration.toFixed(2)+' s.'
    +(data.asset.video_trimmed?' O v?deo foi cortado ao fim do ?udio.':'')
    +(data.asset.audio_trimmed?' O ?udio foi cortado ao fim do v?deo.':'')
    +(data.asset.audio_looped?' O ?udio curto foi repetido.':'')
    +' M?sica da mLabs limpa. Confira a pr?via; o Instagram pode exibir como ?udio original.');
  }catch(e){setError((e as Error).message)}
  finally{setBuildingAudio(false)}
 }

 const validCollab=!collab.trim()||/^@[A-Za-z0-9._]{1,30}$/.test(collab.trim());
 const ready=!!(profile?.linked&&file&&!uploading&&!buildingAudio&&caption.trim().length>0&&caption.length<=2200&&validCollab&&(mode==='now'||when));
 const submit=async()=>{
  if(!ready||sending)return;
  const confirmation=[
    'Confirmar envio REAL à mLabs?',
    'Instagram: '+profile?.handle,
    'Vídeo: '+file?.filename,
    'Modo: '+(mode==='now'?'Publicar agora':'Agendar em '+when.replace('T',' ')),
    'Música: '+(music.trim()||'Sem seleção'),
    'Collab: '+(collab.trim()||'Sem convite'),
    'O worker fará a publicação/agendamento após confirmar as opções. Se a interface mLabs não confirmar música/collab, o envio será bloqueado.'
  ].join('\n');
  if(!window.confirm(confirmation))return;
  setSending(true);setError('');setNotice('');
  try{
   const result=await req('/api/clippers/publish/submit',{
    confirm:true,profile:selectedProfile,asset:selectedAsset,
    caption:caption.trim(),music:music.trim(),collaborator:collab.trim(),
    mode,when:mode==='scheduled'?when:''
   });
   setLastBatch(String(result.batch||''));setNotice('Lote encaminhado. Acompanhe a publicação no painel Instagram · Reels da mLabs. Nenhum resultado foi presumido.');
  }catch(e){setError((e as Error).message)}
  finally{setSending(false)}
 };
 return <section className="clp-root">
  <header className="clp-hero">
   <div className="clp-hero-label">WALLACE STUDIO · INSTAGRAM</div>
   <div className="clp-hero-content"><div><h2>Clipadores</h2><p>Vídeos sem identidade, música, legenda e colaboração. Tudo em um fluxo.</p></div>
    <button className="clp-button clp-ghost" type="button" disabled={loading} onClick={()=>void load()}><RefreshCw size={16}/>Atualizar mídia</button></div>
   <div className="clp-highlights"><span><Video size={15}/>{data.assets.length} vídeos crus</span><span><CheckCircle2 size={15}/>{data.profiles.filter(p=>p.linked).length} contas mLabs vinculadas</span><span><ShieldCheck size={15}/>Confirmação antes de publicar</span></div>
  </header>
  {uploadAvailable===false&&<div className="clp-alert clp-error clp-backend-warning" role="status"><AlertCircle size={17}/><div><strong>Upload aguardando atualização do servidor Python</strong><p>A tela Clipadores está atualizada, mas o servidor ainda está na versão anterior. Não reinicie enquanto houver renderizações ou publicações mLabs em andamento. Depois que terminarem, clique em <b>Reiniciar</b> no Studio e atualize a página.</p></div></div>}
  {error&&<div className="clp-alert clp-error" role="alert"><AlertCircle size={17}/>{error}</div>}
  {notice&&<div className="clp-alert clp-ok" role="status"><CheckCircle2 size={17}/>{notice}{lastBatch&&<small>Lote: {lastBatch.slice(0,12)}</small>}</div>}
  <div className="clp-grid">
   <div className="clp-col">
    <section className="clp-card">
     <div className="clp-step"><span>01</span><div><h3>Conta e vídeo</h3><p>Arraste um MP4, use o Explorar ou uma exportação do Editor.</p></div></div>
     <label className="clp-label">Perfil de destino<select value={selectedProfile} onChange={e=>setSelectedProfile(e.target.value)}>
      <option value="">Selecione um perfil</option>{data.profiles.map(p=><option key={p.id} value={p.id}>{p.handle}{p.linked?' · mLabs conectada':' · vincule na mLabs'}</option>)}
     </select></label>
     {profile&&!profile.linked&&<p className="clp-tip">Vincule este perfil ao acesso mLabs em Instagram · Reels antes de publicar. Conexão via Página do Facebook não muda o destino: o perfil deve ser Instagram.</p>}
      <div className={'clp-dropzone '+(dragging?'is-dragging':'')+(uploading?' is-uploading':'')}
       onDragEnter={e=>{e.preventDefault();setDragging(true)}}
       onDragOver={e=>{e.preventDefault();e.dataTransfer.dropEffect='copy';setDragging(true)}}
       onDragLeave={e=>{e.preventDefault();setDragging(false)}}
       onDrop={e=>{e.preventDefault();setDragging(false);const f=e.dataTransfer.files[0];if(f)void uploadFile(f)}}
       role="group" aria-label="Arraste e solte um vídeo MP4">
       <CloudUpload size={29}/>
       <strong>{uploading?'Enviando vídeo…':uploadAvailable===false?'Upload aguardando reinício':'Arraste seu MP4 aqui'}</strong>
       <span>ou escolha um arquivo do computador · até 300 MB</span>
       {uploading?<progress max={100} value={uploadPercent}>{uploadPercent}%</progress>:
        <button type="button" className="clp-button clp-ghost" disabled={!selectedProfile||uploadAvailable===false} onClick={()=>fileInput.current?.click()}><FolderOpen size={15}/>Selecionar MP4</button>}
       <input ref={fileInput} type="file" accept=".mp4,video/mp4" className="clp-upload-input"
        aria-label="Escolher MP4 para Clipadores" onChange={e=>{const f=e.target.files?.[0];if(f)void uploadFile(f)}}/>
      </div>
      <p className="clp-upload-hint">Também pode selecionar Reels em Explorar e clicar em <b>Enviar ao Clipadores</b>. Os downloads aparecem aqui quando concluídos.</p>
      <label className="clp-label">Vídeos disponíveis<select value={selectedAsset} onChange={e=>setSelectedAsset(e.target.value)}>
      <option value="">Selecione um arquivo</option>{files.map(f=><option key={f.id} value={f.id}>{f.filename} · {niceSize(f.size)} · {f.origin==='upload'?'Upload':f.origin==='explorar'?'Explorar':f.origin==='audio_swap'?'Áudio trocado':'Editor'}</option>)}
     </select></label>
     {!data.profiles.length&&<p className="clp-tip">No Editor de Reels, crie ou abra a conta Instagram, escolha “Sem identidade · Clipadores”, salve e exporte um vídeo. Depois clique em Atualizar mídia.</p>}
     {!!data.profiles.length&&!files.length&&<p className="clp-tip">Este perfil ainda não tem vídeos. Arraste um MP4 ou envie os selecionados do Explorar.</p>}
    </section>
     <section className="clp-card">
      <div className="clp-step"><span>02</span><div><h3>Trocar áudio do vídeo (opcional)</h3>
       <p>Use o som de outro MP4 que você tenha autorização para utilizar. O Studio cria uma cópia e preserva os originais.</p></div></div>
      <label className="clp-audio-switch">
       <input type="checkbox" checked={audioSwapEnabled} onChange={e=>setAudioSwapEnabled(e.target.checked)}/>
       <span><strong>Usar áudio de outro vídeo</strong><small>Substituir completamente a faixa original do vídeo principal.</small></span>
      </label>
      {audioSwapEnabled&&<div className="clp-audio-tools">
       <label className="clp-label">Vídeo que contém o áudio desejado
        <select value={audioReference} onChange={e=>setAudioReference(e.target.value)}>
         <option value="">Escolha um segundo MP4…</option>
         {audioChoices.map(item=><option key={item.id} value={item.id}>{item.filename} · {niceSize(item.size)}</option>)}
        </select>
       </label>
       {audioReferenceAsset&&<div className="clp-audio-preview"><Music2 size={15}/><span>Ouvir o áudio de referência</span>
        <audio key={audioReferenceAsset.id} controls preload="none" src={'/api/clippers/publish/video/'+audioReferenceAsset.id}/></div>}
       <div className="clp-audio-muted"><CheckCircle2 size={16}/><strong>?udio original do v?deo principal: removido automaticamente.</strong></div>
       <fieldset className="clp-audio-duration">
        <legend>Ajustar dura??o do MP4 gerado</legend>
        <label className={durationMode==='shortest'?'selected':''}>
         <input type="radio" name="clippers-duration-mode" checked={durationMode==='shortest'} onChange={()=>setDurationMode('shortest')}/>
         <span><strong>Cortar no mais curto (padr?o)</strong><small>V?deo 15 s + ?udio 10 s = v?deo final de 10 s. Sem repetir ou alterar a velocidade da m?sica.</small></span>
        </label>
        <label className={durationMode==='loop'?'selected':''}>
         <input type="radio" name="clippers-duration-mode" checked={durationMode==='loop'} onChange={()=>setDurationMode('loop')}/>
         <span><strong>Manter v?deo completo e repetir ?udio curto</strong><small>V?deo 15 s + ?udio 10 s = v?deo final de 15 s com repeti??o nos 5 s finais.</small></span>
        </label>
       </fieldset>
       <p className="clp-audio-details">Se o ?udio for mais longo que o v?deo, ele ser? cortado ao final do v?deo nos dois modos. A trilha inclui vozes e efeitos. O Instagram n?o garante reconhecimento de faixa oficial.</p>
       {audioRemixAvailable===false&&<p className="clp-tip">Troca de áudio aguardando reinício seguro do servidor Python. Aguarde os downloads e publicações terminarem antes de usar Reiniciar.</p>}
       <button type="button" className="clp-button clp-audio-create" disabled={!selectedAsset||!audioReference||buildingAudio||uploading||audioRemixAvailable!==true}
        onClick={()=>void renderWithReferenceAudio()}><Music2 size={16}/>{buildingAudio?'Gerando novo MP4…':'Gerar vídeo com áudio substituído'}</button>
       <small>Depois de gerar, confira a prévia à direita. Nada será publicado automaticamente.</small>
      </div>}
     </section>
     <section className="clp-card">
      <div className="clp-step"><span>03</span><div><h3>Legenda do Reel</h3><p>Texto enviado ao campo de legenda da mLabs, sem substituir pela legenda fixa do perfil.</p></div></div>
     <textarea className="clp-caption" aria-label="Legenda Clipadores" placeholder="Escreva a legenda da campanha, menções e hashtags…" rows={6} maxLength={2200} value={caption} onChange={e=>setCaption(e.target.value)}/>
     <div className="clp-count">{caption.length} / 2.200 caracteres</div>
    </section>
    <section className="clp-card">
     <button type="button" className="clp-expand" aria-expanded={advanced} onClick={()=>setAdvanced(p=>!p)}><div className="clp-step"><span>04</span><div><h3>Configurações avançadas mLabs</h3><p>Música comercial e convite de colaboração.</p></div></div><span>{advanced?'−':'+'}</span></button>
     {advanced&&<div className="clp-advanced">
      <label className="clp-label"><span><Music2 size={16}/>Pesquisar música comercial</span><input type="text" maxLength={120} value={music} onChange={e=>setMusic(e.target.value)} placeholder="Nome exato da música no catálogo mLabs"/></label>
      <small>O worker tentará pesquisar e escolher a música na etapa “Configurações de Áudio”. O trecho inicial não é configurável pelo Instagram. Sem resultado confirmado, ele interrompe antes de publicar.</small>
      <label className="clp-label"><span><UsersRound size={16}/>Convidar colaborador (Collab)</span><input type="text" value={collab} onChange={e=>setCollab(e.target.value)} maxLength={31} placeholder="@conta_profissional"/></label>
      {collab&&!validCollab&&<small className="clp-field-error">Use @usuario, sem espaços.</small>}
      <small>Collab é convite para conta profissional e depende da aceitação no Instagram. Não confundir com menção na legenda.</small>
      <div className="clp-experimental">Automação avançada em validação: se a mLabs mudar seus controles, o worker vai parar sem clicar em Publicar.</div>
     </div>}
    </section>
    <section className="clp-card">
     <div className="clp-step"><span>05</span><div><h3>Publicação</h3><p>Escolha quando enviar à mLabs.</p></div></div>
     <div className="clp-modes"><label className={mode==='scheduled'?'active':''}><input type="radio" checked={mode==='scheduled'} onChange={()=>setMode('scheduled')}/><CalendarDays size={16}/>Agendar</label><label className={mode==='now'?'active':''}><input type="radio" checked={mode==='now'} onChange={()=>setMode('now')}/><Send size={16}/>Publicar agora</label></div>
     {mode==='scheduled'&&<label className="clp-label">Data e horário<input aria-label="Data e horário para Clipadores" type="datetime-local" value={when} onChange={e=>setWhen(e.target.value)}/></label>}
     <p className="clp-publish-note">Nenhuma postagem acontece ao selecionar arquivos ou preencher os campos. O envio só começa depois de clicar e confirmar abaixo.</p>
     <button type="button" className="clp-button clp-primary" disabled={!ready||sending||loading} onClick={()=>void submit()}><Send size={17}/>{sending?'Enviando…':'Revisar e enviar à mLabs'}</button>
    </section>
   </div>
   <aside className="clp-side">
    <section className="clp-card clp-preview"><div className="clp-preview-heading"><Clapperboard size={17}/><strong>Prévia do MP4 cru</strong></div>
     <div className="clp-phone">{file?<video key={file.id} src={'/api/clippers/publish/video/'+file.id} controls playsInline preload="metadata"/>:<div><Video size={36}/><span>Arraste um MP4 ou selecione um vídeo</span></div>}</div>
     {file&&<div className="clp-file"><strong>{file.filename}</strong><small>{niceSize(file.size)} · arquivo local verificado</small></div>}
     <div className="clp-preview-caption"><strong>Como ficará a legenda</strong><p>{caption||'Sua legenda aparecerá aqui.'}</p></div>
    </section>
    <section className="clp-card clp-guide"><h3>Etapas do fluxo</h3><p><strong>Origem</strong> → Arrastar MP4, Explorar ou Editor</p><p><strong>Clipadores</strong> → Trocar áudio (opcional) + legenda + Collab</p><p><strong>mLabs</strong> → Upload → Validar opções → Publicar ou agendar</p><small>Confira o resultado na área Instagram · Reels. Este painel não interpreta aceite de convite como publicação concluída.</small></section>
   </aside>
  </div>
 </section>;
}
