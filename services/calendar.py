"""Read-only HTML calendar and session presentation."""
import json
import html
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
from config import DATA_DIR
from database.connection import API_MODE, db, korea_now


def quest_todos_with_dates():
    """Keep the TODO list order and prefer confirmed sessions over older planning dates."""
    return db.execute("""
        WITH sessions AS (
            SELECT todo_id, MIN(date(work_date)) AS first_day,
                   MAX(CASE WHEN minutes > 0 THEN
                       COALESCE(date(work_date || ' ' || start_time, minutes || ' minutes', '-1 second'), date(work_date))
                       ELSE date(work_date) END) AS last_day
            FROM work_sessions GROUP BY todo_id
        ), planned AS (
            SELECT todo_id, MIN(date(work_date)) AS first_day, MAX(date(work_date)) AS last_day
            FROM selected_pattern_dates GROUP BY todo_id
        )
        SELECT t.*, s.first_day AS first_session, s.last_day AS last_session,
               p.first_day AS first_planned, p.last_day AS last_planned
        FROM todo t LEFT JOIN sessions s ON s.todo_id=t.id LEFT JOIN planned p ON p.todo_id=t.id
        WHERE t.canceled=0 ORDER BY t.id
    """).fetchall()


def quest_date_label(todo):
    for start, end, prefix in ((todo['first_session'], todo['last_session'], ''),
                               (todo['first_planned'], todo['last_planned'], '예정 ')):
        if start:
            return prefix + (f'{start} ~ {end}' if end and end != start else start)
    start, deadline = todo['schedule_date'], todo['deadline']
    if start:
        label = f'예정 {start}'
        if deadline and deadline != start:
            label += f' · 마감 {deadline}'
        return label
    return f'마감 {deadline}' if deadline else '일정 미정'


def format_session_interval(row):
    try:
        start = datetime.fromisoformat(f"{row['work_date']}T{row['start_time']}")
        if row['minutes'] <= 0:
            raise ValueError('Duration must be positive')
        end = start + timedelta(minutes=row['minutes'])
    except (ValueError, TypeError, OverflowError):
        return f"{row['start_time']} (종료 시각 확인 필요)"
    # Ending after midnight: '22:15~01:15(T)', (T) = the next day.
    days = (end.date() - start.date()).days
    end_label = end.strftime('%H:%M' if days == 0 else '%H:%M(T)' if days == 1 else '%Y-%m-%d %H:%M')
    return f"{row['start_time']}~{end_label}"


def agent_calendar_rows():
    """활성 TODO의 실제 수행 회차만 조회한다. 미래/과거 모두 표시 가능."""
    return db.execute("""
        SELECT s.id AS session_id, s.todo_id, s.work_date, s.start_time,
               s.minutes, s.location, s.fixed,
               t.title, t.domain, t.project, t.deadline
          FROM work_sessions AS s
          JOIN todo AS t ON t.id=s.todo_id
         WHERE t.canceled=0 AND t.progress!='완료'
         ORDER BY s.work_date, s.start_time, s.id
    """).fetchall()


def agent_calendar_html(events, focus_date, selected_todo_id=None, search=''):
    """별도 서버 없이 동작하는 월간 캘린더 HTML 문자열을 생성한다."""
    safe_events = []
    for e in events:
        safe_events.append({
            'id': int(e['session_id']), 'todo_id': int(e['todo_id']),
            'date': str(e['work_date']), 'time': str(e['start_time']),
            'minutes': int(e['minutes']), 'title': str(e['title'] or ''),
            'location': str(e['location'] or ''), 'domain': str(e['domain'] or ''),
            'project': str(e['project'] or ''), 'fixed': bool(e['fixed']),
        })
    # 사용자 입력에 </script> 등이 있어도 스크립트 태그를 벗어나지 못하게 이스케이프.
    payload = json.dumps(safe_events, ensure_ascii=False).replace('&','\\u0026').replace('<','\\u003c').replace('>','\\u003e')
    focus_json = json.dumps(focus_date, ensure_ascii=False)
    todo_json = json.dumps(selected_todo_id)
    search_json = json.dumps(search, ensure_ascii=False).replace('<','\\u003c')
    template = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI TODO Agent | 일정 캘린더</title>
<style>
:root{font-family:system-ui,-apple-system,"Malgun Gothic",sans-serif;color:#202735;background:#f3f6fb}
*{box-sizing:border-box}body{margin:0}.wrap{max-width:1280px;margin:auto;padding:30px 22px 60px}
header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:22px}
h1{font-size:26px;margin:0;letter-spacing:-.6px}.sub{color:#657188;font-size:13px;margin-top:6px}
.controls{display:flex;gap:8px;flex-wrap:wrap;align-items:center}button,input{font:inherit}
button{cursor:pointer;border:1px solid #d8dfeb;background:white;border-radius:10px;padding:10px 13px;color:#273348}
button:hover{background:#eaf0fb}button:focus-visible,.day:focus-visible{outline:3px solid #5a87ee}
input{min-width:220px;border:1px solid #d8dfeb;border-radius:10px;padding:10px 13px;background:white}
.main{display:grid;grid-template-columns:minmax(0,1fr) 310px;gap:18px}
.panel{background:white;border:1px solid #e0e6f0;border-radius:16px;box-shadow:0 5px 22px #263a5b0a;overflow:hidden}
.month-head{padding:18px 20px;display:flex;align-items:center;justify-content:space-between;gap:12px}
.month-title{font-size:21px;font-weight:750}.month-info{font-size:12px;color:#7b879b;margin-top:5px}
.weekdays,.days{display:grid;grid-template-columns:repeat(7,minmax(0,1fr))}
.weekdays{background:#f8faff;border-top:1px solid #e8edf5;border-bottom:1px solid #e8edf5}
.weekdays div{text-align:center;padding:11px 0;font-size:12px;font-weight:650;color:#68758c}
.day{min-height:114px;padding:9px 7px;border-right:1px solid #edf1f7;border-bottom:1px solid #edf1f7;cursor:pointer;overflow:hidden}
.day:nth-child(7n){border-right:0}.day.outside{background:#fafbfe;color:#b2b9c5;cursor:default}
.day.selected{background:#eef4ff;box-shadow:inset 0 0 0 2px #7b9df5}
.day.today .date-number{background:#2d64df;color:white;border-radius:50%;width:26px;height:26px;display:grid;place-items:center}
.date-number{font-size:12px;font-weight:750;display:inline-grid;place-items:center;width:26px;height:26px}
.count{float:right;font-size:11px;color:#8792a5;padding:5px 2px}
.event{font-size:11px;border-radius:5px;padding:4px 5px;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;background:#e8efff;color:#244ea6}
.event.careers{background:#e9f7ef;color:#187347}.event.lifestyle{background:#fff2e5;color:#a25b0e}.event.relationship{background:#f5eaff;color:#7e45a6}
.more{font-size:11px;color:#63718b;margin:5px 0 0 3px}
.side{padding:20px;max-height:750px;overflow:auto}.side h2{font-size:18px;margin:0 0 5px}.hint{color:#7c879a;font-size:12px;margin-bottom:18px}
.detail{padding:13px 0;border-bottom:1px solid #edf0f5}.time{font-size:12px;font-weight:700;color:#4769b6}
.task{font-size:14px;font-weight:700;margin:6px 0}.meta{font-size:12px;color:#758195;line-height:1.8}
.empty{font-size:13px;color:#8994a5;padding:20px 0}.footer{font-size:12px;color:#7d889a;margin-top:18px}
@media(max-width:860px){.main{grid-template-columns:1fr}.day{min-height:92px}.side{max-height:none}}
@media(max-width:560px){.wrap{padding:16px 10px}.day{min-height:74px;padding:5px 3px}.event{font-size:10px;padding:3px}.month-head{padding:12px}.month-title{font-size:18px}input{min-width:150px;width:100%}}
</style></head><body><div class="wrap">
<header><div><h1>📅 AI TODO Agent</h1><div class="sub">저장된 Work Session 기준 · 월간 일정 캘린더</div></div>
<div class="controls"><input id="search" type="search" placeholder="작업명·프로젝트 검색" aria-label="일정 검색"><button id="reset">전체 일정</button></div></header>
<div class="main"><section class="panel"><div class="month-head"><div><div class="month-title" id="month-title"></div><div class="month-info" id="month-info"></div></div>
<div class="controls"><button id="prev" aria-label="이전 달">◀</button><button id="today">오늘</button><button id="next" aria-label="다음 달">▶</button></div></div>
<div class="weekdays"><div>월</div><div>화</div><div>수</div><div>목</div><div>금</div><div>토</div><div>일</div></div><div class="days" id="days"></div></section>
<aside class="panel side"><h2 id="selected-title">선택한 날짜</h2><div class="hint" id="selected-count">날짜를 선택하세요.</div><div id="details"></div></aside></div>
<div class="footer">읽기 전용 캘린더입니다. 일정 등록·변경·완료는 Python 프로그램의 AI 대화 메뉴에서 진행하세요.</div></div>
<script>
const events=__EVENTS__, focus=__FOCUS__, selectedTodo=__TODO__, initialSearch=__SEARCH__;
const el=id=>document.getElementById(id);
const today=new Date(), todayKey=`${today.getFullYear()}-${String(today.getMonth()+1).padStart(2,'0')}-${String(today.getDate()).padStart(2,'0')}`;
let selected=focus||todayKey, viewYear=Number(selected.slice(0,4)), viewMonth=Number(selected.slice(5,7))-1;
let todoFilter=selectedTodo, term=initialSearch.toLocaleLowerCase();el('search').value=initialSearch;
function dateKey(y,m,d){return `${y}-${String(m+1).padStart(2,'0')}-${String(d).padStart(2,'0')}`}
function filtered(){return events.filter(e=>(todoFilter===null||e.todo_id===todoFilter)&&(!term||[e.title,e.project,e.location].join(' ').toLocaleLowerCase().includes(term)))}
function element(tag,cls,text){let n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n}
function render(){
 const all=filtered(), byDay=new Map();for(const e of all){if(!byDay.has(e.date))byDay.set(e.date,[]);byDay.get(e.date).push(e)}
 el('month-title').textContent=`${viewYear}년 ${viewMonth+1}월`;
 const monthCount=all.filter(e=>e.date.startsWith(dateKey(viewYear,viewMonth,1).slice(0,7))).length;
 el('month-info').textContent=`이번 달 ${monthCount}개 수행 회차 · 전체 ${all.length}개`;
 const root=el('days');root.replaceChildren();const first=(new Date(viewYear,viewMonth,1).getDay()+6)%7;
 const total=new Date(viewYear,viewMonth+1,0).getDate(), cells=Math.ceil((first+total)/7)*7;
 for(let i=0;i<cells;i++){
  const d=i-first+1, valid=d>0&&d<=total, key=valid?dateKey(viewYear,viewMonth,d):null;
  const cell=element('div','day'+(valid?'':' outside')+(key===selected?' selected':'')+(key===todayKey?' today':''));
  if(valid){cell.setAttribute('role','button');cell.tabIndex=0;cell.setAttribute('aria-label',key+' 일정');
   const num=element('span','date-number',String(d));cell.appendChild(num);
   const list=byDay.get(key)||[];if(list.length)cell.appendChild(element('span','count',String(list.length)+'개'));
   for(const e of list.slice(0,3))cell.appendChild(element('div','event '+(e.domain==='Careers'?'careers':e.domain==='Lifestyle'?'lifestyle':e.domain==='Relationship'?'relationship':''),e.time+' '+e.title));
   if(list.length>3)cell.appendChild(element('div','more','+'+(list.length-3)+'개 더보기'));
   cell.addEventListener('click',()=>{selected=key;render()});cell.addEventListener('keydown',ev=>{if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();selected=key;render()}});
  }root.appendChild(cell);
 }
 el('selected-title').textContent=selected+' 일정';const dayEvents=byDay.get(selected)||[];
 el('selected-count').textContent=dayEvents.length+'개 수행 회차';const detail=el('details');detail.replaceChildren();
 if(!dayEvents.length)detail.appendChild(element('div','empty','이 날짜에 등록된 일정이 없습니다.'));
 for(const e of dayEvents){const box=element('div','detail');box.appendChild(element('div','time',e.time+' · '+e.minutes+'분'+(e.fixed?' · 고정':'')));
  box.appendChild(element('div','task',e.title));box.appendChild(element('div','meta',(e.location||'장소 미정')+' · '+(e.project||e.domain)+' · TODO '+e.todo_id+' / 회차 '+e.id));detail.appendChild(box)}
}
function move(n){const d=new Date(viewYear,viewMonth+n,1);viewYear=d.getFullYear();viewMonth=d.getMonth();selected=dateKey(viewYear,viewMonth,1);render()}
el('prev').addEventListener('click',()=>move(-1));el('next').addEventListener('click',()=>move(1));
el('today').addEventListener('click',()=>{selected=todayKey;viewYear=today.getFullYear();viewMonth=today.getMonth();render()});
el('reset').addEventListener('click',()=>{todoFilter=null;term='';el('search').value='';render()});
el('search').addEventListener('input',e=>{todoFilter=null;term=e.target.value.trim().toLocaleLowerCase();render()});render();
</script></body></html>"""
    return (template.replace('__EVENTS__', payload)
                    .replace('__FOCUS__', focus_json)
                    .replace('__TODO__', todo_json)
                    .replace('__SEARCH__', search_json))


def agent_open_calendar(day=None, todo_id=None, search=''):
    """브라우저에서 열 수 있는 캘린더 파일을 생성하고 경로를 안내한다."""
    if API_MODE:
        return False  # the file is one shared path and the browser is the server's, not the user's
    events = agent_calendar_rows()
    # 일정이 모두 삭제되어도 빈 캘린더를 열 수 있어야 한다.
    if day:
        focus = day
    elif todo_id is not None:
        relevant = [e['work_date'] for e in events if e['todo_id']==todo_id]
        future = [d for d in relevant if d >= str(korea_now().date())]
        focus = min(future) if future else (max(relevant) if relevant else str(korea_now().date()))
    else:
        focus = str(korea_now().date())
    output = DATA_DIR / 'todo_calendar.html'
    try:
        output.write_text(agent_calendar_html(events, focus, todo_id, search), encoding='utf-8')
        opened = webbrowser.open(output.resolve().as_uri())
    except (OSError, ValueError) as exc:
        print(f'AI > 캘린더 파일을 생성하거나 열 수 없어: {exc}')
        return False
    print('AI > 월간 캘린더를 생성했어: '+str(output))
    if not opened:
        print('AI > 브라우저가 자동 실행되지 않으면 위 HTML 파일을 직접 열어줘.')
    return True

def agent_show_sessions(day=None):
    sql = '''SELECT s.*,t.title,t.domain,t.deadline,t.energy FROM work_sessions s
             JOIN todo t ON t.id=s.todo_id WHERE t.canceled=0 AND t.progress!='완료' '''
    params = []
    if day:
        sql += ' AND s.work_date=?'
        params.append(day)
    sql += ' ORDER BY s.work_date,s.start_time,s.id LIMIT 100'
    rows = db.execute(sql, params).fetchall()
    if not rows:
        print('AI > 확정된 수행 일정이 없어. 미배치 TODO는 목록에서 확인할 수 있어.')
        return
    print('AI > 확정된 수행 일정:')
    for s in rows:
        kind = 'CORE' if s['fixed'] or (s['domain'] in ('Class Study','Careers') and s['minutes'] >= 60) else 'SUB'
        print(f'  [{kind}] {s["work_date"]} {s["start_time"]} | {s["title"]} | {s["minutes"]}분 | {s["location"] or "장소 미정"} (TODO {s["todo_id"]}, 회차 {s["id"]})')
    print('  ※ CORE/SUB는 v24의 간단한 분류이며 확정된 중요도 판단은 아니야.')
