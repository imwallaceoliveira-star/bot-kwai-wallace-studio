/** Local follow-up records for the next-Reels planner. */
import type {GeneratedEntry} from './auto-lot-generator';

export const RADAR_PENDING_KEY = 'wallace-radar-pending-v1';
// v2 drops the old sticky “Na produção” marker. An accepted handoff is released
// back to agenda tracking immediately; it is not a permanent profile lock.
export const RADAR_PRODUCTION_KEY = 'wallace-radar-production-v2';
export const RADAR_PRODUCTION_EVENT = 'wallace-radar-production-change';

export type RadarPending = {
  profile: string;
  handle: string;
  name: string;
  dueDay: string;
  lotId: string;
  keyword: string;
  found: number;
  target: number;
  updatedAt: number;
};

export type RadarProduction = {
  profile: string;
  handle: string;
  name: string;
  videos: number;
  submittedAt: number;
  sourceLot: string;
};

type Profile = {id: string; handle: string; name: string};
type ProductionProfile = {id: string; handle: string; name?: string; videos?: number};

const isDay = (value: unknown): value is string =>
  typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);

const validPending = (value: unknown): value is RadarPending => {
  const row = value as Partial<RadarPending> | null;
  return !!row && typeof row.profile === 'string' && typeof row.handle === 'string' &&
    isDay(row.dueDay) && typeof row.found === 'number' && row.found >= 0 && row.found < 10 &&
    typeof row.target === 'number' && row.target >= 1 && row.target <= 10 &&
    typeof row.lotId === 'string' && typeof row.keyword === 'string';
};

const validProduction = (value: unknown): value is RadarProduction => {
  const row = value as Partial<RadarProduction> | null;
  return !!row && typeof row.profile === 'string' && typeof row.handle === 'string' &&
    typeof row.name === 'string' && typeof row.videos === 'number' && row.videos > 0 &&
    typeof row.submittedAt === 'number' && typeof row.sourceLot === 'string';
};

export function readRadarPending(storage: Storage = localStorage): RadarPending[] {
  try {
    const raw: unknown = JSON.parse(storage.getItem(RADAR_PENDING_KEY) || '[]');
    return Array.isArray(raw) ? raw.filter(validPending).slice(0, 500) : [];
  } catch {
    return [];
  }
}

export function recordRadarPending(
  profiles: Profile[], dueDay: string, terms: Record<string, string>, entry: GeneratedEntry,
): RadarPending[] {
  const current = new Map(readRadarPending().map(row => [row.profile, row]));
  for (const profile of profiles) {
    const found = entry.baskets.find(basket => basket.profile === profile.id)?.videos.length || 0;
    if (found >= 10) {
      current.delete(profile.id);
      continue;
    }
    current.set(profile.id, {
      profile: profile.id,
      handle: profile.handle,
      name: profile.name,
      dueDay,
      lotId: entry.lot.id,
      keyword: (terms[profile.id] || '').slice(0, 100),
      found,
      target: 10,
      updatedAt: Date.now(),
    });
  }
  const next = [...current.values()]
    .sort((a, b) => a.dueDay.localeCompare(b.dueDay) || a.updatedAt - b.updatedAt)
    .slice(0, 500);
  localStorage.setItem(RADAR_PENDING_KEY, JSON.stringify(next));
  return next;
}

export function pendingForDay(date: string, profileIds?: Set<string>): RadarPending[] {
  return readRadarPending().filter(row => row.dueDay <= date && (!profileIds || profileIds.has(row.profile)));
}

export function readRadarProduction(storage: Storage = localStorage): RadarProduction[] {
  try {
    const raw: unknown = JSON.parse(storage.getItem(RADAR_PRODUCTION_KEY) || '[]');
    return Array.isArray(raw) ? raw.filter(validProduction).slice(0, 500) : [];
  } catch {
    return [];
  }
}

/** Record only profiles the production API accepted; this is a UI marker, not a job controller. */
export function markRadarProduction(profiles: ProductionProfile[], sourceLot = ''): RadarProduction[] {
  const nextByProfile = new Map(readRadarProduction().map(row => [row.profile, row]));
  const submittedAt = Date.now();
  for (const profile of profiles) {
    if (!profile.id || !profile.handle || !Number.isFinite(profile.videos) || (profile.videos || 0) < 1) continue;
    nextByProfile.set(profile.id, {
      profile: profile.id,
      handle: profile.handle,
      name: profile.name || profile.handle,
      videos: Math.floor(profile.videos || 0),
      submittedAt,
      sourceLot: sourceLot.slice(0, 100),
    });
  }
  const next = [...nextByProfile.values()].sort((a, b) => b.submittedAt - a.submittedAt).slice(0, 500);
  try {
    localStorage.setItem(RADAR_PRODUCTION_KEY, JSON.stringify(next));
    const accepted = new Set(profiles.map(profile => profile.id));
    localStorage.setItem(RADAR_PENDING_KEY, JSON.stringify(readRadarPending().filter(row => !accepted.has(row.profile))));
  } catch {
    // The real production already started; the planner can still refresh from its next render.
  }
  window.dispatchEvent(new CustomEvent<RadarProduction[]>(RADAR_PRODUCTION_EVENT, {detail: next}));
  return next;
}

export function removeRadarProduction(profileId: string): RadarProduction[] {
  const next = readRadarProduction().filter(row => row.profile !== profileId);
  try {
    localStorage.setItem(RADAR_PRODUCTION_KEY, JSON.stringify(next));
  } catch {
    return readRadarProduction();
  }
  window.dispatchEvent(new CustomEvent<RadarProduction[]>(RADAR_PRODUCTION_EVENT, {detail: next}));
  return next;
}

/** Release accepted profiles from the planner lock as soon as the flow accepts them. */
export function releaseRadarProductionProfiles(profileIds: string[]): RadarProduction[] {
  const ids = new Set(profileIds.filter(Boolean));
  const next = readRadarProduction().filter(row => !ids.has(row.profile));
  try {
    localStorage.setItem(RADAR_PRODUCTION_KEY, JSON.stringify(next));
    localStorage.setItem(RADAR_PENDING_KEY, JSON.stringify(readRadarPending().filter(row => !ids.has(row.profile))));
  } catch {
    return readRadarProduction();
  }
  window.dispatchEvent(new CustomEvent<RadarProduction[]>(RADAR_PRODUCTION_EVENT, {detail: next}));
  return next;
}
