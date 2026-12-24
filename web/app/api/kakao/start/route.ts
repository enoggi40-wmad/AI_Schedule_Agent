// Where to go for the login at Kakao. The cookie ties the trip to this browser: an answer brought by another one is refused.
import { addressOf, ask, bearer, bodyOf, fromOurPage, keepTrip, onPublicHost, say, token } from '@/lib/server';

export async function POST(request: Request) {
  if (!fromOurPage(request)) return say(403, '이 화면에서만 시작할 수 있어요.');
  let find = false;
  try {
    find = JSON.parse(new TextDecoder().decode((await bodyOf(request, 1000)) ?? undefined)).find === true;
  } catch { /* the usual one */ }
  const device = await token();
  if (!device && !find) return say(401, '등록되지 않은 기기예요.');
  if (!onPublicHost(request)) return say(409, '카카오 연결은 폰에서 여는 주소에서만 할 수 있어요.');
  const made = await ask('/kakao/start', {
    method: 'POST', headers: { 'Content-Type': 'application/json', ...bearer(device) }, body: JSON.stringify({ find, address: addressOf(request) }),
  });
  const answer = await made.json();
  if (!made.ok) return say(made.status, answer.detail ?? '카카오로 가지 못했어요.');
  await keepTrip(answer.nonce);
  return Response.json({ url: answer.url }, { headers: { 'Cache-Control': 'no-store' } });
}
