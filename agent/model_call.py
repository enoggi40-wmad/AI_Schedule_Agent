"""Every question to Ollama goes through post(): the model stays loaded between questions, and the web API can stop one.

Inside `with stoppable(stopper)` a question that is stopped raises Stopped and one Ollama does not answer raises
Unavailable. Neither is an AgentError: the turn ends there, before anything is saved. Elsewhere (the Streamlit app,
the CLI, tests) it is the plain urllib call it always was, with its errors.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import http.client
import json
import os
import select
import socket
import threading
import time
import urllib.request
from urllib.parse import urlsplit

from database.connection import MODEL, OLLAMA_URL

KEEP = os.environ.get('TODO_AGENT_KEEP_MODEL', '30m')  # loading takes far longer than one answer
_current = ContextVar('model_stopper', default=None)


class Stopped(Exception):
    """The user pressed [멈추기]."""


class Unavailable(Exception):
    """Ollama is not running, not answering in time, or answered with an error."""


class Stopper:
    def __init__(self):
        self.asked = False
        self._connection = None
        self._lock = threading.Lock()

    def stop(self):
        with self._lock:
            self.asked = True
            sock = self._connection.sock if self._connection else None
        if sock:  # wakes the waiting thread; Ollama notices and gives up the answer
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def hold(self, connection):
        with self._lock:
            if self.asked:
                raise Stopped
            self._connection = connection

    def release(self):
        with self._lock:
            self._connection = None


@contextmanager
def stoppable(stopper):
    token = _current.set(stopper)
    try:
        yield stopper
    finally:
        _current.reset(token)


def check():
    stopper = _current.get()
    if stopper and stopper.asked:
        raise Stopped


def post(payload, timeout):
    """The JSON answer of /api/chat."""
    body = json.dumps({'keep_alive': KEEP, **payload}, ensure_ascii=False).encode('utf-8')
    stopper = _current.get()
    if stopper is None:
        request = urllib.request.Request(OLLAMA_URL, data=body, headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    where = urlsplit(OLLAMA_URL)
    connection = http.client.HTTPConnection(where.hostname, where.port, timeout=timeout)
    try:
        connection.connect()
        stopper.hold(connection)
        connection.request('POST', where.path, body, {'Content-Type': 'application/json'})
        until = time.monotonic() + timeout
        while not select.select([connection.sock], [], [], 0.2)[0]:  # a stop is noticed even when Ollama says nothing
            check()
            if time.monotonic() > until:
                raise TimeoutError
        response = connection.getresponse()
        data = response.read()
    except (OSError, http.client.HTTPException) as exc:
        if stopper.asked:
            raise Stopped from None
        raise Unavailable from exc
    finally:
        stopper.release()
        connection.close()
    check()
    if response.status != 200:
        raise Unavailable
    return json.loads(data)


def warm_up():
    """Load the model now, so the first sentence does not wait for it. Never raises."""
    try:
        request = urllib.request.Request(OLLAMA_URL, data=json.dumps({'model': MODEL, 'messages': [], 'keep_alive': KEEP}).encode(),
                                         headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(request, timeout=120):
            pass
    except (OSError, ValueError):
        pass
