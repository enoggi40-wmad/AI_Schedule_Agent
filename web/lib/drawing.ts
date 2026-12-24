import { PAGE } from './diary';
import type { DiaryItem, DiaryPage, DrawingItem, Stroke } from './types';

export type Point = { x: number; y: number };

/** Inside a drawing, lengths are counted in this many parts of its width, so it scales and turns as one thing. */
export const PARTS = 2000;
export const PENS = [3, 6, 12] as const; // on the 600-wide page
export const MARKER = 3.5; // times as thick as the pen
const MOST = { strokes: 400, numbers: 1200, page: 40_000 };

const whole: Omit<DrawingItem, 'id' | 'strokes'> = { kind: 'drawing', x: 0.5, y: 0.5, w: 1, a: PAGE.height / PAGE.width, r: 0 };
const isDrawing = (item: DiaryPage['items'][number]): item is DrawingItem => item.kind === 'drawing';

/** Leave out the points a line does not need (Ramer-Douglas-Peucker). */
function simple(points: Point[], error: number): Point[] {
  if (points.length < 3) return points;
  const [a, b] = [points[0], points[points.length - 1]];
  let [far, at] = [0, 0];
  for (let n = 1; n < points.length - 1; n++) {
    const d = distance(points[n], a, b);
    if (d > far) [far, at] = [d, n];
  }
  return far <= error ? [a, b] : [...simple(points.slice(0, at + 1), error).slice(0, -1), ...simple(points.slice(at), error)];
}

/** From a point to the line between two others. */
function distance(p: Point, a: Point, b: Point) {
  const [dx, dy] = [b.x - a.x, b.y - a.y];
  const t = dx || dy ? Math.min(1, Math.max(0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy))) : 0;
  return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy);
}

/** A line drawn on the page (in page units), as it is kept. A very long one keeps fewer points. */
export function makeStroke(points: Point[], color: string, thick: number, marker: boolean): Stroke {
  const unit = PARTS / PAGE.width;
  let error = 0.6;
  let kept = simple(points, error);
  while (kept.length * 2 > MOST.numbers) kept = simple(points, error *= 1.6);
  return { c: color, t: Math.round(thick * unit), m: marker, p: kept.flatMap(({ x, y }) => [Math.round(x * unit), Math.round(y * unit)]) };
}

const numbers = (page: DiaryPage) => page.items.filter(isDrawing).reduce((sum, item) => sum + item.strokes.reduce((n, s) => n + s.p.length, 0), 0);

/** Add a line to the drawing being made. While it is being made it covers the whole page; `fit` cuts it to size later.
 *  Null when the page can hold no more. */
export function addStroke(page: DiaryPage, id: string, stroke: Stroke): DiaryPage | null {
  if (numbers(page) + stroke.p.length > MOST.page) return null;
  const old = page.items.find((item) => item.id === id);
  if (!old || !isDrawing(old) || old.w !== 1 || old.a !== whole.a || old.r || old.x !== 0.5 || old.y !== 0.5) {
    if (old) return null; // it was cut to size already
    return { ...page, items: [...page.items, { ...whole, id, strokes: [stroke] }] };
  }
  if (old.strokes.length >= MOST.strokes) return null;
  return { ...page, items: page.items.map((item) => (item === old ? { ...old, strokes: [...old.strokes, stroke] } : item)) };
}

/** How full the drawing or the page is, 0 to 1. */
export function fullness(page: DiaryPage, id: string) {
  const made = page.items.find((item) => item.id === id);
  return Math.max(numbers(page) / MOST.page, made && isDrawing(made) ? made.strokes.length / MOST.strokes : 0);
}

/** Rub out every line of any drawing that this point (in page units) touches. */
export function rub(page: DiaryPage, at: Point, radius: number): DiaryPage {
  let changed = false;
  const items = page.items.flatMap<DiaryItem>((item) => {
    if (!isDrawing(item)) return [item];
    const unit = PARTS / (item.w * PAGE.width);
    const turn = -item.r * Math.PI / 180;
    const [dx, dy] = [(at.x - item.x * PAGE.width) * unit, (at.y - item.y * PAGE.height) * unit];
    const p = { x: dx * Math.cos(turn) - dy * Math.sin(turn) + PARTS / 2, y: dx * Math.sin(turn) + dy * Math.cos(turn) + PARTS * item.a / 2 };
    const strokes = item.strokes.filter((stroke) => !touches(stroke, p, radius * unit));
    if (strokes.length === item.strokes.length) return [item];
    changed = true;
    return strokes.length ? [{ ...item, strokes }] : [];
  });
  return changed ? { ...page, items } : page;
}

function touches({ p, t }: Stroke, at: Point, radius: number) {
  for (let n = 0; n < p.length; n += 2) {
    const last = n + 2 >= p.length;
    if (last && n > 0) break;
    const a = { x: p[n], y: p[n + 1] };
    if (distance(at, a, last ? a : { x: p[n + 2], y: p[n + 3] }) < radius + t / 2) return true;
  }
  return false;
}

/** Cut a drawing's box to its lines, so its frame and handles sit around what is seen. Nothing moves on the page. */
function fitOne(item: DrawingItem): DrawingItem {
  let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const { p, t } of item.strokes) {
    for (let n = 0; n < p.length; n += 2) {
      left = Math.min(left, p[n] - t / 2);
      right = Math.max(right, p[n] + t / 2);
      top = Math.min(top, p[n + 1] - t / 2);
      bottom = Math.max(bottom, p[n + 1] + t / 2);
    }
  }
  const [high, middle] = [bottom - top, { x: (left + right) / 2, y: (top + bottom) / 2 }];
  // Not too narrow: a straight line down still needs a box that can be held.
  const wide = Math.max(right - left, high / 8, 40 * PARTS / (item.w * PAGE.width));
  const tall = Math.max(high, wide / 8);
  const near = (value: number, goal: number) => Math.abs(value - goal) < PARTS * 0.02;
  // Already as tight as it gets: leave it, so opening a page again and again changes nothing.
  if (near(wide, PARTS) && near(tall, PARTS * item.a) && near(middle.x, PARTS / 2) && near(middle.y, PARTS * item.a / 2)) return item;
  const unit = item.w * PAGE.width / PARTS;
  const turn = item.r * Math.PI / 180;
  const [dx, dy] = [(middle.x - PARTS / 2) * unit, (middle.y - PARTS * item.a / 2) * unit];
  const grow = PARTS / wide;
  const short = (value: number) => Math.round(value * 100_000) / 100_000;
  const inside = (value: number) => Math.min(1, Math.max(0, short(value)));
  return {
    ...item, w: short(item.w / grow), a: short(tall / wide),
    x: inside(item.x + (dx * Math.cos(turn) - dy * Math.sin(turn)) / PAGE.width),
    y: inside(item.y + (dx * Math.sin(turn) + dy * Math.cos(turn)) / PAGE.height),
    strokes: item.strokes.map((stroke) => ({
      ...stroke, t: Math.max(1, Math.round(stroke.t * grow)),
      p: stroke.p.map((value, n) => Math.round((n % 2 ? value - middle.y + tall / 2 : value - middle.x + wide / 2) * grow)),
    })),
  };
}

const fitted = new WeakMap<DrawingItem, DrawingItem>();
export function fit(page: DiaryPage): DiaryPage {
  let changed = false;
  const items = page.items.map((item) => {
    if (!isDrawing(item)) return item;
    let small = fitted.get(item);
    if (!small) {
      small = fitOne(item);
      fitted.set(item, small);
      fitted.set(small, small);
    }
    changed ||= small !== item;
    return small;
  });
  return changed ? { ...page, items } : page;
}

/** The numbers of a line as an SVG path, rounded through the middles of its parts. */
export function path(p: number[]) {
  if (p.length < 4) return `M${p[0]} ${p[1]}h.01`;
  let d = `M${p[0]} ${p[1]}`;
  for (let n = 2; n < p.length - 2; n += 2) d += `Q${p[n]} ${p[n + 1]} ${(p[n] + p[n + 2]) / 2} ${(p[n + 1] + p[n + 3]) / 2}`;
  return `${d}L${p[p.length - 2]} ${p[p.length - 1]}`;
}
