"""run.py CODE_DIR dev|hold OUT : 대화마다 새 사용자, 만든 일정."""
import os, re, sys, time, json, tempfile
from datetime import timedelta, date
from pathlib import Path
code, part, out = sys.argv[1:4]
os.environ['TODO_AGENT_NOW'] = '2026-12-25T10:00'; os.environ['TODO_AGENT_DEBUG'] = '0'
sys.path.insert(0, str(Path(__file__).parent)); sys.path.insert(0, code)
import cases
from api import devices, chat, runtime
devices.ROOT = Path(tempfile.mkdtemp(prefix='conv-'))
runtime.install()
import urllib.request
real = urllib.request.urlopen; calls = [0]
def counted(*a, **k): calls[0] += 1; return real(*a, **k)
urllib.request.urlopen = counted
try:
    import http.client
    rq = http.client.HTTPConnection.request
    def req(self, *a, **k):
        if a[1:2] == ('/api/chat',) and type(self) is http.client.HTTPConnection and sys._getframe(1).f_code.co_name == 'post': calls[0] += 1
        return rq(self, *a, **k)
    http.client.HTTPConnection.request = req
except Exception: pass
from database.connection import korea_now
from database import device_scope
T = korea_now().date()
class W:
    def __init__(s, d): s.d = d; s.old = None
    def day(s, n): return (T + timedelta(days=n)).isoformat()
    def md(s, n): x = T + timedelta(days=n); return f'{x.month}월 {x.day}일'
    def rows(s): return [tuple(r) for r in s.d.store.db.execute('SELECT t.title,s.work_date,s.start_time,s.minutes FROM work_sessions s JOIN todo t ON t.id=s.todo_id WHERE t.canceled=0 ORDER BY 2,3')]
    def todos(s): return [tuple(r) for r in s.d.store.db.execute("SELECT title,deadline,progress,canceled FROM todo ORDER BY id")]
    def same(s): return s.old == (s.rows(), s.todos())
    def done(s, t): return any(t in x[0] and x[2] == '완료' for x in s.todos())
    def due(s, t): return next((x[1] for x in s.todos() if t in x[0]), None)
SEED = [('영어 단어','Class Study','',[(0,'20:00',30)]),('팀플 회의','Class Study','',[(1,'14:00',60)]),('알바','Careers','',[(1,'18:00',240)]),('운동','Lifestyle','',[(2,'10:00',60)]),('치과','Lifestyle','',[(3,'15:00',30)]),('경제학 레포트','Class Study',4,[]),('방 청소','Lifestyle','',[])]
rec, good, total, false = [], 0, 0, 0; secs = []
for c, conv in enumerate(cases.DEV if part == 'dev' else getattr(cases, part.upper()), 1):
    d = devices._open[devices.create()]; w = W(d)
    with d.active():
        for t, dom, dl, ss in SEED:
            i = d.store.db.execute("INSERT INTO todo(title,domain,deadline,progress,minutes,subtasks,notes,detail,content) VALUES(?,?,?,'미진행',?,'[]','',0,'')", (t, dom, w.day(dl) if dl != '' else '', ss[0][2] if ss else 60)).lastrowid
            for n, clock, m in ss: d.store.db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(?,?,?,?)', (i, w.day(n), clock, m))
        d.store.db.commit()
        last = None
        for text, want in conv:
            w.old = (w.rows(), w.todos()); calls[0] = 0; t0 = time.time(); turn = None; say = text
            if text.startswith('btn:'):
                b = next((x for x in last['buttons'] if x['label'] == text[4:]), None) if last else None
                say, turn = (b['send'], last['turn_id']) if b else (text[4:], None)
            try: last = chat.turn(d, say, turn_id=turn)
            except Exception as e: last = {'status': 'CRASH', 'message': repr(e), 'buttons': [], 'waiting_for_approval': False}
            s = time.time() - t0; secs.append((s, calls[0]))
            try: ok = bool(want(last, w))
            except Exception as e: ok = False
            lie = bool(re.search(cases.SAVED, last['message'])) and w.same() and last['status'] != 'answered'
            total += 1; good += ok; false += lie; print(f'{s:.1f}s x{calls[0]}', flush=True)
            rec.append(dict(c=c, text=text, ok=ok, lie=lie, s=round(s, 1), calls=calls[0], status=last['status'], message=last['message'], buttons=[b['label'] for b in last['buttons']], changed=not w.same(), wait=last['waiting_for_approval'], jargon=bool(re.search(r'\bDB\b|TODO|회차|\bID\b', last['message']))))
if True: json.dump(rec, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
m = [x for x in secs if x[1]]
print(part, f'{good}/{total}', 'conversations all right', sum(all(r['ok'] for r in rec if r['c'] == k) for k in {r['c'] for r in rec}), '/', len({r['c'] for r in rec}), 'saved-claims without a change', false, 'jargon', sum(r['jargon'] for r in rec))
print('avg s', round(sum(x[0] for x in secs)/len(secs), 1), 'max', round(max(x[0] for x in secs), 1), 'with model', len(m), 'avg', round(sum(x[0] for x in m)/max(1, len(m)), 1), 'calls', sum(x[1] for x in secs))
devices.close_all()
