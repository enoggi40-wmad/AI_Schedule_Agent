'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, words } from '@/lib/api';
import type { Answer, ChatForm, ChatState, Controls, Said, Screen } from '@/lib/types';
import { useStore } from './store';
import { useVoice } from './useVoice';

const EXAMPLES = ['오늘 일정 보여줘', '내일 오후 3시에 교수님 면담 1시간 추가해줘', '지금 뭐부터 하면 좋을까?'];

/** The answers use only **bold** and _small print_. Everything stays text; nothing is read as HTML. */
function Words({ text }: { text: string }) {
  return text.split(/(\*\*[^*\n]+\*\*|^_[^_\n]+_$)/m).map((part, n) => (
    part.startsWith('**') && part.endsWith('**') && part.length > 4 ? <strong key={n}>{part.slice(2, -2)}</strong>
      : /^_[^_\n]+_$/.test(part) ? <small key={n}>{part.slice(1, -1)}</small> : part));
}

type Props = { shownDay: string | null; onClose: () => void };

/** Closed, it is taken off the page, which also stops a recording that is still running. */
export function Chat({ open, ...props }: Props & { open: boolean }) {
  return open ? <Sheet {...props} /> : null;
}

function Sheet({ shownDay, onClose }: Props) {
  const { refresh, goTo } = useStore();
  const [log, setLog] = useState<Said[]>([]);
  const [controls, setControls] = useState<Controls | null>(null);
  const [text, setText] = useState('');
  const [waiting, setWaiting] = useState(false);
  const [slow, setSlow] = useState(false);
  const [error, setError] = useState('');
  const end = useRef<HTMLDivElement>(null);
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
    input.current?.focus();
  }, [load]);
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }); }, [log, waiting, controls, error]);
  useEffect(() => {
    if (!waiting) return;
    const timer = setTimeout(() => setSlow(true), 8000);
    return () => { clearTimeout(timer); setSlow(false); };
  }, [waiting]);

  async function run(shown: string, request: () => Promise<Answer>, restore = '') {
    if (waiting) return;
    setWaiting(true);
    setError('');
    setLog((old) => [...old, { role: 'user', text: shown }]);
    try {
      const answer = await request();
      setLog((old) => [...old, { role: 'assistant', text: answer.message }]);
      setControls(answer);
      if (answer.status === 'committed' || answer.status === 'undone') refresh();
      if (answer.goto) goTo(answer.goto);
    } catch (problem) {
      // Not sent, or the buttons were old: show the real conversation again and give the sentence back.
      setText((now) => now || restore);
      if (problem instanceof ApiError && problem.status === 409) await load();
      else setLog((old) => old.slice(0, -1));
      setError(words(problem));
      refresh();
    } finally {
      setWaiting(false);
    }
  }

  const say = (sentence: string, more: object = {}, shown = sentence) => run(shown, () => api<Answer>('/chat', 'POST',
    { text: sentence, shown_day: shownDay, ...more }), 'turn_id' in more ? '' : sentence);
  const press = (send: string, label: string) => void say(send, { turn_id: controls?.turn_id }, label);

  function submit() {
    const sentence = text.trim();
    if (!sentence || waiting) return;
    setText('');
    void say(sentence);
  }

  const voice = useVoice((heard) => {
    setText((now) => [now.trim(), heard].filter(Boolean).join(' '));
    input.current?.focus();
  }, setError);
  const idle = !waiting && controls;
  return (
    <section className="chat" role="dialog" aria-label="하루랑 대화하기" onKeyDown={(event) => { if (event.key === 'Escape') onClose(); }}>
      <div className="bar">
        <h2>하루</h2>
        <button className="plain" disabled={waiting} onClick={() => void api<ChatState>('/chat/reset', 'POST').then(
          (state) => { setLog([]); setControls(state); setError(''); }, (problem) => setError(words(problem)))}>새 채팅</button>
        <button className="icon" aria-label="닫기" onClick={onClose}>✕</button>
      </div>
      <div className="log" aria-live="polite">
        {log.length === 0 && !waiting && (
          <div className="stack">
            <p className="muted">안녕하세요, 일정을 관리하는 AI 하루예요. 평소 말투로 말하면 돼요. 작은 변경은 바로 저장하고 되돌릴 수 있어요.</p>
            {EXAMPLES.map((example) => <button key={example} onClick={() => void say(example)}>{example}</button>)}
          </div>
        )}
        {log.map((said, n) => <div key={n} className={said.role === 'user' ? 'say me' : 'say'}><Words text={said.text} /></div>)}
        {waiting && (
          <div className="say" role="status"><span className="wait"><i /><i /><i /></span>
            {slow ? ' 조금 더 걸리고 있어요. 다른 사람이 먼저 물어봤으면 차례를 기다려요.' : ' 생각하는 중…'}</div>
        )}
        {error && <p className="alert" role="alert">{error}</p>}
        {idle && (
          <>
            {controls.form && <AnswerForm key={controls.turn_id} form={controls.form} onSend={(value, label) => void say(value,
              { turn_id: controls.turn_id, form_value: controls.waiting_for_approval }, label)} />}
            {controls.buttons.length > 0 && (
              <div className="buttons">
                {controls.buttons.map((button) => (
                  <button key={button.send + button.label} title={button.reason ?? undefined}
                    className={button.label === '승인' ? 'main' : undefined} onClick={() => press(button.send, button.label)}>{button.label}</button>
                ))}
              </div>
            )}
            {controls.detail_offer !== null && <Details key={controls.detail_offer} todoId={controls.detail_offer} onSend={(shown, body) =>
              void run(shown, () => api<Answer>('/chat/details', 'POST', body))} />}
            <div className="buttons">
              {controls.can_undo && <button onClick={() => void say('되돌려줘', {}, '되돌리기')}>되돌리기</button>}
              {controls.link && <button onClick={() => goTo(controls.link as Screen)}>{controls.link.label}</button>}
            </div>
          </>
        )}
        <div ref={end} />
      </div>
      {voice.state !== 'idle' && <p className="hint" role="status">{voice.state === 'recording'
        ? '듣고 있어요. 다 말하면 빨간 버튼을 눌러 주세요.' : '알아듣는 중… 글자로 바뀌면 확인하고 보내 주세요.'}</p>}
      <form className="compose" onSubmit={(event) => { event.preventDefault(); submit(); }}>
        <button type="button" className={voice.state === 'recording' ? 'icon mic on' : 'icon mic'} disabled={voice.state === 'reading'}
          aria-label={voice.state === 'recording' ? '말하기 끝내기' : '말로 입력하기'} onClick={voice.toggle} />
        <textarea ref={input} rows={1} maxLength={1000} value={text} placeholder="하루에게 말해 보세요" aria-label="하루에게 할 말"
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            // Enter also finishes a Korean letter being typed; only a real Enter sends.
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit(); }
          }} />
        <button className="main" disabled={waiting || !text.trim()}>보내기</button>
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
  if (!open) return <div className="buttons"><button onClick={() => setOpen(true)}>세부 할 일·노트 적기</button></div>;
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
