import {useEffect,useMemo,useRef,useState} from 'react';
import {ArrowLeft,ArrowRight,Check,Clock3,History,LoaderCircle,RotateCcw,Save,Search,SlidersHorizontal,Users} from 'lucide-react';
import type {ViralHeaderSettings} from './viral-header-settings';
import './headlines-bulk.css';

type Profile={
 id:string;name:string;handle:string;archived?:boolean;identity_mode?:'template'|'raw_clippers';
 reel_style?:'standard'|'viral'|'viral_header'|'original';theme?:string;headlines?:string[];
 phrase_enabled?:boolean;verified?:boolean;watermark?:boolean;headline_length_limit?:number|null;
 viral_header_settings?:ViralHeaderSettings;[key:string]:unknown;
};
type Plan={id:string;handle:string;name:string;original_headline:string;headline:string;profile_before:Profile;profile_after:Profile;changed_fields:string[]};
type HistoryEntry={id:number;created:number;operation_id:string;profile_ids:string[];profile_count:number;changed_fields:Record<string,string[]>;undone:boolean};
const headers={'Content-Type':'application/json','X-Wallace-App':'1'};
async function api(path:string,body?:unknown){
 const response=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:headers,body:body===undefined?undefined:JSON.stringify(body)});
 const data=await response.json();if(!response.ok)throw Error(data.error||'Não foi possível concluir.');return data;
}
const defaultVisual=()=>({font_family:'arial' as const,headline_size:55,headline_color:'#ffffff',headline_x:0,headline_y:434,name_size:60,logo_diameter:190,header_height:602,background_mode:'solid' as const,background_opacity:92,theme:'white' as const,background_start:'#d8b2bd',background_end:'#f5e8e9'});
function formatDate(value:number){return new Date(value*1000).toLocaleString('pt-BR');}

export default function HeadlinesBulk({profiles,onBack,onApplied}:{profiles:Profile[];onBack:()=>void;onApplied:()=>Promise<void>|void}){
 const activeProfiles=useMemo(()=>profiles.filter(profile=>profile.id).sort((a,b)=>(a.handle||'').localeCompare(b.handle||'')),[profiles]);
 const [selected,setSelected]=useState<string[]>([]);
 const [query,setQuery]=useState('');
 const [page,setPage]=useState(0);
 const [informal,setInformal]=useState(false);
 const [lengths,setLengths]=useState<Record<string,string>>({});
 const [customLengths,setCustomLengths]=useState<Record<string,string>>({});
 const [applyModel,setApplyModel]=useState(false);
 const [model,setModel]=useState<Profile['reel_style']>('viral_header');
 const [applyVisual,setApplyVisual]=useState(false);
 const [visual,setVisual]=useState(defaultVisual);
 const [plans,setPlans]=useState<Plan[]>([]);
 const [previews,setPreviews]=useState<Record<string,{before:string;after:string;error?:string}>>({});
 const [history,setHistory]=useState<HistoryEntry[]>([]);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [notice,setNotice]=useState('');
 const abortRef=useRef<AbortController|null>(null);
 const previewUrlsRef=useRef<string[]>([]);
 const visible=useMemo(()=>activeProfiles.filter(profile=>(profile.handle+' '+profile.name).toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())),[activeProfiles,query]);
 const pageCount=Math.max(1,Math.ceil(visible.length/9));
 const pageProfiles=visible.slice(page*9,page*9+9);
 const visualPatch=useMemo(()=>{
  const patch:Record<string,unknown>={};
  if(applyModel)patch.reel_style=model;
  if(applyVisual){
   patch.theme=visual.theme;patch.background_start=visual.background_start;patch.background_end=visual.background_end;
   const {theme,background_start,background_end,...headerSettings}=visual;
   patch.viral_header_settings=headerSettings;
  }
  return patch;
 },[applyModel,model,applyVisual,visual]);
 const lengthLimits=useMemo(()=>{
  const result:Record<string,number>={};
  for(const profile of activeProfiles){
   const id=profile.id,value=lengths[id]??(profile.headline_length_limit?String(profile.headline_length_limit):'none');
   if(!selected.includes(id))continue;
   if(value==='custom'){const parsed=Number(customLengths[id]);if(Number.isInteger(parsed)&&parsed>=1&&parsed<=280)result[id]=parsed;}
   else if(value!=='none')result[id]=Number(value);
  }
  return result;
 },[selected,activeProfiles,lengths,customLengths]);
 const selectedPageIds=pageProfiles.filter(profile=>selected.includes(profile.id)).map(profile=>profile.id);
 const requestBase={profile_ids:selectedPageIds,transform_informal:informal,length_limits:lengthLimits,visual_patch:visualPatch};

 useEffect(()=>{void loadHistory();return()=>{abortRef.current?.abort();previewUrlsRef.current.forEach(url=>URL.revokeObjectURL(url));previewUrlsRef.current=[];};},[]);
 useEffect(()=>{setPage(current=>Math.min(current,pageCount-1));},[pageCount]);
 useEffect(()=>{
  abortRef.current?.abort();
  if(!selectedPageIds.length){setPlans([]);setPreviews({});return;}
  const controller=new AbortController();abortRef.current=controller;
  let live=true;
  const timer=window.setTimeout(async()=>{
   try{
    const data=await api('editor/headlines-bulk/preview',requestBase);
    if(!live)return;
    const nextPlans=data.plans as Plan[];
    setPlans(nextPlans);
    const nextUrls:Record<string,{before:string;after:string;error?:string}>={};
    let cursor=0;
    const worker=async()=>{
     while(cursor<nextPlans.length&&!controller.signal.aborted){
      const plan=nextPlans[cursor++];
      try{
       const before=await imageFor(plan.profile_before,plan.original_headline,controller.signal);
       const after=await imageFor(plan.profile_after,plan.headline,controller.signal);
       if(live)nextUrls[plan.id]={before,after};
      }catch(reason){if(live&&(reason as Error).name!=='AbortError')nextUrls[plan.id]={before:'',after:'',error:(reason as Error).message};}
     }
    };
    await Promise.all([worker(),worker()]);
    if(live)setPreviews(nextUrls);
   }catch(reason){if(live&&(reason as Error).name!=='AbortError')setError((reason as Error).message);}
  },250);
  return()=>{live=false;window.clearTimeout(timer);controller.abort();previewUrlsRef.current.forEach(url=>URL.revokeObjectURL(url));previewUrlsRef.current=[];};
 },[selectedPageIds.join(','),informal,lengthLimits,visualPatch]);

 async function imageFor(profile:Profile,headline:string,signal:AbortSignal){
  const response=await fetch('/api/editor/identity-preview',{signal,method:'POST',headers,body:JSON.stringify({...profile,headlines:headline?[headline]:[]})});
  if(!response.ok){const data=await response.json();throw Error(data.error||'Não foi possível gerar a prévia.');}
  const url=URL.createObjectURL(await response.blob());previewUrlsRef.current.push(url);return url;
 }
 async function loadHistory(){try{const result=await api('editor/headlines-bulk/history');setHistory(result.history||[]);}catch(reason){setError((reason as Error).message);}}
 function toggle(id:string){setSelected(current=>current.includes(id)?current.filter(value=>value!==id):[...current,id]);setNotice('');}
 function selectVisible(){setSelected(current=>[...new Set([...current,...visible.map(profile=>profile.id)])].slice(0,500));}
 function selectNone(){setSelected([]);}
 function updateVisual<K extends keyof ReturnType<typeof defaultVisual>>(key:K,value:ReturnType<typeof defaultVisual>[K]){setVisual(current=>({...current,[key]:value}));}
 async function apply(){
  if(!selected.length){setError('Selecione pelo menos um perfil.');return;}
  if(!informal&&!Object.keys(lengthLimits).length&&!Object.keys(visualPatch).length){setError('Escolha ao menos uma transformação ou ajuste visual.');return;}
  if(selected.some(id=>(lengths[id]||'none')==='custom'&&!(Number(customLengths[id])>=1&&Number(customLengths[id])<=280))){setError('Informe um limite personalizado entre 1 e 280.');return;}
  setBusy(true);setError('');setNotice('');
  try{
   const result=await api('editor/headlines-bulk/apply',{profile_ids:selected,transform_informal:informal,length_limits:lengthLimits,visual_patch:visualPatch});
   setNotice('Alterações salvas em '+result.updated+' perfil(is). O original ficou no histórico e pode ser restaurado.');
   setSelected([]);setPlans([]);setPreviews({});
   await Promise.all([loadHistory(),onApplied()]);
  }catch(reason){setError((reason as Error).message);}
  finally{setBusy(false);}
 }
 async function undo(entry:HistoryEntry){
  if(!window.confirm('Desfazer a operação em '+entry.profile_count+' perfis? A reversão altera somente os campos modificados nessa versão.'))return;
  setBusy(true);setError('');setNotice('');
  try{const result=await api('editor/headlines-bulk/undo',{id:entry.id});setNotice('Versão desfeita em '+result.restored+' perfil(is).');await Promise.all([loadHistory(),onApplied()]);}
  catch(reason){setError((reason as Error).message);}
  finally{setBusy(false);}
 }
 const selectedCount=selected.length;
 return <main className="headline-bulk">
  <header className="headline-bulk-heading">
   <div><span className="headline-bulk-eyebrow">WALLACE STUDIO · EDITOR</span><h2>Central de Headlines em Massa</h2><p>Edite perfis em conjunto. A headline atual e a identidade original ficam salvas em cada versão.</p></div>
   <button className="button secondary" type="button" onClick={onBack}><ArrowLeft size={16}/>Voltar às contas</button>
  </header>
  {error&&<div className="notice" role="alert">{error}</div>}{notice&&<div className="headline-bulk-success" role="status">{notice}</div>}
  <section className="headline-bulk-card">
   <div className="headline-bulk-card-heading"><div><h3><Users size={17}/> Perfis de destino</h3><p>{selectedCount} selecionado(s) · limite de 500 perfis por operação</p></div><div className="headline-bulk-actions"><button className="button secondary" type="button" onClick={selectVisible}>Selecionar encontrados</button><button className="button secondary" type="button" onClick={selectNone}>Limpar seleção</button></div></div>
   <label className="headline-bulk-search"><Search size={16}/><input value={query} onChange={event=>{setQuery(event.target.value);setPage(0);}} placeholder="Buscar perfil ou @"/></label>
   <div className="headline-bulk-profile-list">{visible.slice(0,500).map(profile=><label className={'headline-bulk-profile '+(selected.includes(profile.id)?'selected':'')} key={profile.id}>
    <input type="checkbox" checked={selected.includes(profile.id)} disabled={busy||(!selected.includes(profile.id)&&selected.length>=500)} onChange={()=>toggle(profile.id)}/>
    <span className="headline-bulk-avatar">{(profile.name||profile.handle||'@').replace(/^@/,'').slice(0,1).toUpperCase()}</span>
    <span className="headline-bulk-profile-copy"><strong>{profile.name||profile.handle}</strong><small>{profile.handle}{profile.archived?' · arquivada':''}</small></span>
    <span className="headline-bulk-current">{profile.headlines?.[0]||'Sem headline cadastrada'}</span>
    <span className="headline-bulk-length"><select aria-label={'Comprimento da headline de '+profile.handle} value={lengths[profile.id]??(profile.headline_length_limit?String(profile.headline_length_limit):'none')} disabled={busy} onChange={event=>setLengths(current=>({...current,[profile.id]:event.target.value}))}><option value="none">Manter tamanho</option><option value="60">60 caracteres</option><option value="80">80 caracteres</option><option value="100">100 caracteres</option><option value="120">120 caracteres</option><option value="custom">Personalizado</option></select>{lengths[profile.id]==='custom'&&<input aria-label={'Limite personalizado de '+profile.handle} type="number" min="1" max="280" value={customLengths[profile.id]||''} placeholder="1–280" onChange={event=>setCustomLengths(current=>({...current,[profile.id]:event.target.value}))}/>}</span>
   </label>)}</div>
   {!visible.length&&<p className="headline-bulk-empty">Nenhum perfil corresponde à busca.</p>}
  </section>
  <section className="headline-bulk-card headline-bulk-options">
   <div className="headline-bulk-card-heading"><div><h3><SlidersHorizontal size={17}/> Alterações em massa</h3><p>Somente as opções marcadas serão aplicadas aos perfis selecionados.</p></div></div>
   <label className="headline-bulk-toggle"><input type="checkbox" checked={informal} disabled={busy} onChange={event=>setInformal(event.target.checked)}/><span><strong>Escrita informal com erros propositais</strong><small>Transformação determinística e local; sem IA. A versão original fica no histórico.</small></span></label>
   <label className="headline-bulk-toggle"><input type="checkbox" checked={applyModel} disabled={busy} onChange={event=>setApplyModel(event.target.checked)}/><span><strong>Aplicar modelo visual</strong><small>Muda o preset do Reel sem trocar nome, logo, personagem ou perfil.</small></span></label>
   {applyModel&&<label className="headline-bulk-field">Modelo<select value={model} onChange={event=>setModel(event.target.value as Profile['reel_style'])}><option value="standard">Headline padrão</option><option value="viral">Perfil Viral</option><option value="viral_header">Cabeçalho Viral</option><option value="original">Original · sem sobreposição</option></select></label>}
   <label className="headline-bulk-toggle"><input type="checkbox" checked={applyVisual} disabled={busy} onChange={event=>setApplyVisual(event.target.checked)}/><span><strong>Aplicar tipografia, tamanho, cores e posição</strong><small>Configurações de identidade do perfil permanecem intactas; somente os campos abaixo mudam.</small></span></label>
   {applyVisual&&<div className="headline-bulk-visual-grid">
    <label>Tema do template<select value={visual.theme} onChange={event=>updateVisual('theme',event.target.value as typeof visual.theme)}><option value="white">Claro</option><option value="black">Escuro</option></select></label>
    <label>Cor principal do fundo<input type="color" value={visual.background_start} onChange={event=>updateVisual('background_start',event.target.value)}/></label>
    <label>Cor secundária do fundo<input type="color" value={visual.background_end} onChange={event=>updateVisual('background_end',event.target.value)}/></label>
    <label>Fonte da headline<select value={visual.font_family} onChange={event=>updateVisual('font_family',event.target.value as typeof visual.font_family)}><option value="arial">Arial Bold</option><option value="inter">Inter Bold</option><option value="montserrat">Montserrat Bold</option></select></label>
    <label>Tamanho da headline<input type="number" min="20" max="110" value={visual.headline_size} onChange={event=>updateVisual('headline_size',Number(event.target.value))}/></label>
    <label>Cor da headline<input type="color" value={visual.headline_color} onChange={event=>updateVisual('headline_color',event.target.value)}/></label>
    <label>Posição horizontal<input type="number" min="-500" max="500" value={visual.headline_x} onChange={event=>updateVisual('headline_x',Number(event.target.value))}/></label>
    <label>Posição vertical<input type="number" min="0" max="580" value={visual.headline_y} onChange={event=>updateVisual('headline_y',Number(event.target.value))}/></label>
    <label>Tamanho do nome<input type="number" min="16" max="120" value={visual.name_size} onChange={event=>updateVisual('name_size',Number(event.target.value))}/></label>
    <label>Diâmetro da logo<input type="number" min="40" max="400" value={visual.logo_diameter} onChange={event=>updateVisual('logo_diameter',Number(event.target.value))}/></label>
    <label>Altura do cabeçalho<input type="number" min="300" max="1200" value={visual.header_height} onChange={event=>updateVisual('header_height',Number(event.target.value))}/></label>
    <label>Fundo do cabeçalho<select value={visual.background_mode} onChange={event=>updateVisual('background_mode',event.target.value as typeof visual.background_mode)}><option value="solid">Preto sólido</option><option value="video_dark">Vídeo escurecido</option></select></label>
    <label>Escurecimento do fundo<input type="number" min="0" max="100" value={visual.background_opacity} onChange={event=>updateVisual('background_opacity',Number(event.target.value))}/></label>
   </div>}
   <div className="headline-bulk-submit"><p>{selectedCount?'A prévia mostra '+Math.min(selectedPageIds.length,9)+' perfil(is) desta página. Nenhuma mudança é salva até você aplicar.':'Selecione os perfis e confira as prévias antes de salvar.'}</p><button className="button primary" type="button" disabled={busy||!selectedCount} onClick={()=>void apply()}>{busy?<LoaderCircle size={16} className="spin"/>:<Save size={16}/>}Aplicar e salvar em {selectedCount} perfil(is)</button></div>
  </section>
  <section className="headline-bulk-card">
   <div className="headline-bulk-card-heading"><div><h3>Prévia antes/depois por perfil</h3><p>Até 9 perfis por página. A identidade usa a mesma composição gráfica do Editor.</p></div><div className="headline-bulk-pages"><button className="button secondary" type="button" disabled={page===0} onClick={()=>setPage(value=>Math.max(0,value-1))}><ArrowLeft size={15}/></button><span>{page+1} / {pageCount}</span><button className="button secondary" type="button" disabled={page>=pageCount-1} onClick={()=>setPage(value=>Math.min(pageCount-1,value+1))}><ArrowRight size={15}/></button></div></div>
   <div className="headline-bulk-preview-grid">{pageProfiles.filter(profile=>selected.includes(profile.id)).map(profile=>{
    const plan=plans.find(item=>item.id===profile.id),pair=previews[profile.id];
    return <article className="headline-bulk-preview" key={profile.id}>
     <header><span className="headline-bulk-avatar">{(profile.name||profile.handle||'@').replace(/^@/,'').slice(0,1).toUpperCase()}</span><div><strong>{profile.handle}</strong><small>{plan?.changed_fields.join(' · ')||'Sem alterações nesta combinação'}</small></div></header>
     {plan?<><div className="headline-bulk-images"><figure><figcaption>ANTES</figcaption>{pair?.before?<img src={pair.before} alt={'Prévia antes de '+profile.handle}/>:<span className="headline-bulk-image-loading">{pair?.error||<><LoaderCircle size={17} className="spin"/> Preparando</>}</span>}</figure><figure><figcaption>DEPOIS</figcaption>{pair?.after?<img src={pair.after} alt={'Prévia depois de '+profile.handle}/>:<span className="headline-bulk-image-loading">{pair?.error||<><LoaderCircle size={17} className="spin"/> Preparando</>}</span>}</figure></div><div className="headline-bulk-copy-preview"><small>ANTES</small><p>{plan.original_headline||'Sem headline'}</p><small>DEPOIS</small><p>{plan.headline||'Sem headline'}</p></div></>:<div className="headline-bulk-image-loading"><LoaderCircle size={17} className="spin"/>Montando alterações</div>}
    </article>;
   })}{!selectedPageIds.length&&<div className="headline-bulk-empty">Marque perfis para comparar a headline e o template antes de salvar.</div>}</div>
  </section>
  <section className="headline-bulk-card">
   <div className="headline-bulk-card-heading"><div><h3><History size={17}/> Histórico e versões</h3><p>Alterações em massa persistem no banco local; desfazer restaura apenas os campos daquela versão.</p></div></div>
   {!history.length?<p className="headline-bulk-empty">Ainda não há operações em massa.</p>:<div className="headline-bulk-history">{history.map(entry=><article key={entry.id}><div><strong><Clock3 size={14}/> {formatDate(entry.created)}</strong><small>{entry.profile_count} perfil(is) · {Object.values(entry.changed_fields).flat().filter((value,index,array)=>array.indexOf(value)===index).join(', ')||'sem campos'}</small><code>{entry.operation_id}</code></div><span className={entry.undone?'is-undone':'is-saved'}>{entry.undone?'Desfeita':'Salva'}</span><button className="button secondary" type="button" disabled={busy||entry.undone} onClick={()=>void undo(entry)}><RotateCcw size={14}/>Desfazer</button></article>)}</div>}
  </section>
  <p className="headline-bulk-note"><Check size={14}/> O sistema não troca logo, nome, personagem, avatar, @ ou demais dados de identidade ao aplicar headlines em massa. A comparação do MP4 final continua no Preview em Lote.</p>
 </main>;
}
