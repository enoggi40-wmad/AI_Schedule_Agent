"""python -m api: this computer only (127.0.0.1), one process (chat memory and undo live in it)."""
import os

import uvicorn

from api import backup

if __name__ == '__main__':
    backup.start()
    uvicorn.run('api.main:app', host='127.0.0.1', port=int(os.environ.get('TODO_AGENT_API_PORT', '8600')), workers=1,
                access_log=False)  # a refused visitor is not an error, and the window stays readable
