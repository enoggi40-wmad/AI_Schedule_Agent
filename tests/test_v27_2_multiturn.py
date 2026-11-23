"""Current-date regression: multi-turn intake, past-date exclusion and approval.

This replaces the older scenario that hard-coded 2026-11-09 and assumed a domain
without asking. The test uses an isolated database and does not call Ollama.
"""
import contextlib
import io
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

fd, dbpath = tempfile.mkstemp(prefix='v272_current_', suffix='.db')
os.close(fd)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['TODO_AGENT_DB_PATH'] = dbpath
os.environ['TODO_AGENT_DEBUG'] = '0'

from agent.controller import AgentContextV26, agent_turn_v26, _user_range
from database.connection import db, korea_now


def turn(text, ctx):
    def no_model(_messages):
        raise AssertionError('This scenario should not call Ollama')
    with contextlib.redirect_stdout(io.StringIO()):
        return agent_turn_v26(text, ctx, client=no_model)


try:
    today = korea_now().date()
    start = (today - timedelta(days=1)).isoformat()
    end = (today + timedelta(days=3)).isoformat()
    assert _user_range(f'{start}부터 {end}까지') == (start, end)
    assert _user_range('2026년 11월 9일 부터 2026년 12월 20일 까지') == ('2026-11-09', '2026-12-20')
    assert _user_range('2026 11 09 ~ 2026 12 20') == ('2026-11-09', '2026-12-20')

    ctx = AgentContextV26()
    r = turn('졸업작품도 제작할거야', ctx)
    assert r['status'] == 'needs_information' and '분류' in r['message'], r
    assert ctx.repeat_draft['title'] == '졸업작품 제작'
    r = turn('Careers', ctx)
    assert '언제부터' in r['message'], r
    r = turn(f'{start}부터 {end}까지', ctx)
    assert '매일' in r['message'], r
    r = turn('응', ctx)
    assert '몇 시' in r['message'], r
    r = turn('16:00', ctx)
    assert '얼마나' in r['message'], r
    r = turn('1시간', ctx)
    assert '이미 지난' in r['message'], r
    assert ctx.pending is None
    r = turn('응', ctx)
    assert r['status'] == 'awaiting_user_approval', r
    args = ctx.pending['args']
    assert args['title'] == '졸업작품 제작' and args['domain'] == 'Careers'
    assert args['time'] == '16:00' and args['minutes'] == 60
    expected = [(today + timedelta(days=n)).isoformat() for n in range(4)
                if datetime.combine(today + timedelta(days=n), datetime.strptime('16:00', '%H:%M').time())
                >= korea_now().replace(tzinfo=None)]
    assert args['dates'] == expected, args
    assert args['start_date'] == expected[0] and args['end_date'] == expected[-1]
    assert db.execute('SELECT COUNT(*) FROM work_sessions').fetchone()[0] == 0
    r = turn('응', ctx)
    assert r['status'] == 'committed', r
    assert db.execute('SELECT COUNT(*) FROM work_sessions').fetchone()[0] == len(expected)
    print('PASS: current-date multi-turn intake, domain, date parsing, past-date consent and approval')
finally:
    db.close()
    os.unlink(dbpath)
