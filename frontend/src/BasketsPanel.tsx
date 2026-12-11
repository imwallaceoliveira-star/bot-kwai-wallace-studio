import {useEffect,useState} from 'react';
import './baskets.css';
import {useConfirm} from './ConfirmDialog';

type Profile={id:string;handle:string;name:string;archived?:boolean};
type Basket={profile:string;handle:string;videos:{id:string;title:string;author:string;mining_source_input?:string;mining_album_id?:string}[]};

async function api(path:string,data?:unknown){
 const r=await fetch('/api/'+path,{method:data===undefined?'GET':'POST',headers:data===undefined?{}:{'Content-Type':'application/json','X-Wallace-App':'1'},body:data===undefined?undefined:JSON.stringify(data)});
 const result=await r.json();if(!r.ok)throw Error(result.error||'Não foi possível concluir.');return result;
}

export default function BasketsPanel({ids,busy,onStored,onStarted}:{ids:string[];busy:boolean;onStored:()=>void;onStarted:(profile:string,mode:'download'|'prepare',review?:boolean)=>void}){
 const confirm=useConfirm();
 const [profiles,setProfiles]=useState<Profile[]>([]),[baskets,setBaskets]=useState<Basket[]>([]);
 const [profile,setProfile]=useState(''),[query,setQuery]=useState(''),[pending,setPending]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const refresh=async()=>{const [editor,basket]=await Promise.all([api('editor/catalog'),api('baskets/state')]);setProfiles(editor.profiles);setBaskets(basket.baskets);};
 useEffect(()=>{void refresh().catch(e=>setError(e.message));const timer=setInterval(()=>{void api('baskets/state').then(s=>setBaskets(s.baskets)).catch(()=>{})},2500);return()=>clearInterval(timer)},[]);
 const needle=query.trim().toLocaleLowerCase().replace(/^@/,'');
 const active=profiles.filter(p=>!p.archived);
 const available=needle?active.filter(p=>(p.handle.replace(/^@/,'')+' '+p.name).toLocaleLowerCase().includes(needle)):active;
 function searchProfile(value:string){setQuery(value);const n=value.trim().toLocaleLowerCase().replace(/^@/,'');if(!n)return;const matches=active.filter(p=>(p.handle.replace(/^@/,'')+' '+p.name).toLocaleLowerCase().includes(n));const exact=matches.find(p=>p.handle.replace(/^@/,'').toLocaleLowerCase()===n||p.name.trim().toLocaleLowerCase()===n);if(exact)setProfile(exact.id);else if(n.length>=3&&matches.length===1)setProfile(matches[0].id);else setProfile('')}
 async function run(fn:()=>Promise<void>){setPending(true);setError('');setNotice('');try{await fn();await refresh()}catch(e){setError((e as Error).message)}finally{setPending(false)}}
 const total=baskets.reduce((n,b)=>n+b.videos.length,0);
 if(!ids.length&&!baskets.length)return null;

 return <section className={'basket-compact '+(ids.length?'has-selection':'')} aria-label="Cestas por perfil">
  {ids.length>0&&<div className="basket-selection-row">
   <div className="basket-selection-copy"><strong>{ids.length} selecionado(s)</strong><span>Guardar por perfil sem misturar os nichos.</span></div>
   <input className="basket-search" type="search" aria-label="Buscar perfil para cesta" placeholder="Buscar @ ou nome" value={query} onChange={e=>searchProfile(e.target.value)}/>
   <select className="basket-select" aria-label="Perfil da cesta" value={profile} onChange={e=>setProfile(e.target.value)}>
    <option value="">Cesta do perfil…</option>{available.map(p=><option key={p.id} value={p.id}>{p.handle}{p.name&&p.name!==p.handle?` · ${p.name}`:''}</option>)}
   </select>
   <button className="button secondary" disabled={busy||pending||!profile} onClick={()=>run(async()=>{await api('baskets/add',{profile,ids});onStored()})}>Guardar</button>
  </div>}
  {error&&<p className="basket-error" role="alert">{error}</p>}
  {notice&&<p className="basket-mining-notice" role="status">{notice}</p>}
  {baskets.length>0&&<details className="basket-drawer">
   <summary>Cestas por perfil <span>{total} guardado(s)</span></summary>
   <div className="basket-list">{baskets.map(b=><div className="basket-card" key={b.profile}>
    <div><strong>{b.handle}</strong><span>{b.videos.length} vídeo(s)</span>{b.videos.some(v=>v.mining_source_input)&&<small className="basket-mining-origin">{b.videos.filter(v=>v.mining_source_input).length} veio/vieram da Mineração Kwai · a origem e o álbum seguem com o item</small>}</div>
    <div className="basket-actions">
     <button className="button secondary" disabled={busy||pending} onClick={()=>run(async()=>{await api('baskets/download',{profile:b.profile});onStarted(b.profile,'download')})}>Baixar e levar ao editor</button>
     <button className="button primary" disabled={busy||pending} title={b.videos.some(v=>v.mining_source_input)?'Renderiza e deixa os itens da Mineração Kwai aguardando sua revisão e agendamento manual.':'Preparar vídeos desta cesta no fluxo atual.'} onClick={()=>run(async()=>{const result=await api('baskets/prepare',{profile:b.profile});onStarted(b.profile,'prepare',result.review===true);if(result.review)setNotice(result.message||'Renderização em andamento. Nada será enviado à mLabs até sua confirmação.')})}>{b.videos.some(v=>v.mining_source_input)?'Preparar para revisão':'Preparar lote'}</button>
     <button className="text-button" disabled={pending} onClick={async()=>{if(await confirm({title:`Esvaziar cesta de ${b.handle}?`,message:'Os vídeos guardados sairão desta cesta. Arquivos já baixados permanecerão no computador.',confirmLabel:'Esvaziar cesta',danger:true}))void run(async()=>{await api('baskets/remove',{profile:b.profile,ids:b.videos.map(v=>v.id)})})}}>Esvaziar</button>
    </div>
   </div>)}</div>
  </details>}
 </section>;
}
