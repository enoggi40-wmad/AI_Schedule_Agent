"""v26 regression tests, no Ollama, temp SQLite only."""
import os, tempfile, importlib.util, sys, io, contextlib, json
from pathlib import Path
from datetime import timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

fd, dbpath = tempfile.mkstemp(prefix='todo_agent_v26_',suffix='.db')
os.close(fd)
os.environ['TODO_AGENT_DB_PATH']=dbpath
os.environ['TODO_AGENT_DEBUG']='0'
spec=importlib.util.spec_from_file_location('v26_test_agent',str(Path(__file__).resolve().parents[1] / 'todo_agent_ai_quest_location_v26_1.py'))
a=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=a
spec.loader.exec_module(a)

checks=[]
def check(condition, label):
    if not condition: raise AssertionError(label)
    checks.append(label)

def fake_tool(name, args):
    return lambda messages: {'role':'assistant','content':'','tool_calls':[{'function':{'name':name,'arguments':args}}]}

def turn(text,ctx,client=None):
    with contextlib.redirect_stdout(io.StringIO()):
        return a.agent_turn_v26(text,ctx,client=client)

tomorrow=(a._now_date()+timedelta(days=1)).isoformat()
ctx=a.AgentContextV26()
r=turn('내일 운동할 거야',ctx,fake_tool('create_todo',{'title':'운동','domain':'Lifestyle','date':tomorrow,'time':'18:00','minutes':60}))
check(r['status']=='needs_information' and ctx.draft['fields'].get('date')==tomorrow and not ctx.draft['fields'].get('time'), 'model hallucinated time rejected')
check(a.db.execute('SELECT count(*) FROM todo').fetchone()[0]==0, 'no insert before info collection')
r=turn('오후 6시',ctx)
check(r['status']=='needs_information' and '얼마나' in r['question'],'ask for duration after time')
r=turn('한 시간',ctx)
check(r['status']=='awaiting_user_approval' and ctx.pending['args']['minutes']==60,'ask and stage correct minutes')
check(a.db.execute('SELECT count(*) FROM todo').fetchone()[0]==0,'no insert before approval')
r=turn('응',ctx)
check(r['status']=='committed' and r['verified'],'commit and verify')
row=a.db.execute('SELECT * FROM todo').fetchone()
ses=a.db.execute('SELECT * FROM work_sessions').fetchone()
check(row['title']=='운동' and row['minutes']==60 and ses['work_date']==tomorrow and ses['start_time']=='18:00','correct saved TODO and session')

# Todo only, with date and unknown time: preserves date as deadline, duration remains unknown
ctx2=a.AgentContextV26()
r=turn('내일 독서할 거야',ctx2,fake_tool('create_todo',{'title':'독서','date':tomorrow,'time':'14:00','minutes':45}))
check(r['status']=='needs_information','asks instead of guessing time')
r=turn('시간 없이 등록',ctx2)
check(r['status']=='awaiting_user_approval' and ctx2.pending['args']['deadline']==tomorrow and ctx2.pending['args']['minutes']==0,'todo only with no invented duration')
r=turn('취소',ctx2)
check(r['status']=='cancelled' and a.db.execute('SELECT count(*) FROM todo').fetchone()[0]==1,'cancel leaves DB untouched')

# Verify read-before-write and ambiguity
ctx3=a.AgentContextV26()
r=turn('운동 수정해줘',ctx3,fake_tool('update_todo',{'todo_id':row['id'],'changes':{'title':'운동2'}}))
check(r['status'] in ('answered','max_tool_rounds','error') and ctx3.pending is None,'unverified TODO id cannot be changed')

# Verified search and update
ctx4=a.AgentContextV26()
r=turn('운동 찾아줘',ctx4,fake_tool('search_todos',{'query':'운동'}))
check(ctx4.selected_todo_id==row['id'],'unique search selects correct TODO')
r=turn('이름을 유산소로 수정해줘',ctx4,fake_tool('update_todo',{'todo_id':row['id'],'changes':{'title':'유산소'}}))
check(r['status']=='awaiting_user_approval','verified TODO can stage update')
check(a.db.execute('SELECT title FROM todo WHERE id=?',(row['id'],)).fetchone()[0]=='운동','update awaits approval')
r=turn('응',ctx4)
check(r['status']=='committed' and a.db.execute('SELECT title FROM todo WHERE id=?',(row['id'],)).fetchone()[0]=='유산소','update verified after commit')

# Deletion range with exclusion revision
other=a.db.execute("INSERT INTO todo(title,domain,progress,minutes,canceled) VALUES('과제','Class Study','미진행',30,0)").lastrowid
a.db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(?,?,?,?)',(other,tomorrow,'20:00',30))
a.db.commit()
ctx5=a.AgentContextV26()
r=turn('내일 일정 삭제해줘',ctx5,fake_tool('delete_sessions_in_range',{'start_date':tomorrow,'end_date':tomorrow}))
check(r['status']=='awaiting_user_approval' and len(ctx5.pending['args']['session_ids'])==2,'delete preview covers two sessions')
r=turn('유산소는 남겨줘',ctx5)
check(r['status']=='awaiting_user_approval' and len(ctx5.pending['args']['session_ids'])==1,'exclude revision preserves date range')
r=turn('응',ctx5)
check(r['status']=='committed' and r['verified'],'range deletion verified')
remaining=a.db.execute('SELECT todo_id FROM work_sessions').fetchall()
check(len(remaining)==1 and remaining[0]['todo_id']==row['id'],'excluded session remains')

# DB snapshot tamper prevents stale approval
# 12-18: '그거' now means the schedule the user was last shown, read by the app itself (not an ID the model
# picked during its own tool rounds), so the user first sees tomorrow's list; neither turn needs the model.
model_calls=[]
def no_model(messages):
    model_calls.append(messages)
    return {'role':'assistant','content':'모르겠어요.'}
ctx6=a.AgentContextV26()
r=turn('내일 일정 보여줘',ctx6,no_model)
check(r['status']=='answered' and '유산소' in r['message'] and '18:00' in r['message'],'shows the one session tomorrow')
r=turn('그거 한 시간 늦춰줘',ctx6,no_model)
check(r['status']=='awaiting_user_approval' and ctx6.pending['args']['session_id']==ses['id']
      and (ctx6.pending['args']['date'],ctx6.pending['args']['time'])==(tomorrow,'19:00')
      and ctx6.pending['args']['minutes']==60 and not model_calls,'reschedule stages from verified session')
check(a.db.execute('SELECT start_time,minutes FROM work_sessions WHERE id=?',(ses['id'],)).fetchone()[:]==('18:00',60),
      'move awaits approval')
a.db.execute('UPDATE work_sessions SET minutes=70 WHERE id=?',(ses['id'],))
a.db.commit()
r=turn('응',ctx6)
check(r['status']=='error' and a.db.execute('SELECT start_time FROM work_sessions WHERE id=?',(ses['id'],)).fetchone()[0]=='18:00','stale approval rejected')

# Multi session ambiguity prevents wrong move
ctx7=a.AgentContextV26()
a.db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(?,?,?,?)',(row['id'],tomorrow,'22:00',30))
a.db.commit()
turn('내일 일정 조회',ctx7,fake_tool('get_sessions_by_range',{'start_date':tomorrow,'end_date':tomorrow}))
r=turn('그거 옮겨줘',ctx7,fake_tool('reschedule_session',{'session_id':ses['id'],'offset_minutes':30}))
check(ctx7.pending is None,'ambiguous multi-session move rejected')
ctx7b=a.AgentContextV26()
before=a.db.execute('SELECT id,work_date,start_time,minutes FROM work_sessions ORDER BY id').fetchall()
turn('내일 일정 보여줘',ctx7b,no_model)
r=turn('그거 30분 늦춰줘',ctx7b,no_model)
check(r['status']=='needs_information' and ctx7b.pending is None
      and a.db.execute('SELECT id,work_date,start_time,minutes FROM work_sessions ORDER BY id').fetchall()==before,
      'two shown sessions: asks which one instead of moving')

# Ambiguous time must ask AM/PM rather than silently assuming 06:00.
ctx8=a.AgentContextV26()
r=turn('내일 9시에 독서할 거야',ctx8,fake_tool('create_todo',{'title':'독서','date':tomorrow,'time':'09:00','minutes':60}))
check(r['status']=='needs_information' and '오전' in r['question'],'ambiguous 6시 asks AM/PM')
r=turn('오후',ctx8)
check(r['status']=='needs_information' and ctx8.draft['fields']['time']=='21:00','AM/PM answer preserved')
r=turn('한 시간',ctx8)
check(r['status']=='awaiting_user_approval' and ctx8.pending['args']['time']=='21:00','ambiguous time resolved accurately')
turn('취소',ctx8)

# Explicit range mismatch cannot delete a wider/different date range.
ctx9=a.AgentContextV26()
r=turn('11월 9일부터 15일까지 일정 삭제해줘',ctx9,fake_tool('delete_sessions_in_range',{'start_date':f'{a._now_date().year}-11-01','end_date':f'{a._now_date().year}-11-30'}))
check(ctx9.pending is None and r['status'] in ('error','answered','max_tool_rounds'),'explicit date range mismatch rejected')

# All tests run with temp db; do not modify real user DB
print('PASS',len(checks),'offline checks')
for x in checks: print('  ✓',x)
a.db.close()
os.unlink(dbpath)
