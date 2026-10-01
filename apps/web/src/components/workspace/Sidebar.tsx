import React from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage, Persona, PersonaId } from '../../types/cai-workspace';
import type { AgentOption } from '../../api/useDirectory';
import { MorphIcon } from '../common/MorphIcon';
import { Dropdown } from '../common/Dropdown';
import { CaiMascot } from '../common/CaiMascot';
import type { CaiMascotAnim, CaiMascotColor } from '../../lib/caiMascotSprite';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { SidebarThreadList } from './AgentThreads';
import type { ConversationView, ApiError } from '../../api/client';
import {
  LayoutGrid, CheckSquare, Bot, Users, ChevronDown, ChevronRight, LogOut, Plus, MessageSquare, ShieldCheck, Settings, Send,
} from 'lucide';

const randomBetween = (min: number, max: number) => min + Math.random() * (max - min);
const MASCOT_ACTIONS: CaiMascotAnim[] = ['wave', 'jump', 'walk'];

/**
 * Mascot agent trong sidebar: phần lớn thời gian đứng yên, thỉnh thoảng làm một hành động ngẫu nhiên
 * với nhịp riêng từng con, để nhiều agent không cùng chuyển động một lúc. Chỉ để trang trí.
 */
const SidebarMascot: React.FC<{ color: CaiMascotColor }> = ({ color }) => {
  const [anim, setAnim] = React.useState<CaiMascotAnim>('idle');
  const [flip, setFlip] = React.useState(() => Math.random() < 0.5);

  React.useEffect(() => {
    // jump không lặp: quay về idle qua onAnimEnd.
    if (anim === 'jump') return;
    const timer = window.setTimeout(() => {
      if (anim === 'idle') {
        setFlip(Math.random() < 0.5);
        setAnim(MASCOT_ACTIONS[Math.floor(Math.random() * MASCOT_ACTIONS.length)]);
      } else {
        setAnim('idle');
      }
    }, anim === 'idle' ? randomBetween(2500, 9000) : randomBetween(1500, 3000));
    return () => window.clearTimeout(timer);
  }, [anim]);

  return (
    // Vẽ scale 3, hiển thị 1/2 (30×21px): to hơn ô avatar mà pixel vẫn đều trên màn hình retina.
    <CaiMascot
      color={color}
      anim={anim}
      flip={flip}
      scale={3}
      className="h-[21px] w-[30px] flex-none"
      onAnimEnd={anim === 'jump' ? () => setAnim('idle') : undefined}
    />
  );
};

interface SidebarProps {
  currentPage: NavPage;
  onSelectPage: (page: NavPage) => void;
  currentPersona: Persona;
  onSelectPersona: (personaId: PersonaId) => void;
  onLogout: () => void;
  personas: Record<string, Persona>;
  pendingTaskCount: number;
  /** Agent đích thật (GET /agents). */
  agents: AgentOption[];
  activeConversationId?: string | null;
  conversations: ConversationView[];
  conversationsLoading: boolean;
  conversationsError: ApiError | null;
  onReloadConversations: () => void;
  /** Mở hội thoại mới; có agentId thì chọn sẵn agent đích. */
  onNewConversation: (agentId?: string) => void;
  onSelectConversation: (c: ConversationView) => void;
  isMobileOpen: boolean;
  onCloseMobile: () => void;
  /** Hiện mục "Quản trị" (Spec 013): chỉ khi `GET /admin/overview` trả 200 cho danh tính hiện tại. */
  showAdmin?: boolean;
  /** Hiện mục "Cài đặt": khi `GET /settings/model` (Spec 033) hoặc `GET /connectors` (Spec 016, connector.manage) trả 200. */
  showSettings?: boolean;
  /** Tay kéo đổi độ rộng (desktop), đặt ở mép phải sidebar. */
  resizeHandle?: React.ReactNode;
  /** Spec 037: trao đổi giữa agent đang mở và mở một trao đổi (dưới hội thoại của nó). */
  activeThreadId?: string | null;
  onOpenThread?: (conversationId: string, threadId: string) => void;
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
  isMobileOpen, onCloseMobile, showAdmin = false, showSettings = false, resizeHandle,
  activeThreadId = null, onOpenThread,
}) => {
  const { t } = useTranslation();
  const [isAgentsSectionOpen, setIsAgentsSectionOpen] = React.useState(true);
  const [expandedAgentIds, setExpandedAgentIds] = React.useState<Set<string>>(new Set());
  // Hội thoại đang mở danh sách trao đổi giữa agent; hội thoại đang xem tự mở (trừ khi người dùng đã đóng).
  const [threadToggles, setThreadToggles] = React.useState<Record<string, boolean>>({});
  const threadsOpen = (id: string) => threadToggles[id] ?? id === activeConversationId;
  const toggleThreads = (id: string) => setThreadToggles((prev) => ({ ...prev, [id]: !threadsOpen(id) }));
  const toggleAgent = (id: string) => {
    setExpandedAgentIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  };

  const navItems: { id: NavPage; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'workspace', label: t('nav.workspace', 'Không gian làm việc'), icon: <MorphIcon icon={LayoutGrid} size={16} /> },
    { id: 'tasks', label: t('nav.tasks', 'Nhiệm vụ'), icon: <MorphIcon icon={CheckSquare} size={16} />, badge: pendingTaskCount },
    { id: 'agents', label: t('nav.agents', 'Tác tử'), icon: <MorphIcon icon={Bot} size={16} /> },
    { id: 'members', label: t('nav.members', 'Thành viên'), icon: <MorphIcon icon={Users} size={16} /> },
    ...(showAdmin ? [{ id: 'admin' as NavPage, label: t('nav.admin', 'Quản trị'), icon: <MorphIcon icon={ShieldCheck} size={16} /> }] : []),
    ...(showSettings ? [{ id: 'settings' as NavPage, label: t('nav.settings', 'Cài đặt'), icon: <MorphIcon icon={Settings} size={16} /> }] : []),
    // Telegram (Spec 027): self-service linking, mọi member đều thấy (403 được hiện lịch sự trong trang).
    { id: 'telegram', label: t('nav.telegram', 'Telegram'), icon: <MorphIcon icon={Send} size={16} /> },
  ];
  const agentIds = new Set(agents.map((agent) => agent.agent_id));
  const otherConversations = conversations.filter((c) => !agentIds.has(c.target_agent_id));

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
          src="/logo-brand-mark-light.svg"
          alt="cAI Workspace"
          className="w-10 h-10 flex-none rounded-lg bg-[var(--sidebar)] p-1 dark:hidden"
        />
        <img
          src="/logo-brand-mark-dark.svg"
          alt="cAI Workspace"
          className="w-10 h-10 flex-none rounded-lg bg-[var(--sidebar)] p-1 hidden dark:block"
        />
        <span className="flex-1 font-semibold">cAI Workspace</span>
      </div>

      {/* Primary Navigation & Agent Sections (Scrollable) */}
      <div className="flex-1 overflow-y-auto min-h-0 -mr-1 pr-1 space-y-1 no-scrollbar">
        <nav className="space-y-0.5" aria-label={t('nav.mainNav')}>
          {navItems.map((item) => {
            const isActive = currentPage === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectPage(item.id)}
                aria-current={isActive ? 'page' : undefined}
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

        <section aria-label="Agents & conversations">
          <div className="sidebar-section">
            <button
              type="button"
              className="sidebar-section-toggle"
              aria-expanded={isAgentsSectionOpen}
              onClick={() => setIsAgentsSectionOpen((v) => !v)}
            >
              <MorphIcon icon={isAgentsSectionOpen ? ChevronDown : ChevronRight} size={12} />
              <span>{t('nav.conversations')}</span>
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={() => onNewConversation()}
              title={t('nav.newConversation')}
              aria-label={t('nav.newConversation')}
            >
              <MorphIcon icon={Plus} size={16} />
            </button>
          </div>

          {isAgentsSectionOpen && conversationsLoading && <ApiLoading label={t('nav.loadingConversations')} />}
          {isAgentsSectionOpen && conversationsError && (
            <ApiErrorBanner error={conversationsError} onRetry={onReloadConversations} />
          )}

          {isAgentsSectionOpen && [...agents.map((agent, index) => ({ id: agent.agent_id, name: agent.name, isAgent: true, color: agentMascotColor(index) })),
            ...(otherConversations.length ? [{ id: '__other__', name: t('nav.otherConversations'), isAgent: false, color: undefined }] : [])].map((agent) => {
            const isOpen = expandedAgentIds.has(agent.id);
            // Mới nhất lên đầu; hội thoại chưa có tiêu đề (Spec 020) hiện số theo thời điểm tạo (cũ nhất = 1).
            const agentConversations = (agent.isAgent
              ? conversations.filter((c) => c.target_agent_id === agent.id) : otherConversations)
              .slice().sort((a, b) => b.created_at.localeCompare(a.created_at));
            return (
              <div key={agent.id}>
                <button
                  type="button"
                  className="nav-item agent-toggle"
                  aria-expanded={isOpen}
                  onClick={() => toggleAgent(agent.id)}
                  title={agent.isAgent ? agent.id : undefined}
                >
                  <MorphIcon icon={isOpen ? ChevronDown : ChevronRight} size={12} />
                  {agent.color ? (
                    <SidebarMascot color={agent.color} />
                  ) : (
                    <span className="avatar tiny purple">{agent.name.slice(0, 1)}</span>
                  )}
                  <span className="min-w-0 flex-1 truncate text-left">{agent.name}</span>
                  {agentConversations.length > 0 && <span className="agent-count text-[10px] text-[var(--muted-foreground)]">{agentConversations.length}</span>}
                </button>

                {isOpen && (
                  <div className="agent-threads">
                    {agentConversations.length > 0 ? (
                      agentConversations.map((c, index) => {
                        const hasThreads = !!onOpenThread && (c.thread_count ?? 0) > 0;
                        const open = hasThreads && threadsOpen(c.conversation_id);
                        return (
                          <div key={c.conversation_id}>
                            <div className="flex items-center">
                              <button
                                type="button"
                                aria-current={activeConversationId === c.conversation_id && !activeThreadId ? 'page' : undefined}
                                onClick={() => onSelectConversation(c)}
                                className={`conversation min-w-0 ${activeConversationId === c.conversation_id && !activeThreadId ? 'active' : ''}`}
                              >
                                <MorphIcon icon={MessageSquare} size={13} className="flex-none text-[var(--muted-foreground)]" />
                                <span className="title" title={c.title ?? undefined}>
                                  {c.title ?? t('nav.conversationN', { n: agentConversations.length - index })}
                                </span>
                              </button>
                              {hasThreads && (
                                <button
                                  type="button"
                                  className="icon-button flex-none"
                                  aria-expanded={open}
                                  aria-label={t('threads.sidebarToggle', { count: c.thread_count })}
                                  title={t('threads.sidebarToggle', { count: c.thread_count })}
                                  onClick={() => toggleThreads(c.conversation_id)}
                                >
                                  <MorphIcon icon={open ? ChevronDown : ChevronRight} size={12} />
                                </button>
                              )}
                            </div>
                            {open && (
                              <SidebarThreadList conversationId={c.conversation_id} viewer={currentPersona.id}
                                activeThreadId={activeThreadId} onOpenThread={onOpenThread!} />
                            )}
                          </div>
                        );
                      })
                    ) : null}
                    {agent.isAgent && (
                      <button type="button" className="btn ghost small" onClick={() => onNewConversation(agent.id)}>
                        <MorphIcon icon={Plus} size={12} />
                        {t('nav.newConversation')}
                      </button>
                    )}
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
            sublabel: `${p.id} · ${p.org}`,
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
        {resizeHandle}
      </aside>
    </>
  );
};
