'use client';
import { today } from '@/lib/dates';
import type { Day, Quest } from '@/lib/types';
import { times } from './DayScreen';
import { useData, useStore, Waiting } from './store';
import { PressHint, TodoCard } from './TodoCard';

const useToday = () => useData<Day>(`/today?day=${today()}`);

/** 오늘의 하루: the room and two ways on. The schedule itself is in 스케쥴러. */
export function MainScreen({ openQuest, openSettings }: { openQuest: () => void; openSettings: () => void }) {
  const { openChat } = useStore();
  const { data, error } = useToday();
  const count = data?.first.length ?? 0;
  return (
    <main className="home">
      <header className="row">
        <span className="side" />
        <h1 className="grow" style={{ textAlign: 'center' }}>오늘의 하루</h1>
        <button className="icon settings" aria-label="설정" onClick={openSettings} />
      </header>
      <div className="room" aria-hidden />
      <button className="door" onClick={openChat}><b>하루랑 대화하기</b><small>말하면 일정으로 넣어 줘요</small></button>
      <button className="door" onClick={openQuest}><b>오늘의 퀘스트</b>
        <small>{error ? '불러오지 못했어요' : !data ? '불러오는 중…' : count ? `먼저 하면 좋은 일 ${count}개` : data.has_todos ? '지금은 비어 있어요' : '아직 퀘스트가 없어요'}</small></button>
    </main>
  );
}

/** What to do first today, picked by the server, as cards that can be finished here. */
export function QuestScreen({ onBack }: { onBack: () => void }) {
  const { openChat } = useStore();
  const { data, error, again } = useToday();
  const all = useData<Quest>('/quest');
  return (
    <main>
      <header className="row">
        <button className="icon" aria-label="뒤로" onClick={onBack}>◀</button>
        <h1 className="grow" style={{ textAlign: 'center' }}>오늘의 퀘스트</h1>
        <span className="side" />
      </header>
      {!data || !all.data ? <Waiting error={error ?? all.error} again={() => { again(); all.again(); }} /> : data.first.length === 0 ? (
        <section className="box on empty">
          <h2>{data.has_todos ? '지금은 퀘스트가 없어요' : '아직 퀘스트가 없어요'}</h2>
          <p className="muted">{data.has_todos ? data.first_empty : '하루에게 할 일을 말하면, 먼저 하면 좋은 일이 여기에 나와요.'}</p>
          <button className="main" onClick={openChat}>하루에게 할 일 말하기</button>
        </section>
      ) : (
        <>
          <p className="muted">먼저 하면 좋은 일이에요. 누르면 완료할 수 있어요.</p>
          {data.first.map(({ todo_id, reason }) => {
            const card = data.cards.find((one) => one.todo.id === todo_id);
            const todo = all.data!.todos.find((one) => one.id === todo_id);
            return (
              <div key={todo_id} className="quest">
                {card ? <TodoCard todo={card.todo} sessions={card.sessions.filter((s) => !s.done)} when={times(card.sessions)} scope="session" lastDay={card.last_day} />
                  : todo && <TodoCard todo={todo} sessions={[]} when={todo.when} scope="todo" nextSession={todo.next_session} />}
                <small>{reason}</small>
              </div>
            );
          })}
          <PressHint />
        </>
      )}
    </main>
  );
}
