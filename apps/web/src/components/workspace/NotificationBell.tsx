import React, { useState, useRef, useEffect, useId } from 'react';
import { useTranslation } from 'react-i18next';
import { usePresence } from '../../lib/motion';
import { ApiError, NotificationView } from '../../api/client';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, SkeletonList } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { Bell, ArrowRight, X } from 'lucide';
import { previewText } from './displayText';
import { useHumanizeRefs } from './identityDisplay';
import { formatDateTime, formatRelativeTime } from '../../lib/locale';

/** Kind notification platform hiển thị (Spec 011 §3); kind lạ dùng nhãn chung. */
// Spec 063 §3: `agent.message` (agent gọi `notify`), `routine.failed` (routine chạy lỗi).
const KNOWN_KINDS = ['task.assigned', 'task.cancelled', 'routine.alert', 'routine.failed', 'request.failed', 'approval.requested',
  'access.requested', 'room.question', 'room.mention', 'template_change.requested', 'template_change.decided', 'agent.message',
  // Spec 065 §9: ticket mới (người xử lý) và bình luận/đổi trạng thái (phía bên kia).
  'ticket.created', 'ticket.updated',
  // Spec 085: người nhận đã gửi kết quả việc giao qua effect mà agent không mở được lượt mới.
  'task.result',
  // Spec 122 §4: admin được báo khi tổ chức dùng 80% và 100% hạn mức chi tiêu tháng.
  'org.usage.warning', 'org.usage.cap_reached',
  // Spec 113: bản xuất dữ liệu của tổ chức xong hoặc lỗi; tổ chức được lên lịch xóa hoặc hủy lịch (mở Cài đặt › Dữ liệu).
  'org.export_ready', 'org.export_failed', 'org.deletion_scheduled', 'org.deletion_cancelled',
  // Spec 168 §1: agent trả lời xong việc của bạn / đang hỏi bạn (mở hội thoại).
  'request.finished', 'request.question'];

export function notificationKindKey(kind: string): string {
  return `notifications.kinds.${KNOWN_KINDS.includes(kind) ? kind.replaceAll('.', '_') : 'other'}`;
}

/** Màu chữ của nhãn kind (không dùng badge nền); kind khác dùng màu chữ phụ. Việc chờ chính bạn quyết định (phê duyệt,
 * quyền, câu hỏi trong phòng) dùng `--decide` (hướng A); ticket mới vẫn dùng amber. */
const KIND_TONE: Record<string, string> = {
  'request.failed': 'text-[var(--red)]',
  'org.usage.cap_reached': 'text-[var(--red)]',
  'org.usage.warning': 'text-[var(--amber)]',
  'task.cancelled': 'text-[var(--red)]',
  'approval.requested': 'text-[var(--decide)]',
  'access.requested': 'text-[var(--decide)]',
  'task.assigned': 'text-[var(--info)]',
  'task.result': 'text-[var(--info)]',
  'routine.alert': 'text-[var(--green)]',
  'routine.failed': 'text-[var(--red)]',
  'agent.message': 'text-[var(--info)]',
  'room.question': 'text-[var(--decide)]',
  'request.question': 'text-[var(--decide)]',
  'request.finished': 'text-[var(--green)]',
  'room.mention': 'text-[var(--info)]',
  'ticket.created': 'text-[var(--amber)]',
  'ticket.updated': 'text-[var(--info)]',
  'org.export_ready': 'text-[var(--green)]',
  'org.export_failed': 'text-[var(--red)]',
  'org.deletion_scheduled': 'text-[var(--red)]',
  'org.deletion_cancelled': 'text-[var(--green)]',
};

/** Số trên chuông: quá 99 thì hiện "99+" để badge không phình ra đè nút bên cạnh. */
const BELL_COUNT_MAX = 99;

interface NotificationBellProps {
  /** Dữ liệu thật từ GET /api/v1/notifications (recipient resolve từ X-Dev-User): cả mục đã đọc (lịch sử). */
  notifications: NotificationView[];
  /** Số trên chuông từ GET /api/v1/notifications/unread-count (Spec 096 §2), không đếm từ danh sách. */
  unreadCount: number;
  /** Bảng thông báo mở/đóng: App chỉ đọc lại lịch sử khi bảng đang mở và đọc lại số khi mở. */
  onOpenChange?: (open: boolean) => void;
  notificationsLoading: boolean;
  notificationsError: ApiError | null;
  onReloadNotifications: () => void;
  onOpenNotificationTarget: (notification: NotificationView) => void;
  /** Đánh dấu đã đọc mọi thông báo chưa đọc; không truyền thì ẩn nút. */
  onMarkAllNotificationsRead?: () => void;
  onViewAllTasks?: () => void;
  /** Nhãn nút footer thay cho "Xem tất cả công việc" (admin: "Mở Tickets" — trang Công việc không mở được với admin). */
  viewAllLabel?: string;
}

const NotificationBellView: React.FC<NotificationBellProps> = ({
  notifications,
  unreadCount,
  onOpenChange,
  notificationsLoading,
  notificationsError,
  onReloadNotifications,
  onOpenNotificationTarget,
  onMarkAllNotificationsRead,
  onViewAllTasks,
  viewAllLabel,
}) => {
  const { t } = useTranslation();
  // Dòng thông báo có thể chứa id agent (tiêu đề phiếu do platform dựng): hiện tên hiển thị.
  const humanize = useHumanizeRefs();
  const [isNotificationsOpen, setIsNotificationsOpen] = useState(false);
  // Đóng bảng thông báo: mờ đi một chút rồi mới gỡ (lib/motion.ts).
  const notificationsPresence = usePresence(isNotificationsOpen);
  const notificationRef = useRef<HTMLDivElement>(null);
  const notificationBellRef = useRef<HTMLButtonElement>(null);
  const notificationPanelRef = useRef<HTMLDivElement>(null);
  const notificationsTitleId = useId();
  const unreadDescriptionId = useId();
  const onOpenChangeRef = useRef(onOpenChange);
  onOpenChangeRef.current = onOpenChange;

  useEffect(() => { onOpenChangeRef.current?.(isNotificationsOpen); }, [isNotificationsOpen]);

  const FOCUSABLE_SELECTOR =
    'button:not([disabled]), [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

  // Popover khai báo role="dialog" aria-modal="true" nên phải cư xử như dialog thật: focus vào
  // trong khi mở, giữ Tab bên trong panel, và trả focus về nút chuông khi đóng (Escape/click ngoài).
  useEffect(() => {
    if (!isNotificationsOpen) return;

    const panel = notificationPanelRef.current;
    panel?.querySelector<HTMLElement>(FOCUSABLE_SELECTOR)?.focus();

    const handleClickOutside = (event: MouseEvent) => {
      if (
        notificationRef.current &&
        !notificationRef.current.contains(event.target as Node)
      ) {
        setIsNotificationsOpen(false);
      }
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsNotificationsOpen(false);
        return;
      }
      if (event.key !== 'Tab' || !panel) return;
      const focusables = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
      notificationBellRef.current?.focus();
    };
  }, [isNotificationsOpen]);

  return (
    <div ref={notificationRef} className="relative">
      <button
        ref={notificationBellRef}
        type="button"
        onClick={() => setIsNotificationsOpen((prev) => !prev)}
        className={`chrome-bubble glass relative ${isNotificationsOpen ? 'glass-strong' : ''}`}
        aria-label={t('common.notifications', 'Notifications')}
        // Số chưa đọc đọc kèm tên nút (aria-label che chữ "3" trong badge).
        aria-describedby={unreadCount > 0 ? unreadDescriptionId : undefined}
        aria-haspopup="dialog"
        aria-expanded={isNotificationsOpen}
      >
        <MorphIcon icon={Bell} size={16} />
        {/* Số vẽ bằng CSS (`data-count`, ::after) để không thành chữ của nút (WCAG 2.5.3); số chưa đọc đọc qua describedby. */}
        {unreadCount > 0 && (
          <span className="bell-count" aria-hidden data-count={unreadCount > BELL_COUNT_MAX ? `${BELL_COUNT_MAX}+` : String(unreadCount)} />
        )}
      </button>
      {unreadCount > 0 && <span id={unreadDescriptionId} hidden>{t('notifications.unreadCount', { count: unreadCount })}</span>}

      {/* Popup Panel */}
      {notificationsPresence.mounted && (
        <div
          ref={notificationPanelRef}
          // < 640px: panel neo theo khung nhìn (cách mép 8px) — neo theo nút chuông thì bề ngang 320px tràn mép trái.
          className={`glass glass-strong fixed inset-x-2 top-[calc(var(--chrome-top)+0.5rem)] sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-2 sm:w-96 rounded-[var(--radius-glass-lg)] z-50 overflow-hidden ${
            notificationsPresence.closing ? 'animate-fadeOut pointer-events-none' : 'animate-fadeIn'}`}
          role={notificationsPresence.closing ? undefined : 'dialog'}
          aria-modal={notificationsPresence.closing ? undefined : 'true'}
          aria-hidden={notificationsPresence.closing || undefined}
          inert={notificationsPresence.closing || undefined}
          aria-labelledby={notificationsTitleId}
        >
          {/* Header */}
          <div className="flex items-center justify-between gap-2 py-1.5 pl-4 pr-1.5 border-b border-[var(--border)]">
            <h2 id={notificationsTitleId} className="whitespace-nowrap font-semibold text-sm text-[var(--foreground)]">
              {t('common.notifications', 'Thông báo')}
            </h2>
            <button
              type="button"
              onClick={() => setIsNotificationsOpen(false)}
              className="icon-button flex-none"
              aria-label={t('common.close')}
            >
              <MorphIcon icon={X} size={14} />
            </button>
          </div>

          {/* Danh sách thông báo thật */}
          <div className="max-h-80 overflow-y-auto divide-y divide-[var(--border)]">
            {notificationsError && (
              <div className="p-3">
                <ApiErrorBanner error={notificationsError} onRetry={onReloadNotifications} />
              </div>
            )}
            {notificationsLoading && <LoadingRegion loading label={t('notifications.loading')}
              skeleton={<SkeletonList rows={3} lines={2} className="divide-y divide-[var(--border)]" rowClassName="py-2.5 pl-6 pr-4" />} />}
            {!notificationsLoading && !notificationsError && notifications.length > 0 &&
              [...notifications].sort((a, b) => b.sequence - a.sequence).map((item) => (
                <div
                  key={item.notification_id}
                  role="button"
                  tabIndex={0}
                  data-kind={item.kind}
                  aria-label={`${t(notificationKindKey(item.kind))}: ${previewText(humanize(item.summary), Infinity)}${
                    item.read_at ? '' : `, ${t('notifications.unread')}`}`}
                  onClick={() => {
                    onOpenNotificationTarget(item);
                    setIsNotificationsOpen(false);
                  }}
                  onKeyDown={(event) => {
                    if (event.key !== 'Enter' && event.key !== ' ') return;
                    event.preventDefault();
                    onOpenNotificationTarget(item);
                    setIsNotificationsOpen(false);
                  }}
                  className="relative cursor-pointer py-2.5 pl-6 pr-4 text-left transition-colors hover:bg-[var(--secondary)]/60 group"
                >
                  {/* Chấm = chưa đọc; đã đọc thì chữ nhạt đi, không cần icon trạng thái. */}
                  {!item.read_at && <span aria-hidden className="absolute left-2.5 top-[15px] h-1.5 w-1.5 rounded-full bg-[var(--info)]" />}
                  <p title={previewText(humanize(item.summary), Infinity)} className={`line-clamp-2 break-words text-xs leading-snug group-hover:underline ${
                    item.read_at ? 'text-[var(--muted-foreground)]' : 'font-medium text-[var(--foreground)]'
                  }`}>
                    {previewText(humanize(item.summary))}
                  </p>
                  {/* Bấm thông báo là đánh dấu đã đọc (App.handleOpenNotificationTarget), không cần nút riêng. */}
                  <div className="mt-1 flex items-baseline justify-between gap-2 text-xs">
                    <span className={KIND_TONE[item.kind] ?? 'text-[var(--muted-foreground)]'}>{t(notificationKindKey(item.kind))}</span>
                    {/* Spec 096 §3: giờ tương đối, giờ đầy đủ khi rê chuột. */}
                    <time dateTime={item.created_at} title={formatDateTime(item.created_at)}
                      className="flex-none text-2xs text-[var(--muted-foreground)]">{formatRelativeTime(item.created_at)}</time>
                  </div>
                </div>
              ))}
            {!notificationsLoading && !notificationsError && notifications.length === 0 && (
              <div className="p-8 text-center text-[var(--muted-foreground)] text-xs">
                <MorphIcon icon={Bell} size={28} className="mx-auto mb-2 opacity-40" />
                <p className="font-medium text-[var(--foreground)]">
                  {t('notifications.empty')}
                </p>
                <p className="text-xs mt-1 text-[var(--muted-foreground)]">
                  {t('notifications.emptyHint')}
                </p>
              </div>
            )}
          </div>

          {/* Footer: Đọc tất cả (trái) · Xem tất cả công việc / Mở Tickets (phải) */}
          {(onViewAllTasks || (onMarkAllNotificationsRead && unreadCount > 0)) && (
            <div className="flex items-center justify-between gap-2 border-t border-[var(--border)] p-2">
              {onMarkAllNotificationsRead && unreadCount > 0 && (
                <button
                  type="button"
                  onClick={onMarkAllNotificationsRead}
                  className="cursor-pointer rounded-lg px-3 py-1.5 text-xs font-medium text-[var(--muted-foreground)] transition-colors hover:bg-[var(--secondary)] hover:text-[var(--foreground)]"
                >
                  {t('notifications.markAllRead')}
                </button>
              )}
              {onViewAllTasks && (
                <button
                  type="button"
                  onClick={() => {
                    onViewAllTasks();
                    setIsNotificationsOpen(false);
                  }}
                  className="ml-auto flex cursor-pointer items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium text-[var(--foreground)] transition-colors hover:bg-[var(--secondary)]"
                >
                  <span>{viewAllLabel ?? t('notifications.viewAllTasks')}</span>
                  <MorphIcon icon={ArrowRight} size={12} />
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

/** Memo: App render lại theo mọi event SSE/đổi state; chuông chỉ render lại khi prop của nó đổi. */
export const NotificationBell = React.memo(NotificationBellView);
