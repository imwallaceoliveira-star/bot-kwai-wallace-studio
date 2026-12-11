/** Browser-only lot library housekeeping. Never alters backend production or media. */
export const LOT_ARCHIVE_KEY = 'wallace-studio-lots-archived-v1';
export const LOT_ORIGIN_KEY = 'wallace-studio-imported-lot-origin-v1';
type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
type BasketIds = {profile: string; ids: string[]};
type LotOrigin = {lotId: string; baskets: BasketIds[]; accepted: string[]};
export type ArchivedLot = {id: string; acceptedAt: number};
const validId = (s: unknown): s is string => typeof s === 'string' && /^[a-zA-Z0-9_-]{1,80}$/.test(s);
const validBasket = (x: BasketIds) => x && typeof x.profile === 'string' && x.profile.length > 0 &&
  Array.isArray(x.ids) && x.ids.length > 0 && x.ids.every(v => typeof v === 'string' && v.length > 0);
const normalize = (ids: string[]) => [...new Set(ids)].sort().join('\u001F');

export function readArchivedLots(storage: StorageLike): ArchivedLot[] {
 try {
  const parsed: unknown = JSON.parse(storage.getItem(LOT_ARCHIVE_KEY) || '[]');
  if (!Array.isArray(parsed)) return [];
  return parsed.filter((v): v is ArchivedLot => !!v && validId(v.id) && Number.isFinite(v.acceptedAt)).slice(-200);
 } catch {return []}
}
export function setArchivedLot(storage: StorageLike, id: string, archived = true): ArchivedLot[] {
 if (!validId(id)) throw Error('ID de lote invalido.');
 const current = readArchivedLots(storage).filter(x => x.id !== id);
 const next = archived ? [...current,{id, acceptedAt:Date.now()}] : current;
 storage.setItem(LOT_ARCHIVE_KEY, JSON.stringify(next.slice(-200)));
 return next;
}
// One-time reconciliation with verified flow records (13 Oct 2026).
// These two static lots have all 10 x 10 original source IDs accepted by
// the local production ledger. This changes only the browser's catalog view.
// A subsequent user restore is respected because the migration runs once.
const LEGACY_ARCHIVE_MIGRATION_KEY='wallace-lots-verified-legacy-20261013';
export function archiveVerifiedLegacyLotsOnce(storage: StorageLike): ArchivedLot[] {
 if(storage.getItem(LEGACY_ARCHIVE_MIGRATION_KEY)==='done')return readArchivedLots(storage);
 const ids=['lote1','lote2'];
 const current=readArchivedLots(storage);
 const present=new Set(current.map(x=>x.id));
 const next=[...current,...ids.filter(id=>!present.has(id)).map(id=>({id,acceptedAt:Date.now()}))].slice(-200);
 // Keep the ledger and migration marker in browser storage only.
 storage.setItem(LOT_ARCHIVE_KEY,JSON.stringify(next));
 storage.setItem(LEGACY_ARCHIVE_MIGRATION_KEY,'done');
 return next;
}

export function readImportedOrigin(storage: StorageLike): LotOrigin | null {
 try {
  const raw: unknown = JSON.parse(storage.getItem(LOT_ORIGIN_KEY) || 'null');
  if (!raw || typeof raw !== 'object') return null;
  const x = raw as Partial<LotOrigin>;
  if (!validId(x.lotId) || !Array.isArray(x.baskets) ||
      !x.baskets.length || !x.baskets.every(validBasket)) return null;
  return {lotId:x.lotId,baskets:x.baskets,accepted:Array.isArray(x.accepted)?
    x.accepted.filter(v => typeof v === 'string'):[]};
 } catch {return null}
}
export function rememberImportedLot(storage: StorageLike, lotId: string, baskets: BasketIds[]) {
 if (!validId(lotId) || !baskets.length || !baskets.every(validBasket)) throw Error('Dados invalidos do lote.');
 const origin: LotOrigin = {lotId,baskets,accepted:[]};
 storage.setItem(LOT_ORIGIN_KEY,JSON.stringify(origin));
}
/** Archive only when every original basket was accepted with its original IDs. */
export function recordAcceptedProduction(storage: StorageLike, submitted: BasketIds[]): string | null {
 const origin = readImportedOrigin(storage);
 if (!origin) return null;
 const accepted = new Set(origin.accepted);
 for (const entry of submitted) {
  const expected = origin.baskets.find(b => b.profile === entry.profile);
  if (expected && normalize(expected.ids) === normalize(entry.ids)) accepted.add(entry.profile);
 }
 const updated = {...origin,accepted:[...accepted]};
 storage.setItem(LOT_ORIGIN_KEY,JSON.stringify(updated));
 if (origin.baskets.every(b => accepted.has(b.profile))) {
  setArchivedLot(storage,origin.lotId);
  storage.removeItem(LOT_ORIGIN_KEY);
  return origin.lotId;
 }
 return null;
}
