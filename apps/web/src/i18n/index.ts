import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { vi } from './locales/vi';
import { en } from './locales/en';

export const defaultNS = 'translation';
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

export const changeLanguage = (lng: 'vi' | 'en') => {
  if (typeof window !== 'undefined') {
    localStorage.setItem('cai-language', lng);
    document.documentElement.lang = lng;
  }
  return i18n.changeLanguage(lng);
};

export default i18n;
