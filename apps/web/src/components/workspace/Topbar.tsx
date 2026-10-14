import React, { useState, useRef, useEffect, useId } from 'react';
import { useTranslation } from 'react-i18next';
import { usePresence } from '../../lib/motion';
import { useSidebarCollapsed } from '../../lib/sidebarCollapse';
import { NavPage } from '../../types/cai-workspace';
import { ApiError, NotificationView } from '../../api/client';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, SkeletonList } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import {
  Sun,
  Moon,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Bell,
  ArrowRight,
  X,
  Languages,
} from 'lucide';
import { changeLanguage } from '../../i18n';
import { useHumanizeRefs } from './identityDisplay';

/** Kind notification platform hiển thị (Spec 011 §3); kind lạ dùng nhãn chung. */
// Spec 063 §3: `agent.message` (agent gọi `notify`), `routine.failed` (routine chạy lỗi).
const KNOWN_KINDS = ['task.assigned', 'task.cancelled', 'routine.alert', 'routine.failed', 'request.failed', 'approval.requested',
  'access.requested', 'room.question', 'room.mention', 'template_change.requested', 'template_change.decided', 'agent.message',
  // Spec 065 §9: ticket mới (người xử lý) và bình luận/đổi trạng thái (phía bên kia).
  'ticket.created', 'ticket.updated'];

export function notificationKindKey(kind: string): string {
  return `notifications.kinds.${KNOWN_KINDS.includes(kind) ? kind.replace('.', '_') : 'other'}`;
}

/** Màu chữ của nhãn kind (không dùng badge nền); kind khác dùng màu chữ phụ. Việc chờ người xử lý (phê duyệt, quyền,
 * ticket mới) dùng amber. */
const KIND_TONE: Record<string, string> = {
  'request.failed': 'text-[var(--red)]',
  'task.cancelled': 'text-[var(--red)]',
  'approval.requested': 'text-[var(--amber)]',
  'access.requested': 'text-[var(--amber)]',
  'task.assigned': 'text-[var(--info)]',
  'routine.alert': 'text-[var(--green)]',
  'routine.failed': 'text-[var(--red)]',
  'agent.message': 'text-[var(--info)]',
  'room.question': 'text-[var(--amber)]',
  'room.mention': 'text-[var(--info)]',
  'ticket.created': 'text-[var(--amber)]',
  'ticket.updated': 'text-[var(--info)]',
};

/** Số trên chuông: quá 99 thì hiện "99+" để badge không phình ra đè nút bên cạnh. */
const BELL_COUNT_MAX = 99;

interface TopbarProps {
  currentPage: NavPage;
  theme: 'light' | 'dark';
  onToggleTheme: () => void;
  /** Mobile (< 768px): mở/đóng drawer sidebar; desktop: thu/hiện cột sidebar. */
  onToggleSidebar: () => void;
  isInspectorOpen: boolean;
  onToggleInspector: () => void;
  /** false trên các trang mà panel chi tiết agent/task không liên quan (tools, settings, conversation…). */
  showInspectorToggle?: boolean;
  /** Dữ liệu thật từ GET /api/v1/notifications (recipient resolve từ X-Dev-User). */
  notifications: NotificationView[];
  notificationsLoading: boolean;
  notificationsError: ApiError | null;
  onReloadNotifications: () => void;
  onOpenNotificationTarget: (notification: NotificationView) => void;
  /** Đánh dấu đã đọc mọi thông báo chưa đọc; không truyền thì ẩn nút. */
  onMarkAllNotificationsRead?: () => void;
  onViewAllTasks?: () => void;
  /** Nhãn nút footer thay cho "Xem tất cả công việc" (admin: "Mở Tickets" — trang Công việc không mở được với admin). */
  viewAllLabel?: string;
  /** Tiêu đề thay cho tên trang (phòng đang mở: "# <tên phòng>"). */
  title?: string;
  /** Chỗ trống cạnh tiêu đề cho thanh của màn đang mở (phòng: thành viên, việc đang chạy) — xem `TopbarSlot`. */
  slotRef?: (element: HTMLElement | null) => void;
  /** Dải thông báo mảnh cạnh nút thao tác (Spec 057 Q1: "Đang dùng tài khoản mẫu"). */
  notice?: React.ReactNode;
}

const TopbarView: React.FC<TopbarProps> = ({
  currentPage,
  theme,
  onToggleTheme,
  onToggleSidebar,
  isInspectorOpen,
  onToggleInspector,
  showInspectorToggle = true,
  notifications,
  notificationsLoading,
  notificationsError,
  onReloadNotifications,
  onOpenNotificationTarget,
  onMarkAllNotificationsRead,
  onViewAllTasks,
  viewAllLabel,
  title,
  slotRef,
  notice,
}) => {
  const { t, i18n } = useTranslation();
  const sidebarCollapsed = useSidebarCollapsed();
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

  const isVi = i18n.language.startsWith('vi');

  const toggleLanguage = () => {
    const nextLang = isVi ? 'en' : 'vi';
    changeLanguage(nextLang);
  };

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

  const pageTitle = title ?? t(`topbar.titles.${currentPage}`);

  // Đếm theo thông báo chưa đọc thật (read_at == null), không suy từ dữ liệu mô phỏng.
  const unreadCount = notifications.filter((item) => !item.read_at).length;

  return (
    <header className="topbar">
      {/* Mobile (< 768px): mở drawer sidebar (xem .sidebar-mobile-open); desktop: thu/hiện sidebar (.sidebar-collapsed). */}
      <button
        type="button"
        onClick={onToggleSidebar}
        className="icon-button md:hidden -ml-1 flex-none"
        aria-label={t('common.toggleSidebar', 'Mở menu')}
      >
        <MorphIcon icon={Menu} size={18} />
      </button>
      <button
        type="button"
        onClick={onToggleSidebar}
        data-testid="sidebar-collapse-toggle"
        aria-pressed={!sidebarCollapsed}
        className="icon-button sidebar-collapse-toggle -ml-1 flex-none"
        aria-label={sidebarCollapsed ? t('common.showSidebar') : t('common.hideSidebar')}
      >
        <MorphIcon icon={sidebarCollapsed ? PanelLeftOpen : PanelLeftClose} size={18} />
      </button>

      {/* Breadcrumb: cắt gọn một dòng để không phá chiều cao cố định của header khi tên trang dài */}
      <div className="breadcrumb">
        {/* Tiêu đề trang 18px: bậc rõ so với tiêu đề thẻ (14px) và chữ thân (13px). */}
        <h1 className="block truncate text-[18px] font-semibold leading-tight tracking-tight text-[var(--foreground)]">{pageTitle}</h1>
      </div>
      {slotRef && <div ref={slotRef} data-testid="topbar-slot" className="flex min-w-0 flex-none items-center gap-2 empty:hidden" />}

      {/* Actions */}
      <div className="top-actions ml-auto flex items-center gap-2">
        {notice}
        {/* Notifications Popover */}
        <div ref={notificationRef} className="relative">
          <button
            ref={notificationBellRef}
            type="button"
            onClick={() => setIsNotificationsOpen((prev) => !prev)}
            className={`icon-button relative ${isNotificationsOpen ? 'bg-[var(--secondary)] text-[var(--foreground)]' : ''}`}
            aria-label={t('common.notifications', 'Notifications')}
            // Số chưa đọc đọc kèm tên nút (aria-label che chữ "3" trong badge).
            aria-describedby={unreadCount > 0 ? unreadDescriptionId : undefined}
            aria-haspopup="dialog"
            aria-expanded={isNotificationsOpen}
          >
            <MorphIcon icon={Bell} size={16} />
            {unreadCount > 0 && (
              <span className="bell-count" aria-hidden>
                {unreadCount > BELL_COUNT_MAX ? `${BELL_COUNT_MAX}+` : unreadCount}
              </span>
            )}
          </button>
          {unreadCount > 0 && <span id={unreadDescriptionId} hidden>{t('notifications.unreadCount', { count: unreadCount })}</span>}

          {/* Popup Panel */}
          {notificationsPresence.mounted && (
            <div
              ref={notificationPanelRef}
              // < 640px: panel neo theo khung nhìn (cách mép 8px) — neo theo nút chuông thì bề ngang 320px tràn mép trái.
              className={`fixed inset-x-2 top-[calc(var(--topbar-height)+0.5rem)] sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-2 sm:w-96 rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-2xl z-50 overflow-hidden ${
                notificationsPresence.closing ? 'animate-fadeOut pointer-events-none' : 'animate-fadeIn'}`}
              role={notificationsPresence.closing ? undefined : 'dialog'}
              aria-modal={notificationsPresence.closing ? undefined : 'true'}
              aria-hidden={notificationsPresence.closing || undefined}
              inert={notificationsPresence.closing || undefined}
              aria-labelledby={notificationsTitleId}
            >
              {/* Header */}
              <div className="flex items-center justify-between gap-2 py-1.5 pl-4 pr-1.5 border-b border-[var(--border)] bg-[var(--card)]">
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
                      aria-label={`${t(notificationKindKey(item.kind))}: ${humanize(item.summary)}${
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
                      <p className={`line-clamp-2 break-words text-xs leading-snug group-hover:underline ${
                        item.read_at ? 'text-[var(--muted-foreground)]' : 'font-medium text-[var(--foreground)]'
                      }`}>
                        {humanize(item.summary)}
                      </p>
                      {/* Bấm thông báo là đánh dấu đã đọc (App.handleOpenNotificationTarget), không cần nút riêng. */}
                      <div className={`mt-1 text-xs ${KIND_TONE[item.kind] ?? 'text-[var(--muted-foreground)]'}`}>
                        {t(notificationKindKey(item.kind))}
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
                <div className="flex items-center justify-between gap-2 border-t border-[var(--border)] bg-[var(--card)] p-2">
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

        {/* Theme Toggle */}
        <button
          type="button"
          onClick={onToggleTheme}
          className="icon-button"
          aria-label={theme === 'light' ? t('common.switchToDark', 'Chuyển sang giao diện Tối') : t('common.switchToLight', 'Chuyển sang giao diện Sáng')}
        >
          <MorphIcon icon={theme === 'light' ? Moon : Sun} size={16} spring="snappy" />
        </button>

        {/* Nút chuyển đổi ngôn ngữ VI / EN: icon ngôn ngữ + mã chữ thường-đậm vừa, để không trông như chữ viết tắt trên avatar. */}
        <button
          type="button"
          onClick={toggleLanguage}
          className="flex h-8 min-w-[32px] cursor-pointer items-center justify-center gap-1 rounded-[var(--radius-md)] px-2 text-[var(--muted-foreground)] transition-colors hover:bg-[var(--secondary)] hover:text-[var(--foreground)]"
          aria-label={t('common.switchLanguage')}
          title={t('common.switchLanguage')}
        >
          <MorphIcon icon={Languages} size={15} />
          <span aria-hidden="true" className="text-xs font-medium">{isVi ? 'VI' : 'EN'}</span>
        </button>

        {/* Inspector Toggle — chỉ hiện ở trang có panel chi tiết agent/task liên quan */}
        {showInspectorToggle && (
          <button
            type="button"
            onClick={onToggleInspector}
            className={`icon-button ${isInspectorOpen ? 'text-[var(--foreground)] bg-[var(--secondary)]' : ''}`}
            aria-label={isInspectorOpen ? t('common.collapseInspector', 'Collapse Inspector') : t('common.expandInspector', 'Expand Inspector')}
          >
            <MorphIcon icon={isInspectorOpen ? PanelRightClose : PanelRightOpen} size={16} spring="snappy" />
          </button>
        )}
      </div>
    </header>
  );
};

/** Memo: App render lại theo mọi event SSE/đổi state; Topbar chỉ render lại khi prop của nó đổi. */
export const Topbar = React.memo(TopbarView);
