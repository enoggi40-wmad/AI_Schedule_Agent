"""여러 날 반복 일정에서 '오후 1시부터 11시까지' 같은 시간 범위를 읽는다 (2026-12-09 우진님 대화).

예전에는 범위의 끝을 버리고 "한 번 진행하는 데 얼마나 걸릴 예정이야?"를 다시 물었다.
임시 DB만 쓴다.
"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

os.environ['TODO_AGENT_DB_PATH'] = str(Path(tempfile.mkdtemp()) / 'repeat_span.sqlite')
os.environ.setdefault('TODO_AGENT_DEBUG', '0')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from agent.daily_range import day_text
from database.connection import db, korea_now

today = korea_now().date()


def words(n):
    return (today + timedelta(days=n))


def phrase(n, m):
    a, b = words(n), words(m)
    return f'{a.month}월 {a.day}일', f'{b.month}월 {b.day}일'


def talk(*turns):
    ctx = AgentContextV26(ui_mode='streamlit')
    results = [agent_turn_v26(text, ctx) for text in turns]
    return ctx, results


def plain_text(text):
    for bad in ('&#39;', '을(를)', '(120분)', str(today.year) + '-'):
        assert bad not in text, (bad, text)
    assert text.count('~') < 2, text  # two '~' on one line become a strikethrough


def main():
    start, end = phrase(8, 9)
    # The owner's dialogue, word for word except the dates.
    ctx, (first, second) = talk(f'{start} ~ {end} 인간관계론 공부 일정 추가해줘 오후 1시부터 11시까지 할거야', '응')
    assert first['status'] == 'needs_information', first
    assert first['question'] == f'{day_text(words(8))}부터 {day_text(words(9))}까지 매일 하는 일정이야?', first
    assert second['status'] == 'awaiting_user_approval', second
    args = ctx.pending['args']
    assert (args['title'], args['domain'], args['time'], args['minutes'], len(args['dates'])) == (
        '인간관계론 공부', 'Class Study', '13:00', 600, 2), args
    summary = ctx.pending['summary']
    assert summary.startswith(f'‘인간관계론 공부’를 {day_text(words(8))}부터 {day_text(words(9))}까지 '
                              '매일 13:00–23:00(10시간), 총 2번 추가할까요?'), summary
    assert '분류: 공부' in summary, summary
    plain_text(summary)
    with db:
        before = db.execute('SELECT COUNT(*) FROM work_sessions').fetchone()[0]
    done = agent_turn_v26('응', ctx)
    assert done['status'] == 'committed', done
    plain_text(done['message'])
    assert done['message'].startswith('‘인간관계론 공부’를 '), done
    rows = db.execute("SELECT s.work_date, s.start_time, s.minutes FROM work_sessions s JOIN todo t ON t.id=s.todo_id "
                      "WHERE t.title='인간관계론 공부' ORDER BY s.work_date").fetchall()
    assert [tuple(r) for r in rows] == [(words(8).isoformat(), '13:00', 600), (words(9).isoformat(), '13:00', 600)], rows
    assert len(rows) == db.execute('SELECT COUNT(*) FROM work_sessions').fetchone()[0] - before

    # Everything in one sentence: no question at all.
    start, end = phrase(10, 13)
    ctx, (only,) = talk(f'{start}부터 {end}까지 매일 운동 일정 추가해줘 저녁 7시부터 8시 반까지')
    assert only['status'] == 'awaiting_user_approval', only
    assert (ctx.pending['args']['time'], ctx.pending['args']['minutes']) == ('19:00', 90), ctx.pending
    assert ctx.pending['args']['title'] == '운동', ctx.pending

    # The start time is asked; a range answers both start and length.
    start, end = phrase(10, 13)
    ctx, (asked, answered) = talk(f'{start}부터 {end}까지 매일 산책 일정 추가해줘', '저녁 7시부터 8시 반까지')
    assert '몇 시에 시작' in asked['question'], asked
    assert answered['status'] == 'awaiting_user_approval', answered
    assert '19:00–20:30(1시간 30분)' in ctx.pending['summary'], ctx.pending

    # Length asked after a start time: the question uses the right particle.
    ctx, results = talk(f'{start}부터 {end}까지 매일 독서 일정 추가해줘 오후 9시')
    assert results[-1]['question'].startswith('‘독서’를 한 번 하는 데'), results[-1]
    print('repeat with a time range: ok')


if __name__ == '__main__':
    main()
