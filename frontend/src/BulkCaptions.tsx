import React,{useCallback,useEffect,useMemo,useState} from 'react';
import {AlertTriangle,Check,CheckCircle2,Clipboard,Download,FileText,History,LoaderCircle,RotateCcw,ScanSearch,Trash2,Undo2} from 'lucide-react';
import './bulk-captions.css';

type Profile={id:string;name:string;handle:string;linked:boolean;caption:string;source:string;caption_present:boolean;days_in_use:number|null;pending_count:number;recent_captions:{id:number;caption:string;changed_at:string}[]};
type Block={id:string;line:number;identifier:string;explicit:boolean;profile_id:string|null;match:string;candidate_profile_ids:string[];caption:string;length:number;empty:boolean;duplicate:boolean;status:string;manual?:boolean};
type PendingBatch={id:string;profile_id:string;handle:string;caption:string;status:string;item_count:number};
type HistoryVersion={id:number;profile_id:string;handle:string;name:string;old_effective:string;new_value:string;changed_at:string;action:string};
type HistoryItem={id:string;mode:string;kind:string;created_at:string;undone:boolean;undo_of:string;summary:{updated_profiles?:number;updated_batches?:number;errors?:number};versions:HistoryVersion[];batch_versions:{id:number;batch_id:string;profile_id:string;handle:string;old_caption:string;new_caption:string}[]};
type State={profiles:Profile[];pending_batches:PendingBatch[]};
type Draft={text:string;created_at:string;label:string};
const DRAFTS_KEY='wallace-caption-bulk-inputs-v1';
const modeLabels:Record<string,string>={default:'Padrão para próximas publicações',default_and_pending:'Padrão e itens pendentes da fila mLabs',selected_pending:'Somente itens pendentes selecionados'};

async function api(path:string,body?:unknown){
 const response=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});
 const result=await response.json();
 if(!response.ok){const error=new Error(result.error||'Não foi possível concluir a operação.') as Error&{status?:number;conflicts?:string[]};error.status=response.status;error.conflicts=result.conflicts;throw error;}
 return result;
}
const captionLabel=(profile:Profile)=>profile.handle||profile.name||profile.id;
const dateTime=(value:string)=>{try{return new Date(value).toLocaleString('pt-BR');}catch{return value;}};
function saveDraft(text:string){
 try{const current=JSON.parse(localStorage.getItem(DRAFTS_KEY)||'[]') as Draft[];const next=[{text,created_at:new Date().toISOString(),label:text.split(/\r?\n/).find(line=>line.trim())?.trim().slice(0,58)||'Lote sem título'},...current.filter(item=>item.text!==text)].slice(0,20);localStorage.setItem(DRAFTS_KEY,JSON.stringify(next));return next;}catch{return [];}
}

export default function BulkCaptions(){
 const [state,setState]=useState<State>({profiles:[],pending_batches:[]});
 const [history,setHistory]=useState<HistoryItem[]>([]);
 const [text,setText]=useState('');
 const [blocks,setBlocks]=useState<Block[]>([]);
 const [orphanLines,setOrphanLines]=useState<{line:number;text:string}[]>([]);
 const [selected,setSelected]=useState<string[]>([]);
 const [selectedBatches,setSelectedBatches]=useState<string[]>([]);
 const [mode,setMode]=useState('default');
 const [drafts,setDrafts]=useState<Draft[]>([]);
 const [loading,setLoading]=useState(true);
 const [working,setWorking]=useState(false);
 const [validating,setValidating]=useState(false);
 const [validated,setValidated]=useState(false);
 const [errors,setErrors]=useState<string[]>([]);
 const [warnings,setWarnings]=useState<string[]>([]);
 const [notice,setNotice]=useState('');
 const [error,setError]=useState('');
 const profileMap=useMemo(()=>new Map(state.profiles.map(profile=>[profile.id,profile])),[state.profiles]);

 const load=useCallback(async()=>{
  setLoading(true);
  try{const [nextState,nextHistory]=await Promise.all([api('mlabs/captions-bulk'),api('mlabs/captions-bulk/history?limit=150')]);setState(nextState);setHistory(nextHistory.history||[]);setError('');}
  catch(reason){setError((reason as Error).message);}
  finally{setLoading(false);}
 },[]);
 useEffect(()=>{void load();try{const saved=JSON.parse(localStorage.getItem(DRAFTS_KEY)||'[]');if(Array.isArray(saved))setDrafts(saved);}catch{}},[load]);

 const identify=async()=>{
  if(!text.trim()){setError('Cole as legendas antes de identificar os perfis.');return;}
  setWorking(true);setError('');setNotice('');setValidated(false);setErrors([]);setWarnings([]);
  try{const result=await api('mlabs/captions-bulk/identify',{text});setBlocks(result.blocks||[]);setOrphanLines(result.orphan_lines||[]);setSelected((result.blocks||[]).filter((block:Block)=>block.status==='matched').map((block:Block)=>block.id));setSelectedBatches([]);setNotice(`${result.counts?.found||0} perfil(is) identificado(s). Confira cada legenda antes de aplicar.`);setDrafts(saveDraft(text));}
  catch(reason){setError((reason as Error).message);}
  finally{setWorking(false);}
 };

 const validate=async()=>{
  const nextErrors:string[]=[];const nextWarnings:string[]=[];
  const rows=blocks.filter(block=>selected.includes(block.id));
  if(!blocks.length)nextErrors.push('Identifique os perfis antes de validar.');
  if(!rows.length)nextErrors.push('Selecione pelo menos uma legenda para atualizar.');
  const byProfile=new Map<string,Block[]>();
  for(const block of rows){
   const profile=block.profile_id?profileMap.get(block.profile_id):undefined;
   if(!block.profile_id||!profile)nextErrors.push(`${block.identifier}: escolha o perfil correspondente.`);
   else if(!profile.linked)nextErrors.push(`${captionLabel(profile)} não está conectado à mLabs no Studio.`);
   if(block.empty||!block.caption.trim())nextErrors.push(`${block.identifier}: a legenda está vazia.`);
   if(block.caption.length>2200)nextErrors.push(`${block.identifier}: ${block.caption.length.toLocaleString('pt-BR')} caracteres; o limite do Instagram é 2.200.`);
   if(block.profile_id){const list=byProfile.get(block.profile_id)||[];list.push(block);byProfile.set(block.profile_id,list);}
   const repeatedLines=block.caption.split(/\r?\n/).map(line=>line.trim()).filter(Boolean).filter((line,index,all)=>all.indexOf(line)!==index);
   if(repeatedLines.length)nextWarnings.push(`${profile?captionLabel(profile):block.identifier}: há linhas repetidas dentro da legenda.`);
   if(profile&&profile.caption===block.caption)nextWarnings.push(`${captionLabel(profile)} já usa exatamente essa legenda; não haverá alteração nesse perfil.`);
   if(profile&&profile.recent_captions.some(version=>version.caption===block.caption))nextWarnings.push(`${captionLabel(profile)} já usou essa legenda em uma atualização anterior.`);
  }
  for(const [profileId,items] of byProfile){if(items.length>1)nextErrors.push(`${captionLabel(profileMap.get(profileId)!)} tem mais de uma legenda selecionada. Escolha apenas uma versão.`);}
  if(mode==='selected_pending'){
   if(!selectedBatches.length)nextErrors.push('Selecione pelo menos um item que ainda esteja pendente na fila mLabs.');
   const owners=new Set(state.pending_batches.filter(batch=>selectedBatches.includes(batch.id)).map(batch=>batch.profile_id));
   for(const profileId of owners)if(!byProfile.has(profileId))nextErrors.push(`Selecione a legenda identificada de ${captionLabel(profileMap.get(profileId)!)} para aplicar nos itens marcados.`);
  }
  const activeCaptions=rows.filter(row=>row.profile_id).map(row=>row.caption);
  for(const caption of new Set(activeCaptions.filter(Boolean))){if(activeCaptions.filter(value=>value===caption).length>1)nextWarnings.push('A mesma legenda foi selecionada para mais de um perfil. Confira se isso é intencional.');}
  if(!nextErrors.length&&rows.length){
   setValidating(true);
   try{
    const result=await api('mlabs/captions-bulk/validate',{profiles:rows.filter(row=>row.profile_id).map(row=>({profile_id:row.profile_id,caption:row.caption}))});
    for(const checked of result.results||[]){
     const profile=profileMap.get(checked.profile_id);const prefix=profile?captionLabel(profile)+': ':'';
     nextErrors.push(...(checked.errors||[]).map((item:string)=>prefix+item));
     nextWarnings.push(...(checked.warnings||[]).map((item:string)=>prefix+item));
    }
   }catch(reason){nextErrors.push(`Não foi possível validar os dados salvos: ${(reason as Error).message}`);}
   finally{setValidating(false);}
  }
  setErrors([...new Set(nextErrors)]);setWarnings([...new Set(nextWarnings)]);setValidated(true);setError('');
  return nextErrors.length===0;
 };

 const apply=async()=>{
  if(!(await validate()))return;
  const selectedRows=blocks.filter(block=>selected.includes(block.id));
  let updates=selectedRows.filter(block=>block.profile_id);
  if(mode==='selected_pending'){
   const owners=new Set(state.pending_batches.filter(batch=>selectedBatches.includes(batch.id)).map(batch=>batch.profile_id));
   updates=updates.filter(block=>owners.has(block.profile_id||''));
  }
  const description=modeLabels[mode];
  if(!window.confirm(`Aplicar ${updates.length} legenda(s) em “${description}”?\n\nAs legendas padrão e os itens internos pendentes serão gravados no Wallace Studio. Publicações já aceitas ou agendadas na mLabs não serão alteradas.`))return;
  setWorking(true);setError('');setNotice('');
  try{
   const result=await api('mlabs/captions-bulk/apply',{mode,profiles:updates.map(block=>({profile_id:block.profile_id,caption:block.caption})),batch_ids:mode==='selected_pending'?selectedBatches:[]});
   const text=result.errors?`${result.updated_profiles} padrão(ões) e ${result.updated_batches} item(ns) alterados; ${result.errors} perfil(is) falharam.`:`${result.updated_profiles} legenda(s) padrão e ${result.updated_batches} item(ns) pendente(s) atualizados.`;
   setNotice(result.operation_id?text:'Nenhuma diferença encontrada; os perfis já tinham essas legendas.');
   if(!result.errors&&result.operation_id){setBlocks([]);setSelected([]);setSelectedBatches([]);setValidated(false);}
   if(result.profile_errors?.length)setError(result.profile_errors.map((item:{profile_id:string;handle:string;error:string})=>`${item.handle||item.profile_id}: ${item.error}`).join(' '));
   await load();
  }catch(reason){const failure=reason as Error&{conflicts?:string[]};setError([failure.message,...(failure.conflicts||[])].join(' '));}
  finally{setWorking(false);}
 };

 const undo=async(operation:HistoryItem)=>{
  if(!window.confirm(`Desfazer a atualização de ${dateTime(operation.created_at)}? Se algum perfil ou item da fila mudou depois dela, o Studio vai preservar a versão mais recente.`))return;
  setWorking(true);setError('');setNotice('');
  try{const result=await api('mlabs/captions-bulk/undo',{id:operation.id});setNotice(`Alteração desfeita: ${result.updated_profiles} padrão(ões) e ${result.updated_batches} item(ns) restaurados.`);await load();}
  catch(reason){const failure=reason as Error&{conflicts?:string[]};setError([failure.message,...(failure.conflicts||[])].join(' '));}
  finally{setWorking(false);}
 };

 const restoreVersion=async(version:HistoryVersion)=>{
  if(!window.confirm(`Restaurar a legenda anterior de ${version.handle||version.name||'este perfil'}? Essa ação cria uma nova versão no histórico.`))return;
  setWorking(true);setError('');setNotice('');
  try{await api('mlabs/captions-bulk/restore',{version_id:version.id});setNotice(`Legenda anterior de ${version.handle||version.name} restaurada.`);await load();}
  catch(reason){setError((reason as Error).message);}
  finally{setWorking(false);}
 };

 const clear=()=>{setText('');setBlocks([]);setOrphanLines([]);setSelected([]);setSelectedBatches([]);setErrors([]);setWarnings([]);setValidated(false);setNotice('');setError('');};
 const exportCurrent=async()=>{
  const output=state.profiles.map(profile=>`${profile.handle||`PERFIL: ${profile.name}`}\n${profile.caption}`).join('\n\n');
  const blob=new Blob([output],{type:'text/plain;charset=utf-8'});const url=URL.createObjectURL(blob);const anchor=document.createElement('a');anchor.href=url;anchor.download=`wallace-legendas-${new Date().toISOString().slice(0,10)}.txt`;anchor.click();URL.revokeObjectURL(url);
  try{await navigator.clipboard.writeText(output);setNotice('Arquivo exportado e texto copiado.');}catch{setNotice('Arquivo com as legendas atuais exportado.');}
 };
 const loadDraft=(value:string)=>{const draft=drafts[Number(value)];if(draft){setText(draft.text);setBlocks([]);setOrphanLines([]);setSelected([]);setValidated(false);setNotice('Lote anterior carregado. Identifique os perfis novamente para conferir os dados atuais.');}};
 const matchedProfiles=new Set(blocks.filter(block=>block.profile_id).map(block=>block.profile_id));
 const selectedProfiles=blocks.filter(block=>selected.includes(block.id)&&block.profile_id).length;
 const latestUndoable=history.find(item=>item.kind==='apply'&&!item.undone);

 return <div className="bulk-captions">
  <section className="white-panel bulk-intro">
   <div className="bulk-title-row"><div className="bulk-title-icon"><FileText size={21}/></div><div><span className="eyebrow">EDIÇÃO DE LEGENDAS POR PERFIL</span><h2>Legendas em Lote</h2><p>Cole várias legendas, confira a associação e atualize os perfis em uma confirmação.</p></div></div>
   <div className="bulk-intro-actions"><button className="button secondary" disabled={working||loading||!state.profiles.length} onClick={()=>void exportCurrent()}><Download size={16}/>Exportar legendas atuais</button><button className="button secondary" disabled={working||!latestUndoable} onClick={()=>latestUndoable&&void undo(latestUndoable)}><Undo2 size={16}/>Restaurar alterações</button></div>
  </section>
  {error&&<div className="bulk-message is-error" role="alert"><AlertTriangle size={17}/><span>{error}</span></div>}
  {notice&&<div className="bulk-message is-success" role="status"><CheckCircle2 size={17}/><span>{notice}</span></div>}

  <section className="white-panel bulk-import">
   <div className="bulk-section-heading"><div><h3>1. Cole as legendas</h3><p>Use uma linha com o @ exato ou nome cadastrado para iniciar cada bloco. Menções dentro do texto são preservadas.</p></div><span>{state.profiles.length} perfil(is) cadastrado(s)</span></div>
   {!!drafts.length&&<label className="bulk-reuse">Reutilizar lote anterior <select defaultValue="" onChange={event=>loadDraft(event.target.value)}><option value="">Escolha um lote salvo neste navegador</option>{drafts.map((draft,index)=><option key={draft.created_at+index} value={index}>{new Date(draft.created_at).toLocaleString('pt-BR')} · {draft.label}</option>)}</select></label>}
   <textarea className="bulk-source" value={text} onChange={event=>{setText(event.target.value);setValidated(false);}} placeholder={'@carminhavilareels\nAs melhores cenas da Carminha estão aqui!\nSiga @carminhavilareels para acompanhar tudo.\n#Carminha #Novelas\n\n@bibiperigosacenas\nA Bibi chegou causando!\n#BibiPerigosa #Novelas'} spellCheck={false}/>
   <div className="bulk-toolbar"><div className="bulk-actions"><button className="button primary" disabled={working||validating||loading||!text.trim()} onClick={()=>void identify()}><ScanSearch size={16}/>{working?'Identificando…':'Identificar perfis'}</button><button className="button secondary" disabled={working||validating||!blocks.length} onClick={()=>void validate()}>{validating?<LoaderCircle className="spin" size={16}/>:<Check size={16}/>}Validar legendas</button><button className="button secondary" disabled={working||(!text&&!blocks.length)} onClick={clear}><Trash2 size={16}/>Limpar</button></div><span>{text.length.toLocaleString('pt-BR')} caracteres no lote</span></div>
   {(blocks.length>0||orphanLines.length>0)&&<div className="bulk-counts"><div><strong>{matchedProfiles.size}</strong><span>perfis encontrados</span></div><div><strong>{blocks.filter(block=>block.match==='not_found').length+orphanLines.length}</strong><span>não encontrados / sem bloco</span></div><div><strong>{blocks.filter(block=>block.duplicate||block.match==='ambiguous').length}</strong><span>conflitos</span></div><div><strong>{selectedProfiles}</strong><span>legendas selecionadas</span></div></div>}
   {!!orphanLines.length&&<div className="bulk-orphans"><strong>{orphanLines.length} linha(s) antes do primeiro perfil ou sem identificador exato</strong><small>Elas não foram atribuídas. Coloque PERFIL: ou CONTA: antes de uma identificação desconhecida para revisá-la.</small><pre>{orphanLines.slice(0,8).map(item=>`Linha ${item.line}: ${item.text}`).join('\n')}{orphanLines.length>8?'\n…':''}</pre></div>}
   {!!blocks.length&&<>
    <div className="bulk-section-heading bulk-review-heading"><div><h3>2. Confira cada perfil</h3><p>A correspondência exata de @ tem prioridade. Nomes incertos e duplicidades exigem escolha manual.</p></div><button className="text-button" onClick={()=>{const safe=blocks.filter(block=>block.status==='matched').map(block=>block.id);setSelected(safe);setValidated(false);}}>Selecionar correspondências únicas</button></div>
    <div className="bulk-block-list">{blocks.map((block,index)=>{
     const profile=block.profile_id?profileMap.get(block.profile_id):undefined;
     const status=block.duplicate?'Duplicado · escolha uma versão':block.match==='ambiguous'?'Nome ambíguo · confirme':block.match==='not_found'?'Perfil não encontrado':block.match==='manual'?'Associação manual confirmada':block.empty?'Legenda vazia':profile?.linked?'Correspondência exata':'Perfil sem conexão mLabs';
     const canSelect=!!block.profile_id&&!!profile?.linked&&!block.empty&&block.caption.length<=2200;
     return <article className={'bulk-caption-row '+(selected.includes(block.id)?'is-selected':'')} key={block.id}>
      <div className="bulk-row-head"><label className="bulk-row-check"><input type="checkbox" checked={selected.includes(block.id)} disabled={!canSelect} onChange={event=>{setSelected(old=>event.target.checked?[...old,block.id]:old.filter(id=>id!==block.id));setValidated(false);}}/><span className="bulk-row-number">{index+1}</span></label><div className="bulk-row-profile"><strong>{profile?captionLabel(profile):block.identifier||'Texto sem identificação'}</strong><small>Linha {block.line} · {status}</small></div><label className="bulk-map-label">Perfil cadastrado<select value={block.profile_id||''} onChange={event=>{const profileId=event.target.value||null;setBlocks(old=>old.map(row=>row.id===block.id?{...row,profile_id:profileId,manual:true,match:profileId?'manual':'not_found',duplicate:false}:row));setSelected(current=>current.filter(id=>id!==block.id));setValidated(false);}}><option value="">Ignorar / não encontrado</option>{state.profiles.map(item=><option key={item.id} value={item.id}>{captionLabel(item)}{!item.linked?' · conectar à mLabs':''}</option>)}</select></label></div>
      <div className="bulk-caption-compare"><div><span>LEGENDA ATUAL {profile&&<small>{profile.days_in_use===null?'tempo em uso não registrado':`${profile.days_in_use} dia(s) em uso`}</small>}</span><pre>{profile?.caption||'Nenhuma legenda padrão cadastrada'}</pre></div><div className="bulk-arrow" aria-hidden="true">→</div><label><span>NOVA LEGENDA <small>{block.caption.length.toLocaleString('pt-BR')}/2.200</small></span><textarea value={block.caption} maxLength={10000} onChange={event=>{setBlocks(old=>old.map(row=>row.id===block.id?{...row,caption:event.target.value,length:event.target.value.length,empty:!event.target.value.trim()}:row));setValidated(false);}} placeholder="Digite ou revise a legenda"/></label></div>
      {block.candidate_profile_ids.length>0&&<small className="bulk-candidates">Sugestões próximas: {block.candidate_profile_ids.map(id=>captionLabel(profileMap.get(id)!)).join(', ')}. Confirme a conta manualmente.</small>}
     </article>;
    })}</div>
    <div className="bulk-apply-options">
     <div className="bulk-section-heading"><div><h3>3. Onde aplicar</h3><p>A legenda é a descrição da publicação no Instagram; ela não altera texto visual, capa ou MP4.</p></div></div>
     {(['default','default_and_pending','selected_pending'] as const).map(value=><label className={'bulk-mode '+(mode===value?'is-active':'')} key={value}><input type="radio" name="bulk-caption-mode" checked={mode===value} onChange={()=>{setMode(value);setValidated(false);}}/><span><strong>{modeLabels[value]}</strong><small>{value==='default'?'Usa a legenda nova nas próximas publicações desse perfil.':value==='default_and_pending'?'Também troca a legenda dos itens seguros que ainda estão na fila interna.':'Altera só os itens marcados abaixo; o padrão do perfil permanece igual.'}</small></span></label>)}
     {mode==='selected_pending'&&<div className="bulk-pending-list">{state.pending_batches.length?state.pending_batches.map(batch=><label key={batch.id}><input type="checkbox" checked={selectedBatches.includes(batch.id)} onChange={event=>{setSelectedBatches(old=>event.target.checked?[...old,batch.id]:old.filter(id=>id!==batch.id));setValidated(false);}}/><span><strong>{batch.handle||captionLabel(profileMap.get(batch.profile_id)!)}</strong><small>{batch.item_count} vídeo(s) · {batch.status} · legenda atual: {batch.caption||'vazia'}</small></span></label>):<p>Não há itens ainda pendentes e seguros na fila mLabs.</p>}</div>}
     <div className="bulk-safety-note"><CheckCircle2 size={16}/><span>O Studio atualiza apenas configurações locais e itens que ainda não iniciaram o envio. Publicações já enviadas ou agendadas na mLabs ficam intactas. O texto padrão é consultado quando o próximo lote vai para a fila mLabs.</span></div>
     <div className="bulk-apply-footer"><span>{selectedProfiles} legenda(s) selecionada(s){mode==='selected_pending'?` · ${selectedBatches.length} item(ns) pendente(s)`:''}</span><button className="button primary" disabled={working||validating||!validated||errors.length>0||!selectedProfiles||(mode==='selected_pending'&&!selectedBatches.length)} onClick={()=>void apply()}>{working||validating?<LoaderCircle className="spin" size={17}/>:<CheckCircle2 size={17}/>}Aplicar alterações</button></div>
     {validated&&!!errors.length&&<div className="bulk-validation-errors"><strong>Corrija antes de aplicar:</strong>{errors.map((item,index)=><span key={index}>{item}</span>)}</div>}
     {validated&&!!warnings.length&&<div className="bulk-validation-warnings"><strong>Confira estes avisos:</strong>{warnings.map((item,index)=><span key={index}>{item}</span>)}</div>}
    </div>
   </>}
   {loading&&<div className="bulk-loading"><LoaderCircle className="spin" size={17}/>Carregando perfis, legendas e fila pendente…</div>}
   {!loading&&!state.profiles.length&&<p className="bulk-empty">Nenhum perfil ativo cadastrado no Editor.</p>}
  </section>

  <section className="white-panel bulk-history">
   <div className="bulk-section-heading"><div><h3><History size={17}/> Histórico de atualizações</h3><p>Versões anteriores podem ser restauradas por perfil. Desfazer só funciona se os dados não mudaram depois.</p></div><span>{history.length} registro(s)</span></div>
   {!history.length?<div className="bulk-empty">As alterações aplicadas neste recurso aparecerão aqui.</div>:<div className="bulk-history-list">{history.map(item=><article className="bulk-history-item" key={item.id}><div className="bulk-history-head"><div><strong>{item.kind==='undo'?'Alteração desfeita':item.kind==='restore'?'Versão restaurada':'Atualização em lote'}</strong><small>{dateTime(item.created_at)} · {modeLabels[item.mode]||item.mode}</small></div><div className="bulk-history-counts"><span>{item.summary?.updated_profiles||0} padrão(ões)</span><span>{item.summary?.updated_batches||0} item(ns) da fila</span>{item.undone&&<b>Desfeito</b>}</div>{item.kind==='apply'&&!item.undone&&<button className="button secondary" disabled={working} onClick={()=>void undo(item)}><Undo2 size={15}/>Desfazer</button>}</div>
    {!!(item.versions.length||item.batch_versions.length)&&<div className="bulk-history-versions">{item.versions.map(version=><div key={'profile-'+version.id} className="bulk-history-version"><div><strong>{version.handle||version.name}</strong><small>{version.action==='undo'?'Versão anterior restaurada':`${version.old_effective||'Sem legenda'} → ${version.new_value}`}</small></div>{version.action!=='undo'&&<button className="text-button" disabled={working} onClick={()=>void restoreVersion(version)}><RotateCcw size={14}/>Restaurar anterior</button>}</div>)}{item.batch_versions.map(batch=><div key={'batch-'+batch.id} className="bulk-history-version"><div><strong>{batch.handle||batch.profile_id} · item {batch.batch_id.slice(0,8)}</strong><small>{batch.old_caption||'Sem legenda'} → {batch.new_caption}</small></div></div>)}</div>}</article>)}</div>}
  </section>
 </div>;
}
