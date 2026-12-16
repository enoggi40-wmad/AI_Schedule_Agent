"""UI 2단계(12-15): 화면 이동은 아래 고정 탭 바(일정 / 캘린더 / 할 일)로 한다. 지금 화면의 탭이 강조된다.
UI 3단계(12-16): 일정 화면 머리는 한 줄 '◀ 오늘 · 12월 16일(수) ▶ 📅', 빈 세부 할 일·노트 안내는 없다.
UI 4단계(12-16): 채팅은 동그란 [AI] 버튼으로 여는 아래 창이고, 세 화면 어디서나 같다.
UI 5단계(12-16): 목록 대신 짧은 답 + 화면으로 가는 버튼."""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0', AI_SCHEDULE_NO_LOGIN='1')

from streamlit.testing.v1 import AppTest


def tab(app, label):
    return next(b for b in app.button if b.key == f'tab_{label}')


def main():
    app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=60).run()
    assert not app.exception, app.exception
    assert [b.label for b in app.button if (b.key or '').startswith('tab_')] == ['일정', '캘린더', '할 일']
    assert tab(app, '일정').proto.type == 'primary' and tab(app, '할 일').proto.type != 'primary'
    assert any(b.label == '새 채팅' for b in app.button), 'new chat moved next to the chat'
    from datetime import timedelta
    from database.connection import korea_now
    today = korea_now().date()
    assert app.title[0].value == f"오늘 · {today.month}월 {today.day}일({'월화수목금토일'[today.weekday()]})", app.title[0].value
    assert not any(c.value == '할 일과 일정' for c in app.caption)
    app.button(key='day_next').click().run()
    assert app.session_state['quest_date'] == today + timedelta(days=1)
    assert app.title[0].value.startswith('내일 · '), app.title[0].value
    app.button(key='day_prev').click().run()
    app.button(key='day_prev').click().run()
    assert app.session_state['quest_date'] == today - timedelta(days=1)
    app.button(key='day_next').click().run()
    # 12-16 bug: once the 📅 had been used, ◀ ▶ stuck or went from the wrong day. They always move from the
    # shown day: ▶▶ = +2, then ◀ = +1, also after picking a day in 📅.
    app.button(key='day_next').click().run()
    app.button(key='day_next').click().run()
    assert app.session_state['quest_date'] == today + timedelta(days=2)
    app.button(key='day_prev').click().run()
    assert app.session_state['quest_date'] == today + timedelta(days=1)
    next(d for d in app.date_input if d.label == '날짜').set_value(today + timedelta(days=10)).run()
    assert app.session_state['quest_date'] == today + timedelta(days=10)
    app.button(key='day_next').click().run()
    app.button(key='day_next').click().run()
    app.button(key='day_prev').click().run()
    assert app.session_state['quest_date'] == today + timedelta(days=11)
    assert next(d for d in app.date_input if d.label == '날짜').value == today + timedelta(days=11)
    for _ in range(11):
        app.button(key='day_prev').click().run()
    assert app.title[0].value.startswith('오늘 · '), app.title[0].value
    html = ' '.join(m.value for m in app.markdown)
    assert '세부 할 일 없음' not in html and '작성된 노트 없음' not in html
    tab(app, '할 일').click().run()
    assert not app.exception, app.exception
    assert app.session_state['active_page'] == '📋 할 일 목록'
    assert tab(app, '할 일').proto.type == 'primary' and tab(app, '일정').proto.type != 'primary'
    tab(app, '캘린더').click().run()
    assert not app.exception and app.session_state['active_page'] == '🗓️ 캘린더'
    tab(app, '일정').click().run()
    assert not app.exception and app.session_state['active_page'] == '🎯 일정'

    # The AI sheet: closed at first (only the round button), opened by [AI], closed by ✕, on every screen.
    def sheet_hidden():
        return any('.st-key-chat_sheet{display:none' in m.value for m in app.markdown)
    assert sheet_hidden() and app.button(key='ai_open').label == 'AI'
    assert app.chat_input[0].proto.placeholder == 'AI로 일정 관리해 보세요'
    app.button(key='ai_open').click().run()
    assert not sheet_hidden() and not [b for b in app.button if b.key == 'ai_open'], 'the round button hides while open'
    assert {'new_chat', 'ai_close'} <= {b.key for b in app.button}
    for label in ('할 일', '캘린더'):
        tab(app, label).click().run()
        assert not app.exception and not sheet_hidden() and len(app.chat_input) == 1, label
    app.chat_input[0].set_value('오늘 일정 보여줘').run()
    assert not app.exception and app.session_state['chat_log'][0] == ('user', '오늘 일정 보여줘')
    assert not sheet_hidden(), 'the sheet stays open after an answer'
    # UI 5단계: '할 일 목록 보여줘' is a count and a [할 일 목록 보기] button that opens the list screen.
    app.chat_input[0].set_value('할 일 목록 보여줘').run()
    assert not app.exception and not app.chat_message[-1].markdown[0].value.lstrip().startswith('1.')
    go = next(b for b in app.button if b.label == '할 일 목록 보기')
    go.click().run()
    assert not app.exception and app.session_state['active_page'] == '📋 할 일 목록'
    assert not [b for b in app.button if b.label == '할 일 목록 보기'], 'the button is used once'
    app.chat_input[0].set_value('이번 주 일정 알려줘').run()
    next(b for b in app.button if b.label == '캘린더에서 보기').click().run()
    assert not app.exception and app.session_state['active_page'] == '🗓️ 캘린더'
    app.button(key='ai_close').click().run()
    assert sheet_hidden() and app.button(key='ai_open')
    print('bottom tabs: ok')


if __name__ == '__main__':
    main()
