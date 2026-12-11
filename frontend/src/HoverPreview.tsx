import {useEffect,useState} from 'react';
export default function HoverPreview({id,active}:{id:string;active:boolean}){
 const [ready,setReady]=useState(false),[failed,setFailed]=useState(false);
 const youtubeId=id.startsWith('youtube_')?id.slice('youtube_'.length):'';
 useEffect(()=>{setReady(false);setFailed(false);if(!active)return;const t=setTimeout(()=>setReady(true),450);return()=>clearTimeout(t)},[active,id]);
 useEffect(()=>{if(!active||!ready||!youtubeId)return;const t=setTimeout(()=>setReady(false),7500);return()=>clearTimeout(t)},[active,ready,id,youtubeId]);
 if(!active||!ready)return null;
 if(failed)return <span className="hover-note">Prévia indisponível</span>;
 if(youtubeId)return <iframe className="hover-video youtube-hover-preview" src={`https://www.youtube-nocookie.com/embed/${encodeURIComponent(youtubeId)}?autoplay=1&mute=1&controls=0&playsinline=1&rel=0&loop=1&playlist=${encodeURIComponent(youtubeId)}`} title="Prévia do YouTube Shorts" allow="autoplay; encrypted-media; picture-in-picture" referrerPolicy="strict-origin-when-cross-origin" onError={()=>setFailed(true)}/>;
 return <video className="hover-video" src={'/api/hover/'+encodeURIComponent(id)} autoPlay muted playsInline preload="none" onError={()=>setFailed(true)} onTimeUpdate={e=>{if(e.currentTarget.currentTime>=6)e.currentTarget.pause()}}/>;
}
