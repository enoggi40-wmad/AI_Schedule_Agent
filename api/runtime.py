"""Two process-wide things the API needs: one question to Ollama at a time, and no user text on the console."""
from contextlib import contextmanager
import functools
import os
import sys
import threading
import time

from agent import controller, model_call, talk, understand
from agent.model_call import check
from database import device_scope

MAX_TURNS = int(os.environ.get('TODO_AGENT_MAX_TURNS', '3'))  # one being answered and two waiting


class ServerBusy(Exception):
    pass


_turns = threading.BoundedSemaphore(MAX_TURNS)
_model = threading.Lock()


_listening = threading.BoundedSemaphore(int(os.environ.get('TODO_AGENT_MAX_SPEECH', '2')))  # one read, one waiting


@contextmanager
def listening():
    """A place in the queue for turning one recording into text."""
    if not _listening.acquire(blocking=False):
        raise ServerBusy
    try:
        yield
    finally:
        _listening.release()


@contextmanager
def chat_turn():
    """A place in the queue for one chat turn, taken before the turn changes anything.

    Refusing here, not at the model call, means a turn never stops halfway because others are waiting."""
    if not _turns.acquire(blocking=False):
        raise ServerBusy
    try:
        yield
    finally:
        _turns.release()


_warmed = 0.0


def warm_up():
    """The chat was opened: load the model, at most once in five minutes and never while it is answering."""
    global _warmed
    if time.monotonic() - _warmed < 300 or not _model.acquire(blocking=False):
        return
    try:
        _warmed = time.monotonic()
        model_call.warm_up()
    finally:
        _model.release()


def _one_at_a_time(call):
    @functools.wraps(call)
    def wrapped(*args, **options):
        with _model:
            check()  # stopped while waiting for someone else's answer
            return call(*args, **options)
    wrapped.queued = True
    return wrapped


class QuietStdout:
    """The agent print()s its answers for the CLI. While a device is active those lines hold what the user wrote,
    so they are dropped; everything else is printed as usual (no redirect_stdout, which would affect every thread)."""
    def __init__(self, stream):
        self._stream = stream

    def write(self, text):
        return len(text) if device_scope.active() else self._stream.write(text)

    def __getattr__(self, name):
        return getattr(self._stream, name)


def install():
    if not getattr(understand.ask_model, 'queued', False):
        understand.ask_model = _one_at_a_time(understand.ask_model)
        talk.ask_text = _one_at_a_time(talk.ask_text)
        # Both names: the controller compares them to know it is talking to the real model.
        controller.ollama_chat_v26 = controller._REAL_CLIENT = _one_at_a_time(controller.ollama_chat_v26)
    if not isinstance(sys.stdout, QuietStdout):
        sys.stdout = QuietStdout(sys.stdout)
