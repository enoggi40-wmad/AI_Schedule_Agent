"""v26.1 new behavior integration tests, no live Ollama; temporary SQLite."""
import os, tempfile, importlib.util, sys, contextlib, io, json
from datetime import timedelta, date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

fd,dbpath=tempfile.mkstemp(prefix='todo_agent_v261_',suffix='.db');os.close(fd)
os.environ['TODO_AGENT_DB_PATH']=dbpath
os.environ['TODO_AGENT_DEBUG']='0'
spec=importlib.util.spec_from_file_location('agent261',str(Path(__file__).resolve().parents[1] / 'todo_agent_ai_quest_location_v26_1.py'))
a=importlib.util.module_from_spec(spec);sys.modules[spec.name]=a;spec.loader.exec_module(a)
checks=[]
def check(cond,label):
    if not cond:raise AssertionError(label)
    checks.append(label)
def turn(text,ctx,client=None):
    with contextlib.redirect_stdout(io.StringIO()):
        return a.agent_turn_v26(text,ctx,client=client or (lambda m: {'role':'assistant','content':'Okay, let\'s see. The user says...'}))

today=a._now_date()
start=today+timedelta(days=1)
end=start+timedelta(days=7)
range_kr=f'{start.month}월 {start.day}일 부터 {end.month}월 {end.day}일 까지'
ctx=a.AgentContextV26()
r=turn(f'{range_kr} 운동일정 추가해줄래?',ctx)
check(r['status']=='needs_information' and ctx.repeat_draft is not None,'range request captured without Ollama')
check(ctx.repeat_draft['start_date']==start.isoformat() and ctx.repeat_draft['end_date']==end.isoformat(),'correct 8-day range')
check(not ctx.repeat_draft['repeat_daily'],'no inferred daily recurrence')
r=turn('제목은 주간 운동 일정, 매일 16시에 할 것 같아.',ctx)
check(r['status']=='needs_information' and '얼마나' in r['message'],'ask duration, no invented value')
check(ctx.repeat_draft['title']=='주간 운동 일정' and ctx.repeat_draft['time']=='16:00','follow-up title and time merged')
check(a.db.execute('SELECT count(*) FROM todo').fetchone()[0]==0,'no write during collection')
r=turn('좋아 달력에 반영해줘',ctx)
check(r['status']=='needs_information' and ctx.pending is None,'approval without preview cannot commit')
r=turn('1시간',ctx)
check(r['status']=='awaiting_user_approval' and len(ctx.pending['args']['dates'])==8,'8 sessions preview staged')
check(a.db.execute('SELECT count(*) FROM todo').fetchone()[0]==0,'no write before approval')
r=turn('응',ctx)
check(r['status']=='committed' and r['verified'],'approved batch committed')
check(a.db.execute('SELECT count(*) FROM todo').fetchone()[0]==1,'one todo created')
check(a.db.execute('SELECT count(*) FROM work_sessions').fetchone()[0]==8,'8 sessions created')
check(a.db.execute('SELECT count(*) FROM work_sessions WHERE start_time=? AND minutes=?',('16:00',60)).fetchone()[0]==8,'all times and durations correct')
check(a.db.execute('SELECT daily_minutes,work_pattern FROM todo').fetchone()['work_pattern']=='매일','recurrence metadata preserved')
ctx.ui_mode='streamlit'
r=turn('운동 일정이 반영이 안됐던데 반영해줘 캘린더에',ctx)
check(r['status']=='calendar_checked' and '8회' in r['message'],'calendar reflection checks actual sessions')
check(a.db.execute('SELECT count(*) FROM work_sessions').fetchone()[0]==8,'reflect request does not duplicate sessions')
# cancellation before approval must not change DB
ctx2=a.AgentContextV26()
r=turn(f'{range_kr} 독서 일정 추가해줘',ctx2)
r=turn('매일 17시에 30분씩',ctx2)
check(r['status']=='awaiting_user_approval','recurrence can collect daily time and duration')
r=turn('취소. 달력을 보여줘',ctx2)
check(r['status']=='calendar_ready' and ctx2.pending is None,'cancel plus calendar works')
check(a.db.execute('SELECT count(*) FROM todo').fetchone()[0]==1,'cancel does not create new todo')
# Missing sessions for existing TODO
row=a.db.execute("INSERT INTO todo(title,domain,progress,minutes,canceled) VALUES('헬스장 운동','Lifestyle','미진행',0,0)")
a.db.commit()
ctx3=a.AgentContextV26()
r=turn('헬스장 운동이 캘린더에 반영이 안 됐어',ctx3)
check(r['status']=='needs_information' and '수행 회차가 없어' in r['message'],'existing TODO without sessions diagnosed')
# all-or-nothing collision
ctx4=a.AgentContextV26()
r=turn(f'{range_kr} 산책 일정 매일 16시에 30분 추가해줘',ctx4)
check(r['status']=='needs_information' and ctx4.repeat_draft is not None and a.db.execute('SELECT count(*) FROM todo').fetchone()[0]==2,'collision blocks whole batch while preserving draft for correction')
# model no-tool reasoning suppression
ctx5=a.AgentContextV26()
r=turn('운동일정 추가할거야',ctx5)
check(r['status']=='needs_information' and '언제가 좋을까요' in r['question'],'no-tool schedule creation fallback (A단계: free slots)')
check('Okay' not in r['question'],'raw model thinking not leaked')
# no-tool read response also suppressed
ctx6=a.AgentContextV26()
r=turn('오늘 뭐 먹을까?',ctx6)
check('Okay' not in r['message'],'thinking suppressed for unrelated request')
# Follow-up when an existing TODO has no sessions: do not create a duplicate TODO.
ctx7=a.AgentContextV26()
r=turn('헬스장 운동이 캘린더에 반영 안됐어',ctx7)
check(r['status']=='needs_information' and ctx7.calendar_draft['kind']=='existing','calendar missing retains existing TODO')
nextday=(end+timedelta(days=1)).isoformat()
r=turn(nextday,ctx7)
check(r['status']=='needs_information' and '몇 시' in r['message'],'existing TODO follow-up asks start time')
r=turn('오후 6시',ctx7)
check(r['status']=='needs_information' and '얼마나' in r['message'],'existing TODO follow-up asks duration')
r=turn('45분',ctx7)
check(r['status']=='awaiting_user_approval' and ctx7.pending['action']=='create_session','existing TODO stages session')
check(a.db.execute('SELECT COUNT(*) FROM work_sessions WHERE todo_id=?',(row.lastrowid,)).fetchone()[0]==0,'existing TODO no preapproval write')
r=turn('응',ctx7)
check(r['status']=='committed' and a.db.execute('SELECT COUNT(*) FROM work_sessions WHERE todo_id=?',(row.lastrowid,)).fetchone()[0]==1,'existing TODO session committed')
# Missing completely, user supplies range in next turn.
ctx8=a.AgentContextV26()
r=turn('독서 일정이 캘린더에 반영 안됐어',ctx8)
check(ctx8.calendar_draft['kind']=='new','missing TODO new draft remembered')
start2=end+timedelta(days=2);end2=start2+timedelta(days=2)
r=turn(f'{start2.month}월 {start2.day}일부터 {end2.day}일까지 매일 19시에 20분',ctx8)
check(r['status']=='awaiting_user_approval' and ctx8.pending['action']=='create_recurring_todo','missing TODO range follows up into recurring batch')
r=turn('취소',ctx8)
check(r['status']=='cancelled' and a.db.execute('SELECT COUNT(*) FROM todo').fetchone()[0]==2,'cancel new draft leaves DB unchanged')
# Concurrent change after preview: all-or-nothing rollback.
ctx9=a.AgentContextV26()
start3=end+timedelta(days=3);end3=start3+timedelta(days=2)
r=turn(f'{start3.month}월 {start3.day}일부터 {end3.day}일까지 매일 20시에 30분 독서 일정 추가해줘',ctx9)
check(r['status']=='awaiting_user_approval','preview prepared before race')
# Another schedule appears before approval.
other=a.db.execute("INSERT INTO todo(title,domain,progress,minutes,canceled) VALUES('충돌 테스트','Lifestyle','미진행',30,0)").lastrowid
a.db.execute('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(?,?,?,?)',(other,(start3+timedelta(days=1)).isoformat(),'20:00',30))
a.db.commit()
r=turn('응',ctx9)
check(r['status']=='error','concurrent conflict prevents approval')
check(a.db.execute('SELECT COUNT(*) FROM todo WHERE title=?',('독서 일정',)).fetchone()[0]==0,'atomic rollback leaves no partial TODO')
print('PASS',len(checks),'new v26.1 checks')
for label in checks:print(' ✓',label)
a.db.close();os.unlink(dbpath)
