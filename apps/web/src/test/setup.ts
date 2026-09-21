import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, vi } from 'vitest';
import '../i18n';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  // BrowserRouter đọc window.location thật; không reset thì URL "dính" sang test sau trong cùng file.
  window.history.pushState({}, '', '/');
});
