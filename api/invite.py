"""Invites, on this computer only (Invite.bat).

python -m api.invite                 users and open invites
python -m api.invite tester [메모]    a link that starts a new, empty user (7 days, once)
python -m api.invite phone 번호       a link into an existing user's data, for when every browser was lost (10 minutes, once)
python -m api.invite revoke 번호      take an unused invite back
"""
from datetime import datetime
import os
import sys

import api  # noqa: F401
from api import access
from config import DATA_DIR


def address():
    """The public address, once it is set up; until then the links work on this computer only."""
    path = DATA_DIR / 'public_host.txt'
    host = path.read_text(encoding='utf-8').strip() if path.is_file() else ''
    return f'https://{host}' if host else os.environ.get('BETA_LOCAL', 'http://127.0.0.1:8601')


def main(args):
    when = lambda seconds: datetime.fromtimestamp(seconds).strftime('%m-%d %H:%M')
    match args:
        case []:
            for number, user in enumerate(access.users(), 1):
                print(f"사용자 {number}: 연결된 브라우저 {user['browsers']}개, 마지막 사용 {when(user['seen'])}")
            for one in access.open_invites():
                print(f"안 쓴 초대 {one['id']}: {'폰 연결' if one['kind'] == 'phone' else '테스터'} {one['note']} ({when(one['expires'])}까지)")
        case ['tester', *note]:
            print(f"한 번만 쓸 수 있는 링크예요. 7일 안에 열어야 해요.\n{address()}/#i={access.invite(note=' '.join(note))}")
        case ['phone', number] if number.isdecimal() and 0 < int(number) <= len(access.users()):
            print(f"사용자 {number}의 일정에 연결돼요. 10분 안에 한 번만 쓸 수 있어요.\n"
                  f"{address()}/#i={access.invite(access.users()[int(number) - 1]['folder'])}")
        case ['revoke', number] if number.isdecimal():
            print('초대를 취소했어요.' if access.revoke(int(number)) else '그 번호의 안 쓴 초대가 없어요.')
        case _:
            print(__doc__)
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
