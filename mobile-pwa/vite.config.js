import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      manifest: {
        name: 'SHE-Route',
        short_name: 'SHE-Route',
        description: "Women's Safety-Aware Travel Platform",
        theme_color: '#0E7C86',
        background_color: '#0F172A',
        display: 'standalone',
        start_url: '/',
        icons: [
          { src: '/icon-192.png', sizes: '192x192', type: 'image/png' },
          { src: '/icon-512.png', sizes: '512x512', type: 'image/png' }
        ]
      },
      workbox: {
        // Do not cache API responses or auth tokens
        runtimeCaching: []
      }
    })
  ],
  server: {
    port: 5173,
    proxy: {
      // Proxy /api calls to Starlette backend during development
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true
      }
    }
  }
})
