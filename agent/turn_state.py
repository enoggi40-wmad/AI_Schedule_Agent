"""Global intent boundary for conversation state. It never reads or writes SQLite."""

from dataclasses import dataclass
from enum import Enum
import re

from agent.readers import NO_WORDS, YES_WORDS


class Intent(Enum):
    UNKNOWN = 'unknown'
    APPROVE = 'approve'
    CANCEL = 'cancel'
    READ = 'read'
    CREATE = 'create'
    DELETE = 'delete'
    UPDATE = 'update'
    REVISE = 'revise'
    UNRELATED = 'unrelated'
    AMBIGUOUS = 'ambiguous'
    COMPOUND = 'compound'


@dataclass(frozen=True)
class TurnDecision:
    intent: Intent
    correction: bool = False


NAMED_RENAME = re.compile(
    r'(?P<target>.+?)(?:의)?\s+(?:제목|이름)(?:을|를|은|는)?\s+(?P<value>.+?)\s*(?:으로|로)\s*'
    r'(?:바꿔|변경|수정|고쳐)(?:\s*(?:해|부탁해))?(?:\s*(?:줘|주세요))?[.!?]?', re.I)


def classify_turn(raw, *, awaiting_title=False):
    norm = raw.strip().lower().rstrip('.!')
    if norm in YES_WORDS:
        return TurnDecision(Intent.APPROVE)
    if norm in NO_WORDS or re.fullmatch(
            r'(?:아니(?:요)?\s*[,，]?\s*|그거\s*)?(?:취소해(?:줘)?|취소|삭제하지\s*마|승인\s*안\s*할게\s*[.,]?\s*취소해(?:줘)?)', norm):
        return TurnDecision(Intent.CANCEL)
    text = re.sub(r'"[^"]*"|“[^”]*”|\'[^\']*\'|‘[^’]*’', ' 이름값 ', norm)
    if re.fullmatch(r'(?:(?:아니|잠깐|방금)\s*[,，]?\s*)?(?:방금\s*)?(?:삭제|수정|등록|이동|변경)'
                    r'(?:\s*(?:요청|제안))?(?:은|는|을|를)?\s*'
                    r'(?:안\s*할게(?:요)?[.! ,，]+)?취소(?:해\s*(?:줘|주세요))?', text):
        return TurnDecision(Intent.CANCEL)
    if re.search(r'취소\s*(?:하고|할래|할게|해\s*줘)', text) and re.search(
            r'아까|방금|이전|그거|말한\s*거|제안|요청', text):
        return TurnDecision(Intent.CANCEL, True)
    if re.fullmatch(r'(?:그거|그것|다른\s*(?:거|것)|몰라(?:요)?|잘\s*모르겠(?:어|어요)|글쎄(?:요)?)[?.!]?', text):
        return TurnDecision(Intent.AMBIGUOUS)
    correction = re.search(r'(?:말고|대신|(?:게|건|것이)\s*아니라)\s+(.+)', text)
    rejection_prefix = re.match(r'^아니(?:요)?\s*[,，]\s*', text)
    if correction:
        text = correction.group(1)
    elif rejection_prefix:
        text = text[rejection_prefix.end():]
    corrected = bool(correction or rejection_prefix)
    if NAMED_RENAME.fullmatch(raw) and not corrected:
        return TurnDecision(Intent.UPDATE)
    if awaiting_title and not corrected:
        # A noun phrase can contain an action noun. An imperative or a terminal
        # command still opens a new operation while the title slot is active.
        if not re.search(r'(?:해|줘|주세요|할래|할게|싶어|보여|알려|옮겨|지워|바꿔|'
                         r'삭제|등록|추가|수정|조회|취소|완료|목록)[?.!]*$', text):
            return TurnDecision(Intent.UNKNOWN)
    if re.search(r'시발|씨발|짜증나|답답해|왜\s*자꾸|점심\s*메뉴', text):
        return TurnDecision(Intent.UNRELATED)
    delete = re.search(r'삭제(?!\s*하지)|지워|지우(?:기|려|고)|없애', text)
    create = re.search(r'추가|등록|넣어|만들어|잡아', text)
    update = re.search(r'수정|변경|편집|바꾸|바꿔|옮겨|옮기|옮길|미뤄|미루|앞당겨|늦춰|완료\s*처리|취소\s*상태', text)
    read = re.search(r'보여|알려|조회|몇\s*(?:개|시)|언제\s*시작|검색|찾아|열어|있니', text)
    joined = re.search(
        r'(?:삭제하|지우|없애|보여\s*주|조회하|미루|옮기|변경하|수정하|등록하|추가하)(?:고|면서|고\s*나서)\s+|'
        r'(?:한\s*뒤|한\s*다음|그\s*후|그리고)\s+', text)
    if (joined and any((delete, create, update, read))
            and re.search(r'삭제|지워|지우|없애|등록|추가|넣어|만들어|잡아|'
                          r'수정|변경|바꿔|옮겨|미뤄|보여|조회|알려', text[joined.end():])):
        return TurnDecision(Intent.COMPOUND)
    if read and re.search(r'(?:보여|알려|조회|검색|찾아|열어)(?:\s*(?:해)?\s*(?:줘|주세요))?[?.!]?$', text):
        if not any(match and match.start() > read.start() for match in (delete, create, update)):
            return TurnDecision(Intent.READ, corrected)
    if delete:
        return TurnDecision(Intent.DELETE, corrected)
    if not create and (update or re.search(r'(?:으로|로)\s*해\s*줘', text)) and re.search(
            r'제목|이름|분류|영역|카테고리|날짜|시각|시간|소요|class study|careers|lifestyle|relationship', text) and not re.search(
            r'TODO\s*ID|회차|(?:그\s+.+?(?:을|를))|일정을\s*(?:옮겨|미뤄)', text, re.I):
        return TurnDecision(Intent.REVISE, corrected)
    if create and (correction or not re.fullmatch(r'(?:등록|저장|추가)\s*(?:해)?\s*(?:줘|주세요)?', text)):
        return TurnDecision(Intent.CREATE, corrected)
    if update:
        return TurnDecision(Intent.UPDATE, corrected)
    if read:
        return TurnDecision(Intent.READ, corrected)
    return TurnDecision(Intent.UNKNOWN, corrected)


def active_operation(ctx):
    if ctx.pending:
        action = ctx.pending['action']
        if action.startswith('create'):
            return Intent.CREATE
        if action.startswith('delete'):
            return Intent.DELETE
        return Intent.UPDATE
    if ctx.title_edit_draft or ctx.bulk_edit_draft or ctx.session_move_draft or ctx.field_edit_draft or ctx.detail_selection:
        return Intent.UPDATE
    if ctx.draft or ctx.repeat_draft or ctx.calendar_draft:
        return Intent.CREATE
    if ctx.delete_target_draft:
        return Intent.DELETE
    return None


def clear_work(ctx):
    ctx.pending = ctx.draft = ctx.repeat_draft = ctx.calendar_draft = None
    ctx.title_edit_draft = ctx.bulk_edit_draft = ctx.registration_question = None
    ctx.session_move_draft = None
    ctx.field_edit_draft = ctx.read_draft = None
    ctx.detail_selection = None
    ctx.draft_question = ''
    ctx.delete_target_draft = None
    ctx.approval_reconfirm = False
    ctx.understand_draft = None
    ctx.slot_draft = None


def tool_matches_intent(name, intent):
    if name.startswith('create'):
        operation = Intent.CREATE
    elif name.startswith('delete'):
        operation = Intent.DELETE
    elif name.startswith(('update', 'reschedule', 'complete', 'cancel')):
        operation = Intent.UPDATE
    else:
        return True
    return intent in {Intent.UNKNOWN, Intent.REVISE, operation}
