export type Award={from:number;to:number;prize:number};
export type Campaign={id:string;name:string;artist:string;song:string;officialUrl:string;songDuration:number|null;chorusStart:number;minSeconds:number;hashtags:string;mention:string;forbidden:string;nativeOnly:boolean;rulesConfirmed:boolean;awardType:'ranking'|'cpm';cpm:number|null;viewCap:number|null;levels:Award[]};
export type ClipSource='Kwai'|'Material da campanha'|'Meu arquivo'|'Editor de Reels';
export type ClipState='pendencia'|'qualificado'|'na ficha'|'postado';
export type ClipItem={id:string;campaignId:string;source:ClipSource;sourceName:string;videoPath:string;duration:number|null;headline:string;footer:string;caption:string;accountId:string;day:string;audioMutedVerified:boolean;officialAudioPlanned:boolean;audioAudiblePlanned:boolean;mentionFieldPlanned:boolean;noThirdPartyWatermark:boolean;rightsConfirmed:boolean;status:ClipState;views:number|null;reelUrl:string;fingerprint:string};
export type AccountSettings={limit:number|null};
export type AudioAB={id:string;campaignId:string;nativeUrl:string;embeddedUrl:string;nativeLinked:boolean|null;embeddedLinked:boolean|null;nativeCounted:boolean|null;embeddedCounted:boolean|null};
export type ClippingStore={campaigns:Campaign[];clips:ClipItem[];accountSettings:Record<string,AccountSettings>;audioTests:AudioAB[];rankPosition:number|null};
export const today=()=>{const d=new Date();return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')};
export const uid=()=>globalThis.crypto?.randomUUID?.()||String(Date.now());
export const ranks:Award[]=[{from:1,to:1,prize:200},{from:2,to:2,prize:125},{from:3,to:7,prize:50},{from:8,to:15,prize:25},{from:16,to:30,prize:10},{from:31,to:65,prize:5}];
export const defaultCampaign:Campaign={
 id:'cadeira-cativa',name:'Cadeira Cativa',artist:'Zé Neto & Cristiano',song:'Cadeira Cativa',
 officialUrl:'',songDuration:null,chorusStart:44,minSeconds:10,hashtags:'',mention:'@zenetoecristiano',
 forbidden:'@Clipei,#clipei,Clipei',nativeOnly:true,rulesConfirmed:false,awardType:'ranking',cpm:null,viewCap:null,levels:ranks};
export const initialStore=():ClippingStore=>({campaigns:[defaultCampaign],clips:[],accountSettings:{},audioTests:[],rankPosition:null});
export const loadClips=():ClippingStore=>{
 try{const input=JSON.parse(localStorage.getItem('wallace-clipadores-v2')||'null') as Partial<ClippingStore>|null;
  if(!input||!Array.isArray(input.campaigns)||!Array.isArray(input.clips))return initialStore();
  return {campaigns:input.campaigns,clips:input.clips,accountSettings:input.accountSettings||{},audioTests:Array.isArray(input.audioTests)?input.audioTests:[],rankPosition:typeof input.rankPosition==='number'?input.rankPosition:null};
 }catch{return initialStore()}
};
export type MlabsAccount={id:string;name:string;status:'connected'|'offline'};
export const clean=(s:string)=>s.trim().toLocaleLowerCase();
export const issueList=(clip:ClipItem,campaign:Campaign,accounts:MlabsAccount[],other:ClipItem[])=>{
 const issues:string[]=[];
 if(!clip.sourceName.trim()&&!clip.videoPath.trim())issues.push('Indique o vídeo ou arquivo de origem');
 if(clip.duration===null||!Number.isFinite(clip.duration)||clip.duration<campaign.minSeconds)issues.push('Duração mínima de '+campaign.minSeconds+' segundos');
 if(!campaign.rulesConfirmed)issues.push('Confirme as regras oficiais da campanha');
 if(!campaign.officialUrl.trim())issues.push('Informe o link do áudio oficial');
 if(!clip.officialAudioPlanned)issues.push('Confirme a escolha do áudio oficial no aplicativo');
 if(!clip.audioAudiblePlanned)issues.push('Confirme que o áudio oficial ficará claramente audível');
 if(!clip.audioMutedVerified)issues.push('Confirme que o MP4 exportado está sem áudio original');
 if(!clip.noThirdPartyWatermark)issues.push('Confirme que não há marca-d’água de outros aplicativos');
 if(!clip.rightsConfirmed)issues.push('Confirme a autorização de uso do conteúdo');
 if(!clip.mentionFieldPlanned)issues.push('Confirme a menção no campo Mencionar');
 if(!clip.caption.includes(campaign.mention))issues.push('Legenda precisa ter '+campaign.mention+' clicável');
 const tags=campaign.hashtags.split(/[\s,]+/).map(x=>x.trim()).filter(Boolean);
 if(!tags.length)issues.push('Configure a hashtag obrigatória da campanha');
 for(const tag of tags)if(!clip.caption.toLocaleLowerCase().includes(tag.toLocaleLowerCase()))issues.push('Falta hashtag '+tag);
 for(const forbidden of campaign.forbidden.split(',').map(x=>x.trim()).filter(Boolean))
  if(clip.caption.toLocaleLowerCase().includes(forbidden.toLocaleLowerCase()))issues.push('Legenda contém palavra proibida: '+forbidden);
 const connected=accounts.find(a=>a.id===clip.accountId);
 if(!connected||connected.status!=='connected')issues.push('Selecione conta realmente conectada na mLabs');
 if(other.some(c=>c.id!==clip.id&&!!clip.fingerprint&&c.fingerprint===clip.fingerprint&&c.status!=='pendencia'))issues.push('Conteúdo já associado a outro clipe');
 if(other.some(c=>c.id!==clip.id&&c.sourceName&&clip.sourceName&&clean(c.sourceName)===clean(clip.sourceName)&&c.status!=='pendencia'))issues.push('Mesmo arquivo já usado em outro clipe');
 return [...new Set(issues)];
};
export const payment=(campaign:Campaign,position:number|null,views:number|null)=>{
 if(campaign.awardType==='ranking'){
  if(position===null)return null;
  return campaign.levels.find(x=>position>=x.from&&position<=x.to)?.prize??0;
 }
 if(campaign.cpm===null||views===null)return null;
 return Math.round((Math.min(views,campaign.viewCap??views)/1000)*campaign.cpm*100)/100;
};
export const postingSheet=(clip:ClipItem,campaign:Campaign,account:string)=>[
 'CONTA: '+account,'VÍDEO: '+(clip.videoPath||clip.sourceName),
 'MÚSICA: '+campaign.artist+' — '+campaign.song+' (selecionar áudio OFICIAL no aplicativo)',
 'COMEÇAR ÁUDIO: '+String(Math.floor(campaign.chorusStart/60)).padStart(2,'0')+':'+String(campaign.chorusStart%60).padStart(2,'0')+' (refrão)',
 'ÁUDIO DO VÍDEO: confirmar MP4 MUTADO antes de publicar',
 'DURAÇÃO: '+(clip.duration??'indisponível')+' s',
 'MENÇÃO: '+campaign.mention+' no campo Mencionar E clicável na legenda',
 'PUBLICAR: '+clip.day,
 'LEGENDA:',clip.caption,'IMPORTANTE: Não incorporar MP3/áudio alternativo no MP4.'
].join('\n');
