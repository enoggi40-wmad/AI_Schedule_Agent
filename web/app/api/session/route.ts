// First visit: get this browser its own device. A browser that already has one keeps it.
import { cookies } from 'next/headers';
import { ask, COOKIE, fromOurPage, say, token } from '@/lib/server';

export async function POST(request: Request) {
  if (!fromOurPage(request)) return say(403, '이 화면에서만 시작할 수 있어요.');
  const fresh = new URL(request.url).searchParams.get('fresh') === '1';
  const known = await token();
  if (known && !fresh) {
    const check = await ask('/chat', { headers: { Authorization: `Bearer ${known}` } });
    // Never replaced silently: a new device would look as if every schedule had disappeared.
    if (check.status === 401) return say(410, '이 기기의 일정을 찾지 못했어요.');
    // Busy (409) still means the device is known.
    return check.ok || check.status === 409 ? Response.json({ ok: true }) : say(502, '일정 서버에 연결하지 못했어요. 잠시 뒤 다시 해 주세요.');
  }
  const made = await ask('/devices', { method: 'POST' });
  if (!made.ok) return say(made.status, (await made.json()).detail ?? '시작하지 못했어요.');
  (await cookies()).set(COOKIE, (await made.json()).token, {
    httpOnly: true, sameSite: 'lax', path: '/', maxAge: 400 * 24 * 3600,
    secure: request.headers.get('x-forwarded-proto') === 'https',
  });
  return Response.json({ ok: true });
}
