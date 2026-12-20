"""Helpers for driving the TODO list screen (todo_list_ui.py, 12-14) from AppTest.

The list on the left is a custom component, so AppTest cannot click a row. open_todo sends the same
request the row's ⋯ menu sends (a token the screen handed out plus 수정/삭제/보기); the screen then
checks the token and the row exactly as it does for a real click.

Since 12-20 the 할 일 screen does not show the list; tests that use these helpers turn it on.
"""
import os

os.environ['TODO_AGENT_FULL_LIST'] = '1'


def open_todo(app, tid, mode='edit', section=None):
    """Open TODO `tid` in the right panel: mode 'view', 'edit' or 'delete'; section picks the edit tab."""
    tokens = app.session_state['todo_tokens']
    token = next(t for t, (key, _row) in tokens.items() if key == tid)
    app.session_state['todo_request'] = (token, mode)
    app.run()
    assert not app.exception, app.exception
    if section is not None:
        app.radio(key=f'todo_{tid}_section').set_value(section).run()
        assert not app.exception, app.exception
    return app


def _review_button(app, tid, kind):
    prefix = f'todo_{tid}_{kind}_'
    return next(b for b in app.button if (b.key or '').startswith(prefix))


def approve(app, tid):
    """Press 승인 / 삭제 승인 on the review card (its key carries a one-time token)."""
    _review_button(app, tid, 'yes').click().run()
    return app


def cancel(app, tid):
    """Press 취소 on the review card."""
    _review_button(app, tid, 'no').click().run()
    return app


def review_text(app):
    """The review card: '변경 제안 · 아직 저장되지 않았어요' + the summary."""
    return app.warning[-1].value
