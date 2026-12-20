"""Start what the server needs (Tailscale, Ollama). Every step is optional and never blocks the app."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.request import urlopen

from config import HTTPS_PORT, INSTANCE, PORT


def find(name, *fallbacks):
    return shutil.which(name) or next((p for p in fallbacks if Path(p).exists()), None)


def run(*args, timeout=15):
    try:
        return subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace',
                              timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None


def state(exe):
    result = run(exe, 'status', '--json')
    try:
        return json.loads(result.stdout).get('BackendState', '')
    except (AttributeError, ValueError):
        return ''


def tailscale():
    folder = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Tailscale'
    exe = find('tailscale', str(folder / 'tailscale.exe'))
    if not exe:
        print('[안내] Tailscale이 없어 다른 기기 접속 설정을 건너뜁니다.')
        return
    gui = folder / 'tailscale-ipn.exe'
    if state(exe) != 'Running' and gui.exists():
        subprocess.Popen([str(gui)])
        for _ in range(10):
            time.sleep(2)
            if state(exe) in ('Running', 'NeedsLogin'):
                break
    if state(exe) == 'Stopped':
        run(exe, 'up', timeout=25)  # no flags: with any flag, up refuses non-default settings such as hostname
    current = state(exe)
    if current != 'Running':
        print('[확인 필요] Tailscale이 연결되지 않았습니다. 작업 표시줄의 Tailscale 아이콘에서 로그인해 주세요.'
              if current == 'NeedsLogin' else f'[확인 필요] Tailscale 상태: {current or "응답 없음"}')
        return
    # Funnel is public, so it is turned on only when the login gate has a password.
    # 12-18: the junior's app has no password by 우진님's decision (no login screen until 종강), so it is not gated.
    from set_password import configured
    if not INSTANCE and not configured():
        print('[확인 필요] 비밀번호가 없어 Funnel을 켜지 않습니다.')
        return
    try:
        # 12-18: the other person's app gets its own public port (…ts.net:8443); 우진님's stays on 443.
        command = [exe, 'funnel', '--bg', str(PORT)] if HTTPS_PORT == 443 else \
            [exe, 'funnel', '--bg', f'--https={HTTPS_PORT}', str(PORT)]
        result = subprocess.run(command, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=25, stdin=subprocess.DEVNULL)
        output, ok = result.stdout + result.stderr, result.returncode == 0
    except subprocess.TimeoutExpired as exc:  # waits for the account owner to enable Funnel
        output, ok = (exc.stdout or b'').decode('utf-8', 'replace') + (exc.stderr or b'').decode('utf-8', 'replace'), False
    if ok:
        print('[OK] Funnel 켜짐 (주소 끝 :8443)' if INSTANCE else '[OK] Funnel 켜짐 (인터넷에서 비밀번호로 접속)')
    else:
        print('[확인 필요] Funnel을 켜지 못했습니다. 아래에 링크가 있으면 열어 허용한 뒤 다시 실행해 주세요.')
        print(output.strip())


def ollama_up():
    try:
        urlopen('http://127.0.0.1:11434/api/tags', timeout=3).close()
        return True
    except OSError:
        return False


def ollama():
    if ollama_up():
        print('[OK] Ollama 실행 중')
        return
    exe = find('ollama', str(Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs/Ollama/ollama.exe'))
    if not exe:
        print('[안내] Ollama가 없어 AI 채팅을 쓸 수 없습니다.')
        return
    subprocess.Popen([exe, 'serve'], creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(10):
        time.sleep(2)
        if ollama_up():
            print('[OK] Ollama를 시작했습니다.')
            return
    print('[확인 필요] Ollama가 응답하지 않습니다.')


if __name__ == '__main__':
    tailscale()
    ollama()
