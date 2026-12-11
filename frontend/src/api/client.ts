// Rede usada pela Visão geral. As demais telas mantêm seus fluxos atuais.
export type OverviewEditorState = {
  profiles?: Array<{id?: string; name?: string; handle?: string; count?: number; archived?: boolean; production_active?: boolean}>;
  render_queue?: Array<{id: string; profile: string; handle: string; count: number; status: string; results?: Array<{state: string}>}>;
};

export type OverviewMlabsItem = {id: string; status: string};
export type OverviewMlabsBatch = {
  id: string;
  handle: string;
  status: string;
  items: OverviewMlabsItem[];
  publish_mode?: string;
  publish_at?: string;
};
export type OverviewMlabsState = {
  batches?: OverviewMlabsBatch[];
  running_count?: number;
  running_batches?: string[];
  access_status?: Record<string, {profile_id?: string; platform?: 'instagram'|'facebook_page'; status?: string; message?: string; expires_on?: string; updated_at?: string}>;
};

export type OverviewCalendarState = {
  profiles?: Array<{id: string; name: string; handle: string; archived?: boolean; production_active?: boolean; expires_on?: string}>;
  confirmed_days?: Array<{day: string; handle: string}>;
  reserved_days?: Array<{day: string; handle: string}>;
  replenishment_day?: string;
  batches?: OverviewMlabsBatch[];
  running_batches?: string[];
  external_schedule?: Array<{handle: string; day: string; count: number; times?: string[]; synced_at?: string}>;
  schedule_sync?: Record<string, {status?: string; start_day?: string; end_day?: string; synced_at?: string; fresh?: boolean; covers_tomorrow?: boolean; error?: string}>;
  sync_all?: {running?: boolean; total?: number; completed?: number; succeeded?: number; failed?: number; automatic?: boolean; active_profiles?: Array<{handle:string;waiting?:boolean}>};
};

export type OverviewPerformanceState = {
  profiles?: Array<{handle: string; latest: {followers: number | null; status: string} | null}>;
};

export type OverviewProductionFlow = {
  id: string;
  profile: string;
  handle: string;
  count: number;
  created: number;
  status: string;
  completed?: number;
  failed?: number;
  error?: string;
};

export type OverviewSummary = {
  editor: OverviewEditorState | null;
  mlabs: OverviewMlabsState | null;
  calendar: OverviewCalendarState | null;
  performance: OverviewPerformanceState | null;
  production_flows?: OverviewProductionFlow[];
};

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T | null> {
  try {
    const response = await fetch(path, {headers: {'Accept': 'application/json'}, credentials: 'same-origin', signal});
    if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) return null;
    const data: unknown = await response.json();
    return data !== null && typeof data === 'object' && !Array.isArray(data) ? data as T : null;
  } catch {
    return null;
  }
}

export async function getOverviewSummary(signal?: AbortSignal) {
  return getJson<OverviewSummary>('/api/overview/state', signal);
}

export type MultiBatchCandidate = {id:string;title:string;author:string;views:number|null;duration:number|null;cover?:boolean;headline_override?:string};
export type MultiBatchRow = {
  profile:string;handle:string;name?:string;query:string;status:string;message:string;error?:string;
  found:number;selected_ids:string[];candidates:MultiBatchCandidate[];planned_slots:string[];planned_days:string[];
  included?:boolean;pipeline_status?:string;pipeline_message?:string;
};
export type MultiBatchPlan = {
  id:string;status:string;config:{days:number;cadence:'standard'|'daynight';started?:boolean;headlines_enabled?:boolean};
  rows:MultiBatchRow[];error:string;
};
export type MultiBatchSummary = {id:string;status:string;created:string;updated:string;started:boolean;profiles:number;videos:number;handles:string[]};

async function multiBatchRequest<T>(path:string,body?:unknown):Promise<T>{
  const response=await fetch(path,body===undefined?{headers:{Accept:'application/json'}}:{method:'POST',headers:{Accept:'application/json','Content-Type':'application/json','X-Wallace-App':'1'},body:JSON.stringify(body)});
  const contentType=response.headers.get('content-type')||'';
  if(!contentType.includes('application/json'))throw new Error('O Studio local não retornou dados JSON. Reabra o app pelo atalho Wallace App.');
  const value=await response.json();
  if(!response.ok)throw new Error(typeof value?.error==='string'?value.error:'Não foi possível concluir esta etapa.');
  return value as T;
}
export const getMultiBatch=(id:string)=>multiBatchRequest<MultiBatchPlan>('/api/multi-batch/'+encodeURIComponent(id));
export const getMultiBatchHistory=()=>multiBatchRequest<{plans:MultiBatchSummary[]}>('/api/multi-batch');
export type MultiBatchSearchFilters={
  max_duration_seconds:number;min_views:number;age_days:0|1|7|30;
  results_limit:20|50|100;sort:'views'|'published'|'likes';
};
export const createMultiBatch=(rows:Array<{profile:string;query:string}>,days:number,cadence:'standard'|'daynight',maxSizeMb:number,filters?:MultiBatchSearchFilters)=>multiBatchRequest<{id:string}>('/api/multi-batch/plan',{rows,days,cadence,max_size_mb:maxSizeMb,...filters});
export type MultiBatchHeadlines={enabled:boolean;items:Array<{profile:string;id:string;text:string}>};
export const saveMultiBatchHeadlines=(id:string,headlines:MultiBatchHeadlines)=>multiBatchRequest<MultiBatchPlan>(`/api/multi-batch/${encodeURIComponent(id)}/headlines`,headlines);
export const startMultiBatch=(id:string,profiles:string[],headlines?:MultiBatchHeadlines,edit_options?:{cutSegments:boolean;removeBorders:boolean;applyHeadline:boolean;applyTemplate:boolean})=>multiBatchRequest<MultiBatchPlan>(`/api/multi-batch/${encodeURIComponent(id)}/start`,{profiles,headlines,edit_options});
