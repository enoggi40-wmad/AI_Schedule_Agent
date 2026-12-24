'use client';
import { memo, useEffect, useRef, useState } from 'react';
import { PAGE, withEvents } from '@/lib/diary';
import { PARTS, path } from '@/lib/drawing';
import type { Catalog, DiaryItem, DiaryLine, DiaryPage, EventItem, Picture, Stroke } from '@/lib/types';

export const picture = (kind: keyof Catalog, one: Picture | undefined) => (one ? `/images/${kind}/${encodeURIComponent(one.file)}` : '');
export const nameOf = (item: DiaryItem, catalog: Catalog, lines: DiaryLine[]) => (item.kind === 'text' ? `글: ${item.text}`
  : item.kind === 'event' ? `일정: ${lines.find((line) => line.id === item.id)?.title ?? ''}`
  : item.kind === 'drawing' ? '그림'
  : `${catalog.stickers.find((s) => s.id === item.name)?.name ?? '없어진'} 스티커`);

/** While `drawing`, nothing on the page can be picked; `live` is the line under the finger. */
export type Editing = {
  selected: string | null; onFocus: (id: string) => void; stage: React.HTMLAttributes<HTMLDivElement>; drawing: boolean; live: Stroke | null;
};

/** The page as it looks. With `editing`, its things can be picked and the picked one has handles. */
export function DiaryPaper({ page, lines, catalog, editing }: { page: DiaryPage; lines: DiaryLine[]; catalog: Catalog; editing?: Editing }) {
  const frame = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(0);
  useEffect(() => {
    const box = frame.current;
    if (!box) return;
    const watch = new ResizeObserver(() => setScale(box.clientWidth / PAGE.width));
    watch.observe(box);
    return () => watch.disconnect();
  }, []);
  const chosen = editing?.selected ?? null;
  const paper = catalog.backgrounds.find((b) => b.id === page.background);
  const background = picture('backgrounds', paper);
  const dark = Boolean(paper?.dark);
  const layer = { width: PAGE.width, height: PAGE.height, transform: `scale(${scale})`, '--one': `${1 / (scale || 1)}px` } as React.CSSProperties;
  const pick = (id: string, label: string) => (editing && !editing.drawing ? {
    'data-id': id, tabIndex: 0, role: 'button', 'aria-label': label, 'aria-pressed': chosen === id, onFocus: () => editing.onFocus(id),
  } : {});
  // A schedule that is gone takes its sticker with it.
  const items = withEvents(page, lines).items.filter((one) => one.kind !== 'event' || (!one.hidden && lines.some((line) => line.id === one.id)));
  const selected = items.find((one) => one.id === chosen);
  return (
    <div ref={frame} className={`leaf${editing?.drawing ? ' drawing-now' : ''}`} {...editing?.stage}>
      <div className="sheet" style={{ backgroundImage: background ? `url("${background}")` : undefined }}>
        <div className="layer" style={layer}>
          {items.map((one) => <Thing key={one.id} item={one} dark={dark} lines={lines} catalog={catalog} pick={pick(one.id, nameOf(one, catalog, lines))} />)}
          {editing?.live && <div className="thing drawing" style={{ left: 0, top: 0, width: PAGE.width, height: PAGE.height }}><Lines strokes={[editing.live]} high={PAGE.height / PAGE.width} /></div>}
        </div>
      </div>
      {editing && (
        <div className="layer over" style={layer} aria-hidden>
          {selected && <Thing item={selected} dark={dark} lines={lines} catalog={catalog} ghost />}
        </div>
      )}
    </div>
  );
}

// A ghost is the picked thing once more, invisible, above everything: it carries the frame and the handles.
const Handles = () => (
  <>
    <i className="handle turn" data-handle="turn" />
    <i className="handle size" data-handle="size" />
  </>
);

function Thing({ item, lines, catalog, dark, ghost = false, pick = {} }: { item: DiaryItem; lines: DiaryLine[]; catalog: Catalog; dark: boolean; ghost?: boolean; pick?: object }) {
  const at = { left: item.x * PAGE.width, top: item.y * PAGE.height, transform: `translate(-50%, -50%) rotate(${item.r}deg)` };
  const className = `thing ${item.kind}${ghost ? ' ghost' : ''}`;
  if (item.kind === 'text') {
    return <div className={className} style={{ ...at, fontSize: item.size * PAGE.width, color: item.color }} {...pick}><span>{item.text}</span>{ghost && <Handles />}</div>;
  }
  if (item.kind === 'event') {
    const line = lines.find((one) => one.id === item.id);
    return (
      <div className={className} style={{ ...at, width: item.w * PAGE.width, fontSize: item.w * PAGE.width * 0.085 }} {...pick}>
        {line && <EventBody item={item} line={line} catalog={catalog} dark={dark} />}
        {ghost && <Handles />}
      </div>
    );
  }
  if (item.kind === 'drawing') {
    return (
      <div className={className} style={{ ...at, width: item.w * PAGE.width, height: item.w * item.a * PAGE.width }} {...pick}>
        {ghost ? <Handles /> : <Lines strokes={item.strokes} high={item.a} hold={Math.round(26 * PARTS / (item.w * PAGE.width))} />}
      </div>
    );
  }
  const src = picture('stickers', catalog.stickers.find((s) => s.id === item.name));
  return (
    <div className={className} style={{ ...at, width: item.w * PAGE.width, height: item.w * PAGE.width }} {...pick}>
      {/* eslint-disable-next-line @next/next/no-img-element -- a small local picture that needs no optimizer */}
      {src && <img src={src} alt={nameOf(item, catalog, lines)} draggable={false} />}
      {ghost && <Handles />}
    </div>
  );
}

/** The lines of a drawing. Only the lines can be touched, at least `hold` wide, so what lies between them can still be picked. */
const Lines = memo(function Lines({ strokes, high, hold = 0 }: { strokes: Stroke[]; high: number; hold?: number }) {
  return (
    <svg viewBox={`0 0 ${PARTS} ${PARTS * high}`} aria-hidden>
      {strokes.map(({ c, t, m, p }, n) => {
        const d = path(p);
        return (
          <g key={n}>
            <path d={d} stroke={c} strokeWidth={t} opacity={m ? 0.45 : undefined} />
            {hold > 0 && <path className="hold" d={d} strokeWidth={Math.max(t, hold)} />}
          </g>
        );
      })}
    </svg>
  );
});

// The picture on a schedule sticker, by category: ids from the sticker list.
const PICTURES: Record<string, string> = { 'Class Study': 'book', Careers: 'pencil', Relationship: 'heart', Lifestyle: 'coffee' };

function EventBody({ item, line, catalog, dark }: { item: EventItem; line: DiaryLine; catalog: Catalog; dark: boolean }) {
  const find = (id: string | undefined) => picture('stickers', catalog.stickers.find((s) => s.id === id));
  const icon = item.look === 'text' ? '' : find(PICTURES[line.domain]);
  const stamp = line.done ? find('done') : '';
  return (
    <div className={`plan ${item.look}${line.done ? ' done' : ''}${dark ? ' on-dark' : ''}`} data-domain={line.domain}
      style={item.color ? { '--dot': item.color } as React.CSSProperties : undefined}>
      {/* eslint-disable-next-line @next/next/no-img-element -- a small local picture that needs no optimizer */}
      {icon && <img src={icon} alt="" draggable={false} />}
      <p><small>{line.when}</small><b>{line.title}</b></p>
      {/* eslint-disable-next-line @next/next/no-img-element -- a small local picture that needs no optimizer */}
      {stamp && <img className="stamp" src={stamp} alt="완료" draggable={false} />}
    </div>
  );
}
