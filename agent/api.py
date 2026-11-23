"""Compatibility API: stable entry points for the original tests and Streamlit.

The implementation now lives in database/, services/, and agent/.
"""
from importlib import import_module

for _module_name in (
    'database.connection', 'services.legacy', 'services.calendar',
    'agent.readers', 'agent.actions', 'agent.controller',
):
    _module = import_module(_module_name)
    for _name, _value in vars(_module).items():
        if not _name.startswith('__'):
            globals()[_name] = _value
del _module_name, _module, _name, _value
