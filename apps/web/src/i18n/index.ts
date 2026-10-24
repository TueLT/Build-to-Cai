import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { vi } from './locales/vi';

export type Language = 'vi' | 'en';

// Spec 140 D16 (E5): tiếng Việt (ngôn ngữ gốc, fallback) nằm trong bundle đầu; tiếng Anh là chunk riêng, chỉ tải khi
// dùng tới (mở trang với ngôn ngữ đã lưu là en, hoặc đổi sang en). Một locale ~40 KB gzip.
const loaders: Record<Exclude<Language, 'vi'>, () => Promise<typeof vi>> = {
  en: () => import('./locales/en').then((module) => module.en),
};

const getInitialLanguage = (): Language => {
  if (typeof window !== 'undefined') {
    const saved = localStorage.getItem('cai-language');
    if (saved === 'en' || saved === 'vi') {
      return saved;
    }
  }
  return 'vi';
};

/** Nạp bản dịch của một ngôn ngữ nếu chưa có (vi luôn có sẵn). */
export async function loadLanguage(lng: Language): Promise<void> {
  if (lng === 'vi' || i18n.hasResourceBundle(lng, 'translation')) return;
  i18n.addResourceBundle(lng, 'translation', await loaders[lng]());
}

const initialLanguage = getInitialLanguage();

i18n
  .use(initReactI18next)
  .init({
    resources: { vi: { translation: vi } },
    // Ngôn ngữ chưa nạp thì bắt đầu bằng vi; `i18nReady` đổi sang ngôn ngữ đã lưu trước khi app vẽ (main.tsx chờ).
    lng: 'vi',
    fallbackLng: 'vi',
    partialBundledLanguages: true,
    interpolation: {
      escapeValue: false,
    },
  });

/* `t(key)` không tham số cho cùng một chuỗi tới khi đổi ngôn ngữ hay nạp thêm bản dịch, nhưng mỗi lần gọi i18next vẫn dựng
   lại options và dò bản dịch: mở một hội thoại gọi hàng nghìn lần, ~170 ms luồng chính ở CPU chậm 4× (Spec 140 D16, E5).
   Ghi nhớ theo ngôn ngữ, namespace, keyPrefix và key; lời gọi có tham số (nội suy, số nhiều, defaultValue…) đi thẳng
   i18next. */
const plainTranslations = new Map<string, unknown>();
const forgetTranslations = () => plainTranslations.clear();
type LooseT = (...args: unknown[]) => unknown;
type LooseGetFixedT = (lng: unknown, ns?: unknown, keyPrefix?: unknown, ...rest: unknown[]) => LooseT;
const getFixedT = i18n.getFixedT.bind(i18n) as unknown as LooseGetFixedT;
const memoGetFixedT: LooseGetFixedT = (lng, ns, keyPrefix, ...rest) => {
  const t = getFixedT(lng, ns, keyPrefix, ...rest);
  if (typeof lng !== 'string' || (keyPrefix !== undefined && typeof keyPrefix !== 'string')) return t;
  const scope = `${lng}\u0001${String(ns ?? '')}\u0001${keyPrefix ?? ''}\u0001`;
  const memo: LooseT = (key, ...args) => {
    if (args.length || typeof key !== 'string') return t(key, ...args);
    const cacheKey = scope + key;
    if (plainTranslations.has(cacheKey)) return plainTranslations.get(cacheKey);
    const value = t(key);
    plainTranslations.set(cacheKey, value);
    return value;
  };
  return Object.assign(memo, t);
};
i18n.getFixedT = memoGetFixedT as unknown as typeof i18n.getFixedT;
i18n.on('languageChanged', forgetTranslations);
i18n.store.on('added', forgetTranslations);
i18n.store.on('removed', forgetTranslations);

// `<html lang>` theo ngôn ngữ đang dùng (cả lúc mở trang với ngôn ngữ đã lưu), để trình đọc màn hình đọc đúng giọng.
const applyDocumentLanguage = (lng: string) => {
  if (typeof document !== 'undefined') document.documentElement.lang = lng.startsWith('en') ? 'en' : 'vi';
};
applyDocumentLanguage(i18n.language);
i18n.on('languageChanged', applyDocumentLanguage);

/** Xong khi bản dịch của ngôn ngữ đã lưu đã nạp và đang dùng (mạng lỗi thì ở lại tiếng Việt). */
export const i18nReady: Promise<void> = initialLanguage === 'vi'
  ? Promise.resolve()
  : loadLanguage(initialLanguage).then(() => { void i18n.changeLanguage(initialLanguage); }, () => undefined);

export const changeLanguage = async (lng: Language): Promise<void> => {
  try {
    await loadLanguage(lng);
  } catch {
    return; // mạng lỗi: giữ ngôn ngữ đang dùng, lần đổi sau thử nạp lại
  }
  if (typeof window !== 'undefined') {
    localStorage.setItem('cai-language', lng);
  }
  await i18n.changeLanguage(lng);
};

export default i18n;
