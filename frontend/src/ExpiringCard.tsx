import {useEffect,useMemo,useState} from 'react';
import {CalendarDays,ChevronDown,Compass,Film,Library,Search,UsersRound,RefreshCw,Send,X} from 'lucide-react';
import type {OverviewCalendarState,OverviewProductionFlow} from './api/client';
import {isCalendarDateVerified} from './api/calendarCoverage';
import {getUnconfirmedPlannerProfiles,isPlannerProfileAutoEligible} from './api/plannerProfiles';
import {usePlannerTarget} from './api/plannerTarget';
import {pendingForDay,readRadarProduction,removeRadarProduction,RADAR_PRODUCTION_EVENT,type RadarProduction} from './radar-pending-queue';
import {readGenerated} from './auto-lot-generator';
import './expiring-card.css';

export type ExpiringCardProfile={id:string;name:string;handle:string;followers:number|null;niche?:string|null;expires_on?:string};
export type MissingTab='other'|'none'|'unconfirmed'|'review'|'ends'|'empty'|'pending'|'unverified'|'production';
type Action='search'|'recycle'|'calendar';
const norm=(v:string)=>'@'+String(v||'').replace(/^@/,'').trim().toLocaleLowerCase();
const day=(date:Date)=>date.getFullYear()+'-'+String(date.getMonth()+1).padStart(2,'0')+'-'+String(date.getDate()).padStart(2,'0');
const plus=(date:Date,n:number)=>new Date(date.getFullYear(),date.getMonth(),date.getDate()+n,12);
const parse=(value:string)=>{const [y,m,d]=value.split('-').map(Number);return new Date(y,m-1,d,12)};
const labelDate=(value:string)=>parse(value).toLocaleDateString('pt-BR',{day:'2-digit',month:'2-digit'});
type Classified=ExpiringCardProfile&{
 targetConfirmed:boolean;targetReserved:boolean;otherDays:string[];lastDay:string|null;verified:boolean;
 scheduleVerified:boolean;syncError:string|null;todayConfirmed:boolean;endsOnTarget:boolean;noneUpcoming:boolean;lastSync:string|null;expiresOn:string|null;expiresByTarget:boolean;
};

export default function ExpiringCard({profiles,calendar,confirmedDays,reservedDays,productionFlows,tab,setTab,onOpenCalendar,onOpenProduction,onProfileAction,onPrepare,onCollect,collectLabel='Buscar 10 vídeos por perfil'}:{
 profiles:ExpiringCardProfile[];
 calendar:OverviewCalendarState|null;
 confirmedDays:Map<string,Set<string>>;
 reservedDays:Map<string,Set<string>>;
  productionFlows:OverviewProductionFlow[];
 tab:MissingTab;setTab:(tab:MissingTab)=>void;
 onOpenCalendar:(handle?:string)=>void;
  onOpenProduction:(flow:OverviewProductionFlow)=>void;
 onProfileAction:(action:Action,profile:ExpiringCardProfile)=>void;
 onPrepare:(ids:string[],date:string)=>void;
 onCollect:(ids:string[],day:string,manualExploreOnly?:boolean)=>void;
 collectLabel?:string;
}){
 const today=day(new Date()), tomorrow=day(plus(new Date(),1));
 const lastDay=day(plus(new Date(),6));
 const [target,setTarget]=usePlannerTarget();
 const [visible,setVisible]=useState(6);
 const [pageOffset,setPageOffset]=useState(0);
 const [search,setSearch]=useState('');
 const [expanded,setExpanded]=useState(false);
 const [selected,setSelected]=useState<Set<string>>(new Set());
 const [selectionNotice,setSelectionNotice]=useState('');
 const [productionRows,setProductionRows]=useState<RadarProduction[]>(()=>readRadarProduction());
 const [verifiedOnly,setVerifiedOnly]=useState(false);
 const [niche,setNiche]=useState('');
 useEffect(()=>{setVisible(6);setPageOffset(0);setSelected(new Set());setSelectionNotice('')},[target]);
 useEffect(()=>{
  const refresh=()=>setProductionRows(readRadarProduction());
  const changed=(event:Event)=>{
   const rows=(event as CustomEvent<RadarProduction[]>).detail;
   setProductionRows(Array.isArray(rows)?rows:readRadarProduction());
  };
  window.addEventListener('storage',refresh);
  window.addEventListener(RADAR_PRODUCTION_EVENT,changed);
  return()=>{window.removeEventListener('storage',refresh);window.removeEventListener(RADAR_PRODUCTION_EVENT,changed)};
 },[]);
 const eligibleSync=calendar?.schedule_sync||{};
 const syncByHandle=new Map(Object.entries(eligibleSync).map(([h,meta])=>[norm(h),meta]));
 const registeredAccounts=profiles.filter(p=>syncByHandle.has(norm(p.handle)));
 const verifiedAccounts=registeredAccounts.filter(p=>{
  const m=syncByHandle.get(norm(p.handle));
  return isCalendarDateVerified(m,target);
 });
 const has=(days:Map<string,Set<string>>,handle:string,date:string)=>days.get(date)?.has(norm(handle))===true;
 const candidates=useMemo<Classified[]>(()=>{
  return profiles.map(profile=>{
   const handle=norm(profile.handle),m=syncByHandle.get(handle);
   const expiresOn=typeof profile.expires_on==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(profile.expires_on)?profile.expires_on:null;
   const futureDates=[...new Set([...confirmedDays.keys(),...reservedDays.keys()])]
    .filter(date=>date>=today&&(has(confirmedDays,handle,date)||has(reservedDays,handle,date))).sort();
   const occupied=futureDates;
   const other=occupied.filter(d=>d!==target);
   const scheduleVerified=isCalendarDateVerified(m,today);
   const verifiedThroughNextDay=isCalendarDateVerified(m,day(plus(parse(target),1)));
   return {...profile,
    targetConfirmed:has(confirmedDays,handle,target),targetReserved:has(reservedDays,handle,target),
    otherDays:other,lastDay:other.length?other[other.length-1]:null,
    verified:isCalendarDateVerified(m,target),
    scheduleVerified,syncError:m?.error||null,
    todayConfirmed:has(confirmedDays,handle,today),
    // The final *registered* scheduling day follows the selected date.
    // Only assert this when a fresh sync also covers the day after the target.
    endsOnTarget:(has(confirmedDays,handle,target)||has(reservedDays,handle,target))&&
      !occupied.some(date=>date>target)&&verifiedThroughNextDay,
    noneUpcoming:scheduleVerified&&occupied.length===0,
    lastSync:m?.synced_at||null,
    expiresOn,expiresByTarget:expiresOn!==null&&expiresOn<=target,
   };
  });
 },[profiles,confirmedDays,reservedDays,target,today,tomorrow,calendar]);

 const pendingRecords=pendingForDay(day(plus(parse(target),1)),new Set(profiles.map(p=>p.id)));
 const pendingIds=new Set(pendingRecords.map(p=>p.profile));
  const availableProduction=new Map(productionRows.filter(row=>profiles.some(profile=>profile.id===row.profile)).map(row=>[row.profile,row]));
  const activeProduction=new Map(productionFlows.filter(row=>profiles.some(profile=>profile.id===row.profile)).map(row=>[row.profile,row]));
  const blockedProductionIds=new Set(availableProduction.keys());
  const productionIds=new Set([...blockedProductionIds,...activeProduction.keys()]);
 const nextDayLabel=day(plus(parse(target),1)).split('-').reverse().join('/');
 const preparedIds=new Set(readGenerated()
  .filter(entry=>entry.lot.title.includes(nextDayLabel))
  .flatMap(entry=>entry.baskets.filter(b=>b.videos.length>=10).map(b=>b.profile)));
  // An accepted basket is visible in production activity, but is released for
  // calendar planning immediately; only legacy manual locks block selection.
  const availableCandidates=candidates.filter(p=>!blockedProductionIds.has(p.id));
  const plannerProfiles=getUnconfirmedPlannerProfiles(
   availableCandidates,target,eligibleSync,
   reservedDays.get(target)||new Set<string>(),confirmedDays.get(target)||new Set<string>(),
  );
  const matchesSituation=(profile:Classified,situation:MissingTab)=>{
   if(situation==='production')return productionIds.has(profile.id);
   if(situation==='unverified')return !profile.scheduleVerified;
   if(situation==='other')return !profile.targetReserved&&profile.otherDays.length>0;
   if(situation==='none')return profile.noneUpcoming;
   if(situation==='review')return profile.targetReserved&&!profile.targetConfirmed;
   if(situation==='ends')return profile.endsOnTarget;
   if(situation==='pending')return pendingIds.has(profile.id);
   if(situation==='empty')return !profile.todayConfirmed;
   return profile.verified&&!profile.targetReserved&&!profile.targetConfirmed;
  };
  const counts={
   other:candidates.filter(p=>matchesSituation(p,'other')).length,
   none:candidates.filter(p=>matchesSituation(p,'none')).length,
   unconfirmed:candidates.filter(p=>matchesSituation(p,'unconfirmed')).length,
   review:candidates.filter(p=>matchesSituation(p,'review')).length,
   ends:candidates.filter(p=>matchesSituation(p,'ends')).length,
   empty:candidates.filter(p=>matchesSituation(p,'empty')).length,
   pending:candidates.filter(p=>matchesSituation(p,'pending')).length,
   unverified:availableCandidates.filter(p=>matchesSituation(p,'unverified')).length,
   production:productionIds.size,
  };
  const availableCounts={
   other:availableCandidates.filter(p=>matchesSituation(p,'other')).length,
   none:availableCandidates.filter(p=>matchesSituation(p,'none')).length,
   unconfirmed:availableCandidates.filter(p=>matchesSituation(p,'unconfirmed')).length,
   review:availableCandidates.filter(p=>matchesSituation(p,'review')).length,
   ends:availableCandidates.filter(p=>matchesSituation(p,'ends')).length,
   empty:availableCandidates.filter(p=>matchesSituation(p,'empty')).length,
   pending:availableCandidates.filter(p=>matchesSituation(p,'pending')).length,
   unverified:candidates.filter(p=>matchesSituation(p,'unverified')).length,
  };
  const agendaMatchCount=tab==='production'?counts.production:tab==='unconfirmed'?availableCounts.unconfirmed:counts[tab];
  const productionMatchCount=tab==='production'||tab==='unverified'?0:agendaMatchCount-availableCounts[tab];
  const planableMatchCount=tab==='production'||tab==='unverified'?0:availableCounts[tab];
  const list=(tab==='unconfirmed'?plannerProfiles:candidates.filter(p=>matchesSituation(p,tab)))
    .filter(p=>tab==='production'||!blockedProductionIds.has(p.id))
   .filter(p=>tab==='production'||tab==='unverified'||!verifiedOnly||p.verified)
  .filter(p=>!niche||p.niche?.toLocaleLowerCase()===niche)
  .filter(p=>(p.name+' '+p.handle).toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()))
  .sort((a,b)=>tab==='unconfirmed'?0:Number(pendingIds.has(b.id))-Number(pendingIds.has(a.id))||
   Number(preparedIds.has(a.id))-Number(preparedIds.has(b.id))||
   Number(b.verified)-Number(a.verified)||(b.lastDay||'').localeCompare(a.lastDay||'')||
   (b.followers??-1)-(a.followers??-1)||a.handle.localeCompare(b.handle));
 const shown=list.slice(pageOffset,pageOffset+visible);
 const selectedVisible=list.filter(p=>selected.has(p.id));
 const automaticEligible=list.filter(profile=>isPlannerProfileAutoEligible(profile,target));
 const selectableProfiles=tab==='unverified'?list:automaticEligible;
 const automaticallyExcluded= list.filter(profile=>profile.expiresByTarget).length;
 const firstTenIds=selectableProfiles.slice(0,10).map(profile=>profile.id);
 const firstTenSelected=firstTenIds.length>0&&firstTenIds.every(id=>selected.has(id));
 const allSelected=selectableProfiles.length>0&&selectableProfiles.every(profile=>selected.has(profile.id));
 const reset=()=>{setVisible(6);setPageOffset(0);setSelected(new Set());setSelectionNotice('')};
 const changeTab=(value:MissingTab)=>{setTab(value);reset()};
 const changeTarget=(value:string)=>{if(value>=today&&value<=lastDay){setTarget(value);reset()}};
 const selectFirstTen=()=>{
  const first=selectableProfiles.slice(0,10);
  setPageOffset(0);setVisible(Math.max(6,first.length));
  setSelected(new Set(first.map(profile=>profile.id)));
  const alreadyPrepared=first.filter(profile=>preparedIds.has(profile.id)).length;
  setSelectionNotice(alreadyPrepared
   ?alreadyPrepared+' perfil(is) entre os primeiros 10 já têm lote completo salvo para '+nextDayLabel+'. Confira a Biblioteca antes de criar outro.'
   :'');
 };
 const selectAll=()=>{
  setSelected(new Set(selectableProfiles.map(profile=>profile.id)));
  const preparedEligibleCount=selectableProfiles.filter(profile=>preparedIds.has(profile.id)).length;
  setSelectionNotice(preparedEligibleCount
   ?preparedEligibleCount+' perfil(is) selecionado(s) já têm lote completo salvo para '+nextDayLabel+'. Confira a Biblioteca antes de criar outro.'
   :'');
 };
 const availableNiches=[...new Set(profiles.map(p=>p.niche).filter((n):n is string=>typeof n==='string'&&!!n))].sort();
 const syncWarning=registeredAccounts.length>0&&verifiedAccounts.length<registeredAccounts.length;
 const syncProgress=calendar?.sync_all;

 const additionalFilters:{id:MissingTab;text:string}[]=[
  {id:'other',text:'Com Reels em outros dias'},
  {id:'none',text:'Sem agenda futura verificada'},
  {id:'review',text:'Aguardando confirmação'},
 ];
  const advancedSelected=tab!=='ends'&&tab!=='unconfirmed'&&tab!=='pending'&&tab!=='production'&&tab!=='unverified';
  const summary=tab==='production'?'Perfis que o Studio já aceitou para a fila de produção. Eles ficam fora da próxima seleção automática.':tab==='pending'?'Perfis incompletos de lotes anteriores, mantidos para o pr\u00f3ximo fluxo.':tab==='ends'
  ?'Este filtro mostra quem tem o último Reel em '+labelDate(target)+'. Os outros perfis do calendário continuam com agenda depois desse dia.'
  :tab==='unconfirmed'
   ?'A sincronização atual confirmou o período, mas não encontrou Reel em '+labelDate(target)+'.'
   :tab==='other'
    ?'Com Reels em outros dias, mas sem reserva em '+labelDate(target)+'.'
   :tab==='none'
    ?'Sem Reels futuros dentro do período coberto pela sincronização atual da mLabs.'
    :tab==='unverified'
     ?'Sem consulta de datas. Selecione perfis e abra as buscas no Explorar; isso não inicia publicação.'
     :'Há uma reserva para '+labelDate(target)+', mas falta confirmação.';
  const agendaBreakdown=tab==='production'
   ?counts.production+' perfil(is) já enviado(s) para produção.'
   :tab==='unverified'
    ?counts.unverified+' perfil(is) sem consulta de datas, disponíveis para busca manual no Explorar.'
   :agendaMatchCount+' perfil(is) nesta situação na agenda; '+productionMatchCount+' já estão na produção e '+planableMatchCount+' disponível(is) para planejar.';
 return <article id="overview-expiring" className="overview-panel overview-expiring expiring-v2 missing-reels coverage-simple">
  <div className="overview-panel-head coverage-simple-head">
   <div className="overview-panel-icon blue"><CalendarDays size={17}/></div>
   <div className="overview-panel-title"><h2>Planejar próximos Reels</h2><p>Veja a agenda ou envie buscas manuais para perfis ainda sem consulta.</p></div>
   <button className="overview-head-link" type="button" onClick={()=>onOpenCalendar()}><CalendarDays size={14}/> Calendário</button>
  </div>

  <div className="coverage-simple-top">
   <label className="coverage-simple-date">Verificar agenda até
    <input type="date" min={today} max={lastDay} value={target} onChange={e=>changeTarget(e.target.value)} aria-label="Data para verificar Reels"/>
   </label>
   <span className="coverage-simple-sync">{syncProgress?.running
    ?'Sincronizando '+(syncProgress.completed||0)+'/'+(syncProgress.total||registeredAccounts.length)+' · '+verifiedAccounts.length+' agendas válidas'
    :verifiedAccounts.length+'/'+registeredAccounts.length+' agendas verificadas'}</span>
  </div>
  {syncProgress?.running&&tab!=='unverified'
   ?<div className="coverage-simple-caution">{syncProgress.automatic?'Checagem automática da mLabs em andamento.':'Sincronização da mLabs em andamento.'} O progresso é salvo e o Calendário atualiza os resultados quando cada perfil termina.</div>
   :tab==='unverified'?<div className="coverage-simple-caution">Você não precisa sincronizar datas para esta etapa. Marque os perfis, revise as palavras-chave e envie as buscas ao Explorar.</div>
   :syncWarning&&<div className="coverage-simple-caution">Algumas agendas estão desatualizadas. A checagem automática vai atualizar os perfis vencidos; confira a mLabs antes de completar novos horários.</div>}

  <div className="coverage-simple-tabs" aria-label="Escolher situação dos perfis">
    <button type="button" className={tab==='ends'?'active':''} aria-pressed={tab==='ends'} onClick={()=>changeTab('ends')}>
     Último Reel nesta data <strong>{counts.ends}</strong>
   </button>
   <button type="button" className={tab==='unconfirmed'?'active':''} aria-pressed={tab==='unconfirmed'} onClick={()=>changeTab('unconfirmed')}>
    Sem Reels na data <strong>{availableCounts.unconfirmed}</strong>
   </button>
   {counts.pending>0&&<button type="button" className={tab==='pending'?'active':''}
     aria-pressed={tab==='pending'} onClick={()=>changeTab('pending')}>
     Pendentes de lotes <strong>{counts.pending}</strong>
    </button>}
   <button type="button" className={'coverage-simple-production-tab'+(tab==='production'?' active':'')}
     aria-pressed={tab==='production'} onClick={()=>changeTab('production')}>
    <Send size={13}/> Na produção <strong>{counts.production}</strong>
   </button>
   {counts.unverified>0&&<button type="button" className={'coverage-simple-unverified-tab'+(tab==='unverified'?' active':'')}
     aria-pressed={tab==='unverified'} onClick={()=>changeTab('unverified')}>
    Sem consulta <strong>{counts.unverified}</strong>
   </button>}
   <label className={'coverage-simple-extra'+(advancedSelected?' active':'')}>
    <span className="sr-only">Mais situações</span>
    <select aria-label="Outros filtros de cobertura" value={advancedSelected?tab:''} onChange={event=>{if(event.target.value)changeTab(event.target.value as MissingTab)}}>
     <option value="">Outros filtros</option>
     {additionalFilters.map(option=><option key={option.id} value={option.id}>{option.text} ({counts[option.id]})</option>)}
    </select>
    <ChevronDown size={13}/>
   </label>
  </div>

  <div className="coverage-simple-summary">
    <div className="coverage-simple-count"><strong>{list.length}</strong><span>{list.length===1?'perfil encontrado':'perfis encontrados'}</span><small>{summary}</small><small className="coverage-simple-breakdown">{agendaBreakdown}</small></div>
    {tab!=='production'&&<div className="coverage-simple-bulk-actions" aria-label="Seleção rápida de perfis">
    <button type="button" className="coverage-simple-select" aria-pressed={firstTenSelected} disabled={!selectableProfiles.length} onClick={selectFirstTen}>
     <UsersRound size={15}/> 10 primeiros
    </button>
    <button type="button" className="coverage-simple-select all" aria-pressed={allSelected} disabled={!selectableProfiles.length} onClick={selectAll}>
     <UsersRound size={15}/> {tab==='unverified'?'Todos listados':'Todos elegíveis'} <span>{selectableProfiles.length}</span>
    </button>
    </div>}
  </div>
  {automaticallyExcluded>0&&<div className="coverage-simple-caution" role="status">
   {automaticallyExcluded} perfil(is) com vencimento até {labelDate(target)} fica(m) fora da seleção automática. Você pode marcá-los manualmente se quiser.
  </div>}

  <div className="coverage-simple-tools">
   <button type="button" className={expanded?'active':''} onClick={()=>setExpanded(value=>!value)}><Search size={14}/>{expanded?'Fechar filtros':'Pesquisar ou filtrar'}<ChevronDown size={13}/></button>
   {(search||niche||verifiedOnly)&&<button type="button" className="coverage-simple-reset" onClick={()=>{setSearch('');setNiche('');setVerifiedOnly(false);reset()}}><RefreshCw size={13}/> Limpar</button>}
  </div>
  {expanded&&<div className="coverage-simple-filters">
   <input value={search} onChange={event=>{setSearch(event.target.value);reset()}} placeholder="Buscar @ ou nome do perfil" aria-label="Buscar perfil"/>
   <select value={niche} onChange={event=>{setNiche(event.target.value);reset()}} disabled={!availableNiches.length} aria-label="Filtrar por nicho">
    <option value="">Todos os nichos</option>
    {availableNiches.map(value=><option key={value} value={value}>{value}</option>)}
   </select>
   <label><input type="checkbox" checked={verifiedOnly} onChange={event=>{setVerifiedOnly(event.target.checked);reset()}}/> Somente agendas verificadas</label>
  </div>}

  {list.length===0
   ?<div className="coverage-simple-empty"><CalendarDays size={22}/><strong>{tab==='production'?'Nenhum fluxo ativo na produção':profiles.length?'Nenhum perfil nesta situação':'Aguardando carregar as agendas'}</strong><span>{tab==='production'?'Cestas aceitas pela Esteira aparecem aqui enquanto baixam ou renderizam; o perfil continua disponível para planejar.':profiles.length?'Tente outra data ou escolha outro filtro.':'Confira a conexão com o Calendário mLabs.'}</span></div>
   :<div className="coverage-simple-list">
    {shown.map(profile=>{
     const checked=selected.has(profile.id);
       const production=availableProduction.get(profile.id);
       const flow=activeProduction.get(profile.id);
       const situation=tab==='production'&&flow
         ?flow.status+' · '+flow.count+' vídeo(s)'+(flow.completed?` · ${flow.completed} renderizado(s)`:'' )
         :tab==='production'&&production
          ?'Enviado em '+new Date(production.submittedAt).toLocaleDateString('pt-BR',{day:'2-digit',month:'2-digit'})+' · '+production.videos+' vídeo(s)'
        :tab==='unverified'?profile.syncError?'Falha ao sincronizar: '+profile.syncError.slice(0,100):profile.lastSync?'Última sincronização desatualizada':'Agenda ainda não sincronizada'
        :tab==='ends'?'último Reel: '+labelDate(target)
       :tab==='unconfirmed'?'Sem agendamento em '+labelDate(target)
       :tab==='review'?'Reserva aguardando confirmação'
       :tab==='none'?'Sem agenda no período conferido'
       :tab==='pending'?'Busca incompleta ? continuar'
       :'Livre em '+labelDate(target);
     return <div className={'coverage-simple-row'+(checked?' selected':'')} key={profile.id}>
       {tab==='production'
        ?<div className="coverage-simple-identity">
          <span className="overview-avatar">{profile.handle.replace(/^@/,'').slice(0,2).toUpperCase()}</span>
          <span className="coverage-simple-name"><strong>{profile.name}</strong><small>{profile.handle}</small></span>
         </div>
        :<label className="coverage-simple-identity">
          <input type="checkbox" checked={checked} aria-label={'Selecionar '+profile.handle} onChange={()=>{setSelectionNotice('');setSelected(current=>{
           const next=new Set(current);
           if(next.has(profile.id))next.delete(profile.id);
           else next.add(profile.id);
           return next;
          })}}/>
          <span className="overview-avatar">{profile.handle.replace(/^@/,'').slice(0,2).toUpperCase()}</span>
          <span className="coverage-simple-name"><strong>{profile.name}</strong><small>{profile.handle}</small></span>
         </label>}
      <div className="coverage-simple-situation">
       <strong>{situation}</strong>
       <small className={tab==='production'?'production':tab==='unverified'?'unverified':profile.verified?'verified':'unverified'} title={profile.lastSync?'última leitura: '+profile.lastSync.replace('T',' ').slice(0,16):''}>
         {tab==='production'?'Aceito pela produção':tab==='unverified'?'Sem consulta necessária':profile.verified?'Agenda verificada':'Conferir sincronização'}
       </small>
       {profile.expiresByTarget&&profile.expiresOn&&<small className="expiry">Vence em {labelDate(profile.expiresOn)} · seleção manual</small>}
      </div>
       <div className="coverage-simple-actions">
         {tab==='production'&&flow?<button type="button" className="coverage-simple-search" onClick={()=>onOpenProduction(flow)}>{/render/i.test(flow.status)?'Abrir Editor':'Ver Downloads'}</button>:tab==='production'?<button type="button" className="coverage-simple-release" title="Remove só o aviso do Planejar; não cancela nem altera a produção" onClick={()=>{
         if(window.confirm('Liberar '+profile.handle+' para aparecer novamente no Planejar próximos Reels? Isso remove somente o aviso do Planejar e não interrompe a produção atual.'))setProductionRows(removeRadarProduction(profile.id));
        }}><X size={13}/> Liberar perfil</button>:tab==='unverified'?<button type="button" className="coverage-simple-search" onClick={()=>onCollect([profile.id],target,true)}><Compass size={14}/> Buscar no Explorar</button>:<>
        <button type="button" className="coverage-simple-search" onClick={()=>onProfileAction('search',profile)}><Compass size={14}/> Buscar vídeos</button>
       <details className="coverage-simple-more">
        <summary aria-label={'Outras ações para '+profile.handle}>Mais <ChevronDown size={13}/></summary>
        <div className="coverage-simple-menu">
         <button type="button" onClick={()=>onProfileAction('recycle',profile)}><Library size={14}/> Reciclar vídeos</button>
         <button type="button" onClick={()=>onPrepare([profile.id],target)}><Film size={14}/> Criar lote</button>
         <button type="button" onClick={()=>onProfileAction('calendar',profile)}><CalendarDays size={14}/> Ver agenda</button>
        </div>
       </details>
        </>}
      </div>
     </div>;
    })}
   </div>}

  <div className="overview-panel-foot coverage-simple-footer">
   <span>Exibindo {shown.length?pageOffset+1:0}–{pageOffset+shown.length} de {list.length} perfis</span>
   <div>
    {pageOffset>0&&<button type="button" onClick={()=>{setPageOffset(value=>Math.max(0,value-10));setVisible(10);setSelected(new Set())}}>← Anteriores</button>}
    {pageOffset+visible<list.length&&<button type="button" onClick={()=>setVisible(value=>Math.min(value+10,list.length-pageOffset))}>Mostrar mais</button>}
    <button type="button" onClick={()=>onOpenCalendar()}>Ver todas as agendas</button>
   </div>
  </div>
   {tab!=='production'&&selectedVisible.length>0&&<div className="coverage-simple-selected" role="region" aria-label="Perfis selecionados para produção">
   <strong>{selectedVisible.length} {selectedVisible.length===1?'perfil selecionado':'perfis selecionados'} <small>• seleção sem limite</small></strong>
   {selectionNotice&&<span className="coverage-simple-selection-notice" role="status">{selectionNotice}</span>}
   <button className="coverage-simple-search" type="button" onClick={()=>onCollect(selectedVisible.map(p=>p.id),target,tab==='unverified')}><Search size={15}/> {tab==='unverified'?'Editar palavras-chave e enviar ao Explorar':collectLabel} ({selectedVisible.length})</button>
   {tab!=='unverified'&&<button type="button" className="coverage-simple-outline" onClick={()=>onPrepare(selectedVisible.map(p=>p.id),target)}><Film size={14}/> Criar lote</button>}
   <button type="button" className="coverage-simple-clear" onClick={()=>setSelected(new Set())}>Limpar</button>
  </div>}
 </article>;
}
