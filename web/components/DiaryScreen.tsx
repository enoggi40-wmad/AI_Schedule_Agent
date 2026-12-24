'use client';
import { useState } from 'react';
import { addDays, today } from '@/lib/dates';
import { emptyPage } from '@/lib/diary';
import type { Catalog, Diary, DiaryPage } from '@/lib/types';
import { DiaryEditor } from './DiaryEditor';
import { DiaryPaper } from './DiaryPaper';
import { useData, useStore, Waiting } from './store';

/** One page per date. Looking and decorating are apart, so scrolling never moves a sticker. */
export function DiaryScreen({ day, setDay }: { day: string; setDay: (day: string) => void }) {
  const { refresh } = useStore();
  const { data, error, again } = useData<Diary>(`/diary/${day}`);
  const pictures = useData<Catalog>('/diary/catalog');
  const catalog = pictures.data;
  const [editing, setEditing] = useState(false);
  // What was just saved here, shown until the server's copy has been read again.
  const [saved, setSaved] = useState<{ version: number; page: DiaryPage } | null>(null);
  const isToday = day === today();
  const now = data && (saved && saved.version >= data.version ? saved : data);
  return (
    <main className="diary">
      <header className="row">
        <button className="icon" aria-label="전날" onClick={() => setDay(addDays(day, -1))}>◀</button>
        <h1 className="grow" style={{ textAlign: 'center' }}>{data?.title ?? (isToday ? '오늘' : day)}</h1>
        <button className="icon" aria-label="다음 날" onClick={() => setDay(addDays(day, 1))}>▶</button>
      </header>
      {!isToday && <button className="plain" onClick={() => setDay(today())}>오늘로 돌아가기</button>}
      {!now || !catalog ? <Waiting error={error ?? pictures.error} again={() => { again(); pictures.again(); }} /> : (
        <>
          <DiaryPaper page={now.page ?? emptyPage(catalog.backgrounds[0].id)} lines={data.schedule} catalog={catalog} />
          <button className="main" onClick={() => setEditing(true)}>꾸미기</button>
          {!now.page?.items.length && <p className="muted" style={{ textAlign: 'center' }}>{data.schedule.length ? '일정이 스티커로 붙어 있어요. 옮기고 꾸며도 실제 일정은 바뀌지 않아요.' : '이날은 잡힌 일정이 없어요. 스티커와 글을 붙여 보세요.'}</p>}
          {editing && (
            <DiaryEditor day={day} title={data.title} start={now.page ?? emptyPage(catalog.backgrounds[0].id)} version={now.version}
              lines={data.schedule} catalog={catalog}
              onClose={(page, version) => { if (version) setSaved({ page, version }); setEditing(false); refresh(); }} />
          )}
        </>
      )}
    </main>
  );
}
