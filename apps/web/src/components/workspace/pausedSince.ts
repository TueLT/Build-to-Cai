import { useTranslation } from 'react-i18next';
import { dateOptions, zonedParts } from '../../lib/locale';

/**
 * Spec 045 (quyết định 02/10/2026): request tạm dừng không hết hạn nên luôn hiện rõ "Đã tạm dừng từ <thời gian>" ở
 * Workspace, sidebar và dòng trạng thái của hội thoại. `paused_at` do API trả (lúc cây run vào trạng thái dừng).
 *
 * Cùng ngày → `giờ:phút`; khác ngày → `giờ:phút ngày/tháng`; khác năm → thêm `/năm`.
 */
export function formatPausedSince(value: string, language: string, now: Date = new Date()): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const locale = language === 'en' ? 'en-GB' : 'vi-VN';
  const time = date.toLocaleTimeString(locale, dateOptions({ hour: '2-digit', minute: '2-digit' }));
  const at = zonedParts(date);
  const today = zonedParts(now);
  if (at.year === today.year && at.month === today.month && at.day === today.day) return time;
  // Ngày/tháng dựng tay: Intl của vi-VN cho "30-09" khi bỏ năm.
  const pad = (value: number) => String(value).padStart(2, '0');
  const day = `${pad(at.day)}/${pad(at.month)}`;
  return `${time} ${day}${at.year !== today.year ? `/${at.year}` : ''}`;
}

/** Nhãn "Đã tạm dừng từ …" theo ngôn ngữ hiện tại. */
export function usePausedSinceLabel(): (pausedAt: string) => string {
  const { t, i18n } = useTranslation();
  return (pausedAt) => t('conversation.pause.pausedSince', { time: formatPausedSince(pausedAt, i18n.language) });
}
