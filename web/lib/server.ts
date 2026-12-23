// Server side only: talks to the Python API and keeps the device token in a cookie the page's scripts cannot read.
import { cookies } from 'next/headers';

export const API = process.env.SCHEDULE_API ?? 'http://127.0.0.1:8600';
export const COOKIE = 'schedule_device';

export const say = (status: number, detail: string) =>
  Response.json({ detail }, { status, headers: { 'Cache-Control': 'no-store' } });

/** A change must come from our own page, not from another site that makes the browser send the cookie. */
export function fromOurPage(request: Request) {
  const origin = request.headers.get('origin');
  if (!origin) return false;
  try {
    return new URL(origin).host === request.headers.get('host');
  } catch {
    return false;
  }
}

export async function token() {
  return (await cookies()).get(COOKIE)?.value;
}

export async function ask(path: string, init: RequestInit = {}) {
  try {
    return await fetch(API + path, { ...init, cache: 'no-store', redirect: 'manual' });
  } catch {
    return say(502, '일정 서버에 연결하지 못했어요. 잠시 뒤 다시 해 주세요.');
  }
}
