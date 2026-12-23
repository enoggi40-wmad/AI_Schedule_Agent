'use client';
import { useEffect, useState } from 'react';
import { ApiError, start, words } from '@/lib/api';
import { today } from '@/lib/dates';
import type { Screen } from '@/lib/types';
import { CalendarScreen } from './CalendarScreen';
import { Chat } from './Chat';
import { DayScreen } from './DayScreen';
import { Guide, guideSeen } from './Guide';
import { StoreProvider } from './store';
import { TodoScreen } from './TodoScreen';

type Tab = Screen['page'];
const TABS: [Tab, string, string][] = [['today', '일정', '☀'], ['calendar', '캘린더', '▦'], ['todo', '할 일', '✓']];

export default function App() {
  const [ready, setReady] = useState<'wait' | 'yes' | 'lost' | string>('wait');
  const [tab, setTab] = useState<Tab>('today');
  const [day, setDay] = useState(today);
  const [month, setMonth] = useState(today);
  const [picked, setPicked] = useState<string | null>(null);
  const [chat, setChat] = useState(false);
  const [guide, setGuide] = useState(false);

  const begin = (fresh = false) => start(fresh).then(() => { setReady('yes'); setGuide(!guideSeen()); },
    (error) => setReady(error instanceof ApiError && error.status === 410 ? 'lost' : words(error)));
  useEffect(() => { void begin(); }, []);

  function goTo(screen: Screen) {
    setTab(screen.page);
    if (screen.page === 'today') setDay(screen.day ?? today());
    if (screen.page === 'calendar') {
      setMonth(screen.day ?? today());
      setPicked(screen.day);
    }
    setChat(false);
  }

  if (ready !== 'yes') {
    return (
      <main style={{ alignContent: 'center' }}>
        {ready === 'wait' ? <p className="muted" role="status" style={{ textAlign: 'center' }}>일정을 여는 중…</p> : ready === 'lost' ? (
          <section className="box empty" role="alert">
            <h2>이 기기의 일정을 찾지 못했어요</h2>
            <p className="muted">일정이 지워졌다는 뜻은 아닐 수 있어요. 먼저 다시 열어 보세요. 새로 시작하면 이 기기에서는 전 일정으로 돌아갈 수 없어요.</p>
            <button className="main" onClick={() => { setReady('wait'); void begin(); }}>다시 열기</button>
            <button onClick={() => { if (confirm('빈 일정으로 새로 시작할까요? 이 기기에서는 전 일정으로 돌아갈 수 없어요.')) { setReady('wait'); void begin(true); } }}>빈 일정으로 새로 시작</button>
          </section>
        ) : (
          <section className="box empty" role="alert">
            <h2>지금은 열 수 없어요</h2>
            <p className="muted">{ready}</p>
            <button className="main" onClick={() => { setReady('wait'); void begin(); }}>다시 열기</button>
          </section>
        )}
      </main>
    );
  }
  return (
    <StoreProvider openChat={() => setChat(true)} openGuide={() => setGuide(true)} goTo={goTo}>
      {tab === 'today' && <DayScreen day={day} setDay={setDay} />}
      {tab === 'calendar' && <CalendarScreen picked={picked} setPicked={setPicked} month={month} setMonth={setMonth} />}
      {tab === 'todo' && <TodoScreen />}
      <nav className="tabs" aria-label="화면"><div>
        {TABS.map(([key, label, icon]) => (
          <button key={key} aria-current={tab === key ? 'page' : undefined} onClick={() => { setTab(key); setPicked(null); }}>
            <span aria-hidden>{icon}</span>{label}</button>
        ))}
      </div></nav>
      {!chat && <button className="fab" aria-label="AI로 일정 관리" onClick={() => setChat(true)} />}
      {guide && <Guide onClose={() => setGuide(false)} onStart={() => setChat(true)} />}
      <Chat open={chat} shownDay={tab === 'today' ? day : null} onClose={() => setChat(false)} />
    </StoreProvider>
  );
}
