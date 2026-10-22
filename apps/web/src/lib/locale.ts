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

/** Ngày lịch "YYYY-MM-DD" (không múi giờ) theo locale giao diện; chuỗi khác trả nguyên văn. */
export function formatDay(value: string, language?: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return value;
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3])).toLocaleDateString(uiLocale(language));
}

/** Giờ:phút(:giây) theo locale giao diện. */
export function formatTime(value: Date | string, language?: string): string {
  const date = typeof value === 'string' ? new Date(value) : value;
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleTimeString(uiLocale(language));
}

/** "3 giờ trước", "hôm qua"… theo ngôn ngữ giao diện; chuỗi không phải ngày hợp lệ thì trả rỗng. */
export function formatRelativeTime(value: string, language?: string): string {
  const diff = (new Date(value).getTime() - Date.now()) / 1000;
  if (Number.isNaN(diff)) return '';
  const format = new Intl.RelativeTimeFormat(uiLocale(language), { numeric: 'auto' });
  const steps: [Intl.RelativeTimeFormatUnit, number][] = [['minute', 60], ['hour', 3600], ['day', 86400], ['week', 604800]];
  // Dưới một phút: "bây giờ" / "now" (không phải "phút này" / "this minute").
  if (Math.abs(diff) < 60) return format.format(0, 'second');
  for (let i = steps.length - 1; i >= 0; i--) {
    const [unit, seconds] = steps[i];
    if (Math.abs(diff) >= seconds) return format.format(Math.round(diff / seconds), unit);
  }
  return format.format(Math.round(diff / 60), 'minute');
}

/** Số tiền theo locale giao diện và tiền tệ ISO 4217 (`25,50 US$`, `200.000 ₫`); không có tiền tệ thì chỉ định dạng số. */
export function formatMoney(amount: number, currency?: string | null, language?: string): string {
  try {
    return new Intl.NumberFormat(uiLocale(language), currency ? { style: 'currency', currency } : undefined).format(amount);
  } catch {
    return `${amount.toLocaleString(uiLocale(language))}${currency ? ` ${currency}` : ''}`;
  }
}
