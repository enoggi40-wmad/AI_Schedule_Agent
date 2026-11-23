"""Legacy console menu. Run: python cli.py"""
import sqlite3
from database.connection import db, DB_LOCK, MODEL
from services.legacy import active_todos, ask, create, propose_schedule, quest, select, show, update
from services.calendar import agent_open_calendar
from agent.actions import AgentContextV26
from agent.controller import agent_turn_v26

def agent_chat():
    ctx=AgentContextV26()
    print('\n[AI TODO Agent v26.1 | Ollama Tool Calling]')
    print('자연스럽게 말해줘. /calendar: 달력, /menu: 기존 메뉴, /exit: 종료')
    while True:
        try:
            raw=input('\nUSER > ').strip()
        except (KeyboardInterrupt,EOFError):
            print('\nAI > 대화를 종료할게.')
            break
        if not raw:
            continue
        if raw.lower() in ('/exit','/menu'):
            break
        if raw.lower()=='/calendar':
            agent_open_calendar()
            continue
        try:
            with DB_LOCK:
                agent_turn_v26(raw,ctx)
        except (sqlite3.Error,ValueError,TypeError) as exc:
            print('AI > 처리 중 오류: '+str(exc)+' (변경 결과를 확인해 줘.)')


def main():
    print(f'AI TODO Agent v26.1 | Ollama {MODEL} Tool Calling + SQLite')
    while True:
        print('\n7 AI 대화 | 8 월간 캘린더 | 1 AI 등록 | 2 목록 | 3 수정/완료/취소 | 4 포트폴리오 | 5 Quest Route | 6 AI 일정 추천/재추천 | 0 종료')
        command=ask('선택')
        if command=='7':
            agent_chat()
        elif command=='8':
            agent_open_calendar()
        elif command=='1':
            create()
        elif command=='2':
            rows=active_todos()
            if not rows:
                print('등록된 TODO 없음')
            for i,todo in enumerate(rows,1):
                show(todo,i)
        elif command=='3':
            todo=select()
            if todo:
                update(todo)
        elif command=='4':
            rows=active_todos("(project!='' OR domain='Careers')")
            if not rows:
                print('등록된 포트폴리오 없음')
            for i,todo in enumerate(rows,1):
                show(todo,i)
        elif command=='5':
            quest()
        elif command=='6':
            todo=select()
            if todo:
                propose_schedule(todo['id'],replace=True)
        elif command=='0':
            break
        else:
            print('메뉴 번호를 선택해 줘.')


if __name__=='__main__':
    try:
        main()
    except (KeyboardInterrupt,EOFError):
        print('\n종료')
    finally:
        db.close()
