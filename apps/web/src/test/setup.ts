import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, vi } from 'vitest';
import '../i18n';
import { clearApiResourceCache } from '../api/useApiResource';
import { clearFinishedActivityCache } from '../components/workspace/liveStatus';

// JSDOM không triển khai scrolling; browser thật có API này.
Element.prototype.scrollIntoView = vi.fn();
HTMLCanvasElement.prototype.getContext = vi.fn(() => null) as unknown as HTMLCanvasElement['getContext'];

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  // BrowserRouter đọc window.location thật; không reset thì URL "dính" sang test sau trong cùng file.
  window.history.pushState({}, '', '/');
  // Bản đệm của useApiResource sống theo module; mỗi test bắt đầu như lần mở trang đầu tiên.
  clearApiResourceCache();
  // Dòng hoạt động đã xong của dòng tóm tắt (ActivityBlock) cũng đệm theo module.
  clearFinishedActivityCache();
});
