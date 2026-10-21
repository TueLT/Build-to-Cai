import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { vi } from './locales/vi';
import { en } from './locales/en';

export const resources = {
  vi: { translation: vi },
  en: { translation: en },
} as const;

const getInitialLanguage = (): string => {
  if (typeof window !== 'undefined') {
    const saved = localStorage.getItem('cai-language');
    if (saved === 'en' || saved === 'vi') {
      return saved;
    }
  }
  return 'vi';
};

i18n
  .use(initReactI18next)
  .init({
    resources,
    lng: getInitialLanguage(),
    fallbackLng: 'vi',
    interpolation: {
      escapeValue: false,
    },
  });

// `<html lang>` theo ngôn ngữ đang dùng (cả lúc mở trang với ngôn ngữ đã lưu), để trình đọc màn hình đọc đúng giọng.
const applyDocumentLanguage = (lng: string) => {
  if (typeof document !== 'undefined') document.documentElement.lang = lng.startsWith('en') ? 'en' : 'vi';
};
applyDocumentLanguage(i18n.language);
i18n.on('languageChanged', applyDocumentLanguage);

export const changeLanguage = (lng: 'vi' | 'en') => {
  if (typeof window !== 'undefined') {
    localStorage.setItem('cai-language', lng);
  }
  return i18n.changeLanguage(lng);
};

export default i18n;
