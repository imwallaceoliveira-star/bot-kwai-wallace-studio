import React,{useEffect,useMemo,useState} from 'react';
import {ArrowRight,Check,Copy,Eye,Palette,RefreshCw,Sparkles,UserRound} from 'lucide-react';
import './profile-remodeler.css';

type Video={id:string;title:string;author:string;views:number|null;likes:number|null;comments:number|null;url:string};
type Studio={videos:Video[];context:{query:string;mode:string;network?:string}|null;source:string}|null;
type Props={studio:Studio;onNavigate:(view:string)=>void};
type Level='close'|'different'|'new';

type ProfileDraft={
  handle:string;
  name:string;
  bio:string;
  niche:string;
  style:string;
  content:string[];
  colors:string[];
  logo:string;
};

const STOP=new Set(['para','com','uma','que','dos','das','mais','como','siga','reels','viral','video','brasil','instagram','esse','essa','este','esta','sobre','pela','pelo','por','sem','não','nao','dos','das']);

function cleanHandle(value:string){
  const raw=value.trim().replace(/^https?:\/\/(www\.)?instagram\.com\//i,'').split(/[/?#]/)[0]||'';
  return raw.replace(/^@/,'').replace(/[^a-zA-Z0-9._]/g,'').slice(0,30);
}

function slug(value:string){
  return value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]+/g,'').slice(0,24);
}

function title(value:string){
  return value.split(/[\s._-]+/).filter(Boolean).map(x=>x.charAt(0).toUpperCase()+x.slice(1)).join(' ');
}function keywords(videos:Video[]){
  const map=new Map<string,number>();
  const words=videos.map(v=>v.title||'').join(' ').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').split(/[^a-z0-9]+/);
  for(const w of words){
    if(w.length<4||STOP.has(w)||/^\d+$/.test(w))continue;
    map.set(w,(map.get(w)||0)+1);
  }
  return [...map.entries()].sort((a,b)=>b[1]-a[1]).slice(0,6).map(([w])=>w);
}

function inferNiche(videos:Video[],keys:string[]){
  const text=videos.map(v=>v.title||'').join(' ').toLowerCase();
  if(/novela|personagem|atriz|ator|capítulo|capitulo|cena/.test(text))return 'Novelas & cenas';
  if(/futebol|gol|jogador|corinthians|santos|palmeiras|flamengo/.test(text))return 'Futebol';
  if(/humor|comédia|comedia|engraçado|meme/.test(text))return 'Humor';
  if(/notícia|noticia|urgente|aconteceu/.test(text))return 'Notícias';
  return keys.slice(0,2).map(title).join(' & ')||'Entretenimento';
}

function inferStyle(videos:Video[]){
  const text=videos.map(v=>v.title||'').join(' ').toLowerCase();
  const out:string[]=[];
  if(/saudade|nostalgia|clássic|classico|inesquecível|inesquecivel/.test(text))out.push('nostalgia');
  if(/briga|discussão|discussao|treta|confronto/.test(text))out.push('conflito');
  if(/amor|romance|casal|beijo|paixão|paixao/.test(text))out.push('romance');
  if(/humor|engraçado|engracado|meme/.test(text))out.push('humor');
  return out.length?out.slice(0,2).join(' + '):'cenas marcantes';
}

function makeDraft(handle:string,videos:Video[],level:Level,seed:number):ProfileDraft{
  const keys=keywords(videos);
  const niche=inferNiche(videos,keys);
  const style=inferStyle(videos);
  const root=slug(keys[seed%Math.max(1,keys.length)]||handle||'conteudo');
  const words=level==='close'?['momentos','cenas','acervo']:level==='different'?['central','arquivo','universo']:['radar','memorias','portal'];
  const prefix=words[seed%words.length];
  const nextHandle='@'+slug(seed%2===0?prefix+root:root+prefix);
  const theme=title(root||handle);
  const name=level==='new'?theme+' Arquivo':level==='different'?theme+' em Cena':title(nextHandle.slice(1));
  const bio=level==='close'
    ?'Cenas e momentos de '+theme+' em uma identidade própria. Novos Reels todos os dias.'
    :level==='different'
    ?'Um novo olhar sobre '+theme+'. Cenas fortes, histórias e momentos que merecem voltar.'
    :'Arquivo de '+theme+' para quem gosta de descobrir cenas, personagens e histórias esquecidas.';
  return{
    handle:nextHandle,
    name,
    bio,
    niche,
    style,
    content:[
      'cenas com maior potencial de compartilhamento',
      style.includes('conflito')?'discussões, confrontos e viradas':'momentos marcantes e personagens fortes',
      level==='new'?'recortes pouco explorados do mesmo universo':'variações dos temas que mais aparecem no perfil referência',
    ],
    colors:level==='close'?['Âmbar','Creme','Grafite']:level==='different'?['Vinho','Off-white','Preto']:['Azul profundo','Areia','Branco'],
    logo:'Avatar circular com símbolo simples ligado a '+theme+', sem copiar a identidade visual do perfil referência.',
  };
}export default function ProfileRemodeler({studio,onNavigate}:Props){
  const instagram=studio?.context?.network==='Instagram';
  const currentHandle=cleanHandle(instagram?studio?.context?.query||'':'');
  const [reference,setReference]=useState('');
  const [level,setLevel]=useState<Level>('different');
  const [seed,setSeed]=useState(0);
  const [draft,setDraft]=useState<ProfileDraft|null>(null);
  const [message,setMessage]=useState('');
  const [copied,setCopied]=useState(false);

  useEffect(()=>{
    if(!reference&&currentHandle)setReference('@'+currentHandle);
  },[currentHandle,reference]);

  const handle=cleanHandle(reference);
  const videos=useMemo(()=>{
    if(!studio?.videos?.length||!handle)return [];
    return studio.videos.filter(v=>{
      const author=cleanHandle(v.author||'');
      return !author||author.toLowerCase()===handle.toLowerCase()||currentHandle.toLowerCase()===handle.toLowerCase();
    });
  },[studio?.videos,handle,currentHandle]);

  const ready=!!handle&&instagram&&currentHandle.toLowerCase()===handle.toLowerCase()&&videos.length>0;

  function remodel(){
    if(!handle){setMessage('Digite um @perfil de referência.');return;}
    if(!ready){
      setMessage('Envie esse perfil pelo Olho de Deus para o Explorar primeiro. Assim o Remodelador usa dados reais.');
      return;
    }
    setDraft(makeDraft(handle,videos,level,seed));
    setMessage('');
  }

  function another(){
    const next=seed+1;
    setSeed(next);
    if(ready)setDraft(makeDraft(handle,videos,level,next));
  }

  async function copyAll(){
    if(!draft)return;
    const text=[
      draft.handle,draft.name,'','BIO',draft.bio,'','NICHO',draft.niche,'','ESTILO',draft.style,
      '','CONTEÚDO',...draft.content.map(x=>'• '+x),'','CORES',draft.colors.join(' · '),'','LOGO',draft.logo,
    ].join('\n');
    try{
      await navigator.clipboard.writeText(text);
      setCopied(true);setTimeout(()=>setCopied(false),1200);
    }catch{setMessage('Não consegui copiar automaticamente.');}
  }

  const originalName=currentHandle?title(currentHandle):'Perfil referência';
  const originalKeys=keywords(videos);
  const originalNiche=videos.length?inferNiche(videos,originalKeys):'—';
  const originalStyle=videos.length?inferStyle(videos):'—';
  return <div className="remodeler-v2">
    <section className="remodeler-v2-top card">
      <div>
        <span className="remodeler-v2-kicker"><Sparkles size={13}/> REMODELADOR</span>
        <h2>Remodele um perfil em poucos segundos.</h2>
        <p>Use um perfil real como referência e transforme estrutura, posicionamento e identidade em uma nova página própria.</p>
      </div>
      <div className="remodeler-v2-form">
        <label>
          <span>Perfil referência</span>
          <input className="input" value={reference} onChange={e=>{setReference(e.target.value);setDraft(null);setMessage('')}} placeholder="@perfil ou link"/>
        </label>
        {currentHandle&&<button className="btn" onClick={()=>{setReference('@'+currentHandle);setDraft(null)}}>Usar atual</button>}
        <button className="btn btn-primary remodel-main-btn" onClick={remodel}><Sparkles size={14}/>REMODELAR ESTE PERFIL</button>
      </div>
      {!ready&&handle&&<div className="remodeler-v2-note">
        <Eye size={14}/><span>Esse perfil precisa estar carregado no Explorar pelo Olho de Deus.</span>
        <button className="text-button" onClick={()=>onNavigate('explore')}>Ir ao Explorar <ArrowRight size={12}/></button>
      </div>}
    </section>

    <section className="remodeler-v2-level card">
      <div><strong>Nível de remodelação</strong><span>Quanto do perfil original deve permanecer apenas como referência?</span></div>
      <div className="seg remodeler-v2-seg">
        <button className={'seg-item '+(level==='close'?'active':'')} onClick={()=>{setLevel('close');setDraft(null)}}>Parecido</button>
        <button className={'seg-item '+(level==='different'?'active':'')} onClick={()=>{setLevel('different');setDraft(null)}}>Diferente</button>
        <button className={'seg-item '+(level==='new'?'active':'')} onClick={()=>{setLevel('new');setDraft(null)}}>Totalmente novo</button>
      </div>
    </section>

    {message&&<div className="remodeler-v2-message">{message}</div>}

    <section className="remodeler-compare">
      <article className="card profile-preview original">
        <div className="preview-head"><span>ORIGINAL</span><small>Referência</small></div>
        <div className="preview-profile">
          <div className="preview-avatar original-avatar"><UserRound size={24}/></div>
          <div><strong>{handle?'@'+handle:'@perfil'}</strong><span>{originalName}</span></div>
        </div>
        <div className="preview-row"><span>Nicho</span><strong>{originalNiche}</strong></div>
        <div className="preview-row"><span>Estilo</span><strong>{originalStyle}</strong></div>
        <div className="preview-row"><span>Reels analisados</span><strong>{videos.length||'—'}</strong></div>
        <div className="preview-row stacked"><span>Temas recorrentes</span><p>{originalKeys.length?originalKeys.slice(0,5).map(title).join(' · '):'Carregue o perfil para identificar os temas.'}</p></div>
      </article>

      <div className="remodeler-arrow"><ArrowRight size={19}/></div>
      <article className={'card profile-preview remodeled '+(draft?'ready':'')}>
        <div className="preview-head"><span>REMODELADO</span>{draft&&<button className="icon-btn" onClick={()=>void copyAll()} title="Copiar perfil">{copied?<Check size={14}/>:<Copy size={14}/>}</button>}</div>
        {!draft?<div className="remodeler-placeholder">
          <div><Palette size={25}/></div>
          <h3>Seu novo perfil aparece aqui</h3>
          <p>Escolha o nível e clique em <b>Remodelar este perfil</b>.</p>
        </div>:<>
          <div className="preview-profile">
            <div className="preview-avatar remodeled-avatar"><span>{draft.name.slice(0,1)}</span></div>
            <div><strong>{draft.handle}</strong><span>{draft.name}</span></div>
          </div>
          <div className="preview-row stacked"><span>Bio</span><p>{draft.bio}</p></div>
          <div className="preview-row"><span>Nicho</span><strong>{draft.niche}</strong></div>
          <div className="preview-row"><span>Novo estilo</span><strong>{draft.style}</strong></div>
          <div className="preview-row stacked"><span>Linha editorial</span><ul>{draft.content.map(x=><li key={x}>{x}</li>)}</ul></div>
          <div className="preview-row stacked"><span>Cores</span><div className="color-pills">{draft.colors.map(c=><b key={c}>{c}</b>)}</div></div>
          <div className="preview-row stacked"><span>Logo</span><p>{draft.logo}</p></div>
          <div className="preview-actions">
            <button className="btn" onClick={another}><RefreshCw size={13}/>Outra versão</button>
            <button className="btn btn-primary" onClick={()=>void copyAll()}>{copied?<Check size={13}/>:<Copy size={13}/>}Copiar perfil pronto</button>
          </div>
        </>}
      </article>
    </section>
  </div>;
}
