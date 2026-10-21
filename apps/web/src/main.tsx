import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import '@fontsource-variable/inter';
import '@fontsource-variable/jetbrains-mono';
import './i18n';
import './lib/chatStyle';
import App from './App';
import { Toaster } from './components/common/Toaster';
import { ErrorBoundary } from './components/common/PageStates';
import './styles.css';

createRoot(document.getElementById('root')!).render(
  // Spec 140 §2: lỗi ngoài vùng trang (khung app) vẫn hiện trang lỗi có "Thử lại" thay vì màn trắng.
  <StrictMode><ErrorBoundary><App /></ErrorBoundary><Toaster /></StrictMode>,
);
