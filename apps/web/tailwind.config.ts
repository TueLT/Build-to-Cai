import type { Config } from 'tailwindcss';

const config: Config = {
  content: [
    './index.html',
    './src/**/*.{js,ts,jsx,tsx}',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        gsm: {
          emerald: '#00f59b',
          primary: '#10b981',
          dark: '#064e3b',
          cyan: '#06b6d4',
          neon: '#0df2a3',
          surface: '#0c0d12',
          card: '#12141a',
          border: '#1e222d',
        },
      },
      fontFamily: {
        // Cùng danh sách với --font-sans trong src/styles.css (ADR 015).
        sans: [
          '-apple-system',
          'BlinkMacSystemFont',
          'SF Pro Text',
          'Segoe UI Variable Text',
          'Segoe UI',
          'Inter Variable',
          'Inter',
          'Roboto',
          'Helvetica Neue',
          'Arial',
          'sans-serif',
        ],
        mono: [
          'JetBrains Mono Variable',
          'JetBrains Mono',
          'ui-monospace',
          'SFMono-Regular',
          'Cascadia Code',
          'Consolas',
          'Liberation Mono',
          'monospace',
        ],
      },
      animation: {
        // Popover/modal: mờ dần + trượt nhẹ lên. Backdrop chỉ mờ dần — scale cả lớp phủ trông giật.
        fadeIn: 'fadeIn 180ms cubic-bezier(0.16, 1, 0.3, 1) both',
        overlayIn: 'overlayIn 160ms ease-out both',
        // Đóng: ngắn hơn mở (lib/motion.ts EXIT_MS = 120ms), chỉ mờ đi + lùi nhẹ.
        fadeOut: 'fadeOut 120ms ease-in both',
        overlayOut: 'overlayOut 120ms ease-in both',
      },
      keyframes: {
        fadeIn: {
          '0%': { opacity: '0', transform: 'translateY(4px) scale(0.98)' },
          '100%': { opacity: '1', transform: 'none' },
        },
        overlayIn: {
          '0%': { opacity: '0' },
          '100%': { opacity: '1' },
        },
        fadeOut: {
          '0%': { opacity: '1', transform: 'none' },
          '100%': { opacity: '0', transform: 'translateY(4px) scale(0.98)' },
        },
        overlayOut: {
          '0%': { opacity: '1' },
          '100%': { opacity: '0' },
        },
      },
    },
  },
  plugins: [],
};
export default config;
