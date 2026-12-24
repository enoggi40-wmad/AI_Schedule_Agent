import type { Metadata, Viewport } from 'next';
import './globals.css';

export const metadata: Metadata = { title: '하루의 조각', description: '말로 관리하는 일정과 하루 한 장 다이어리', robots: { index: false }, icons: { icon: '/images/app-icon.webp', apple: '/images/app-icon-192.png' } };
export const viewport: Viewport = {
  width: 'device-width', initialScale: 1, viewportFit: 'cover', themeColor: '#fefcee', interactiveWidget: 'resizes-content',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="ko"><body>{children}</body></html>;
}
