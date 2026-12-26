const rawApiOrigin = process.env.CAI_RENDER_API_ORIGIN?.trim();

if (!rawApiOrigin && process.env.VERCEL) {
  throw new Error('Thiếu CAI_RENDER_API_ORIGIN, ví dụ https://cai-preview-api.onrender.com');
}

const apiOrigin = (rawApiOrigin || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const proxyKeyEnv = 'CAI_PREVIEW_PROXY_KEY';
const guardedPreview = Boolean(process.env[proxyKeyEnv]?.trim());
const passcodePreview = process.env.CAI_PREVIEW_ACCESS_ENABLED === '1';
if (passcodePreview && !guardedPreview) {
  throw new Error('CAI_PREVIEW_ACCESS_ENABLED cần CAI_PREVIEW_PROXY_KEY');
}
const securityHeaders = {
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'SAMEORIGIN',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'Permissions-Policy': 'camera=(), microphone=(self), geolocation=(), payment=()',
};
const cacheHeaders = { 'Cache-Control': 'public, max-age=31536000, immutable' };
const proxyHeader = {
  type: 'request.headers',
  op: 'set',
  target: { key: 'x-cai-preview-proxy-key' },
  args: `$${proxyKeyEnv}`,
  env: [proxyKeyEnv],
};

export default {
  $schema: 'https://openapi.vercel.sh/vercel.json',
  framework: 'vite',
  installCommand: 'npm ci',
  buildCommand: 'npm run build',
  outputDirectory: 'apps/web/dist',
  ...(guardedPreview ? {
    routes: [
      { src: '/assets/(.*)', headers: cacheHeaders, continue: true },
      { src: '/(.*)', headers: securityHeaders, continue: true },
      { src: '/api/(.*)', dest: `${apiOrigin}/api/$1`, transforms: [proxyHeader] },
      { src: '/oauth/(.*)', dest: `${apiOrigin}/oauth/$1`, transforms: [proxyHeader] },
      { handle: 'filesystem' },
      ...(passcodePreview ? [{
        src: '/(.*)',
        methods: ['GET'],
        missing: [{ type: 'cookie', key: '__Host-cai_preview' }],
        dest: `${apiOrigin}/api/preview-access`,
        transforms: [proxyHeader],
      }] : []),
      { src: '/(.*)', dest: '/index.html' },
    ],
  } : {
    rewrites: [
      { source: '/api/:path*', destination: `${apiOrigin}/api/:path*` },
      { source: '/oauth/:path*', destination: `${apiOrigin}/oauth/:path*` },
      { source: '/(.*)', destination: '/index.html' },
    ],
    headers: [
      { source: '/assets/(.*)', headers: Object.entries(cacheHeaders).map(([key, value]) => ({ key, value })) },
      { source: '/(.*)', headers: Object.entries(securityHeaders).map(([key, value]) => ({ key, value })) },
    ],
  }),
};
