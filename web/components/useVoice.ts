'use client';
import { useEffect, useRef, useState } from 'react';
import { ApiError, words } from '@/lib/api';

const LONGEST = 60_000;

/** Record, send the sound to our own server and hand back the text. Nothing goes to the AI until the user sends it. */
export function useVoice(onText: (text: string) => void, onError: (message: string) => void) {
  const [state, setState] = useState<'idle' | 'recording' | 'reading'>('idle');
  const recorder = useRef<MediaRecorder | null>(null);
  const gone = useRef(false);
  const asking = useRef(false);
  useEffect(() => {
    gone.current = false;
    return () => { gone.current = true; if (recorder.current?.state === 'recording') recorder.current.stop(); };
  }, []);

  async function read(sound: Blob) {
    setState('reading');
    try {
      const answer = await fetch('/api/speech', { method: 'POST', body: sound }).catch(() => null);
      const data = await answer?.json().catch(() => null);
      if (!answer?.ok) throw new ApiError(answer?.status ?? 0, data?.detail ?? '연결이 끊겼어요. 다시 말해 주세요.');
      onText(data.text);
    } catch (problem) {
      onError(words(problem));
    }
    setState('idle');
  }

  async function start() {
    if (asking.current || state !== 'idle') return;
    onError('');
    // Browsers give the microphone only to https pages and to this computer itself.
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      return onError('이 브라우저에서는 음성을 쓸 수 없어요. 글로 적어 주세요.');
    }
    asking.current = true;
    let sound: MediaStream;
    try {
      sound = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (problem) {
      asking.current = false;
      return onError((problem as Error).name === 'NotFoundError' ? '마이크를 찾지 못했어요.'
        : '마이크를 쓸 수 없어요. 브라우저 주소창 옆에서 마이크를 허용해 주세요.');
    }
    asking.current = false;
    const off = () => sound.getTracks().forEach((track) => track.stop());
    if (gone.current) return off();
    const parts: Blob[] = [];
    const taking = recorder.current = new MediaRecorder(sound, { audioBitsPerSecond: 32_000 });
    const timer = setTimeout(() => taking.state === 'recording' && taking.stop(), LONGEST);
    taking.ondataavailable = (event) => parts.push(event.data);
    taking.onstop = () => {
      clearTimeout(timer);
      off();
      if (!gone.current) void read(new Blob(parts, { type: taking.mimeType }));
    };
    taking.start();
    setState('recording');
  }

  return { state, toggle: () => (state === 'recording' ? recorder.current?.stop() : void start()) };
}
