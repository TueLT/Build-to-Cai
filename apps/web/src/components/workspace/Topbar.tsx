import React, { useState, useRef, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage } from '../../types/cai-workspace';
import { ApiError, NotificationView } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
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
  CheckCircle2,
  Clock,
  ArrowRight,
  X,
} from 'lucide';
import { changeLanguage } from '../../i18n';
import { useHumanizeRefs } from './identityDisplay';

/** Kind notification platform hiển thị (Spec 011 §3); kind lạ dùng nhãn chung. */
const KNOWN_KINDS = ['task.assigned', 'task.cancelled', 'routine.alert', 'request.failed', 'approval.requested', 'access.requested',
  'room.question', 'room.mention', 'template_change.requested', 'template_change.decided'];

export function notificationKindKey(kind: string): string {
  return `notifications.kinds.${KNOWN_KINDS.includes(kind) ? kind.replace('.', '_') : 'other'}`;
}

const KIND_TONE: Record<string, string> = {
  'request.failed': 'red',
  'task.cancelled': 'red',
  'approval.requested': 'amber',
  'access.requested': 'amber',
  'task.assigned': 'blue',
  'routine.alert': 'green',
  'room.question': 'amber',
  'room.mention': 'blue',
};

interface TopbarProps {
  currentPage: NavPage;
  theme: 'light' | 'dark';
  onToggleTheme: () => void;
  /** Mobile (< 768px): mở/đóng drawer sidebar; desktop: thu/hiện cột sidebar. */
  onToggleSidebar: () => void;
  /** Desktop: sidebar đang thu (nút đổi biểu tượng/nhãn). */
  sidebarCollapsed?: boolean;
  isInspectorOpen: boolean;
  onToggleInspector: () => void;
  /** false trên các trang mà panel chi tiết agent/task không liên quan (tools, settings, conversation…). */
  showInspectorToggle?: boolean;
  /** Dữ liệu thật từ GET /api/v1/notifications (recipient resolve từ X-Dev-User). */
  notifications: NotificationView[];
  notificationsLoading: boolean;
  notificationsError: ApiError | null;
  onReloadNotifications: () => void;
  onMarkNotificationRead: (notificationId: string) => void;
  onOpenNotificationTarget: (notification: NotificationView) => void;
  onViewAllTasks?: () => void;
  /** Tiêu đề thay cho tên trang (phòng đang mở: "# <tên phòng>"). */
  title?: string;
  /** Chỗ trống cạnh tiêu đề cho thanh của màn đang mở (phòng: thành viên, việc đang chạy) — xem `TopbarSlot`. */
  slotRef?: (element: HTMLElement | null) => void;
  /** Dải thông báo mảnh cạnh nút thao tác (Spec 057 Q1: "Đang dùng tài khoản mẫu"). */
  notice?: React.ReactNode;
}

export const Topbar: React.FC<TopbarProps> = ({
  currentPage,
  theme,
  onToggleTheme,
  onToggleSidebar,
  sidebarCollapsed = false,
  isInspectorOpen,
  onToggleInspector,
  showInspectorToggle = true,
  notifications,
  notificationsLoading,
  notificationsError,
  onReloadNotifications,
  onMarkNotificationRead,
  onOpenNotificationTarget,
  onViewAllTasks,
  title,
  slotRef,
  notice,
}) => {
  const { t, i18n } = useTranslation();
  // Dòng thông báo có thể chứa id agent (tiêu đề phiếu do platform dựng): hiện tên hiển thị.
  const humanize = useHumanizeRefs();
  const [isNotificationsOpen, setIsNotificationsOpen] = useState(false);
  const notificationRef = useRef<HTMLDivElement>(null);
  const notificationBellRef = useRef<HTMLButtonElement>(null);
  const notificationPanelRef = useRef<HTMLDivElement>(null);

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

  const pageTitles: Record<NavPage, string> = {
    workspace: 'Không gian làm việc',
    conversation: 'Hội thoại',
    tasks: 'Nhiệm vụ',
    agents: 'Tác tử',
    members: 'Thành viên',
    admin: 'Quản trị',
    template: 'Cấu hình Template',
    settings: 'Cài đặt',
    telegram: 'Telegram',
  };

  const pageTitle = title ?? t(`topbar.titles.${currentPage}`, {
    defaultValue: pageTitles[currentPage],
  });

  // Đếm theo thông báo chưa đọc thật (read_at == null), không suy từ dữ liệu mô phỏng.
  const unreadCount = notifications.filter((item) => !item.read_at).length;
  const pendingApprovalCount = notifications.filter((item) => item.kind === 'approval.requested' && !item.read_at).length;

  return (
    <header className="topbar">
      {/* Mobile (< 768px): mở drawer sidebar (xem .sidebar-mobile-open); desktop: thu/hiện sidebar (.sidebar-collapsed). */}
      <button
        type="button"
        onClick={onToggleSidebar}
        className="icon-button md:hidden -ml-1 flex-none"
        title={t('common.toggleSidebar', 'Mở menu')}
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
        title={sidebarCollapsed ? t('common.showSidebar') : t('common.hideSidebar')}
        aria-label={sidebarCollapsed ? t('common.showSidebar') : t('common.hideSidebar')}
      >
        <MorphIcon icon={sidebarCollapsed ? PanelLeftOpen : PanelLeftClose} size={18} />
      </button>

      {/* Breadcrumb: cắt gọn một dòng để không phá chiều cao cố định của header khi tên trang dài */}
      <div className="breadcrumb">
        <h1 className="block truncate font-bold text-[var(--foreground)]">{pageTitle}</h1>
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
            title={t('common.notifications', 'Notifications')}
            aria-label={t('common.notifications', 'Notifications')}
            aria-haspopup="dialog"
            aria-expanded={isNotificationsOpen}
          >
            <MorphIcon icon={Bell} size={16} />
            {unreadCount > 0 && <span className="bell-count">{unreadCount}</span>}
          </button>

          {/* Popup Panel */}
          {isNotificationsOpen && (
            <div
              ref={notificationPanelRef}
              className="absolute right-0 top-full mt-2 w-80 sm:w-96 rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-2xl z-50 overflow-hidden animate-fadeIn"
              role="dialog"
              aria-modal="true"
              aria-label={t('common.notifications', 'Notifications')}
            >
              {/* Header */}
              <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-[var(--border)] bg-[var(--card)]">
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <span className="whitespace-nowrap font-semibold text-sm text-[var(--foreground)]">
                    {t('common.notifications', 'Thông báo')}
                  </span>
                  {unreadCount > 0 && (
                    <span className="whitespace-nowrap text-[10px] font-bold px-2 py-0.5 rounded-full bg-[var(--amber-soft)] text-[var(--amber)] dark:bg-[var(--amber)]/20 border border-[var(--amber)]/30">
                      {unreadCount} {t('notifications.unread')}
                    </span>
                  )}
                  {pendingApprovalCount > 0 && (
                    <span className="badge amber whitespace-nowrap text-[10px]">{t('notifications.pendingApprovals', { count: pendingApprovalCount })}</span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => setIsNotificationsOpen(false)}
                  className="flex-none p-1 rounded-md text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--secondary)] transition-colors cursor-pointer"
                  aria-label={isVi ? 'Đóng' : 'Close'}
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
                {notificationsLoading && <ApiLoading label={t('notifications.loading')} />}
                {!notificationsLoading && !notificationsError && notifications.length > 0 &&
                  [...notifications].sort((a, b) => b.sequence - a.sequence).map((item) => (
                    <div
                      key={item.notification_id}
                      role="button"
                      tabIndex={0}
                      data-kind={item.kind}
                      aria-label={`${t(notificationKindKey(item.kind))}: ${humanize(item.summary)}`}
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
                      className="p-3 hover:bg-[var(--secondary)]/60 cursor-pointer transition-colors flex items-start gap-3 text-left group"
                    >
                      <div className="mt-0.5 flex-none">
                        <span
                          className={`flex items-center justify-center w-7 h-7 rounded-lg ${
                            item.read_at
                              ? 'bg-[var(--green-soft)] dark:bg-[var(--green)]/20 text-[var(--green)]'
                              : 'bg-[var(--amber-soft)] dark:bg-[var(--amber)]/20 text-[var(--amber)]'
                          }`}
                        >
                          <MorphIcon icon={item.read_at ? CheckCircle2 : Clock} size={14} />
                        </span>
                      </div>

                      <div className="flex-1 min-w-0">
                        <div className="mb-0.5 text-xs font-semibold text-[var(--foreground)] group-hover:text-[var(--blue)] truncate">
                          {humanize(item.summary)}
                        </div>
                        <p className="mb-1 flex items-center text-[11px] text-[var(--muted-foreground)]">
                          <span className={`badge ${KIND_TONE[item.kind] ?? ''} text-[10px]`}>{t(notificationKindKey(item.kind))}</span>
                        </p>
                        {!item.read_at && (
                          <button
                            type="button"
                            onClick={(event) => {
                              event.stopPropagation();
                              onMarkNotificationRead(item.notification_id);
                            }}
                            className="text-[10px] font-medium text-[var(--blue)] hover:underline"
                          >
                            {t('notifications.markRead')}
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                {!notificationsLoading && !notificationsError && notifications.length === 0 && (
                  <div className="p-8 text-center text-[var(--muted-foreground)] text-xs">
                    <MorphIcon icon={Bell} size={28} className="mx-auto mb-2 opacity-40" />
                    <p className="font-medium text-[var(--foreground)]">
                      {t('notifications.empty')}
                    </p>
                    <p className="text-[11px] mt-1 text-[var(--muted-foreground)]">
                      {t('notifications.emptyHint')}
                    </p>
                  </div>
                )}
              </div>

              {/* Footer */}
              {onViewAllTasks && (
                <div className="p-2 border-t border-[var(--border)] bg-[var(--card)] flex items-center justify-between">
                  <button
                    type="button"
                    onClick={() => {
                      onViewAllTasks();
                      setIsNotificationsOpen(false);
                    }}
                    className="w-full py-1.5 px-3 text-xs font-medium text-[var(--blue)] hover:bg-[var(--blue-soft)]/40 dark:hover:bg-[var(--blue)]/10 rounded-lg transition-colors flex items-center justify-center gap-1 cursor-pointer"
                  >
                    <span>{t('notifications.viewAllTasks')}</span>
                    <MorphIcon icon={ArrowRight} size={12} />
                  </button>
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
          title={theme === 'light' ? t('common.switchToDark', 'Chuyển sang giao diện Tối') : t('common.switchToLight', 'Chuyển sang giao diện Sáng')}
          aria-label={t('common.toggleTheme', 'Toggle Theme')}
        >
          <MorphIcon icon={theme === 'light' ? Moon : Sun} size={16} spring="snappy" />
        </button>

        {/* Nút chuyển đổi ngôn ngữ VI / EN */}
        <button
          type="button"
          onClick={toggleLanguage}
          className="flex items-center justify-center h-8 px-2.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] hover:bg-[var(--secondary)] text-[var(--foreground)] transition-colors text-xs font-semibold cursor-pointer shadow-sm min-w-[36px]"
          title={isVi ? t('common.switchLanguage', 'Chuyển sang English') : t('common.switchLanguage', 'Switch to Vietnamese')}
          aria-label={t('common.language', 'Language')}
        >
          <span className="text-[11px] font-bold tracking-wider uppercase">
            {isVi ? 'VI' : 'EN'}
          </span>
        </button>

        {/* Inspector Toggle — chỉ hiện ở trang có panel chi tiết agent/task liên quan */}
        {showInspectorToggle && (
          <button
            type="button"
            onClick={onToggleInspector}
            className={`icon-button ${isInspectorOpen ? 'text-[var(--foreground)] bg-[var(--secondary)]' : ''}`}
            title={isInspectorOpen ? t('common.collapseInspector', 'Collapse Inspector') : t('common.expandInspector', 'Expand Inspector')}
            aria-label={t('common.toggleInspector', 'Toggle Inspector')}
          >
            <MorphIcon icon={isInspectorOpen ? PanelRightClose : PanelRightOpen} size={16} spring="snappy" />
          </button>
        )}
      </div>
    </header>
  );
};
