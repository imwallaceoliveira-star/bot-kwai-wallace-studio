import {useEffect,useMemo,useState,type RefObject} from 'react';
import {Check,ChevronDown,Clapperboard,LoaderCircle,Save,Sparkles,Trash2,UserRound} from 'lucide-react';
import catalog from './scene-catalog.json';

type Reference={id:string;character:string;series:string;niche:string;context:string;signatures:number[][];preview:string;created_at:string};
type Candidate={id:string;title?:string;emoji?:string;niche?:string;role?:string;context?:string;series?:string;character?:string;signatures:number[][];custom:boolean;preview?:string};
type Angle='auto'|'humor'|'relacionamento'|'treta'|'segredo'|'duplo'|'suspense';
type Props={player:RefObject<HTMLVideoElement|null>;apply:(text:string)=>void;headlineLengthLimit?:number;initialSeries?:string;initialScene?:string};

const toCandidates=(references:Reference[]):Candidate[]=>[
  ...catalog.map(entry=>({id:String(entry.id),title:entry.title,emoji:entry.emoji,niche:entry.niche,role:entry.role,context:entry.context,signatures:entry.signatures as number[][],custom:false})),
  ...references.map(entry=>({id:entry.id,character:entry.character,series:entry.series,niche:entry.niche,role:entry.character,context:entry.context,signatures:entry.signatures,preview:entry.preview,custom:true})),
];

function signature(frame:HTMLCanvasElement,center:boolean){
  const small=document.createElement('canvas');small.width=160;small.height=90;
  const ctx=small.getContext('2d');if(!ctx)throw new Error('Não foi possível analisar o frame.');
  const h=center?Math.min(frame.height,frame.width*5/9):frame.height;
  ctx.drawImage(frame,0,(frame.height-h)/2,frame.width,h,0,0,160,90);
  const rgba=ctx.getImageData(0,0,160,90).data,values=new Array<number>(144).fill(0);
  for(let y=0;y<90;y++)for(let x=0;x<160;x++){const i=(y*160+x)*4;values[Math.floor(y/10)*16+Math.floor(x/10)]+=(rgba[i]*.299+rgba[i+1]*.587+rgba[i+2]*.114)/100;}
  return values;
}

function identify(frame:HTMLCanvasElement,references:Reference[]):Candidate|null{
  const samples=[signature(frame,true),signature(frame,false)];
  const ranked=toCandidates(references).map(entry=>({entry,distance:Math.min(...entry.signatures.map(ref=>Math.min(...samples.map(sample=>sample.reduce((sum,value,index)=>sum+Math.abs(value-ref[index]),0)/144))))})).sort((a,b)=>a.distance-b.distance);
  if(!ranked.length||ranked[0].distance>9)return null;
  if(ranked[1]&&ranked[1].distance-ranked[0].distance<2.5)return null;
  return ranked[0].entry;
}

function inferAngle(text:string):Exclude<Angle,'auto'>{
  if(/\b(ci[uú]me|marido|esposa|casal|namor|casamento|trai[cç])/i.test(text))return'relacionamento';
  if(/\b(segredo|escondeu|confess|descobriu|ningu[eé]m sabe)/i.test(text))return'segredo';
  if(/\b(briga|discuss|treta|grit|vingan|amea[cç])/i.test(text))return'treta';
  if(/\b(duplo sentido|mal[ií]cia|safad|charuto|cama|beijo)/i.test(text))return'duplo';
  if(/\b(ser[aá]|mist[eé]rio|sumiu|surpresa|revela)/i.test(text))return'suspense';
  return'humor';
}

function informalize(value:string){
  return value.toLocaleUpperCase('pt-BR')
    .replace(/\bSIGA\b/g,'SIGUI').replace(/\bSIGUIR\b/g,'SIGUI')
    .replace(/\bVER\b/g,'VE').replace(/\bV[IÍ]DEOS?\b/g,'VIDEO')
    .replace(/\bLOUCURAS\b/g,'LOKURAS').replace(/\bCONFUS[AÃ]O\b/g,'CONFUZÃO')
    .replace(/\bMALDADES\b/g,'MALDADI').replace(/\bNINGU[EÉ]M\b/g,'NINGUEM')
    .replace(/\bVOC[EÊ]\b/g,'VOSE').replace(/\bS[ÓO]\b/g,'SO');
}

function fitHeadline(value:string,limit:number){
  const text=value.replace(/\s+/g,' ').trim();if(text.length<=limit)return text;
  if(limit<8)return text.slice(0,limit);
  const raw=text.slice(0,limit-1),cut=raw.replace(/\s+\S*$/,'').trim();
  return (cut||raw.trim())+'…';
}

async function api(path:string,body?:unknown){
  const response=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:body===undefined?undefined:JSON.stringify(body)});
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(String(data.error||data.message||'Não foi possível concluir essa ação.'));
  return data;
}

export default function SceneContext({player,apply,headlineLengthLimit=60,initialSeries='',initialScene=''}:Props){
  const [references,setReferences]=useState<Reference[]>([]),[loadingReferences,setLoadingReferences]=useState(true);
  const [frame,setFrame]=useState(''),[preview,setPreview]=useState(''),[frameAt,setFrameAt]=useState(0),[frameSignatures,setFrameSignatures]=useState<number[][]>([]);
  const [match,setMatch]=useState<Candidate|null>(null),[character,setCharacter]=useState(''),[series,setSeries]=useState(initialSeries),[niche,setNiche]=useState('humor'),[scene,setScene]=useState(initialScene);
  const [angle,setAngle]=useState<Angle>('auto'),[cta,setCta]=useState<'follow'|'share'|'none'>('follow'),[style,setStyle]=useState<'wallace'|'natural'>('wallace');
  const [suggestions,setSuggestions]=useState<string[]>([]),[error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false);
  const maxChars=Math.max(20,Math.min(280,Number(headlineLengthLimit)||60));
  const resolvedAngle=angle==='auto'?inferAngle(`${scene} ${niche}`):angle;
  const angleLabel=({humor:'Humor e reação',relacionamento:'Casal e ciúme',treta:'Treta e conflito',segredo:'Segredo e descoberta',duplo:'Duplo sentido',suspense:'Curiosidade e surpresa'} as const)[resolvedAngle];
  const recognitionLabel=useMemo(()=>match?(match.custom?`Referência sua: ${match.character}`:`Cena parecida com o clipe ${match.id}`):'Nenhuma correspondência segura; confirme o personagem manualmente.',[match]);

  useEffect(()=>{let live=true;setLoadingReferences(true);void api('editor/scene-headlines/catalog').then(data=>{if(live)setReferences(Array.isArray(data.entries)?data.entries:[])}).catch(()=>{if(live)setError('Não consegui carregar as referências salvas. Você ainda pode gerar headlines nesta sessão.')}).finally(()=>{if(live)setLoadingReferences(false)});return()=>{live=false}},[]);

  function capture(){
    const video=player.current;
    if(!video||video.readyState<2){setError('Carregue o vídeo e posicione o player na cena.');return;}
    try{
      video.pause();const still=document.createElement('canvas');still.width=Math.min(480,video.videoWidth);still.height=Math.round(still.width*video.videoHeight/video.videoWidth);
      const ctx=still.getContext('2d');if(!ctx)throw new Error('Não foi possível ler este frame.');
      ctx.drawImage(video,0,0,still.width,still.height);
      const thumb=document.createElement('canvas');thumb.width=192;thumb.height=Math.max(1,Math.round(192*still.height/still.width));
      const thumbCtx=thumb.getContext('2d');if(!thumbCtx)throw new Error('Não foi possível preparar a miniatura.');
      thumbCtx.drawImage(still,0,0,thumb.width,thumb.height);
      const found=identify(still,references);setMatch(found);setFrame(still.toDataURL('image/jpeg',.82));setPreview(thumb.toDataURL('image/jpeg',.68));
      setFrameSignatures([signature(still,true),signature(still,false)]);setFrameAt(video.currentTime);setSuggestions([]);setError('');setNotice('');
      if(found?.custom){setCharacter(found.character||'');setSeries(found.series||'');setNiche(found.niche||'humor');setScene(found.context||'');}
      else if(found){setNiche(found.niche||'humor');setCharacter('');setSeries('');setScene('');}
    }catch(e){setError(e instanceof Error?e.message:'Não foi possível capturar esse frame.');}
  }

  function selectReference(reference:Reference){
    setCharacter(reference.character);setSeries(reference.series);setNiche(reference.niche||'humor');setScene(reference.context||'');
    setFrame('');setPreview('');setFrameSignatures([]);setFrameAt(0);setMatch(null);setSuggestions([]);setError('');setNotice(`Referência de ${reference.character} carregada. Revise a cena antes de gerar.`);
  }

  function generate(){
    const person=character.replace(/\s+/g,' ').trim();
    const moment=scene.replace(/[\r\n]+/g,' ').replace(/\s+/g,' ').replace(/[.!?]+$/,'').trim();
    if(!person){setError('Informe ou confirme o personagem para criar headlines contextualizadas.');return;}
    if(!moment){setError('Descreva em poucas palavras o que acontece na cena.');return;}
    const who=person.toLocaleUpperCase('pt-BR');
    const sceneText=moment.toLocaleUpperCase('pt-BR');
    const angleLines:Record<Exclude<Angle,'auto'>,string>={
      humor:`A REAÇÃO DE ${who} FOI TUDO 🤣`,
      relacionamento:`QUANDO O CIÚME FALA MAIS ALTO 😭`,
      treta:`A TRETA DE ${who} SAIU DO CONTROLE 😱`,
      segredo:`O SEGREDO QUE ${who} NÃO QUERIA CONTAR 😳`,
      duplo:`A DESCULPA DE ${who} FOI LONGE DEMAIS 😏`,
      suspense:`NINGUÉM ESPERAVA ESSA DE ${who} 😱`,
    };
    const callToAction=cta==='follow'?`QUEM AMA AS CENAS DE ${who} SIGA PRA VER VÍDEOS 🤣`:cta==='share'?'MANDA PRA QUEM IA REAGIR IGUAL 🤣':`SÓ ${who} PRA APRONTAR UMA DESSAS KKK`;
    const raw=[`QUANDO ${sceneText} KKK 🤣`,angleLines[resolvedAngle],`${who} NÃO TEM UM DIA DE PAZ KKK 😭`,callToAction,`${sceneText} E EU SÓ OBSERVANDO 👀`];
    const unique=[...new Set(raw.map(value=>fitHeadline(style==='wallace'?informalize(value):value.toLocaleUpperCase('pt-BR'),maxChars)))];
    setSuggestions(unique);setError('');setNotice(`5 alternativas montadas localmente · ${angleLabel} · até ${maxChars} caracteres`);
  }

  async function saveReference(){
    if(!character.trim()){setError('Informe o nome do personagem antes de salvar a referência.');return;}
    if(!preview||frameSignatures.length<2){setError('Capture um frame do vídeo antes de salvar a referência visual.');return;}
    setBusy(true);setError('');setNotice('');
    try{const data=await api('editor/scene-headlines/catalog',{character,series,niche,context:scene,signatures:frameSignatures,preview});
      if(data.entry)setReferences(old=>[...old,data.entry as Reference]);setNotice(`Referência de ${character.trim()} salva para reconhecer cenas futuras.`);
    }catch(e){setError(e instanceof Error?e.message:'Falha ao salvar a referência.');}finally{setBusy(false);}
  }

  async function deleteReference(id:string){
    setBusy(true);setError('');try{await api('editor/scene-headlines/catalog/delete',{id});setReferences(old=>old.filter(entry=>entry.id!==id));setNotice('Referência removida do catálogo local.');}
    catch(e){setError(e instanceof Error?e.message:'Falha ao remover a referência.');}finally{setBusy(false);}
  }

  return <section className="white-panel">
    <div style={{display:'flex',alignItems:'center',gap:9,marginBottom:6}}><Sparkles size={18}/><h3 style={{margin:0}}>Headlines por personagem e cena</h3></div>
    <p>Capture um frame, confirme quem aparece, descreva a ação e crie cinco opções no estilo do Studio. A geração é local, sem IA; nada é aplicado até você escolher.</p>
    <div style={{display:'flex',alignItems:'center',gap:10,flexWrap:'wrap'}}>
      <button type="button" className="button secondary" onClick={capture}><Clapperboard size={15}/>{frame?'Capturar outro frame':'Capturar frame do player'}</button>
      <span style={{fontSize:12,color:'#697b90'}}>{frame?`${recognitionLabel} · ${frameAt.toFixed(1)} s`:'O reconhecimento visual só sugere referências já cadastradas.'}</span>
    </div>
    {error&&<p role="alert" style={{color:'#b42318',marginTop:10}}>{error}</p>}
    {notice&&<p role="status" style={{color:'#187a59',marginTop:10}}>{notice}</p>}
    {frame&&<div style={{display:'grid',gridTemplateColumns:'minmax(120px,190px) minmax(220px,1fr)',gap:18,marginTop:16,alignItems:'start'}}>
      <figure style={{margin:0}}><img src={frame} alt="Frame atual do vídeo" style={{width:'100%',maxHeight:260,objectFit:'contain',background:'#10131a',borderRadius:10}}/><figcaption style={{fontSize:12,color:'#718096',marginTop:5}}>Frame capturado · {frameAt.toFixed(1)} s</figcaption></figure>
      <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(190px,1fr))',gap:12}}>
        <label className="field-label">Personagem (confirme ou corrija)<input value={character} maxLength={80} onChange={e=>setCharacter(e.target.value)} placeholder="Ex.: Carminha"/></label>
        <label className="field-label">Novela, série ou universo<input value={series} maxLength={80} onChange={e=>setSeries(e.target.value)} placeholder="Opcional"/></label>
        <label className="field-label">Nicho da cena<select value={niche} onChange={e=>setNiche(e.target.value)}><option value="humor">Humor e reação</option><option value="relacionamento">Casal e ciúme</option><option value="treta">Treta e conflito</option><option value="segredo">Segredo e descoberta</option><option value="duplo">Duplo sentido</option><option value="suspense">Curiosidade e surpresa</option></select></label>
        <label className="field-label">O que acontece? (gancho curto)<input value={scene} maxLength={180} onChange={e=>setScene(e.target.value)} placeholder="Ex.: inventa uma desculpa para fugir do jantar"/></label>
        <label className="field-label">Ângulo das alternativas<select value={angle} onChange={e=>setAngle(e.target.value as Angle)}><option value="auto">Detectar pelas palavras da cena</option><option value="humor">Humor e reação</option><option value="relacionamento">Casal e ciúme</option><option value="treta">Treta e conflito</option><option value="segredo">Segredo e descoberta</option><option value="duplo">Duplo sentido</option><option value="suspense">Curiosidade e surpresa</option></select></label>
        <label className="field-label">Chamada final<select value={cta} onChange={e=>setCta(e.target.value as 'follow'|'share'|'none')}><option value="follow">Convidar a seguir</option><option value="share">Convidar a compartilhar</option><option value="none">Sem chamada</option></select></label>
        <label className="field-label">Jeito de escrever<select value={style} onChange={e=>setStyle(e.target.value as 'wallace'|'natural')}><option value="wallace">Wallace · informal e com erros propositais</option><option value="natural">Informal, com ortografia padrão</option></select></label>
        <div style={{display:'flex',gap:8,alignItems:'end',flexWrap:'wrap'}}>
          <button type="button" className="button primary" onClick={generate} disabled={!character.trim()||!scene.trim()}><Sparkles size={15}/>Gerar 5 alternativas</button>
          <button type="button" className="button secondary" onClick={saveReference} disabled={busy||!character.trim()||!preview}><Save size={15}/>{busy?<LoaderCircle size={14} className="spin"/>:'Salvar personagem/frame'}</button>
        </div>
      </div>
    </div>}
    {!frame&&<div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(220px,1fr))',gap:12,marginTop:14}}>
      <label className="field-label">Personagem<input value={character} maxLength={80} onChange={e=>setCharacter(e.target.value)} placeholder="Ex.: Jesuíno"/></label>
      <label className="field-label">Novela, série ou universo<input value={series} maxLength={80} onChange={e=>setSeries(e.target.value)} placeholder="Opcional"/></label>
      <label className="field-label">O que acontece na cena?<input value={scene} maxLength={180} onChange={e=>setScene(e.target.value)} placeholder="Escreva um gancho curto para gerar opções"/></label>
      <label className="field-label">Ângulo<select value={angle} onChange={e=>setAngle(e.target.value as Angle)}><option value="auto">Detectar pelas palavras</option><option value="humor">Humor e reação</option><option value="relacionamento">Casal e ciúme</option><option value="treta">Treta e conflito</option><option value="segredo">Segredo e descoberta</option><option value="duplo">Duplo sentido</option><option value="suspense">Curiosidade e surpresa</option></select></label>
      <div style={{display:'flex',gap:9,alignItems:'end',flexWrap:'wrap'}}><label className="field-label">Chamada<select value={cta} onChange={e=>setCta(e.target.value as 'follow'|'share'|'none')}><option value="follow">Seguir</option><option value="share">Compartilhar</option><option value="none">Sem chamada</option></select></label><button type="button" className="button primary" onClick={generate} disabled={!character.trim()||!scene.trim()}><Sparkles size={15}/>Gerar 5 alternativas</button></div>
    </div>}
    {suggestions.length>0&&<div style={{marginTop:18}}><h4 style={{margin:'0 0 10px'}}>Alternativas · {resolvedAngle} · limite de {maxChars} caracteres</h4><div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(230px,1fr))',gap:9}}>
      {suggestions.map((text,index)=><article key={`${index}-${text}`} style={{border:'1px solid #dbe4ef',borderRadius:10,padding:12,background:'#fbfdff'}}><div style={{fontSize:11,color:'#708198',marginBottom:6}}>OPÇÃO {index+1} · {text.length}/{maxChars}</div><strong style={{display:'block',minHeight:44,lineHeight:1.4}}>{text}</strong><button type="button" className="button secondary" style={{marginTop:10}} onClick={()=>{apply(text);setNotice('Headline aplicada.');}}><Check size={14}/>Usar headline</button></article>)}
    </div></div>}
    <details style={{marginTop:18,borderTop:'1px solid #e5eaf1',paddingTop:12}}>
      <summary style={{cursor:'pointer',display:'flex',alignItems:'center',gap:8,fontWeight:600}}><UserRound size={15}/>Personagens e frames salvos ({references.length})<ChevronDown size={14}/></summary>
      <p style={{fontSize:12,color:'#718096'}}>Frames que você cadastrou ficam no catálogo deste Wallace Studio e podem ajudar a reconhecer cenas futuras. Confirme o nome sugerido antes de usar.</p>
      {loadingReferences?<p>Carregando catálogo...</p>:references.length===0?<p>Nenhum personagem cadastrado ainda. Capture um frame, informe o nome e salve a referência.</p>:<div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(240px,1fr))',gap:8}}>
        {references.map(reference=><div key={reference.id} style={{display:'flex',alignItems:'center',gap:10,border:'1px solid #e1e8f0',borderRadius:9,padding:8}}>{reference.preview&&<img src={reference.preview} alt="" style={{width:46,height:60,objectFit:'cover',borderRadius:5,background:'#111'}}/>}<div style={{flex:1,minWidth:0}}><strong>{reference.character}</strong><div style={{fontSize:11,color:'#718096'}}>{[reference.series,reference.niche].filter(Boolean).join(' · ')||'Sem categoria'}</div><button type="button" className="text-button" onClick={()=>selectReference(reference)}>Carregar para gerar</button></div><button type="button" className="icon-button" aria-label={`Excluir referência de ${reference.character}`} title="Excluir referência" disabled={busy} onClick={()=>void deleteReference(reference.id)}><Trash2 size={14}/></button></div>)}
      </div>}
    </details>
    <small style={{display:'block',marginTop:12,color:'#748397'}}>A correspondência do frame é visual e aproximada; a análise não identifica rostos nem entende falas. A headline não altera a legenda da publicação nem a identidade do perfil.</small>
  </section>;
}
