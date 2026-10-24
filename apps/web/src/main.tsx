import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import '@fontsource-variable/inter';
import '@fontsource-variable/jetbrains-mono';
import { i18nReady } from './i18n';
import './lib/chatStyle';
import App from './App';
import { prefetchCurrentPage } from './lazyPages';
import { startBoot } from './api/boot';
import { Toaster } from './components/common/Toaster';
import { ErrorBoundary } from './components/common/PageStates';
import { captureInstallPrompt } from './lib/install';
import './styles.css';

// Phiên, org và (mở thẳng hội thoại) nội dung hội thoại hỏi ngay, song song với lượt vẽ đầu (Spec 140 D16).
startBoot(window.location.pathname);
prefetchCurrentPage(window.location.pathname);
// Spec 140 §8d (MO-2): giữ sự kiện "có thể cài" của trình duyệt, đến sớm trước khi trang Trợ giúp mở.
captureInstallPrompt();

// Ngôn ngữ đã lưu không phải tiếng Việt: chờ chunk bản dịch trước khi vẽ, để không nháy chữ tiếng Việt (Spec 140 D16).
void i18nReady.then(() => {
  createRoot(document.getElementById('root')!).render(
    // Spec 140 §2: lỗi ngoài vùng trang (khung app) vẫn hiện trang lỗi có "Thử lại" thay vì màn trắng.
    <StrictMode><ErrorBoundary><App /></ErrorBoundary><Toaster /></StrictMode>,
  );
});
