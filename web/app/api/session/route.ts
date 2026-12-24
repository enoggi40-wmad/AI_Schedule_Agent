// A browser gets in with an invite code: the code becomes this browser's own token, kept in a cookie. Nothing else makes a token.
import { addressOf, ask, bodyOf, fromOurPage, keepToken, nameOf, say, token } from '@/lib/server';

export async function POST(request: Request) {
  if (!fromOurPage(request)) return say(403, '이 화면에서만 시작할 수 있어요.');
  const body = await bodyOf(request, 1000);
  let code: unknown;
  try {
    code = JSON.parse(new TextDecoder().decode(body ?? undefined)).code;
  } catch { /* answered below */ }
  if (typeof code !== 'string') return say(400, '초대 링크를 다시 열어 주세요.');
  // A browser that is connected already keeps its own schedule.
  const known = await token();
  if (known) {
    const check = await ask('/me', { headers: { Authorization: `Bearer ${known}` } });
    if (check.status !== 401) return check.ok ? say(409, '이미 연결된 기기예요.') : say(502, '일정 서버에 연결하지 못했어요. 잠시 뒤 다시 해 주세요.');
  }
  const made = await ask('/redeem', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      code: code.slice(0, 100), name: nameOf(request),
      address: addressOf(request),
    }),
  });
  if (!made.ok) return say(made.status, (await made.json()).detail ?? '연결하지 못했어요.');
  await keepToken((await made.json()).token, request.headers.get('origin')!.startsWith('https:'));
  return Response.json({ ok: true }, { headers: { 'Cache-Control': 'no-store' } });
}
