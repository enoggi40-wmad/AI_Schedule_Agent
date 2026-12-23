'use client';
import { useState } from 'react';
import { words } from '@/lib/api';
import type { Result } from '@/lib/types';
import { DomainSelect, PlaceInput, TimeInputs } from './EditDialog';
import { Dialog, useStore } from './store';

type Body = { title: string; domain: string; date: string; start_time: string; minutes: number; location: string };

export function AddDialog({ date, onClose }: { date: string; onClose: () => void }) {
  const { change } = useStore();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [body, setBody] = useState<Body>({ title: '', domain: 'Lifestyle', date, start_time: '', minutes: 60, location: '' });
  const [asked, setAsked] = useState<Result | null>(null);

  async function send(next: Body, choice: object = {}) {
    setBody(next);
    setBusy(true);
    setError('');
    try {
      const result = await change('/todos', 'POST', { ...next, ...choice }, { throwErrors: true });
      if (result?.status !== 'overlap') return onClose();
      setAsked(result);
    } catch (problem) {
      setError(words(problem));
      setAsked(null);
    }
    setBusy(false);
  }

  function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name: string) => String(form.get(name) ?? '').trim();
    void send({ title: value('title'), domain: value('domain'), date: value('date'), start_time: value('start'),
      minutes: Number(value('minutes')), location: value('place') });
  }

  if (asked?.overlap) {
    return <OverlapChoice key={body.start_time} body={body} asked={asked} busy={busy} send={send} onBack={() => setAsked(null)} />;
  }
  return (
    <Dialog title="일정 추가" onClose={onClose}>
      <form className="stack" onSubmit={save}>
        <label>제목<input name="title" required maxLength={200} placeholder="예: 스터디" defaultValue={body.title} autoFocus /></label>
        <TimeInputs date={body.date} start={body.start_time} minutes={body.minutes} />
        <DomainSelect value={body.domain} />
        <label>장소 (없어도 돼요)<PlaceInput value={body.location} hint="예: 학교" /></label>
        {error && <p className="alert" role="alert">{error}</p>}
        <div className="buttons even">
          <button type="button" onClick={onClose}>취소</button>
          <button className="main" disabled={busy}>추가</button>
        </div>
      </form>
    </Dialog>
  );
}

/** Nothing is saved until one of these is pressed, and the schedule already there moves only when it is picked. */
function OverlapChoice({ body, asked, busy, send, onBack }: {
  body: Body; asked: Result; busy: boolean; send: (body: Body, choice?: object) => Promise<void>; onBack: () => void;
}) {
  const [step, setStep] = useState<'new' | 'old' | null>(null);
  const { with: old, can_split, travel, new_times, old_times } = asked.overlap!;
  const pick = (overlap: string, more: object = {}) => void send(body, { overlap, overlap_with: old.id, ...more });
  if (step) {
    const times = step === 'new' ? new_times : old_times;
    return (
      <Dialog title={`‘${step === 'new' ? body.title : old.title}’ 언제로 바꿀까요?`} onClose={onBack}>
        <div className="menu">
          {times.map((slot) => (
            <button key={slot.time} disabled={busy} onClick={() => (step === 'new' ? void send({ ...body, start_time: slot.time })
              : pick('move', { move_to: slot.time }))}>{slot.interval}</button>
          ))}
          {step === 'new' && <button disabled={busy} onClick={onBack}>직접 고르기</button>}
        </div>
        {times.length === 0 && <p className="muted">이날은 비어 있는 시간이 없어요.</p>}
        <button className="plain" onClick={() => setStep(null)}>뒤로</button>
      </Dialog>
    );
  }
  return (
    <Dialog title={travel ? '이동할 시간이 모자라요' : '시간이 겹쳐요'} onClose={onBack}>
      <p className="text">{travel ? '앞뒤로' : '이 시간에'} ‘{old.title}’({old.interval})이 있어요. 어떻게 할까요?</p>
      <div className="menu">
        <button disabled={busy} onClick={() => setStep('new')}>새 일정 시간 바꾸기</button>
        {old_times.length > 0 && <button disabled={busy} onClick={() => setStep('old')}>기존 일정 시간 바꾸기</button>}
        {can_split && (
          <button disabled={busy} onClick={() => pick('split')}>사이에 끼워 넣기<br /><small>‘{old.title}’ 일정이 앞뒤로 나뉘고, 시작과 끝은 그대로예요.</small></button>
        )}
        <button disabled={busy} onClick={() => pick('keep')}>{travel ? '그대로 저장' : '겹쳐도 그대로 저장'}</button>
      </div>
      <button className="plain" onClick={onBack}>뒤로</button>
    </Dialog>
  );
}
