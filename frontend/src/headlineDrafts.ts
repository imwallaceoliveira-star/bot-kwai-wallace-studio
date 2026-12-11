export type HeadlineDraftVideo={id:string;title:string;author:string;series?:string;profileId?:string;sourceId?:string;headline_override?:string};
export type HeadlineDraft={id:string;text:string};

const hooks=['OLHA ESSA CENA:','NINGUÉM ESPERAVA:','A REAÇÃO FOI TUDO:','E FOI AÍ QUE:','ESSA PARTE MUDOU TUDO:','O QUE ACONTECEU DEPOIS:','REPARA NO QUE ELE FEZ:','ELA NÃO DEIXOU PASSAR:','O FINAL DESSA CENA:','FOI AÍ QUE TUDO VIROU:','NINGUÉM VIU ISSO CHEGANDO:','ESSA RESPOSTA FOI DEMAIS:','A CARA DELE ENTREGOU TUDO:','OLHA A ATITUDE DELA:','ESSA CENA RENDEU:','O CLIMA MUDOU NA HORA:','ELE NÃO IMAGINAVA ISSO:','ELA DESCOBRIU A VERDADE:','A CENA QUE TODO MUNDO COMENTA:','E AGORA, O QUE VAI ACONTECER?'];

export const clampHeadline=(text:string,limit:number)=>{
 const clean=text.replace(/\s+/g,' ').trim();if(clean.length<=limit)return clean;
 const raw=clean.slice(0,Math.max(1,limit-1)),cut=raw.replace(/\s+\S*$/,'').trim();return(cut||raw.trim())+'…';
};

export function createUniqueHeadline(video:HeadlineDraftVideo,index:number,series:string,limit:number,variant=0,informal=true,used=new Set<string>()){
 const topic=video.series||series;
 let text='';
 for(let attempt=0;attempt<hooks.length;attempt++){
  const hook=hooks[(index+variant+attempt)%hooks.length];
  let subject=(video.title||'').replace(/[\r\n]+/g,' ').replace(/\s+/g,' ').trim();
  if(!subject||/^(vídeo|video)( do kwai)?$/i.test(subject))subject=topic.trim();
  subject=subject.replace(/^@/,'').replace(/\s+#\S+/g,'').trim();
  text=(subject?`${hook} ${subject}`:hook).toLocaleUpperCase('pt-BR');
  if(informal)text=text.replace(/\bVOCÊ\b/g,'VOSE').replace(/\bNÃO\b/g,'NAUM').replace(/\bQUE\b/g,'Q').replace(/\bTAMBÉM\b/g,'TAMBEIM').replace(/\bNINGUÉM\b/g,'NINGUEM').replace(/\bPORQUE\b/g,'PQ');
  text=clampHeadline(text,limit);
  if(!used.has(text.toLocaleLowerCase('pt-BR')))break;
 }
 if(used.has(text.toLocaleLowerCase('pt-BR'))){const suffix=` · CENA ${index+1}`;text=clampHeadline(text,Math.max(1,limit-suffix.length))+suffix;}
 return text;
}

export function createHeadlineDrafts(videos:HeadlineDraftVideo[],series:string,limit:number,variant=0,informal=true):HeadlineDraft[]{
 const used=new Set<string>();
 return videos.map((video,index)=>{
  const text=createUniqueHeadline(video,index,series,limit,variant,informal,used);
  used.add(text.toLocaleLowerCase('pt-BR'));
  return {id:video.id,text};
 });
}
