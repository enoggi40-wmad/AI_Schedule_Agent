"""Password gate for the Streamlit app. The password lives only in .streamlit/secrets.toml."""
import hmac
import os
import threading
import time

import streamlit as st

# 12-08 우진님 결정: 혼자 쓰니까 로그인 창을 끈다(공개 주소는 그대로). 다시 켜려면 True로 바꾸면 된다.
LOGIN_REQUIRED = False
MIN_LENGTH = 12
MAX_FAILURES = 5
LOCK_SECONDS = 300


class _Throttle:
    """Shared by all visitors of this server, so reloading the page does not reset it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.failures = 0
        self.locked_until = 0.0


@st.cache_resource
def _throttle():
    return _Throttle()


def _password():
    try:
        value = st.secrets.get('app_password', '')
    except Exception:  # secrets.toml missing or unreadable
        return ''
    return value if isinstance(value, str) else ''


def require_login():
    """Stop the script unless this browser session has entered the password."""
    if not LOGIN_REQUIRED or os.environ.get('AI_SCHEDULE_NO_LOGIN') == '1':  # switched off, or automated tests
        return
    if st.session_state.get('auth_ok') is True:
        return
    password = _password()
    if len(password) < MIN_LENGTH:
        st.error(f'비밀번호가 설정되지 않았거나 {MIN_LENGTH}자보다 짧아 앱을 열 수 없습니다.')
        st.stop()
    st.title('로그인')
    throttle = _throttle()
    with st.form('login'):
        entered = st.text_input('비밀번호', type='password')
        submitted = st.form_submit_button('들어가기')
    if submitted:
        ok = False
        with throttle.lock:
            locked = time.monotonic() < throttle.locked_until
            if not locked:
                ok = hmac.compare_digest(entered.encode('utf-8'), password.encode('utf-8'))
                throttle.failures = 0 if ok else throttle.failures + 1
                if throttle.failures >= MAX_FAILURES:
                    throttle.locked_until = time.monotonic() + LOCK_SECONDS
                    throttle.failures = 0
        if ok:
            st.session_state.auth_ok = True
            st.rerun()
        elif locked:
            st.error('여러 번 틀려 잠시 막혔습니다. 몇 분 뒤 다시 시도해 주세요.')
        else:
            st.error('비밀번호가 맞지 않습니다.')
    st.stop()
