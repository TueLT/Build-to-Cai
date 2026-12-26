const rawApiOrigin = process.env.CAI_RENDER_API_ORIGIN?.trim();

if (!rawApiOrigin && process.env.VERCEL) {
  throw new Error('Thiếu CAI_RENDER_API_ORIGIN, ví dụ https://cai-preview-api.onrender.com');
}

const apiOrigin = (rawApiOrigin || 'http://127.0.0.1:8000').replace(/\/+$/, '');

export default {
  $schema: 'https://openapi.vercel.sh/vercel.json',
  framework: 'vite',
  installCommand: 'npm ci',
  buildCommand: 'npm run build',
  outputDirectory: 'apps/web/dist',
  rewrites: [
    { source: '/api/:path*', destination: `${apiOrigin}/api/:path*` },
    { source: '/oauth/:path*', destination: `${apiOrigin}/oauth/:path*` },
    { source: '/(.*)', destination: '/index.html' },
  ],
  headers: [
    {
      source: '/assets/(.*)',
      headers: [{ key: 'Cache-Control', value: 'public, max-age=31536000, immutable' }],
    },
    {
      source: '/(.*)',
      headers: [
        { key: 'X-Content-Type-Options', value: 'nosniff' },
        { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
        { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
        { key: 'Permissions-Policy', value: 'camera=(), microphone=(self), geolocation=(), payment=()' },
      ],
    },
  ],
};
