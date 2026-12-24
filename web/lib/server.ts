// Server side only: talks to the Python API and keeps the device token in a cookie the page's scripts cannot read.
import { cookies } from 'next/headers';

export const API = process.env.SCHEDULE_API ?? 'http://127.0.0.1:8600';
export const COOKIE = 'schedule_device';
/** The address from outside, such as name.example.net:10000. Empty while the beta is open on this computer only. */
export const publicHost = () => (process.env.BETA_PUBLIC_HOST ?? '').trim().toLowerCase();

export const say = (status: number, detail: string) =>
  Response.json({ detail }, { status, headers: { 'Cache-Control': 'no-store' } });

export function ourHost(host: string | null) {
  return host !== null && (/^(127\.0\.0\.1|localhost)(:\d+)?$/.test(host) || (publicHost() !== '' && host.toLowerCase() === publicHost()));
}

/** A change must come from our own page, not from another site that makes the browser send the cookie. */
export function fromOurPage(request: Request) {
  const origin = request.headers.get('origin');
  const host = request.headers.get('host');
  if (!origin || !ourHost(host)) return false;
  try {
    const { protocol, host: from } = new URL(origin);
    return from === host && (protocol === 'https:' || host !== publicHost());
  } catch {
    return false;
  }
}

/** The body, or null when it is larger than `most` bytes. Reading stops there. */
export async function bodyOf(request: Request, most: number) {
  if (Number(request.headers.get('content-length') ?? 0) > most) return null;
  const parts: Uint8Array[] = [];
  let size = 0;
  const reader = request.body?.getReader();
  while (reader) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > most) {
      await reader.cancel();
      return null;
    }
    parts.push(value);
  }
  return new Uint8Array(await new Blob(parts as BlobPart[]).arrayBuffer());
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

/** How this browser is called in the list of connected devices. */
export function nameOf(request: Request) {
  const agent = request.headers.get('user-agent') ?? '';
  const device = /iPhone/.test(agent) ? '아이폰' : /iPad/.test(agent) ? '아이패드' : /Android/.test(agent) ? '안드로이드 폰'
    : /Windows/.test(agent) ? 'Windows PC' : /Mac OS/.test(agent) ? 'Mac' : '기기';
  const browser = /KAKAOTALK/i.test(agent) ? '카카오톡' : /Edg/.test(agent) ? 'Edge' : /SamsungBrowser/.test(agent) ? '삼성 인터넷'
    : /Chrome|CriOS/.test(agent) ? 'Chrome' : /Safari/.test(agent) ? 'Safari' : '브라우저';
  return `${device} · ${browser}`;
}

/** Where the call came from, as the entry from outside (the last one to add itself) saw it. */
export const addressOf = (request: Request) => (request.headers.get('x-forwarded-for') ?? '').split(',').at(-1)!.trim().slice(0, 60);

export async function keepToken(value: string, secure: boolean) {
  (await cookies()).set(COOKIE, value, { httpOnly: true, sameSite: 'lax', path: '/', maxAge: 400 * 24 * 3600, secure });
}

export const onPublicHost = (request: Request) => publicHost() !== '' && request.headers.get('host')?.toLowerCase() === publicHost();

export const bearer = (device?: string): Record<string, string> => (device ? { Authorization: `Bearer ${device}` } : {});

/** Ties one trip to Kakao to the browser that began it. */
const TRIP = 'schedule_kakao';
export const trip = async () => ((await cookies()).get(TRIP)?.value ?? '').slice(0, 200);
export async function keepTrip(nonce: string | null) {
  (await cookies()).set(TRIP, nonce ?? '', { httpOnly: true, sameSite: 'lax', path: '/api/kakao', maxAge: nonce ? 600 : 0, secure: true });
}
