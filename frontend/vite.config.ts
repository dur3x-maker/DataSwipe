import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig({
  plugins: [react(), VitePWA({
    registerType: 'autoUpdate',
    manifest: {name: 'DataSwipe', short_name: 'DataSwipe', description: 'Swipe-first training dataset labeling', theme_color: '#f5f5f2', background_color: '#f5f5f2', display: 'standalone', orientation: 'portrait-primary', icons: [{src: '/icon.svg', sizes: 'any', type: 'image/svg+xml', purpose: 'any maskable'}]},
    workbox: {navigateFallback: '/index.html', runtimeCaching: [{urlPattern: /\/media\//, handler: 'CacheFirst', options: {cacheName: 'dataswipe-images', expiration: {maxEntries: 80, maxAgeSeconds: 86400}}}]}
  })],
  server: {proxy: {'/api': 'http://localhost:8000', '/media': 'http://localhost:8000'}}
})
