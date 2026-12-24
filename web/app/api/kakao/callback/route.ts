// The one address Kakao sends people back to. Whatever comes in, the way out is always our own first page.
import { ask, bearer, keepToken, keepTrip, nameOf, onPublicHost, say, token, trip } from '@/lib/server';

export async function GET(request: Request) {
  if (!onPublicHost(request)) return say(404, '없는 주소예요.');
  const sent = new URL(request.url).searchParams;
  const word = (name: string, most: number) => (sent.get(name) ?? '').slice(0, most);
  const nonce = await trip();
  let result = 'expired';
  if (nonce) {
    const made = await ask('/kakao/finish', {
      method: 'POST', headers: { 'Content-Type': 'application/json', ...bearer(await token()) },
      body: JSON.stringify({ state: word('state', 200), nonce, code: word('code', 2000), error: word('error', 200), name: nameOf(request) }),
    });
    const answer = made.ok ? await made.json() : { result: 'down' };
    result = answer.result;
    if (answer.token) await keepToken(answer.token, true);
    if (result !== 'choose') await keepTrip(null);
  }
  return new Response(null, { status: 303, headers: { Location: `/#k=${result}`, 'Cache-Control': 'no-store' } });
}
