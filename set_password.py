"""Ask for the app password once and save it to the git-ignored secrets.toml."""
from getpass import getpass
import json
from pathlib import Path
import sys
import tomllib

MIN_LENGTH = 12  # same as auth.MIN_LENGTH
TARGET = Path(__file__).resolve().parent / '.streamlit' / 'secrets.toml'


def save(password, target=TARGET):
    target.parent.mkdir(exist_ok=True)
    target.write_text(f'app_password = {json.dumps(password)}\n', encoding='utf-8')


def configured(target=TARGET):
    try:
        value = tomllib.loads(target.read_text(encoding='utf-8')).get('app_password')
    except (OSError, ValueError):
        return False
    return isinstance(value, str) and len(value) >= MIN_LENGTH


def main():
    if '--if-missing' in sys.argv and configured():
        return
    print('입력하는 글자는 화면에 보이지 않습니다.')
    if configured() and input('이미 설정되어 있습니다. 바꿀까요? (y/n) ').strip().lower() != 'y':
        return
    while True:
        password = getpass(f'새 비밀번호({MIN_LENGTH}자 이상): ')
        if len(password) < MIN_LENGTH:
            print('너무 짧습니다.')
        elif password != getpass('한 번 더: '):
            print('두 입력이 다릅니다.')
        else:
            save(password)
            print('저장했습니다.')
            return


if __name__ == '__main__':
    main()
