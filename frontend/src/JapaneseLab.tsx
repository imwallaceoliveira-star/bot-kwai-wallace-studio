import {useCallback,useEffect,useMemo,useState} from 'react';
import {ArrowDownToLine,ArrowUp,CalendarClock,Check,CheckCheck,ChevronRight,Clock3,Download,FileVideo,ImagePlus,LoaderCircle,Pause,Play,Plus,RefreshCw,Save,Trash2,Upload,X} from 'lucide-react';
import './japanese-lab.css';

type Validation={path?:string;size?:number;width?:number;height?:number;orientation?:string;duration?:number;video_codec?:string;audio?:boolean;audio_codec?:string;compatible?:boolean};
type VideoData={id:string;title:string;author:string;url:string;duration:number|null;cover:boolean};
type Reel={id:string;source_id:string;source:string;source_url:string;path:string;duration:number|null;validation:Validation;download_progress:{state:string;done:number;total:number;info:string}|null;cover_url:string;cover_applied:boolean;caption_applied:boolean;caption_override:string|null;caption_custom:boolean;caption:string;status:string;scheduled_at:string;external_batch:string;error:string;position:number;video:VideoData};
type Experiment={id:string;name:string;status:string;profile_id:string;quantity:number;window_hours:number;start_at:string;cover_path:string;caption:string;created:string;updated:string};
type Profile={id:string;handle:string;name:string;connected:boolean;reason:string};
type LabState={experiment:Experiment;items:Reel[];profiles:Profile[];counts:{received:number;prepared:number;approved:number;scheduled:number;published:number;failed:number};preferences:Record<string,boolean>;history:Experiment[];cover_url:string;capacity_note:string};
type Tab='Vídeos'|'Configurações'|'Fila'|'Agendamento'|'Histórico';

const API='/api/japanese/';
async function post(path:string,data:unknown){
 const response=await fetch(API+path,{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},credentials:'same-origin',body:JSON.stringify(data)});
 const value=await response.json();if(!response.ok)throw new Error(value.error||'Não foi possível concluir.');return value;
}
const localDateTime=(offsetMinutes=60)=>{const date=new Date(Date.now()+offsetMinutes*60000);date.setMinutes(Math.ceil(date.getMinutes()/15)*15,0,0);return new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,16)};
const formatTime=(value:string)=>value?new Date(value).toLocaleString('pt-BR',{dateStyle:'short',timeStyle:'short'}):'—';
const formatSize=(bytes:number)=>bytes<1024*1024?`${Math.round(bytes/1024)} KB`:`${(bytes/(1024*1024)).toFixed(1)} MB`;
const progressLabel=(progress:NonNullable<Reel['download_progress']>)=>progress.total>0?`${(progress.done/1048576).toFixed(1)} / ${(progress.total/1048576).toFixed(1)} MB · ${Math.min(100,Math.floor(progress.done/progress.total*100))}%`:progress.info||progress.state||'Aguardando a fila compartilhada';
const statusClass=(status:string)=>status.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]+/g,'-');

export default function JapaneseLab({isVisible,onNavigateExplore,tasksPaused,onTogglePause,taskControlBusy}:{isVisible:boolean;onNavigateExplore:()=>void;tasksPaused:boolean;onTogglePause:()=>void;taskControlBusy:boolean}){
 const [data,setData]=useState<LabState|null>(null);
 const [tab,setTab]=useState<Tab>('Vídeos');
 const [loading,setLoading]=useState(false);
 const [saving,setSaving]=useState(false);
 const [busyAction,setBusyAction]=useState('');
 const [error,setError]=useState('');
 const [notice,setNotice]=useState('');
 const [dirty,setDirty]=useState(false);
 const [name,setName]=useState('Instagram Zero — Japonês');
 const [profileId,setProfileId]=useState('');
 const [quantity,setQuantity]=useState(30);
 const [windowHours,setWindowHours]=useState(24);
 const [startAt,setStartAt]=useState(localDateTime());
 const [caption,setCaption]=useState('');
 const [selected,setSelected]=useState<Set<string>>(new Set());
 const [replaceCustom,setReplaceCustom]=useState(false);
 const [captionEdits,setCaptionEdits]=useState<Record<string,string>>({});

 const refresh=useCallback(async(silent=false)=>{
  if(!silent)setLoading(true);
  try{
   const response=await fetch(API+'state',{credentials:'same-origin',cache:'no-store'});
   const value=await response.json();if(!response.ok)throw new Error(value.error||'Não foi possível abrir JAPONÊS.');
   setData(value as LabState);setError('');
  }catch(cause){if(!silent)setError((cause as Error).message)}
  finally{if(!silent)setLoading(false)}
 },[]);
 useEffect(()=>{if(!isVisible)return;void refresh();const timer=window.setInterval(()=>void refresh(true),5000);return()=>window.clearInterval(timer)},[isVisible,refresh]);
 useEffect(()=>{
  if(!data||dirty)return;
  setName(data.experiment.name);setProfileId(data.experiment.profile_id||'');setQuantity(data.experiment.quantity||30);
  setWindowHours(data.experiment.window_hours||24);setStartAt(data.experiment.start_at||localDateTime());setCaption(data.experiment.caption||'');
 },[data,dirty]);

 const itemIds=useMemo(()=>data?.items.map(item=>item.id)||[],[data?.items]);
 const readyCount=data?.items.filter(item=>item.status==='Pronto'||item.status==='Aprovado'||item.status==='Agendado'||item.status==='Agendando'||item.status==='Publicado').length||0;
 const approvedCount=data?.items.filter(item=>['Aprovado','Agendando','Agendado','Publicado'].includes(item.status)).length||0;
 const scheduledCount=data?.items.filter(item=>item.status==='Agendado').length||0;
 const hasSchedule=Boolean(data?.items.length&&data.items.every(item=>item.scheduled_at));
 const selectAll=()=>setSelected(new Set(itemIds));
 const toggle=(id:string)=>setSelected(current=>{const next=new Set(current);next.has(id)?next.delete(id):next.add(id);return next});
 const run=async(label:string,action:()=>Promise<unknown>,success:string)=>{
  setBusyAction(label);setError('');setNotice('');
  try{await action();await refresh(true);setNotice(success)}catch(cause){setError((cause as Error).message)}finally{setBusyAction('')}
 };
 const saveSettings=async()=>{
  if(!data)return;setSaving(true);setError('');setNotice('');
  try{await post('settings',{experiment_id:data.experiment.id,name,profile_id:profileId,quantity,window_hours:windowHours,start_at:startAt,caption});setDirty(false);await refresh(true);setNotice('Configurações salvas.')}catch(cause){setError((cause as Error).message)}finally{setSaving(false)}
 };
 const uploadCover=async(file?:File)=>{
  if(!file||!data)return;setBusyAction('cover');setError('');setNotice('');
  try{const form=new FormData();form.append('experiment_id',data.experiment.id);form.append('file',file);const response=await fetch(API+'cover',{method:'POST',headers:{'X-Wallace-App':'1'},credentials:'same-origin',body:form});const value=await response.json();if(!response.ok)throw new Error(value.error||'Não foi possível salvar a capa.');await refresh(true);setNotice('Capa salva e vinculada aos itens pendentes.')}catch(cause){setError((cause as Error).message)}finally{setBusyAction('')}
 };
 const useMlabsCover=async()=>{
  if(!data||!profileId)return;setBusyAction('cover');setError('');setNotice('');
  try{await post('cover/use-mlabs',{experiment_id:data.experiment.id,profile_id:profileId});await refresh(true);setNotice('Capa salva na mLabs copiada para o experimento e aplicada aos itens pendentes.')}catch(cause){setError((cause as Error).message)}finally{setBusyAction('')}
 };
 const savePreference=async(key:string,value:boolean)=>{
  if(!data)return;setData({...data,preferences:{...data.preferences,[key]:value}});
  try{await post('preferences',{[key]:value})}catch(cause){setError((cause as Error).message);void refresh(true)}
 };
 const processItems=()=>run('process',()=>post('process',{ids:selected.size?[...selected]:undefined}), 'A fila de processamento foi atualizada. Os arquivos originais permanecem guardados.');
 const applyMetadata=()=>run('apply',()=>post('apply',{replace_custom:replaceCustom}), 'Capa e legenda aplicadas aos vídeos ainda não enviados.');
 const approveItems=()=>run('approve',()=>post('approve',{ids:selected.size?[...selected]:undefined}), 'Reels prontos aprovados.');
 const createExperiment=()=>run('new',()=>post('new',{}).then(()=>{setDirty(false);setSelected(new Set())}), 'Novo experimento criado. O anterior foi mantido no histórico.');
 const moveItem=async(id:string,direction:-1|1)=>{
  if(!data)return;const index=data.items.findIndex(item=>item.id===id),next=index+direction;if(index<0||next<0||next>=data.items.length)return;
  const order=[...data.items.map(item=>item.id)];[order[index],order[next]]=[order[next],order[index]];
  await run('reorder',()=>post('reorder',{ids:order}),'Ordem atualizada.');
 };
 const saveCaption=async(id:string,reset=false)=>{
  const text=captionEdits[id]??data?.items.find(item=>item.id===id)?.caption??'';
  setBusyAction('caption-'+id);setError('');setNotice('');
  try{await post('caption',{id,reset,caption:text});if(reset)setCaptionEdits(current=>{const next={...current};delete next[id];return next});await refresh(true);setNotice(reset?'Legenda padrão restaurada.':'Legenda individual salva sem alterar o texto.')}catch(cause){setError((cause as Error).message)}finally{setBusyAction('')}
 };
 const removeSelected=()=>{
  if(!selected.size||!window.confirm(`Remover ${selected.size} item(ns) deste experimento? Os arquivos locais originais serão preservados.`))return;
  void run('remove',()=>post('remove',{ids:[...selected]}),'Itens removidos da fila; os arquivos originais foram preservados.').then(()=>setSelected(new Set()));
 };
 const generateSchedule=()=>run('schedule',()=>post('schedule/preview',{}),'Programação criada. Confira cada horário antes de enviar.');
 const submitSchedule=()=>{
  if(!window.confirm('Enviar este lote aprovado à mLabs? A automação poderá agendar as publicações reais.'))return;
  void run('submit',()=>post('schedule/submit',{confirm:true}),'Envio iniciado. O status mudará para Agendado somente após a confirmação da mLabs.');
 };
 const exportPackage=()=>{
  if(!window.confirm('Criar um ZIP local copiando os vídeos aprovados? Arquivos de vídeo podem ocupar vários gigabytes.'))return;
  setBusyAction('export');setError('');
  void fetch(API+'export',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},credentials:'same-origin',body:JSON.stringify({confirm:true})})
   .then(async response=>{if(!response.ok){const value=await response.json();throw new Error(value.error||'Não foi possível exportar.')}const blob=await response.blob();const disposition=response.headers.get('content-disposition')||'';const match=disposition.match(/filename="?([^";]+)"?/i);const url=URL.createObjectURL(blob);const anchor=document.createElement('a');anchor.href=url;anchor.download=match?.[1]||'japones-lote.zip';anchor.click();window.setTimeout(()=>URL.revokeObjectURL(url),5000);setNotice('Pacote de vídeos, capas, legendas e cronograma criado.');})
   .catch(cause=>setError((cause as Error).message)).finally(()=>setBusyAction(''));
 };

 const applyDefaults=(patch:Partial<Experiment>)=>{
  if(patch.name!==undefined)setName(patch.name);if(patch.profile_id!==undefined)setProfileId(patch.profile_id);
  if(patch.quantity!==undefined)setQuantity(patch.quantity);if(patch.window_hours!==undefined)setWindowHours(patch.window_hours);
  if(patch.start_at!==undefined)setStartAt(patch.start_at);if(patch.caption!==undefined)setCaption(patch.caption);setDirty(true);
 };
 const tabs:Tab[]=['Vídeos','Configurações','Fila','Agendamento','Histórico'];

 return <div className="japanese-lab">
  <header className="japanese-head"><div><span className="japanese-eyebrow">WALLACE STUDIO · EXPERIMENTO DE CONTEÚDO</span><h1>🇯🇵 JAPONÊS</h1><p>Produção em lote para Instagram Zero. A capa e a legenda são fornecidas por você.</p></div><div className="japanese-head-actions"><button type="button" className="japanese-button secondary" title="Este controle pausa ou retoma as tarefas de todas as seções do Studio." onClick={onTogglePause} disabled={taskControlBusy}>{tasksPaused?<Play size={15}/>:<Pause size={15}/>} {taskControlBusy?'Atualizando…':tasksPaused?'Retomar tarefas':'Pausar tarefas'}</button><button type="button" className="japanese-button secondary" onClick={createExperiment} disabled={!!busyAction}><Plus size={15}/> Novo experimento</button></div></header>
  {error&&<div className="japanese-alert error" role="alert"><span>{error}</span><button aria-label="Fechar erro" onClick={()=>setError('')}><X size={15}/></button></div>}
  {notice&&<div className="japanese-alert success" role="status"><Check size={15}/><span>{notice}</span><button aria-label="Fechar aviso" onClick={()=>setNotice('')}><X size={15}/></button></div>}
  {loading&&!data?<div className="japanese-loading"><LoaderCircle className="spin"/> Carregando experimento…</div>:!data?<section className="japanese-card japanese-empty"><strong>JAPONÊS ainda não está ativo neste servidor.</strong><p>O backend precisa carregar a nova versão quando as filas atuais puderem reiniciar com segurança.</p></section>:<>
   <section className="japanese-stats" aria-label="Resumo do experimento">
    <article><span>VÍDEOS RECEBIDOS</span><strong>{data.items.length}/{data.experiment.quantity}</strong><small>na biblioteca do experimento</small></article>
    <article><span>PREPARADOS</span><strong>{readyCount}/{data.experiment.quantity}</strong><small>MP4 validado para revisão</small></article>
    <article><span>APROVADOS</span><strong>{approvedCount}/{data.experiment.quantity}</strong><small>liberados para programação</small></article>
    <article><span>AGENDADOS</span><strong>{scheduledCount}/{data.experiment.quantity}</strong><small>{data.counts.published} publicação(ões) confirmada(s)</small></article>
   </section>
   <nav className="japanese-tabs" aria-label="Abas do experimento" role="tablist">
    {tabs.map(label=><button type="button" key={label} role="tab" aria-selected={tab===label} onClick={()=>setTab(label)}>{label}{label==='Vídeos'&&<small>{data.items.length}</small>}</button>)}
   </nav>
   {tab==='Vídeos'&&<section className="japanese-card japanese-videos">
    <div className="japanese-section-head"><div><span className="japanese-eyebrow">BIBLIOTECA DO EXPLORAR</span><h2>Vídeos do experimento</h2><p>Envie até 30 resultados por vez. Duplicatas são ignoradas.</p></div><button className="japanese-button secondary" onClick={onNavigateExplore}><FileVideo size={15}/> Voltar ao Explorar</button></div>
    {!data.items.length?<div className="japanese-empty"><FileVideo size={25}/><strong>Nenhum vídeo recebido</strong><p>No Explorar, selecione vídeos, confirme que tem permissão para reutilizá-los e use “Enviar para JAPONÊS”.</p></div>:<>
     <div className="japanese-toolbar"><div><button type="button" className="japanese-text-button" onClick={selectAll}>Selecionar todos</button><button type="button" className="japanese-text-button" onClick={()=>setSelected(new Set())}>Limpar seleção</button><span>{selected.size} selecionado(s)</span></div><button type="button" className="japanese-button secondary" onClick={()=>void refresh()}><RefreshCw size={14}/> Atualizar</button></div>
     <div className="japanese-list">{data.items.map((item,index)=><article className="japanese-reel" key={item.id}>
      <label className="japanese-check"><input type="checkbox" checked={selected.has(item.id)} onChange={()=>toggle(item.id)} aria-label={'Selecionar Reel '+(index+1)}/></label>
      <div className="japanese-reel-number">{String(index+1).padStart(2,'0')}</div>
      {item.cover_url&&item.cover_applied?<img className="japanese-cover-thumb" src={item.cover_url+'?v='+encodeURIComponent(data.experiment.updated)} alt="Capa aplicada a este Reel"/>:<div className="japanese-cover-thumb empty"><FileVideo size={20}/></div>}
      <div className="japanese-reel-main"><strong>{item.video?.title||'Vídeo sem título'}</strong><span>@{(item.video?.author||'perfil').replace(/^@/,'')} · {item.source} · {item.duration?`${Math.round(item.duration)} s`:'duração a validar'}</span>
       {item.validation?.width&&<small>{item.validation.width}×{item.validation.height} · {item.validation.video_codec?.toUpperCase()} · {item.validation.audio?'com áudio':'sem áudio'} · {formatSize(item.validation.size||0)}</small>}
       {item.status==='Processando'&&<div className="japanese-progress" aria-label="Progresso real do download"><div><span style={{width:item.download_progress?.total?`${Math.min(100,item.download_progress.done/item.download_progress.total*100)}%`:'0%'}}/></div><small>{item.download_progress?progressLabel(item.download_progress):'Aguardando a fila compartilhada'}</small></div>}
       {item.error&&<small className="japanese-error-text">{item.error}</small>}
       <details className="japanese-caption-edit"><summary>{item.caption_custom?'Legenda individual personalizada':'Editar legenda deste Reel'}</summary><textarea value={captionEdits[item.id]??item.caption} maxLength={2200} disabled={!!item.external_batch} onChange={event=>setCaptionEdits({...captionEdits,[item.id]:event.target.value})}/><div><button type="button" className="japanese-text-button" disabled={busyAction==='caption-'+item.id||!!item.external_batch} onClick={()=>void saveCaption(item.id)}>Salvar texto</button>{item.caption_custom&&<button type="button" className="japanese-text-button" disabled={busyAction==='caption-'+item.id||!!item.external_batch} onClick={()=>void saveCaption(item.id,true)}>Restaurar legenda padrão</button>}{item.external_batch&&<small>Enviado à mLabs; confira ou altere a legenda diretamente lá.</small>}</div></details>
      </div>
      <span className={'japanese-status status-'+statusClass(item.status)}>{item.status}</span>
      <div className="japanese-item-actions"><button title="Mover para cima" aria-label="Mover para cima" disabled={index===0||!!item.external_batch} onClick={()=>void moveItem(item.id,-1)}><ArrowUp size={14}/></button><button title="Mover para baixo" aria-label="Mover para baixo" disabled={index===data.items.length-1||!!item.external_batch} onClick={()=>void moveItem(item.id,1)}><ChevronRight size={14}/></button></div>
     </article>)}</div>
     <div className="japanese-action-row"><button type="button" className="japanese-button secondary" onClick={processItems} disabled={!!busyAction||!data.items.some(item=>['Recebido','Falhou','Cancelado'].includes(item.status))}>{busyAction==='process'?<LoaderCircle className="spin" size={15}/>:<RefreshCw size={15}/>} Processar vídeos recebidos</button><button type="button" className="japanese-button primary" onClick={applyMetadata} disabled={!!busyAction||!data.items.length||!data.experiment.cover_path||!data.experiment.caption}><ImagePlus size={15}/> Aplicar capa e legenda a todos</button><button type="button" className="japanese-button secondary" onClick={approveItems} disabled={!!busyAction||!data.items.some(item=>item.status==='Pronto')}><CheckCheck size={15}/> Aprovar {selected.size?'seleção':'todos prontos'}</button><button type="button" className="japanese-button danger" onClick={removeSelected} disabled={!!busyAction||!selected.size||data.items.some(item=>selected.has(item.id)&&['Processando','Agendando','Agendado','Publicado'].includes(item.status))}><Trash2 size={15}/> Remover selecionados</button></div>
    </>}
   </section>}
   {tab==='Configurações'&&<div className="japanese-config-grid">
    <section className="japanese-card"><div className="japanese-section-head"><div><span className="japanese-eyebrow">EXPERIMENTO ATUAL</span><h2>Destino e programação</h2><p>Essas escolhas valem para os próximos itens ainda não enviados.</p></div></div>
     <label className="japanese-field">Nome do experimento<input value={name} maxLength={100} onChange={event=>applyDefaults({name:event.target.value})}/></label>
     <label className="japanese-field">Perfil Instagram<select value={profileId} onChange={event=>applyDefaults({profile_id:event.target.value})}><option value="">Escolha uma conta…</option>{data.profiles.map(profile=><option key={profile.id} value={profile.id}>{profile.handle}{profile.connected?' · mLabs conectada':' · acesso pendente'}</option>)}</select></label>
     {profileId&&data.profiles.find(profile=>profile.id===profileId)?.reason&&<p className="japanese-help warning">{data.profiles.find(profile=>profile.id===profileId)?.reason}</p>}
     <div className="japanese-fields-two"><label className="japanese-field">Quantidade de Reels<input type="number" min={1} max={30} value={quantity} onChange={event=>applyDefaults({quantity:Math.max(1,Math.min(30,Number(event.target.value)||1))})}/></label><label className="japanese-field">Janela de postagem (horas)<input type="number" min={1} max={24} value={windowHours} onChange={event=>applyDefaults({window_hours:Math.max(1,Math.min(24,Number(event.target.value)||1))})}/></label></div>
     <label className="japanese-field">Data e horário inicial<input type="datetime-local" value={startAt} onChange={event=>applyDefaults({start_at:event.target.value})}/></label>
     <div className="japanese-divider"/><div className="japanese-section-head small"><div><span className="japanese-eyebrow">CAPA DO EXPERIMENTO</span><h2>Miniatura da publicação</h2><p>A imagem é enviada como capa à mLabs. Ela não é inserida no vídeo.</p></div></div>
     <div className="japanese-cover-picker">{data.cover_url?<img src={data.cover_url+'?v='+encodeURIComponent(data.experiment.updated)} alt="Prévia da capa do experimento"/>:<div className="japanese-cover-empty"><ImagePlus size={26}/><span>Adicione uma imagem</span></div>}<div><label className="japanese-button secondary japanese-upload"><Upload size={15}/>{busyAction==='cover'?'Salvando…':'Importar capa'}<input type="file" accept="image/png,image/jpeg,image/webp" disabled={!!busyAction} onChange={event=>void uploadCover(event.target.files?.[0])}/></label><button type="button" className="japanese-button secondary" disabled={!!busyAction||!profileId} onClick={()=>void useMlabsCover()}><ImagePlus size={14}/> Usar capa salva da mLabs</button><small>PNG, JPG ou WEBP · até 20 MB. A imagem é ajustada sem deformar.</small><small>Recomendado: 1080 × 1920 px.</small></div></div>
     <div className="japanese-divider"/><label className="japanese-field">Legenda japonesa do experimento<textarea value={caption} maxLength={2200} rows={8} placeholder="Cole aqui a legenda preparada por você. O Studio preserva o texto, os emojis e as quebras de linha." onChange={event=>applyDefaults({caption:event.target.value})}/><small>{caption.length}/2.200 caracteres · sem tradução ou reescrita automática</small></label>
     <button type="button" className="japanese-button primary" disabled={!dirty||saving} onClick={()=>void saveSettings()}>{saving?<LoaderCircle className="spin" size={15}/>:<Save size={15}/>} Salvar configurações</button>
    </section>
    <section className="japanese-card"><span className="japanese-eyebrow">AUTOMAÇÕES LOCAIS</span><h2>Preferências para novos lotes</h2><p>O envio ao mLabs sempre exige aprovação e uma confirmação explícita.</p>
     <p className="japanese-import-note">A importação do Explorar é iniciada por você ao clicar em “Enviar para JAPONÊS”; o Studio não monitora buscas em segundo plano.</p>
     {([['auto_cover','Aplicar a capa padrão aos itens novos'],['auto_caption','Aplicar a legenda padrão aos itens novos'],['auto_process','Baixar e validar vídeos recebidos'],['add_to_current','Adicionar ao experimento atual'],['schedule_after_approval','Gerar horários depois da aprovação']] as [string,string][]).map(([key,label])=><label className="japanese-toggle" key={key}><span>{label}</span><input type="checkbox" checked={Boolean(data.preferences[key])} onChange={event=>void savePreference(key,event.target.checked)}/></label>)}
     <div className="japanese-info-box warning"><strong>Pausa compartilhada</strong><p>“Pausar tarefas” no cabeçalho também pausa downloads e filas das outras seções do Studio.</p></div>
     <div className="japanese-info-box"><strong>Sem IA ou monitoramento</strong><p>O Studio não cria nem traduz a legenda, não gera capa e não acompanha viralização ou seguidores.</p></div>
     <div className="japanese-info-box"><strong>O vídeo original fica intacto</strong><p>Se o formato não for compatível, uma cópia H.264 vertical é criada para publicação. O arquivo recebido continua preservado.</p></div>
    </section>
   </div>}
   {tab==='Fila'&&<section className="japanese-card"><div className="japanese-section-head"><div><span className="japanese-eyebrow">ESTADOS DO PROCESSO</span><h2>Fila e aprovação</h2><p>Falhas individuais ficam visíveis e não interrompem os demais vídeos.</p></div></div><div className="japanese-status-guide">{['Recebido','Processando','Pronto','Aprovado','Agendando','Agendado','Publicado','Falhou','Cancelado'].map(status=><span key={status} className={'japanese-status status-'+statusClass(status)}>{status}</span>)}</div>{data.items.length?<div className="japanese-list compact">{data.items.map((item,index)=><article className="japanese-reel" key={item.id}><span className="japanese-reel-number">{String(index+1).padStart(2,'0')}</span><div className="japanese-reel-main"><strong>{item.video?.title||item.source_id}</strong><span>{item.validation?.compatible?'MP4 H.264 vertical compatível':item.validation?.video_codec?`${item.validation.video_codec.toUpperCase()} · ${item.validation.orientation||'orientação desconhecida'}`:'Aguardando validação'}{item.scheduled_at?' · '+formatTime(item.scheduled_at):''}</span>{item.error&&<small className="japanese-error-text">{item.error}</small>}</div><span className={'japanese-status status-'+statusClass(item.status)}>{item.status}</span></article>)}</div>:<div className="japanese-empty"><FileVideo size={24}/><strong>A fila está vazia</strong><p>Envie vídeos pelo Explorar para começar.</p></div>}</section>}
   {tab==='Agendamento'&&<section className="japanese-card"><div className="japanese-section-head"><div><span className="japanese-eyebrow">REVISÃO ANTES DE ENVIAR</span><h2>Distribuição em {data.experiment.window_hours} horas</h2><p>O intervalo é uniforme. O primeiro horário é definido nas configurações.</p></div></div><div className="japanese-info-box"><strong>Regra desta seção</strong><p>{data.capacity_note} Os 30 horários são distribuídos dentro da janela escolhida, sem recorrência depois do lote.</p></div><div className="japanese-schedule-summary"><div><span>APROVADOS</span><strong>{approvedCount}/{data.experiment.quantity}</strong></div><div><span>AGENDADOS CONFIRMADOS</span><strong>{scheduledCount}/{data.experiment.quantity}</strong></div><div><span>PERFIL DE DESTINO</span><strong>{data.profiles.find(profile=>profile.id===profileId)?.handle||'Escolha nas Configurações'}</strong></div></div><div className="japanese-action-row"><button className="japanese-button secondary" disabled={!!busyAction||approvedCount!==data.experiment.quantity} onClick={generateSchedule}><CalendarClock size={15}/> Gerar programação</button><button className="japanese-button primary" disabled={!!busyAction||!hasSchedule||!data.items.every(item=>item.status==='Aprovado'||item.status==='Agendando'||item.status==='Agendado'||item.status==='Publicado')} onClick={submitSchedule}><Check size={15}/> Confirmar agendamento na mLabs</button><button className="japanese-button secondary" disabled={!!busyAction||approvedCount===0} onClick={exportPackage}>{busyAction==='export'?<LoaderCircle className="spin" size={15}/>:<Download size={15}/>} Exportar pacote</button></div><ol className="japanese-schedule-list">{data.items.filter(item=>item.scheduled_at).map((item,index)=><li key={item.id}><span>Reel {String(index+1).padStart(2,'0')}</span><strong>{formatTime(item.scheduled_at)}</strong><em>{item.video?.title||'Vídeo'}</em></li>)}</ol>{data.items.some(item=>item.external_batch)&&<p className="japanese-help">Lotes enviados: a confirmação de cada horário vem da mLabs. Resultado incerto exige conferência na agenda antes de tentar novamente.</p>}</section>}
   {tab==='Histórico'&&<section className="japanese-card"><div className="japanese-section-head"><div><span className="japanese-eyebrow">EXPERIMENTOS LOCAIS</span><h2>Histórico</h2><p>Os estados e a correspondência dos arquivos permanecem salvos no computador.</p></div></div>{data.history.length?<div className="japanese-history">{data.history.map(item=><article key={item.id}><div><strong>{item.name}</strong><span>{formatTime(item.created)} · {item.status}</span></div><span>{(item as Experiment&{item_count?:number}).item_count||0} vídeos</span><span>{(item as Experiment&{scheduled?:number}).scheduled||0} agendados</span><span>{(item as Experiment&{published?:number}).published||0} publicados</span></article>)}</div>:<div className="japanese-empty"><Clock3 size={24}/><strong>Nenhum experimento arquivado</strong><p>Ao criar um novo experimento, o atual aparece aqui.</p></div>}</section>}
  </>}
 </div>;
}
