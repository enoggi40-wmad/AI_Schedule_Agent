// Yes to "이 카카오 계정에는 다른 일정이 있어요": this browser changes to that schedule.
import { ask, bearer, fromOurPage, keepToken, keepTrip, nameOf, onPublicHost, say, token, trip } from '@/lib/server';

export async function POST(request: Request) {
  if (!fromOurPage(request)) return say(403, '이 화면에서만 바꿀 수 있어요.');
  const device = await token();
  if (!device) return say(401, '등록되지 않은 기기예요.');
  if (!onPublicHost(request)) return say(409, '카카오 연결은 폰에서 여는 주소에서만 할 수 있어요.');
  const made = await ask('/kakao/change', {
    method: 'POST', headers: { 'Content-Type': 'application/json', ...bearer(device) }, body: JSON.stringify({ nonce: await trip(), name: nameOf(request) }),
  });
  const answer = await made.json();
  if (!made.ok) return say(made.status, answer.detail ?? '바꾸지 못했어요.');
  await keepToken(answer.token, true);
  await keepTrip(null);
  return Response.json({ ok: true }, { headers: { 'Cache-Control': 'no-store' } });
}
