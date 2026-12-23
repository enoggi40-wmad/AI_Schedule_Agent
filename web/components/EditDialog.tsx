'use client';
import { useEffect, useState } from 'react';
import { api, words } from '@/lib/api';
import { today } from '@/lib/dates';
import type { FreeTime, Item, PlaceMap, Session, Todo } from '@/lib/types';
import { Dialog, useStore } from './store';

export const DOMAINS = [['Class Study', '공부'], ['Careers', '진로·일'], ['Relationship', '사람·관계'], ['Lifestyle', '생활']] as const;
const FIELDS = [['title', '제목'], ['domain', '분류'], ['time', '날짜·시간'], ['place', '장소'], ['deadline', '마감일'],
  ['details', '세부 할 일·노트']] as const;
type Field = (typeof FIELDS)[number][0];

/** Pick one thing to change, then change it: one save is one [되돌리기]. */
export function EditDialog({ todo, sessions, onClose, start = null, extra }: {
  todo: Todo; sessions: Session[]; onClose: () => void; start?: Field | null; extra?: React.ReactNode;
}) {
  const [field, setField] = useState<Field | null>(start);
  const [sid, setSid] = useState(sessions[0]?.id);
  const session = sessions.find((s) => s.id === sid);
  if (!field) {
    return (
      <Dialog title={`‘${todo.title}’에서 무엇을 바꿀까요?`} onClose={onClose}>
        <div className="menu">{FIELDS.map(([key, label]) => <button key={key} onClick={() => setField(key)}>{label}</button>)}{extra}</div>
        <button className="plain" onClick={onClose}>닫기</button>
      </Dialog>
    );
  }
  return (
    <Dialog title={FIELDS.find(([key]) => key === field)![1]} onClose={onClose}>
      {sessions.length > 1 && (field === 'time' || field === 'place') && (
        <label>어느 일정을 바꿀까요?
          <select value={sid} onChange={(event) => setSid(Number(event.target.value))}>
            {sessions.map((s) => <option key={s.id} value={s.id}>{s.interval}</option>)}
          </select>
        </label>
      )}
      <FieldForm key={sid} field={field} todo={todo} session={session} onClose={onClose} />
    </Dialog>
  );
}

function FieldForm({ field, todo, session, onClose }: { field: Field; todo: Todo; session?: Session; onClose: () => void }) {
  const { change } = useStore();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [free, setFree] = useState<FreeTime[]>([]);
  const [clock, setClock] = useState(session?.start_time);
  const [items, setItems] = useState<Item[]>([...todo.items, { title: '', progress: '미진행' }]);

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name: string) => String(form.get(name) ?? '').trim();
    const path = `/todos/${todo.id}`;
    const { version } = todo;
    setBusy(true);
    setError('');
    try {
      if (field === 'time') {
        const time = { date: value('date'), start_time: value('start'), minutes: Number(value('minutes')), version };
        await (session ? change(`${path}/sessions/${session.id}`, 'PATCH', time, { throwErrors: true })
          : change(`${path}/sessions`, 'POST', { ...time, location: todo.location }, { throwErrors: true }));
      } else if (field === 'place' && session) {
        await change(`${path}/sessions/${session.id}`, 'PATCH', { location: value('place'), version }, { throwErrors: true });
      } else {
        const body = field === 'place' ? { location: value('place') }
          : field === 'details' ? { items: items.map((i) => ({ ...i, title: i.title.trim() })).filter((i) => i.title), notes: String(form.get('notes') ?? '') }
            : { [field]: value(field) };
        await change(path, 'PATCH', { ...body, version }, { throwErrors: true });
      }
      onClose();
    } catch (problem) {
      setError(words(problem));
      setBusy(false);
      // The time is taken: show when this schedule would fit on that day.
      if (field === 'time' && session) {
        api<{ times: FreeTime[] }>(`${path}/sessions/${session.id}/free?day=${value('date')}`).then((found) => setFree(found.times), () => setFree([]));
      }
    }
  }

  return (
    <form className="stack" onSubmit={(event) => void save(event)}>
      {field === 'title' && <label>제목<input name="title" defaultValue={todo.title} required maxLength={200} autoFocus /></label>}
      {field === 'domain' && <DomainSelect value={todo.domain} />}
      {field === 'time' && <TimeInputs key={clock} date={session?.date} start={clock} minutes={session?.minutes ?? (todo.minutes || 60)} />}
      {field === 'place' && (
        <label>{session ? '이 일정의 장소' : '장소'}
          <PlaceInput value={session ? session.location : todo.location} hint="예: 학교 (비우면 어디서나)" />
        </label>
      )}
      {field === 'deadline' && <label>마감일 (비우면 없어져요)<input type="date" name="deadline" defaultValue={todo.deadline} /></label>}
      {field === 'details' && (
        <>
          <div className="stack">
            {items.map((item, index) => (
              <input key={index} value={item.title} maxLength={200} aria-label={`세부 할 일 ${index + 1}번`}
                placeholder={index === items.length - 1 ? '세부 할 일 추가' : '비우면 지워져요'}
                onChange={(event) => {
                  const next = items.map((old, n) => (n === index ? { ...old, title: event.target.value } : old));
                  if (next[next.length - 1].title) next.push({ title: '', progress: '미진행' });
                  setItems(next);
                }} />
            ))}
          </div>
          <label>노트<textarea name="notes" defaultValue={todo.notes} rows={4} maxLength={5000} /></label>
        </>
      )}
      {error && <p className="alert" role="alert">{error}</p>}
      {free.length > 0 && <div className="stack"><small>이날 비어 있는 시간</small><div className="buttons">
        {free.map((slot) => <button type="button" key={slot.time} onClick={() => { setClock(slot.time); setError(''); setFree([]); }}>{slot.interval}</button>)}
      </div></div>}
      <div className="buttons even">
        <button type="button" onClick={onClose}>취소</button>
        <button className="main" disabled={busy}>저장</button>
      </div>
    </form>
  );
}

export function DomainSelect({ value }: { value: string }) {
  return (
    <label>분류
      <select name="domain" defaultValue={value}>{DOMAINS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select>
    </label>
  );
}

export function TimeInputs({ date, start, minutes }: { date?: string; start?: string; minutes: number }) {
  return (
    <>
      <label>날짜<input type="date" name="date" required defaultValue={date ?? today()} /></label>
      <div className="row">
        <label className="grow">시작 시각<input type="time" name="start" required defaultValue={start} /></label>
        <label className="grow">몇 분 동안<input type="number" name="minutes" required min={1} max={1440} defaultValue={minutes} inputMode="numeric" /></label>
      </div>
    </>
  );
}

/** A place, with the saved ones offered while typing. */
export function PlaceInput({ value = '', hint }: { value?: string; hint: string }) {
  const [names, setNames] = useState<string[]>([]);
  useEffect(() => {
    api<PlaceMap>('/places').then((map) => setNames(map.places.map((place) => place.name).filter((name) => name !== '어디서나')), () => {});
  }, []);
  return (
    <>
      <input name="place" defaultValue={value} maxLength={100} placeholder={hint} list="saved-places" />
      <datalist id="saved-places">{names.map((name) => <option key={name} value={name} />)}</datalist>
    </>
  );
}
