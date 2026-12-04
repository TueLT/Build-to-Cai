import react from '@vitejs/plugin-react';
import { execSync } from 'node:child_process';
import { fileURLToPath, URL } from 'node:url';
import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';

/** Phiên bản của bản build (Spec 140 §7, ER-2): sha git do CI truyền (`CAI_BUILD_SHA`, Dockerfile ARG) hoặc đọc từ repo;
 * không có thì `dev`. Hiện ở Trợ giúp và gửi kèm góp ý. */
function buildSha(): string {
  const fromEnv = (process.env.CAI_BUILD_SHA || process.env.GITHUB_SHA || '').trim();
  if (fromEnv) return fromEnv.slice(0, 12);
  try {
    return execSync('git rev-parse --short=12 HEAD', { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim() || 'dev';
  } catch {
    return 'dev';
  }
}

export default defineConfig(({ mode }) => {
  const repoRoot = fileURLToPath(new URL('../../', import.meta.url));
  const env = { ...loadEnv(mode, repoRoot, 'CAI_'), ...loadEnv(mode, process.cwd(), 'CAI_') };
  // ws: live view của máy tính agent (Spec 171 §2) là websocket dưới /api.
  const proxy = { '/api': { target: env.CAI_API_PROXY || 'http://127.0.0.1:8000', ws: true } };
  return {
    plugins: [react()],
    envDir: repoRoot,
    // E2E song song (tools/e2e/pool.mjs): mỗi stack một cache dependency riêng để các dev server không ghi đè lẫn nhau.
    cacheDir: process.env.CAI_VITE_CACHE_DIR || 'node_modules/.vite',
    define: {
      __CAI_BUILD_SHA__: JSON.stringify(buildSha()),
      __CAI_BUILD_TIME__: JSON.stringify(new Date().toISOString()),
    },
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
      // Full suite còn chạy cùng PostgreSQL/Docker trên laptop của owner; 5 giây mặc định
      // làm test UI đúng bị timeout hàng loạt khi máy có I/O nền. Timeout của từng
      // waitFor/assertion vẫn giữ nguyên để lỗi hành vi không bị che khuất.
      testTimeout: 15_000,
    },
  };
});
