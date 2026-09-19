import React, { useState, useRef, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage, Persona, TaskItem, Agent } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import {
  Sun,
  Moon,
  PanelRightClose,
  PanelRightOpen,
  Bell,
  ShieldAlert,
  HelpCircle,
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
  currentPersona: Persona;
  notificationCount?: number;
  tasks?: TaskItem[];
  agents?: Agent[];
  onSelectTask?: (task: TaskItem) => void;
  onViewAllTasks?: () => void;
}

export const Topbar: React.FC<TopbarProps> = ({
  currentPage,
  theme,
  onToggleTheme,
  isInspectorOpen,
  onToggleInspector,
  notificationCount,
  tasks = [],
  agents = [],
  onSelectTask,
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

  // Calculate notifications list: pending attention tasks first, then recent tasks
  const pendingTasks = tasks.filter((t) => t.approval || t.input);
  const otherTasks = tasks.filter((t) => !t.approval && !t.input).slice(0, 3);
  const notificationList = tasks.length > 0 ? [...pendingTasks, ...otherTasks] : [];
  const effectiveCount = notificationCount !== undefined ? notificationCount : pendingTasks.length;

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
            {effectiveCount > 0 && (
              <span className="bell-count">{effectiveCount}</span>
            )}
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
                  {effectiveCount > 0 && (
                    <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-[var(--amber-soft)] text-[var(--amber)] dark:bg-[var(--amber)]/20 border border-[var(--amber)]/30">
                      {effectiveCount} {isVi ? 'cần chú ý' : 'needs attention'}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => setIsNotificationsOpen(false)}
                  className="p-1 rounded-md text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--secondary)] transition-colors cursor-pointer"
                  aria-label={isVi ? 'Đóng' : 'Close'}
                >
                  <MorphIcon icon={X} size={14} />
                </button>
              </div>

              {/* Notifications List */}
              <div className="max-h-80 overflow-y-auto divide-y divide-[var(--border)]">
                {notificationList.length > 0 ? (
                  notificationList.map((task) => {
                    const isApproval = task.approval;
                    const isInput = task.input;
                    const isDone = task.status === 'done';
                    const agentName = agents.find((a) => a.id === task.agent)?.name || task.agent;

                    return (
                      <div
                        key={task.id}
                        onClick={() => {
                          onSelectTask?.(task);
                          setIsNotificationsOpen(false);
                        }}
                        className="p-3 hover:bg-[var(--secondary)]/60 cursor-pointer transition-colors flex items-start gap-3 text-left group"
                      >
                        <div className="mt-0.5 flex-none">
                          {isApproval ? (
                            <span className="flex items-center justify-center w-7 h-7 rounded-lg bg-[var(--amber-soft)] dark:bg-[var(--amber)]/20 text-[var(--amber)]">
                              <MorphIcon icon={ShieldAlert} size={14} />
                            </span>
                          ) : isInput ? (
                            <span className="flex items-center justify-center w-7 h-7 rounded-lg bg-[var(--blue-soft)] dark:bg-[var(--blue)]/20 text-[var(--blue)]">
                              <MorphIcon icon={HelpCircle} size={14} />
                            </span>
                          ) : isDone ? (
                            <span className="flex items-center justify-center w-7 h-7 rounded-lg bg-[var(--green-soft)] dark:bg-[var(--green)]/20 text-[var(--green)]">
                              <MorphIcon icon={CheckCircle2} size={14} />
                            </span>
                          ) : (
                            <span className="flex items-center justify-center w-7 h-7 rounded-lg bg-[var(--secondary)] text-[var(--muted-foreground)]">
                              <MorphIcon icon={Clock} size={14} />
                            </span>
                          )}
                        </div>

                        <div className="flex-1 min-w-0">
                          <div className="flex items-center justify-between gap-1 mb-0.5">
                            <span className="text-xs font-semibold text-[var(--foreground)] group-hover:text-[var(--blue)] truncate">
                              {task.title}
                            </span>
                            <span className="text-[10px] text-[var(--muted-foreground)] flex-none">
                              {task.date}
                            </span>
                          </div>
                          <p className="text-[11px] text-[var(--muted-foreground)] line-clamp-1 mb-1">
                            {task.step}
                          </p>
                          <div className="flex items-center gap-2">
                            <span className="text-[10px] px-1.5 py-0.2 rounded bg-[var(--secondary)] text-[var(--foreground)] font-medium border border-[var(--border)]">
                              {agentName}
                            </span>
                            {isApproval && (
                              <span className="text-[10px] font-medium text-[var(--amber)]">
                                {isVi ? 'Yêu cầu phê duyệt' : 'Requires approval'}
                              </span>
                            )}
                            {isInput && (
                              <span className="text-[10px] font-medium text-[var(--blue)]">
                                {isVi ? 'Cần nhập thông tin' : 'Input needed'}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })
                ) : (
                  <div className="p-8 text-center text-[var(--muted-foreground)] text-xs">
                    <MorphIcon icon={Bell} size={28} className="mx-auto mb-2 opacity-40" />
                    <p className="font-medium text-[var(--foreground)]">
                      {isVi ? 'Không có thông báo mới' : 'No notifications'}
                    </p>
                    <p className="text-[11px] mt-1 text-[var(--muted-foreground)]">
                      {isVi ? 'Các cập nhật và phê duyệt sẽ xuất hiện tại đây' : 'Updates and approvals will appear here'}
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

        {/* Inspector Toggle */}
        <button
          type="button"
          onClick={onToggleInspector}
          className={`icon-button ${isInspectorOpen ? 'text-[var(--foreground)] bg-[var(--secondary)]' : ''}`}
          title={isInspectorOpen ? t('common.collapseInspector', 'Collapse Inspector') : t('common.expandInspector', 'Expand Inspector')}
          aria-label={t('common.toggleInspector', 'Toggle Inspector')}
        >
          <MorphIcon icon={isInspectorOpen ? PanelRightClose : PanelRightOpen} size={16} spring="snappy" />
        </button>
      </div>
    </header>
  );
};
