import i18n from '../i18n';

/**
 * Locale định dạng ngày giờ/số theo ngôn ngữ giao diện đang chọn. Tiếng Anh dùng `en-GB` (ngày/tháng/năm)
 * cho cùng thứ tự với tiếng Việt, tránh đọc nhầm 06/10 thành 10 tháng 6.
 */
export function uiLocale(language: string = i18n.language): string {
  return language?.startsWith('en') ? 'en-GB' : 'vi-VN';
}

/** Ngày giờ đầy đủ; chuỗi không phải ngày hợp lệ thì trả nguyên văn. */
export function formatDateTime(value: string, language?: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(uiLocale(language));
}

/** Giờ:phút(:giây) theo locale giao diện. */
export function formatTime(value: Date | string, language?: string): string {
  const date = typeof value === 'string' ? new Date(value) : value;
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleTimeString(uiLocale(language));
}
