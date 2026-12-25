"""하루's everyday talk (agent/talk.py) through the API's chat, with the model replaced by fixed readings.

Made-up schedules in a throwaway folder. Run: .venv-api\\Scripts\\python.exe tests\\test_talk.py
"""
from datetime import timedelta
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

os.environ['TODO_AGENT_NOW'] = '2026-12-25T10:00'  # a Friday
os.environ['TODO_AGENT_DEBUG'] = '0'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import api  # noqa: E402,F401  (API mode first)
from agent import model_call, talk, understand  # noqa: E402
from api import chat, devices, runtime  # noqa: E402
from database.connection import korea_now  # noqa: E402

READING = {}
passed = failed = 0


def check(name, value, extra=''):
    global passed, failed
    passed, failed = passed + bool(value), failed + (not value)
    print('PASS' if value else 'FAIL', name, '' if value else ascii(extra), file=sys.stderr)


def fake(_messages, _schema=None):
    if callable(READING.get('do')):
        READING['do']()
    return {k: v for k, v in READING.items() if k != 'do'}


def day(n):
    return (korea_now().date() + timedelta(days=n)).isoformat()


def fresh():
    device = devices._open[devices.create()]
    with device.active():
        for title, due, sessions in (('팀 회의', '', [(1, '14:00', 60)]), ('알바', '', [(1, '18:00', 240)]), ('치과', '', [(5, '15:00', 30)]),
                                     ('역사 과제', day(4), [])):
            number = device.store.db.execute(
                "INSERT INTO todo(title,domain,deadline,progress,minutes,subtasks,notes,detail,content) VALUES(?,'Lifestyle',?,'미진행',60,'[]','',0,'')",
                (title, due)).lastrowid
            for n, clock, minutes in sessions:
                device.store.db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(?,?,?,?)', (number, day(n), clock, minutes))
        device.store.db.commit()
    return device


def rows(device):
    return {t: (d, c, m) for t, d, c, m in device.store.db.execute(
        'SELECT t.title,s.work_date,s.start_time,s.minutes FROM work_sessions s JOIN todo t ON t.id=s.todo_id')}


def main():
    runtime.QuietStdout.write = lambda _self, text: len(text)
    sys.stdout = runtime.QuietStdout(sys.stdout)
    understand.ask_model = fake
    talk.ask_text = lambda _messages: READING.get('text', '모름')
    with tempfile.TemporaryDirectory(prefix='talk-', ignore_cleanup_errors=True) as folder:
        devices.ROOT = Path(folder)
        try:
            run()
        finally:
            devices.close_all()
    print(f'{passed}/{passed + failed} passed', file=sys.stderr)
    return failed


def run():
    def boom():
        raise AssertionError('the model was asked')
    d = fresh()
    with d.active():
        say = lambda text, **more: chat.turn(d, text, **more)  # noqa: E731
        READING.update(do=boom)
        check('question by name', '14:00~15:00' in say('팀 회의 몇시더라')['message'])
        say('1시간만 미뤄줘')
        check('a change with no name', rows(d)['팀 회의'] == (day(1), '15:00', 60), rows(d))
        say('아니다 원래대로')
        check('put back', rows(d)['팀 회의'] == (day(1), '14:00', 60), rows(d))
        say('내일 알바 5시로 당겨줘')
        check('named, the nearer 5 o’clock', rows(d)['알바'] == (day(1), '17:00', 240), rows(d))
        say('치과 몇시야')
        say('목요일로 미뤄줘')
        check('the weekday after it', rows(d)['치과'][0] == day(6), rows(d))
        say('내일 뭐 있어?')
        READING.update(do=None, kind='move', targets=[], mood='')
        kept = rows(d)
        say('1시간만 미뤄줘')
        check('after several were shown, no name moves nothing', rows(d) == kept, rows(d))
        say('취소')
        READING.update(do=boom)
        check('nothing on that day', '없어요' in say('일요일은?')['message'])
        answer = say('역사 과제 언제까지야')
        check('deadline', '12월 29일' in answer['message'], answer['message'])
        answer = say('하루만 미루자')
        check('a deadline still asks', answer['waiting_for_approval'] and '12월 30일' in answer['message'], answer['message'])
        answer = say('ㄴㄴ')
        check('no', not answer['waiting_for_approval'] and '2026' not in answer['message'], answer['message'])
        say('알바 언제지')
        answer = say('그거 지워줘')
        check('a delete still asks', answer['waiting_for_approval'] and '알바' in rows(d), answer['message'])
        say('취소하지마 잘못 말했어')
        check('keep it', '알바' in rows(d) and not d.ctx.pending)
        say('그거 지워줘')
        say('ㅇㅇ')
        check('yes', '알바' not in rows(d))
        check('who', '하루' in say('넌 누구야?')['message'])

    d = fresh()
    with d.active():
        before = rows(d)
        READING.update(do=None, kind='chat', targets=[], mood='tired')
        check('warm', say_ok(d, '오늘 진짜 고되네', talk.MOODS['tired']))
        READING.update(kind='move')
        check('a mood is never a change', say_ok(d, '너무 졸려', talk.MOODS['sleepy']))
        READING.update(kind='cant')
        check('honest', '못 해요' in chat.turn(d, '피자 시켜줘')['message'])
        READING.update(kind='ask', text='내일 09:00에 병원이 있어요.')
        check('an invented time is not shown', '09:00' not in chat.turn(d, '요즘 바쁜 편이야?')['message'])
        READING.update(text='일정을 등록했어요.')
        check('an invented save is not shown', '등록했' not in chat.turn(d, '요즘 바쁜 편이야?')['message'])
        READING.update(text='아니')
        check('one curt word is not an answer', len(chat.turn(d, '요즘 바쁜 편이야?')['message']) > 8)
        check('talk changes nothing', rows(d) == before)
        READING.update(kind='chat')
        answer = chat.turn(d, '모레 새벽 2시에 공항버스')
        check('a plan is written down, not chatted away', '공항버스' in answer['message'] and '30분' in [b['label'] for b in answer['buttons']], answer)

        # stop and no answer: the turn never happened
        chat.turn(d, '팀 회의 몇시야')
        focus, said = d.ctx.focus, len(d.ctx.messages)

        def stopped():
            d.stopper.stop()
            model_call.check()
        READING.update(do=stopped, kind='create')
        said_back = chat.turn(d, '모레 낮 1시에 산책 30분 넣어줘')['message']
        check('stop', '멈췄어요' in said_back and rows(d) == before, said_back)
        check('stop leaves the talk as it was', d.ctx.focus == focus and len(d.ctx.messages) == said)

        def down():
            raise model_call.Unavailable
        READING.update(do=down)
        turn, log = d.turn_id, len(d.log)
        try:
            chat.turn(d, '모레 낮 1시에 산책 30분 넣어줘')
            check('no model', False)
        except model_call.Unavailable:
            check('no model', d.turn_id == turn and len(d.log) == log and rows(d) == before)

    # the connection itself is cut while Ollama is thinking
    import socket
    server = socket.create_server(('127.0.0.1', 0))
    model_call.OLLAMA_URL = f'http://127.0.0.1:{server.getsockname()[1]}/api/chat'
    stopper = model_call.Stopper()
    threading.Timer(0.3, stopper.stop).start()
    began = time.monotonic()
    try:
        with model_call.stoppable(stopper):
            model_call.post({}, 20)
        check('cut', False, 'an answer came')
    except model_call.Stopped:
        check('cut', time.monotonic() - began < 3, time.monotonic() - began)
    server.close()
    for text, spoken in (('변경을 취소했어. DB는 그대로야.', '알겠어요. 그대로 뒀어요.'), ('‘가지 마’ 언제 할까?', '‘가지 마’ 언제 할까요?'),
                         ('새 날짜를 알려줘.', '새 날짜를 알려주세요.'), ('2026-12-28 15:00', '12월 28일(월) 15:00')):
        check('spoken ' + ascii(spoken)[:20], chat.spoken(text) == spoken, chat.spoken(text))


def say_ok(device, text, lines):
    return chat.turn(device, text)['message'] in lines


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
