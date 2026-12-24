// [카카오 연결하기]: is it there, is this schedule connected, and take it off.
import { ask, bearer, fromOurPage, onPublicHost, say, token } from '@/lib/server';

async function call(request: Request) {
  if (request.method !== 'GET' && !fromOurPage(request)) return say(403, '이 화면에서만 바꿀 수 있어요.');
  const device = await token();
  if (!device) return say(401, '등록되지 않은 기기예요.');
  const answer = await ask('/kakao', { method: request.method, headers: bearer(device) });
  const body = await answer.json();
  if (!answer.ok) return say(answer.status, body.detail ?? '처리하지 못했어요.');
  return Response.json({ ...body, here: onPublicHost(request) }, { headers: { 'Cache-Control': 'no-store' } });
}

export { call as GET, call as DELETE };
