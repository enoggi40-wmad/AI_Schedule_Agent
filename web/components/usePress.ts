'use client';
import { useEffect, useRef } from 'react';

const HOLD = 500;

/** Long press, double tap or right click on a card: open its menu. A normal tap still opens the card. */
export function usePress(open: () => void) {
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const from = useRef({ x: 0, y: 0 });
  const held = useRef(false);
  useEffect(() => () => clearTimeout(timer.current), []);
  const stop = () => clearTimeout(timer.current);
  return {
    onPointerDown: (event: React.PointerEvent) => {
      held.current = false;
      stop();
      if (event.pointerType === 'mouse') return;
      from.current = { x: event.clientX, y: event.clientY };
      timer.current = setTimeout(() => { held.current = true; open(); }, HOLD);
    },
    // A finger that moves is scrolling, not holding.
    onPointerMove: (event: React.PointerEvent) => {
      if (Math.hypot(event.clientX - from.current.x, event.clientY - from.current.y) > 10) stop();
    },
    onPointerUp: stop,
    onPointerCancel: stop,
    onContextMenu: (event: React.MouseEvent) => {
      event.preventDefault();
      stop();
      if (!held.current) { held.current = true; open(); }
    },
    onDoubleClick: open,
    // The tap that ends a long press must not also open or close the card.
    onClickCapture: (event: React.MouseEvent) => {
      if (held.current) { event.preventDefault(); event.stopPropagation(); held.current = false; }
    },
  };
}
