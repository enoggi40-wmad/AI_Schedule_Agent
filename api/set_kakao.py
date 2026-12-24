"""Save the two Kakao keys on this computer: python -m api.set_kakao (Set_Kakao.bat). 'off' turns the feature off.

They go to data/kakao.json, which git ignores and only this Windows account may open. They are never shown.
"""
from getpass import getpass
import json
import os
import re
import secrets
import subprocess
import sys

import api  # noqa: F401
from api import kakao
from config import DATA_DIR


def _old():
    try:
        found = json.loads(kakao.KEYS.read_text(encoding='utf-8'))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def save(**values):
    """hash_key stays the same for good: with another one nobody would be found again."""
    found = {'hash_key': secrets.token_urlsafe(32), **_old(), **values}
    new = kakao.KEYS.with_name('kakao.json.new')
    new.unlink(missing_ok=True)
    new.touch()
    if os.name == 'nt':  # closed to others before anything is written into it
        user = subprocess.run(['whoami'], capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run(['icacls', str(new), '/inheritance:r', '/grant:r', f'{user}:F'], capture_output=True, check=True)
    else:
        new.chmod(0o600)
    new.write_text(json.dumps(found), encoding='utf-8')
    os.replace(new, kakao.KEYS)


def copied():
    """What was copied last: pasting into a hidden question does not work in every window."""
    try:
        return subprocess.run(['powershell', '-NoProfile', '-Command', 'Get-Clipboard -Raw'], capture_output=True, text=True,
                              errors='replace', timeout=20, stdin=subprocess.DEVNULL).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def clean(text):
    """Without what a copy or a paste adds: control and invisible characters, spaces and quotes around it."""
    return re.sub(r'\x1b\[20[01]~|[\x00-\x1f\x7f\u200b-\u200f\u2060\ufeff]', '', text).strip().strip('"\'').strip()


def forget(value):
    """Take the secret off the clipboard, unless something else was copied meanwhile."""
    if clean(copied()) == value:
        subprocess.run(['powershell', '-NoProfile', '-Command', 'Set-Clipboard -Value $null'], capture_output=True, timeout=20, stdin=subprocess.DEVNULL)


def ask(label, other=None):
    while True:
        typed = getpass(f'{label}를 복사한 다음, 여기서 Enter만 눌러 주세요: ' if label.endswith('키') else f'{label}을 복사한 다음, 여기서 Enter만 눌러 주세요: ')
        value = clean(typed) or clean(copied())
        if value == other:
            print('  앞에서 넣은 REST API 키와 같아요. 이번에는 클라이언트 시크릿 옆의 복사 버튼을 눌러 주세요.')
        elif re.fullmatch(r'[A-Za-z0-9_-]{16,100}', value):
            print(f'  {len(value)}글자를 받았어요.')
            return value
        else:
            why = ('복사한 것이 없어요.' if not value else '키가 아니라 주소가 복사돼 있어요.' if '://' in value
                   else f'복사한 것이 키 모양이 아니에요({len(value)}글자).')
            print(f'  {why} 카카오 화면에서 키 옆의 복사 버튼을 누르고, 바로 여기로 와서 Enter를 눌러 주세요.')


def main():
    if sys.argv[1:] == ['off']:
        if _old():
            save(on=False)
        print('카카오 연결을 껐어요. 일정은 그대로예요.')
        return
    try:
        host = (DATA_DIR / 'public_host.txt').read_text(encoding='ascii').splitlines()[0]
    except (OSError, ValueError, IndexError):
        host = ''
    print('카카오에 등록할 리다이렉트 URI:')
    print('  ' + (kakao.redirect_uri(host) or '아직 밖에서 여는 주소가 없어요.'))
    print()
    print('붙여넣지 않아도 돼요. 복사만 하면 제가 읽어요. 키는 화면에 보이지 않아요.')
    rest = ask('REST API 키')
    secret = ask('클라이언트 시크릿', rest)
    save(on=True, rest_api_key=rest, client_secret=secret)
    forget(secret)
    print('저장했어요. 베타 화면에서 F5를 누르면 [카카오 연결하기]가 보여요.')


if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print('\n그만뒀어요. 바뀐 것은 없어요.')
