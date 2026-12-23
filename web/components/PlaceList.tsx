'use client';
import { useState } from 'react';
import { api, words } from '@/lib/api';
import type { PlaceMap } from '@/lib/types';
import { Dialog, useData, useStore, Waiting } from './store';

const ANYWHERE = '어디서나'; // to-dos without a place; not a place to list
type Open = { kind: 'add' } | { kind: 'place'; name: string; total: number } | { kind: 'travel'; a: string; b: string; minutes: number };

/** The places and the travel times between them: what the '이동 시간이 모자라요' notes are worked out from. */
export function PlaceList() {
  const { data, error, again } = useData<PlaceMap>('/places');
  const [open, setOpen] = useState<Open | null>(null);
  if (!data) return <Waiting error={error} again={again} />;
  const places = data.places.filter((place) => place.name !== ANYWHERE);
  const close = () => setOpen(null);
  return (
    <section className="box stack">
      <div className="row"><h2 className="grow">장소</h2><button onClick={() => setOpen({ kind: 'add' })}>+ 장소 추가</button></div>
      {places.length === 0 && <p className="muted">집, 학교처럼 자주 가는 곳을 적어 두면, 이동할 시간이 모자랄 때 알려 드려요.</p>}
      {places.length > 0 && (
        <div className="buttons">{places.map((place) => (
          <button key={place.name} onClick={() => setOpen({ kind: 'place', name: place.name, total: place.total })}>
            {place.name}{place.left > 0 && <small> · 할 일 {place.left}개</small>}</button>
        ))}</div>
      )}
      {places.length > 1 && (
        <>
          <div className="row"><h2 className="grow">이동 시간</h2>
            <button onClick={() => setOpen({ kind: 'travel', a: places[0].name, b: places[1].name, minutes: 0 })}>+ 시간 추가</button></div>
          {data.travel.length === 0 && <p className="muted">두 장소 사이에 몇 분 걸리는지 적어 주세요.</p>}
          <div className="menu">{data.travel.map((line) => (
            <button key={`${line.a}|${line.b}`} onClick={() => setOpen({ kind: 'travel', ...line })}>{line.a} ↔ {line.b} · {line.minutes}분</button>
          ))}</div>
        </>
      )}
      {open?.kind === 'add' && <NameDialog title="장소 추가" save={(name) => api('/places', 'POST', { name })} onClose={close} />}
      {open?.kind === 'place' && <PlaceDialog key={open.name} {...open} onClose={close} />}
      {open?.kind === 'travel' && <TravelDialog {...open} names={places.map((place) => place.name)} onClose={close} />}
    </section>
  );
}

function useSave(onClose: () => void) {
  const { refresh, notify } = useStore();
  const [error, setError] = useState('');
  const save = async (work: Promise<unknown>, said: string) => {
    try {
      await work;
      notify({ text: said });
      refresh();
      onClose();
    } catch (problem) {
      setError(words(problem));
    }
  };
  return { error: error && <p className="alert" role="alert">{error}</p>, save };
}

function NameDialog({ title, value = '', save: send, onClose, children }: {
  title: string; value?: string; save: (name: string) => Promise<unknown>; onClose: () => void; children?: React.ReactNode;
}) {
  const { error, save } = useSave(onClose);
  return (
    <Dialog title={title} onClose={onClose}>
      <form className="stack" onSubmit={(event) => {
        event.preventDefault();
        void save(send(String(new FormData(event.currentTarget).get('name')).trim()), '저장했어요.');
      }}>
        <label>장소 이름<input name="name" required maxLength={20} defaultValue={value} placeholder="예: 도서관" autoFocus /></label>
        {error}
        <div className="buttons even"><button type="button" onClick={onClose}>취소</button><button className="main">저장</button></div>
        {children}
      </form>
    </Dialog>
  );
}

function PlaceDialog({ name, total, onClose }: { name: string; total: number; onClose: () => void }) {
  const { error, save } = useSave(onClose);
  const [sure, setSure] = useState(false);
  return (
    <NameDialog title={`‘${name}’ 고치기`} value={name} onClose={onClose} save={(next) => api('/places/rename', 'POST', { name, new_name: next })}>
      {error}
      {total > 0 ? <small>이 장소의 할 일이 있어서 지울 수 없어요.</small>
        : sure ? <button type="button" className="danger" onClick={() => void save(api('/places/remove', 'POST', { name }), `‘${name}’ 지웠어요.`)}>이동 시간도 함께 지워요. 정말 지울까요?</button>
          : <button type="button" className="danger" onClick={() => setSure(true)}>이 장소 지우기</button>}
    </NameDialog>
  );
}

function TravelDialog({ a, b, minutes, names, onClose }: { a: string; b: string; minutes: number; names: string[]; onClose: () => void }) {
  const { error, save } = useSave(onClose);
  const known = minutes > 0;
  const choose = (name: string, value: string, label: string) => (
    <label className="grow">{label}<select name={name} defaultValue={value}>{names.map((one) => <option key={one}>{one}</option>)}</select></label>
  );
  return (
    <Dialog title={known ? `${a} ↔ ${b}` : '이동 시간 추가'} onClose={onClose}>
      <form className="stack" onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        void save(api('/travel', 'PUT', { a: known ? a : form.get('a'), b: known ? b : form.get('b'), minutes: Number(form.get('minutes')) }), '저장했어요.');
      }}>
        {!known && <div className="row">{choose('a', a, '여기에서')}{choose('b', b, '여기까지')}</div>}
        <label>몇 분 걸려요?<input type="number" name="minutes" min={1} max={1440} required defaultValue={minutes || ''} inputMode="numeric" autoFocus /></label>
        <small>돌아올 때도 같은 시간으로 계산해요.</small>
        {error}
        <div className="buttons even"><button type="button" onClick={onClose}>취소</button><button className="main">저장</button></div>
        {known && <button type="button" className="danger" onClick={() => void save(api('/travel', 'PUT', { a, b, minutes: 0 }), '이동 시간을 지웠어요.')}>이동 시간 지우기</button>}
      </form>
    </Dialog>
  );
}
