export type MlabsAccessRecord={
 profile_id?:string;
 status?:string;
 message?:string;
 expires_on?:string;
 platform?:'instagram'|'facebook_page';
};

export type MlabsAccessMap=Record<string,MlabsAccessRecord|undefined>;

export type MlabsAccessIssue={blocked:boolean;reason:string};

const normalizeHandle=(value:string)=>String(value||'').replace(/^@/,'').trim().toLocaleLowerCase();
const accessRecordFor=(profile:{id?:string;handle?:string},accessStatus?:MlabsAccessMap)=>{
 const wanted=normalizeHandle(profile.handle||'');
 const entries=Object.entries(accessStatus||{});
 return entries.find(([key])=>normalizeHandle(key)===wanted)?.[1]||
  entries.find(([,item])=>!!profile.id&&item?.profile_id===profile.id)?.[1];
};
const todayKey=()=>{
 const today=new Date();
 return today.getFullYear()+'-'+String(today.getMonth()+1).padStart(2,'0')+'-'+String(today.getDate()).padStart(2,'0');
};

/** Keep scheduling selectors consistent with the access rules used by MlabsPanel/backend. */
export function getMlabsAccessIssue(
 profile:{id?:string;handle?:string;expires_on?:string|null},
 accessStatus?:MlabsAccessMap,
):MlabsAccessIssue{
 const meta=accessRecordFor(profile,accessStatus);
 const expiry=String(meta?.expires_on||profile.expires_on||'').slice(0,10);
 const message=String(meta?.message||'');
 const normalizedMessage=message.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase();
 const status=String(meta?.status||'').toLocaleLowerCase();
 const socialNetworksExpired=normalizedMessage.includes('redes sociais')&&normalizedMessage.includes('expirad');
 if(/^\d{4}-\d{2}-\d{2}$/.test(expiry)&&expiry<todayKey()){
  const [year,month,day]=expiry.split('-');
  return {blocked:true,reason:`Validade mLabs expirada em ${day}/${month}/${year}`};
 }
 if(status==='expired'&&!(expiry&&expiry>=todayKey()&&!socialNetworksExpired)){
  return {blocked:true,reason:message||'Acesso mLabs expirado · reconexão necessária'};
 }
 if(status==='reconnect'||status==='login_required'){
  return {blocked:true,reason:message|| (status==='reconnect'?'Reconexão mLabs necessária':'Login mLabs necessário')};
 }
 return {blocked:false,reason:''};
}
