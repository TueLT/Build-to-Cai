import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, vi } from 'vitest';
import '../i18n';

// JSDOM không triển khai scrolling; browser thật có API này.
Element.prototype.scrollIntoView = vi.fn();
HTMLCanvasElement.prototype.getContext = vi.fn(() => null) as unknown as HTMLCanvasElement['getContext'];

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  // BrowserRouter đọc window.location thật; không reset thì URL "dính" sang test sau trong cùng file.
  window.history.pushState({}, '', '/');
});
