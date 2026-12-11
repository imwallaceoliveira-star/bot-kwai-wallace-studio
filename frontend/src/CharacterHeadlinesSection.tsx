import {useEffect,useRef,useState} from 'react';
import {ArrowLeft,ArrowRight,Clipboard,FileVideo,LoaderCircle,RefreshCw,Sparkles,Trash2,Zap} from 'lucide-react';
import SceneContext from './SceneContext';
import {createHeadlineDrafts,createUniqueHeadline,type HeadlineDraft as Draft} from './headlineDrafts';

export type HeadlineBatchVideo={id:string;title:string;author:string;url:string;cover:boolean};
export type HeadlineBatchSeed={requestId:number;series:string;scene:string;profileId:string;profileHandle:string;videos:HeadlineBatchVideo[];viralMode:''|'shorten'|'multiply';deliveryMode:'schedule'|'now';facebookDailyLimit:number};
export type HeadlineBatchStart={profileId:string;ids:string[];headlines:{id:string;text:string}[];flowMode:'review'|'schedule'|'now';viralMode:''|'shorten'|'multiply';facebookDailyLimit:number};

type Props={initialSeries?:string;initialScene?:string;batch?:HeadlineBatchSeed|null;onStartBatch?:(input:HeadlineBatchStart)=>Promise<void>;onBackToExplore?:()=>void;starting?:boolean};

export default function CharacterHeadlinesSection({initialSeries='',initialScene='',batch=null,onStartBatch,onBackToExplore,starting=false}:Props){
  const player=useRef<HTMLVideoElement|null>(null);
  const [videoUrl,setVideoUrl]=useState('');
  const [videoName,setVideoName]=useState('');
  const [headline,setHeadline]=useState('');
  const [message,setMessage]=useState('');
  const [maxLength,setMaxLength]=useState(60);
  const [informal,setInformal]=useState(true);
  const [variant,setVariant]=useState(0);
  const [drafts,setDrafts]=useState<Draft[]>(()=>batch?createHeadlineDrafts(batch.videos,batch.series,60,0,true):[]);
  const [flowMode,setFlowMode]=useState<'review'|'schedule'|'now'>('review');
  useEffect(()=>()=>{if(videoUrl)URL.revokeObjectURL(videoUrl)},[videoUrl]);
  useEffect(()=>{
    if(!batch)return;
    setMaxLength(60);setVariant(0);setInformal(true);setFlowMode('review');setMessage('');
    setDrafts(createHeadlineDrafts(batch.videos,batch.series,60,0,true));
  },[batch?.requestId]);
  function regenerateAll(nextVariant=variant+1,nextLength=maxLength,nextInformal=informal){
    if(!batch)return;
    setVariant(nextVariant);setDrafts(createHeadlineDrafts(batch.videos,batch.series,nextLength,nextVariant,nextInformal));
  }
  function setLimit(value:number){const limit=Math.max(20,Math.min(280,Math.floor(value||60)));setMaxLength(limit);regenerateAll(variant,limit,informal);}
  function setStyle(value:boolean){setInformal(value);regenerateAll(variant,maxLength,value);}
  function chooseVideo(file?:File){
    if(!file)return;
    if(!file.type.startsWith('video/')){setMessage('Escolha um arquivo de vídeo.');return;}
    setVideoUrl(URL.createObjectURL(file));setVideoName(file.name);setMessage('');setHeadline('');
  }
  async function copyHeadline(){
    if(!headline)return;
    try{await navigator.clipboard.writeText(headline);setMessage('Headline copiada.');}
    catch{setMessage('Não consegui copiar automaticamente. Selecione o texto e copie.');}
  }
  async function startBatch(){
    if(!batch||!onStartBatch||starting)return;
    if(drafts.length!==batch.videos.length||drafts.some(draft=>!draft.text.trim())){setMessage('Preencha uma headline para cada vídeo antes de iniciar.');return;}
    if(new Set(drafts.map(draft=>draft.text.trim().toLocaleLowerCase('pt-BR'))).size!==drafts.length){setMessage('Há headlines repetidas. Diferencie cada vídeo antes de iniciar.');return;}
    setMessage('');
    try{await onStartBatch({profileId:batch.profileId,ids:batch.videos.map(video=>video.id),headlines:drafts.map(draft=>({id:draft.id,text:draft.text.trim()})),flowMode,viralMode:batch.viralMode,facebookDailyLimit:batch.facebookDailyLimit});}
    catch(error){setMessage(error instanceof Error?error.message:'Não foi possível iniciar o lote.');}
  }
  return <div className="character-headlines-page">
    {batch&&<section className="white-panel" style={{padding:20}}>
      <div style={{display:'flex',justifyContent:'space-between',alignItems:'flex-start',gap:14,flexWrap:'wrap'}}>
        <div><div style={{display:'flex',alignItems:'center',gap:8,color:'#246bc0',fontSize:11,fontWeight:750,letterSpacing:'.08em'}}><Sparkles size={16}/>EXPLORAR · HEADLINES POR VÍDEO</div>
          <h2 style={{margin:'8px 0'}}>Criar {batch.videos.length} headlines individuais</h2>
          <p style={{margin:'0 0 8px',color:'#66778d'}}>Destino: <strong>{batch.profileHandle||'perfil selecionado'}</strong> · {batch.series?`Busca: “${batch.series}” · `:''}cada headline fica vinculada ao seu vídeo.</p>
        </div>
        {onBackToExplore&&<button type="button" className="button secondary" onClick={onBackToExplore}><ArrowLeft size={15}/>Voltar ao Explorar</button>}
      </div>
      <div style={{display:'flex',alignItems:'end',gap:10,flexWrap:'wrap',padding:'12px 0',borderTop:'1px solid #e6ebf2',borderBottom:'1px solid #e6ebf2'}}>
        <label className="field-label" style={{minWidth:150}}>Comprimento<select value={maxLength} onChange={event=>setLimit(Number(event.target.value))}><option value={60}>Até 60 caracteres</option><option value={80}>Até 80 caracteres</option><option value={100}>Até 100 caracteres</option><option value={120}>Até 120 caracteres</option><option value={280}>Personalizado · 280</option></select></label>
        <label style={{display:'flex',alignItems:'center',gap:7,minHeight:39,color:'#56677b',fontSize:13}}><input type="checkbox" checked={informal} onChange={event=>setStyle(event.target.checked)}/>Estilo Wallace · informal</label>
        <button type="button" className="button secondary" onClick={()=>regenerateAll()}><RefreshCw size={14}/>Gerar outras opções</button>
        <small style={{flex:'1 1 300px',color:'#748397'}}>Cada sugestão usa o título do próprio vídeo e a busca do Explorar, com uma abertura diferente. O Studio não interpreta imagem nem áudio; revise cada frase antes de iniciar.</small>
      </div>
      <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(min(100%,420px),1fr))',gap:10,marginTop:13,maxHeight:'56vh',overflowY:'auto',paddingRight:4}}>
        {batch.videos.map((video,index)=>{
          const draft=drafts.find(item=>item.id===video.id);if(!draft)return null;
          return <article key={video.id} style={{display:'grid',gridTemplateColumns:'76px minmax(0,1fr)',gap:11,alignItems:'start',padding:10,border:'1px solid #dfe7f1',borderRadius:12,background:'#fbfdff'}}>
            {video.cover?<img src={'/api/cover/'+encodeURIComponent(video.id)} alt="" loading="lazy" style={{width:76,height:104,objectFit:'cover',borderRadius:8,background:'#18212d'}}/>:<div style={{width:76,height:104,display:'grid',placeItems:'center',borderRadius:8,background:'#edf3fb',color:'#7790ad'}}><FileVideo size={25}/></div>}
            <div style={{minWidth:0}}><small style={{color:'#718198'}}>VÍDEO {index+1} · @{video.author.replace(/^@/,'')||'perfil'}</small>
              <div title={video.title} style={{overflow:'hidden',display:'-webkit-box',WebkitLineClamp:2,WebkitBoxOrient:'vertical',fontSize:12,color:'#53647b',margin:'4px 0 7px'}}>{video.title||'Sem título; usando o tema da busca como referência.'}</div>
              <textarea aria-label={`Headline do vídeo ${index+1}`} value={draft.text} maxLength={maxLength} rows={2} onChange={event=>setDrafts(old=>old.map(item=>item.id===video.id?{...item,text:event.target.value}:item))} style={{width:'100%',resize:'vertical',minHeight:60}}/>
              <div style={{display:'flex',justifyContent:'space-between',alignItems:'center',gap:8,marginTop:4}}><small style={{color:draft.text.length>maxLength?'#b45309':'#718198'}}>{draft.text.length}/{maxLength} caracteres</small>
                <button type="button" className="text-button" onClick={()=>setDrafts(old=>{const used=new Set(old.filter(item=>item.id!==video.id).map(item=>item.text.trim().toLocaleLowerCase('pt-BR')));const text=createUniqueHeadline(video,index,batch.series,maxLength,variant+1,informal,used);return old.map(item=>item.id===video.id?{...item,text}:item)})}><RefreshCw size={12}/>Outra headline</button>
              </div>
            </div>
          </article>;
        })}
      </div>
      <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(210px,1fr))',gap:8,marginTop:14}} role="group" aria-label="Próxima etapa do fluxo">
        <button type="button" className={'button '+(flowMode==='review'?'primary':'secondary')} aria-pressed={flowMode==='review'} onClick={()=>setFlowMode('review')}>Preparar e revisar no Studio</button>
        <button type="button" className={'button '+(flowMode==='schedule'?'primary':'secondary')} aria-pressed={flowMode==='schedule'} onClick={()=>setFlowMode('schedule')}><Zap size={14}/>Agendar automaticamente</button>
        <button type="button" className={'button '+(flowMode==='now'?'primary':'secondary')} aria-pressed={flowMode==='now'} onClick={()=>setFlowMode('now')}><Zap size={14}/>Publicar até 5 agora</button>
      </div>
      <div style={{display:'flex',justifyContent:'space-between',alignItems:'center',gap:12,flexWrap:'wrap',marginTop:12}}>
        <small style={{color:'#718198'}}>{flowMode==='review'?'Ao iniciar, os vídeos serão baixados, editados e renderizados. Você decide o agendamento na revisão.':flowMode==='schedule'?'Ao iniciar, os vídeos serão baixados, editados e renderizados; depois, o Studio agendará conforme as vagas da mLabs.':'Ao iniciar, os vídeos serão baixados, editados e renderizados; depois, o Studio tentará publicar até 5 e agendar o restante conforme as vagas da mLabs.'}</small>
        <button type="button" className="button primary" disabled={starting||drafts.length!==batch.videos.length||drafts.some(draft=>!draft.text.trim())} onClick={()=>void startBatch()}>{starting?<LoaderCircle size={15} className="spin"/>:<ArrowRight size={15}/>} {starting?'Iniciando…':flowMode==='review'?'Usar headlines e preparar lote':'Usar headlines e iniciar fluxo'}</button>
      </div>
      {message&&<p role="status" style={{color:'#b42318',marginBottom:0}}>{message}</p>}
    </section>}

    {!batch&&<>
      <section className="white-panel">
        <h2 style={{marginTop:0}}>Criar headlines para outros personagens</h2>
        <p>Gere alternativas por personagem e cena, sem reescrever a legenda do post. Você pode abrir um vídeo local para capturar um frame ou criar só com a descrição da cena.</p>
        <label className="button secondary" style={{display:'inline-flex',cursor:'pointer',alignItems:'center',gap:8}}>
          <FileVideo size={17}/>{videoName?'Trocar vídeo':'Abrir vídeo do computador'}
          <input type="file" accept="video/*" hidden onChange={event=>chooseVideo(event.currentTarget.files?.[0])}/>
        </label>
        {videoUrl&&<button type="button" className="button secondary" style={{marginLeft:8}} onClick={()=>{setVideoUrl('');setVideoName('');setHeadline('');setMessage('')}}><Trash2 size={15}/>Remover vídeo</button>}
        {videoUrl&&<div style={{maxWidth:460,marginTop:16}}><video ref={player} src={videoUrl} controls preload="metadata" style={{display:'block',width:'100%',maxHeight:430,background:'#10131a',borderRadius:12}}/><small style={{display:'block',marginTop:5,color:'#718096'}}>{videoName} · pause na cena desejada antes de capturar o frame.</small></div>}
      </section>
      {message&&<p role="status" style={{color:'#187a59'}}>{message}</p>}
      <SceneContext key={`${initialSeries}|${initialScene}`} player={player} initialSeries={initialSeries} initialScene={initialScene} apply={setHeadline}/>
      {headline&&<section className="white-panel" aria-live="polite">
        <div className="panel-actions"><div><h3 style={{margin:'0 0 5px'}}>Headline escolhida</h3><small>Copie para usar no vídeo do lote ou no Editor.</small></div><button type="button" className="button primary" onClick={()=>void copyHeadline()}><Clipboard size={16}/>Copiar headline</button></div>
        <textarea value={headline} readOnly rows={2} aria-label="Headline escolhida" style={{width:'100%',marginTop:12}}/>
      </section>}
    </>}
  </div>;
}
