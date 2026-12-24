'use client';
import { useRef, useState } from 'react';
import { PAGE } from '@/lib/diary';
import { addStroke, makeStroke, MARKER, PENS, rub, type Point } from '@/lib/drawing';
import type { DiaryPage, Stroke } from '@/lib/types';

export type Pen = { tool: 'pen' | 'marker' | 'eraser'; color: string; size: 0 | 1 | 2 };
const RUBBER = [8, 14, 24];

/** Drawing on the page with one finger, a pen or the mouse. A second finger does nothing. */
export function useDraw({ page, pen, id, show, done, onFull }: {
  page: DiaryPage; pen: Pen; id: string;
  show: (page: DiaryPage) => void; done: (page: DiaryPage, before: DiaryPage) => void; onFull: () => void;
}) {
  const finger = useRef<number | null>(null);
  const points = useRef<Point[]>([]);
  const before = useRef<DiaryPage | null>(null);
  const now = useRef<DiaryPage | null>(null);
  const [live, setLive] = useState<Stroke | null>(null);

  const thick = PENS[pen.size] * (pen.tool === 'marker' ? MARKER : 1);
  const line = () => makeStroke(points.current, pen.color, thick, pen.tool === 'marker');

  function follow(event: React.PointerEvent<HTMLElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const all = event.nativeEvent.getCoalescedEvents?.() ?? [];
    for (const one of all.length ? all : [event.nativeEvent]) {
      const at = { x: (one.clientX - box.left) / box.width * PAGE.width, y: (one.clientY - box.top) / box.height * PAGE.height };
      const last = points.current[points.current.length - 1];
      if (pen.tool === 'eraser') {
        // Between two events the finger may have jumped over a line.
        const steps = last ? Math.max(1, Math.ceil(Math.hypot(at.x - last.x, at.y - last.y) / 6)) : 1;
        for (let n = 1; n <= steps; n++) {
          const part = last ? { x: last.x + (at.x - last.x) * n / steps, y: last.y + (at.y - last.y) * n / steps } : at;
          now.current = rub(now.current ?? page, part, RUBBER[pen.size]);
        }
        points.current = [at];
      } else if (!last || Math.hypot(at.x - last.x, at.y - last.y) >= 1.5) {
        // Lines end at the edge of the page.
        points.current.push({ x: Math.min(PAGE.width, Math.max(0, at.x)), y: Math.min(PAGE.height, Math.max(0, at.y)) });
      }
    }
    if (pen.tool !== 'eraser') setLive(line());
    else if (now.current && now.current !== before.current) show(now.current);
  }

  function end(event: React.PointerEvent<HTMLElement>, keep: boolean) {
    if (finger.current !== event.pointerId || !before.current) return;
    if (pen.tool === 'eraser') {
      if (now.current && now.current !== before.current) done(now.current, before.current);
    } else if (keep) {
      const next = addStroke(page, id, line());
      if (next) done(next, before.current);
      else onFull();
    }
    finger.current = null;
    before.current = null;
    now.current = null;
    points.current = [];
    setLive(null);
  }

  return {
    live,
    stage: {
      onPointerDown(event: React.PointerEvent<HTMLElement>) {
        if (event.button !== 0 || finger.current !== null) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        finger.current = event.pointerId;
        before.current = page;
        points.current = [];
        follow(event);
      },
      onPointerMove(event: React.PointerEvent<HTMLElement>) {
        if (finger.current === event.pointerId) follow(event);
      },
      onPointerUp: (event: React.PointerEvent<HTMLElement>) => end(event, true),
      onPointerCancel: (event: React.PointerEvent<HTMLElement>) => end(event, false),
    },
  };
}
