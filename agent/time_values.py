"""Strict parsers for standalone schedule field values."""

import re
from datetime import datetime, timedelta


_HOURS = {'한': 1, '두': 2, '세': 3, '네': 4, '다섯': 5, '여섯': 6,
          '일곱': 7, '여덟': 8, '아홉': 9, '열': 10, '열한': 11, '열두': 12}
HOUR_NUMBER = r'(?:\d+|열한|열두|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)'
_DIGITS = '일이삼사오육칠팔구'
_SPOKEN_MINUTES = rf'(?:[{_DIGITS}]?십[{_DIGITS}]?|[{_DIGITS}])'
MINUTE_NUMBER = rf'(?:\d+|(?<![가-힣]){_SPOKEN_MINUTES})'
_DURATION = re.compile(
    rf'(?:(?P<hour>{HOUR_NUMBER})\s*시간(?:\s*(?:(?P<minute>{MINUTE_NUMBER})\s*분|(?P<half>반)))?'
    rf'|(?P<minutes>{MINUTE_NUMBER})\s*분|(?P<half_hour>반)\s*시간)')
_RELATIVE = re.compile(r'(?P<amount>.+?)\s*(?:만큼|만)?\s*(?P<direction>늘려|줄여|더\s*길게|더\s*짧게)')
_SHIFT = re.compile(r'(?P<amount>.+?)\s*(?P<direction>뒤로\s*미뤄|미뤄|늦춰|앞으로\s*당겨|앞당겨|당겨)')


def duration_minutes(text):
    match = _DURATION.fullmatch(text.strip())
    if not match:
        return None
    hour = match['hour']
    hours = (int(hour) if hour.isdecimal() else _HOURS[hour]) if hour else 0
    minutes = match['minute'] or match['minutes'] or '0'
    if minutes.isdecimal():
        count = int(minutes)
    elif '십' in minutes:
        tens, units = minutes.split('십')
        count = 10 * (_DIGITS.index(tens) + 1 if tens else 1) + (_DIGITS.index(units) + 1 if units else 0)
    else:
        count = _DIGITS.index(minutes) + 1
    return hours * 60 + count + 30 * bool(
        match['half'] or match['half_hour'])


def extract_duration(text):
    match = _DURATION.search(text)
    return duration_minutes(match[0]) if match else None


def duration_change(text, current):
    if re.fullmatch(r'(?:기존(?:의)?\s*)?(?:두|2)\s*배', text):
        return current * 2
    relative = _RELATIVE.fullmatch(text)
    if relative:
        amount = duration_minutes(relative['amount'])
        if amount is None:
            return None
        shorter = re.search(r'줄여|짧게', relative['direction'])
        return current - amount if shorter else current + amount
    if '에서' in text:
        source, text = text.split('에서', 1)
        if duration_minutes(source) != current:
            return None
    return duration_minutes(text)


def clock_value(text):
    if text in {'정오', '자정'}:
        return {'정오': '12:00', '자정': '00:00'}[text]
    colon = re.fullmatch(r'(\d{1,2})\s*:\s*(\d{2})', text)
    korean = re.fullmatch(
        rf'(?:(오전|오후|아침|저녁|밤|낮)\s*)?({HOUR_NUMBER})\s*시(?:\s*(?:(\d+)\s*분|(반)))?', text)
    if colon:
        hour, minute = map(int, colon.groups())
    elif korean:
        period, hours, minutes, half = korean.groups()
        hour = int(hours) if hours.isdecimal() else _HOURS[hours]
        minute = 30 if half else int(minutes or 0)
        if period:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if period in {'오후', '저녁', '밤', '낮'} else 0)
        elif 1 <= hour <= 12:
            return None
    else:
        return None
    return f'{hour:02d}:{minute:02d}' if hour < 24 and minute < 60 else None


def shifted_start(text, date, clock):
    shift = _SHIFT.fullmatch(text)
    if shift:
        amount = duration_minutes(shift['amount'])
        if amount is not None and 0 < amount <= 10080:
            earlier = '당겨' in shift['direction']
            return datetime.fromisoformat(f'{date}T{clock}') + timedelta(minutes=-amount if earlier else amount)
    return None
