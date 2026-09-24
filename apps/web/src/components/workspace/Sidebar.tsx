import React from 'react';
import { useTranslation } from 'react-i18next';
import { Agent, NavPage, Persona, PersonaId } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { Dropdown } from '../common/Dropdown';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import type { ConversationView, ApiError } from '../../api/client';
import {
  LayoutGrid, CheckSquare, Users, Cpu, Wrench, Settings, Search, ChevronDown, ChevronRight,
  LogOut, Plus, MessageSquare,
} from 'lucide';

/** Nhãn trạng thái agent cho aria-label của status dot — cùng bộ nhãn với Inspector.tsx. */
const AGENT_STATUS_LABEL: Record<Agent['status'], string> = {
  running: 'Đang xử lý',
  idle: 'Sẵn sàng',
  waiting: 'Cần phản hồi',
  review: 'Cần duyệt',
};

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
  /** Agent vẫn là dữ liệu mô phỏng (GET /api/v1/agents còn trả 501) — cùng nguồn với Inspector.tsx. */
  agents: Agent[];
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
  agents,
  activeConversationId,
  onSelectConversation, conversations, conversationsLoading, conversationsError, onReloadConversations, onNewConversation,
  isMobileOpen, onCloseMobile,
}) => {
  const { t } = useTranslation();
  const [isGroupChatOpen, setIsGroupChatOpen] = React.useState(true);
  const [isAgentsSectionOpen, setIsAgentsSectionOpen] = React.useState(true);
  const [expandedAgentIds, setExpandedAgentIds] = React.useState<Set<string>>(new Set());
  const toggleAgent = (id: string) => {
    setExpandedAgentIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  };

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

      {/* Primary Navigation & Agent Sections (Scrollable) */}
      <div className="flex-1 overflow-y-auto min-h-0 -mr-1 pr-1 space-y-1">
        <nav className="space-y-0.5">
          {navItems.map((item) => {
            const isActive = currentPage === item.id;
            return (
              <button
                key={item.id}
                onClick={() => onSelectPage(item.id)}
                className={`nav-item ${isActive ? 'active' : ''}`}
              >
                <span>{item.icon}</span>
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

        <section aria-label="Group chats">
          <div className="sidebar-section">
            <button
              type="button"
              className="sidebar-section-toggle"
              aria-expanded={isGroupChatOpen}
              onClick={() => setIsGroupChatOpen((v) => !v)}
            >
              <MorphIcon icon={isGroupChatOpen ? ChevronDown : ChevronRight} size={12} />
              <span>Group chat</span>
            </button>
            <button
              type="button"
              className="icon-button"
              disabled
              title="Group chat chưa có API — F02/Q06 còn mở"
              aria-label="Tạo group chat"
            >
              <MorphIcon icon={Plus} size={16} />
            </button>
          </div>
          {isGroupChatOpen && (
            <p className="px-3 text-xs text-[var(--muted-foreground)]">
              Chưa có group chat nào
            </p>
          )}
        </section>

        <section aria-label="Agents & conversations">
          <div className="sidebar-section">
            <button
              type="button"
              className="sidebar-section-toggle"
              aria-expanded={isAgentsSectionOpen}
              onClick={() => setIsAgentsSectionOpen((v) => !v)}
            >
              <MorphIcon icon={isAgentsSectionOpen ? ChevronDown : ChevronRight} size={12} />
              <span>Agents & conversations</span>
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={onNewConversation}
              title="Tạo hội thoại mới"
              aria-label="Tạo hội thoại mới"
            >
              <MorphIcon icon={Plus} size={16} />
            </button>
          </div>

          {isAgentsSectionOpen && conversationsLoading && <ApiLoading label="Đang tải hội thoại…" />}
          {isAgentsSectionOpen && conversationsError && (
            <ApiErrorBanner error={conversationsError} onRetry={onReloadConversations} />
          )}

          {isAgentsSectionOpen && agents.map((agent) => {
            const isOpen = expandedAgentIds.has(agent.id);
            const agentConversations = conversations.filter((c) => c.target_agent_id === agent.id);
            return (
              <div key={agent.id}>
                <button
                  type="button"
                  className="nav-item agent-toggle"
                  aria-expanded={isOpen}
                  onClick={() => toggleAgent(agent.id)}
                >
                  <MorphIcon icon={isOpen ? ChevronDown : ChevronRight} size={12} />
                  <span className={`avatar tiny ${agent.color}`}>{agent.name.slice(0, 1)}</span>
                  <span>{agent.name}</span>
                  <span className={`status ${agent.status}`} aria-label={AGENT_STATUS_LABEL[agent.status]}>
                    <span className="dot" />
                  </span>
                </button>

                {isOpen && (
                  <div className="agent-threads">
                    {agentConversations.length > 0 ? (
                      agentConversations.map((c) => (
                        <button
                          type="button"
                          key={c.conversation_id}
                          title={c.conversation_id}
                          aria-current={activeConversationId === c.conversation_id ? 'page' : undefined}
                          onClick={() => onSelectConversation(c)}
                          className={`conversation ${activeConversationId === c.conversation_id ? 'active' : ''}`}
                        >
                          <MorphIcon icon={MessageSquare} size={15} className="text-[var(--muted-foreground)]" />
                          <span className="min-w-0">
                            <span className="title">{c.target_agent_id}</span>
                            <span className="sub">Shared conversation</span>
                          </span>
                        </button>
                      ))
                    ) : null}
                    <button type="button" className="btn ghost small" onClick={onNewConversation}>
                      <MorphIcon icon={Plus} size={12} />
                      Hội thoại mới
                    </button>
                  </div>
                )}
              </div>
            );
          })}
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
