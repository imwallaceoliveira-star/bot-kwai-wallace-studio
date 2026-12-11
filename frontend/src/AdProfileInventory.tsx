import {useMemo,useState} from 'react';
import {Archive,ExternalLink,Plus,RefreshCw,Search,Square,Users} from 'lucide-react';
import type {MlabsAccessMap} from './api/mlabsAccess';
import {getMlabsAccessIssue} from './api/mlabsAccess';
import './ad-inventory.css';

type Profile={id:string;name:string;handle:string;avatar:boolean;archived:boolean};
type Metric={followers:number|null;followersLabel?:string;capturedAt?:string;captureStatus?:string;captureMessage?:string};
type Batch={status:string;current:number;total:number;handle:string;message:string};
type AccessFilter='all'|'expired'|'attention'|'active'|'unknown';
type Props={profiles:Profile[];metrics:Record<string,Metric>;accessStatus:MlabsAccessMap;included:string[];batch:Batch|null;archiving?:boolean;onCapture:(profiles:Profile[])=>void;onAdd:(ids:string[])=>void;onArchive:(ids:string[])=>void;onArchiveExpired:(ids:string[])=>void;onStop:()=>void;onContinue:()=>void;onRefresh:()=>void;price:(followers:string)=>string};

const count=(n:number|null|undefined)=>n==null?'Não capturado':new Intl.NumberFormat('pt-BR',{notation:'compact',maximumFractionDigits:1}).format(n);
const normalize=(value:string)=>String(value||'').replace(/^@/,'').trim().toLocaleLowerCase();
const sortableFollowers=(metric:Metric|undefined)=>{
 if(metric?.followersLabel&&metric.captureStatus!=='ok'){
  const raw=metric.followersLabel.toLowerCase().replace(/\s+/g,'');
  const match=raw.match(/^(\d+(?:[.,]\d+)?)(mil|mi)$/);
  if(match){const value=Number(match[1].replace(',','.'))*(match[2]==='mi'?1_000_000:1_000);if(Number.isFinite(value))return value;}
 }
 return metric?.followers??null;
};

export default function AdProfileInventory({profiles,metrics,accessStatus,included,batch,archiving=false,onCapture,onAdd,onArchive,onArchiveExpired,onStop,onContinue,onRefresh,price}:Props){
 const [query,setQuery]=useState('');
 const [order,setOrder]=useState('desc');
 const [archived,setArchived]=useState(false);
 const [accessFilter,setAccessFilter]=useState<AccessFilter>('all');
 const [selected,setSelected]=useState<string[]>([]);
 const [openingMlabs,setOpeningMlabs]=useState('');
 const [openMessage,setOpenMessage]=useState('');
 const openMlabs=async(profile:Profile)=>{
  if(openingMlabs)return;
  setOpeningMlabs(profile.id);setOpenMessage('');
  try{
   const response=await fetch('/api/mlabs/open-account',{method:'POST',headers:{'Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify({profile:profile.id})});
   const result=await response.json();
   if(!response.ok)throw Error(result.error||'Não foi possível abrir o navegador mLabs.');
   setOpenMessage('Navegador mLabs aberto para '+profile.handle+'.');
  }catch(error){setOpenMessage((error as Error).message)}
  finally{setOpeningMlabs('')}
 };

 const eligible=useMemo(()=>profiles.filter(profile=>archived||!profile.archived),[profiles,archived]);
 const accessRecord=(profile:Profile)=>Object.entries(accessStatus).find(([handle])=>normalize(handle)===normalize(profile.handle))?.[1]
  ||Object.values(accessStatus).find(item=>item?.profile_id===profile.id);
 const isExpired=(profile:Profile)=>{
  const record=accessRecord(profile);
  const expiry=String(record?.expires_on||'').slice(0,10);
  const now=new Date();
  const today=`${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}-${String(now.getDate()).padStart(2,'0')}`;
  return getMlabsAccessIssue(profile,accessStatus).blocked&&(record?.status==='expired'||(/^\d{4}-\d{2}-\d{2}$/.test(expiry)&&expiry<today));
 };
 const accessKind=(profile:Profile):Exclude<AccessFilter,'all'>=>{
  if(isExpired(profile))return 'expired';
  const issue=getMlabsAccessIssue(profile,accessStatus);
  if(issue.blocked)return 'attention';
  const status=String(accessRecord(profile)?.status||'').toLowerCase();
  return ['active','connected','ok'].includes(status)?'active':'unknown';
 };
 const accessLabel=(profile:Profile)=>{
  const kind=accessKind(profile);
  if(kind==='expired')return 'mLabs expirado';
  if(kind==='attention')return 'mLabs precisa de atenção';
  if(kind==='active')return 'mLabs ativo';
  return 'mLabs não conferido';
 };
 const rows=useMemo(()=>eligible.filter(profile=>{
  const matchesText=(profile.name+' '+profile.handle).toLocaleLowerCase().includes(query.trim().toLocaleLowerCase());
  return matchesText&&(accessFilter==='all'||accessKind(profile)===accessFilter);
 }).sort((a,b)=>{
  const x=sortableFollowers(metrics[a.id]),y=sortableFollowers(metrics[b.id]);
  if(x==null&&y!=null)return 1;
  if(x!=null&&y==null)return -1;
  return x!=null&&y!=null?(order==='desc'?y-x:x-y)||a.handle.localeCompare(b.handle):a.handle.localeCompare(b.handle);
 }),[eligible,metrics,query,order,accessFilter,accessStatus]);

 const active=!!batch&&['starting','running','paused'].includes(batch.status);
 const isSuspicious=(profile:Profile)=>metrics[profile.id]?.captureStatus==='ok'&&metrics[profile.id]?.followers!=null&&metrics[profile.id]!.followers!<=1;
 const pending=eligible.filter(profile=>metrics[profile.id]?.followers==null||['approximate','missing','needs_attention'].includes(metrics[profile.id]?.captureStatus||'')||isSuspicious(profile));
 const inactive=profiles.filter(profile=>!profile.archived&&metrics[profile.id]?.captureStatus==='missing');
 const selectedIds=selected.filter(id=>eligible.some(profile=>profile.id===id)&&!included.includes(id));
 const selectedProfiles=selected.flatMap(id=>eligible.filter(profile=>profile.id===id&&!included.includes(id)));
 const selectedExpiredIds=selectedProfiles.filter(isExpired).map(profile=>profile.id);
 const selectable=rows.filter(profile=>!included.includes(profile.id));
 const expiredCount=eligible.filter(isExpired).length;
 const captured=eligible.filter(profile=>metrics[profile.id]?.followers!=null&&!metrics[profile.id]?.followersLabel&&!isSuspicious(profile));

 return <section className="white-panel ad-inventory">
  <div className="ad-inventory-head"><div><h2><Users size={21}/>Todos os perfis do Studio</h2><p>Filtre os acessos mLabs expirados, selecione as contas, capture seguidores pela extensão e adicione-as ao anúncio. A captura percorre apenas os perfis escolhidos quando você usa o botão de seleção.</p><small className="ad-inventory-archive-help">Perfis com mLabs expirado podem continuar no anúncio. Arquivar é uma ação separada e reversível; o perfil sai das seleções ativas dos fluxos.</small></div><div className="ad-inventory-buttons"><button className="button secondary" onClick={onRefresh}><RefreshCw size={15}/>Atualizar dados</button><button className="button primary" disabled={active||!eligible.length} onClick={()=>onCapture(eligible)}><RefreshCw size={16}/>Capturar todos ({eligible.length})</button><button className="button secondary" disabled={active||!pending.length} onClick={()=>onCapture(pending)}>Capturar pendentes ({pending.length})</button><button className="button secondary ad-archive-all" disabled={active||archiving||!inactive.length} onClick={()=>onArchive(inactive.map(profile=>profile.id))}><Archive size={15}/>{archiving?'Arquivando…':`Arquivar sem leitura (${inactive.length})`}</button>{active&&<button className="button secondary" onClick={onStop}><Square size={14}/>Parar captura</button>}{batch?.status==='paused'&&<button className="button secondary" onClick={onContinue}>Continuar após login</button>}</div></div>
  <div className="ad-inventory-summary"><span><strong>{eligible.length}</strong> perfis</span><span><strong>{expiredCount}</strong> com mLabs expirado</span><span><strong>{captured.length}</strong> com seguidores salvos</span><span><strong>{captured.reduce((total,profile)=>total+(metrics[profile.id]?.followers||0),0).toLocaleString('pt-BR')}</strong> seguidores somados</span></div>
  {openMessage&&<p className="ad-open-mlabs-message" role="status">{openMessage}</p>}
  {batch&&<div className="ad-inventory-progress" role="status"><strong>{batch.status==='complete'?'Captura concluída':batch.status==='paused'?'Aguardando login ou verificação':`${Math.min(batch.current,batch.total)} de ${batch.total} perfis`}{batch.handle?` · @${batch.handle.replace(/^@/,'')}`:''}</strong><p>{batch.message}</p></div>}
  <div className="ad-inventory-filters"><label className="ad-picker-search"><Search size={16}/><input aria-label="Buscar em todos os perfis" placeholder="Buscar nome ou @" value={query} onChange={event=>setQuery(event.target.value)}/></label><label>Acesso mLabs<select value={accessFilter} onChange={event=>setAccessFilter(event.target.value as AccessFilter)}><option value="all">Todos os acessos</option><option value="expired">Expirados ({expiredCount})</option><option value="attention">Outras pendências</option><option value="active">Ativos</option><option value="unknown">Não conferidos</option></select></label><label>Seguidores<select value={order} onChange={event=>setOrder(event.target.value)}><option value="desc">Maior para menor</option><option value="asc">Menor para maior</option></select></label><label><input type="checkbox" checked={archived} onChange={event=>setArchived(event.target.checked)}/> Incluir arquivados</label></div>
  <div className="ad-inventory-selection"><label><input type="checkbox" checked={selectable.length>0&&selectable.every(profile=>selected.includes(profile.id))} disabled={!selectable.length} onChange={event=>setSelected(old=>event.target.checked?[...new Set([...old,...selectable.map(profile=>profile.id)])]:old.filter(id=>!selectable.some(profile=>profile.id===id)))}/> Selecionar exibidos</label><span>{rows.length} exibidos · {selectedIds.length} selecionados</span><button type="button" className="button secondary" disabled={!rows.some(isExpired)} onClick={()=>setSelected(old=>[...new Set([...old,...rows.filter(isExpired).map(profile=>profile.id)])])}>Selecionar expirados exibidos</button><button type="button" className="button secondary" disabled={active||!selectedProfiles.length} onClick={()=>onCapture(selectedProfiles)}><RefreshCw size={14}/>Capturar seguidores selecionados</button><button type="button" className="button secondary ad-archive-all" disabled={active||archiving||!selectedExpiredIds.length} onClick={()=>onArchiveExpired(selectedExpiredIds)}><Archive size={14}/>{archiving?'Arquivando…':`Arquivar expirados selecionados (${selectedExpiredIds.length})`}</button><button className="button primary" disabled={!selectedIds.length} onClick={()=>{onAdd(selectedIds);setSelected([]);}}><Plus size={15}/>Adicionar selecionados ao anúncio</button></div>
  <div className="ad-inventory-scroll"><table><thead><tr><th>Selecionar</th><th>Perfil</th><th>Acesso mLabs</th><th>Seguidores</th><th>Preço</th><th>Última leitura</th></tr></thead><tbody>{rows.map(profile=>{
   const metric=metrics[profile.id];
   const added=included.includes(profile.id);
   const approximate=Boolean(metric?.followersLabel)&&metric.captureStatus!=='ok';
    const suspicious=isSuspicious(profile);
    const exact=metric?.followers!=null&&!approximate&&!suspicious;
   const unread=!profile.archived&&metric?.captureStatus==='missing';
   const kind=accessKind(profile);
   return <tr key={profile.id}>
    <td><input type="checkbox" aria-label={`Selecionar ${profile.handle} para anúncio`} checked={added||selected.includes(profile.id)} disabled={added} onChange={event=>setSelected(old=>event.target.checked?[...old,profile.id]:old.filter(id=>id!==profile.id))}/></td>
    <td><div className="ad-inventory-profile">{profile.avatar?<img loading="lazy" src={'/api/ads/avatar/'+encodeURIComponent(profile.id)} alt=""/>:<span>{profile.name.slice(0,1)}</span>}<div><strong>{profile.name}</strong><a href={'https://www.instagram.com/'+encodeURIComponent(profile.handle.replace(/^@/,''))+'/'} target="_blank" rel="noreferrer">{profile.handle}<ExternalLink size={12}/></a><small>{added?'Já está no anúncio':profile.archived?'Arquivado':''}</small></div><button type="button" className="ad-open-mlabs" title={profile.archived?'Desarquive o perfil para abrir o navegador mLabs':'Abrir navegador mLabs de '+profile.handle} aria-label={'Abrir mLabs de '+profile.handle} disabled={!!openingMlabs||profile.archived} onClick={()=>void openMlabs(profile)}>{openingMlabs===profile.id?<RefreshCw size={13} className="spin"/>:<ExternalLink size={13}/>}<span>{openingMlabs===profile.id?'Abrindo…':'Abrir mLabs'}</span></button></div></td>
    <td><span className={`ad-mlabs-status ${kind}`}>{accessLabel(profile)}</span>{getMlabsAccessIssue(profile,accessStatus).reason&&kind!=='active'&&kind!=='unknown'&&<small className="ad-inventory-warning">{getMlabsAccessIssue(profile,accessStatus).reason}</small>}{kind==='expired'&&!profile.archived&&<button type="button" className="ad-archive-profile" disabled={active||archiving} onClick={()=>onArchiveExpired([profile.id])}><Archive size={12}/>{archiving?'Arquivando…':'Arquivar dos fluxos ativos'}</button>}</td>
    <td><strong title={exact?`${metric!.followers!.toLocaleString('pt-BR')} seguidores exatos`:approximate?'Contagem aproximada exibida pelo Instagram':undefined}>{suspicious?'Repetir captura':approximate?metric!.followersLabel:count(metric?.followers)}</strong>{suspicious&&<small className="ad-inventory-warning">Número 0/1 descartado como leitura suspeita</small>}{approximate&&<small className="ad-inventory-warning">Aproximado · informe o preço manualmente</small>}{metric?.captureStatus==='needs_attention'&&<small className="ad-inventory-warning">Leitura suspeita · capture novamente</small>}{metric?.captureMessage&&<small className="ad-inventory-warning">{metric.captureMessage}</small>}{metric?.captureStatus==='missing'&&<small className="ad-inventory-warning">Última tentativa sem leitura</small>}{unread&&<button type="button" className="ad-archive-profile" disabled={active||archiving} onClick={()=>onArchive([profile.id])}><Archive size={12}/>{archiving?'Arquivando…':'Arquivar sem leitura'}</button>}</td>
    <td>{approximate?'Preço manual':exact&&price(String(metric!.followers))?`R$ ${price(String(metric!.followers))}`:'—'}</td>
    <td>{metric?.capturedAt?<time dateTime={metric.capturedAt}>{new Date(metric.capturedAt).toLocaleString('pt-BR')}</time>:<small>Ainda sem leitura salva</small>}</td>
   </tr>;
  })}</tbody></table>{!rows.length&&<p>Nenhum perfil encontrado neste filtro.</p>}</div>
  <p>Os números ficam salvos automaticamente. O Instagram pode pedir login ou verificação durante a captura; resolva na aba da extensão e continue.</p>
 </section>;
}
