export type ProductionProfile={id:string;production_active?:boolean};
export type ProductionOverrides=Record<string,boolean>;

const STORAGE_KEY='wallace-production-active-v1';
export const PRODUCTION_ACTIVE_EVENT='wallace-production-active-change';

export function readProductionOverrides():ProductionOverrides{
 try{
  const value:unknown=JSON.parse(localStorage.getItem(STORAGE_KEY)||'{}');
  return value&&typeof value==='object'&&!Array.isArray(value)?value as ProductionOverrides:{};
 }catch{return {}}
}

export function isProductionActive(profile:ProductionProfile,overrides:ProductionOverrides):boolean{
 return overrides[profile.id]??(profile.production_active!==false);
}

export function saveProductionOverride(profileId:string,active:boolean):ProductionOverrides{
 const next={...readProductionOverrides(),[profileId]:active};
 localStorage.setItem(STORAGE_KEY,JSON.stringify(next));
 window.dispatchEvent(new CustomEvent(PRODUCTION_ACTIVE_EVENT,{detail:next}));
 return next;
}
