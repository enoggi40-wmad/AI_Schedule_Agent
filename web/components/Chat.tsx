'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, words } from '@/lib/api';
import type { Answer, ChatForm, ChatState, Controls, Said, Screen } from '@/lib/types';
import { useStore } from './store';
import { useVoice } from './useVoice';

/** The one that would save something is only put in the box, for the user to change and send. */
const EXAMPLES = [{ text: '내일 뭐 있어?' }, { text: '지금 뭐부터 할까?' }, { text: '내일 3시에 면담 1시간', fill: true }];
const TOUCH = '(hover: none)';

/** The answers use only **bold** and _small print_. Everything stays text; nothing is read as HTML. */
function Words({ text }: { text: string }) {
  // '15:00–16:00' stays on one line.
  return text.replace(/(\d)([–~])(?=\d)/g, '$1\u2060$2\u2060').split(/(\*\*[^*\n]+\*\*|^_[^_\n]+_$)/m).map((part, n) => (
    part.startsWith('**') && part.endsWith('**') && part.length > 4 ? <strong key={n}>{part.slice(2, -2)}</strong>
      : /^_[^_\n]+_$/.test(part) ? <small key={n}>{part.slice(1, -1)}</small> : part));
}

type Props = { shownDay: string | null; onClose: () => void };

/** Closed, it is taken off the page, which also stops a recording that is still running. */
export function Chat({ open, ...props }: Props & { open: boolean }) {
  return open ? <Sheet {...props} /> : null;
}

/** iPhones slide the keyboard over the page: keep the chat inside the part that is still visible. */
function useVisible(box: React.RefObject<HTMLElement | null>, moved: () => void) {
  useEffect(() => {
    const view = window.visualViewport;
    if (!view) return;
    const fit = () => {
      const typing = innerHeight - view.height * view.scale > 120 || (view.height < 480 && document.activeElement?.closest('.chat') !== null);
      box.current?.classList.toggle('typing', typing);
      box.current?.style.setProperty('--visible', `${view.height}px`);
      box.current?.style.setProperty('--visible-top', `${view.offsetTop}px`);
      moved();
    };
    fit();
    view.addEventListener('resize', fit);
    view.addEventListener('scroll', fit);
    return () => { view.removeEventListener('resize', fit); view.removeEventListener('scroll', fit); };
  }, [box, moved]);
}

type Failed = { shown: string; again: () => void };

function Sheet({ shownDay, onClose }: Props) {
  const { refresh, goTo } = useStore();
  const [log, setLog] = useState<Said[]>([]);
  const [controls, setControls] = useState<Controls | null>(null);
  const [text, setText] = useState('');
  const [waiting, setWaiting] = useState(false);
  const [slow, setSlow] = useState(false);
  const [error, setError] = useState('');
  const [failed, setFailed] = useState<Failed | null>(null);
  const [stopping, setStopping] = useState(false);
  const [below, setBelow] = useState(false);
  const busy = useRef(false); // two quick presses reach here before the screen has changed
  const near = useRef(true);
  const box = useRef<HTMLElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  const load = useCallback(async () => {
    try {
      const state = await api<ChatState>('/chat');
      setLog(state.log);
      setControls(state);
    } catch (problem) {
      setError(words(problem));
    }
  }, []);

  // Opened: the server's conversation is the true one (it also knows about changes made on the screens).
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reads from the server, sets state when it answers
    void load();
    if (!matchMedia(TOUCH).matches) input.current?.focus(); // on a phone the keyboard would hide the conversation
  }, [load]);

  const follow = useCallback(() => { if (near.current && list.current) list.current.scrollTop = list.current.scrollHeight; }, []);
  useVisible(box, follow);
  // New words scroll into view, but not while older ones are being read.
  useEffect(() => { follow(); }, [follow, log, waiting, controls, error, failed]);
  useEffect(() => {
    if (!near.current && log.length && log[log.length - 1].role === 'assistant') setBelow(true);
  }, [log]);
  function scrolled() {
    const at = list.current;
    if (!at) return;
    near.current = at.scrollHeight - at.scrollTop - at.clientHeight < 60;
    if (near.current) setBelow(false);
  }
  function toEnd() { near.current = true; setBelow(false); follow(); }

  useEffect(() => { // the box grows with the text
    const at = input.current;
    if (!at) return;
    at.style.height = 'auto';
    at.style.height = `${at.scrollHeight + 2}px`;
  }, [text]);
  useEffect(() => {
    if (!waiting) return;
    const timer = setTimeout(() => setSlow(true), 8000);
    return () => { clearTimeout(timer); setSlow(false); };
  }, [waiting]);

  async function run(shown: string, request: () => Promise<Answer>) {
    if (busy.current) return;
    busy.current = true;
    toEnd();
    setWaiting(true);
    setError('');
    setFailed(null);
    setLog((old) => [...old, { role: 'user', text: shown }]);
    try {
      const answer = await request();
      setLog((old) => [...old, { role: 'assistant', text: answer.message }]);
      setControls(answer);
      if (answer.status === 'committed' || answer.status === 'undone') refresh();
      if (answer.goto) goTo(answer.goto);
    } catch (problem) {
      // The buttons were old: show the real conversation. Not answered: the sentence stays, with a button to send it again.
      if (problem instanceof ApiError && problem.status === 409) await load();
      else {
        setLog((old) => old.slice(0, -1));
        setFailed({ shown, again: () => void run(shown, request) });
      }
      setError(words(problem));
      refresh();
    } finally {
      busy.current = false;
      setWaiting(false);
      setStopping(false);
    }
  }

  const say = (sentence: string, more: object = {}, shown = sentence) => {
    const send_id = Array.from(crypto.getRandomValues(new Uint8Array(12)), (n) => n.toString(16).padStart(2, '0')).join(''); // sent again, it is not done twice
    return run(shown, () => api<Answer>('/chat', 'POST', { text: sentence, shown_day: shownDay, send_id, ...more }));
  };
  function stop() {
    setStopping(true);
    api('/chat/stop', 'POST').catch(() => setStopping(false));
  }
  const press = (send: string, label: string) => void say(send, { turn_id: controls?.turn_id }, label);

  function submit() {
    const sentence = text.trim();
    if (!sentence || busy.current) return;
    setText('');
    void say(sentence);
  }

  const voice = useVoice((heard) => {
    setText((now) => [now.trim(), heard].filter(Boolean).join(' '));
    input.current?.focus();
  }, setError);
  const idle = !waiting && !failed && controls;
  return (
    <section className="chat" ref={box} role="dialog" aria-label="하루랑 대화하기" onKeyDown={(event) => { if (event.key === 'Escape') onClose(); }}>
      <div className="bar">
        <h2>하루</h2>
        <button className="plain small" disabled={waiting} onClick={() => void api<ChatState>('/chat/reset', 'POST').then(
          (state) => { setLog([]); setControls(state); setError(''); setFailed(null); }, (problem) => setError(words(problem)))}>새 채팅</button>
        <button className="icon" aria-label="닫기" onClick={onClose}>✕</button>
      </div>
      <div className="log" ref={list} onScroll={scrolled} aria-live="polite">
        {log.length === 0 && !waiting && !failed && controls && (
          <>
            <div className="say">안녕하세요, 하루예요. 평소 말투로 편하게 말해 주세요.</div>
            <div className="chips">
              {EXAMPLES.map(({ text: example, fill }) => <button key={example} onClick={() => {
                if (!fill) return void say(example);
                setText(example);
                input.current?.focus();
              }}>{example}</button>)}
            </div>
          </>
        )}
        {log.map((said, n) => <div key={n} className={said.role === 'user' ? 'say me' : 'say'}><Words text={said.text} /></div>)}
        {waiting && (
          <div className="say" role="status"><span className="wait"><i /><i /><i /></span>
            {stopping ? ' 멈추는 중…' : slow ? ' 조금 더 걸리고 있어요…' : ' 생각 중…'}</div>
        )}
        {failed && <div className="say me failed">{failed.shown}</div>}
        {error && <p className="alert" role="alert">{error}</p>}
        {failed && (
          <div className="chips end">
            <button onClick={() => { setText((now) => now || failed.shown); setFailed(null); setError(''); }}>고쳐 쓰기</button>
            <button className="main" onClick={failed.again}>다시 보내기</button>
          </div>
        )}
        {idle && (
          <>
            {controls.form && <AnswerForm key={controls.turn_id} form={controls.form} onSend={(value, label) => void say(value,
              { turn_id: controls.turn_id, form_value: controls.waiting_for_approval }, label)} />}
            <div className="chips">
              {controls.buttons.map((button) => (
                <button key={button.send + button.label} title={button.reason ?? undefined}
                  className={button.label === '승인' ? 'main' : button.label === '취소' ? 'quiet' : undefined}
                  onClick={() => press(button.send, button.label)}>{button.label}</button>
              ))}
              {controls.can_undo && <button onClick={() => void say('되돌려줘', {}, '되돌리기')}>되돌리기</button>}
              {controls.link && <button onClick={() => goTo(controls.link as Screen)}>{controls.link.label}</button>}
              {controls.detail_offer !== null && <Details key={controls.detail_offer} todoId={controls.detail_offer} onSend={(shown, body) =>
                void run(shown, () => api<Answer>('/chat/details', 'POST', body))} />}
            </div>
          </>
        )}
      </div>
      {below && <button className="below" onClick={toEnd}>↓ 새 답 보기</button>}
      {voice.state !== 'idle' && <p className="hint" role="status">{voice.state === 'recording'
        ? '듣고 있어요. 다 말하면 빨간 버튼을 누르세요.' : '글자로 바꾸는 중…'}</p>}
      <form className="compose" onSubmit={(event) => { event.preventDefault(); submit(); }}>
        <button type="button" className={voice.state === 'recording' ? 'icon mic on' : 'icon mic'} disabled={voice.state === 'reading'}
          aria-label={voice.state === 'recording' ? '말하기 끝내기' : '말로 입력하기'} onClick={voice.toggle} />
        <textarea ref={input} rows={1} maxLength={1000} value={text} placeholder="하루에게 말해 보세요" aria-label="하루에게 할 말"
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            // Enter also finishes a Korean letter being typed (Safari then says keyCode 229); only a real Enter sends.
            if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return;
            event.preventDefault();
            submit();
          }} />
        {waiting ? <button type="button" className="send" aria-label="멈추기" disabled={stopping} onClick={stop}><i /></button>
          : <button className="send" aria-label="보내기" disabled={!text.trim()} onPointerDown={(event) => event.preventDefault()}>↑</button>}
      </form>
    </section>
  );
}

function AnswerForm({ form, onSend }: { form: ChatForm; onSend: (value: string, label: string) => void }) {
  const [value, setValue] = useState(String(form.value ?? ''));
  const common = { value, onChange: (event: { target: { value: string } }) => setValue(event.target.value) };
  const label = form.options?.find((option) => option.send === value)?.label ?? value;
  return (
    <form className="stack" onSubmit={(event) => { event.preventDefault(); onSend(value, label || '값 지우기'); }}>
      <label>{form.label}
        {form.type === 'choice' ? <select {...common}>{form.options?.map((o) => <option key={o.send} value={o.send}>{o.label}</option>)}</select>
          : form.type === 'textarea' ? <textarea rows={3} {...common} />
            : <input type={form.type} {...(form.type === 'number' ? { min: 1, max: 1440 } : {})} {...common} />}
      </label>
      <button className="main">확인</button>
    </form>
  );
}

function Details({ todoId, onSend }: { todoId: number; onSend: (shown: string, body: { todo_id: number; items: string[]; notes: string }) => void }) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState('');
  const [notes, setNotes] = useState('');
  if (!open) return <button onClick={() => setOpen(true)}>세부 할 일·노트</button>;
  const names = items.split('\n').map((line) => line.trim()).filter(Boolean);
  return (
    <form className="stack" onSubmit={(event) => {
      event.preventDefault();
      onSend([names.length && `세부 할 일: ${names.join(', ')}`, notes.trim() && `노트: ${notes.trim()}`].filter(Boolean).join(' / '),
        { todo_id: todoId, items: names, notes });
    }}>
      <label>세부 할 일 (한 줄에 하나씩)<textarea rows={3} value={items} onChange={(e) => setItems(e.target.value)} placeholder={'예: 기획\n개발'} /></label>
      <label>노트<textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="예: 교수님 피드백 반영" /></label>
      <div className="buttons even"><button type="button" onClick={() => setOpen(false)}>나중에</button>
        <button className="main" disabled={!names.length && !notes.trim()}>저장</button></div>
    </form>
  );
}
