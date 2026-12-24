'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { CUT_OFF } from '@/lib/api';
import { today } from '@/lib/dates';
import { address, HOME, isPlan, keepPlan, lastPlan, placeIn, PLANS, type Place } from '@/lib/place';
import { CalendarScreen } from './CalendarScreen';
import { Chat } from './Chat';
import { DayScreen } from './DayScreen';
import { DiaryScreen } from './DiaryScreen';
import { Gate } from './Gate';
import { Guide, guideSeen } from './Guide';
import { answerIn, KakaoAnswer, type Answer } from './Kakao';
import { MainScreen, QuestScreen } from './MainScreen';
import { SettingsScreen } from './SettingsScreen';
import { StoreProvider } from './store';
import { TodoScreen } from './TodoScreen';

/** What a step in the history was, so closing it can go back instead of adding one more step. */
type Step = { chat?: true; panel?: true; inside?: true };
const step = () => (history.state ?? {}) as Step;
const orNull = (day: string) => (day === today() ? null : day);

const Tab = ({ label, icon, on, open }: { label: string; icon: string; on: boolean; open: () => void }) => (
  <button aria-current={on ? 'page' : undefined} onClick={open}><span aria-hidden>{icon}</span>{label}</button>
);

export default function App() {
  const [cutOff, setCutOff] = useState(false);
  const [place, setPlace] = useState<Place | null>(null); // the address is not known on the server
  const [day, setDay] = useState(today);
  const [month, setMonth] = useState(today);
  const [page, setPage] = useState(today);
  const [chat, setChat] = useState(false);
  const [guide, setGuide] = useState(false);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const here = useRef<{ step: Step; url: string }>({ step: {}, url: '/' });

  const show = useCallback((next: Place) => {
    setPlace(next);
    if (next.page === 'today') setDay(next.day ?? today());
    if (next.page === 'diary') setPage(next.day ?? today());
    if (next.page === 'calendar' && next.day) setMonth(next.day);
    if (isPlan(next.page)) keepPlan(next.page);
  }, []);

  useEffect(() => {
    const cut = () => setCutOff(true);
    const back = () => {
      // Back closes an open window first; the diary editor saves on its way out.
      const box = [...document.querySelectorAll('dialog[open]')].pop();
      if (box) {
        history.pushState(here.current.step, '', here.current.url);
        box.dispatchEvent(new Event('cancel', { cancelable: true }));
        return;
      }
      const next = placeIn(location.hash);
      if (address(next) === '/' && location.hash) history.replaceState(null, '', '/');
      here.current = { step: step(), url: address(next) };
      setChat(Boolean(step().chat));
      show(next);
    };
    const start = placeIn(location.hash);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- what this browser has stored is not known on the server
    setGuide(!guideSeen());
    setAnswer((was) => was ?? answerIn(location.hash));
    // An invite opened in a browser that is connected already: it keeps its own schedule, and the code leaves the address bar.
    history.replaceState(null, '', address(start));
    here.current = { step: {}, url: address(start) };
    show(start);
    addEventListener(CUT_OFF, cut);
    addEventListener('popstate', back);
    return () => {
      removeEventListener(CUT_OFF, cut);
      removeEventListener('popstate', back);
    };
  }, [show]);

  function go(next: Place, { replace = false, as = {} as Step } = {}) {
    const url = address(next);
    const over = replace || step().chat || url === here.current.url; // the chat's own step gives way to where it leads
    history[over ? 'replaceState' : 'pushState'](as, '', url);
    here.current = { step: as, url };
    setChat(false);
    show(next);
  }
  function openChat() {
    if (chat) return;
    history.pushState({ chat: true }, '', here.current.url);
    here.current = { step: { chat: true }, url: here.current.url };
    setChat(true);
  }
  const closeChat = () => { if (step().chat) history.back(); else setChat(false); };
  function setPicked(next: string | null) {
    if (next) go({ page: 'calendar', day: next }, place?.day ? { replace: true, as: step() } : { as: { panel: true } });
    else if (step().panel) history.back();
    else go({ page: 'calendar', day: null }, { replace: true });
  }
  const inside = (page: 'settings' | 'quest') => go({ page, day: null }, { as: { inside: true } });
  const leave = () => { if (step().inside) history.back(); else go(HOME, { replace: true }); };
  const toPlan = (plan = lastPlan()) => go({ page: plan, day: plan === 'today' ? orNull(day) : null });

  if (cutOff) return <Gate />;
  const at = place?.page;
  return (
    <StoreProvider openChat={openChat} openGuide={() => setGuide(true)} goTo={(screen) => go({ page: screen.page, day: screen.day })}>
      {at && isPlan(at) && (
        <div className="switch" role="group" aria-label="스케쥴러 보기">
          {PLANS.map(([key, label]) => <button key={key} aria-pressed={at === key} onClick={() => toPlan(key)}>{label}</button>)}
        </div>
      )}
      {at === 'home' && <MainScreen openQuest={() => inside('quest')} openSettings={() => inside('settings')} />}
      {at === 'settings' && <SettingsScreen onBack={leave} />}
      {at === 'quest' && <QuestScreen onBack={leave} />}
      {at === 'today' && <DayScreen day={day} setDay={(next) => go({ page: 'today', day: orNull(next) }, { replace: true })} />}
      {at === 'calendar' && <CalendarScreen picked={place!.day} setPicked={setPicked} month={month} setMonth={setMonth} />}
      {at === 'todo' && <TodoScreen />}
      {at === 'diary' && <DiaryScreen key={page} day={page} setDay={(next) => go({ page: 'diary', day: orNull(next) }, { replace: true })} />}
      <nav className="tabs" aria-label="화면"><div>
        <Tab label="오늘의 하루" icon={'☀\uFE0E'} on={at === 'home' || at === 'settings' || at === 'quest'} open={() => go(HOME)} />
        <Tab label="스케쥴러" icon="▦" on={at !== undefined && isPlan(at)} open={() => toPlan()} />
        <Tab label="다이어리" icon={'✎\uFE0E'} on={at === 'diary'} open={() => go({ page: 'diary', day: orNull(page) })} />
      </div></nav>
      {!chat && at !== undefined && at !== 'home' && <button className="fab" aria-label="하루랑 대화하기" onClick={openChat} />}
      {answer && <KakaoAnswer answer={answer} onClose={() => setAnswer(null)} />}
      {guide && !answer && <Guide onClose={() => setGuide(false)} onStart={openChat} />}
      <Chat open={chat} shownDay={at === 'home' || at === 'quest' ? today() : at === 'today' ? day : at === 'diary' ? page : null} onClose={closeChat} />
    </StoreProvider>
  );
}
