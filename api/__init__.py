"""Beta web API around the existing agent/ and services/ code, with a separate database per device.

Importing this package switches database.connection to API mode, so it must come before any agent import.
"""
import os
import sys

_loaded = sys.modules.get('database.connection')
if _loaded is not None and not _loaded.API_MODE:
    raise RuntimeError('api must be imported before agent, services and database.')
os.environ['TODO_AGENT_API'] = '1'
