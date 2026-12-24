'use client';
import { useState } from 'react';
import { Dialog } from './store';

const KEY = 'guide-seen';
const PAGES = [
  ['말하면 일정이 돼요', '첫 화면의 [하루랑 대화하기]를 누르고 평소 말투로 적거나 말해 보세요. 하루는 일정을 관리해 주는 AI예요.', '“내일 오후 3시에 교수님 면담 1시간”'],
  ['오늘 할 일부터 보여요', '[오늘의 퀘스트]에 먼저 하면 좋은 일이 나와요. 모든 일정과 할 일은 [스케쥴러]에 있어요.', ''],
  ['틀려도 괜찮아요', '바뀐 뒤에는 [되돌리기]가 나와요. 카드를 꾹 누르면 직접 고치거나 지울 수 있어요. PC는 오른쪽 클릭이에요.', ''],
] as const;

// Without storage (a private window that blocks it) the guide is simply not shown by itself.
export function guideSeen() {
  try { return localStorage.getItem(KEY) !== null; } catch { return true; }
}
const remember = () => { try { localStorage.setItem(KEY, '1'); } catch { /* shown again next time */ } };

export function Guide({ onClose, onStart }: { onClose: () => void; onStart: () => void }) {
  const [page, setPage] = useState(0);
  const [title, text, example] = PAGES[page];
  const last = page === PAGES.length - 1;
  const close = () => { remember(); onClose(); };
  return (
    <Dialog key={page} title={title} onClose={close}>
      <p>{text}</p>
      {example && <p className="say me">{example}</p>}
      <small>{page + 1} / {PAGES.length}</small>
      <div className="buttons even">
        {page > 0 ? <button onClick={() => setPage(page - 1)}>이전</button> : <button onClick={close}>건너뛰기</button>}
        {last ? <button className="main" onClick={() => { close(); onStart(); }}>시작하기</button>
          : <button className="main" onClick={() => setPage(page + 1)}>다음</button>}
      </div>
    </Dialog>
  );
}
