"""음성인식 입력: speech becomes text on this laptop, the user checks it, and only 보내기 sends it to the chat.

The real model runs on a Korean sentence made with Windows' own voice (skipped where that voice is missing).
The screen part uses the recognized text directly, since a test cannot press the browser's microphone.
"""
from contextlib import closing
import io
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TODAY = "🎯 일정"
SENTENCE = '내일 오후 세 시에 데이터베이스 공부 두 시간 추가해 줘'


def korean_wav(path):
    """Speak SENTENCE into a WAV with Windows' Korean voice. False when that is not possible."""
    shell = shutil.which('powershell')
    if not shell:
        return False
    script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'ko-KR' } | Select-Object -First 1; "
              "if (-not $v) { exit 3 }; $s.SelectVoice($v.VoiceInfo.Name); "
              f"$s.SetOutputToWaveFile('{path}'); $s.Speak('{SENTENCE}'); $s.Dispose()")
    done = subprocess.run([shell, '-NoProfile', '-Command', script], capture_output=True, timeout=60)
    return done.returncode == 0 and Path(path).exists()


def silence():
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b'\0\0' * 16000)
    return buffer.getvalue()


def main():
    with tempfile.TemporaryDirectory(prefix="voice-input-", ignore_cleanup_errors=True) as directory:
        path = Path(directory) / "todo.sqlite"
        os.environ.update(TODO_AGENT_DB_PATH=str(path), TODO_AGENT_DEBUG="0", AI_SCHEDULE_NO_LOGIN="1")
        from streamlit.testing.v1 import AppTest
        from services import speech
        assert speech.available(), 'faster-whisper is not installed'

        # The model on this laptop: nothing heard → '', a spoken sentence → its words.
        assert speech.transcribe(b'') == ''
        assert speech.transcribe(silence()) == '', 'silence must not become text'
        recording = Path(directory) / 'ko.wav'
        if korean_wav(recording):
            started = time.perf_counter()
            text = speech.transcribe(recording.read_bytes())
            took = time.perf_counter() - started
            assert '데이터베이스' in text.replace(' ', '') and '3시' in text and '2시간' in text, text
            print(f'recognized in {took:.2f}s: {text}')
        else:
            print('Korean Windows voice missing: real recognition skipped')

        def rows():
            with closing(sqlite3.connect(path)) as conn:
                return conn.execute("SELECT * FROM todo").fetchall(), conn.execute("SELECT * FROM work_sessions").fetchall()

        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        app.run()
        assert not app.exception, app.exception
        app.sidebar.radio[0].set_value(TODAY).run()
        assert not app.exception, app.exception
        # UI 4단계: the 🎤 button sits right of the chat input in the AI sheet (a component, not visible to AppTest).
        assert not [area for area in app.text_area if area.key == 'voice_edit'], 'no text box before speaking'

        # What the microphone heard is shown to check and fix; nothing is sent or saved yet.
        before = rows()
        app.session_state['_voice_text'] = app.session_state['voice_edit'] = '목요일 일정 보여 줘'
        app.run()
        box = next(area for area in app.text_area if area.key == 'voice_edit')
        assert box.value == '목요일 일정 보여 줘', box.value
        assert not app.session_state['chat_log'], 'checking the text must not send it'

        # 지우기 drops it; nothing reaches the chat.
        app.button(key='voice_clear').click().run()
        assert not [area for area in app.text_area if area.key == 'voice_edit']
        assert not app.session_state['chat_log']

        # Fixed by hand, then 보내기: the chat gets the fixed sentence through the normal path.
        app.session_state['_voice_text'] = app.session_state['voice_edit'] = '목요일 일정 보여 줘'
        app.run()
        next(area for area in app.text_area if area.key == 'voice_edit').set_value('목요일 일정 보여줘')
        app.button(key='voice_send').click().run()
        assert not app.exception, app.exception
        log = app.session_state['chat_log']
        assert log[0] == ('user', '목요일 일정 보여줘'), log
        assert log[1][0] == 'assistant' and '(목)' in log[1][1], log
        assert not [area for area in app.text_area if area.key == 'voice_edit'], 'the box closes after sending'
        assert rows() == before, 'voice input wrote to the database'

        print('voice input test passed: local recognition, check before sending, normal chat path, no writes')


if __name__ == "__main__":
    main()
