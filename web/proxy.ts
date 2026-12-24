// Runs before every request: only our own names are answered, so another website cannot reach this server under its name.
import { NextResponse, type NextRequest } from 'next/server';
import { ourHost } from '@/lib/server';

export function proxy(request: NextRequest) {
  return ourHost(request.headers.get('host')) ? NextResponse.next() : new NextResponse('Not found', { status: 404 });
}
