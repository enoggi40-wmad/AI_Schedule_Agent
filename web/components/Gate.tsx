'use client';
import { useEffect, useState } from 'react';
import { api, words } from '@/lib/api';
import { answerIn, SAYS, toKakao } from './Kakao';

/** What a browser without a connection sees: nothing but this, and with an invite link a button to connect. */
export function Gate({ kakao = false }: { kakao?: boolean }) {
  const [code, setCode] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const read = () => {
      const answer = answerIn(location.hash);
      if (answer) {
        history.replaceState(null, '', '/');
        setError(SAYS[answer]);
        return;
      }
      const found = /^#i=([\w-]+)$/.exec(location.hash);
      if (!found) return;
      history.replaceState(null, '', '/'); // the code must not stay in the address bar or the history
      setCode(found[1]);
      setError('');
    };
    read();
    addEventListener('hashchange', read);
    return () => removeEventListener('hashchange', read);
  }, []);
  async function connect() {
    setBusy(true);
    try {
      await api('/session', 'POST', { code });
      location.replace('/');
    } catch (problem) {
      setError(words(problem));
      setBusy(false);
    }
  }
  async function find() {
    setBusy(true);
    try {
      await toKakao(true);
    } catch (problem) {
      setError(words(problem));
      setBusy(false);
    }
  }
  return (
    <main style={{ alignContent: 'center' }}>
      <section className="box empty">
        {code ? (
          <>
            <h2>이 기기를 연결할까요?</h2>
            <p className="muted">링크는 한 번만 쓸 수 있어요. 계속 쓸 브라우저에서 눌러 주세요.</p>
            {error && <p role="alert" style={{ color: 'var(--danger)' }}>{error}</p>}
            <button className="main" disabled={busy} onClick={() => void connect()}>{busy ? '연결하는 중…' : '이 기기 연결하기'}</button>
          </>
        ) : (
          <>
            <h2>초대 링크가 필요해요</h2>
            <p className="muted">받은 초대 링크를 열어 주세요. 전에 쓰던 기기라면 연결이 끊긴 거예요. 일정은 그대로 있어요.</p>
            {error && <p role="alert">{error}</p>}
            {kakao && (
              <>
                <button disabled={busy} onClick={() => void find()}>카카오로 내 일정 찾기</button>
                <small>전에 [카카오 연결하기]를 해 둔 분만 찾을 수 있어요.</small>
              </>
            )}
          </>
        )}
      </section>
    </main>
  );
}
