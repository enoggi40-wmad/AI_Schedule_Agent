'use client';
import { Fragment, useEffect, useState } from 'react';
import { addMonths, monthGrid, today } from '@/lib/dates';
import type { CalendarDay, Card, Catalog, DiaryMarks, Month } from '@/lib/types';
import { AddDialog } from './AddDialog';
import { DOMAINS } from './EditDialog';
import { OverlapAlert } from './OverlapAlert';
import { picture } from './DiaryPaper';
import { useData, useStore, Waiting } from './store';
import { TodoCard } from './TodoCard';

const MAX_DOTS = 4;

export function CalendarScreen({ picked, setPicked, month, setMonth }: {
  picked: string | null; setPicked: (day: string | null) => void; month: string; setMonth: (month: string) => void;
}) {
  const { first, last, cells } = monthGrid(month);
  const { data, error, again } = useData<Month>(`/calendar?start=${first}&end=${last}`);
  const diary = useData<DiaryMarks>(`/diary?start=${first}&end=${last}`).data;
  const stickers = useData<Catalog>('/diary/catalog').data?.stickers ?? [];
  const decorated = new Map(diary?.days.map((d) => [d.day, stickers.find((s) => s.id === d.sticker)]));
  // One circle per to-do and day, filled when it is due that day.
  const marks = new Map<string, Map<number, { domain: string; due: boolean; text: string[] }>>();
  const mark = (day: string, id: number, domain: string, text: string, due = false) => {
    const dots = marks.get(day) ?? marks.set(day, new Map()).get(day)!;
    const dot = dots.get(id) ?? dots.set(id, { domain, due: false, text: [] }).get(id)!;
    dot.due ||= due;
    dot.text.push(text);
  };
  data?.sessions.forEach((s) => mark(s.date, s.todo_id, s.domain, `${s.interval} ${s.title}`));
  data?.deadlines.forEach((d) => mark(d.deadline, d.id, d.domain, `마감 ${d.title}`, true));
  return (
    <main>
      <header className="month-head">
        <button className="icon" aria-label="이전 달" onClick={() => setMonth(addMonths(month, -1))}>◀</button>
        <h1>{Number(first.slice(0, 4))}년 {Number(first.slice(5, 7))}월</h1>
        <button className="icon" aria-label="다음 달" onClick={() => setMonth(addMonths(month, 1))}>▶</button>
      </header>
      <div className="legend">
        {DOMAINS.map(([key, label]) => <span key={key}><i className="dot" data-domain={key} />{label}</span>)}
        <span><i className="dot due" />마감</span>
      </div>
      {error && <Waiting error={error} again={again} />}
      <div className="grid">
        {[...'월화수목금토일'].map((name) => <div key={name} className="head">{name}</div>)}
        {cells.map((day, n) => {
          if (!day) return <div key={n} />;
          const dots = [...(marks.get(day)?.values() ?? [])];
          return (
            <button key={day} className={[day === today() && 'today', day === picked && 'picked'].filter(Boolean).join(' ')}
              aria-label={[`${Number(day.slice(5, 7))}월 ${Number(day.slice(8))}일`, ...dots.flatMap((dot) => dot.text), decorated.has(day) && '다이어리 있음'].filter(Boolean).join(', ')}
              onClick={() => setPicked(day)}>
              {decorated.has(day) && <DiaryMark src={picture('stickers', decorated.get(day))} />}
              <span className="n">{Number(day.slice(8))}</span>
              <span className="dots">
                {dots.slice(0, MAX_DOTS).map((dot, i) => <i key={i} className={dot.due ? 'dot due' : 'dot'} data-domain={dot.domain} />)}
                {dots.length > MAX_DOTS && `+${dots.length - MAX_DOTS}`}
              </span>
            </button>
          );
        })}
      </div>
      <p className="muted" style={{ textAlign: 'center' }}>날짜를 누르면 그날 일정이 나와요.</p>
      {picked && <DayPanel key={picked} day={picked} onClose={() => setPicked(null)} />}
    </main>
  );
}

/** The small sign of a decorated day: a sticker of its page, or a pencil. */
function DiaryMark({ src }: { src: string }) {
  // eslint-disable-next-line @next/next/no-img-element -- a small local picture that needs no optimizer
  return <span className="decorated" aria-hidden>{src ? <img src={src} alt="" /> : '✎'}</span>;
}

function DayPanel({ day, onClose }: { day: string; onClose: () => void }) {
  const { data, error, again } = useData<CalendarDay>(`/calendar/${day}`);
  const { goTo } = useStore();
  const [adding, setAdding] = useState(false);
  const [more, setMore] = useState(false);
  useEffect(() => {
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape' && !document.querySelector('dialog[open]')) onClose(); };
    addEventListener('keydown', close);
    return () => removeEventListener('keydown', close);
  }, [onClose]);
  const show = (card: Card) => (
    <Fragment key={card.todo.id}>
      {card.travel_notes.map((note) => <p key={note} className="gap-note">🚶 {note}</p>)}
      <TodoCard todo={card.todo} sessions={card.sessions} scope={card.sessions.length ? 'session' : 'todo'} lastDay={card.last_day}
        when={card.sessions.map((s) => s.interval).join(', ') || card.label || ''} />
    </Fragment>
  );
  return (
    <aside className="panel" aria-label={`${data?.title ?? day} 일정`}>
      <div className="bar">
        <h2>{data?.title ?? `${Number(day.slice(5, 7))}월 ${Number(day.slice(8))}일`}</h2>
        {day >= today() && <button onClick={() => setAdding(true)}>+ 추가</button>}
        <button className="icon" aria-label="닫기" onClick={onClose}>✕</button>
      </div>
      <div className="body">
        {!data ? <Waiting error={error} again={again} /> : (
          <>
            <button className="fold" onClick={() => goTo({ page: 'diary', day })}>✎ 이날 다이어리 열기</button>
            {day >= today() && <OverlapAlert cards={data.cards} pairs={data.overlaps} />}
            {data.cards.map(show)}
            {data.cards.length === 0 && <p className="muted">이 날짜에 잡힌 일정이나 마감이 없어요.</p>}
            {data.ongoing.length > 0 && (
              <button className="fold" aria-expanded={more} onClick={() => setMore(!more)}>{more ? '▾' : '▸'} 이 기간에 하고 있는 할 일 {data.ongoing.length}개</button>
            )}
            {more && data.ongoing.map(show)}
          </>
        )}
      </div>
      {adding && <AddDialog date={day} onClose={() => setAdding(false)} />}
    </aside>
  );
}
