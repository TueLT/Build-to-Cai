import { EN } from './en';

/**
 * Chuyển ngữ của màn Cấu hình Template. Khóa là chuỗi tiếng Việt gốc, nên khi ngôn ngữ là tiếng Việt thì không đổi gì.
 * Ngôn ngữ lấy từ app (`i18n.language`) và được đặt bởi màn lúc render (`setTemplateEditorLang`); các hằng số cấp
 * module không dịch lúc nạp mà dịch lúc hiển thị, nên luôn theo ngôn ngữ hiện tại.
 */

let lang: 'vi' | 'en' = 'vi';

export function setTemplateEditorLang(language: string | undefined): void {
  lang = (language ?? 'vi').startsWith('en') ? 'en' : 'vi';
}

export function tr(vi: string, vars?: Record<string, string | number>): string {
  let text = lang === 'en' ? (EN[vi] ?? vi) : vi;
  if (vars) {
    for (const [key, value] of Object.entries(vars)) text = text.split(`{{${key}}}`).join(String(value));
  }
  return text;
}
