import {useEffect,useRef} from 'react';

export default function MacCursor(){
 const dotRef=useRef<HTMLDivElement>(null);
 const ringRef=useRef<HTMLDivElement>(null);

 useEffect(()=>{
  if(window.matchMedia('(pointer: coarse)').matches)return;
  const pos={x:-100,y:-100};
  const ring={x:-100,y:-100};
  let raf=0,hovering=false,pressed=false;
  const onMove=(e:MouseEvent)=>{
   pos.x=e.clientX;pos.y=e.clientY;
   const t=e.target as HTMLElement|null;
   hovering=!!t?.closest("button,a,input,select,textarea,[role='button'],[data-cursor]");
  };
  const onDown=()=>{pressed=true};
  const onUp=()=>{pressed=false};
  const loop=()=>{
   ring.x+=(pos.x-ring.x)*.22;
   ring.y+=(pos.y-ring.y)*.22;
   if(dotRef.current)dotRef.current.style.transform=`translate3d(${pos.x}px,${pos.y}px,0)`;
   if(ringRef.current){
    ringRef.current.style.transform=`translate3d(${ring.x}px,${ring.y}px,0)`;
    ringRef.current.classList.toggle('hovering',hovering);
    ringRef.current.classList.toggle('pressed',pressed);
   }
   raf=requestAnimationFrame(loop);
  };
  window.addEventListener('mousemove',onMove,{passive:true});
  window.addEventListener('mousedown',onDown);
  window.addEventListener('mouseup',onUp);
  raf=requestAnimationFrame(loop);
  return()=>{window.removeEventListener('mousemove',onMove);window.removeEventListener('mousedown',onDown);window.removeEventListener('mouseup',onUp);cancelAnimationFrame(raf)};
 },[]);

 return <><div ref={ringRef} className="mac-cursor-ring"/><div ref={dotRef} className="mac-cursor-dot"/></>;
}
