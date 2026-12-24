'use client';
import { useState } from 'react';
import { Connect } from './Connect';
import { KakaoButton } from './Kakao';

export function SettingsScreen({ onBack }: { onBack: () => void }) {
  const [connecting, setConnecting] = useState(false);
  return (
    <main>
      <header className="row">
        <button className="icon" aria-label="뒤로" onClick={onBack}>◀</button>
        <h1 className="grow" style={{ textAlign: 'center' }}>설정</h1>
        <span className="side" />
      </header>
      <button onClick={() => setConnecting(true)}>내 폰 연결</button>
      <KakaoButton />
      {connecting && <Connect onClose={() => setConnecting(false)} />}
    </main>
  );
}
