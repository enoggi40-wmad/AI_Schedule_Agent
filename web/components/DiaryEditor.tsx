'use client';
import { useEffect, useReducer, useRef, useState } from 'react';
import { change, COLORS, EVENT_COLORS, forSaving, LIMIT, LOOKS, newId, placeOf, putPlace, remove, reorder, Saver, withEvents, type SaveState } from '@/lib/diary';
import { fit, fullness } from '@/lib/drawing';
import type { Catalog, DiaryItem, EventItem, DiaryLine, DiaryPage } from '@/lib/types';
import { DiaryPaper, nameOf, picture } from './DiaryPaper';
import { Dialog } from './store';
import { useDraw, type Pen } from './useDraw';
import { useGesture } from './useGesture';

type History = { page: DiaryPage; past: DiaryPage[]; future: DiaryPage[] };
type Step = { do: 'set'; page: DiaryPage; before?: DiaryPage } | { do: 'show'; page: DiaryPage } | { do: 'undo' } | { do: 'redo' } | { do: 'fit' };

function step(state: History, act: Step): History {
  const { page, past, future } = state;
  if (act.do === 'show') return { ...state, page: act.page }; // a finger is still moving: no step yet
  if (act.do === 'fit') return { page: fit(page), past: past.map(fit), future: future.map(fit) }; // looks the same, so no step
  if (act.do === 'undo') return past.length ? { page: past[past.length - 1], past: past.slice(0, -1), future: [page, ...future] } : state;
  if (act.do === 'redo') return future.length ? { page: future[0], past: [...past, page], future: future.slice(1) } : state;
  const before = act.before ?? page;
  return before === act.page ? state : { page: act.page, past: [...past, before].slice(-100), future: [] };
}

const TOOLS = [['pen', '펜'], ['marker', '형광펜'], ['eraser', '지우개']] as const;
const SIZES = ['가늘게', '보통', '굵게'];
const STATUS = { saved: '저장됨', saving: '저장 중…', failed: '저장 안 됨', conflict: '확인이 필요해요' };

export function DiaryEditor({ day, title, start, version, lines, catalog, onClose }: {
  day: string; title: string; start: DiaryPage; version: number; lines: DiaryLine[]; catalog: Catalog;
  onClose: (page: DiaryPage, version: number) => void;
}) {
  const [{ page, past, future }, act] = useReducer(step, null, () => ({ page: withEvents(fit(start), lines), past: [], future: [] }));
  const [selected, setSelected] = useState<string | null>(null);
  const [tray, setTray] = useState<'stickers' | 'day' | 'backgrounds' | null>(null);
  const [writing, setWriting] = useState<{ id: string | null; text: string } | null>(null);
  const [pen, setPen] = useState<Pen>({ tool: 'pen', color: COLORS[0][0], size: 1 });
  const [drawing, setDrawing] = useState<string | null>(null); // the id of the drawing being made
  const [fullUp, setFullUp] = useState(false);
  const [saver] = useState(() => new Saver(day, version));
  const [state, setState] = useState<SaveState>({ kind: 'saved' });
  const [leaving, setLeaving] = useState(false);
  const [moving, setMoving] = useState(false);
  const last = useRef(page); // the page that was given to the saver last
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    saver.listen(setState);
    const box = dialog.current;
    box?.showModal();
    const away = () => { if (document.visibilityState === 'hidden' && saver.waiting) void saver.flush(); };
    const leave = (event: BeforeUnloadEvent) => {
      if (saver.risky) event.preventDefault();
      if (saver.waiting) void saver.flush();
    };
    // On the window: after a deletion nothing in the dialog has the focus.
    const undoKeys = (event: KeyboardEvent) => {
      const letter = event.key.toLowerCase();
      if (!(event.ctrlKey || event.metaKey) || (letter !== 'z' && letter !== 'y') || document.querySelectorAll('dialog[open]').length > 1) return;
      event.preventDefault();
      act(letter === 'y' || event.shiftKey ? { do: 'redo' } : { do: 'undo' });
    };
    addEventListener('keydown', undoKeys);
    document.addEventListener('visibilitychange', away);
    addEventListener('beforeunload', leave);
    return () => {
      removeEventListener('keydown', undoKeys);
      document.removeEventListener('visibilitychange', away);
      removeEventListener('beforeunload', leave);
      box?.close();
    };
  }, [saver]);

  useEffect(() => {
    if (moving || page === last.current) return;
    last.current = page;
    saver.push(forSaving(page, lines));
  }, [page, moving, saver, lines]);

  const set = (next: DiaryPage, before?: DiaryPage) => act({ do: 'set', page: next, before });
  const gesture = useGesture({
    page, selected,
    select: (id) => { setSelected(id); if (id) setTray(null); },
    show: (next) => { setMoving(true); act({ do: 'show', page: next }); },
    done: (next, before) => { set(next, before); setMoving(false); },
  });

  const draw = useDraw({
    page, pen, id: drawing ?? '',
    show: (next) => { setMoving(true); act({ do: 'show', page: next }); },
    done: (next, before) => { set(next, before); setMoving(false); setFullUp(false); },
    onFull: () => setFullUp(true),
  });
  function startDrawing() {
    setTray(null);
    setSelected(null);
    setFullUp(false);
    // A first pen that can be seen on this background.
    const dark = catalog.backgrounds.find((b) => b.id === page.background)?.dark;
    if (dark && pen.color === COLORS[0][0]) setPen({ ...pen, color: '#ffffff' });
    if (!dark && pen.color === '#ffffff') setPen({ ...pen, color: COLORS[0][0] });
    setDrawing(newId());
  }
  /** The drawing becomes one thing that can be moved like a sticker, and it is picked right away. */
  function stopDrawing() {
    act({ do: 'fit' });
    setSelected(drawing);
    setDrawing(null);
  }

  const item = page.items.find((one) => one.id === selected) ?? null;
  const chosen = item && !drawing ? selected : null;
  const own = page.items.filter((one) => one.kind !== 'event').length;
  const full = own >= LIMIT.items;
  const events = lines.map((line) => ({ line, on: page.items.some((one) => one.kind === 'event' && one.id === line.id && !one.hidden) }));

  /** Things added one after another do not hide each other. */
  function add(one: DiaryItem) {
    if (full) return;
    const shift = (own % 5) * 0.05 - 0.1;
    set({ ...page, items: [...page.items, { ...one, x: 0.5 + shift, y: 0.6 + shift }] });
    setSelected(one.id);
  }
  function nudge({ x = 0, y = 0, size = 1, r = 0 }) {
    const place = chosen && placeOf(page, chosen);
    if (place) set(putPlace(page, chosen, { x: place.x + x, y: place.y + y, size: place.size * size, r: place.r + r }));
  }
  /** Only on this page: the schedule itself is never changed from here. */
  const setEvents = (edit: Partial<Pick<EventItem, 'look' | 'color' | 'hidden'>>, id?: string) =>
    set({ ...page, items: page.items.map((one) => (one.kind === 'event' && (!id || one.id === id) ? { ...one, ...edit } : one)) });
  function erase() {
    if (!item) return;
    if (item.kind === 'event') setEvents({ hidden: true }, item.id); // it can be put back from [일정 스티커]
    else set(remove(page, item.id));
    setSelected(null);
    dialog.current?.focus();
  }
  function write(id: string | null, text: string) {
    const clean = text.trim();
    const dark = catalog.backgrounds.find((b) => b.id === page.background)?.dark;
    if (id && clean) set(change(page, id, (one) => (one.kind === 'text' ? { ...one, text: clean } : one)));
    else if (id) erase();
    else if (clean) add({ kind: 'text', id: newId(), text: clean, color: dark ? '#ffffff' : COLORS[0][0], x: 0.5, y: 0.5, size: 0.055, r: 0 });
    setWriting(null);
  }
  async function finish() {
    if (leaving) return;
    setLeaving(true);
    if (!saver.waiting || await saver.flush()) onClose(page, saver.version);
    else setLeaving(false);
  }
  function settle(mine: boolean) {
    if (state.kind !== 'conflict' || !state.theirs.page) return;
    const theirs = withEvents(fit(state.theirs.page), lines);
    if (drawing) setDrawing(newId());
    saver.settle(state.theirs.version);
    if (mine) {
      set(page, theirs);
      saver.push(forSaving(page, lines));
    } else {
      last.current = theirs;
      set(theirs);
      setSelected(null);
    }
  }
  function keys(event: React.KeyboardEvent) {
    if (writing || state.kind === 'conflict') return;
    const move = { ArrowLeft: { x: -0.01 }, ArrowRight: { x: 0.01 }, ArrowUp: { y: -0.01 }, ArrowDown: { y: 0.01 } }[event.key];
    if (!(event.target as HTMLElement).dataset.id || !chosen) return;
    else if (move) nudge(move);
    else if (event.key === 'Delete' || event.key === 'Backspace') erase();
    else return;
    event.preventDefault();
  }

  return (
    <dialog ref={dialog} className="editor" tabIndex={-1} aria-label={`${title} 다이어리 꾸미기`} onKeyDown={keys}
      onCancel={(event) => { event.preventDefault(); if (event.target !== event.currentTarget) return; if (drawing) stopDrawing(); else void finish(); }}>
      <div className="editor-bar">
        <button className="icon" aria-label="되돌리기" disabled={!past.length} onClick={() => act({ do: 'undo' })}>↶</button>
        <button className="icon" aria-label="다시 하기" disabled={!future.length} onClick={() => act({ do: 'redo' })}>↷</button>
        <span role="status" className={state.kind === 'failed' ? 'bad' : ''}>{STATUS[state.kind]}</span>
        <button className="main" disabled={leaving} onClick={() => void finish()}>완료</button>
      </div>
      {state.kind === 'failed' && (
        <div className="alert row" role="alert"><span className="grow">{state.why}</span><button onClick={() => void saver.flush()}>다시 저장</button></div>
      )}
      <div className="desk">
        <DiaryPaper page={page} lines={lines} catalog={catalog} editing={{ selected: chosen, onFocus: setSelected, stage: drawing ? draw.stage : gesture, drawing: drawing !== null, live: draw.live }} />
      </div>
      <div className="tools">
        {drawing ? (
          <>
            <div className="row"><b className="grow name">그리기</b><button className="plain" onClick={stopDrawing}>그리기 끝내기</button></div>
            <div className="strip" role="group" aria-label="도구">{TOOLS.map(([tool, name]) => (
              <button key={tool} aria-pressed={pen.tool === tool} onClick={() => setPen({ ...pen, tool })}>{name}</button>
            ))}</div>
            <div className="strip" role="group" aria-label="굵기">{SIZES.map((name, size) => (
              <button key={name} aria-pressed={pen.size === size} onClick={() => setPen({ ...pen, size: size as Pen['size'] })}>
                <i className="thick" style={{ height: 3 + size * 3 }} />{name}</button>
            ))}</div>
            {pen.tool === 'eraser' ? <small>지우개가 닿은 선은 통째로 지워져요. 스티커와 글은 지워지지 않아요.</small> : (
              <div className="swatches">{COLORS.map(([color, name]) => (
                <button key={color} aria-label={name} aria-pressed={pen.color === color} style={{ background: color }} onClick={() => setPen({ ...pen, color })} />
              ))}</div>
            )}
            {fullUp ? <small role="alert">그림이 꽉 차서 방금 그은 선은 넣지 못했어요. 조금 지우거나, 그리기를 끝내고 새로 시작해 주세요.</small>
              : fullness(page, drawing) > 0.9 && <small>그림이 거의 꽉 찼어요.</small>}
          </>
        ) : chosen ? (
          <>
            <div className="row"><b className="grow name">{item && nameOf(item, catalog, lines)}</b><button className="plain" onClick={() => setSelected(null)}>선택 끝내기</button></div>
            {item?.kind === 'text' && (
              <div className="swatches">{COLORS.map(([color, name]) => (
                <button key={color} aria-label={name} aria-pressed={item.color === color} style={{ background: color }}
                  onClick={() => set(change(page, item.id, (one) => (one.kind === 'text' ? { ...one, color } : one)))} />
              ))}</div>
            )}
            {item?.kind === 'event' && (
              <>
                <div className="swatches">{EVENT_COLORS.map(([color, name]) => (
                  <button key={name} aria-label={name} aria-pressed={item.color === color} data-domain={lines.find((line) => line.id === item.id)?.domain}
                    style={{ background: color || 'var(--dot)' }} onClick={() => setEvents({ color }, item.id)}>{!color && '★'}</button>
                ))}</div>
                <div className="strip">{LOOKS.map(([look, name]) => (
                  <button key={look} aria-pressed={item.look === look} onClick={() => setEvents({ look }, item.id)}>{name}</button>
                ))}</div>
              </>
            )}
            <div className="strip">
              {item?.kind === 'text' && <button onClick={() => setWriting({ id: item.id, text: item.text })}>글 고치기</button>}
              <button onClick={() => nudge({ size: 1.15 })}>크게</button>
              <button onClick={() => nudge({ size: 1 / 1.15 })}>작게</button>
              {item && (
                <>
                  <button onClick={() => nudge({ r: 15 })}>돌리기</button>
                  <button disabled={page.items.at(-1) === item} onClick={() => set(reorder(page, item.id, 1))}>앞으로</button>
                  <button disabled={page.items[0] === item} onClick={() => set(reorder(page, item.id, -1))}>뒤로</button>
                  <button className="danger" onClick={erase}>{item.kind === 'event' ? '떼기' : '삭제'}</button>
                </>
              )}
            </div>
          </>
        ) : (
          <>
            {(tray === 'stickers' || tray === 'day') && (
              <div className="tray-tabs" role="tablist">
                <button role="tab" aria-selected={tray === 'stickers'} onClick={() => setTray('stickers')}>스티커 모음</button>
                <button role="tab" aria-selected={tray === 'day'} onClick={() => setTray('day')}>일정 스티커</button>
              </div>
            )}
            {tray === 'day' ? (
              <div className="day-list" role="tabpanel" aria-label="일정 스티커">
                {!events.length && <p className="muted">이날은 잡힌 일정이 없어요. 푹 쉬는 하루네요!</p>}
                {events.length > 0 && (
                  <>
                    <div className="buttons even">
                      <button disabled={events.every((one) => one.on)} onClick={() => setEvents({ hidden: false })}>모두 붙이기</button>
                      <button disabled={!events.some((one) => one.on)} onClick={() => setEvents({ hidden: true })}>모두 떼기</button>
                    </div>
                    {events.map(({ line, on }) => (
                      <div key={line.id} className="row">
                        <label className="check grow"><input type="checkbox" checked={on} onChange={() => setEvents({ hidden: on }, line.id)} />
                          <span><small>{line.when}</small> {line.title}{line.done && ' (완료)'}</span></label>
                        <button aria-label={`${line.title} 모양 바꾸기`} disabled={!on} onClick={() => setSelected(line.id)}>모양</button>
                      </div>
                    ))}
                    <small>여기서 떼어도 실제 일정은 그대로예요.</small>
                  </>
                )}
              </div>
            ) : tray ? (
              <div className={`tray ${tray}`} role="group" aria-label={tray === 'stickers' ? '스티커 고르기' : '배경 고르기'}>
                {catalog[tray].map((one) => (
                  <button key={one.id} aria-label={one.name} aria-pressed={tray === 'backgrounds' ? page.background === one.id : undefined}
                    disabled={tray === 'stickers' && full}
                    onClick={() => (tray === 'stickers' ? add({ kind: 'sticker', id: newId(), name: one.id, x: 0.5, y: 0.5, w: 0.22, r: 0 }) : set({ ...page, background: one.id }))}>
                    {/* eslint-disable-next-line @next/next/no-img-element -- a small local picture that needs no optimizer */}
                    <img src={picture(tray, one)} alt="" draggable={false} />
                  </button>
                ))}
              </div>
            ) : <small>붙인 것은 한 손가락으로 옮기고, 두 손가락으로 키우거나 돌려요.</small>}
            {full && <small>한 장에는 {LIMIT.items}개까지 붙일 수 있어요.</small>}
            <div className="buttons even">
              <button aria-expanded={tray === 'stickers' || tray === 'day'} onClick={() => setTray(tray === 'stickers' || tray === 'day' ? null : 'stickers')}>스티커</button>
              <button disabled={full} onClick={() => setWriting({ id: null, text: '' })}>글</button>
              <button disabled={full} onClick={startDrawing}>그리기</button>
              <button aria-expanded={tray === 'backgrounds'} onClick={() => setTray(tray === 'backgrounds' ? null : 'backgrounds')}>배경</button>
            </div>
          </>
        )}
      </div>
      {writing && <WriteDialog start={writing.text} edit={writing.id !== null} onClose={() => setWriting(null)} onDone={(text) => write(writing.id, text)} />}
      {state.kind === 'conflict' && (
        <Dialog title="다른 창에서도 이 페이지를 바꿨어요" onClose={() => {}}>
          <p>어느 쪽을 쓸까요? 고르지 않은 쪽도 이 화면을 닫기 전에는 [되돌리기]로 볼 수 있어요.</p>
          <button className="main" onClick={() => settle(true)}>지금 이 화면의 내용</button>
          <button onClick={() => settle(false)}>다른 창의 내용</button>
        </Dialog>
      )}
    </dialog>
  );
}

function WriteDialog({ start, edit, onClose, onDone }: { start: string; edit: boolean; onClose: () => void; onDone: (text: string) => void }) {
  const [text, setText] = useState(start);
  return (
    <Dialog title={edit ? '글 고치기' : '글 쓰기'} onClose={onClose}>
      <textarea aria-label="다이어리 글" autoFocus rows={4} maxLength={LIMIT.text} placeholder="오늘 하루는 어땠나요?" value={text} onChange={(event) => setText(event.target.value)} />
      <div className="buttons even">
        <button onClick={onClose}>취소</button>
        <button className="main" disabled={!edit && !text.trim()} onClick={() => onDone(text)}>{edit ? '저장' : '붙이기'}</button>
      </div>
    </Dialog>
  );
}
