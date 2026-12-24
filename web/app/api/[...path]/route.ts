// The page calls /api/...; this adds the device token and passes the call on to the Python API.
import { ask, bodyOf, fromOurPage, say, token } from '@/lib/server';

const ALLOWED = new Set(['chat', 'today', 'calendar', 'diary', 'quest', 'todos', 'proposals', 'undo', 'places', 'travel', 'speech', 'me', 'connections']);
const MOST = 1_000_000; // a page full of drawings is about 300 KB
const MOST_AUDIO = 1_600_000;

async function pass(request: Request, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  if (!ALLOWED.has(path[0]) || path.some((part) => part === '.' || part === '..')) return say(404, '없는 주소예요.');
  if (request.method !== 'GET' && !fromOurPage(request)) return say(403, '이 화면에서만 바꿀 수 있어요.');
  const device = await token();
  if (!device) return say(401, '등록되지 않은 기기예요.');
  const body = request.method === 'GET' ? undefined : await bodyOf(request, path[0] === 'speech' ? MOST_AUDIO : MOST);
  if (body === null) return say(413, path[0] === 'speech' ? '녹음이 너무 길어요. 1분 안으로 말해 주세요.' : '내용이 너무 커요. 조금 줄여 주세요.');
  const answer = await ask(`/${path.map(encodeURIComponent).join('/')}${new URL(request.url).search}`, {
    method: request.method,
    headers: { Authorization: `Bearer ${device}`, ...(body?.byteLength ? { 'Content-Type': path[0] === 'speech' ? 'application/octet-stream' : 'application/json' } : {}) },
    body: body?.byteLength ? body : undefined,
  });
  return new Response(await answer.text(), {
    status: answer.status,
    headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
  });
}

export { pass as GET, pass as POST, pass as PUT, pass as PATCH, pass as DELETE };
