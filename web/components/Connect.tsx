'use client';
import qrcode from 'qrcode-generator';
import { useEffect, useState } from 'react';
import { api, words } from '@/lib/api';
import type { Connection } from '@/lib/types';
import { Dialog } from './store';

function Code({ text }: { text: string }) {
  const code = qrcode(0, 'M');
  code.addData(text);
  code.make();
  const size = code.getModuleCount();
  let d = '';
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (code.isDark(y, x)) d += `M${x} ${y}h1v1h-1z`;
  return (
    <svg className="qr" viewBox={`-4 -4 ${size + 8} ${size + 8}`} role="img" aria-label="폰 연결 QR 코드" shapeRendering="crispEdges">
      <path d={`M-4 -4h${size + 8}v${size + 8}h-${size + 8}z`} fill="#fff" /><path d={d} fill="#000" />
    </svg>
  );
}

const when = (seconds: number) => new Date(seconds * 1000).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: 'numeric', minute: '2-digit' });

/** Connect a phone to this same schedule, and see or take off the browsers that are connected. */
export function Connect({ onClose }: { onClose: () => void }) {
  const [link, setLink] = useState<{ url: string; until: number } | null>(null);
  const [list, setList] = useState<Connection[] | null>(null);
  const [left, setLeft] = useState(0);
  const [note, setNote] = useState('');
  const [sure, setSure] = useState<number | null>(null);

  const load = () => api<{ connections: Connection[] }>('/connections').then((found) => setList(found.connections), (error) => setNote(words(error)));
  useEffect(() => { void load(); }, []);
  const count = list?.length;
  useEffect(() => {
    if (!link) return;
    const timer = setInterval(() => {
      const rest = Math.max(0, Math.round((link.until - Date.now()) / 1000));
      setLeft(rest);
      if (!rest) setLink(null);
      else if (rest % 3 === 0) void load(); // so the phone shows up here by itself
    }, 1000);
    return () => clearInterval(timer);
  }, [link]);
  const [before, setBefore] = useState(0);
  const joined = link !== null && count !== undefined && count > before;

  async function make() {
    setNote('');
    try {
      const made = await api<{ url: string; seconds: number }>('/link', 'POST');
      setBefore(count ?? 0);
      setLeft(made.seconds);
      setLink({ url: made.url, until: Date.now() + made.seconds * 1000 });
    } catch (error) {
      setNote(words(error));
    }
  }
  async function off(id: number) {
    setSure(null);
    try {
      await api(`/connections/${id}`, 'DELETE');
    } catch (error) {
      setNote(words(error));
    }
    void load();
  }

  return (
    <Dialog title="내 폰 연결" onClose={onClose}>
      {joined ? <p role="status">✓ 연결됐어요. 이제 폰에서도 같은 일정이 보여요.</p> : link ? (
        <>
          <p>폰 카메라로 비추고, 나온 주소를 눌러 주세요.</p>
          <Code text={link.url} />
          <button onClick={() => void navigator.clipboard.writeText(link.url).then(() => setNote('링크를 복사했어요. 내 폰에만 보내 주세요.'), () => setNote('복사하지 못했어요. QR을 써 주세요.'))}>링크 복사</button>
          <small>{Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')} 안에 한 번만 쓸 수 있어요. 이 링크를 연 사람은 내 일정을 볼 수 있으니 다른 사람에게 보내지 마세요.</small>
        </>
      ) : (
        <>
          <p>폰에서도 지금 보는 일정과 다이어리를 그대로 쓸 수 있어요.</p>
          <button className="main" disabled={!list} onClick={() => void make()}>QR 코드 만들기</button>
        </>
      )}
      {note && !joined && <small role="status">{note}</small>}
      <h3>연결된 기기</h3>
      {list?.map((one) => (
        <div key={one.id} className="row">
          <span className="grow">{one.name}{one.mine && ' (지금 이 기기)'}<br /><small>마지막 사용 {when(one.seen)}</small></span>
          {!one.mine && (sure === one.id ? <button className="danger" onClick={() => void off(one.id)}>정말 끊기</button>
            : <button aria-label={`${one.name} 연결 끊기`} onClick={() => setSure(one.id)}>끊기</button>)}
        </div>
      ))}
      <button onClick={onClose}>닫기</button>
    </Dialog>
  );
}
