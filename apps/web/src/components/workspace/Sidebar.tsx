import React from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage, Persona, PersonaId } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { Dropdown } from '../common/Dropdown';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import type { ConversationView, ApiError } from '../../api/client';
import { LayoutGrid, CheckSquare, Users, Cpu, Wrench, Settings, Search, ChevronDown, ChevronRight, LogOut } from 'lucide';


interface SidebarProps {
  currentPage: NavPage;
  onSelectPage: (page: NavPage) => void;
  currentPersona: Persona;
  onSelectPersona: (personaId: PersonaId) => void;
  /** Xóa phiên đăng nhập demo và quay lại màn đăng nhập. */
  onLogout: () => void;
  personas: Record<string, Persona>;
  /** Số task thật đang chờ (status open/waiting) của danh tính hiện tại. */
  pendingTaskCount: number;
  activeConversationId?: string | null;
  conversations: ConversationView[];
  conversationsLoading: boolean;
  conversationsError: ApiError | null;
  onReloadConversations: () => void;
  onNewConversation: () => void;
  onSelectConversation: (c: ConversationView) => void;
  /** Trạng thái drawer sidebar trên mobile (< 768px); không ảnh hưởng layout desktop. */
  isMobileOpen: boolean;
  onCloseMobile: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  currentPage,
  onSelectPage,
  currentPersona,
  onSelectPersona,
  onLogout,
  personas,
  pendingTaskCount,
  activeConversationId,
  onSelectConversation, conversations, conversationsLoading, conversationsError, onReloadConversations, onNewConversation,
  isMobileOpen, onCloseMobile,
}) => {
  const { t } = useTranslation();
  const [conversationsOpen, setConversationsOpen] = React.useState(true);

  const navItems: { id: NavPage; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'workspace', label: t('nav.workspace', 'Không gian làm việc'), icon: <MorphIcon icon={LayoutGrid} size={16} /> },
    { id: 'tasks', label: t('nav.tasks', 'Nhiệm vụ / Công việc'), icon: <MorphIcon icon={CheckSquare} size={16} />, badge: pendingTaskCount },
    { id: 'agents', label: t('nav.agents', 'Tác tử & Mẫu đội ngũ'), icon: <MorphIcon icon={Users} size={16} /> },
    { id: 'studio', label: t('nav.studio', 'Agent Studio'), icon: <MorphIcon icon={Cpu} size={16} /> },
    { id: 'tools', label: t('nav.tools', 'Công cụ & Nguồn tri thức'), icon: <MorphIcon icon={Wrench} size={16} /> },
    { id: 'settings', label: t('nav.settings', 'Cài đặt & Quyền truy cập'), icon: <MorphIcon icon={Settings} size={16} /> },
  ];

  return (
    <>
      {/* Lớp phủ tối phía sau drawer sidebar trên mobile; chỉ hiện < 768px (xem styles.css) */}
      {isMobileOpen && (
        <div className="mobile-drawer-backdrop" onClick={onCloseMobile} aria-hidden="true" />
      )}

      <aside className={`sidebar ${isMobileOpen ? 'sidebar-mobile-open' : ''}`}>
        {/* Brand Header */}
      <div className="flex items-center gap-2.5 px-2 py-3 mb-2 font-semibold text-sm tracking-tight text-[var(--foreground)]">
        <img
          src="/logo-dark.svg"
          alt="cAI Workspace"
          className="w-7 h-7 flex-none rounded-lg bg-zinc-900 dark:bg-zinc-800 p-1"
        />
        <span className="flex-1 font-semibold">cAI Workspace</span>
      </div>

      {/* Quick Search trigger */}
      {/* <button
        type="button"
        className="flex items-center gap-2 w-full px-2.5 py-1.5 mb-4 text-xs text-[var(--muted-foreground)] bg-transparent rounded-md hover:bg-[var(--secondary)] hover:text-[var(--foreground)] transition-colors text-left"
        onClick={() => onSelectPage('tasks')}
      >
        <MorphIcon icon={Search} size={14} />
        <span className="flex-1">{t('common.search', 'Tìm kiếm không gian làm việc…')}</span>
      </button> */}

      {/* Primary Navigation & Agent Sections (Scrollable) */}
      <div className="flex-1 overflow-y-auto min-h-0 -mr-1 pr-1 space-y-3">
        <nav className="space-y-0.5">
          {navItems.map((item) => {
            const isActive = currentPage === item.id;
            return (
              <button
                key={item.id}
                onClick={() => onSelectPage(item.id)}
                className={`nav-item ${isActive ? 'active' : ''}`}
              >
                <span className={isActive ? 'text-[var(--blue)]' : ''}>{item.icon}</span>
                <span className="flex-1 text-left">{item.label}</span>
                {item.badge !== undefined && item.badge > 0 && (
                  <span className="count bg-[var(--secondary)] text-[var(--muted-foreground)] font-medium text-[11px] px-1.5 py-0.5 rounded-full">
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <section aria-label="Danh sách hội thoại" className="pt-2 border-t border-[var(--border)] space-y-2">
          <div className="flex items-center justify-between px-2">
            <button
              type="button"
              className="flex items-center gap-1 text-xs font-semibold text-[var(--foreground)]"
              onClick={() => setConversationsOpen((value) => !value)}
              aria-expanded={conversationsOpen}
              aria-controls="conversation-list"
            >
              <MorphIcon icon={conversationsOpen ? ChevronDown : ChevronRight} size={13} className="text-[var(--muted-foreground)]" />
              Hội thoại
            </button>
            <button type="button" className="btn ghost text-xs" onClick={onNewConversation} title="Chat mới" aria-label="Chat mới">+</button>
          </div>
          <div id="conversation-list" className={`collapsible-list ${conversationsOpen ? 'open' : ''}`}>
            <div className="collapsible-list-inner space-y-2">
              {conversationsLoading && <ApiLoading label="Đang tải hội thoại…" />}
              {conversationsError && <ApiErrorBanner error={conversationsError} onRetry={onReloadConversations} />}
              {!conversationsLoading && !conversationsError && conversations.length === 0 &&
                <p className="px-2 text-xs text-[var(--muted-foreground)]">Chưa có hội thoại. Chọn Chat mới để bắt đầu.</p>}
              {conversations.map(item => (
                <button type="button" key={item.conversation_id} title={item.conversation_id}
                  aria-current={activeConversationId === item.conversation_id ? 'page' : undefined}
                  onClick={() => onSelectConversation(item)}
                  className={`nav-item w-full text-left ${activeConversationId === item.conversation_id ? 'active' : ''}`}>
                  <span className="min-w-0">
                    <span className="block truncate text-xs">{item.target_agent_id}</span>
                  </span>
                </button>
              ))}
            </div>
          </div>
        </section>
      </div>

      {/* Team / Organization info */}
      <div className="pt-3 border-t border-[var(--border)]">
        <Dropdown<PersonaId>
          options={Object.values(personas).map((p) => ({
            value: p.id as PersonaId,
            label: p.full,
            badge: p.name,
            icon: (
              <div className="w-6 h-6 rounded-full bg-[var(--blue-soft)] text-[var(--blue)] flex items-center justify-center font-semibold text-[10px] flex-none">
                {p.initials}
              </div>
            ),
          }))}
          value={currentPersona.id}
          onChange={onSelectPersona}
          placement="top"
          width="full"
          aria-label={t('common.switchPersona', 'Chuyển nhân vật')}
          renderTrigger={({ isOpen, toggle }) => (
            <button
              type="button"
              onClick={toggle}
              aria-label={t('common.switchPersona', 'Chuyển nhân vật')}
              className="flex items-center gap-2.5 w-full px-2 py-2 rounded-lg bg-[var(--secondary)]/60 hover:bg-[var(--secondary)] border border-[var(--border)] transition-colors text-left cursor-pointer focus:outline-none focus:ring-1 focus:ring-[var(--ring)]"
            >
              <div className="w-7 h-7 rounded-full bg-[var(--blue-soft)] text-[var(--blue)] flex items-center justify-center font-semibold text-xs flex-none">
                {currentPersona.initials}
              </div>
              <div className="flex-1 min-w-0">
                <div className="text-xs font-semibold truncate leading-tight text-[var(--foreground)]">
                  {currentPersona.full}
                </div>
              </div>
              <MorphIcon
                icon={ChevronDown}
                size={14}
                className={`text-[var(--muted-foreground)] transition-transform duration-150 flex-none ${
                  isOpen ? 'rotate-180' : ''
                }`}
              />
            </button>
          )}
        />
        <button
          type="button"
          onClick={onLogout}
          className="flex items-center gap-2 w-full mt-1.5 px-2 py-1.5 rounded-lg text-xs text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)] transition-colors cursor-pointer focus:outline-none focus:ring-1 focus:ring-[var(--ring)]"
        >
          <MorphIcon icon={LogOut} size={14} />
          <span>{t('auth.logout', 'Đăng xuất')}</span>
        </button>
      </div>
      </aside>
    </>
  );
};
