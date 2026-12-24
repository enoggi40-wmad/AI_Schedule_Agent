'use client';
import { useEffect, useState } from 'react';
import { api, words } from '@/lib/api';
import { Dialog } from './store';

/** What the page says after the trip to Kakao. The address only ever carries one of these words. */
export const SAYS = {
  linked: '카카오 계정을 연결했어요. 폰을 바꾸거나 연결이 끊겨도 [카카오로 내 일정 찾기]로 돌아올 수 있어요.',
  found: '내 일정을 찾았어요. 이 기기에서도 전처럼 쓸 수 있어요.',
  unknown: '이 카카오 계정에 연결된 일정이 없어요. 초대 링크로 들어온 다음 설정에서 [카카오 연결하기]를 눌러 두면 여기서 찾을 수 있어요.',
  other: '이 일정에는 이미 다른 카카오 계정이 연결돼 있어요. 바꾸려면 설정의 [카카오 연결됨]에서 먼저 연결을 해제해 주세요.',
  choose: '이 카카오 계정에는 다른 일정이 이미 연결돼 있어요.',
  cancelled: '카카오 연결을 그만뒀어요. 바뀐 것은 없어요.',
  expired: '시간이 지났거나 이미 쓴 요청이에요. 버튼을 다시 눌러 주세요.',
  down: '카카오에 연결하지 못했어요. 잠시 뒤 다시 해 주세요. 일정은 그대로예요.',
  setup: '카카오 설정이 맞지 않아 연결하지 못했어요. 초대해 준 사람에게 알려 주세요. 일정은 그대로예요.',
};
export type Answer = keyof typeof SAYS;

export function answerIn(hash: string): Answer | null {
  const word = /^#k=([a-z]+)$/.exec(hash)?.[1];
  return word && Object.hasOwn(SAYS, word) ? word as Answer : null;
}

export async function toKakao(find = false) {
  location.assign((await api<{ url: string }>('/kakao/start', 'POST', { find })).url);
}

export function KakaoAnswer({ answer, onClose }: { answer: Answer; onClose: () => void }) {
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  async function change() {
    setBusy(true);
    try {
      await api('/kakao/change', 'POST');
      location.replace('/');
    } catch (error) {
      setNote(words(error));
      setBusy(false);
    }
  }
  return (
    <Dialog title={answer === 'choose' ? '어느 일정을 볼까요?' : '카카오 연결'} onClose={onClose}>
      <p role="status">{SAYS[answer]}</p>
      {answer === 'choose' ? (
        <>
          <p>두 일정은 합쳐지지 않아요. 그 일정으로 바꾸면 <b>지금 보는 일정은 이 기기에서 안 보여요.</b> 지워지지는 않고, 다시 보려면 초대해 준 사람에게 말해야 해요.</p>
          {note && <small role="alert">{note}</small>}
          <button className="main" onClick={onClose}>지금 일정 그대로 쓰기</button>
          <button disabled={busy} onClick={() => void change()}>카카오에 연결된 일정으로 바꾸기</button>
        </>
      ) : <button className="main" onClick={onClose}>확인</button>}
    </Dialog>
  );
}

type State = { on: boolean; since: number | null; here: boolean };

/** Optional: a way back to this schedule. Shown only when the keys are set, or to take off what is connected. */
export function KakaoButton() {
  const [state, setState] = useState<State | null>(null);
  const [open, setOpen] = useState(false);
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');
  const load = () => api<State>('/kakao').then(setState, () => setState(null)); // nothing depends on it, so no message
  useEffect(() => { void load(); }, []);
  if (!state || (!state.on && !state.since)) return null;

  async function run(work: () => Promise<unknown>) {
    setBusy(true);
    setNote('');
    try {
      await work();
    } catch (error) {
      setNote(words(error));
    }
    setBusy(false);
  }
  const unlink = () => run(async () => {
    await api('/kakao', 'DELETE');
    setSure(false);
    await load();
    setNote('연결을 해제했어요. 일정은 그대로예요.');
  });
  const close = () => { setOpen(false); setSure(false); setNote(''); };
  return (
    <>
      <button onClick={() => setOpen(true)}>{state.since ? '카카오 연결됨' : '카카오 연결하기'}</button>
      {open && (
        <Dialog title="카카오 연결" onClose={close}>
          {state.since ? (
            <>
              <p>✓ {new Date(state.since * 1000).toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' })}에 연결했어요.</p>
              <p>폰을 바꾸거나 연결이 끊기면 첫 화면에서 [카카오로 내 일정 찾기]를 눌러 주세요.</p>
              {sure ? <button className="danger" disabled={busy} onClick={() => void unlink()}>정말 해제하기</button>
                : <button onClick={() => setSure(true)}>연결 해제</button>}
            </>
          ) : (
            <>
              <p>폰을 바꾸거나 브라우저 기록을 지워도 내 일정을 다시 찾을 수 있어요. 안 해도 앱은 그대로 쓸 수 있어요.</p>
              <small>일정과 다이어리는 카카오로 보내지 않아요. 이름, 이메일, 사진도 받지 않아요.</small>
              {state.on && (state.here ? <button className="main" disabled={busy} onClick={() => void run(() => toKakao())}>카카오로 가서 연결하기</button>
                : <p>이 주소에서는 연결할 수 없어요. <b>폰에서</b> 이 버튼을 눌러 주세요. 같은 일정이라 한 번만 하면 돼요.</p>)}
            </>
          )}
          {note && <small role="status">{note}</small>}
          <button onClick={close}>닫기</button>
        </Dialog>
      )}
    </>
  );
}
