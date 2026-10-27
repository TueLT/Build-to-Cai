import i18n from '../i18n';

/**
 * Locale định dạng ngày giờ/số theo ngôn ngữ giao diện đang chọn. Tiếng Anh dùng `en-GB` (ngày/tháng/năm)
 * cho cùng thứ tự với tiếng Việt, tránh đọc nhầm 06/10 thành 10 tháng 6.
 */
export function uiLocale(language: string = i18n.language): string {
  return language?.startsWith('en') ? 'en-GB' : 'vi-VN';
}

/**
 * Múi giờ hiển thị (Spec 140 §8c, ST-3): múi giờ người dùng chọn trong Tùy chọn (lưu ở server), chưa chọn thì múi giờ của
 * trình duyệt. `App` đặt giá trị khi đọc preference; mọi chỗ định dạng ngày giờ của app đi qua `dateOptions` để theo nó.
 */
let chosenTimeZone: string | undefined;

/** Múi giờ của trình duyệt (IANA); trình duyệt không cho biết thì null. */
export function browserTimeZone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}

/** Đặt múi giờ người dùng đã chọn (null/rỗng/tên trình duyệt không biết = theo trình duyệt). */
export function setUserTimeZone(value: string | null | undefined): void {
  if (!value) {
    chosenTimeZone = undefined;
    return;
  }
  try {
    new Intl.DateTimeFormat('en', { timeZone: value });
    // Trùng múi giờ của trình duyệt thì như chưa chọn: cùng kết quả, mà `zonedParts` đi đường nhanh.
    chosenTimeZone = value === browserTimeZone() ? undefined : value;
  } catch {
    chosenTimeZone = undefined;
  }
}

/** Múi giờ đang dùng để hiển thị: đã chọn, không thì của trình duyệt, không nữa thì Asia/Ho_Chi_Minh. */
export function userTimeZone(): string {
  return chosenTimeZone ?? browserTimeZone() ?? 'Asia/Ho_Chi_Minh';
}

/** Tùy chọn `Intl.DateTimeFormat`/`toLocale*String` kèm múi giờ đã chọn (không chọn thì để trình duyệt tự dùng của nó). */
export function dateOptions(options: Intl.DateTimeFormatOptions = {}): Intl.DateTimeFormatOptions {
  return chosenTimeZone && !options.timeZone ? { ...options, timeZone: chosenTimeZone } : options;
}

export interface ZonedParts { year: number; month: number; day: number; hour: number; minute: number }

// Một formatter cho mỗi múi giờ: danh sách tin dài gọi hàng trăm lần mỗi lần vẽ.
const partsFormatters = new Map<string, Intl.DateTimeFormat>();
// Kết quả theo múi giờ + phút: cùng các mốc thời gian (thanh bên, dòng tin) được tính lại mỗi lần vẽ, mà `formatToParts`
// chậm; lúc vào app hơn chục lần vẽ liền nhau (Spec 140 D16).
const partsByMinute = new Map<string, ZonedParts>();
const PARTS_CACHE_LIMIT = 5000;

/** Năm, tháng (1–12), ngày, giờ (0–23), phút của một thời điểm theo múi giờ hiển thị (thay cho `getHours()`…, vốn theo
 * múi giờ của máy). */
export function zonedParts(date: Date): ZonedParts {
  // Chưa chọn múi giờ: múi giờ hiển thị là của máy, các getter của `Date` cho đúng kết quả mà không cần `formatToParts`
  // (lúc mở hội thoại, hàng trăm mốc thời gian; Spec 140 D16).
  if (!chosenTimeZone) {
    return { year: date.getFullYear(), month: date.getMonth() + 1, day: date.getDate(), hour: date.getHours(),
      minute: date.getMinutes() };
  }
  const key = chosenTimeZone;
  const cacheKey = `${key}|${Math.floor(date.getTime() / 60_000)}`;
  const cached = partsByMinute.get(cacheKey);
  if (cached) return cached;
  let format = partsFormatters.get(key);
  if (!format) {
    format = new Intl.DateTimeFormat('en-GB', dateOptions({ year: 'numeric', month: 'numeric', day: 'numeric',
      hour: 'numeric', minute: 'numeric', hourCycle: 'h23' }));
    partsFormatters.set(key, format);
  }
  const values: Record<string, number> = {};
  for (const part of format.formatToParts(date)) {
    if (part.type !== 'literal') values[part.type] = Number(part.value);
  }
  const parts = { year: values.year, month: values.month, day: values.day, hour: values.hour % 24, minute: values.minute };
  if (partsByMinute.size >= PARTS_CACHE_LIMIT) partsByMinute.clear();
  partsByMinute.set(cacheKey, parts);
  return parts;
}

const pad2 = (value: number) => String(value).padStart(2, '0');

/** Ngày lịch "YYYY-MM-DD" của một thời điểm theo múi giờ hiển thị (so "hôm nay", gom theo ngày). */
export function calendarDay(value: Date | string): string {
  const date = typeof value === 'string' ? new Date(value) : value;
  if (Number.isNaN(date.getTime())) return '';
  const { year, month, day } = zonedParts(date);
  return `${year}-${pad2(month)}-${pad2(day)}`;
}

/** Giờ "HH:mm" theo múi giờ hiển thị. */
export function clockTime(date: Date): string {
  const { hour, minute } = zonedParts(date);
  return `${pad2(hour)}:${pad2(minute)}`;
}

/** Số ngày lịch từ `date` tới `now` theo múi giờ hiển thị (0 = cùng ngày, 1 = hôm qua). */
export function calendarDaysBetween(date: Date, now: Date = new Date()): number {
  const utcDay = (value: Date) => {
    const { year, month, day } = zonedParts(value);
    return Date.UTC(year, month - 1, day);
  };
  return Math.round((utcDay(now) - utcDay(date)) / 86_400_000);
}

/** Múi giờ IANA trình duyệt biết; trình duyệt cũ không có `supportedValuesOf` thì vài múi giờ hay dùng. */
export function knownTimeZones(): string[] {
  const intl = Intl as typeof Intl & { supportedValuesOf?: (key: 'timeZone') => string[] };
  try {
    const zones = intl.supportedValuesOf?.('timeZone');
    if (zones?.length) return zones;
  } catch { /* trình duyệt cũ */ }
  return ['Asia/Ho_Chi_Minh', 'Asia/Bangkok', 'Asia/Singapore', 'Asia/Tokyo', 'Australia/Sydney', 'Europe/London',
    'Europe/Paris', 'America/New_York', 'America/Los_Angeles', 'UTC'];
}

/** Độ lệch so với UTC của một múi giờ lúc này, dạng "UTC+7", "UTC−3:30", "UTC". */
export function timeZoneOffsetLabel(timeZone: string, at: Date = new Date()): string {
  try {
    const name = new Intl.DateTimeFormat('en-US', { timeZone, timeZoneName: 'shortOffset' }).formatToParts(at)
      .find((item) => item.type === 'timeZoneName')?.value ?? '';
    const label = name.replace(/^GMT/, 'UTC').replace('-', '−');
    // ICU của Windows (Node 24) trả "GMT+0" cho UTC, nơi khác trả "GMT": cùng là "UTC".
    return !label || /^UTC[+−]0(?::00)?$/.test(label) ? 'UTC' : label;
  } catch {
    return '';
  }
}

/** Ngày giờ đầy đủ; chuỗi không phải ngày hợp lệ thì trả nguyên văn. */
export function formatDateTime(value: string, language?: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(uiLocale(language), dateOptions());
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
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleTimeString(uiLocale(language), dateOptions());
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
