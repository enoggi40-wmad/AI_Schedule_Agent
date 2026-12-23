'use client';
import { useEffect, useState } from 'react';
import { api } from '@/lib/api';
import type { Card, FreeTime, Session, Todo } from '@/lib/types';
import { EditDialog } from './EditDialog';
import { Dialog, useStore } from './store';

type One = { todo: Todo; session: Session };

/** Two saved schedules at the same time: say so, and let the user pick which one moves. */
export function OverlapAlert({ cards, pairs }: { cards: Card[]; pairs: [number, number][] }) {
  const [open, setOpen] = useState<[One, One] | null>(null);
  const find = (id: number) => cards.flatMap((card) => card.sessions.map((session) => ({ todo: card.todo, session })))
    .find((one) => one.session.id === id);
  return (
    <>
      {pairs.map(([a, b]) => {
        const [first, second] = [find(a), find(b)];
        if (!first || !second) return null;
        return (
          <div key={`${a}-${b}`} className="alert row" role="alert">
            <span className="grow">시간이 겹쳐요: ‘{first.todo.title}’ {first.session.interval}, ‘{second.todo.title}’ {second.session.interval}</span>
            <button onClick={() => setOpen([first, second])}>옮기기</button>
          </div>
        );
      })}
      {open && <MoveDialog pair={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function MoveDialog({ pair, onClose }: { pair: [One, One]; onClose: () => void }) {
  const { change } = useStore();
  const [one, setOne] = useState<One | null>(null);
  const [times, setTimes] = useState<FreeTime[] | null>(null);
  const [own, setOwn] = useState(false);
  useEffect(() => {
    if (!one) return;
    let current = true;
    api<{ times: FreeTime[] }>(`/todos/${one.todo.id}/sessions/${one.session.id}/free`).then(
      (found) => { if (current) setTimes(found.times); }, () => { if (current) setTimes([]); });
    return () => { current = false; };
  }, [one]);
  if (one && own) return <EditDialog todo={one.todo} sessions={[one.session]} start="time" onClose={onClose} />;
  if (!one) {
    const movable = pair.filter(({ todo, session }) => !todo.fixed && !session.fixed);
    return (
      <Dialog title="어느 일정을 옮길까요?" onClose={onClose}>
        <div className="menu">{movable.map((item) => (
          <button key={item.session.id} onClick={() => setOne(item)}>{item.todo.title}<br /><small>{item.session.interval}</small></button>
        ))}</div>
        {movable.length === 0 && <p className="muted">둘 다 움직이지 않게 정해 둔 일정이라 옮길 수 없어요.</p>}
        <button className="plain" onClick={onClose}>그대로 두기</button>
      </Dialog>
    );
  }
  return (
    <Dialog title={`‘${one.todo.title}’ 언제로 옮길까요?`} onClose={onClose}>
      <p className="muted">{times === null ? '비어 있는 시간을 찾는 중…' : times.length ? '이날 비어 있는 시간이에요.' : '이날은 비어 있는 시간이 없어요.'}</p>
      <div className="menu">
        {times?.map((slot) => (
          <button key={slot.time} onClick={() => { onClose(); void change(`/todos/${one.todo.id}/sessions/${one.session.id}`, 'PATCH',
            { start_time: slot.time, version: one.todo.version }); }}>{slot.interval}</button>
        ))}
        <button onClick={() => setOwn(true)}>날짜나 시간 직접 고르기</button>
      </div>
      <button className="plain" onClick={() => { setOne(null); setTimes(null); }}>뒤로</button>
    </Dialog>
  );
}
