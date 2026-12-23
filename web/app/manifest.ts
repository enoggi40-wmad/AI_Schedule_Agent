import type { MetadataRoute } from 'next';

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: 'AI 일정', short_name: 'AI 일정', lang: 'ko', start_url: '/', display: 'standalone',
    background_color: '#14161c', theme_color: '#14161c',
    icons: [
      { src: '/images/app-icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/images/app-icon-512.png', sizes: '512x512', type: 'image/png' },
      { src: '/images/app-icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
    ],
  };
}
