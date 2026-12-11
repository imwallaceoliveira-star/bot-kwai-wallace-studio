/** Dynamic per-profile topics. Never require editing the niche rule source. */
export const PROFILE_SEARCH_MEMORY_KEY='wallace-radar-profile-search-v1';
export type SearchProfile={id:string;handle:string;name?:string|null;niche?:string|null};
type MemoryEntry={handle:string;subject:string;updatedAt:number};
type MemoryMap=Record<string,MemoryEntry>;
const space=(v:string)=>v.replace(/\s+/g,' ').trim();
const normalize=(v:string)=>space(v.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase());
const ignored=new Set(['reels','reel','cenas','cena','videos','video','mp4','tv','oficial','brasil',
 'br','cn','2026','2025','2024','2012','index','page','perfil','central','fan','fans','momentos',
 'cortes','clips','clip','edits','cenasx','seriebr','top','cenasbr']);
export function subjectFromProfile(profile:SearchProfile):string{
 const niche=space(String(profile.niche||''));if(niche.length>=4)return niche.slice(0,100);
 const name=space(String(profile.name||'').replace(/([a-z?-?])([A-Z?-?])/g,'$1 $2')
   .replace(/[\d_./-]+/g,' ').split(/\s+/).filter(t=>!ignored.has(normalize(t))).join(' '));
 if(name.length>=4)return name.slice(0,100);
 const handle=String(profile.handle||'').replace(/^@/,'').replace(/([a-z])([A-Z])/g,'$1 $2')
  .replace(/\d/g,' ').replace(/_/g,' ').replace(
   /(?:reels|reel|cenas|cena|clips|mp4|videos|video|central|tv|oficial|index|br|x)$/gi,' ');
 return space(handle).slice(0,100);
}
export function readProfileSearchMemory():MemoryMap{
 try{
  const raw:unknown=JSON.parse(localStorage.getItem(PROFILE_SEARCH_MEMORY_KEY)||'{}');
  if(!raw||typeof raw!=='object'||Array.isArray(raw))return {};
  return Object.fromEntries(Object.entries(raw).filter(([id,v])=>{
   const item=v as Partial<MemoryEntry>|null;
   return !!id&&!!item&&typeof item.subject==='string'&&item.subject.length<=200;
  })) as MemoryMap;
 }catch{return {}}
}
export function getProfileSearchTerm(profile:SearchProfile,curated=''):string{
 const saved=readProfileSearchMemory()[profile.id];
 return saved&&saved.handle.toLowerCase()===profile.handle.toLowerCase()
  ?saved.subject:curated||subjectFromProfile(profile);
}
export function saveProfileSearchTerms(rows:SearchProfile[],terms:Record<string,string>):void{
 const previous=readProfileSearchMemory();
 for(const profile of rows){
  const raw=space(terms[profile.id]||'').slice(0,100);
  if(raw.length<4)continue;
  previous[profile.id]={handle:profile.handle,subject:raw,updatedAt:Date.now()};
 }
 localStorage.setItem(PROFILE_SEARCH_MEMORY_KEY,JSON.stringify(previous));
}
export function searchQueryVariants(phrase:string):string[]{
 const parts=phrase.split(/[,;\n|]/).map(space).filter(x=>x.length>=3);
 const base=parts[0]||'';
 const result=[...parts,base+' cenas',base+' melhores momentos',base+' novela',base+' serie',
  base+' cenas completas',base+' melhores cenas',base+' capitulos completos',base+' capitulo dublado',
  base+' novela completa',base+' personagens',base+' cenas novela',base+' episodios',
  base+' episodios completos',base+' parte 1'];
 return [...new Map(result.filter(x=>x.length>=3).map(x=>[normalize(x),x.slice(0,100)])).values()].slice(0,15);
}

/** Returns a stable, non-overlapping query page for an additional search pass. */
export function searchQueryBatch(queryPools:string[][],round:number,batchSize=5):string[]{
 const candidates:string[]=[];
 const maxLength=Math.max(0,...queryPools.map(pool=>pool.length));
 for(let index=0;index<maxLength;index++){
  for(const pool of queryPools){if(pool[index])candidates.push(pool[index])}
 }
 const unique=[...new Map(candidates.filter(query=>typeof query==='string'&&query.trim().length>=3)
  .map(query=>[normalize(query),space(query).slice(0,100)])).values()];
 const page=Math.max(0,Math.floor(Number.isFinite(round)?round:0));
 const size=Math.max(1,Math.floor(Number.isFinite(batchSize)?batchSize:5));
 return unique.slice(page*size,(page+1)*size);
}

/** Keeps the original two passes, then advances through unseen niche terms. */
export function radarQueryBatch(generic:string[],canonical:string[],configured:string[],round:number,batchSize=5):string[]{
 const size=Math.max(1,Math.floor(Number.isFinite(batchSize)?batchSize:5));
 const unique=(queries:string[])=>[...new Map(queries.filter(query=>typeof query==='string'&&query.trim().length>=3)
  .map(query=>[normalize(query),space(query).slice(0,100)])).values()];
 const first=unique(generic).slice(0,size);
 const firstIds=new Set(first.map(normalize));
 const second=unique([...canonical.slice().reverse(),...generic.slice(size),...configured])
  .filter(query=>!firstIds.has(normalize(query))).slice(0,size);
 const usedIds=new Set([...first,...second].map(normalize));
 const later=unique([...generic.slice(size),...canonical,...configured])
  .filter(query=>!usedIds.has(normalize(query)));
 const page=Math.max(0,Math.floor(Number.isFinite(round)?round:0));
 if(page===0)return first;
 if(page===1)return second;
 return searchQueryBatch([later],page-2,size);
}
