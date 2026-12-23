export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  let answer: Response;
  try {
    answer = await fetch('/api' + path, {
      method, headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, '연결이 끊겼어요. 인터넷을 확인하고 다시 해 주세요.');
  }
  const data = await answer.json().catch(() => null);
  if (answer.ok) return data as T;
  const detail = data?.detail;
  throw new ApiError(answer.status, typeof detail === 'string' ? detail
    : answer.status === 422 ? '적은 내용을 다시 확인해 주세요.' : '처리하지 못했어요. 잠시 뒤 다시 해 주세요.');
}

export const words = (error: unknown) => (error instanceof ApiError ? error.message : '처리하지 못했어요. 잠시 뒤 다시 해 주세요.');

// One first visit makes one device, even when React runs an effect twice.
let started: Promise<unknown> | null = null;
export function start(fresh = false) {
  if (fresh || !started) {
    started = api('/session' + (fresh ? '?fresh=1' : ''), 'POST').catch((error) => {
      started = null;
      throw error;
    });
  }
  return started;
}
