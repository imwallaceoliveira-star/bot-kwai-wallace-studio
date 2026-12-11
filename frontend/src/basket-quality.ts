import type {BasketLabVideo} from './ExploreBasketLab';
import {resolveProfileTopic,scoreProfileTopicTitle} from './profile-topic-radar';

export type BasketQualityVideo = {
  video: BasketLabVideo;
  reasons: string[];
};
export type BasketQualityBasket = {
  profile: string;
  handle: string;
  problems: BasketQualityVideo[];
};
type BasketLike = {profile: string; handle: string; name?: string; videos: BasketLabVideo[]};

// Generic humor/mystery/shops are intentionally not treated like named shows or characters.
const strictContentIds=new Set([
 'impuros','oclone','imperio','mariafatima','leila','tropadeelite','cro',
 'paraisotropical','reacher','saidebaixo','sintonia','carminha','gabriela',
 'jesuino','bibiperigosa','usurpadora','henrydanger','teenwolf','zorra',
 'lauracardoso','quemamacuida'
]);
const keyOf=(v:BasketLabVideo)=>String(v.network||'Kwai').toLowerCase()+':'+v.id;

/** Conservative QA: titles without evidence need human review, not deletion. */
export function qualityApprovalKey(profile:string,video:BasketLabVideo):string{
 return profile+'|'+keyOf(video)+'|'+String(video.title||'');
}
/** A duration override applies only to this profile, video identity, and measured duration. */
export function durationApprovalKey(profile:string,video:BasketLabVideo):string{
 return profile+'|'+keyOf(video)+'|'+String(video.duration);
}
export function reviewBasketQuality(
 basket:BasketLike,
 approved=new Set<string>(),
 acceptedLongVideos=new Set<string>(),
):BasketQualityBasket{
 const seen=new Set<string>();
 const topic=resolveProfileTopic({handle:basket.handle,name:basket.name});
 const problems:BasketQualityVideo[]=[];
 for(const video of basket.videos){
  const reasons:string[]=[];
  const key=keyOf(video);
  if(seen.has(key))reasons.push('Video duplicado');
  seen.add(key);
  if(typeof video.duration!=='number'||!Number.isFinite(video.duration)||video.duration<=0)
   reasons.push('Duracao nao verificada');
  else if(video.duration>60&&!acceptedLongVideos.has(durationApprovalKey(basket.profile,video)))
   reasons.push('Acima de 60 segundos');
  if(!video.id||typeof video.url!=='string'||!/^https:\/\//i.test(video.url))
   reasons.push('Link nao validado');
  if(topic&&strictContentIds.has(topic.id)&&!approved.has(qualityApprovalKey(basket.profile,video))&&
    scoreProfileTopicTitle({handle:basket.handle,name:basket.name},String(video.title||''))<=0)
   reasons.push('Assunto nao confirmado: '+topic.label);
  if(reasons.length)problems.push({video,reasons});
 }
 return {profile:basket.profile,handle:basket.handle,problems};
}
export function reviewBasketsQuality(
 baskets:BasketLike[],
 approved=new Set<string>(),
 acceptedLongVideos=new Set<string>(),
){
 return baskets.map(b=>reviewBasketQuality(b,approved,acceptedLongVideos)).filter(item=>item.problems.length>0);
}
