import React from 'react';
import { useTranslation } from 'react-i18next';
import { CircleAlert, CircleCheck, Info, TriangleAlert, X } from 'lucide';
import { MorphIcon } from './MorphIcon';

export type AlertSeverity = 'info' | 'success' | 'warning' | 'error';

/** Màu theo mức: nền nhạt (`-soft`), viền mảnh pha từ màu chính, vạch đầu dòng và icon dùng màu chính. */
const TONE: Record<AlertSeverity, { color: string; soft: string; icon: typeof Info }> = {
  info: { color: 'var(--info)', soft: 'var(--info-soft)', icon: Info },
  success: { color: 'var(--green)', soft: 'var(--green-soft)', icon: CircleCheck },
  warning: { color: 'var(--amber)', soft: 'var(--amber-soft)', icon: TriangleAlert },
  error: { color: 'var(--red)', soft: 'var(--red-soft)', icon: CircleAlert },
};

export interface InlineAlertProps {
  severity?: AlertSeverity;
  /** Một câu ngắn. */
  children: React.ReactNode;
  /** Hành động ở cuối dòng (vd. nút "Xem", "Thử lại"). */
  action?: React.ReactNode;
  /** Có thì hiện nút đóng — chỉ truyền khi ẩn thông báo là an toàn (không làm mất thông tin người dùng cần). */
  onClose?: () => void;
  /**
   * Vùng live cho thông báo chèn động: `alert` khi cần ngắt ngay (lỗi, chặn thao tác), `status` cho cập nhật mang tính
   * thông tin (đã lưu…). Để trống cho thông báo tĩnh có sẵn lúc tải trang — không cần live region.
   */
  live?: 'alert' | 'status';
  className?: string;
}

/**
 * Thông báo nằm trong luồng nội dung (kiểu MUI `<Alert>`): nền nhạt theo mức, icon cùng mức, vạch màu mảnh ở mép đầu dòng,
 * một câu ngắn, hành động tùy chọn ở cuối và nút đóng khi được phép.
 */
export function InlineAlert({ severity = 'info', children, action, onClose, live, className = '' }: InlineAlertProps) {
  const { t } = useTranslation();
  const tone = TONE[severity];
  return (
    <div role={live} data-severity={severity}
      className={`flex items-center gap-2.5 rounded-[var(--radius-md)] border border-s-[3px] py-2 pe-2 ps-3 text-[13px] text-[var(--foreground)] ${className}`}
      style={{
        background: tone.soft,
        borderColor: `color-mix(in srgb, ${tone.color} 22%, transparent)`,
        borderInlineStartColor: tone.color,
      }}>
      <span aria-hidden="true" className="flex flex-none" style={{ color: tone.color }}><MorphIcon icon={tone.icon} size={16} /></span>
      <div className="min-w-0 flex-1">{children}</div>
      {action ? <div className="flex flex-none items-center">{action}</div> : null}
      {onClose ? (
        <button type="button" onClick={onClose} aria-label={t('common.close')}
          className="grid h-7 w-7 flex-none place-items-center rounded-[var(--radius-sm)] text-[var(--muted-foreground)] hover:bg-[color-mix(in_srgb,var(--foreground)_6%,transparent)] hover:text-[var(--foreground)] [@media(pointer:coarse)]:h-11 [@media(pointer:coarse)]:w-11">
          <MorphIcon icon={X} size={14} />
        </button>
      ) : null}
    </div>
  );
}
