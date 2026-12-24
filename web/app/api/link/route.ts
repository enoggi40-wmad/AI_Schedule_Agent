// [내 폰 연결]: a one-time link into this user's own data. The code sits behind #, which browsers never send to a server.
import { ask, fromOurPage, publicHost, say, token } from '@/lib/server';

export async function POST(request: Request) {
  if (!fromOurPage(request)) return say(403, '이 화면에서만 만들 수 있어요.');
  const device = await token();
  if (!device) return say(401, '등록되지 않은 기기예요.');
  if (!publicHost()) return say(409, '아직 이 노트북에서만 열려요. 밖에서 여는 주소가 준비되면 쓸 수 있어요.');
  const made = await ask('/invites', { method: 'POST', headers: { Authorization: `Bearer ${device}` } });
  const answer = await made.json();
  if (!made.ok) return say(made.status, answer.detail ?? '링크를 만들지 못했어요.');
  return Response.json({ url: `https://${publicHost()}/#i=${answer.code}`, seconds: answer.seconds }, { headers: { 'Cache-Control': 'no-store' } });
}
