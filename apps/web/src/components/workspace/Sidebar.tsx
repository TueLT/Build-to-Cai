import React from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage, Persona, PersonaId, TaskItem } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { LayoutGrid, CheckSquare, Users, Cpu, Wrench, Settings, Search, ChevronDown } from 'lucide';

interface SidebarProps {
  currentPage: NavPage;
  onSelectPage: (page: NavPage) => void;
  currentPersona: Persona;
  onSelectPersona: (personaId: PersonaId) => void;
  personas: Record<string, Persona>;
  tasks: TaskItem[];
}

export const Sidebar: React.FC<SidebarProps> = ({
  currentPage,
  onSelectPage,
  currentPersona,
  onSelectPersona,
  personas,
  tasks,
}) => {
  const { t } = useTranslation();
  const pendingTasksCount = tasks.filter((t) => t.status === 'review' || t.status === 'waiting').length;

  const navItems: { id: NavPage; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'workspace', label: t('nav.workspace', 'Không gian làm việc'), icon: <MorphIcon icon={LayoutGrid} size={16} /> },
    { id: 'tasks', label: t('nav.tasks', 'Nhiệm vụ / Công việc'), icon: <MorphIcon icon={CheckSquare} size={16} />, badge: pendingTasksCount },
    { id: 'agents', label: t('nav.agents', 'Tác tử & Mẫu đội ngũ'), icon: <MorphIcon icon={Users} size={16} /> },
    { id: 'studio', label: t('nav.studio', 'Agent Studio'), icon: <MorphIcon icon={Cpu} size={16} /> },
    { id: 'tools', label: t('nav.tools', 'Công cụ & Nguồn tri thức'), icon: <MorphIcon icon={Wrench} size={16} /> },
    { id: 'settings', label: t('nav.settings', 'Cài đặt & Quyền truy cập'), icon: <MorphIcon icon={Settings} size={16} /> },
  ];

  return (
    <aside className="sidebar">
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
      <button
        type="button"
        className="flex items-center gap-2 w-full px-2.5 py-1.5 mb-4 text-xs text-[var(--muted-foreground)] bg-[var(--background)] border border-[var(--border)] rounded-md hover:border-[var(--connector)] transition-colors text-left"
        onClick={() => onSelectPage('tasks')}
      >
        <MorphIcon icon={Search} size={14} />
        <span className="flex-1">{t('common.search', 'Tìm kiếm không gian làm việc…')}</span>
        <kbd className="text-[10px] bg-[var(--secondary)] px-1 py-0.5 rounded border border-[var(--border)]">{t('common.searchKbd', 'Ctrl K')}</kbd>
      </button>

      {/* Primary Navigation */}
      <nav className="flex-1 space-y-0.5">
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
                <span className="count bg-[var(--amber-soft)] text-[var(--amber)] font-medium text-[11px] px-1.5 py-0.5 rounded-full">
                  {item.badge}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* Team / Organization info */}
      <div className="pt-3 border-t border-[var(--border)]">
        <div className="px-2 pb-2 text-[11px] font-medium text-[var(--muted-foreground)] uppercase tracking-wider">
          {t('common.activePersona', 'Nhân vật hoạt động')}
        </div>
        <div className="flex items-center gap-2.5 px-2 py-2 rounded-lg bg-[var(--secondary)]/60 border border-[var(--border)]">
          <div className="w-7 h-7 rounded-full bg-[var(--blue-soft)] text-[var(--blue)] flex items-center justify-center font-semibold text-xs">
            {currentPersona.initials}
          </div>
          <div className="flex-1 min-w-0">
            <div className="text-xs font-semibold truncate leading-tight">{currentPersona.full}</div>
            <div className="text-[10px] text-[var(--muted-foreground)] leading-tight">{currentPersona.role}</div>
          </div>
          <div className="relative">
            <select
              value={currentPersona.id}
              onChange={(e) => onSelectPersona(e.target.value as PersonaId)}
              className="absolute inset-0 opacity-0 cursor-pointer w-full h-full"
              aria-label={t('common.switchPersona', 'Chuyển nhân vật')}
            >
              {Object.values(personas).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.full} ({p.role})
                </option>
              ))}
            </select>
            <MorphIcon icon={ChevronDown} size={14} className="text-[var(--muted-foreground)] pointer-events-none" />
          </div>
        </div>
      </div>
    </aside>
  );
};
