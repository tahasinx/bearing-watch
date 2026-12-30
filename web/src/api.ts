import { useCallback, useEffect, useRef, useState } from 'react';

export type Role = 'engineer' | 'viewer';
export type Me = { id: number; name: string; email: string; role: Role };
export type State = 'new' | 'good' | 'watch' | 'act';
export type Defect = 'outer' | 'inner' | 'ball';
export type Machine = { id: number; code: string; name: string; place: string; bearing: string; balls: number; rpm: number; state: State; defect: Defect | null; low: number | null; middle: number | null; high: number | null; measuredAt: string | null; velocity: number | null; trend: number[] };
export type Point = { id: number; at: string; velocity: number; impacts: number; kurtosis: number; temperature: number | null; state: State; low: number | null; middle: number | null; high: number | null; signal: boolean };
export type Service = { id: number; on: string; by: string; found: Defect | 'none' | 'unknown'; note: string; said: Defect | null; saidState: State; failed: boolean };
export type Detail = { row: Machine; ballMm: number; pitchMm: number; angleDeg: number; watchMmS: number; actMmS: number; since: string; frequencies: Record<Defect | 'shaft' | 'cage', number>; points: Point[]; reasons: { what: 'impacts' | 'velocity' | 'kurtosis' | 'temperature'; before: number; now: number; times: number | null }[]; services: Service[] };
export type Spectra = { at: string; rpm: number; frequencies: Record<Defect | 'shaft' | 'cage', number>; envelope: [number, number][]; spectrum: [number, number][]; wave: [number, number][] };
export type Alert = { id: number; machineId: number; code: string; name: string; state: State; defect: Defect | null; low: number | null; high: number | null; at: string; seenBy: string | null; endedAt: string | null };
export type Report = { report: { trained_on: number; calibrated_on: number; bearings: number; days: number; error: number; error_rule: number; error_guess: number; error_last_two_weeks: number; covered: number; wanted: number; warned_three_days_before: number; never_warned: number; median_warning_days: number; quiet_days: number; false_alarms: number; defect_right: number; defect_wrong: number; defect_unknown: number; by_days_left: { from: number; to: number; error: number; rule: number }[] }; here: { replaced: number; opened: number; defect_right: number; warned: number; for_nothing: number; failed_unseen: number; measurements: number } };
export type Catalogue = { name: string; balls: number; ballMm: number; pitchMm: number; angleDeg: number }[];
export type User = { id: number; email: string; name: string; role: Role; active: boolean };
export type Key = { id: number; name: string; start: string; madeAt: string; usedAt: string | null; revoked: boolean };

/** The server sends a code and values. The page turns them into a sentence in the reader's language. */
export class ApiError extends Error {
  constructor(readonly code: string, readonly values: string[] = []) { super(code); }
}

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let reply: Response;
  const change = method !== 'GET';
  try {
    reply = await fetch(`/api${path}`, { method, headers: change ? { 'content-type': 'application/json' } : undefined, body: change ? JSON.stringify(body ?? {}) : undefined });
  } catch { throw new ApiError('network'); }
  if (reply.ok) {
    const text = await reply.text();
    if (change) window.dispatchEvent(new Event('data-changed'));
    return (text ? JSON.parse(text) : null) as T;
  }
  if (reply.status === 401) window.dispatchEvent(new Event('signed-out'));
  if (reply.status === 403) throw new ApiError('forbidden');
  if (reply.status === 429) throw new ApiError('tooManyTries');
  if (reply.status >= 500) throw new ApiError('unknown');
  const problem = await reply.json().catch(() => null) as { code?: string; values?: string[] } | null;
  throw new ApiError(problem?.code ?? 'unknown', problem?.values);
}

/** Loads a page's data, and again after every change made here and once a minute for the changes of others. */
export function useApi<T>(path: string | null) {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: ApiError }>({ path });
  const latest = useRef(0);
  const load = useCallback(async () => {
    if (!path) return;
    const mine = ++latest.current;
    try {
      const data = await call<T>('GET', path);
      if (mine === latest.current) setState({ path, data });
    } catch (e) {
      // Keep the last good figures on screen through a short break.
      if (mine === latest.current) setState((s) => (s.path === path && s.data && (e as ApiError).code === 'network' ? s : { path, error: e as ApiError }));
    }
  }, [path]);
  useEffect(() => {
    void load();
    const again = () => { if (!document.hidden) void load(); };
    const timer = setInterval(again, 60_000);
    window.addEventListener('data-changed', again);
    return () => { clearInterval(timer); window.removeEventListener('data-changed', again); latest.current++; };
  }, [load]);
  const current = state.path === path ? state : { path, data: undefined, error: undefined };
  return { data: current.data, error: current.error, reload: load };
}

