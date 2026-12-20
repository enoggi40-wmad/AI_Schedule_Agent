"""Score the agent on the sentences in measure_sentences.csv (edit that file in Excel or Notepad).

Each sentence runs on a throwaway database seeded with the same sample schedule, through the real
chat path (rules first, then the local Ollama model). Nothing is approved unless the "이전 대화"
column says "응". The real data/todo.db is never opened.

Usage: Measure.bat  (or: python evaluation_pilot/measure.py [sentences.csv])
"""
import csv
from datetime import datetime, timedelta
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.environ['TODO_AGENT_DB_PATH'] = str(Path(tempfile.mkdtemp(prefix='measure-')) / 'measure.sqlite')
os.environ.setdefault('TODO_AGENT_DEBUG', '0')
# 12-18: the same clock every run (Wednesday 10:00), so date and time-of-day sentences do not drift.
os.environ.setdefault('TODO_AGENT_NOW', '2026-12-16T10:00')

from agent.actions import AgentContextV26  # noqa: E402  (after the temp DB path is set)
from agent.controller import agent_turn_v26  # noqa: E402
from database.connection import db, korea_now  # noqa: E402
from services.plain_text import plain  # noqa: E402  (what the app shows)

LABELS = {
    'create_todo': '등록', 'create_recurring_todo': '등록', 'create_session': '등록',
    'create_recurring_sessions': '등록', 'reschedule_todo_sessions': '옮기기', 'reschedule_plan': '옮기기',
    'edit_daily_range': '옮기기', 'delete_sessions_by_ids': '삭제', 'delete_todo': '삭제', 'cancel_todo': '삭제',
    'complete_todo': '완료',
}


# Replies that mean the request was not understood, whatever the status says.
FAILURE_TEXT = ('처리하지 못했어', '실행하지 못했어', '만들지 못했어')


def seed():
    """The same small schedule for every sentence: today, tomorrow and a deadline in three days."""
    today = korea_now().date()
    day = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
    with db:
        db.execute('DELETE FROM work_sessions')
        db.execute('DELETE FROM todo')
        todos = [
            (1, '졸업 작품 제작', 'Careers', '미진행', 180, '[]', '', ''),
            (2, '교수님 면담', 'Class Study', '미진행', 60, '[]', '', ''),
            (3, '운동', 'Lifestyle', '미진행', 30, '[]', '', ''),
            (4, '보고서 제출', 'Careers', '진행 중', 60,
             '[{"title": "자료 조사", "progress": "완료"}, {"title": "초안 작성", "progress": "미진행"}]', '', day(3)),
            (5, '영어 단어 외우기', 'Class Study', '미진행', 30, '[]', '', ''),
        ]
        db.executemany('INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes,deadline,detail) '
                       'VALUES(?,?,?,?,?,?,?,?,?)', [(*t, int(t[5] != '[]')) for t in todos])
        db.executemany('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)', [
            (11, 1, day(0), '20:00', 180), (12, 2, day(0), '14:00', 60), (13, 3, day(1), '07:00', 30),
            (14, 5, day(0), '18:00', 30)])


def outcome(result, ctx):
    """What the agent did with the last sentence, as one of the labels used in the CSV."""
    if result is None:
        return '실패', ''
    status = result.get('status')
    if status == 'navigate':
        return '화면이동', result.get('message') or ''
    message = result.get('summary') or result.get('message') or result.get('question') or ''
    pending = ctx.pending if status == 'awaiting_user_approval' else None
    if pending:
        action, args = pending['action'], pending['args']
        if action == 'reschedule_session':
            old = db.execute('SELECT * FROM work_sessions WHERE id=?', (args['session_id'],)).fetchone()
            moved = old and (args.get('date'), args.get('time')) != (old['work_date'], old['start_time'])
            return ('옮기기' if moved or not old or args.get('minutes') == old['minutes'] else '길이변경'), message
        if action in ('update_todo', 'update_todo_details'):
            changes = args.get('changes', {})
            if 'subtasks' in changes:
                return '세부할일', message
            if 'notes' in changes:
                return '노트', message
            if 'title' in changes:
                return '제목변경', message
            if changes.keys() & {'deadline', 'deadline_time'}:
                return '마감변경', message
            if changes.get('progress') == '완료':
                return '완료', message
            return '수정', message
        return LABELS.get(action, action), message
    if status in ('error', 'failed') or any(text in message for text in FAILURE_TEXT):
        return '실패', message
    if status == 'needs_information':
        return '질문', message
    if status == 'committed':
        return '저장됨', message
    return '조회', message


def run_case(row):
    seed()
    ctx = AgentContextV26(ui_mode='streamlit')
    started = time.perf_counter()
    try:
        for text in [t.strip() for t in (row.get('이전 대화') or '').split('|') if t.strip()]:
            agent_turn_v26(text, ctx)
        result = agent_turn_v26(row['문장'], ctx)
        got, reply = outcome(result, ctx)
        reply = plain(reply)  # the user sees the app's cleaned text
    except Exception as exc:  # a crash is a wrong answer, not the end of the run
        got, reply = '실패', f'{type(exc).__name__}: {exc}'
    seconds = time.perf_counter() - started
    expected = [label.strip() for label in row['정답'].split('/') if label.strip()]
    ok = got in expected or ('변경없음' in expected and got in ('조회', '질문'))
    must = (row.get('답에 있어야') or '').strip()
    must_not = (row.get('답에 없어야') or '').strip()
    reasons = []
    if not ok:
        reasons.append(f'정답 {row["정답"]} / 실제 {got}')
    if must and must not in reply:
        reasons.append(f'답에 "{must}" 없음')
    if must_not and must_not in reply:
        reasons.append(f'답에 "{must_not}" 있음')
    return {'번호': row['번호'], '결과': 'PASS' if not reasons else 'FAIL', '문장': row['문장'],
            '정답': row['정답'], '실제': got, '이유': '; '.join(reasons),
            'ID 노출': 'Y' if 'ID' in reply or '회차 ' in reply else '', '초': f'{seconds:.1f}',
            '답': reply.replace('\n', ' / ')[:300]}


def main():
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / 'measure_sentences.csv'
    with open(source, encoding='utf-8-sig', newline='') as handle:
        rows = [row for row in csv.DictReader(handle) if (row.get('문장') or '').strip()]
    results = []
    for row in rows:
        result = run_case(row)
        results.append(result)
        print(f"{result['번호']:>3} {result['결과']} {result['초']:>5}s  {result['문장'][:40]}"
              + (f"  ← {result['이유']}" if result['이유'] else ''), flush=True)
    passed = sum(r['결과'] == 'PASS' for r in results)
    out_dir = HERE / 'results'
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"measure_{datetime.now():%Y%m%d_%H%M%S}.csv"
    with open(out, 'w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    slow = sum(float(r['초']) for r in results)
    print(f'\n점수: {passed}/{len(results)} PASS · 총 {slow:.0f}초 · ID 노출 {sum(bool(r["ID 노출"]) for r in results)}건')
    print(f'결과 파일: {out}')
    db.close()


if __name__ == '__main__':
    main()
