import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import '@fontsource-variable/inter';
import '@fontsource-variable/jetbrains-mono';
import './i18n';
import './lib/chatStyle';
import './lib/palette';
import App from './App';
import { Toaster } from './components/common/Toaster';
import './styles.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode><App /><Toaster /></StrictMode>,
);
