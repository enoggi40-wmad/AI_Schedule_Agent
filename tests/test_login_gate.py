"""Login gate: closed without a secret, closed on wrong input, locked after repeats, open on the right one.

The gate is switched off for now (auth.LOGIN_REQUIRED); it is tested switched on, then checked that off opens.
"""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(TODO_AGENT_DB_PATH=":memory:", TODO_AGENT_DEBUG="0")
os.environ.pop("AI_SCHEDULE_NO_LOGIN", None)

import streamlit as st
from streamlit.testing.v1 import AppTest
import auth

SECRET = "test-only-value-123"


def app(secret):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.secrets["app_password"] = secret
    return at.run()


def closed(at):
    return "agent_ctx" not in at.session_state


def try_login(at, text):
    at.text_input[0].set_value(text)
    return at.button[0].click().run()


def main():
    switch = auth.LOGIN_REQUIRED
    # Switched off: the app opens with no password at all.
    auth.LOGIN_REQUIRED = False
    at = app("")
    assert not closed(at) and not at.exception and not any(t.value == "로그인" for t in at.title)
    auth.LOGIN_REQUIRED = True  # the gate itself, as it works when switched on
    for secret in ("", "short"):
        at = app(secret)
        assert closed(at) and not at.text_input and at.error

    st.cache_resource.clear()
    at = app(SECRET)
    assert closed(at) and not at.exception
    for _ in range(auth.MAX_FAILURES):
        at = try_login(at, "wrong")
        assert closed(at)
    # A fresh browser session is locked too, even with the right password.
    at = try_login(app(SECRET), SECRET)
    assert closed(at)

    st.cache_resource.clear()
    at = try_login(app(SECRET), SECRET)
    assert not closed(at) and not at.exception
    auth.LOGIN_REQUIRED = switch
    print("login gate: PASS")


if __name__ == "__main__":
    main()
