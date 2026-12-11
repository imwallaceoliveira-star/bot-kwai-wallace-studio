import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {Activity, AlertCircle, ArrowRight, Bot, Check, CheckCircle2, ChevronDown, CirclePause, Clock3, Download, Film, FlaskConical, ListChecks, LoaderCircle, Play, Plus, RefreshCw, Save, Search, Send, ShieldCheck, Sparkles, Trash2, Video, X} from 'lucide-react';
import type {AssistantLabConfig} from '../assistant/feature';
import '../assistant/assistant-lab.css';

type Profile = {id:string;name:string;handle:string;has_template:boolean;phrase_enabled:boolean};
type Candidate = {id:string;search_run_id:string;title:string;author:string;views:number|null;duration:number|null;source:string;approved:boolean;cover_url:string;url:string};
type RenderResult = {id:string;name:string;state:string;headline?:string;path?:string;error?:string};
type Mission = {id:string;profile_id:string;handle:string;objective:string;state:string;config:Record<string,any>;progress:Record<string,any>;next_action:string;last_error:string;created_at:string;updated_at:string;search_run_id:string;render_queue_id:string;publish_batch_ids:string[];candidates?:Candidate[];events?:Array<{kind:string;message:string;created_at:string}>;renders?:RenderResult[]};
type Plan = Record<string,any>;
type LabState = {profiles:Profile[];missions:Mission[];recipes:Array<{profile_id:string;name:string;config:Record<string,any>}>;queue:{downloads:boolean;render:boolean;publishing:boolean;download_limit:number}};

async function request<T=any>(path:string, method='GET', body?:unknown):Promise<T>{
  const response=await fetch(path,{method,credentials:'same-origin',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});
  const payload=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(payload.error||`Não consegui completar a ação (${response.status}).`);
  return payload as T;
}
const tomorrow=()=>{const date=new Date();date.setDate(date.getDate()+1);return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;};
const datePt=(value:string)=>{if(!value)return '—';const [year,month,day]=value.slice(0,10).split('-');return `${day}/${month}/${year}`;};
const viewsText=(value:number|null|undefined)=>{if(value==null)return 'views indisponíveis';if(value>=1_000_000)return `${(value/1_000_000).toLocaleString('pt-BR',{maximumFractionDigits:1})} mi`;if(value>=1_000)return `${(value/1_000).toLocaleString('pt-BR',{maximumFractionDigits:1})} mil`;return `${value} views`;};
const timeText=(value:string)=>{try{return new Date(value).toLocaleString('pt-BR',{dateStyle:'short',timeStyle:'short'});}catch{return value;}};
const STATE_LABEL:Record<string,string>={PLANNED:'Plano pronto',SEARCHING:'Buscando',WAITING_REVIEW:'Aguardando sua revisão',QUEUED_DOWNLOAD:'Na fila de downloads',DOWNLOADING:'Baixando e preparando',READY_TO_RENDER:'Pronto para editar',RENDERING:'Renderizando',WAITING_FINAL_APPROVAL:'Revisão final',PUBLISHING:'Enviando para mLabs',PAUSED:'Pausada',PARTIAL:'Concluída parcialmente',DONE:'Concluída',FAILED:'Precisa de atenção',CANCELLED:'Cancelada'};
const STATE_ICON:Record<string,typeof CheckCircle2>={DONE:CheckCircle2,SEARCHING:LoaderCircle,DOWNLOADING:LoaderCircle,QUEUED_DOWNLOAD:Clock3,RENDERING:LoaderCircle,PUBLISHING:LoaderCircle,PARTIAL:AlertCircle,FAILED:AlertCircle,PAUSED:CirclePause,WAITING_REVIEW:ListChecks,WAITING_FINAL_APPROVAL:ShieldCheck,READY_TO_RENDER:Film};

type Props={config:AssistantLabConfig};
export default function AssistantLabPage({config}:Props){
  const [lab,setLab]=useState<LabState>({profiles:[],missions:[],recipes:[],queue:{downloads:false,render:false,publishing:false,download_limit:3}});
  const [activeId,setActiveId]=useState('');
  const [detail,setDetail]=useState<Mission|null>(null);
  const [profileId,setProfileId]=useState('');
  const [objective,setObjective]=useState('');
  const [terms,setTerms]=useState('');
  const [goal,setGoal]=useState('');
  const [dailyLimit,setDailyLimit]=useState('5');
  const [startDay,setStartDay]=useState(tomorrow());
  const [publishTime,setPublishTime]=useState('09:00');
  const [plan,setPlan]=useState<Plan|null>(null);
  const [selection,setSelection]=useState<string[]>([]);
  const [moreTerms,setMoreTerms]=useState('');
  const [viralMode,setViralMode]=useState<'shorten'|'multiply'|''>('');
  const [headline,setHeadline]=useState('');
  const [fit,setFit]=useState<'cover'|'contain'>('cover');
  const [deliveryMode,setDeliveryMode]=useState('schedule');
  const [caption,setCaption]=useState('');
  const [preview,setPreview]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const poller=useRef<number|undefined>(undefined);
  const selectedProfile=lab.profiles.find(item=>item.id===profileId);
  const recipe=lab.recipes.find(item=>item.profile_id===profileId);
  const activeMission=lab.missions.find(item=>item.id===activeId);
  const candidates=detail?.candidates||[];
  const approved=candidates.filter(item=>item.approved).length;
  const selectedCandidates=useMemo(()=>new Set(selection),[selection]);
  const completedRenders=(detail?.renders||[]).filter(item=>item.state==='Concluído'&&item.path);
  const renderResults=detail?.renders||[];
  const failedRenders=renderResults.filter(item=>item.state==='Falhou');
  const failedDownloads=Array.isArray(detail?.progress?.download_failures)?detail.progress.download_failures.length:0;
  const missionEvents=detail?.events||[];
  const doneCount=Number(detail?.progress?.confirmed_posts||0);

  const load=useCallback(async()=>{
    const response=await request<LabState>('/api/assistant-lab/state');
    setLab(response);
    setProfileId(previous=>previous||response.profiles[0]?.id||'');
    if(activeId){
      const loaded=await request<{mission:Mission}>(`/api/assistant-lab/missions/${activeId}`);
      setDetail(loaded.mission);
    }
  },[activeId]);
  useEffect(()=>{
    let live=true;
    const tick=async()=>{try{const response=await request<LabState>('/api/assistant-lab/state');if(!live)return;setLab(response);setProfileId(previous=>previous||response.profiles[0]?.id||'');if(activeId){const loaded=await request<{mission:Mission}>(`/api/assistant-lab/missions/${activeId}`);if(live)setDetail(loaded.mission);}}catch(reason){if(live)setError((reason as Error).message);}};
    void tick();poller.current=window.setInterval(()=>void tick(),1600);
    return()=>{live=false;if(poller.current)window.clearInterval(poller.current);};
  },[activeId]);
  useEffect(()=>{if(recipe){setTerms((recipe.config.query_terms||[]).join('\n'));setDailyLimit(String(recipe.config.daily_limit||5));setPublishTime(recipe.config.publish_time||'09:00');}},[profileId]);
  useEffect(()=>()=>{if(preview)URL.revokeObjectURL(preview);},[preview]);

  async function run<T=any>(task:()=>Promise<T>,success?:string){setBusy(true);setError('');setNotice('');try{const result=await task();if(success)setNotice(success);await load();return result;}catch(reason){setError((reason as Error).message);return null;}finally{setBusy(false);}}
  const payload=()=>({profile:profileId,objective,query_terms:terms.split(/[\n,;]+/).map(item=>item.trim()).filter(Boolean),goal_count:goal?Number(goal):null,daily_limit:dailyLimit,start_day:startDay,publish_time:publishTime,viral_mode:viralMode});

  async function makePlan(){const response=await run(()=>request<{plan:Plan}>('/api/assistant-lab/plan','POST',payload()));if(response)setPlan(response.plan);}
  async function createMission(){const response=await run(()=>request<{mission:Mission}>('/api/assistant-lab/missions','POST',payload()),'Plano salvo. Nenhuma publicação começou.');if(response){setPlan(null);setDetail(response.mission);setActiveId(response.mission.id);setSelection([]);}}
  async function missionAction(action:string,body:Record<string,unknown>={},message?:string){if(!activeId)return;const response=await run(()=>request<{mission:Mission}>(`/api/assistant-lab/missions/${activeId}/${action}`,'POST',body),message);if(response?.mission){setDetail(response.mission);setLab(current=>({...current,missions:current.missions.map(item=>item.id===activeId?response.mission:item)}));}}
  async function saveRecipe(){await run(()=>request('/api/assistant-lab/recipes','POST',{profile:profileId,name:selectedProfile?.name||selectedProfile?.handle,query_terms:terms.split(/[\n,;]+/).map(item=>item.trim()).filter(Boolean),daily_limit:dailyLimit,publish_time:publishTime,viral_mode:viralMode}),'Receita salva para este perfil.');}
  async function renderPreview(){
    if(!detail||!selection.length){setError('Selecione um candidato aprovado.');return;}
    const candidate=selection.find(id=>detail.progress?.source_map?.[id])||Object.keys(detail.progress?.source_map||{})[0];
    if(!candidate){setError('Baixe primeiro um vídeo aprovado para gerar a prévia.');return;}
    await run(async()=>{const response=await fetch(`/api/assistant-lab/missions/${detail.id}/preview`,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({candidate_id:candidate,headline,fit})});if(!response.ok){const payload=await response.json().catch(()=>({}));throw new Error(payload.error||'Não consegui gerar a prévia.');}const blob=await response.blob();if(preview)URL.revokeObjectURL(preview);setPreview(URL.createObjectURL(blob));return true;},'Prévia atualizada.');
  }
  async function confirmPublish(){
    if(!window.confirm('Confirmar o envio dos vídeos revisados para a mLabs? A publicação ou o agendamento será iniciado.'))return;
    await missionAction('publish',{confirm:true,mode:deliveryMode,start_day:startDay,publish_time:publishTime,caption,schedule_variant:dailyLimit==='10'?'daynight':'standard'},'Envio confirmado. A missão vai acompanhar o resultado da mLabs.');
  }
  function chooseMission(item:Mission){setActiveId(item.id);setDetail(null);setSelection([]);setPreview('');setPlan(null);}
  function toggleCandidate(id:string){setSelection(current=>current.includes(id)?current.filter(value=>value!==id):[...current,id]);}

  return <div className="assistant-lab assistant-operational">
    <section className="assistant-lab-hero">
      <div className="assistant-lab-orbit assistant-lab-orbit-one"/><div className="assistant-lab-orbit assistant-lab-orbit-two"/>
      <div className="assistant-lab-hero-copy">
        <span className="assistant-lab-kicker"><FlaskConical size={14}/> WALLACE STUDIO · ASSISTENTE LOCAL</span>
        <h2>Seu próximo lote, <span>organizado.</span></h2>
        <p>Descreva o resultado. O Assistente monta o plano, coordena busca, revisão, downloads e edição, e espera sua confirmação antes de enviar à mLabs.</p>
        <span className="assistant-lab-beta"><Sparkles size={13}/> BETA OPERACIONAL · {config.version||'1.0'}</span>
      </div><div className="assistant-lab-mark" aria-hidden="true"><Bot size={43}/><span/></div>
    </section>

    <section className="assistant-lab-queue-strip" aria-label="Estado das filas">
      <div><Activity size={16}/><span>Downloads</span><b>{lab.queue.downloads?'Em andamento':'Livre'}</b></div>
      <div><Film size={16}/><span>Renderização</span><b>{lab.queue.render?'Em andamento':'Livre'}</b></div>
      <div><Send size={16}/><span>Publicação</span><b>{lab.queue.publishing?'Em andamento':'Livre'}</b></div>
      <small>Até {lab.queue.download_limit||3} downloads simultâneos · cada missão pode ser pausada e retomada</small>
    </section>

    {(error||notice)&&<div className={`assistant-lab-alert ${error?'is-error':'is-success'}`} role={error?'alert':'status'}>{error?<AlertCircle size={17}/>:<CheckCircle2 size={17}/>}<span>{error||notice}</span><button onClick={()=>{setError('');setNotice('');}} aria-label="Fechar aviso"><X size={16}/></button></div>}

    <div className="assistant-lab-layout">
      <div className="assistant-lab-primary">
        <section className="assistant-lab-card assistant-lab-composer">
          <div className="assistant-lab-card-title"><span className="assistant-lab-step">01</span><div><h3>O que você quer concluir?</h3><p>Escolha o perfil e descreva a meta. O Assistente não executa nada até você iniciar cada etapa.</p></div></div>
          <label className="assistant-lab-label">Perfil do Studio
            <select value={profileId} onChange={event=>{setProfileId(event.target.value);setPlan(null);}} disabled={!lab.profiles.length}>
              {!lab.profiles.length&&<option value="">Nenhum perfil ativo no Editor</option>}
              {lab.profiles.map(item=><option key={item.id} value={item.id}>{item.handle} · {item.name}</option>)}
            </select>
          </label>
            <label className="assistant-lab-label">Sua meta
              <textarea value={objective} onChange={event=>setObjective(event.target.value)} maxLength={600} rows={2} placeholder="Ex.: Deixa o @meuperfil abastecido até domingo com vídeos da novela…"/>
            </label>
          <div className="assistant-lab-field-grid">
            <label className="assistant-lab-label">Termos para buscar <small>um por linha · até 20</small>
              <textarea value={terms} onChange={event=>{setTerms(event.target.value);setPlan(null);}} rows={4} placeholder={'nome do personagem\nnome da novela\n#hashtag'} />
            </label>
            <div className="assistant-lab-field-stack">
              <label className="assistant-lab-label">Meta de vídeos <small>vazio = preencher os horários livres</small><input type="number" min="1" max="200" value={goal} onChange={event=>{setGoal(event.target.value);setPlan(null);}} placeholder="Automática"/></label>
              <label className="assistant-lab-label">Início da agenda <input type="date" value={startDay} onChange={event=>{setStartDay(event.target.value);setPlan(null);}}/></label>
              <div className="assistant-lab-field-inline"><label className="assistant-lab-label">Por dia<select value={dailyLimit} onChange={event=>setDailyLimit(event.target.value)}><option value="5">5 Reels</option><option value="10">5 de dia + 5 à noite</option></select></label><label className="assistant-lab-label">Horário<input type="time" value={publishTime} onChange={event=>setPublishTime(event.target.value)}/></label></div>
            </div>
          </div>
          <label className="assistant-lab-label">Teste viral antes da edição<select value={viralMode} onChange={event=>setViralMode(event.target.value as ''|'shorten'|'multiply')}><option value="">Desativado</option><option value="shorten">Encurtador · cria um corte de até ~1:25</option><option value="multiply">Multiplicador · divide em partes de até 60 s</option></select><small>Usa o processamento já existente do Studio.</small></label>
          <div className="assistant-lab-composer-actions"><button className="assistant-lab-button primary" disabled={busy||!profileId||!objective.trim()} onClick={()=>void makePlan()}><ListChecks size={16}/> Montar plano</button><button className="assistant-lab-button secondary" disabled={busy||!profileId} onClick={()=>void saveRecipe()}><Save size={15}/> Salvar configuração do perfil</button>{recipe&&<span className="assistant-lab-recipe-pill">Receita: {recipe.name}</span>}</div>
          {plan&&<div className="assistant-lab-plan-review">
            <div className="assistant-lab-plan-heading"><div><span className="assistant-lab-overline">REVISE ANTES DE CRIAR</span><h4>Este é o plano sugerido</h4></div><span className={plan.calendar_verified?'assistant-lab-verified':'assistant-lab-estimate'}>{plan.calendar_verified?'Agenda sincronizada':'Estimativa local'}</span></div>
            <div className="assistant-lab-plan-grid"><div><small>PERFIL</small><b>{plan.profile?.handle}</b></div><div><small>VÍDEOS</small><b>{plan.requested_count}</b></div><div><small>BUSCA</small><b>{plan.source}</b></div><div><small>PERÍODO</small><b>{datePt(plan.start_day)} – {datePt(plan.until)}</b></div></div>
            <p>{plan.calendar_note}</p>{plan.source_note&&<p className="assistant-lab-warning">{plan.source_note}</p>}
            <div className="assistant-lab-plan-terms">{(plan.query_terms||[]).map((term:string)=><span key={term}>{term}</span>)}</div>
            <button className="assistant-lab-button primary" disabled={busy} onClick={()=>void createMission()}><Check size={16}/> Criar missão e revisar detalhes</button>
          </div>}
        </section>

        {detail&&<section className="assistant-lab-card assistant-lab-mission-detail">
          <div className="assistant-lab-card-title"><span className="assistant-lab-step">02</span><div><h3>{detail.handle} · Missão</h3><p>{detail.objective}</p></div><MissionBadge state={detail.state}/></div>
          <p className="assistant-lab-next"><ArrowRight size={15}/>{detail.next_action}</p>
          {detail.last_error&&<p className="assistant-lab-warning"><AlertCircle size={15}/>{detail.last_error}</p>}
          <div className="assistant-lab-progress-grid"><div><strong>{detail.progress?.found||candidates.length}</strong><small>candidatos</small></div><div><strong>{detail.progress?.approved||approved}</strong><small>aprovados</small></div><div><strong>{detail.progress?.downloaded||0}</strong><small>baixados</small></div><div><strong>{completedRenders.length}</strong><small>renderizados</small></div><div><strong>{doneCount}</strong><small>confirmados</small></div></div>
          {detail.state==='SEARCHING'&&<div className="assistant-lab-search-progress"><div><span style={{width:`${Math.min(100,Math.round(100*(detail.progress?.completed_queries||0)/Math.max(1,detail.progress?.queries||1)))}%`}}/></div><small>{detail.progress?.current_query?`Buscando “${detail.progress.current_query}” · `:''}{detail.progress?.pages||0} páginas · {detail.progress?.scanned||0} itens verificados</small></div>}
          <div className="assistant-lab-stage-actions">
            {['PLANNED','FAILED'].includes(detail.state)&&<button className="assistant-lab-button primary" disabled={busy} onClick={()=>void missionAction('search',{append:false},'Busca iniciada. Os resultados aparecerão aqui para revisão.') }><Search size={15}/>{detail.progress?.found?'Buscar novamente':'Iniciar busca'}</button>}
            {['WAITING_REVIEW','PARTIAL'].includes(detail.state)&&<div className="assistant-lab-search-more"><label className="assistant-lab-label">Ampliar a busca <small>adicione termos ou deixe em branco para continuar páginas pendentes</small><textarea rows={2} value={moreTerms} onChange={event=>setMoreTerms(event.target.value)} placeholder={'termo novo\n#hashtag'}/></label><button className="assistant-lab-button secondary" disabled={busy||(!moreTerms.trim()&&!(detail.progress?.pending_queries||[]).length)} onClick={()=>void missionAction('search',{append:true,extra_terms:moreTerms.split(/[\n,;]+/).map(item=>item.trim()).filter(Boolean)},'Busca ampliada. Os resultados novos serão somados sem duplicar vídeos.') }><Plus size={15}/>{(detail.progress?.pending_queries||[]).length?'Continuar busca':'Buscar mais termos'}</button></div>}
            {['WAITING_REVIEW','PARTIAL'].includes(detail.state)&&<button className="assistant-lab-button primary" disabled={busy||!selection.length} onClick={()=>void missionAction('approve',{ids:selection},`${selection.length} candidatos aprovados para esta missão.`)}><Check size={15}/> Aprovar seleção ({selection.length})</button>}
            {approved>0&&['WAITING_REVIEW','PARTIAL','FAILED'].includes(detail.state)&&<button className="assistant-lab-button secondary" disabled={busy} onClick={()=>void missionAction('download',{viral_mode:viralMode},'Downloads adicionados ao fluxo do Studio.') }><Download size={15}/> Baixar aprovados ({approved})</button>}
            {failedDownloads>0&&<button className="assistant-lab-button secondary" disabled={busy} onClick={()=>void missionAction('retry-download',{viral_mode:viralMode},'Somente os downloads que falharam foram reenfileirados.') }><RefreshCw size={15}/> Repetir {failedDownloads} download(s) falho(s)</button>}
            {detail.state==='DOWNLOADING'&&<span className="assistant-lab-inline-working"><LoaderCircle size={15}/> O Studio está baixando e importando os itens. Você pode continuar usando outras seções.</span>}
            {detail.state==='QUEUED_DOWNLOAD'&&<span className="assistant-lab-inline-working"><Clock3 size={15}/> A missão está aguardando sua vez na fila.</span>}
            {detail.state==='READY_TO_RENDER'&&<button className="assistant-lab-button primary" disabled={busy} onClick={()=>void renderPreview()}><Video size={15}/> Gerar prévia do template</button>}
            {['READY_TO_RENDER','PARTIAL'].includes(detail.state)&&Number(detail.progress?.downloaded)>0&&<button className="assistant-lab-button secondary" disabled={busy||detail.state==='PARTIAL'&&failedRenders.length>0} onClick={()=>void missionAction('render',{headline,fit},'Renderização enviada à fila do Editor.') }><Film size={15}/> Renderizar para revisão</button>}
            {detail.state==='PARTIAL'&&failedRenders.length>0&&<button className="assistant-lab-button secondary" disabled={busy} onClick={()=>void missionAction('render',{headline,fit,retry_failed:true},'Somente os vídeos que falharam serão renderizados novamente.') }><RefreshCw size={15}/> Repetir {failedRenders.length} render(s) falho(s)</button>}
            {detail.state==='RENDERING'&&<span className="assistant-lab-inline-working"><LoaderCircle size={15}/> Renderizando na fila existente do Editor.</span>}
            {detail.state==='WAITING_FINAL_APPROVAL'&&<span className="assistant-lab-inline-working"><ShieldCheck size={15}/> Os renders estão prontos. Revise cada vídeo abaixo antes de confirmar.</span>}
            {detail.state==='PUBLISHING'&&<span className="assistant-lab-inline-working"><LoaderCircle size={15}/> Acompanhando a confirmação da mLabs.</span>}
            {detail.state==='PAUSED'&&<button className="assistant-lab-button primary" disabled={busy} onClick={()=>void missionAction('resume') }><Play size={15}/> Retomar missão</button>}
            {!['DONE','CANCELLED','PAUSED','PUBLISHING','DOWNLOADING','QUEUED_DOWNLOAD','RENDERING'].includes(detail.state)&&<button className="assistant-lab-button quiet" disabled={busy} onClick={()=>void missionAction('pause') }><CirclePause size={15}/> Pausar</button>}
            {detail.state==='DONE'&&<span className="assistant-lab-complete"><CheckCircle2 size={17}/> Missão concluída com confirmações da mLabs.</span>}
          </div>

          {['WAITING_REVIEW','PARTIAL'].includes(detail.state)&&candidates.length>0&&<div className="assistant-lab-candidates-wrap">
            <div className="assistant-lab-subhead"><div><h4>Escolha os candidatos</h4><p>Ordenados pelos views disponíveis nesta busca verificada. A decisão final é sua.</p></div><span>{candidates.length} encontrados</span></div>
            {detail.progress?.partial&&<div className="assistant-lab-warning">Busca parcial: {detail.progress?.scanned||0} itens verificados. Amplie a busca antes de concluir se precisar de mais opções.</div>}
            <div className="assistant-lab-candidates">{candidates.map(candidate=><label className={`assistant-lab-candidate ${selectedCandidates.has(candidate.id)?'selected':''}`} key={candidate.id}>
              <input type="checkbox" checked={selectedCandidates.has(candidate.id)} onChange={()=>toggleCandidate(candidate.id)}/>
              <div className="assistant-lab-candidate-cover">{candidate.cover_url&&<img src={candidate.cover_url} loading="lazy" onError={event=>{event.currentTarget.style.display='none';}}/>}<span><Film size={20}/></span></div>
              <div className="assistant-lab-candidate-copy"><strong>{candidate.title||'Vídeo sem título'}</strong><small>@{candidate.author||'perfil não informado'} · {candidate.source}{candidate.duration?` · ${Math.round(candidate.duration)} s`:''}</small><b>{viewsText(candidate.views)}</b></div>
              {candidate.approved&&<i className="assistant-lab-approved"><Check size={12}/> aprovado</i>}
            </label>)}</div>
          </div>}

          {(detail.state==='READY_TO_RENDER'||detail.state==='RENDERING'||detail.state==='WAITING_FINAL_APPROVAL'||detail.state==='PARTIAL')&&Number(detail.progress?.downloaded)>0&&<div className="assistant-lab-edit-panel">
            <div className="assistant-lab-subhead"><div><h4>Editar com o perfil do Editor</h4><p>Usa o template salvo para {detail.handle}. A prévia não inicia a renderização.</p></div></div>
            <label className="assistant-lab-label">Headline opcional <small>vazio = usar a headline fixa do perfil</small><textarea rows={2} maxLength={280} value={headline} onChange={event=>setHeadline(event.target.value)} placeholder="A headline fixa do perfil será aplicada"/></label>
            <div className="assistant-lab-field-inline"><label className="assistant-lab-label">Enquadramento<select value={fit} onChange={event=>setFit(event.target.value as 'cover'|'contain')}><option value="cover">Preencher o quadro</option><option value="contain">Mostrar quadro inteiro</option></select></label><div className="assistant-lab-preview-box">{preview?<img src={preview} alt="Prévia do template com o vídeo"/>:<div><Video size={24}/><span>A prévia aparece aqui</span></div>}</div></div>
          </div>}

          {renderResults.length>0&&<div className="assistant-lab-render-list"><div className="assistant-lab-subhead"><div><h4>Revisão dos renders</h4><p>Confirme somente os arquivos que você assistiu e aprovou.</p></div><span>{completedRenders.length}/{renderResults.length}</span></div>
            {renderResults.map((item,index)=><div className="assistant-lab-render-item" key={item.id||index}><div className="assistant-lab-render-media">{item.state==='Concluído'?<video controls preload="metadata" src={`/api/assistant-lab/missions/${detail.id}/output/${completedRenders.findIndex(done=>done.id===item.id)}`}/>:<span className={item.state==='Falhou'?'is-error':''}>{item.state==='Falhou'?<AlertCircle size={22}/>:<LoaderCircle size={22}/>} {item.state}</span>}</div><div><strong>{item.name}</strong><small>{item.headline||'Sem headline'}</small>{item.error&&<small className="assistant-lab-error-text">{item.error}</small>}</div></div>)}
          </div>}

          {detail.state==='WAITING_FINAL_APPROVAL'&&<div className="assistant-lab-publish-box">
            <div className="assistant-lab-subhead"><div><h4>Como quer enviar?</h4><p>A capa e a legenda fixas do perfil mLabs serão aplicadas automaticamente.</p></div></div>
            <div className="assistant-lab-delivery-options"><label className={deliveryMode==='schedule'?'active':''}><input type="radio" name="delivery" value="schedule" checked={deliveryMode==='schedule'} onChange={()=>setDeliveryMode('schedule')}/><Clock3 size={16}/><span>Agendar nos próximos horários livres</span></label><label className={deliveryMode==='now_and_schedule'?'active':''}><input type="radio" name="delivery" value="now_and_schedule" checked={deliveryMode==='now_and_schedule'} onChange={()=>setDeliveryMode('now_and_schedule')}/><Send size={16}/><span>Até 5 agora, restante nos horários livres</span></label><label className={deliveryMode==='now'?'active':''}><input type="radio" name="delivery" value="now" checked={deliveryMode==='now'} onChange={()=>setDeliveryMode('now')}/><Play size={16}/><span>Publicar até 5 agora</span></label></div>
            {deliveryMode!=='now'&&<div className="assistant-lab-field-inline"><label className="assistant-lab-label">Começar em<input type="date" value={startDay} onChange={event=>setStartDay(event.target.value)}/></label><label className="assistant-lab-label">Horário diário<input type="time" value={publishTime} onChange={event=>setPublishTime(event.target.value)}/></label></div>}
            <label className="assistant-lab-label">Legenda opcional <small>vazio = usar a legenda fixa do perfil</small><textarea rows={2} maxLength={2200} value={caption} onChange={event=>setCaption(event.target.value)} placeholder="Usar a legenda fixa da conta mLabs"/></label>
            <button className="assistant-lab-button danger-action" disabled={busy||completedRenders.length===0} onClick={()=>void confirmPublish()}><Send size={15}/> Confirmar envio para mLabs ({completedRenders.length})</button>
          </div>}
          {missionEvents.length>0&&<details className="assistant-lab-events"><summary>Histórico desta missão <ChevronDown size={14}/></summary>{missionEvents.slice(-8).reverse().map((event,index)=><div key={index}><i/>{event.message}<time>{timeText(event.created_at)}</time></div>)}</details>}
        </section>}

        {!detail&&<section className="assistant-lab-card assistant-lab-empty"><div><Bot size={25}/></div><h3>Seu plano aparece aqui</h3><p>Monte um plano, confira o perfil, a meta e a agenda. Depois crie a missão para acompanhar cada etapa.</p></section>}
      </div>

      <aside className="assistant-lab-side">
        <section className="assistant-lab-card assistant-lab-missions-card"><div className="assistant-lab-side-heading"><div><span className="assistant-lab-overline">CONTROLE</span><h3>Missões</h3></div><button title="Atualizar" onClick={()=>void load()} disabled={busy}><RefreshCw size={15}/></button></div>
          {!lab.missions.length&&<p className="assistant-lab-no-missions">Ainda não há missões salvas.</p>}
          {lab.missions.map(mission=><button className={`assistant-lab-mission-row ${activeId===mission.id?'active':''}`} key={mission.id} onClick={()=>chooseMission(mission)}><div><strong>{mission.handle}</strong><small>{mission.objective}</small></div><MissionBadge state={mission.state}/><small className="assistant-lab-updated">{timeText(mission.updated_at)}</small></button>)}
        </section>
        <section className="assistant-lab-card assistant-lab-howto"><span className="assistant-lab-overline">SEGURANÇA</span><h3>Você mantém o controle</h3><ul><li>O plano é revisado antes da busca.</li><li>Você aprova cada vídeo antes do download.</li><li>Os renders ficam para revisão.</li><li>A mLabs só recebe após sua confirmação.</li><li>Uma falha não descarta os outros vídeos.</li></ul><p><ShieldCheck size={15}/> Ações externas exigem confirmação explícita.</p></section>
        <button className="assistant-lab-clear-selection" disabled={!activeId||busy||['PUBLISHING','RENDERING','DOWNLOADING','QUEUED_DOWNLOAD','SEARCHING'].includes(detail?.state||'')} onClick={()=>activeId&&void run(()=>request(`/api/assistant-lab/missions/${activeId}/delete`,'POST',{}),'Missão removida.').then(()=>{setDetail(null);setActiveId('');})}><Trash2 size={14}/> Remover missão finalizada</button>
      </aside>
    </div>
  </div>;
}

function MissionBadge({state}:{state:string}){const Icon=STATE_ICON[state]||Clock3;return <span className={`assistant-lab-state state-${state.toLowerCase()}`}><Icon size={13} className={['SEARCHING','DOWNLOADING','RENDERING','PUBLISHING'].includes(state)?'assistant-spin':''}/>{STATE_LABEL[state]||state}</span>;}
