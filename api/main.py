"""The beta's web API. Start it with Start_Api.bat (or python -m api) and try it at http://127.0.0.1:8600/docs.

Every call except /health, POST /redeem and /kakao/ready, start and finish (for a browser that lost its connection)
needs the token of a connected browser: Authorization: Bearer <token>.
Endpoints are plain def functions: FastAPI runs each in a worker thread, and the device is made active inside that
same thread (one set in a dependency would be lost, because a dependency runs in a copy of the context).
Place names and sentences travel in the request body, not in the address, so they do not end up in access logs.
"""
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import api  # noqa: F401  (switches the database code to API mode; must stay first)
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agent.readers import AgentError
from agent.model_call import Unavailable
from api import access, chat, devices, kakao, runtime, screens
from services import diary, places, speech
from services.plain_text import plain


@asynccontextmanager
async def lifespan(_app):
    runtime.install()
    yield
    devices.close_all()


app = FastAPI(title='AI 일정 베타 API', version='0.1', lifespan=lifespan)
# Only this computer for now: also stops another website from reaching the API under its own name.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])
_bearer = HTTPBearer(auto_error=False, description='POST /redeem이 준 token')


def current_device(sent: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> devices.Device:
    return current_browser(sent)[0]


def current_browser(sent: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]):
    """The device, and which of its browsers is asking."""
    device, connection = devices.find(sent.credentials if sent else None)
    access.requests.count(device.store.folder.name)
    return device, connection


Browser = Annotated[tuple[devices.Device, int], Depends(current_browser)]
Current = Annotated[devices.Device, Depends(current_device)]


def _error(status, message, **headers):
    return JSONResponse({'detail': message}, status, headers=headers)


@app.exception_handler(devices.UnknownDevice)
async def _unknown(_request, _exc):
    return _error(401, '등록되지 않은 기기예요.', **{'WWW-Authenticate': 'Bearer'})


@app.exception_handler(devices.TooManyDevices)
async def _full(_request, _exc):
    return _error(403, '지금은 새 기기를 더 받을 수 없어요.')


@app.exception_handler(access.BadInvite)
async def _bad_invite(_request, _exc):
    return _error(403, '쓸 수 없는 초대 링크예요. 이미 썼거나 시간이 지났을 수 있어요. 새 링크를 받아 주세요.')


@app.exception_handler(access.TooOften)
async def _too_often(_request, _exc):
    return _error(429, '너무 자주 요청했어요. 잠시 뒤 다시 해 주세요.', **{'Retry-After': '60'})


@app.exception_handler(kakao.Off)
async def _no_kakao(_request, _exc):
    return _error(404, '카카오 연결은 아직 준비되지 않았어요.')


@app.exception_handler(devices.DeviceBusy)
async def _device_busy(_request, _exc):
    return _error(409, '앞의 요청을 아직 처리하고 있어요. 잠시 뒤 다시 해 주세요.')


@app.exception_handler(runtime.ServerBusy)
async def _server_busy(_request, _exc):
    return _error(503, '지금 다른 사람들의 질문에 답하고 있어요. 잠시 뒤 다시 보내 주세요.', **{'Retry-After': '10'})


@app.exception_handler(Unavailable)
async def _no_model(_request, _exc):
    return _error(503, 'AI가 지금 답하지 못하고 있어요. 잠시 뒤 다시 보내 주세요.', **{'Retry-After': '10'})


@app.exception_handler(chat.StaleButton)
@app.exception_handler(screens.Changed)
async def _changed(_request, _exc):
    return _error(409, '그 사이 내용이 바뀌었어요. 지금 내용을 다시 확인해 주세요.')


@app.exception_handler(diary.Conflict)
async def _page_changed(_request, _exc):
    return _error(409, '다른 창에서 이 페이지를 바꿨어요.')


@app.exception_handler(AgentError)
async def _refused(_request, exc):
    return _error(400, plain(str(exc)))


class Body(BaseModel):
    model_config = ConfigDict(extra='forbid')


Name = Annotated[str, Field(max_length=100)]
Minutes = Annotated[int, Field(ge=1, le=1440)]
State = Literal['미진행', '진행 중', '완료']


class ChatIn(Body):
    text: str = Field(max_length=1000)
    turn_id: str | None = Field(None, description='버튼이나 입력 칸으로 답할 때, 그 답에 있던 turn_id')
    form_value: bool = Field(False, description='정정 화면의 입력 칸(form)에서 고른 값이면 true')
    shown_day: str | None = Field(None, description='지금 화면에 보이는 날짜 (YYYY-MM-DD)')
    send_id: str | None = Field(None, max_length=40, description='같은 문장을 다시 보낼 때 같은 값. 이미 처리했으면 그 답을 그대로 줘요')


class DetailsIn(Body):
    todo_id: int
    items: list[Name] = Field([], max_length=50)
    notes: str = Field('', max_length=5000)


class Item(Body):
    title: str = Field(max_length=200)
    progress: State = '미진행'


class TodoIn(Body):
    title: str = Field(max_length=200)
    domain: str = 'Lifestyle'
    date: str = ''
    start_time: str = ''
    minutes: Minutes | None = None
    deadline: str = ''
    deadline_time: str = ''
    location: Name = ''
    project: Name = ''
    content: str = Field('', max_length=1000)
    fixed: bool = False
    overlap: Literal['', 'keep', 'split', 'move'] = Field('', description='겹칠 때 고른 답. 비우면 고를 것을 돌려준다')
    overlap_with: int | None = Field(None, description='그 답이 말하는 기존 일정의 id')
    move_to: str = Field('', description="overlap='move'일 때 기존 일정의 새 시작 시각")


class TodoEdit(Body):
    """Only the fields that are sent change."""
    title: str = Field('', max_length=200)
    domain: str = ''
    progress: State = '미진행'
    deadline: str = ''
    deadline_time: str = ''
    location: Name = ''
    project: Name = ''
    content: str = Field('', max_length=1000)
    minutes: Minutes = 60
    fixed: bool = False
    items: list[Item] | None = Field(None, max_length=50)
    notes: str | None = Field(None, max_length=5000)
    version: str | None = None


class Tick(Body):
    index: int = Field(ge=0)
    title: str
    done: bool


class SessionIn(Body):
    date: str
    start_time: str
    minutes: Minutes
    location: Name = ''
    fixed: bool = False
    version: str | None = None


class SessionEdit(Body):
    date: str = ''
    start_time: str = ''
    minutes: Minutes = 60
    location: Name = ''
    fixed: bool = False
    version: str | None = None


class Period(Body):
    start: str
    end: str
    version: str | None = None


class Decision(Body):
    approve: bool


class PlaceIn(Body):
    name: Name


class PlaceRename(Body):
    name: Name
    new_name: Name


class PlaceMove(Body):
    name: Name
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)


class TravelIn(Body):
    a: Name
    b: Name
    minutes: int = Field(ge=0, le=1440, description='0이면 지워요')


Part = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]  # of the page's width or height
Turn = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
ItemId = Annotated[str, Field(pattern=r'^[a-z0-9]{1,16}$')]


class StickerItem(Body):
    kind: Literal['sticker']
    id: ItemId
    name: str = Field(pattern=r'^[a-z0-9-]{1,40}$')
    x: Part
    y: Part
    w: float = Field(ge=0.05, le=1.5, allow_inf_nan=False)
    r: Turn = 0


class TextItem(Body):
    kind: Literal['text']
    id: ItemId
    text: str = Field(min_length=1, max_length=300)
    color: str = Field(pattern=r'^#[0-9a-f]{6}$')
    x: Part
    y: Part
    size: float = Field(ge=0.02, le=0.3, allow_inf_nan=False)
    r: Turn = 0


class EventItem(Body):
    """Where one line of the day's schedule sits on the page. Its words always come from the schedule itself."""
    kind: Literal['event']
    id: str = Field(pattern=r'^[st][0-9]{1,15}$')
    x: Part
    y: Part
    w: float = Field(ge=0.2, le=0.95, allow_inf_nan=False)
    r: Turn = 0
    look: Literal['memo', 'tape', 'bubble', 'text'] = 'memo'
    color: str = Field('', pattern=r'^(#[0-9a-f]{6})?$', description='비우면 분류 색')
    hidden: bool = Field(False, description='페이지에서만 떼어 둠. 일정은 그대로예요')


class Stroke(Body):
    """One line of a drawing. p: x1, y1, x2, y2, … in 1/2000 of the drawing's width."""
    c: str = Field(pattern=r'^#[0-9a-f]{6}$')
    t: int = Field(ge=1, le=2500, description='굵기')
    m: bool = Field(False, description='형광펜')
    p: list[Annotated[int, Field(ge=-100, le=20_000)]] = Field(min_length=2, max_length=1200)


class DrawingItem(Body):
    kind: Literal['drawing']
    id: ItemId
    x: Part
    y: Part
    w: float = Field(ge=0.01, le=2, allow_inf_nan=False)
    a: float = Field(ge=0.1, le=10, allow_inf_nan=False, description='높이 / 너비')
    r: Turn = 0
    strokes: list[Stroke] = Field(min_length=1, max_length=400)


class PageIn(Body):
    background: str = Field(max_length=40)
    items: list[Annotated[StickerItem | TextItem | EventItem | DrawingItem, Field(discriminator='kind')]] = Field(max_length=140)


class DiaryIn(Body):
    version: int = Field(ge=0, description='마지막으로 읽은 version. 새 페이지는 0')
    page: PageIn


def _run(device, work, *args):
    with device.active():
        try:
            return work(*args)
        except LookupError as exc:
            if type(exc) is not LookupError:  # a KeyError or IndexError is a bug, not a missing row
                raise
            raise HTTPException(404, '찾지 못했어요. 이미 지워졌을 수 있어요.') from exc


@app.get('/health', tags=['기기'])
def health():
    return {'ok': True}


class RedeemIn(Body):
    code: str = Field(max_length=100)
    name: str = Field('브라우저', min_length=1, max_length=40)
    address: str = Field('', max_length=60, description='화면 서버가 본 접속 주소. 틀린 코드를 세는 데만 써요')


@app.post('/redeem', status_code=201, tags=['기기'])
def redeem(body: RedeemIn):
    """초대 코드를 token으로 바꿔요. 코드는 한 번만 쓸 수 있고, token은 이때 한 번만 보여 줘요."""
    return JSONResponse({'token': access.redeem(body.code, body.name, body.address)}, 201, headers={'Cache-Control': 'no-store'})


@app.get('/me', tags=['기기'])
def me(_browser: Browser):
    return {'ok': True}


@app.post('/invites', status_code=201, tags=['기기'])
def phone_invite(browser: Browser):
    """같은 일정에 다른 기기를 연결하는 코드. 10분 안에 한 번만 쓸 수 있고, 새로 만들면 전 코드는 못 써요."""
    code = access.invite(browser[0].store.folder.name)
    return JSONResponse({'code': code, 'seconds': access.PHONE_SECONDS}, 201, headers={'Cache-Control': 'no-store'})


@app.get('/connections', tags=['기기'])
def connections(browser: Browser):
    return {'connections': access.connections(browser[0].store.folder.name, browser[1])}


@app.delete('/connections/{connection_id}', tags=['기기'])
def disconnect(connection_id: int, browser: Browser):
    if connection_id == browser[1]:
        raise HTTPException(400, '지금 쓰는 기기는 여기서 끊을 수 없어요.')
    return _run(browser[0], lambda: access.disconnect(browser[0].store.folder.name, connection_id) or {'ok': True})


def maybe_browser(sent: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]):
    """(folder, connection id), or None for a browser that is not connected."""
    try:
        device, connection = current_browser(sent)
    except devices.UnknownDevice:
        return None
    return device.store.folder.name, connection


Maybe = Annotated[tuple[str, int] | None, Depends(maybe_browser)]


class KakaoStart(Body):
    find: bool = Field(False, description='연결이 끊긴 브라우저에서 내 일정을 찾을 때 true')
    address: str = Field('', max_length=60)


class KakaoChange(Body):
    nonce: str = Field('', max_length=200)
    name: str = Field('브라우저', min_length=1, max_length=40)


class KakaoFinish(KakaoChange):
    state: str = Field('', max_length=200)
    code: str = Field('', max_length=2000)
    error: str = Field('', max_length=200)


def _secret(**content):
    return JSONResponse(content, headers={'Cache-Control': 'no-store'})


@app.get('/kakao/ready', tags=['카카오'])
def kakao_ready():
    return {'on': kakao.ready()}


@app.get('/kakao', tags=['카카오'])
def kakao_state(browser: Browser):
    return {'on': kakao.ready(), 'since': kakao.since(browser[0].store.folder.name)}


@app.post('/kakao/start', tags=['카카오'])
def kakao_start(body: KakaoStart, browser: Maybe):
    if not browser and not body.find:
        raise devices.UnknownDevice
    url, nonce = kakao.start(body.address, None if body.find else browser)
    return _secret(url=url, nonce=nonce)


@app.post('/kakao/finish', tags=['카카오'])
def kakao_finish(body: KakaoFinish, browser: Maybe):
    result, token = kakao.finish(body.state, body.nonce, body.code, body.error, body.name, browser)
    return _secret(result=result, token=token)


@app.post('/kakao/change', tags=['카카오'])
def kakao_change(body: KakaoChange, browser: Browser):
    """카카오 계정에 연결된 다른 일정으로 이 브라우저를 바꿔요. 지금 일정은 지우지 않아요."""
    token = kakao.change(body.nonce, body.name, (browser[0].store.folder.name, browser[1]))
    if not token:
        raise HTTPException(409, '시간이 지났어요. [카카오 연결하기]를 다시 눌러 주세요.')
    return _secret(token=token)


@app.delete('/kakao', tags=['카카오'])
def kakao_unlink(browser: Browser):
    """카카오 연결만 풀어요. 일정은 그대로예요."""
    kakao.unlink(browser[0].store.folder.name)
    return {'ok': True}


@app.post('/chat', tags=['채팅'])
def chat_turn(body: ChatIn, device: Current):
    """문장 하나를 보내요. 승인은 '응', 취소는 '취소', 되돌리기는 '되돌려줘'예요."""
    if not body.text.strip() and not body.form_value:
        raise HTTPException(400, '내용을 적어 주세요.')
    access.talk(device)
    with runtime.chat_turn(), device.active(wait=2):
        if body.send_id and body.send_id == device.answered[0]:
            return device.answered[1]  # the answer got lost on the way: never do it twice
        answer = chat.turn(device, body.text, turn_id=body.turn_id, form_value=body.form_value, shown_day=body.shown_day)
        device.answered = (body.send_id, answer)
        return answer


@app.post('/chat/stop', tags=['채팅'])
def chat_stop(device: Current):
    """답을 기다리다 멈춰요. 아직 저장 전이면 아무것도 바뀌지 않아요."""
    stopper = device.stopper  # no lock: the turn being stopped holds it
    if stopper:
        stopper.stop()
    return {'ok': bool(stopper)}


@app.get('/chat', tags=['채팅'])
def chat_state(device: Current, tasks: BackgroundTasks):
    tasks.add_task(runtime.warm_up)
    with device.active(wait=2):
        return {'log': list(device.log), **chat.controls(device)}


@app.post('/chat/details', tags=['채팅'])
def chat_details(body: DetailsIn, device: Current):
    """추가 직후에 나오는 세부 할 일·노트 칸이에요 (detail_offer가 있을 때)."""
    return _run(device, chat.details, device, body.todo_id, body.items, body.notes)


@app.post('/chat/reset', tags=['채팅'])
def chat_reset(device: Current):
    with device.active():
        device.reset_chat()
        return {'log': [], **chat.controls(device)}


@app.get('/today', tags=['화면'])
def today(device: Current, day: str = ''):
    return _run(device, screens.day, day)


@app.get('/calendar', tags=['화면'])
def calendar(device: Current, start: str, end: str):
    return _run(device, screens.calendar, start, end)


@app.get('/calendar/{day}', tags=['화면'])
def calendar_day(device: Current, day: str):
    return _run(device, screens.calendar_day, day)


@app.get('/diary', tags=['다이어리'])
def diary_marks(device: Current, start: str, end: str):
    return _run(device, diary.marks, start, end)


@app.get('/diary/catalog', tags=['다이어리'])
def diary_catalog(_device: Current):
    return diary.catalog()


@app.get('/diary/{day}', tags=['다이어리'])
def diary_page(device: Current, day: str):
    return _run(device, diary.read, day)


@app.put('/diary/{day}', tags=['다이어리'])
def diary_save(day: str, body: DiaryIn, device: Current):
    """페이지 하나를 통째로 저장해요. 그 사이 다른 창에서 저장했으면 409예요. 일정은 바뀌지 않아요."""
    return _run(device, diary.save, day, body.version, body.page.model_dump())


@app.get('/quest', tags=['화면'])
def quest(device: Current):
    return _run(device, screens.quest)


@app.get('/todos', tags=['할 일'])
def todos(device: Current):
    return _run(device, screens.todo_list)


@app.post('/todos', tags=['할 일'])
def todo_create(body: TodoIn, device: Current):
    return _run(device, screens.create, device, body.model_dump())


@app.get('/todos/{todo_id}', tags=['할 일'])
def todo(todo_id: int, device: Current):
    return _run(device, screens.todo, todo_id)


@app.patch('/todos/{todo_id}', tags=['할 일'])
def todo_edit(todo_id: int, body: TodoEdit, device: Current):
    sent = body.model_dump(exclude_unset=True)
    items, notes, version = (sent.pop(key, None) for key in ('items', 'notes', 'version'))
    return _run(device, screens.edit, device, todo_id, sent, items, notes, version)


@app.post('/todos/{todo_id}/tick', tags=['할 일'])
def todo_tick(todo_id: int, body: Tick, device: Current):
    return _run(device, screens.tick, device, todo_id, body.index, body.title, body.done)


@app.delete('/todos/{todo_id}', tags=['할 일'])
def todo_delete(todo_id: int, device: Current, version: str | None = None):
    """바로 지우지 않고 제안을 돌려줘요. /proposals로 승인하면 지워요."""
    return _run(device, screens.delete, device, todo_id, version)


@app.put('/todos/{todo_id}/period', tags=['할 일'])
def todo_period(todo_id: int, body: Period, device: Current):
    """매일 반복하는 할 일의 기간을 바꿔요."""
    return _run(device, screens.set_period, device, todo_id, body.start, body.end, body.version)


@app.post('/todos/{todo_id}/sessions', tags=['할 일'])
def session_add(todo_id: int, body: SessionIn, device: Current):
    return _run(device, screens.add_session, device, todo_id, body.model_dump())


@app.get('/todos/{todo_id}/sessions/{session_id}/free', tags=['할 일'])
def free_times(device: Current, todo_id: int, session_id: int, day: str = ''):
    return _run(device, screens.free_times, todo_id, session_id, day)


@app.patch('/todos/{todo_id}/sessions/{session_id}', tags=['할 일'])
def session_edit(todo_id: int, session_id: int, body: SessionEdit, device: Current):
    return _run(device, screens.edit_session, device, todo_id, session_id,
                {'version': None} | body.model_dump(exclude_unset=True))


@app.delete('/todos/{todo_id}/sessions/{session_id}', tags=['할 일'])
def session_delete(todo_id: int, session_id: int, device: Current):
    return _run(device, screens.delete_session, device, todo_id, session_id)


@app.post('/proposals/{proposal_id}', tags=['할 일'])
def proposal(proposal_id: str, body: Decision, device: Current):
    return _run(device, screens.decide, device, proposal_id, body.approve)


@app.post('/undo', tags=['할 일'])
def undo(device: Current):
    """채팅이든 화면이든 마지막으로 바로 저장한 변경 하나를 되돌려요."""
    return _run(device, screens.undo, device)


MAX_AUDIO = 1_500_000  # a minute of speech is about 250 KB


@app.post('/speech', tags=['AI 채팅'])
async def speech_to_text(request: Request, device: Current):
    """The text of a recording (the raw bytes as the body). Nothing is saved, and nothing is sent to the chat:
    the user checks the text first."""
    access.voice(device)
    audio = bytearray()
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > MAX_AUDIO:
            raise HTTPException(413, '녹음이 너무 길어요. 1분 안으로 말해 주세요.')
    if not speech.available():
        raise HTTPException(503, '지금은 음성을 쓸 수 없어요. 글로 적어 주세요.')

    def listen():
        with runtime.listening():
            return speech.transcribe(bytes(audio))
    try:
        text = await run_in_threadpool(listen)
    except runtime.ServerBusy:
        raise
    except Exception:  # noqa: BLE001 - a broken recording; the cause is not logged with what was said
        text = ''
    if not text:
        raise HTTPException(400, '잘 안 들렸어요. 마이크 가까이에서 다시 말해 주세요.')
    return {'text': text[:1000]}


@app.get('/places', tags=['장소'])
def place_list(device: Current):
    return _run(device, screens.place_map)


@app.post('/places', tags=['장소'])
def place_add(body: PlaceIn, device: Current):
    return _run(device, screens.change_places, places.add, body.name)


@app.post('/places/rename', tags=['장소'])
def place_rename(body: PlaceRename, device: Current):
    return _run(device, screens.change_places, places.rename, body.name, body.new_name)


@app.post('/places/move', tags=['장소'])
def place_move(body: PlaceMove, device: Current):
    return _run(device, screens.change_places, places.move, body.name, body.x, body.y)


@app.post('/places/remove', tags=['장소'])
def place_remove(body: PlaceIn, device: Current):
    return _run(device, screens.change_places, places.remove, body.name)


@app.put('/travel', tags=['장소'])
def travel(body: TravelIn, device: Current):
    return _run(device, screens.set_travel, body.a, body.b, body.minutes)
