"""Speech to text on this laptop with faster-whisper. The recording never leaves the laptop and is not saved.

The text is only put in front of the user to check; it goes to the chat when they press 보내기, so a
misheard sentence changes nothing by itself (the usual approval rules still apply after that).
The model ('small', about 500MB) is downloaded once into the Hugging Face cache and loaded once per server.
It runs on the CPU (int8): the GPU needs extra CUDA libraries that are not installed.
"""
import importlib.util
import io
import threading

MODEL_SIZE = 'small'
# A short sample of how people talk to the app helps Whisper write '해줘', '3시', '2시간' the app's way.
_PROMPT = '일정 등록: 내일 오후 3시에 공부 2시간 추가해줘. 운동 모레로 옮겨줘. 오늘 일정 보여줘. 삭제해줘.'
_lock = threading.Lock()
_model = None


def available():
    """True when faster-whisper is installed; otherwise the app hides the voice button."""
    return importlib.util.find_spec('faster_whisper') is not None


def _load():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel(MODEL_SIZE, device='cpu', compute_type='int8')
    return _model


def transcribe(audio):
    """Korean text of a recording (bytes of webm/wav/...), or '' when nothing was heard."""
    if not audio:
        return ''
    with _lock:
        segments, _info = _load().transcribe(io.BytesIO(audio), language='ko', beam_size=5,
                                             vad_filter=True, initial_prompt=_PROMPT)
        return ' '.join(segment.text.strip() for segment in segments).strip()
