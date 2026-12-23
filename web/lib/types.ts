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
export type Screen = { page: 'today' | 'calendar' | 'todo'; day: string | null; label?: string };
export type Controls = {
  turn_id: string; waiting_for_approval: boolean; buttons: ChatButton[]; form: ChatForm | null;
  detail_offer: number | null; can_undo: boolean; link: Screen | null;
};
export type Said = { role: 'user' | 'assistant'; text: string };
export type Answer = Controls & { status: string; message: string; goto: Screen | null };
export type ChatState = Controls & { log: Said[] };
