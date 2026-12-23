import type { Metadata, Viewport } from 'next';
import './globals.css';

export const metadata: Metadata = { title: 'AI 일정', description: '말로 관리하는 일정', robots: { index: false }, icons: { icon: '/images/app-icon.svg', apple: '/images/app-icon-192.png' } };
export const viewport: Viewport = {
  width: 'device-width', initialScale: 1, viewportFit: 'cover', themeColor: '#14161c', interactiveWidget: 'resizes-content',
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="ko"><body>{children}</body></html>;
}
