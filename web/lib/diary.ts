import { api, ApiError, words } from './api';
import type { Diary, DiaryItem, DiaryLine, DiaryPage, EventItem } from './types';

/** The page is drawn at this size and then scaled as a whole, so lines of text break in the same place everywhere. */
export const PAGE = { width: 600, height: 800 };
export const COLORS = [['#33353d', '검정'], ['#8a8f9c', '회색'], ['#e2574c', '빨강'], ['#e58a2b', '주황'], ['#3f9a5f', '초록'],
  ['#3d74d8', '파랑'], ['#c2559a', '분홍'], ['#ffffff', '흰색']] as const;
export const LIMIT = { items: 80, text: 300 };

const between = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));
const short = (value: number) => Math.round(value * 10_000) / 10_000;
export const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(6)), (n) => n.toString(16).padStart(2, '0')).join('');

export const emptyPage = (background: string): DiaryPage => ({ background, items: [] });

/** The looks of a schedule sticker, and its colours: '' is the colour of its category. */
export const LOOKS = [['memo', '메모지'], ['tape', '테이프'], ['bubble', '말풍선'], ['text', '글자만']] as const;
export const EVENT_COLORS = [['', '분류 색'], ['#ffd76a', '노랑'], ['#ffb3a0', '살구'], ['#f7b2d1', '분홍'], ['#c8b7f6', '보라'], ['#a6cdfa', '하늘'],
  ['#a3dfbf', '연두'], ['#e4e6eb', '회색']] as const;

/** Where the schedule stickers go by themselves: columns in the order of time, smaller when there are many. */
function slots(count: number): { x: number; y: number; w: number }[] {
  const [columns, w, step] = count <= 5 ? [1, 0.6, 0.185] : count <= 12 ? [2, 0.45, 0.155] : count <= 27 ? [3, 0.3, 0.104] : [4, 0.225, 0.08];
  const rows = columns === 1 ? 5 : Math.floor(0.95 / step);
  return Array.from({ length: rows * columns }, (_, n) => ({
    x: columns === 1 ? 0.36 : short((Math.floor(n / rows) + 0.5) / columns), y: short(0.03 + step * ((n % rows) + 0.5)), w,
  }));
}

/** About how much of the page something covers, by its middle. */
function cover(item: DiaryItem) {
  if (item.kind === 'sticker') return { x: item.x, y: item.y, w: item.w, h: item.w * 0.75 };
  if (item.kind === 'event') return item.hidden ? null : { x: item.x, y: item.y, w: item.w, h: item.w * 0.3 };
  if (item.kind === 'drawing') return { x: item.x, y: item.y, w: item.w, h: item.w * item.a * 0.75 };
  const rows = item.text.split('\n');
  return { x: item.x, y: item.y, w: item.size * Math.min(16, Math.max(...rows.map((row) => row.length))), h: item.size * rows.length * 1.05 };
}

/** The page with a sticker for every schedule of the day. New ones go to a free place and lie at the bottom. */
export function withEvents(page: DiaryPage, lines: DiaryLine[]): DiaryPage {
  const known = new Set(page.items.map((item) => item.id));
  const here = new Set(lines.map((line) => line.id));
  const missing = lines.filter((line) => !known.has(line.id));
  if (!missing.length) return page;
  const covered = page.items.filter((item) => item.kind !== 'event' || here.has(item.id)).map(cover).filter((c) => c !== null);
  const open = (places: ReturnType<typeof slots>) => places.filter((s) => covered.every((c) => Math.abs(c.x - s.x) > (c.w + s.w) / 2 - 0.02 || Math.abs(c.y - s.y) > (c.h + s.w * 0.3) / 2 - 0.02));
  // On a full page smaller ones may still find room.
  const places = slots(lines.length);
  const free = [places, slots(6), slots(13), slots(28)].map(open).find((found) => found.length >= missing.length) ?? [];
  return { ...page, items: [...missing.map((line, n): EventItem => ({
    kind: 'event', id: line.id, ...(free[n] ?? places[n % places.length]), r: 0, look: 'memo', color: '', hidden: false,
  })), ...page.items] };
}

/** What to save: a page where nothing is left but schedule stickers in their first places is an empty page again. */
export function forSaving(page: DiaryPage, lines: DiaryLine[]): DiaryPage {
  const untouched = JSON.stringify(page.items) === JSON.stringify(withEvents({ ...page, items: [] }, lines).items);
  if (untouched) return { ...page, items: [] };
  // Places of schedules that left this day are kept in case they come back, unless there is no room for them.
  return page.items.length > 130 ? { ...page, items: page.items.filter((item) => item.kind !== 'event' || lines.some((line) => line.id === item.id)) } : page;
}

/** Where something is, whatever it is. `size` is its width, or the letter size of a text. */
export type Place = { x: number; y: number; size: number; r: number };

export function placeOf(page: DiaryPage, id: string): Place | null {
  const item = page.items.find((i) => i.id === id);
  return item ? { x: item.x, y: item.y, r: item.r, size: item.kind === 'text' ? item.size : item.w } : null;
}

export function putPlace(page: DiaryPage, id: string, place: Place): DiaryPage {
  const turned = (((place.r + 180) % 360) + 360) % 360 - 180;
  const upright = Math.round(turned / 90) * 90;
  const at = { x: short(between(place.x, 0, 1)), y: short(between(place.y, 0, 1)), r: Math.abs(turned - upright) < 4 ? upright : short(turned) };
  return change(page, id, (item) => item.kind === 'text' ? { ...item, ...at, size: short(between(place.size, 0.02, 0.3)) }
    : { ...item, ...at, w: short(item.kind === 'event' ? between(place.size, 0.2, 0.95) : between(place.size, 0.05, 1.5)) });
}

export const change = (page: DiaryPage, id: string, edit: (item: DiaryItem) => DiaryItem): DiaryPage =>
  ({ ...page, items: page.items.map((item) => (item.id === id ? edit(item) : item)) });
export const remove = (page: DiaryPage, id: string): DiaryPage => ({ ...page, items: page.items.filter((item) => item.id !== id) });

/** One step up or down among the things that lie on each other. */
export function reorder(page: DiaryPage, id: string, step: 1 | -1): DiaryPage {
  const from = page.items.findIndex((item) => item.id === id);
  const to = from + step;
  if (from < 0 || to < 0 || to >= page.items.length) return page;
  const items = [...page.items];
  [items[from], items[to]] = [items[to], items[from]];
  return { ...page, items };
}

export type SaveState = { kind: 'saved' | 'saving' } | { kind: 'failed'; why: string } | { kind: 'conflict'; theirs: Diary };

/** keepalive lets a save finish when the page is being closed; browsers allow that up to 64 KB. */
const fitsKeepalive = (body: unknown) => new Blob([JSON.stringify(body)]).size < 60_000;

/** Saves the page by itself, one request at a time. The version tells when another window has saved in between. */
export class Saver {
  private page: DiaryPage | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private running: Promise<void> | null = null;
  private stopped = false;
  private tell: (state: SaveState) => void = () => {};

  constructor(private day: string, public version: number) {}

  listen(tell: (state: SaveState) => void) { this.tell = tell; }

  /** True while something is not on the server yet. */
  get waiting() { return this.page !== null || this.running !== null; }
  /** True when closing the window now could lose something: one more save would have to follow the one under way. */
  get risky() {
    return this.stopped || this.failed || (this.running !== null && this.page !== this.sent) || (this.page !== null && !fitsKeepalive(this.page));
  }
  private sent: DiaryPage | null = null;
  private failed = false;

  push(page: DiaryPage) {
    this.page = page;
    if (this.stopped) return; // the user is choosing between two pages
    this.tell({ kind: 'saving' });
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.flush(), 600);
  }

  async flush() {
    clearTimeout(this.timer);
    if (this.stopped) return false;
    this.running ??= this.send().finally(() => { this.running = null; });
    await this.running;
    return this.page === null;
  }

  /** After a conflict: go on from the other window's version. */
  settle(version: number) {
    this.version = version;
    this.page = null;
    this.stopped = false;
    this.tell({ kind: 'saved' });
  }

  private async send() {
    let tries = 0;
    this.failed = false;
    while (this.page) {
      const sent = this.sent = this.page;
      this.tell({ kind: 'saving' });
      try {
        const body = { version: this.version, page: sent };
        this.version = (await api<{ version: number }>(`/diary/${this.day}`, 'PUT', body, fitsKeepalive(body))).version;
        if (this.page === sent) this.page = null;
        tries = 0;
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const theirs = await api<Diary>(`/diary/${this.day}`).catch(() => null);
          if (theirs && theirs.version !== this.version) {
            this.stopped = true;
            this.tell({ kind: 'conflict', theirs });
            return;
          }
        }
        const again = error instanceof ApiError && [0, 409, 502, 503].includes(error.status) && ++tries < 3;
        if (!again) {
          this.failed = true;
          this.tell({ kind: 'failed', why: words(error) });
          return;
        }
        await new Promise((done) => setTimeout(done, 700 * tries));
      }
    }
    this.tell({ kind: 'saved' });
  }
}
