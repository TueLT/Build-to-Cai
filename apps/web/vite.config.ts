import react from '@vitejs/plugin-react';
import { fileURLToPath, URL } from 'node:url';
import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';

export default defineConfig(({ mode }) => {
  const repoRoot = fileURLToPath(new URL('../../', import.meta.url));
  const env = { ...loadEnv(mode, repoRoot, 'CAI_'), ...loadEnv(mode, process.cwd(), 'CAI_') };
  const proxy = { '/api': env.CAI_API_PROXY || 'http://127.0.0.1:8000' };
  return {
    plugins: [react()],
    envDir: repoRoot,
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: { port: 5173, strictPort: true, proxy, allowedHosts: ['.trycloudflare.com'] },
    preview: { port: 4173, strictPort: true, proxy },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.test.{ts,tsx}'],
      restoreMocks: true,
    },
  };
});
