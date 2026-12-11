import type {BasketLabProfile, BasketLabVideo} from './ExploreBasketLab';
import {resolveProfileTopic,scoreProfileTopicTitle,topicSearchQueries} from './profile-topic-radar';
import {planLongReels} from './reel-segment-planner';
import {radarQueryBatch,searchQueryVariants} from './radar-profile-memory';

export type GeneratedBasket = {
  profile: string;
  handle: string;
  name: string;
  videos: BasketLabVideo[];
  updatedAt: number;
};

export type GeneratedLot = {
  id: string;
  title: string;
  description: string;
  asset: string;
  profiles: number;
  videos: number;
};

export type GeneratedEntry = {lot: GeneratedLot; baskets: GeneratedBasket[]; searchRound?:number; perProfile?:number};
export type AutomaticSelectionMode = 'otherDays' | 'noSelectedDay' | 'noSchedulePeriod';

export const GENERATED_KEY = 'wallace-generated-batches-v1';
export const BASKET_STORAGE_KEY = 'wallace-explore-cestas-lab-v1';
const MAX_GENERATED_VIDEOS = 10;
const CALENDAR_FRESH_MS = 30 * 60 * 1000;

type CalendarProfile = {id?: string; name?: string; handle?: string; archived?: boolean};
type ScheduleMeta = {status?: string; start_day?: string; end_day?: string; synced_at?: string};
type CalendarBatch = {
  handle?: string;
  status?: string;
  publish_mode?: string;
  publish_at?: string | null;
  items?: Array<{status?: string | null} | null>;
};
export type AutomaticCalendar = {
  profiles?: CalendarProfile[];
  batches?: CalendarBatch[];
  external_schedule?: Array<{handle?: string; day?: string; count?: number}>;
  schedule_sync?: Record<string, ScheduleMeta>;
};

type StorageWriter = Pick<Storage, 'setItem'>;

export function readGenerated(): GeneratedEntry[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(GENERATED_KEY) || '[]');
    return Array.isArray(value)
      ? value.filter((entry): entry is GeneratedEntry =>
          !!entry && typeof entry === 'object' &&
          !!(entry as GeneratedEntry).lot &&
          Array.isArray((entry as GeneratedEntry).baskets),
        ).slice(0, 25)
      : [];
  } catch {
    return [];
  }
}

export function storeGenerated(entry: GeneratedEntry) {
  const previous = readGenerated().filter(item => item.lot.id !== entry.lot.id);
  localStorage.setItem(GENERATED_KEY, JSON.stringify([entry, ...previous].slice(0, 25)));
}

function day(date: Date) {
  return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, '0'), String(date.getDate()).padStart(2, '0')].join('-');
}

export function afterDays(count: number) {
  const date = new Date();
  date.setDate(date.getDate() + count);
  return day(date);
}

const normalizeText = (value: string) => (value || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const normalizeHandle = (value: unknown) => '@' + String(value || '').replace(/^@/, '').trim().toLowerCase();
const isDay = (value: unknown): value is string => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);

/** Parses schedule slots without ever calling slice on null or another non-string value. */
function publishSlots(publishAt: unknown) {
  let slots: unknown = publishAt;
  if (typeof publishAt === 'string') {
    try {
      slots = JSON.parse(publishAt || '[]');
    } catch {
      return [];
    }
  }
  if (!Array.isArray(slots)) return [];
  return slots
    .flatMap((value, index) => {
      if (typeof value !== 'string' || value.length < 10) return [];
      const date = value.slice(0, 10);
      return isDay(date) ? [{date, index}] : [];
    });
}

export function publishDays(publishAt: unknown): string[] {
  return publishSlots(publishAt).map(slot => slot.date);
}

const queryMap: Record<string, string> = {
  usurpadoracenas: 'Paola Bracho A Usurpadora', resenhafilhopai: 'pai e filho comedia',
  unicamentevoze: 'voz de arrepiar cantando', reviewdaxopee: 'achadinhos shopee',
  modaxopeesize: 'moda plus size shopee', perolasleonardo: 'Leonardo cantor engraçado',
  saidadotrampo: 'humor trabalho CLT', cerebroemfolga1: 'memes humor aleatorio',
  zorratotalcorex: 'Zorra Total', univehenrydanger: 'Henry Danger',
  forumcarminha: 'Carminha Avenida Brasil', novelacarminha: 'Carminha Avenida Brasil',
  leilacenasx: 'Leila Vale Tudo', mariadobairromp4: 'Maria do Bairro',
  novelasbahianas: 'novela Gabriela Bahia', impurosemcena: 'Impuros serie',
  impurosfacto: 'Impuros serie', nascimentocenas: 'Capitao Nascimento',
  lauracardosocenasx: 'Laura Cardoso novela', coronelsemimi2026: 'Coronel Jesuino',
};
const ignoredQueryTerms = new Set([
  'reels', 'cena', 'cenas', 'novela', 'serie', 'videos', 'video', 'comedia', 'humor',
  'melhores', 'melhor', 'canta', 'cantando', 'brasil', 'das', 'dos', 'com', 'uma', 'para',
]);

function queryFor(profile: {handle: string; name?: string}) {
  const knownQueries=topicSearchQueries(profile);
  if(knownQueries.length)return knownQueries[0];
  const handle = normalizeHandle(profile.handle).slice(1);
  if (queryMap[handle]) return queryMap[handle];
  const name = (profile.name || handle).replace(/\d/g, ' ').replace(/\b(reels|cenas|mp4|index|2026|tv)\b/gi, ' ').trim();
  return name.length >= 4 ? name : handle.replace(/reels|cenas|mp4|20\d\d|tv/g, ' ').trim();
}

/** Additional related searches when a topic has fewer than ten eligible clips. */
const radarVariations: Record<string, string[]> = {
  usurpadoracenas: ['Paola Bracho', 'A Usurpadora', 'Paulina Usurpadora'],
  resenhafilhopai: ['pai e filho engraçado', 'resenha pai filho', 'comédia pai e filho'],
  unicamentevoze: ['voz impressionante', 'vozes incríveis cantando', 'cantores voz incrível'],
  reviewdaxopee: ['review produtos Shopee', 'achados Shopee', 'testando produtos Shopee'],
  modaxopeesize: ['looks plus size', 'moda plus size', 'roupas plus size'],
  perolasleonardo: ['Leonardo cantor', 'Leonardo entrevistas engra?adas', 'Leonardo sertanejo'],
  saidadotrampo: ['humor CLT', 'memes trabalho', 'volta do trabalho engraçado'],
  cerebroemfolga1: ['memes engraçados', 'humor aleatório', 'piadas engra?adas'],
  zorratotalcorex: ['Zorra Total cenas', 'Zorra Total humor', 'Lady Kate Zorra'],
  univehenrydanger: ['Henry Danger dublado', 'Henry Danger cenas', 'Kid Danger'],
  forumcarminha: ['Carminha Avenida Brasil', 'Carminha Nina', 'Carminha cenas'],
  novelacarminha: ['Carminha Avenida Brasil', 'Carminha novela', 'Nina e Carminha'],
  leilacenasx: ['Leila Vale Tudo', 'Leila novela Vale Tudo', 'Leila e Marco Aurelio'],
  mariadobairromp4: ['Maria do Bairro novela', 'Maria do Bairro Soraya', 'Maria do Bairro cenas'],
  novelasbahianas: ['Gabriela 2012', 'Gabriela novela Bahia', 'Gabriela Nacib'],
  impurosemcena: ['Impuros serie', 'Impuros Evandro', 'Impuros Gilmar'],
  impurosfacto: ['Impuros serie', 'Impuros Evandro', 'Impuros Gilmar'],
  nascimentocenas: ['Capitao Nascimento', 'Tropa de Elite', 'Nascimento Tropa de Elite'],
  lauracardosocenasx: ['Laura Cardoso novelas', 'Laura Cardoso cenas'],
  coronelsemimi2026: ['Coronel Jesuino Gabriela', 'Coronel Jesuino', 'Jesuíno Gabriela'],
};
const RADAR_ROUNDS_PER_PROFILE = 5;
const RADAR_MAX_PROFILE_ATTEMPTS = 30;
function manualQueriesFor(profileHandle: string, input: string): string[] {
  if (!input || input.length > 5000) return [];
  const result: string[] = [];
  for (const line of input.split(/\r?\n/)) {
    const match = line.match(/^\s*@?([\w.]+)\s*[:=]\s*(.+)$/);
    if (!match || normalizeHandle(match[1]) !== normalizeHandle(profileHandle)) continue;
    result.push(...match[2].split(/[,;]/g).map(q => q.trim()).filter(Boolean));
  }
  return result.slice(0, 4);
}
export function radarQueries(profile: {handle: string; name?: string}, extraKeywords = ''): string[] {
  const handle = normalizeHandle(profile.handle).slice(1);
  const primary = queryFor(profile);
  const known=topicSearchQueries(profile);
  const fallback=known.length?[]:radarVariations[handle]||[
    primary.replace(/\b(reels|videos|cenas)\b/gi,'').trim(),
    primary+' cenas',
  ];
  const all = [primary,...manualQueriesFor(profile.handle, extraKeywords),
    ...topicSearchQueries(profile).slice(1), ...fallback];
  const seen = new Set<string>();
  const result: string[] = [];
  for (const term of all) {
    const query = term.trim().replace(/\s+/g, ' ').slice(0, 100);
    const normalized = normalizeText(query);
    if (query.length < 3 || seen.has(normalized)) continue;
    seen.add(normalized); result.push(query);
    if (result.length >= RADAR_ROUNDS_PER_PROFILE) break;
  }
  return result;
}
function isRelevant(title: string, query: string) {
  const terms = normalizeText(query).split(/[^a-z0-9]+/).filter(term => term.length >= 4 && !ignoredQueryTerms.has(term));
  return terms.some(term => normalizeText(title).includes(term));
}
/** Explicit user-entered keywords for yet-unmapped niches must match visible
 * evidence in the video's title. Generic Kwai search results are not enough. */
export function manualKeywordScore(title: string, keyword: string): number {
  const terms=[...new Set(normalizeText(keyword).split(/[^a-z0-9]+/).filter(term=>term.length>=4&&!ignoredQueryTerms.has(term)))];
  if(!terms.length)return 0;
  const haystack=normalizeText(title);
  const hits=terms.filter(term=>new RegExp('(?:^|[^a-z0-9])'+term+'(?:$|[^a-z0-9])').test(haystack)).length;
  return hits>=Math.min(2,terms.length)?6:0;
}

function confirmedStatus(value: unknown) {
  const status = String(value || '').toLocaleLowerCase();
  return status.includes('agendado na mlabs') || status.includes('conferido por você');
}

function ignoredReservationStatus(value: unknown) {
  const status = String(value || '').toLocaleLowerCase();
  return status === 'falhou' || status === 'cancelado' || status === 'cancelada';
}

function addDay(days: Map<string, Set<string>>, date: string, profileHandle: string) {
  if (!isDay(date) || normalizeHandle(profileHandle) === '@') return;
  const handles = days.get(date) || new Set<string>();
  handles.add(normalizeHandle(profileHandle));
  days.set(date, handles);
}

function profileScheduleMaps(calendar: AutomaticCalendar, startDay: string, endDay: string) {
  const confirmedDays = new Map<string, Set<string>>();
  const reservedDays = new Map<string, Set<string>>();
  const syncByHandle = new Map(
    Object.entries(calendar.schedule_sync || {}).map(([profileHandle, meta]) => [normalizeHandle(profileHandle), meta]),
  );

  for (const external of Array.isArray(calendar.external_schedule) ? calendar.external_schedule : []) {
    const date = external?.day || '';
    const handle = normalizeHandle(external?.handle);
    const sync = syncByHandle.get(handle);
    const count = Number(external?.count || 0);
    if (count <= 0 || date < startDay || date > endDay || sync?.status !== 'ok' ||
        !sync.start_day || !sync.end_day || date < sync.start_day || date > sync.end_day) continue;
    addDay(confirmedDays, date, handle);
    addDay(reservedDays, date, handle);
  }

  for (const batch of Array.isArray(calendar.batches) ? calendar.batches : []) {
    if (batch?.publish_mode !== 'scheduled' || String(batch.status || '').toLocaleLowerCase() === 'falhou') continue;
    const slots = publishSlots(batch.publish_at);
    const handle = normalizeHandle(batch.handle);
    const items = Array.isArray(batch.items) ? batch.items : [];
    slots.forEach(({date, index}) => {
      if (date < startDay || date > endDay) return;
      const status = items[index]?.status ?? batch.status;
      if (ignoredReservationStatus(status)) return;
      addDay(reservedDays, date, handle);
      if (confirmedStatus(status)) addDay(confirmedDays, date, handle);
    });
  }
  return {confirmedDays, reservedDays, syncByHandle};
}

function hasReservation(
  maps: ReturnType<typeof profileScheduleMaps>,
  profileHandle: string,
  date: string,
) {
  const handle = normalizeHandle(profileHandle);
  return maps.confirmedDays.get(date)?.has(handle) === true || maps.reservedDays.get(date)?.has(handle) === true;
}

function hasFreshCoverage(meta: ScheduleMeta | undefined, startDay: string, endDay: string, now: number) {
  if (meta?.status !== 'ok' || !meta.synced_at || !meta.start_day || !meta.end_day ||
      meta.start_day > startDay || meta.end_day < endDay) return false;
  const syncedAt = new Date(meta.synced_at).getTime();
  const age = now - syncedAt;
  return Number.isFinite(age) && age >= 0 && age <= CALENDAR_FRESH_MS;
}

export function eligibleProfiles(args: {
  mode: AutomaticSelectionMode;
  selectedDay: string;
  until: string;
  profiles: BasketLabProfile[];
  calendar: AutomaticCalendar;
  excludeProfiles: Set<string>;
  now?: number;
}) {
  const now = args.now ?? Date.now();
  const rangeMaps = profileScheduleMaps(args.calendar, args.selectedDay, args.until);
  const calendarProfiles = Array.isArray(args.calendar.profiles) ? args.calendar.profiles : [];
  const knownProfiles = new Map(args.profiles.filter(profile => !profile.archived).map(profile => [profile.id, profile]));

  return calendarProfiles.flatMap(calendarProfile => {
    const id = calendarProfile?.id || '';
    const profile = knownProfiles.get(id);
    const profileHandle = profile?.handle || calendarProfile?.handle || '';
    if (!id || !profile || !profileHandle || args.excludeProfiles.has(id) || calendarProfile.archived) return [];
    const sync = rangeMaps.syncByHandle.get(normalizeHandle(profileHandle));
    if (!hasFreshCoverage(sync, args.selectedDay, args.until, now)) return [];

    const targetReserved = hasReservation(rangeMaps, profileHandle, args.selectedDay);
    const reservedInPeriod = [...rangeMaps.reservedDays.entries()].some(([date, handles]) =>
      date >= args.selectedDay && date <= args.until && handles.has(normalizeHandle(profileHandle)),
    ) || [...rangeMaps.confirmedDays.entries()].some(([date, handles]) =>
      date >= args.selectedDay && date <= args.until && handles.has(normalizeHandle(profileHandle)),
    );
    const reservedOtherDay = [...rangeMaps.reservedDays.entries()].some(([date, handles]) =>
      date >= args.selectedDay && date <= args.until && date !== args.selectedDay && handles.has(normalizeHandle(profileHandle)),
    ) || [...rangeMaps.confirmedDays.entries()].some(([date, handles]) =>
      date >= args.selectedDay && date <= args.until && date !== args.selectedDay && handles.has(normalizeHandle(profileHandle)),
    );

    const matches = args.mode === 'otherDays'
      ? !targetReserved && reservedOtherDay
      : args.mode === 'noSchedulePeriod'
        ? !reservedInPeriod
        : !targetReserved;
    return matches ? [{...profile, handle: profileHandle}] : [];
  }).sort((left, right) => left.handle.localeCompare(right.handle));
}

async function getJSON(url: string, signal: AbortSignal) {
  const response = await fetch(url, {credentials: 'same-origin', signal, cache: 'no-store'});
  const value = await response.json();
  if (!response.ok) throw Error(value.error || 'Falha ao consultar o Studio.');
  return value;
}

async function pause(signal: AbortSignal) {
  if (signal.aborted) throw Error('Busca cancelada.');
  await new Promise(resolve => setTimeout(resolve, 1200));
  if (signal.aborted) throw Error('Busca cancelada.');
}

async function searchClips(session: string, query: string, signal: AbortSignal): Promise<BasketLabVideo[]> {
  const response = await fetch('/api/explore/search', {
    method: 'POST', signal,
    headers: {'Content-Type': 'application/json', 'X-Wallace-App': '1'},
    body: JSON.stringify({session_id: session, query, mode: 'Palavra-chave', network: 'Kwai'}),
  });
  if (!response.ok) {
    const value = await response.json().catch(() => ({}));
    throw Error(value.error || 'A busca no Kwai não está disponível.');
  }
  for (let attempt = 0; attempt < 35; attempt++) {
    const state = await getJSON('/api/explore/session/' + encodeURIComponent(session), signal);
    if (!state.search_busy) {
      if (state.search_error) throw Error(state.search_error);
      return Array.isArray(state.videos) ? state.videos : [];
    }
    await pause(signal);
  }
  throw Error('A busca no Kwai demorou demais.');
}

// Keep real active tasks blocked, but do not treat historical review as running.
const blockingFlowStatuses=new Set([
 'aguardando download','baixando e preparando','renderizando','na fila de render',
 'na fila','baixando','pausado'
]);
export function activelyProducingProfiles(flows:Array<{status?:string;profile?:string}>):Set<string>{
 return new Set(flows.filter(f=>blockingFlowStatuses.has(normalizeText(f.status||'').trim()))
  .map(f=>f.profile).filter((id):id is string=>typeof id==='string'&&id.length>0));
}

export async function buildAutomatic(args: {
  mode: AutomaticSelectionMode;
  selectedDay: string;
  until: string;
  maxProfiles: number;
  perProfile: number;
  profiles: BasketLabProfile[];
  existingIds: Set<string>;
  excludeProfiles: Set<string>;
  signal: AbortSignal;
  onUpdate: (done: number, total: number, found: number, handle: string) => void;
  extraKeywords?: string;
  allowClipSegments?: boolean;
  /** Restrict radar to the exact profiles chosen in the Overview. */
  selectedProfileIds?: string[];
  /** User-editable niche phrase per selected profile, tried before curated queries. */
  preferredKeywords?: Record<string,string>;
  /** Unknown niches are considered only when the user supplies explicit words. */
  acceptManualTopics?: boolean;
  seedBaskets?: GeneratedBasket[];
  retryMissing?: boolean;
  /** Zero-based page of five distinct Kwai query terms already being explored. */
  searchRound?: number;
}): Promise<GeneratedEntry> {
  const tomorrow = afterDays(1);
  if (!isDay(args.selectedDay) || args.selectedDay < tomorrow || args.selectedDay > afterDays(90) ||
      !isDay(args.until) || args.until < args.selectedDay || args.until > afterDays(90)) {
    throw Error('Escolha datas válidas entre amanhã e os próximos 90 dias. O fim do período não pode vir antes da data escolhida.');
  }
  if (!Number.isInteger(args.maxProfiles) || args.maxProfiles < 1 ||
      !Number.isInteger(args.perProfile) || args.perProfile < 1 || args.perProfile > MAX_GENERATED_VIDEOS) {
    throw Error('Escolha ao menos um perfil e até 10 vídeos por perfil.');
  }
  if (!args.profiles.some(profile => !profile.archived)) {
    throw Error('Não há perfis ativos na operação para este lote. Ative os perfis que deseja usar e tente novamente.');
  }

  const [calendar, flow] = await Promise.all([
    getJSON('/api/mlabs/calendar', args.signal) as Promise<AutomaticCalendar>,
    getJSON('/api/onlypult-flow/state', args.signal),
  ]);
  const activeFlows=activelyProducingProfiles(Array.isArray(flow.flows)?flow.flows:[]);
  const excludedProfiles = new Set([...args.excludeProfiles, ...activeFlows]);
  const allEligible = eligibleProfiles({
    mode: args.mode, selectedDay: args.selectedDay, until: args.until,
    profiles: args.profiles, calendar, excludeProfiles: excludedProfiles,
  });
  const explicitIds=args.selectedProfileIds?.length
    ? [...new Set(args.selectedProfileIds)]:null;
  // Overview only prepares drafts: respect the exact selected IDs and the
  // upcoming day's existing reservations, but do not block keyword discovery
  // merely because the 30-minute mLabs synchronization expires. Publication
  // must still validate the real mLabs schedule before sending.
  const eligible=explicitIds
    ? explicitIds.flatMap(id=>{
      const profile=args.profiles.find(item=>item.id===id&&!item.archived);
      const calendarProfile=(calendar.profiles||[]).find(item=>item.id===id&&!item.archived);
      if(!profile||!calendarProfile||excludedProfiles.has(id))return [];
      if(hasReservation(profileScheduleMaps(calendar,args.selectedDay,args.until),
          profile.handle,args.selectedDay))return [];
      return [profile];
    })
    : allEligible;
  if(!eligible.length){
    const calendarProfiles=Array.isArray(calendar.profiles)?calendar.profiles:[];
    const configured=new Map(args.profiles.map(profile=>[profile.id,profile]));
    const usable=calendarProfiles.filter(profile=>configured.has(profile.id||'')&&!profile.archived);
    const notBusy=usable.filter(profile=>!excludedProfiles.has(profile.id||''));
    const syncMap=profileScheduleMaps(calendar,args.selectedDay,args.until).syncByHandle;
    const fresh=notBusy.filter(profile=>{
      const local=configured.get(profile.id||'');
      return hasFreshCoverage(syncMap.get(normalizeHandle(local?.handle||profile.handle||'')),
        args.selectedDay,args.until,Date.now());
    });
    const explanation=!usable.length
      ?'Nenhuma conta ativa coincide com a lista do Calendario mLabs.'
      :!notBusy.length
      ?'Todas as '+usable.length+' contas estao em producao ou pausa. Confira a Esteira.'
      :!fresh.length
      ?'As '+notBusy.length+' contas disponiveis estao sem sincronizacao OK recente (maximo 30 minutos) ou sem cobertura da data. Abra mLabs e sincronize a agenda das contas.'
      :'As '+fresh.length+' contas com agenda atualizada ja tem Reels reservados ou nao atendem ao filtro. Tente outra data ou modo.';
    throw Error('Nenhum perfil elegivel: '+explanation+' Nenhuma producao foi iniciada.');
  }

  // Retry related keywords and additional eligible profiles to fill full baskets.
  const attempts = explicitIds?eligible:eligible.slice(0,Math.min(
    eligible.length,RADAR_MAX_PROFILE_ATTEMPTS,Math.max(args.maxProfiles*3,args.maxProfiles+8)));
  const seedBaskets=new Map((args.seedBaskets||[]).map(basket=>[basket.profile,basket]));
  // Keep the IDs of all prior saved clips reserved across every selected
  // account, while retaining each account's own seed references verbatim.
  const usedIds = new Set(args.existingIds);
  const result: GeneratedBasket[] = [];
  const partial: GeneratedBasket[] = [];
  const perAccount = Math.min(MAX_GENERATED_VIDEOS, args.perProfile);
  const unknownTopics: string[] = [];
  for (let index = 0; index < attempts.length && result.length < args.maxProfiles; index++) {
    if (args.signal.aborted) throw Error('Busca cancelada.');
    const account = attempts[index];
    const seed=(seedBaskets.get(account.id)?.videos||[]).filter(video=>!!video.id).slice(0,perAccount);
    const existingSeed=new Set(seed.map(video=>video.id));
    if(seed.length===perAccount){
      result.push({profile:account.id,handle:account.handle,name:account.name||account.handle,
        videos:seed,updatedAt:Date.now()});
      for(const video of seed)usedIds.add(video.id);
      args.onUpdate(index+1,attempts.length,result.length,
        account.handle+' (mantido '+seed.length+'/'+perAccount+')');
      continue;
    }
    const missing=perAccount-seed.length;
    const topic = queryFor(account);
    const recognizedTopic=resolveProfileTopic(account);
    const manual=(args.preferredKeywords?.[account.id]||'').trim().slice(0,100);
    if(!recognizedTopic&&!(args.acceptManualTopics===true&&manual.length>=4)){
      unknownTopics.push(account.handle);
      args.onUpdate(index+1,attempts.length,result.length,account.handle+' (informe o nicho)');
      continue;
    }
    // Use the approved niche variations first when completing existing lots.
    // A misspelled display name must never dominate all five searches.
    const canonical=topicSearchQueries(account);
    const generic=searchQueryVariants(manual);
    const configured=radarQueries(account,args.extraKeywords);
    const searchRound=Math.max(0,Math.floor(args.searchRound??(args.retryMissing?1:0)));
    const queries=radarQueryBatch(generic,canonical,configured,searchRound,RADAR_ROUNDS_PER_PROFILE);
    if(!queries.length){
      if(seed.length){
        result.push({profile:account.id,handle:account.handle,name:account.name||account.handle,
          videos:seed,updatedAt:seedBaskets.get(account.id)?.updatedAt||Date.now()});
        for(const video of seed)usedIds.add(video.id);
      }
      args.onUpdate(index+1,attempts.length,result.length,
        account.handle+' (todas as palavras-chave disponíveis já foram testadas)');
      continue;
    }
    const found = new Map<string, {clip: BasketLabVideo; query: string; score: number}>();
    const longFound = new Map<string, {clip: BasketLabVideo; query: string; score: number}>();
    for (let round = 0; round < queries.length && found.size < missing; round++) {
      if (args.signal.aborted) throw Error('Busca cancelada.');
      const query = queries[round];
      args.onUpdate(index, attempts.length, result.length,
        account.handle+' - busca '+(round+1)+'/'+queries.length+
        ' - '+(found.size+seed.length)+'/'+perAccount+' videos - '+query);
      try {
        const clips = await searchClips(
          'autobasket_' + Date.now().toString(36) + '_' + index + '_' + round, query, args.signal);
        const before=found.size+longFound.size;
        let topicRejected=0;
        for (const clip of clips) {
          if (!clip || typeof clip.id !== 'string' || !clip.id ||
              (usedIds.has(clip.id)||existingSeed.has(clip.id)) || clip.id.length > 256 ||
              typeof clip.duration !== 'number' || !Number.isFinite(clip.duration) ||
              clip.duration <= 0 || clip.duration > 3600 ||
              typeof clip.url !== 'string' ||
              !/^https:\/\/(?:www\.)?kwai\.com\//i.test(clip.url) ||
              typeof clip.title !== 'string') continue;
          // Recognized series/character pages require genuine title evidence of their
          // canonical subject, not just a generic word from the Kwai search query.
          const memoryScore=args.acceptManualTopics===true
            ?Math.max(...manual.split(/[,;|\n]/).map(part=>manualKeywordScore(clip.title,part)),0):0;
          const topicScore=recognizedTopic
            ?Math.max(scoreProfileTopicTitle(account,clip.title),memoryScore)
            :(args.acceptManualTopics===true?memoryScore:
              (isRelevant(clip.title,topic)||isRelevant(clip.title,query)?2:0));
          if(topicScore<=0){topicRejected++;continue;}
          const score = topicScore + Math.log10(Math.max(0, clip.views || 0) + 1);
          const target=clip.duration<=60?found:(args.allowClipSegments===true?longFound:null);
          if(!target)continue;
          const previous=target.get(clip.id);
          if(!previous||score>previous.score)target.set(clip.id,{clip,query,score});
        }
        const accepted=found.size+longFound.size-before;
        args.onUpdate(index,attempts.length,result.length,
          account.handle+' - '+query+': '+clips.length+' resultados Kwai, '+
          accepted+' novos compativeis'+
          (topicRejected?' ('+topicRejected+' sem evidencias do nicho)':''));
      } catch (error) {
        if (args.signal.aborted) throw error;
        args.onUpdate(index,attempts.length,result.length,
          account.handle+' - erro de busca '+query+': '+
          (error instanceof Error?error.message:'indisponivel').slice(0,120));
      }
    }
    const chosen = [...found.values()].sort((a, b) =>
      b.score - a.score || (b.clip.views || 0) - (a.clip.views || 0)).slice(0, missing);
    const planned=chosen.length<missing && args.allowClipSegments===true
      ? planLongReels([...longFound.values()],missing-chosen.length,
        new Set([...usedIds,...existingSeed,...chosen.map(c=>c.clip.id)]))
      : [];
    if (seed.length || chosen.length || planned.length) {
      const now = Date.now();
      const videos: BasketLabVideo[] = [...seed,...chosen.map(({clip, query}) => ({
        id: clip.id, title: clip.title || 'Vídeo do Kwai', author: clip.author || '',
        views: typeof clip.views === 'number' ? clip.views : null,
        url: clip.url, duration: clip.duration, network: 'Kwai',
        query, searchMode: 'Palavra-chave', savedAt: now,
      }))];
      videos.push(...planned.map(video=>({...video,savedAt:now})));
      const basket: GeneratedBasket = {
        profile: account.id, handle: account.handle, name: account.name || account.handle,
        videos, updatedAt: now,
      };
      if (explicitIds || videos.length === perAccount) {
        result.push(basket);
        for (const video of videos) usedIds.add(video.id);
      } else {
        partial.push(basket);
      }
    }
    args.onUpdate(index + 1, attempts.length, result.length, account.handle);
  }
  // Keep partial searches for review only after trying alternative eligible accounts.
  if (!explicitIds && result.length < args.maxProfiles) {
    for (const basket of partial.sort((a, b) => b.videos.length - a.videos.length)) {
      if (result.length >= args.maxProfiles) break;
      const unique = basket.videos.filter(v => !usedIds.has(v.id));
      if (!unique.length) continue;
      result.push({...basket, videos: unique});
      for (const video of unique) usedIds.add(video.id);
    }
  }
  if (!result.length) throw Error('Nenhum video validado para os nichos reconhecidos. '+
    (unknownTopics.length?'Perfis sem nicho cadastrado: '+unknownTopics.slice(0,5).join(', ')+'. ':'')+
    'Confira os nomes dos perfis e as palavras-chave. Nenhuma Cesta foi criada.');
  const id = 'auto' + Date.now().toString(36);
  const count = result.reduce((total, basket) => total + basket.videos.length, 0);
  const target = args.maxProfiles * perAccount;
  const pendingCuts=result.reduce((total,basket)=>
    total+basket.videos.filter(video=>typeof video.clipStart==='number').length,0);
  const complete = result.length === args.maxProfiles && count === target &&
    result.every(basket => basket.videos.length === perAccount);
  const modeNames: Record<AutomaticSelectionMode, string> = {
    otherDays: 'com agenda em outros dias',
    noSelectedDay: 'sem reserva na data escolhida',
    noSchedulePeriod: 'sem agenda durante todo o período',
  };
  return {
    lot: {
      id,
      title: 'Lote automático · ' + args.selectedDay.split('-').reverse().join('/') +
        (args.until === args.selectedDay ? '' : ' a ' + args.until.split('-').reverse().join('/')),
      description: (complete ? (pendingCuts?'PLANEJADO: ':'COMPLETO: ')+count+'/'+target+' videos' :
        'INCOMPLETO: '+result.length+'/'+args.maxProfiles+' perfis, '+count+'/'+target+' videos') +
        (pendingCuts?' - '+pendingCuts+' cortes pendentes de validacao':'') +
        ' - '+modeNames[args.mode]+' - agenda mLabs deve ser conferida antes de publicar - revisao obrigatoria',
      asset: 'local:' + id,
      profiles: result.length,
      videos: count,
    },
    baskets: result,
    searchRound:Math.max(0,Math.floor(args.searchRound??(args.retryMissing?1:0))),
    perProfile:perAccount,
  };
}

/** Validates both local and catalog lots before they are imported into the browser's Cestas. */
export function validateImportedBaskets(
  payload: unknown,
  lot: Pick<GeneratedLot, 'profiles' | 'videos'>,
  profiles: BasketLabProfile[],
  now = Date.now(),
  maxVideosPerProfile = MAX_GENERATED_VIDEOS,
): GeneratedBasket[] {
  const baskets = payload && typeof payload === 'object' ? (payload as {baskets?: unknown}).baskets : null;
  if (!Array.isArray(baskets) || baskets.length < 1 || baskets.length !== lot.profiles) {
    throw Error('O número de perfis não corresponde ao lote.');
  }
  const total = baskets.reduce((sum, basket) => sum + (
    basket && typeof basket === 'object' && Array.isArray((basket as {videos?: unknown}).videos)
      ? (basket as {videos: unknown[]}).videos.length : 0
  ), 0);
  if (total !== lot.videos) throw Error('O número de vídeos não corresponde ao lote.');

  const imported: GeneratedBasket[] = [];
  const profileIds = new Set<string>();
  const videoIds = new Set<string>();
  for (const raw of baskets) {
    if (!raw || typeof raw !== 'object') throw Error('Uma cesta do lote é inválida.');
    const entry = raw as {profile?: unknown; handle?: unknown; name?: unknown; videos?: unknown};
    const profile = profiles.find(item => !item.archived && item.id === entry.profile &&
      normalizeHandle(item.handle) === normalizeHandle(entry.handle));
    if (!profile) throw Error('Há um perfil ausente ou inativo no lote: ' + String(entry.handle || 'desconhecido'));
    if (profileIds.has(profile.id)) throw Error('O lote contém um perfil repetido.');
    profileIds.add(profile.id);
    if (!Array.isArray(entry.videos) || !entry.videos.length || entry.videos.length > maxVideosPerProfile) {
      throw Error('A quantidade de vídeos do perfil ' + profile.handle + ' é inválida.');
    }

    const videos: BasketLabVideo[] = [];
    for (const rawVideo of entry.videos) {
      if (!rawVideo || typeof rawVideo !== 'object') throw Error('Há um vídeo inválido no perfil ' + profile.handle + '.');
      const video = rawVideo as Partial<BasketLabVideo>;
      if (typeof video.id !== 'string' || !video.id || video.id.length > 256 || videoIds.has(video.id) ||
          typeof video.url !== 'string' || !/^https:\/\/(?:www\.)?kwai\.com\//i.test(video.url) ||
          typeof video.duration !== 'number' || !Number.isFinite(video.duration) || video.duration <= 0 || video.duration > 60 ||
          // Old generated cut drafts inherited a missing network field from
          // Kwai search results. The source URL above is validated as Kwai,
          // so the imported reference can safely be normalized to 'Kwai'.
          (video.network != null && String(video.network).toLowerCase() !== 'kwai')) {
        throw Error('Link, duração ou ID inválido no perfil ' + profile.handle + '. Nenhum vídeo foi importado.');
      }
      const clipPlanned=video.clipStart!==undefined;
      if(clipPlanned){
        if(typeof video.clipStart!=='number'||!Number.isInteger(video.clipStart)||video.clipStart<0||
          typeof video.clipLength!=='number'||!Number.isInteger(video.clipLength)||
          video.clipLength<10||video.clipLength>58||
          video.duration!==video.clipLength||
          typeof video.sourceDuration!=='number'||!Number.isFinite(video.sourceDuration)||
          video.sourceDuration<=60||video.sourceDuration>3600||
          typeof video.clipSourceId!=='string'||video.clipSourceId.length>128||
          video.id!==video.clipSourceId+'__wsclip_'+String(video.clipStart)||
          video.clipStart+video.clipLength>video.sourceDuration+0.1)
          throw Error('Plano de recorte invalido para '+profile.handle+'.');
      }
      videoIds.add(video.id);
      videos.push({
        id: video.id, url: video.url, duration: video.duration, network: 'Kwai',
        title: typeof video.title === 'string' ? video.title : 'Vídeo do Kwai',
        author: typeof video.author === 'string' ? video.author : '',
        views: typeof video.views === 'number' && Number.isFinite(video.views) ? video.views : null,
        query: typeof video.query === 'string' ? video.query : '',
        searchMode: 'Palavra-chave', savedAt: now,
        ...(clipPlanned?{clipStart:video.clipStart,clipLength:video.clipLength,
          clipSourceId:video.clipSourceId,sourceDuration:video.sourceDuration}:{}),
      });
    }
    imported.push({profile: profile.id, handle: profile.handle, name: profile.name || profile.handle, videos, updatedAt: now});
  }
  return imported;
}

/** Returns the complete replacement and how many new videos it contains. */
export function replaceBasketDrafts(
  previous: GeneratedBasket[],
  incoming: GeneratedBasket[],
  replacePrevious: boolean,
) {
  const updated = replacePrevious ? [] : [...previous];
  let added = 0;
  for (const basket of incoming) {
    const index = updated.findIndex(item => item.profile === basket.profile);
    const old = index >= 0 ? updated[index] : undefined;
    const incomingIds = new Set(basket.videos.map(video => (video.network || 'Kwai').toLowerCase() + ':' + video.id));
    if (old?.videos.some(video => !incomingIds.has((video.network || 'Kwai').toLowerCase() + ':' + video.id))) {
      throw Error('A cesta de ' + basket.handle + ' contém outros vídeos. Confira antes de importar.');
    }
    const oldIds = new Set((old?.videos || []).map(video => (video.network || 'Kwai').toLowerCase() + ':' + video.id));
    const fresh = basket.videos.filter(video => !oldIds.has((video.network || 'Kwai').toLowerCase() + ':' + video.id));
    added += fresh.length;
    const next = {...basket, videos: [...(old?.videos || []), ...fresh]};
    if (index >= 0) updated[index] = next;
    else updated.push(next);
  }
  return {baskets: updated, added};
}

/** Saves the replacement only after its backup has been written successfully. */
export function persistBasketReplacement(
  storage: StorageWriter,
  previous: GeneratedBasket[],
  next: GeneratedBasket[],
  lotId: string,
  shouldBackup: boolean,
  now = Date.now(),
) {
  if (shouldBackup && previous.length) {
    storage.setItem('wallace-explore-cestas-lab-backup-' + now + '-' + lotId, JSON.stringify(previous));
  }
  storage.setItem(BASKET_STORAGE_KEY, JSON.stringify(next));
}
