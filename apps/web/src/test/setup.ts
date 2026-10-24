import '@testing-library/jest-dom/vitest';
import { cleanup, configure } from '@testing-library/react';
import { afterEach, vi } from 'vitest';
import { loadLanguage } from '../i18n';
import { clearApiResourceCache } from '../api/useApiResource';
import { clearAccessReads } from '../api/useAccess';
import { clearFinishedActivityCache } from '../components/workspace/liveStatus';
import { clearPlanReads } from '../components/workspace/PlanCard';
import { clearToasts } from '../components/common/Toaster';

// Bản dịch tiếng Anh là chunk tải muộn ở app; test đổi ngôn ngữ trực tiếp (`i18n.changeLanguage('en')`) nên nạp sẵn.
await loadLanguage('en');

// Chạy cả suite song song thì máy chậm hơn chạy riêng file; `findBy`/`waitFor` mặc định 1s hay hết giờ ở App.test.tsx.
configure({ asyncUtilTimeout: 3000 });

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
  clearAccessReads();
  // Dòng hoạt động đã xong của dòng tóm tắt (ActivityBlock) cũng đệm theo module.
  clearFinishedActivityCache();
  // Spec 062: lần đọc kế hoạch dùng chung giữa các mục của một kế hoạch.
  clearPlanReads();
  // Thông báo đẩy sống theo module; không xóa thì toast của test trước còn lại ở test sau.
  clearToasts();
});
