'use client';
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { api, words } from '@/lib/api';
import type { Result, Screen } from '@/lib/types';

type Notice = { text: string; bad?: boolean; undo?: boolean };
type Store = {
  /** Goes up after every change, so the open screen reads its data again. */
  version: number;
  refresh: () => void;
  notify: (notice: Notice | null) => void;
  /** Send a change: saved at once with [되돌리기], or asked about first. A form passes throwErrors to show the error itself. */
  change: (path: string, method: string, body?: unknown, options?: { throwErrors?: boolean; saved?: string }) => Promise<Result | null>;
  openChat: () => void;
  openGuide: () => void;
  goTo: (screen: Screen) => void;
};

const Context = createContext<Store | null>(null);

export function useStore() {
  const store = useContext(Context);
  if (!store) throw new Error('StoreProvider is missing');
  return store;
}

export function StoreProvider({ children, openChat, openGuide, goTo }: {
  children: React.ReactNode; openChat: () => void; openGuide: () => void; goTo: (screen: Screen) => void;
}) {
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [asked, setAsked] = useState<{ id: string; text: string; remove: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(() => setVersion((n) => n + 1), []);

  // Coming back to the window: another device may have changed something.
  useEffect(() => {
    const back = () => { if (document.visibilityState === 'visible') refresh(); };
    document.addEventListener('visibilitychange', back);
    addEventListener('focus', back);
    return () => {
      document.removeEventListener('visibilitychange', back);
      removeEventListener('focus', back);
    };
  }, [refresh]);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(null), notice.undo ? 12_000 : 6_000);
    return () => clearTimeout(timer);
  }, [notice]);

  const change = useCallback(async (path: string, method: string, body?: unknown, { throwErrors = false, saved = '' } = {}) => {
    try {
      const result = await api<Result>(path, method, body);
      if (result.status === 'needs_approval') {
        setAsked({ id: result.proposal_id!, text: result.summary ?? '', remove: method === 'DELETE' });
        return result;
      }
      if (result.status === 'overlap') return result;
      setNotice({ text: saved || result.message || '저장했어요.', undo: result.can_undo });
      refresh();
      return result;
    } catch (error) {
      if (throwErrors) throw error;
      setNotice({ text: words(error), bad: true });
      refresh();
      return null;
    }
  }, [refresh]);

  async function decide(approve: boolean) {
    if (!asked || busy) return;
    setBusy(true);
    await change(`/proposals/${asked.id}`, 'POST', { approve });
    setBusy(false);
    setAsked(null);
  }

  return (
    <Context value={{ version, refresh, notify: setNotice, change, openChat, openGuide, goTo }}>
      {children}
      {notice && (
        <div className={notice.bad ? 'toast bad' : 'toast'} role={notice.bad ? 'alert' : 'status'}>
          <span>{notice.bad ? notice.text : notice.text.split('\n')[0]}</span>
          {notice.undo && <button onClick={() => { setNotice(null); void change('/undo', 'POST'); }}>되돌리기</button>}
          <button className="icon" aria-label="알림 닫기" onClick={() => setNotice(null)}>✕</button>
        </div>
      )}
      {asked && (
        <Dialog title={asked.remove ? '삭제할까요?' : '이렇게 바꿀까요?'} onClose={() => void decide(false)}>
          <p className="text">{asked.text}</p>
          <div className="buttons even">
            <button disabled={busy} onClick={() => void decide(false)}>취소</button>
            <button disabled={busy} className="main" onClick={() => void decide(true)}>{asked.remove ? '삭제' : '승인'}</button>
          </div>
        </Dialog>
      )}
    </Context>
  );
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <div className="stack">
        <h2>{title}</h2>
        {children}
      </div>
    </dialog>
  );
}

/** Read a screen's data now and after every change. The old data stays on screen while the new one loads. */
export function useData<T>(path: string) {
  const { version } = useStore();
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>({ path });
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let current = true;
    api<T>(path).then(
      (data) => { if (current) setState({ path, data }); },
      (error) => { if (current) setState({ path, error: words(error) }); },
    );
    return () => { current = false; };
  }, [path, version, retry]);
  const same = state.path === path;
  return { data: same ? state.data : undefined, error: same ? state.error : undefined, again: () => setRetry((n) => n + 1) };
}

export function Waiting({ error, again }: { error?: string; again: () => void }) {
  if (!error) return <p className="muted" role="status">불러오는 중…</p>;
  return (
    <div className="box empty" role="alert">
      <p>{error}</p>
      <button onClick={again}>다시 불러오기</button>
    </div>
  );
}
