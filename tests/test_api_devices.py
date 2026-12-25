"""베타 1단계(12-23): 두 기기의 일정·장소·대화·제안·되돌리기가 섞이지 않는다. 임시 폴더만 쓰고 AI는 부르지 않는다.

실행: .venv-api\\Scripts\\python.exe tests\\test_api_devices.py
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
import hashlib
import http.client
import io
import json
import logging
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.pop('TODO_AGENT_DEBUG', None)
os.environ['TODO_AGENT_DB_PATH'] = str(Path(tempfile.mkdtemp()) / 'default.db')  # must never appear

OPENED = []
_connect = sqlite3.connect


def _recorded(path, *args, **options):
    OPENED.append(str(path))
    return _connect(path, *args, **options)


sqlite3.connect = _recorded

from api import access, backup, devices, kakao, main, runtime, set_kakao  # noqa: E402
from tests import fake_kakao  # noqa: E402
from agent import controller, talk, understand  # noqa: E402
from config import DB_PATH  # noqa: E402
from database import device_scope  # noqa: E402
from database.connection import DB_LOCK, db, korea_now  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

devices.ROOT = Path(tempfile.mkdtemp()) / 'devices'
DAY = (korea_now().date() + timedelta(days=2)).isoformat()
SAY = f'{int(DAY[5:7])}월 {int(DAY[8:])}일'


def no_model(*_args, **_options):
    raise OSError('no model in tests')


def no_chat(_messages):
    raise controller.AgentError('Ollama 연결 실패')  # what the real call raises


def offline():
    understand.ask_model = no_model
    controller.ollama_chat_v26 = controller._REAL_CLIENT = no_chat
    talk.ask_text = lambda _messages: '모름'


offline()


class Phone:
    def __init__(self, client, token=None):
        self.client = client
        self.token = token or client.post('/redeem', json={'code': access.invite()}).json()['token']

    def call(self, method, path, body=None, status=200):
        r = self.client.request(method, path, json=body, headers={'Authorization': f'Bearer {self.token}'})
        assert r.status_code == status, (method, path, r.status_code, r.text)
        return r.json()

    def say(self, text, **more):
        return self.call('POST', '/chat', {'text': text, **more})

    def titles(self):
        return [todo['title'] for todo in self.call('GET', '/todos')]

    def add(self, title, clock, **more):
        return self.call('POST', '/todos', {'title': title, 'date': DAY, 'start_time': clock, 'minutes': 60, **more})


def pair(client):
    return Phone(client), Phone(client)


def token_is_required(client):
    good = Phone(client).token
    bad = [None, '', 'Bearer', 'Bearer x', 'Bearer ' + 'a' * 43, 'Bearer ../../todo', 'Bearer ' + good[:-1],
           'Bearer ' + good + 'a', 'Basic ' + good]
    for path in ('/today', '/todos', '/places', '/chat', f'/calendar/{DAY}'):
        for value in bad:
            r = client.get(path, headers={} if value is None else {'Authorization': value})
            assert r.status_code == 401, (path, value, r.status_code)
    assert client.post('/chat', json={'text': '안녕'}).status_code == 401
    assert client.get('/health').json() == {'ok': True}
    assert client.get('/health', headers={'Host': 'evil.example'}).status_code == 400
    assert not any(good in str(path) for path in devices.ROOT.rglob('*')), 'the token itself is on disk'


def chat_and_undo_stay_apart(client):
    a, b = pair(client)
    said = a.say(f'{SAY} 오후 5시에 은행 30분 일정 추가해줘')
    assert said['status'] == 'committed' and said['can_undo'], said
    assert b.titles() == [] and a.titles() == ['은행']
    assert b.call('POST', '/undo', status=400), 'B has nothing to undo'
    assert b.say('되돌려줘')['status'] == 'error' and a.titles() == ['은행']
    assert b.say(f'{SAY} 오후 5시에 병원 30분 일정 추가해줘')['status'] == 'committed', 'no clash with A at the same time'
    assert a.say('되돌려줘')['status'] == 'undone'
    assert a.titles() == [] and b.titles() == ['병원']
    assert '은행' not in str(b.call('GET', '/chat')) and '병원' not in str(a.call('GET', '/chat'))


def approvals_stay_apart(client):
    a, b = pair(client)
    a.add('A공부', '10:00'), b.add('B공부', '10:00')
    asked = a.say(f'{SAY} A공부 일정 삭제해줘')
    assert asked['waiting_for_approval'] and [x['label'] for x in asked['buttons']][0] == '승인', asked
    assert not b.call('GET', '/chat')['waiting_for_approval']
    b.say('응')
    on_day = lambda phone: [c['todo']['title'] for c in phone.call('GET', f'/calendar/{DAY}')['cards'] if c['sessions']]
    assert on_day(a) == ['A공부'], "B's 응 approved A's proposal"
    assert on_day(b) == ['B공부']
    b.call('POST', '/chat', {'text': '응', 'turn_id': asked['turn_id']}, status=409)
    done = a.say('응', turn_id=asked['turn_id'])
    assert done['status'] == 'committed', done
    a.call('POST', '/chat', {'text': '응', 'turn_id': asked['turn_id']}, status=409)
    assert on_day(a) == [] and on_day(b) == ['B공부']


def screens_stay_apart(client):
    a, b = pair(client)
    a.add('A운동', '09:00', location='헬스장'), b.add('B수업', '09:00', location='학교')
    tid = a.call('GET', '/todos')[0]['id']
    assert tid == b.call('GET', '/todos')[0]['id'], 'same number, different to-do'
    offer = a.call('DELETE', f'/todos/{tid}')
    assert offer['status'] == 'needs_approval' and a.titles() == ['A운동']
    b.call('POST', f"/proposals/{offer['proposal_id']}", {'approve': True}, status=409)
    assert a.call('POST', f"/proposals/{offer['proposal_id']}", {'approve': True})['status'] == 'saved'
    assert a.titles() == [] and b.titles() == ['B수업']
    a.call('GET', f'/todos/{tid}', status=404)
    assert [c['todo']['title'] for c in b.call('GET', f'/today?day={DAY}')['cards']] == ['B수업']
    assert a.call('GET', f'/today?day={DAY}')['cards'] == []
    assert a.call('GET', f'/calendar?start={DAY}&end={DAY}')['sessions'] == []


def edits(client):
    a = Phone(client)
    a.add('책 읽기', '13:00')
    todo = a.call('GET', '/todos')[0]
    path = f"/todos/{todo['id']}"
    saved = a.call('PATCH', path, {'title': '독서', 'items': [{'title': '1장'}, {'title': '2장'}],
                                   'version': todo['version']})
    assert saved['status'] == 'saved' and saved['can_undo'], saved
    a.call('PATCH', path, {'title': '늦은 수정', 'version': todo['version']}, status=409)
    a.call('POST', path + '/tick', {'index': 0, 'title': '1장', 'done': True})
    now = a.call('GET', path)
    assert now['title'] == '독서' and now['progress'] == '진행 중' and now['items'][0]['progress'] == '완료', now
    a.call('POST', '/undo')
    assert a.call('GET', path)['items'][0]['progress'] == '미진행'
    sid = now['sessions'][0]['id']
    a.call('PATCH', f'{path}/sessions/{sid}', {'start_time': '14:00'})
    assert a.call('GET', path)['sessions'][0]['interval'] == '14:00~15:00'
    a.call('POST', path + '/sessions', {'date': DAY, 'start_time': '18:00', 'minutes': 30})
    assert len(a.call('GET', path)['sessions']) == 2
    a.call('POST', '/todos', {'title': '지난 날', 'date': '2020-01-01', 'start_time': '10:00', 'minutes': 60}, status=400)
    a.call('POST', '/todos', {'title': '시간 없음', 'date': DAY}, status=400)
    assert a.call('POST', '/todos', {'title': '언젠가'})['status'] == 'saved'
    assert a.titles() == ['독서', '언젠가']
    quest = a.call('GET', '/quest')
    assert [t['title'] for t in quest['todos']] == a.titles() and quest['left'] == 2, quest
    assert [u['todo_id'] for u in quest['urgent']] == [todo['id']] and quest['urgent'][0]['tag'] == 'D-2', quest
    day = a.call('GET', f'/calendar/{DAY}')
    assert [c['todo']['title'] for c in day['cards']] == ['독서'] and len(day['cards'][0]['sessions']) == 2, day
    a.call('POST', '/chat', {'text': ' '}, status=400)
    a.call('PATCH', path, {'storage': 'x'}, status=422)


def overlap_choices(client):
    """Nothing is saved and nothing moves until a choice is picked; every choice can be undone."""
    a = Phone(client)
    a.call('POST', '/todos', {'title': '공부', 'date': DAY, 'start_time': '13:00', 'minutes': 180})
    todo = a.call('GET', '/todos')[0]
    old = a.call('GET', f"/todos/{todo['id']}")['sessions'][0]
    new = {'title': '전화', 'date': DAY, 'start_time': '14:00', 'minutes': 30}
    times = lambda: sorted((c['todo']['title'], s['interval']) for c in a.call('GET', f'/calendar/{DAY}')['cards'] for s in c['sessions'])  # noqa: E731
    before = times()
    asked = a.call('POST', '/todos', new)
    choice = asked['overlap']
    assert asked['status'] == 'overlap' and choice['can_split'] and choice['with']['id'] == old['id'], asked
    assert choice['new_times'] and choice['old_times'] and times() == before, asked
    a.call('POST', '/todos', new | {'overlap': 'keep', 'overlap_with': old['id'] + 99}, status=409)
    for pick, want in (({'overlap': 'keep'}, [('공부', '13:00~16:00'), ('전화', '14:00~14:30')]),
                       ({'overlap': 'split'}, [('공부', '13:00~14:00'), ('공부', '14:30~16:00'), ('전화', '14:00~14:30')]),
                       ({'overlap': 'move', 'move_to': '18:00'}, [('공부', '18:00~21:00'), ('전화', '14:00~14:30')])):
        saved = a.call('POST', '/todos', new | pick | {'overlap_with': old['id']})
        assert saved['status'] == 'saved' and saved['can_undo'] and times() == want, (saved, times())
        if pick['overlap'] == 'keep':
            pairs = a.call('GET', f'/today?day={DAY}')['overlaps']
            assert len(pairs) == 1 and old['id'] in pairs[0], pairs
            assert a.call('GET', f'/calendar/{DAY}')['overlaps'] == pairs
            free = a.call('GET', f"/todos/{todo['id']}/sessions/{old['id']}/free")['times']
            assert len(free) == 3 and '13:00' not in [f['time'] for f in free], free
        a.call('POST', '/undo')
        assert times() == before, times()


def correction_form(client):
    a = Phone(client)
    a.add('기존', '15:00')
    asked = a.say(f'{SAY} 오후 3시에 상담 1시간 일정 추가해줘')
    labels = [x['label'] for x in asked['buttons']]
    assert '겹쳐도 그대로 저장' in labels and '취소' in labels, asked
    asked = a.say('겹쳐도 그대로 저장', turn_id=asked['turn_id'])
    assert asked['waiting_for_approval'] and '정정' in [x['label'] for x in asked['buttons']], asked
    asked = a.say('정정', turn_id=asked['turn_id'])
    asked = a.say('제목', turn_id=asked['turn_id'])
    assert asked['form'] and asked['form']['field'] == 'title' and asked['form']['value'] == '상담', asked
    asked = a.say('교수님 상담', turn_id=asked['turn_id'], form_value=True)
    asked = a.say('겹쳐도 그대로 저장', turn_id=asked['turn_id'])  # a corrected draft is checked for overlaps again
    assert asked['waiting_for_approval'] and '교수님 상담' in asked['message'], asked
    assert a.titles() == ['기존']
    assert a.say('응', turn_id=asked['turn_id'])['status'] == 'committed'
    assert a.titles() == ['기존', '교수님 상담']


def speech_needs_a_device(client):
    a, heard = Phone(client), main.speech.transcribe
    try:
        main.speech.transcribe = lambda audio: '내일 공부' if audio == b'voice' else ''
        send = lambda data, **headers: client.post('/speech', content=data, headers=headers)  # noqa: E731
        assert send(b'voice').status_code == 401
        mine = {'Authorization': f'Bearer {a.token}'}
        assert send(b'voice', **mine).json() == {'text': '내일 공부'}
        assert send(b'noise', **mine).status_code == 400
        assert send(b'x' * (main.MAX_AUDIO + 1), **mine).status_code == 413
        assert a.call('GET', '/chat')['log'] == []  # only text to check; nothing was said to the AI
    finally:
        main.speech.transcribe = heard


def places_stay_apart(client):
    a, b = pair(client)
    a.call('POST', '/places', {'name': '집'}), a.call('POST', '/places', {'name': '학교'})
    b.call('POST', '/places', {'name': '집'}), b.call('POST', '/places', {'name': '회사'})
    a.call('PUT', '/travel', {'a': '집', 'b': '학교', 'minutes': 30})
    assert b.call('GET', '/places')['travel'] == []
    b.call('PUT', '/travel', {'a': '집', 'b': '학교', 'minutes': 5}, status=400)
    a.call('POST', '/places/rename', {'name': '집', 'new_name': '기숙사'})
    a.call('POST', '/places/move', {'name': '기숙사', 'x': 0.2, 'y': 0.3})
    names = [{p['name'] for p in phone.call('GET', '/places')['places']} for phone in (a, b)]
    assert names == [{'어디서나', '기숙사', '학교'}, {'어디서나', '집', '회사'}], names
    assert a.call('GET', '/places')['travel'][0]['minutes'] == 30
    b.call('POST', '/places/remove', {'name': '집'})
    assert '기숙사' in str(a.call('GET', '/places'))


def many_at_once(client):
    phones = [Phone(client) for _ in range(6)]
    start = threading.Barrier(len(phones))

    def work(number):
        phone, seen = phones[number], []
        start.wait()
        for n in range(8):
            phone.add(f'기기{number}-{n}', f'{8 + n:02d}:00')
            phone.call('POST', '/places', {'name': f'장소{number}-{n}'})
            seen.append(str(phone.call('GET', '/todos')) + str(phone.call('GET', f'/today?day={DAY}'))
                        + str(phone.call('GET', '/places')))
        phone.call('POST', '/undo')
        return seen

    with ThreadPoolExecutor(len(phones)) as pool:
        results = list(pool.map(work, range(len(phones))))
    for number, seen in enumerate(results):
        for other in range(len(phones)):
            if other != number:
                assert not any(f'기기{other}-' in text or f'장소{other}-' in text for text in seen), (number, other)
        assert phones[number].titles() == [f'기기{number}-{n}' for n in range(7)]


def ai_turns_overlap(client):
    """Two devices are in the middle of an AI answer at once; each prompt holds only that device's to-dos."""
    phones, prompts = pair(client), []
    for name, phone in zip('AB', phones):
        phone.add(f'{name}비밀', '10:00')
    both = threading.Barrier(2, timeout=10)

    def answer(messages, *_args):
        both.wait()  # not queued here on purpose: both turns are really inside the model call
        time.sleep(.05)
        prompts.append(str(messages))
        assert db.execute('SELECT COUNT(*) FROM todo').fetchone()[0] == 1
        return {'kind': 'other', 'targets': []}

    understand.ask_model = answer
    controller.ollama_chat_v26 = controller._REAL_CLIENT = lambda _messages: {'content': '네, 알겠어요.'}
    try:
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda phone: phone.say('요즘 너무 바빠서 큰일이야 어떡하지'), phones))
    finally:
        offline()
    assert len(prompts) == 2, len(prompts)
    assert sorted(('A비밀' in p, 'B비밀' in p) for p in prompts) == [(False, True), (True, False)]


def busy(client):
    a, b = pair(client)
    taken = [runtime.chat_turn() for _ in range(runtime.MAX_TURNS)]
    for turn in taken:
        turn.__enter__()
    try:
        r = client.post('/chat', json={'text': '안녕'}, headers={'Authorization': f'Bearer {a.token}'})
        assert r.status_code == 503 and r.headers['Retry-After'], r.text
        assert a.call('GET', '/todos') == [], 'the screens still work'
    finally:
        for turn in taken:
            turn.__exit__(None, None, None)
    device, held, free = devices.get(a.token), threading.Event(), threading.Event()

    def hold():
        with device.active():
            held.set()
            free.wait(10)
    worker = threading.Thread(target=hold)
    worker.start()
    held.wait(5)
    a.call('POST', '/chat', {'text': '안녕'}, status=409)
    assert b.titles() == [], "A's lock does not hold B"
    free.set()
    worker.join()

    count, most, guard = 0, 0, threading.Lock()

    def slow():
        nonlocal count, most
        with guard:
            count += 1
            most = max(most, count)
        time.sleep(.02)
        with guard:
            count -= 1
    queued = runtime._one_at_a_time(slow)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _n: queued(), range(8)))
    assert most == 1, most


def restart_keeps_data(client):
    a = Phone(client)
    a.add('남는 일정', '11:00')
    devices.close_all()
    assert a.titles() == ['남는 일정']
    a.call('POST', '/undo', status=400)  # chat memory and undo are gone after a restart, the data is not


def no_device_no_db(_client):
    for use in (lambda: db.execute('SELECT 1'), lambda: db.__enter__(), lambda: DB_LOCK.__enter__(),
                lambda: DB_LOCK.acquire()):
        try:
            use()
        except device_scope.NoDeviceError:
            continue
        raise AssertionError('the DB was reachable without a device')
    device, seen = devices.get(access.redeem(access.invite(), 'x')), []

    def bare():
        try:
            db.execute('SELECT 1')
        except device_scope.NoDeviceError:
            seen.append('refused')
    with device.active():
        worker = threading.Thread(target=bare)  # a thread the agent might start
        worker.start()
        worker.join()
    assert seen == ['refused']


def nothing_written_down(client):
    a, out = Phone(client), io.StringIO()
    real, sys.stdout = sys.stdout, runtime.QuietStdout(out)
    try:
        a.say('비밀문장 하나 추가해줘')
        print('server line')
    finally:
        sys.stdout = real
    assert out.getvalue() == 'server line\n', out.getvalue()
    assert not list(devices.ROOT.rglob('*.jsonl')), 'the chat log is off by default'
    os.environ['TODO_AGENT_DEBUG'] = '1'
    try:
        a.say('비밀문장 둘 추가해줘')
    finally:
        del os.environ['TODO_AGENT_DEBUG']
    logs = list(devices.ROOT.rglob('*.jsonl'))
    assert len(logs) == 1 and '비밀문장' not in logs[0].read_text(encoding='utf-8'), logs


def diary_pages(client):
    mine, other = pair(client)
    mine.call('POST', '/todos', {'title': '독서', 'date': DAY, 'start_time': '20:00', 'minutes': 60})
    before = mine.call('GET', f'/calendar/{DAY}')
    page = mine.call('GET', f'/diary/{DAY}')
    assert page['version'] == 0 and page['page'] is None and [s['title'] for s in page['schedule']] == ['독서'], page
    assert len(mine.call('GET', '/diary/catalog')['stickers']) >= 12
    star = {'kind': 'sticker', 'id': 'a1', 'name': 'star', 'x': .5, 'y': .5, 'w': .2, 'r': -30.0}
    text = {'kind': 'text', 'id': 'a2', 'text': '<b>좋은 날</b>\n둘째 줄', 'color': '#33353d', 'x': .2, 'y': .8, 'size': .05, 'r': 0.0}
    event = {'kind': 'event', 'id': page['schedule'][0]['id'], 'x': .3, 'y': .2, 'w': .46, 'r': 10.0, 'look': 'tape', 'color': '', 'hidden': False}

    def put(version, items=(star, text, event), status=200, phone=mine, **more):
        return phone.call('PUT', f'/diary/{DAY}', {'version': version, 'page': {
            'background': 'grid', 'items': list(items)} | more}, status)
    assert put(0)['version'] == 1
    assert mine.call('GET', f'/diary/{DAY}')['page'] == {'background': 'grid', 'items': [star, text, event]}
    assert put(0)['version'] == 1  # the same page again: the first answer was lost
    put(0, [star], 409)
    assert put(1, [text, star])['version'] == 2  # order is what lies on top
    put(1, [star], 409)
    assert len(mine.call('GET', f'/diary/{DAY}')['page']['items']) == 2
    # never another device's page, and the schedule is as it was
    assert other.call('GET', f'/diary/{DAY}')['page'] is None and other.call('GET', f'/diary?start={DAY}&end={DAY}') == {'days': []}
    assert put(0, [star], phone=other)['version'] == 1 and len(mine.call('GET', f'/diary/{DAY}')['page']['items']) == 2
    assert mine.call('GET', f'/calendar/{DAY}') == before
    assert mine.call('GET', f'/diary?start={DAY}&end={DAY}') == {'days': [{'day': DAY, 'sticker': 'star'}]}
    # what may not be saved
    for bad in (star | {'x': 1.2}, star | {'w': 9}, star | {'r': 300}, star | {'name': '../x'}, star | {'onclick': 'x'},
                text | {'text': 'x' * 301}, text | {'color': 'red'}, text | {'size': 0}, star | {'kind': 'html'},
                event | {'id': 'x1'}, event | {'look': 'x'}, event | {'color': 'red'}, event | {'title': '다른 제목'}):
        put(2, [bad], 422)
    put(2, [star | {'id': f'n{i}'} for i in range(141)], 422)
    put(2, [star, star], 400)
    put(2, [star | {'name': 'nothing'}], 400)
    put(2, background='nothing', status=400)
    mine.call('PUT', '/diary/2026-13-45', {'version': 0, 'page': {'background': 'grid', 'items': []}}, 400)
    assert client.get(f'/diary/{DAY}').status_code == 401
    put(2, [])
    assert mine.call('GET', f'/diary?start={DAY}&end={DAY}') == {'days': []}
    # drawings
    line = {'c': '#e2574c', 't': 20, 'm': False, 'p': [0, 0, 1000, 500, 2000, 2667]}
    drawing = {'kind': 'drawing', 'id': 'd1', 'x': .5, 'y': .5, 'w': 1.0, 'a': 1.33333, 'r': 0.0, 'strokes': [line, line | {'m': True, 'p': [5, 5]}]}
    for bad in ({'c': 'red'}, {'t': 0}, {'t': 9999}, {'p': []}, {'p': [1.5, 2]}, {'p': [0, 99999]}, {'p': [1, 2] * 601}, {'x': 1}):
        put(3, [drawing | {'strokes': [line | bad]}], 422)
    for bad in ({'strokes': []}, {'strokes': [line] * 401}, {'a': 0}, {'w': 9}):
        put(3, [drawing | bad], 422)
    put(3, [drawing | {'strokes': [line | {'p': [1, 2, 3]}]}], 400)
    put(3, [drawing | {'strokes': [line | {'p': [1, 2] * 600}] * 34}], 400)  # each line may be this long, not all together
    assert put(3, [star, drawing])['version'] == 4
    assert mine.call('GET', f'/diary/{DAY}')['page']['items'] == [star, drawing]
    assert mine.call('GET', f'/calendar/{DAY}') == before and put(4, [])['version'] == 5
    # a page of the first evening, with the old schedule box, still opens
    db_ = _connect(devices._folder(mine.token) / 'todo.db')
    with db_:
        db_.execute("UPDATE diary_pages SET content=?", (json.dumps({'schedule': {'x': 0, 'y': 0, 'w': .5, 'look': 'dark'}, 'items': [star]}),))
    db_.close()
    assert mine.call('GET', f'/diary/{DAY}')['page'] == {'background': 'grid', 'items': [star]}
    assert put(5)['version'] == 6
    db_ = _connect(devices._folder(mine.token) / 'todo.db')
    assert '"look": "dark"' in db_.execute('SELECT content FROM diary_pages').fetchone()[0]
    db_.close()


def activity_is_logged(client):
    phone = Phone(client)
    phone.call('POST', '/todos', {'title': '운동'})
    todo, = phone.call('GET', '/todos')
    db_ = _connect(devices._folder(phone.token) / 'todo.db')
    kinds = lambda: [row[0] for row in db_.execute('SELECT kind FROM activity_log ORDER BY kind')]
    phone.call('PATCH', f"/todos/{todo['id']}", {'progress': '완료'})
    assert kinds() == ['done']
    phone.call('POST', '/undo')
    assert kinds() == []
    phone.call('PATCH', f"/todos/{todo['id']}", {'progress': '완료'})
    page = {'background': 'night', 'items': []}
    phone.call('PUT', f'/diary/{DAY}', {'version': 0, 'page': page})
    assert kinds() == ['diary', 'done']
    db_.close()


def old_device_gets_the_diary(client):
    """A device from before the diary: copied first, tables added, nothing else changed."""
    phone = Phone(client)
    phone.call('POST', '/todos', {'title': '예전 일정', 'date': DAY, 'start_time': '10:00', 'minutes': 60})
    folder = devices._folder(phone.token)
    devices.close_all()
    old = _connect(folder / 'todo.db')
    old.executescript('DROP TRIGGER log_todo_done; DROP TRIGGER log_todo_reopened; DROP TABLE diary_pages; DROP TABLE activity_log;')
    dump = list(old.iterdump())
    old.close()
    assert phone.call('GET', f'/diary/{DAY}')['schedule'][0]['title'] == '예전 일정'
    for name, same in (('before-diary.db', True), ('todo.db', False)):
        now = _connect(folder / name)
        lines = list(now.iterdump())
        now.close()
        assert (lines == dump) if same else set(dump) <= set(lines), name
    assert not (folder / 'before-diary.part').exists()


def redeem(client, code, status=201, address=''):
    r = client.post('/redeem', json={'code': code, 'name': '시험', 'address': address})
    assert r.status_code == status, (r.status_code, r.text)
    return r.json().get('token')


def nobody_without_an_invite(client):
    """Every address of the API, taken from the app itself, so a new one cannot be forgotten."""
    checked = 0
    for path, methods in main.app.openapi()['paths'].items():
        for method in methods:
            if (path, method) in {('/health', 'get'), ('/redeem', 'post'), ('/kakao/ready', 'get'), ('/kakao/finish', 'post')}:
                continue
            for token in (None, 'a' * 43):
                r = client.request(method, path.replace('{day}', DAY).replace('{todo_id}', '1').replace('{session_id}', '1')
                                   .replace('{connection_id}', '1').replace('{proposal_id}', 'x'),
                                   json={} if method != 'get' else None, headers={'Authorization': f'Bearer {token}'} if token else {})
                assert r.status_code == 401, (method, path, r.status_code)
                checked += 1
    assert checked > 50 and client.post('/devices').status_code == 404


def invites(client):
    mine = Phone(client)
    code = mine.call('POST', '/invites', status=201)['code']
    second = Phone(client, redeem(client, code))
    redeem(client, code, 403)  # used
    old = mine.call('POST', '/invites', status=201)['code']
    new = mine.call('POST', '/invites', status=201)['code']
    redeem(client, old, 403)  # only the newest link works
    real, access.time.time = access.time.time, lambda: real() + access.PHONE_SECONDS + 1
    try:
        redeem(client, new, 403)  # too late
    finally:
        access.time.time = real
    tester = access.invite(note='시험')
    number = [one['id'] for one in access.open_invites() if one['note'] == '시험'][0]
    assert access.revoke(number) and not access.revoke(number)
    redeem(client, tester, 403)  # taken back
    for guess in ('', 'x', 'a' * 32, '../' * 10, '한' * 32, code[:-1]):
        redeem(client, guess, 403, address='guess')
    assert client.post('/redeem', json={'code': ['x']}).status_code == 422
    stored = (devices.ROOT / 'access.db').read_bytes()
    assert not any(secret.encode() in stored for secret in (code, old, new, tester, mine.token, second.token))
    # one code, many at once: one gets in
    code = access.invite()
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda _: client.post('/redeem', json={'code': code, 'address': 'many'}).status_code, range(8)))
    assert sorted(got) == [201] + [403] * 7, got


def guessing_is_stopped(client):
    for _ in range(10):
        redeem(client, 'b' * 32, 403, address='1.2.3.4')
    code = access.invite()
    redeem(client, code, 429, address='1.2.3.4')
    redeem(client, code, 201, address='1.2.3.5')  # others are not held up


def too_many_requests(client):
    phone, other = Phone(client), Phone(client)
    folder = devices._folder(phone.token).name
    for limit, call in ((access._talk[0], ('POST', '/chat', {'text': '안녕'})), (access.requests, ('GET', '/todos'))):
        for _ in range(limit.most):
            try:
                limit.count(folder)
            except access.TooOften:
                break
        phone.call(*call, status=429)
        other.call(*call)


def two_browsers_one_schedule(client):
    laptop, tester = pair(client)
    phone = Phone(client, redeem(client, laptop.call('POST', '/invites', status=201)['code']))
    laptop.add('노트북에서', '10:00')
    phone.add('폰에서', '12:00')
    assert laptop.titles() == phone.titles() == ['노트북에서', '폰에서'] and tester.titles() == []
    assert devices.get(laptop.token) is devices.get(phone.token), 'one lock for both'
    page = lambda sticker: {'background': 'grid', 'items': [{'kind': 'sticker', 'id': 'a1', 'name': sticker, 'x': .5, 'y': .5, 'w': .2, 'r': 0.0}]}
    laptop.call('PUT', f'/diary/{DAY}', {'version': 0, 'page': page('star')})
    phone.call('PUT', f'/diary/{DAY}', {'version': 0, 'page': page('heart')}, 409)  # never overwritten unseen
    phone.call('PUT', f'/diary/{DAY}', {'version': 1, 'page': page('heart')})
    assert laptop.call('GET', f'/diary/{DAY}')['page'] == page('heart')
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: (phone if n % 2 else laptop).add(f'동시에 {n}', f'{14 + n // 2}:{30 * (n % 2):02}', minutes=30), range(8)))
    assert len(laptop.titles()) == 10
    # the list, and taking the phone off
    listed = laptop.call('GET', '/connections')['connections']
    assert [one['mine'] for one in listed] == [True, False] and listed[1]['name'] == '시험' and set(listed[0]) == {'id', 'name', 'mine', 'created', 'seen'}
    laptop.call('DELETE', f"/connections/{listed[0]['id']}", status=400)
    tester.call('DELETE', f"/connections/{listed[1]['id']}", status=404)  # not a stranger's
    laptop.call('DELETE', f"/connections/{listed[1]['id']}")
    phone.call('GET', '/todos', status=401)
    assert len(laptop.titles()) == 10 and len(laptop.call('GET', '/connections')['connections']) == 1


def old_browsers_stay(client):
    """From before invites: a folder named after its token's hash, and no access.db yet."""
    devices.close_all()
    real, devices.ROOT = devices.ROOT, devices.ROOT / 'old' / 'devices'
    try:
        name = devices.create()
        token = 'o' * 43
        devices.close_all()
        (devices.ROOT / name).rename(devices.ROOT / devices.digest(token))
        old = Phone(client, token)
        old.add('예전 일정', '10:00')
        assert old.titles() == ['예전 일정'] and len(old.call('GET', '/connections')['connections']) == 1
        Phone(client, 'p' * 43).call('GET', '/todos', status=401)
        # once taken off it does not come back, also not after a restart
        other = Phone(client, redeem(client, old.call('POST', '/invites', status=201)['code']))
        other.call('DELETE', f"/connections/{old.call('GET', '/connections')['connections'][0]['id']}")
        devices.close_all()
        old.call('GET', '/todos', status=401)
        assert other.titles() == ['예전 일정']
    finally:
        devices.close_all()
        devices.ROOT = real


def backup_and_restore(client):
    phone = Phone(client)
    phone.add('지키고 싶은 일정', '10:00')
    target = devices.ROOT.parent / 'devices-backups'
    (target / '2020-01-01_000000').mkdir(parents=True)
    (target / '내 사진').mkdir()
    done = backup.run(target)
    assert backup.names(target) == [done.name] and (target / '내 사진').is_dir(), 'only old backups go'
    assert (done / 'access.db').is_file()
    folder = devices._folder(phone.token)
    copied = _connect(done / folder.name / 'todo.db')
    assert copied.execute('SELECT title FROM todo').fetchall() == [('지키고 싶은 일정',)]
    copied.close()
    todo, = phone.call('GET', '/todos')
    phone.call('PATCH', f"/todos/{todo['id']}", {'title': '잘못 바꾼 제목'})
    assert phone.titles() == ['잘못 바꾼 제목']
    devices.close_all()
    aside = backup.restore(done.name, target)
    assert phone.titles() == ['지키고 싶은 일정'] and (aside / folder.name / 'todo.db').is_file()
    try:
        backup.restore('../devices', target)
        raise AssertionError('a path was taken for a name')
    except LookupError:
        pass


def device_limit(client):
    old, devices.MAX_DEVICES = devices.MAX_DEVICES, len(devices.folders())
    try:
        code = access.invite()
        assert client.post('/redeem', json={'code': code}).status_code == 403
        devices.MAX_DEVICES += 1  # a full house does not use the invite up
        assert client.post('/redeem', json={'code': code}).status_code == 201
    finally:
        devices.MAX_DEVICES = old


class FakeKakao:
    """Kakao as this server sees it, with made-up keys. to_kakao() is what a browser does there."""
    def __enter__(self):
        self.server = fake_kakao.serve()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.old = kakao.KEYS, kakao.AUTH, kakao.API
        kakao.KEYS = devices.ROOT.parent / 'kakao.json'
        kakao.AUTH = kakao.API = f'http://127.0.0.1:{self.server.server_port}'
        os.environ['BETA_PUBLIC_HOST'] = 'beta.example.test:10000'
        set_kakao.save(on=True, rest_api_key=fake_kakao.KEY, client_secret=fake_kakao.SECRET)
        fake_kakao.STATE.update(n=1001, mode='ok')
        kakao._starts._times.clear()
        return self

    def __exit__(self, *_exc):
        kakao.KEYS.unlink(missing_ok=True)
        kakao.KEYS, kakao.AUTH, kakao.API = self.old
        del os.environ['BETA_PUBLIC_HOST']
        self.server.shutdown()
        self.server.server_close()


def kakao_call(client, path, body, phone=None, status=200):
    r = client.post('/kakao' + path, json=body, headers={'Authorization': f'Bearer {phone.token}'} if phone else {})
    assert r.status_code == status, (path, r.status_code, r.text)
    return r.json()


def to_kakao(client, number, phone=None, find=None):
    """Start, log in at Kakao as this number, and what Kakao sends back."""
    fake_kakao.STATE['n'] = number
    begun = kakao_call(client, '/start', {'find': phone is None if find is None else find}, phone)
    connection = http.client.HTTPConnection('127.0.0.1', int(kakao.AUTH.rsplit(':', 1)[1]))
    connection.request('GET', begun['url'].removeprefix(kakao.AUTH))
    place = connection.getresponse().getheader('Location')
    connection.close()
    assert place.startswith('https://beta.example.test:10000/api/kakao/callback?'), place
    return {k: v[0] for k, v in parse_qs(urlsplit(place).query).items() if k != 'error_description'} | {'nonce': begun['nonce']}


def kakao_trip(client, number, phone=None, find=None):
    return kakao_call(client, '/finish', to_kakao(client, number, phone, find), phone)


def kakao_off_changes_nothing(client):
    phone = Phone(client)
    assert client.get('/kakao/ready').json() == {'on': False} and phone.call('GET', '/kakao') == {'on': False, 'since': None}
    kakao_call(client, '/start', {}, phone, status=404)
    kakao_call(client, '/start', {'find': True}, status=404)


def kakao_finds_ones_own(client):
    with FakeKakao():
        mine, other = pair(client)
        mine.add('카카오로 찾을 일정', '10:00')
        users = len(devices.folders())
        assert kakao_trip(client, 1001) == {'result': 'unknown', 'token': None}, 'nobody gets in with an account alone'
        assert len(devices.folders()) == users
        assert kakao_trip(client, 1001, mine) == {'result': 'linked', 'token': None} and mine.call('GET', '/kakao')['since']
        assert kakao_trip(client, 1001, mine)['result'] == 'linked', 'once more is fine'
        assert kakao_trip(client, 1002, mine)['result'] == 'other', 'a second account is not taken without a word'
        found = kakao_trip(client, 1001)
        assert found['result'] == 'found' and Phone(client, found['token']).titles() == ['카카오로 찾을 일정']
        assert other.call('GET', '/kakao')['since'] is None and other.titles() == []
        assert kakao_trip(client, 1002)['result'] == 'unknown'
        # taken off: the data stays, the account finds nothing, and may be connected to someone else
        mine.call('DELETE', '/kakao')
        assert mine.titles() == ['카카오로 찾을 일정'] and mine.call('GET', '/kakao')['since'] is None
        assert kakao_trip(client, 1001)['result'] == 'unknown' and kakao_trip(client, 1001, other)['result'] == 'linked'
        # nothing of Kakao's is kept: no number, code or token, in any file
        kept = b''.join(p.read_bytes() for p in devices.ROOT.parent.rglob('*') if p.is_file() and p != kakao.KEYS)
        assert not any(t.encode() in kept for t in fake_kakao.STATE['tokens']) and fake_kakao.SECRET.encode() not in kept
        with closing(access._open()) as db:
            who, = db.execute('SELECT who FROM kakao').fetchone()
        assert len(who) == 64 and who not in {hashlib.sha256(s.encode()).hexdigest() for s in ('1001', fake_kakao.KEY + ':1001')}
        assert all(names == ['client_id', 'redirect_uri', 'response_type', 'state'] for path, names in fake_kakao.STATE['seen'] if path == '/oauth/authorize'), 'asks for nothing about the person'


def kakao_two_schedules(client):
    """The account has a schedule and this browser has another: nothing is joined or replaced without a yes."""
    with FakeKakao():
        first, second = pair(client)
        first.add('전에 쓰던 일정', '10:00')
        second.add('새로 만든 일정', '11:00')
        kakao_trip(client, 2001, first)
        for find in (False, True):
            back = to_kakao(client, 2001, second, find)
            assert kakao_call(client, '/finish', back, second) == {'result': 'choose', 'token': None}
            assert second.titles() == ['새로 만든 일정'] and first.titles() == ['전에 쓰던 일정']
        kakao_call(client, '/change', {'nonce': 'x' * 43}, second, status=409)
        kakao_call(client, '/change', {'nonce': back['nonce']}, first, status=409)   # another browser, and the choice is gone
        kakao_call(client, '/change', {'nonce': back['nonce']}, second, status=409)
        back = to_kakao(client, 2001, second)
        kakao_call(client, '/finish', back, second)
        folder = devices._folder(second.token).name
        moved = Phone(client, kakao_call(client, '/change', {'nonce': back['nonce']}, second)['token'])
        assert moved.titles() == ['전에 쓰던 일정']
        second.call('GET', '/todos', status=401)
        again = Phone(client, redeem(client, access.invite(folder)))
        assert again.titles() == ['새로 만든 일정'], 'the one that was left is still there for the owner to give back'
        assert folder in [user['folder'] for user in access.users()]
        # unlinked between the question and the yes
        back = to_kakao(client, 2001, again)
        kakao_call(client, '/finish', back, again)
        first.call('DELETE', '/kakao')
        kakao_call(client, '/change', {'nonce': back['nonce']}, again, status=409)
        assert again.titles() == ['새로 만든 일정']


def kakao_trips_cannot_be_forged(client):
    with FakeKakao():
        mine, other = pair(client)
        finish = lambda back, phone=None: kakao_call(client, '/finish', back, phone)['result']  # noqa: E731
        back = to_kakao(client, 3001, mine)
        assert finish(back, mine) == 'linked' and finish(back, mine) == 'expired', 'once only'
        assert finish(to_kakao(client, 3001) | {'state': 's' * 43}) == 'expired'
        assert finish(to_kakao(client, 3001) | {'nonce': 'n' * 43}) == 'expired', 'an answer brought by another browser'
        assert finish({}) == 'expired'
        assert finish(to_kakao(client, 3002, mine), other) == 'expired' and finish(to_kakao(client, 3002, mine)) == 'expired'
        late = to_kakao(client, 3001)
        real, kakao.time.monotonic = kakao.time.monotonic, lambda: real() + kakao.SECONDS + 1
        try:
            assert finish(late) == 'expired'
        finally:
            kakao.time.monotonic = real
        assert finish(to_kakao(client, 3001) | {'code': 'made-up'}) == 'expired'
        kakao_call(client, '/start', {}, status=401)
        assert other.call('GET', '/kakao')['since'] is None


def kakao_fails_softly(client):
    lines = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(record.getMessage())
    kakao.log.addHandler(handler)
    try:
        with FakeKakao():
            mine = Phone(client)
            assert kakao_trip(client, 0, mine)['result'] == 'cancelled'
            for mode, word in (('down', 'down'), ('odd', 'down'), ('badkey', 'setup')):
                back = to_kakao(client, 4001, mine)
                fake_kakao.STATE['mode'] = mode
                assert kakao_call(client, '/finish', back, mine)['result'] == word, mode
            back, kakao.API, kept = to_kakao(client, 4001, mine), 'http://127.0.0.1:9', kakao.API
            fake_kakao.STATE['mode'] = 'ok'
            assert kakao_call(client, '/finish', back, mine)['result'] == 'down', 'nobody answers'
            kakao.API = kept
            assert mine.call('GET', '/kakao')['since'] is None
            assert lines == ['카카오 로그인 실패: 503', '카카오 로그인 실패: KOE010'], lines
            for _ in range(20):
                client.post('/kakao/start', json={'find': True, 'address': '203.0.113.9'})
            assert client.post('/kakao/start', json={'find': True, 'address': '203.0.113.9'}).status_code == 429
    finally:
        kakao.log.removeHandler(handler)


def kakao_keys_are_kept_apart(client):
    with FakeKakao():
        mine = Phone(client)
        kakao_trip(client, 5001, mine)
        if os.name == 'nt':
            allowed = subprocess.run(['icacls', str(kakao.KEYS)], capture_output=True, text=True, errors='replace').stdout
            assert allowed.count(':(') == 1 and '(F)' in allowed, 'only this account may open it'
        set_kakao.save(on=False)
        assert client.get('/kakao/ready').json() == {'on': False} and mine.call('GET', '/kakao')['since'], 'off keeps who was connected'
        set_kakao.save(on=True, client_secret=fake_kakao.SECRET)
        assert kakao_trip(client, 5001)['result'] == 'found', 'saving the keys again keeps everyone'
        done = backup.run(devices.ROOT.parent / 'devices-kakao-backups')
        assert not [p for p in done.rglob('*') if 'kakao' in p.name]


def old_access_db_learns_kakao(client):
    phone = Phone(client)
    phone.add('업데이트 전 일정', '10:00')
    with closing(_connect(devices.ROOT / 'access.db')) as db:
        db.execute('DROP TABLE kakao')
        db.execute('PRAGMA user_version=1')
        db.commit()
    assert phone.titles() == ['업데이트 전 일정'] and phone.call('GET', '/kakao')['since'] is None


def default_db_never_opened(_client):
    assert not DB_PATH.exists(), DB_PATH
    root = devices.ROOT.absolute().as_uri()  # also the backups of the tests, which lie beside it
    assert OPENED and all(path.startswith(root) for path in OPENED), [p for p in OPENED if not p.startswith(root)]


TESTS = [token_is_required, chat_and_undo_stay_apart, approvals_stay_apart, screens_stay_apart, edits, overlap_choices, correction_form,
         speech_needs_a_device,
         diary_pages, activity_is_logged, old_device_gets_the_diary, places_stay_apart, many_at_once, ai_turns_overlap, busy, restart_keeps_data, no_device_no_db,
         nothing_written_down, nobody_without_an_invite, invites, guessing_is_stopped, too_many_requests,
         two_browsers_one_schedule, old_browsers_stay, backup_and_restore,
         kakao_off_changes_nothing, kakao_finds_ones_own, kakao_two_schedules, kakao_trips_cannot_be_forged, kakao_fails_softly,
         kakao_keys_are_kept_apart, old_access_db_learns_kakao, device_limit, default_db_never_opened]

if __name__ == '__main__':
    import traceback
    failed = 0
    with TestClient(main.app, base_url='http://127.0.0.1') as site:
        offline()  # startup wrapped the model calls; tests never reach a model
        for test in TESTS:
            try:
                test(site)
                print('PASS', test.__name__)
            except Exception:
                failed += 1
                print('FAIL', test.__name__)
                traceback.print_exc()
    print(f'{len(TESTS) - failed}/{len(TESTS)} passed')
    sys.exit(bool(failed))
