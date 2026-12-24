'use client';
import { Fragment, useState } from 'react';
import { addDays, length, today, untilSession } from '@/lib/dates';
import type { Card, Day, Session } from '@/lib/types';
import { EditDialog } from './EditDialog';
import { useData, useStore, Waiting } from './store';
import { OverlapAlert } from './OverlapAlert';
import { PressHint, TodoCard } from './TodoCard';

export function Start({ line }: { line: string }) {
  const { openChat, openGuide } = useStore();
  return (
    <section className="box on empty">
      <h2>아직 일정이 없어요</h2>
      <p className="muted">{line}</p>
      <button className="main" onClick={openChat}>하루에게 첫 일정 말하기</button>
      <button className="plain" onClick={openGuide}>사용법 보기</button>
    </section>
  );
}

export const times = (sessions: Session[]) => sessions.map((s) => s.interval).join(', ');

/** The day's schedule that is left; for today with what is next and what to do first. */
export function DayList({ data, isToday }: { data: Day; isToday: boolean }) {
  const left = data.cards.filter((card) => card.todo.progress !== '완료');
  const now = isToday ? nextUp(data, left) : null;
  // The one to-do of the card above is not repeated as the only thing to do first.
  const first = data.first.length === 1 && data.first[0].todo_id === now?.card.todo.id ? [] : data.first;
  // The '지금' line goes before the first card that is still ahead.
  const ahead = isToday ? left.findIndex((card) => card.sessions.every((s) => s.done || untilSession(data.now, s).start > 0)) : -1;
  return (
    <>
      {data.date >= today() && <OverlapAlert cards={data.cards} pairs={data.overlaps} />}
      {isToday && <NowCard now={now} any={data.cards.length > 0} />}
      {isToday && (first.length > 0 || data.first_empty) && (
        <section className="box">
          <h2>오늘의 퀘스트</h2>
          {first.length > 0 ? (
            <ol className="first">{first.map((item, n) => (
              <li key={item.todo_id}><b>{n + 1}</b><div>{item.title}<br /><small>{item.reason}</small></div></li>
            ))}</ol>
          ) : <p className="muted">{data.first_empty}</p>}
        </section>
      )}
      {left.length > 0 && <h2>{isToday ? '남은 일정' : '일정'}</h2>}
      {left.map((card, n) => (
        <Fragment key={card.todo.id}>
          {n === ahead && n > 0 && <small style={{ color: 'var(--accent)', textAlign: 'center' }}>지금 {data.now.slice(11, 16)}</small>}
          {card.travel_notes.map((note) => <p key={note} className="gap-note">🚶 {note}</p>)}
          <TodoCard todo={card.todo} sessions={card.sessions.filter((s) => !s.done)} when={times(card.sessions)} scope="session" lastDay={card.last_day} />
        </Fragment>
      ))}
      {left.length > 0 && <PressHint />}
      {left.length === 0 && (data.cards.length > 0 ? <p className="muted">이 날짜의 일정을 모두 끝냈어요.</p>
        : !isToday && <p className="muted">이 날짜에 잡힌 일정이 없어요.</p>)}
    </>
  );
}

export function DayScreen({ day, setDay }: { day: string; setDay: (day: string) => void }) {
  const { data, error, again } = useData<Day>(`/today?day=${day}`);
  const [showDone, setShowDone] = useState(false);
  const isToday = day === today();
  const done = data?.cards.filter((card) => card.todo.progress === '완료') ?? [];
  return (
    <main>
      <header className="row">
        <button className="icon" aria-label="전날" onClick={() => setDay(addDays(day, -1))}>◀</button>
        <h1 className="grow" style={{ textAlign: 'center' }}>{data?.title ?? (isToday ? '오늘' : day)}</h1>
        <button className="icon" aria-label="다음 날" onClick={() => setDay(addDays(day, 1))}>▶</button>
      </header>
      {!isToday && <button className="plain" onClick={() => setDay(today())}>오늘로 돌아가기</button>}
      {!data ? <Waiting error={error} again={again} /> : !data.has_todos ? (
        <Start line="“내일 오후 3시에 교수님 면담 추가해줘”처럼 말하면 하루가 일정으로 넣어 줘요." />
      ) : (
        <>
          <DayList data={data} isToday={isToday} />
          {done.length > 0 && (
            <>
              <button className="fold" aria-expanded={showDone} onClick={() => setShowDone(!showDone)}>{showDone ? '▾' : '▸'} 완료 {done.length}개</button>
              {showDone && done.map((card) => <TodoCard key={card.todo.id} todo={card.todo} sessions={card.sessions} when={times(card.sessions)} scope="session" />)}
            </>
          )}
        </>
      )}
    </main>
  );
}

type Next = { card: Card; session: Session; start: number; end: number };

/** The schedule going on now, else the next one today. */
function nextUp(data: Day, left: Card[]): Next | null {
  const spans = left.flatMap((card) => card.sessions.filter((s) => !s.done).map((session) => ({ card, session, ...untilSession(data.now, session) })))
    .filter((span) => span.end > 0).sort((a, b) => a.start - b.start);
  return spans.find((span) => span.start <= 0) ?? spans[0] ?? null;
}

function NowCard({ now, any }: { now: Next | null; any: boolean }) {
  const { change } = useStore();
  const [editing, setEditing] = useState(false);
  if (!now) {
    return (
      <section className="box on now"><h2>지금 할 일</h2>
        <p className="muted">{any ? '오늘 남은 일정이 없어요. 수고했어요!' : '오늘 잡힌 일정이 없어요.'}</p></section>
    );
  }
  const { card: { todo, last_day, sessions }, session, start, end } = now;
  const last = last_day && !sessions.some((s) => !s.done && s.start_time > session.start_time);
  const place = session.location || todo.location;
  return (
    <section className="box on now">
      <div className="row"><h2 className="grow">{start <= 0 ? '지금 할 일' : '다음 할 일'}</h2>
        <b className="left">{start <= 0 ? `${length(end)} 남음` : `${length(start)} 뒤 시작`}</b></div>
      <p className="big">{todo.title}</p>
      <small>{session.interval}{place && ` · ${place}`}</small>
      <div className="buttons even">
        {last && <button className="main" onClick={() => void change(`/todos/${todo.id}`, 'PATCH', { progress: '완료', version: todo.version },
          { saved: `‘${todo.title}’ 끝냈어요.` })}>완료</button>}
        <button onClick={() => setEditing(true)}>수정</button>
      </div>
      {editing && <EditDialog todo={todo} sessions={[session]} onClose={() => setEditing(false)} />}
    </section>
  );
}
