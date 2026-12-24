import type { MetadataRoute } from 'next';

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: '하루의 조각', short_name: '하루의 조각', lang: 'ko', start_url: '/', display: 'standalone',
    background_color: '#fefcee', theme_color: '#fefcee',
    icons: [
      { src: '/images/app-icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/images/app-icon-512.png', sizes: '512x512', type: 'image/png' },
      { src: '/images/app-icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
    ],
  };
}
