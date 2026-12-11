/** Pure, local plan for independent <=55s portions of on-topic long media.
 * Planning does not mean the segments have already been downloaded or rendered.
 */
import type {BasketLabVideo} from './ExploreBasketLab';

export type LongReelCandidate = {
  clip: BasketLabVideo;
  query: string;
  score: number;
};
export type PlannedReel = BasketLabVideo;

/** Round robin across different sources before cutting more from the same one. */
export function planLongReels(
  candidates: LongReelCandidate[],
  count: number,
  existingIds: Set<string>,
): PlannedReel[] {
  if (!Number.isInteger(count) || count<1 || count>10) return [];
  const sources=candidates
   .filter(x=>typeof x.clip.id==='string' && x.clip.id.length>0 && x.clip.id.length<=128 &&
     !x.clip.id.includes('__wsclip_') && !existingIds.has(x.clip.id) &&
     typeof x.clip.duration==='number' && Number.isFinite(x.clip.duration) &&
     x.clip.duration>60 && x.clip.duration<=3600 &&
     typeof x.clip.url==='string' && /^https:\/\/(?:www\.)?kwai\.com\//i.test(x.clip.url))
   .sort((a,b)=>b.score-a.score || (b.clip.views||0)-(a.clip.views||0))
   .slice(0,20);
  const usedSources=new Set<string>();
  const unique=sources.filter(x=>{
   if(usedSources.has(x.clip.id))return false;
   usedSources.add(x.clip.id);return true;
  });
  const nextStarts=new Map(unique.map(x=>[x.clip.id,0]));
  const planned:PlannedReel[]=[];
  let progress=true;
  while(planned.length<count && progress){
   progress=false;
   for(const source of unique){
    if(planned.length>=count)break;
    const clip=source.clip;
    const start=nextStarts.get(clip.id)||0;
    const available=(clip.duration||0)-start;
    if(available<12)continue;
    const duration=Math.min(55,Math.floor(available-0.2));
    if(duration<10)continue;
    const id=clip.id+'__wsclip_'+String(start);
    nextStarts.set(clip.id,start+55);
    progress=true;
    if(existingIds.has(id))continue;
    planned.push({
      ...clip,id,title:clip.title,network:'Kwai',
      duration,sourceDuration:clip.duration!,
      clipSourceId:clip.id,clipStart:start,clipLength:duration,
      query:source.query,searchMode:'Palavra-chave',savedAt:Date.now(),
    });
    progress=true;
   }
  }
  return planned;
}
