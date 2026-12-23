'use client';
import { useState } from 'react';
import type { Session, State, Todo } from '@/lib/types';
import { EditDialog } from './EditDialog';
import { useStore } from './store';
import { usePress } from './usePress';

export const PressHint = () => <p className="muted" style={{ textAlign: 'center' }}>카드를 꾹 누르면 바로 수정하거나 지울 수 있어요. PC는 오른쪽 클릭이에요.</p>;

/** One to-do as a line that opens. `scope`: what [삭제] removes, one schedule of the day or the whole to-do. */
export function TodoCard({ todo, sessions, when, scope, lastDay = true, nextSession }: {
  todo: Todo; sessions: Session[]; when: string; scope: 'session' | 'todo'; lastDay?: boolean; nextSession?: Session | null;
}) {
  const { change } = useStore();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const done = todo.progress === '완료';
  const press = usePress(() => { if (!done) setEditing(true); });
  const setProgress = (progress: State) => change(`/todos/${todo.id}`, 'PATCH', { progress, version: todo.version },
    { saved: `‘${todo.title}’ ${progress === '완료' ? '끝냈어요.' : '다시 할 일로 돌렸어요.'}` });
  const place = sessions.map((s) => s.location).find(Boolean) || todo.location;
  const facts = [todo.domain_label, place, todo.deadline && `마감 ${todo.deadline}${todo.deadline_time && ' ' + todo.deadline_time}`,
    sessions.length > 0 && `${sessions.reduce((sum, s) => sum + s.minutes, 0)}분`].filter(Boolean).join(' · ');
  const remove = (path: string) => { setEditing(false); void change(path, 'DELETE'); };
  const removes = scope === 'todo'
    ? <button className="danger" onClick={() => remove(`/todos/${todo.id}?version=${todo.version}`)}>삭제</button>
    : sessions.map((s) => (
      <button key={s.id} className="danger" onClick={() => remove(`/todos/${todo.id}/sessions/${s.id}`)}>
        {sessions.length > 1 ? `${s.start_time} 일정 삭제` : '일정 삭제'}
      </button>
    ));
  return (
    <article className={done ? 'card done' : 'card'} data-domain={todo.domain}>
      <button {...press} aria-expanded={open} onClick={() => setOpen(!open)}>
        {when && <span className="when">{when}</span>}
        <span className="name">{todo.title}</span>
        <span aria-hidden className="muted">{open ? '▴' : '▾'}</span>
      </button>
      {open && (
        <div className="inside">
          <small>{facts}</small>
          {todo.items.length > 0 && (
            <div>
              <small>세부 할 일 {todo.items_label}</small>
              {todo.items.map((item, index) => (
                <label key={item.title} className={item.progress === '완료' ? 'check done' : 'check'}>
                  <input type="checkbox" checked={item.progress === '완료'} onChange={(event) => void change(
                    `/todos/${todo.id}/tick`, 'POST', { index, title: item.title, done: event.target.checked })} />
                  <span>{item.title}</span>
                </label>
              ))}
            </div>
          )}
          {todo.notes && <p className="note">{todo.notes}</p>}
          <div className="buttons">
            {done ? <button onClick={() => void setProgress('미진행')}>다시 할 일로</button>
              : <button className="main" onClick={() => void setProgress('완료')}>{lastDay ? '완료' : '남은 날까지 모두 완료'}</button>}
            {!done && <button onClick={() => setEditing(true)}>수정</button>}
            {(scope === 'todo' || !done) && removes}
          </div>
        </div>
      )}
      {editing && <EditDialog todo={todo} sessions={scope === 'todo' ? (nextSession ? [nextSession] : []) : sessions}
        onClose={() => setEditing(false)} extra={removes} />}
    </article>
  );
}
