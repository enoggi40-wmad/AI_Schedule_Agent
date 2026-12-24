'use client';
import { useRef } from 'react';
import { placeOf, putPlace, type Place } from '@/lib/diary';
import type { DiaryPage } from '@/lib/types';

type Point = { x: number; y: number };
type Grip = { how: 'move' | 'size' | 'turn' | 'pinch'; id: string; from: Place; at: Point; other?: Point; middle: Point };
const TAP = 5;
const far = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y);
const angle = (a: Point, b: Point) => Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI;

/** One finger or the mouse moves, two fingers resize and turn, and the two handles do the same for a mouse. */
export function useGesture({ page, selected, select, show, done }: {
  page: DiaryPage; selected: string | null; select: (id: string | null) => void;
  show: (page: DiaryPage) => void; done: (page: DiaryPage, before: DiaryPage) => void;
}) {
  const points = useRef(new Map<number, Point>());
  const grip = useRef<Grip | null>(null);
  const before = useRef<DiaryPage | null>(null); // the page when the first finger came down
  const now = useRef<DiaryPage | null>(null); // the page as moved so far

  /** Start again from where the fingers are, so a finger that comes or goes makes nothing jump. */
  function hold(id: string, how: Grip['how'], stage: HTMLElement) {
    const from = placeOf(now.current ?? page, id);
    const [at, other] = [...points.current.values()];
    if (!from || !at) return;
    const box = stage.getBoundingClientRect();
    before.current ??= page;
    grip.current = { how, id, from, at, other, middle: { x: box.left + from.x * box.width, y: box.top + from.y * box.height } };
  }

  function end(event: React.PointerEvent<HTMLElement>) {
    if (!points.current.delete(event.pointerId)) return;
    if (points.current.size) {
      if (grip.current) hold(grip.current.id, 'move', event.currentTarget);
      return;
    }
    if (now.current && before.current) done(now.current, before.current);
    else if (!grip.current && selected) select(null); // a tap on the bare page
    grip.current = null;
    before.current = null;
    now.current = null;
  }

  return {
    onPointerDown(event: React.PointerEvent<HTMLElement>) {
      if (event.button !== 0 || points.current.size === 2) return;
      const stage = event.currentTarget;
      const target = event.target as HTMLElement;
      points.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
      stage.setPointerCapture(event.pointerId);
      if (points.current.size === 2) {
        const id = grip.current?.id ?? selected;
        if (id) hold(id, 'pinch', stage);
        return;
      }
      const handle = target.closest<HTMLElement>('[data-handle]')?.dataset.handle as 'size' | 'turn' | undefined;
      const id = handle ? selected : target.closest<HTMLElement>('[data-id]')?.dataset.id ?? null;
      if (!id) return;
      if (id !== selected) select(id);
      hold(id, handle ?? 'move', stage);
    },
    onPointerMove(event: React.PointerEvent<HTMLElement>) {
      if (!points.current.has(event.pointerId)) return;
      points.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
      const held = grip.current;
      const [at, other] = [...points.current.values()];
      if (!held) return;
      if (!now.current && far(at, held.at) < TAP && (!other || !held.other || far(other, held.other) < TAP)) return;
      const box = event.currentTarget.getBoundingClientRect();
      const place = { ...held.from };
      if (held.how === 'move') {
        place.x += (at.x - held.at.x) / box.width;
        place.y += (at.y - held.at.y) / box.height;
      } else {
        // The two points that are compared: both fingers, or the middle of the thing and the handle.
        const pinch = held.how === 'pinch';
        const [a0, b0] = pinch ? [held.at, held.other] : [held.middle, held.at];
        const [a1, b1] = pinch ? [at, other] : [held.middle, at];
        if (!b0 || !b1) return;
        if (held.how !== 'turn') place.size *= far(a1, b1) / Math.max(1, far(a0, b0));
        if (held.how !== 'size') place.r += angle(a1, b1) - angle(a0, b0);
        if (pinch) {
          place.x += (a1.x + b1.x - a0.x - b0.x) / 2 / box.width;
          place.y += (a1.y + b1.y - a0.y - b0.y) / 2 / box.height;
        }
      }
      now.current = putPlace(now.current ?? page, held.id, place);
      show(now.current);
    },
    onPointerUp: end,
    onPointerCancel: end,
  };
}
