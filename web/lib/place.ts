import type { Screen } from './types';

/** What is on screen. It is kept behind # in the address, so refresh and the back button work. */
export type Place = { page: 'home' | 'settings' | 'quest' | Screen['page']; day: string | null };
export type Plan = 'today' | 'calendar' | 'todo';
export const PLANS: [Plan, string][] = [['today', '일정'], ['calendar', '캘린더'], ['todo', '할 일']];
export const isPlan = (page: string): page is Plan => PLANS.some(([key]) => key === page);

export const HOME: Place = { page: 'home', day: null };
export const address = ({ page, day }: Place) => (page === 'home' ? '/' : `/#${page}${day ? `/${day}` : ''}`);

/** Anything unknown, also an old shortcut, is the main screen. */
export function placeIn(hash: string): Place {
  const found = /^#(settings|quest|today|calendar|todo|diary)(?:\/(\d{4}-\d\d-\d\d))?$/.exec(hash);
  if (!found) return HOME;
  const time = Date.parse(`${found[2]}T00:00Z`);
  const real = !Number.isNaN(time) && new Date(time).toISOString().startsWith(found[2]);
  return { page: found[1] as Place['page'], day: real ? found[2] : null };
}

// The view used last in 스케쥴러. Without storage it starts at 일정.
const KEY = 'plan-view';
export function lastPlan(): Plan {
  try {
    const kept = localStorage.getItem(KEY) ?? '';
    return isPlan(kept) ? kept : 'today';
  } catch { return 'today'; }
}
export const keepPlan = (plan: Plan) => { try { localStorage.setItem(KEY, plan); } catch { /* starts at 일정 next time */ } };
