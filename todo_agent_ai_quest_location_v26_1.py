"""v26.1 import compatibility shim; see agent/api.py for the public facade."""
from agent.api import *
from agent import api as _api
for _name, _value in vars(_api).items():
    if not _name.startswith('__'):
        globals()[_name] = _value
del _api, _name, _value
