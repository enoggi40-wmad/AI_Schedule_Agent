"""베타 1단계(12-23): 두 기기의 일정·장소·대화·제안·되돌리기가 섞이지 않는다. 임시 폴더만 쓰고 AI는 부르지 않는다.

실행: .venv-api\\Scripts\\python.exe tests\\test_api_devices.py
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import io
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time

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

from api import devices, main, runtime  # noqa: E402
from agent import controller, understand  # noqa: E402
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


offline()


class Phone:
    def __init__(self, client, token=None):
        self.client = client
        self.token = token or client.post('/devices').json()['token']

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
    device, seen = devices.get(devices.create()), []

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


def device_limit(client):
    old, devices.MAX_DEVICES = devices.MAX_DEVICES, len(list(devices.ROOT.iterdir()))
    try:
        assert client.post('/devices').status_code == 403
    finally:
        devices.MAX_DEVICES = old


def default_db_never_opened(_client):
    assert not DB_PATH.exists(), DB_PATH
    root = devices.ROOT.absolute().as_uri()
    assert OPENED and all(path.startswith(root) for path in OPENED), [p for p in OPENED if not p.startswith(root)]


TESTS = [token_is_required, chat_and_undo_stay_apart, approvals_stay_apart, screens_stay_apart, edits, overlap_choices, correction_form,
         speech_needs_a_device,
         places_stay_apart, many_at_once, ai_turns_overlap, busy, restart_keeps_data, no_device_no_db,
         nothing_written_down, device_limit, default_db_never_opened]

if __name__ == '__main__':
    import traceback
    failed = 0
    with TestClient(main.app, base_url='http://127.0.0.1') as http:
        offline()  # startup wrapped the model calls; tests never reach a model
        for test in TESTS:
            try:
                test(http)
                print('PASS', test.__name__)
            except Exception:
                failed += 1
                print('FAIL', test.__name__)
                traceback.print_exc()
    print(f'{len(TESTS) - failed}/{len(TESTS)} passed')
    sys.exit(bool(failed))
