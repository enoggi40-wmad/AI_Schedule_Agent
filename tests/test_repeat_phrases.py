"""4단계(12-15): 반복 일정 문장을 코드가 읽어 바로 제안한다. 임시 DB만 쓴다.

'매일 저녁 7시 운동 20일까지', '월수금 9시 수업', '주말마다 10시 등산 4주 동안',
'매일 아침 8시에 30분씩 영어 공부할래, 이번 주 금요일까지'.
"""
from datetime import date, timedelta
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=str(Path(tempfile.mkdtemp()) / 'repeat.sqlite'), TODO_AGENT_DEBUG='0')

from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26
from agent.repeat_phrases import end_from_answer, read_repeat, title_of, weekday_set
from database.connection import db, korea_now

MON = date(2026, 12, 14)  # a Monday


def parser():
    tue = MON + timedelta(days=1)
    r = read_repeat('매일 저녁 7시 운동 20일까지', tue, '17:00')
    assert r['title'] == '운동' and r['time'] == '19:00' and r['start_date'] == '2026-12-15', r
    assert r['end_date'] == '2026-12-20' and 'weekdays' not in r and 'minutes' not in r, r
    r = read_repeat('매일 저녁 7시 운동 20일까지', tue, '19:30')
    assert r['start_date'] == '2026-12-16', 'after 19:00 it starts tomorrow'
    r = read_repeat('매일 아침 8시에 30분씩 영어 공부할래, 이번 주 금요일까지', tue, '07:00')
    assert (r['title'], r['time'], r['minutes'], r['end_date']) == ('영어 공부', '08:00', 30, '2026-12-18'), r
    r = read_repeat('월수금 9시 수업', tue, '07:00')
    assert (r['title'], r['time'], r['weekdays']) == ('수업', '09:00', [0, 2, 4]) and 'end_date' not in r, r
    assert read_repeat('매주 화목 오후 2시 스터디 추가해줘', tue, '07:00')['weekdays'] == [1, 3]
    assert read_repeat('주말마다 10시 등산', tue, '07:00')['weekdays'] == [5, 6]
    assert read_repeat('평일마다 아침 7시 30분 조깅 4주 동안', tue, '07:00')['end_date'] == '2027-01-11'
    assert read_repeat('월요일마다 오후 3시 동아리 회의', tue, '07:00')['title'] == '동아리 회의'
    assert read_repeat('매주 월요일 오후 3시 동아리 회의', tue, '07:00')['weekdays'] == [0]
    assert weekday_set('월수금 수업') == [0, 2, 4] and weekday_set('수업 듣기') is None
    assert weekday_set('토요일마다 청소') == [5], '토요일 is one day, not 토 and 일'
    assert title_of('월수금 9시 수업') == '수업'
    # Not a new repeat: questions, edits, deletes, one-off schedules.
    for text in ('수업 일정 보여줘', '월수금 수업 언제야?', '오늘 저녁 7시 운동 추가해줘', '운동 매일 7시로 바꿔줘',
                 '매일 일정 보여줘', '매일 하는 운동 삭제해줘', '다음 주 수요일 오후 2시에 동아리 모임 1시간 30분',
                 '토요일에 엄마 생신 저녁 식사 6시부터 2시간'):
        assert read_repeat(text, tue, '07:00') is None, text
    assert end_from_answer('이번 달 말까지', '2026-12-16') == '2026-12-31'
    assert end_from_answer('4주 동안', '2026-12-16') == '2027-01-12'
    assert end_from_answer('12월 31일까지', '2026-12-16') == '2026-12-31'
    assert end_from_answer('글쎄', '2026-12-16') is None
    assert read_repeat('매일 밤 10시 일기 1월 5일까지', tue, '07:00')['end_date'] == '2027-01-05', '1월 is next year'


def seed():
    with db:
        db.execute('DELETE FROM work_sessions')
        db.execute('DELETE FROM todo')
        db.execute("INSERT INTO todo(id,title,domain,progress,minutes,subtasks,notes) "
                   "VALUES(3,'아침 운동','Lifestyle','미진행',30,'[]','')")
        tomorrow = (korea_now().date() + timedelta(days=1)).isoformat()
        db.execute("INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(13,3,?,'07:00',30)",
                   (tomorrow,))


def talk(*lines):
    seed()
    ctx = AgentContextV26(ui_mode='streamlit')
    result = None
    for line in lines:
        result = agent_turn_v26(line, ctx)
    return result, ctx


def text_of(result):
    return result.get('question') or result.get('summary') or result.get('message') or ''


def conversations():
    tomorrow = korea_now().date() + timedelta(days=1)
    end = (tomorrow + timedelta(days=20)).isoformat()
    month_day = f'{int(end[5:7])}월 {int(end[8:])}일'

    # Daily, no length: one hour, said in the proposal; nothing saved before 승인.
    result, ctx = talk(f'매일 저녁 9시 30분 산책 {month_day}까지')
    assert result['status'] == 'awaiting_user_approval', result
    args = ctx.pending['args']
    assert args['time'] == '21:30' and args['minutes'] == 60 and args['end_date'] == end, args
    assert '매일 21:30–22:30(1시간)' in result['summary'] and '1시간으로 잡았어요' in result['summary'], result
    assert db.execute('SELECT COUNT(*) FROM todo').fetchone()[0] == 1
    # '1시간 반으로 해줘' right after: the same repeat with the new length.
    result = agent_turn_v26('1시간 반으로 해줘', ctx)
    assert result['status'] == 'awaiting_user_approval' and ctx.pending['args']['minutes'] == 90, result
    assert '1시간으로 잡았어요' not in result['summary']

    # Weekdays: the end is asked once, with choices; then the proposal lists the days; approval saves only them.
    result, ctx = talk('월수금 9시 수업')
    assert result['status'] == 'needs_information' and '언제까지' in text_of(result), result
    assert '4주 동안' in ctx.repeat_draft['end_choices']
    result = agent_turn_v26('4주 동안', ctx)
    assert result['status'] == 'awaiting_user_approval' and '매주 월·수·금 09:00–10:00' in result['summary'], result
    dates = ctx.pending['args']['dates']
    assert dates and all(date.fromisoformat(d).weekday() in (0, 2, 4) for d in dates), dates
    agent_turn_v26('응', ctx)
    saved = db.execute("SELECT work_pattern, pattern_weekdays FROM todo WHERE title='수업'").fetchone()
    assert tuple(saved) == ('특정 요일', '월수금'), tuple(saved)
    rows = [r[0] for r in db.execute("SELECT work_date FROM work_sessions s JOIN todo t ON t.id=s.todo_id "
                                     "WHERE t.title='수업' ORDER BY work_date")]
    assert rows == dates, (rows, dates)

    # No time: free times across all the days are offered, then a clock answer stages the proposal.
    result, ctx = talk('매일 독서할래', '이번 달 말까지' if korea_now().day <= 20 else '4주 동안')
    assert result['status'] == 'needs_information' and '모든 날 비어 있는 시간' in text_of(result), result
    choice = ctx.repeat_draft['time_choices'][0]
    result = agent_turn_v26(choice, ctx)
    assert result['status'] == 'awaiting_user_approval' and ctx.pending['args']['time'] == choice, result

    # Overlap: the stage-2 three choices; keep both saves without moving '아침 운동'.
    result, ctx = talk(f'매일 아침 7시 스트레칭 {month_day}까지')
    assert '있어서 겹쳐요' in text_of(result) and ctx.repeat_draft.get('conflict_session_id') == 13, result
    result = agent_turn_v26('겹쳐도 그대로 저장', ctx)
    assert result['status'] == 'awaiting_user_approval' and ctx.pending['args'].get('allow_overlap'), result
    agent_turn_v26('응', ctx)
    assert db.execute('SELECT start_time FROM work_sessions WHERE id=13').fetchone()[0] == '07:00'

    # The measure sentence that used to be read as a lookup (#6).
    result, ctx = talk('매일 아침 8시에 30분씩 영어 공부할래, 이번 주 금요일까지')
    if korea_now().date().weekday() < 4 or (korea_now().date().weekday() == 4 and korea_now().strftime('%H:%M') < '08:00'):
        assert result['status'] == 'awaiting_user_approval', result
        assert '매일 08:00–08:30(30분)' in result['summary'], result


def main():
    parser()
    conversations()
    print('repeat phrases: ok')


if __name__ == '__main__':
    main()
