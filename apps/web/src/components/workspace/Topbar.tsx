import React, { useState, useRef, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage } from '../../types/cai-workspace';
import { ApiError, NotificationView } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import {
  Sun,
  Moon,
  PanelRightClose,
  PanelRightOpen,
  Bell,
  CheckCircle2,
  Clock,
  ArrowRight,
  X,
} from 'lucide';
import { changeLanguage } from '../../i18n';

interface TopbarProps {
  currentPage: NavPage;
  theme: 'light' | 'dark';
  onToggleTheme: () => void;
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
}

export const Topbar: React.FC<TopbarProps> = ({
  currentPage,
  theme,
  onToggleTheme,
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
}) => {
  const { t, i18n } = useTranslation();
  const [isNotificationsOpen, setIsNotificationsOpen] = useState(false);
  const notificationRef = useRef<HTMLDivElement>(null);

  const isVi = i18n.language.startsWith('vi');

  const toggleLanguage = () => {
    const nextLang = isVi ? 'en' : 'vi';
    changeLanguage(nextLang);
  };

  // Close notifications popup when clicking outside or pressing Escape
  useEffect(() => {
    if (!isNotificationsOpen) return;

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
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [isNotificationsOpen]);

  const pageTitles: Record<NavPage, string> = {
    workspace: 'Executive Workspace',
    conversation: 'Agent Conversation & Live Workspace',
    tasks: 'Tasks & Delegations',
    agents: 'Agents & Fleet Templates',
    studio: 'Agent Studio & Hierarchy',
    tools: 'Enterprise Tools & Knowledge Sources',
    settings: 'Settings & Governance',
  };

  const pageTitle = t(`topbar.titles.${currentPage}`, {
    defaultValue: pageTitles[currentPage],
  });

  // Đếm theo thông báo chưa đọc thật (read_at == null), không suy từ dữ liệu mô phỏng.
  const unreadCount = notifications.filter((item) => !item.read_at).length;

  return (
    <header className="topbar">
      {/* Breadcrumb */}
      <div className="breadcrumb">
        <strong className="text-[var(--foreground)]">{pageTitle}</strong>
      </div>

      {/* Actions */}
      <div className="top-actions ml-auto flex items-center gap-2">
        {/* Notifications Popover */}
        <div ref={notificationRef} className="relative">
          <button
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
              className="absolute right-0 top-full mt-2 w-80 sm:w-96 rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-2xl z-50 overflow-hidden animate-fadeIn"
              role="dialog"
              aria-modal="true"
              aria-label={t('common.notifications', 'Notifications')}
            >
              {/* Header */}
              <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border)] bg-[var(--card)]">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-sm text-[var(--foreground)]">
                    {t('common.notifications', 'Thông báo')}
                  </span>
                  {unreadCount > 0 && (
                    <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-[var(--amber-soft)] text-[var(--amber)] dark:bg-[var(--amber)]/20 border border-[var(--amber)]/30">
                      {unreadCount} {isVi ? 'chưa đọc' : 'unread'}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={onReloadNotifications}
                  className="p-1 rounded-md text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--secondary)] transition-colors cursor-pointer text-[11px] px-2"
                >
                  {isVi ? 'Tải lại' : 'Reload'}
                </button>
                <button
                  type="button"
                  onClick={() => setIsNotificationsOpen(false)}
                  className="p-1 rounded-md text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--secondary)] transition-colors cursor-pointer"
                  aria-label={isVi ? 'Đóng' : 'Close'}
                >
                  <MorphIcon icon={X} size={14} />
                </button>
                </div>
              </div>

              {/* Danh sách thông báo thật */}
              <div className="max-h-80 overflow-y-auto divide-y divide-[var(--border)]">
                {notificationsError && (
                  <div className="p-3">
                    <ApiErrorBanner error={notificationsError} onRetry={onReloadNotifications} />
                  </div>
                )}
                {notificationsLoading && <ApiLoading label="Đang tải thông báo…" />}
                {!notificationsLoading && !notificationsError && notifications.length > 0 &&
                  notifications.map((item) => (
                    <div
                      key={item.notification_id}
                      onClick={() => {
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
                        <div className="flex items-center justify-between gap-1 mb-0.5">
                          <span className="text-xs font-semibold text-[var(--foreground)] group-hover:text-[var(--blue)] truncate">
                            {item.summary}
                          </span>
                          <span className="text-[10px] text-[var(--muted-foreground)] flex-none mono">
                            #{item.sequence}
                          </span>
                        </div>
                        <p className="text-[11px] text-[var(--muted-foreground)] line-clamp-1 mb-1 mono">
                          {item.kind} · {item.target_ref}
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
                            {isVi ? 'Đánh dấu đã đọc' : 'Mark as read'}
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                {!notificationsLoading && !notificationsError && notifications.length === 0 && (
                  <div className="p-8 text-center text-[var(--muted-foreground)] text-xs">
                    <MorphIcon icon={Bell} size={28} className="mx-auto mb-2 opacity-40" />
                    <p className="font-medium text-[var(--foreground)]">
                      {isVi ? 'Không có thông báo' : 'No notifications'}
                    </p>
                    <p className="text-[11px] mt-1 text-[var(--muted-foreground)]">
                      {isVi
                        ? 'API chưa trả thông báo nào cho danh tính hiện tại'
                        : 'The API returned no notifications for this identity'}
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
                    <span>{isVi ? 'Xem tất cả công việc' : 'View all tasks'}</span>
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
