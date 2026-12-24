'use client';
import { useState } from 'react';
import type { Quest } from '@/lib/types';
import { Start } from './DayScreen';
import { useData, useStore, Waiting } from './store';
import { PlaceList } from './PlaceList';
import { PressHint, TodoCard } from './TodoCard';

export function TodoScreen() {
  const { data, error, again } = useData<Quest>('/quest');
  const [showDone, setShowDone] = useState(false);
  const { openGuide } = useStore();
  if (!data) return <main><header><h1>할 일</h1></header><Waiting error={error} again={again} /></main>;
  if (!data.todos.length) return <main><header><h1>할 일</h1></header><Start line="할 일이 생기면 여기에서 한눈에 볼 수 있어요." /><PlaceList /></main>;
  const left = data.todos.filter((todo) => todo.progress !== '완료');
  const done = data.todos.filter((todo) => todo.progress === '완료');
  const urgent = data.urgent.flatMap(({ todo_id, tag }) => left.filter((todo) => todo.id === todo_id).map((todo) => ({ todo, tag })));
  const rest = left.filter((todo) => !urgent.some((item) => item.todo.id === todo.id));
  const card = (todo: Quest['todos'][number], when: string) => (
    <TodoCard key={todo.id} todo={todo} sessions={[]} when={when} scope="todo" nextSession={todo.next_session} />
  );
  return (
    <main>
      <header><h1>할 일</h1></header>
      <p className="muted">남은 할 일 {data.left}개</p>
      {urgent.length > 0 && <h2>급한 일</h2>}
      {urgent.map(({ todo, tag }) => card(todo, tag))}
      {rest.length > 0 && urgent.length > 0 && <h2>나머지</h2>}
      {rest.map((todo) => card(todo, todo.when))}
      {done.length > 0 && <button className="fold" aria-expanded={showDone} onClick={() => setShowDone(!showDone)}>{showDone ? '▾' : '▸'} 완료 {done.length}개</button>}
      {showDone && done.map((todo) => card(todo, ''))}
      {left.length > 0 && <PressHint />}
      <PlaceList />
      <button className="plain" onClick={openGuide}>사용법 보기</button>
    </main>
  );
}
