// Days are 'YYYY-MM-DD' strings in Korean time; the arithmetic is done in UTC so no time zone can shift them.
const at = (day: string) => new Date(day + 'T00:00:00Z');
const text = (value: Date) => value.toISOString().slice(0, 10);

export function addDays(day: string, count: number) {
  const value = at(day);
  value.setUTCDate(value.getUTCDate() + count);
  return text(value);
}

export function addMonths(day: string, count: number) {
  const value = at(day.slice(0, 7) + '-01');
  value.setUTCMonth(value.getUTCMonth() + count);
  return text(value);
}

export const today = () => text(new Date(Date.now() + 9 * 3600_000));

/** The days of a month with leading and trailing blanks, Monday first. */
export function monthGrid(month: string) {
  const first = month.slice(0, 7) + '-01';
  const last = addDays(addMonths(first, 1), -1);
  const cells: (string | null)[] = Array((at(first).getUTCDay() + 6) % 7).fill(null);
  for (let day = first; day <= last; day = addDays(day, 1)) cells.push(day);
  while (cells.length % 7) cells.push(null);
  return { first, last, cells };
}

const clock = (value: string) => new Date(value + (value.length === 16 ? ':00Z' : 'Z')).getTime();

/** Minutes from `now` to the start and the end of a session. */
export function untilSession(now: string, session: { date: string; start_time: string; minutes: number }) {
  const start = (clock(`${session.date}T${session.start_time}`) - clock(now.slice(0, 16))) / 60_000;
  return { start, end: start + session.minutes };
}

export function length(minutes: number) {
  const total = Math.max(1, Math.round(minutes));
  const hours = Math.floor(total / 60);
  const rest = total % 60;
  return [hours && `${hours}시간`, rest && `${rest}분`].filter(Boolean).join(' ');
}
