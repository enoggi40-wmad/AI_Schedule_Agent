"""Date labels for the Quest Log, using synthetic records only."""
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TODO_AGENT_DB_PATH=':memory:', TODO_AGENT_DEBUG='0')

from database.connection import db
from services.calendar import quest_date_label, quest_todos_with_dates


class QuestDates(unittest.TestCase):
    def test_date_labels(self):
        first, last = '2026-12-30', '2027-01-02'
        cases = [
            # Two runs on a single day, with an older plan and a later deadline.
            ([(first, '10:00', 30), (first, '12:00', 30)], [last], '', last, first),
            ([(last, '09:00', 60), (first, '14:00', 60)], [], '', '', f'{first} ~ {last}'),
            ([(first, '23:30', 60)], [], '', '', f'{first} ~ 2026-12-31'),
            ([(first, '23:30', 30)], [], '', '', first),
            ([], [first, last], '', '', f'예정 {first} ~ {last}'),
            ([], [first], '', '', f'예정 {first}'),
            ([], [], first, '', f'예정 {first}'),
            ([], [], first, last, f'예정 {first} · 마감 {last}'),
            ([], [], '', last, f'마감 {last}'),
            ([], [], None, None, '일정 미정'),
        ]
        with db:
            for tid, (sessions, planned, start, due, _) in enumerate(cases, 1):
                db.execute('INSERT INTO todo(id,title,schedule_date,deadline) VALUES(?,?,?,?)',
                           (tid, '같은 제목', start, due))
                db.executemany('INSERT INTO work_sessions(todo_id,work_date,start_time,minutes) VALUES(?,?,?,?)',
                               [(tid, *s) for s in sessions])
                db.executemany('INSERT INTO selected_pattern_dates(todo_id,work_date) VALUES(?,?)',
                               [(tid, day) for day in planned])
            db.execute("INSERT INTO todo(id,title,canceled) VALUES(99,'취소한 TODO',1)")
        db.execute('PRAGMA query_only=ON')
        try:
            rows = quest_todos_with_dates()
            self.assertEqual([r['id'] for r in rows], list(range(1, len(cases) + 1)))
            for row, case in zip(rows, cases):
                with self.subTest(todo_id=row['id']):
                    self.assertEqual(quest_date_label(row), case[-1])
        finally:
            db.execute('PRAGMA query_only=OFF')


if __name__ == '__main__':
    unittest.main(verbosity=2)
