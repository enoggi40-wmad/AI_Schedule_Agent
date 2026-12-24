export type State = '미진행' | '진행 중' | '완료';
export type Item = { title: string; progress: State };
export type Todo = {
  id: number; title: string; domain: string; domain_label: string; progress: State; deadline: string; deadline_time: string;
  location: string; project: string; content: string; notes: string; minutes: number; fixed: boolean; daily: boolean;
  items: Item[]; items_label: string; version: string;
};
export type Session = {
  id: number; todo_id: number; date: string; start_time: string; minutes: number; interval: string; location: string;
  fixed: boolean; done?: boolean;
};
export type Card = { todo: Todo; sessions: Session[]; travel_notes: string[]; label?: string; last_day?: boolean };
export type Day = {
  date: string; title: string; now: string; cards: Card[]; first: { todo_id: number; title: string; reason: string }[];
  first_empty: string; has_todos: boolean; overlaps: [number, number][];
};
export type Month = {
  start: string; end: string; sessions: (Session & { title: string; domain: string; done: boolean })[];
  deadlines: { id: number; title: string; domain: string; deadline: string }[];
};
export type CalendarDay = { date: string; title: string; cards: Card[]; ongoing: Card[]; overlaps: [number, number][] };
export type QuestTodo = Todo & { place: string; when: string; next_session: Session | null };
export type Quest = {
  todos: QuestTodo[]; urgent: { todo_id: number; tag: string; soon: boolean }[]; left: number; places: string[];
};
export type FreeTime = { time: string; interval: string };
/** What to choose from when a new schedule meets one that is already there. */
export type Overlap = {
  with: Session & { title: string }; can_split: boolean; travel: boolean; new_times: FreeTime[]; old_times: FreeTime[];
};
export type PlaceMap = { places: { name: string; left: number; total: number }[]; travel: { a: string; b: string; minutes: number }[] };
export type Result = {
  status: 'saved' | 'needs_approval' | 'cancelled' | 'undone' | 'overlap'; overlap?: Overlap; message?: string; can_undo?: boolean;
  proposal_id?: string; summary?: string;
};
export type ChatButton = { label: string; send: string; reason?: string | null };
export type ChatForm = {
  field: string; label: string; type: 'text' | 'textarea' | 'number' | 'date' | 'time' | 'choice';
  value: string | number | boolean | null; options?: ChatButton[];
};
export type Screen = { page: 'today' | 'calendar' | 'todo' | 'diary'; day: string | null; label?: string };
export type Controls = {
  turn_id: string; waiting_for_approval: boolean; buttons: ChatButton[]; form: ChatForm | null;
  detail_offer: number | null; can_undo: boolean; link: Screen | null;
};
export type Said = { role: 'user' | 'assistant'; text: string };
export type Answer = Controls & { status: string; message: string; goto: Screen | null };
export type ChatState = Controls & { log: Said[] };

/** Diary: every position and size is a part (0 to 1) of the page, so a page looks the same on every screen. */
export type StickerItem = { kind: 'sticker'; id: string; name: string; x: number; y: number; w: number; r: number };
export type TextItem = { kind: 'text'; id: string; text: string; color: string; x: number; y: number; size: number; r: number };
/** One line of the day's schedule as a sticker: only its place, look and colour ('' is the
 *  colour of its category). The words come from the DiaryLine with the same id. */
export type EventItem = {
  kind: 'event'; id: string; x: number; y: number; w: number; r: number;
  look: 'memo' | 'tape' | 'bubble' | 'text'; color: string; hidden: boolean;
};
/** One line: colour, thickness, highlighter or not, and x1, y1, x2, y2, … All lengths are in 1/2000 of the drawing's width. */
export type Stroke = { c: string; t: number; m: boolean; p: number[] };
/** `a` is height / width. */
export type DrawingItem = { kind: 'drawing'; id: string; x: number; y: number; w: number; a: number; r: number; strokes: Stroke[] };
export type DiaryItem = StickerItem | TextItem | EventItem | DrawingItem;
export type DiaryPage = { background: string; items: DiaryItem[] };
export type DiaryLine = { id: string; when: string; title: string; domain: string; done: boolean };
export type Diary = { date: string; title: string; version: number; page: DiaryPage | null; schedule: DiaryLine[] };
export type Picture = { id: string; name: string; file: string; dark: boolean };
export type Catalog = { stickers: Picture[]; backgrounds: Picture[] };
/** A browser that is connected to this schedule. Times are in seconds. */
export type Connection = { id: number; name: string; mine: boolean; created: number; seen: number };
export type DiaryMarks = { days: { day: string; sticker: string }[] };
