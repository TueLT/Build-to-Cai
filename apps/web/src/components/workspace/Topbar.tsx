import React from 'react';
import { useTranslation } from 'react-i18next';
import { NavPage, Persona } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { Sun, Moon, PanelRightClose, PanelRightOpen, Bell, Shield, Languages } from 'lucide';
import { changeLanguage } from '../../i18n';

interface TopbarProps {
  currentPage: NavPage;
  theme: 'light' | 'dark';
  onToggleTheme: () => void;
  isInspectorOpen: boolean;
  onToggleInspector: () => void;
  currentPersona: Persona;
  notificationCount?: number;
}

export const Topbar: React.FC<TopbarProps> = ({
  currentPage,
  theme,
  onToggleTheme,
  isInspectorOpen,
  onToggleInspector,
  currentPersona,
  notificationCount = 2,
}) => {
  const { t, i18n } = useTranslation();

  const isVi = i18n.language.startsWith('vi');

  const toggleLanguage = () => {
    const nextLang = isVi ? 'en' : 'vi';
    changeLanguage(nextLang);
  };

  const pageTitles: Record<NavPage, string> = {
    workspace: 'Executive Workspace',
    tasks: 'Tasks & Delegations',
    agents: 'Agents & Fleet Templates',
    studio: 'Agent Studio & Hierarchy',
    tools: 'Enterprise Tools & Knowledge Sources',
    settings: 'Settings & Governance',
  };

  const pageTitle = t(`topbar.titles.${currentPage}`, {
    defaultValue: pageTitles[currentPage],
  });

  return (
    <header className="topbar">
      {/* Breadcrumb */}
      <div className="breadcrumb">
        <span className="text-[var(--muted-foreground)]">{t('common.platform', 'cAI Platform')}</span>
        <span className="text-[var(--border)]">/</span>
        <strong className="text-[var(--foreground)]">{pageTitle}</strong>
      </div>

      {/* Actions */}
      <div className="top-actions ml-auto flex items-center gap-2">
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[var(--secondary)] text-[11px] text-[var(--muted-foreground)] mr-1">
          <MorphIcon icon={Shield} size={14} className="text-[var(--green)]" />
          {/* <span>RBAC: {currentPersona.role}</span> */}
        </div>

        {/* Nút chuyển đổi ngôn ngữ VI / EN */}
        <button
          type="button"
          onClick={toggleLanguage}
          className="flex items-center gap-1.5 h-8 px-2.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] hover:bg-[var(--secondary)] text-[var(--foreground)] transition-colors text-xs font-semibold cursor-pointer shadow-sm"
          title={isVi ? t('common.switchLanguage', 'Chuyển sang English') : t('common.switchLanguage', 'Switch to Vietnamese')}
          aria-label={t('common.language', 'Language')}
        >
          <MorphIcon icon={Languages} size={14} className="text-[var(--blue)]" />
          <span className="text-[11px] font-bold tracking-wider uppercase">
            {isVi ? 'VI' : 'EN'}
          </span>
        </button>

        {/* Notifications */}
        <button
          type="button"
          className="icon-button relative"
          title={t('common.notifications', 'Notifications')}
          aria-label={t('common.notifications', 'Notifications')}
        >
          <MorphIcon icon={Bell} size={16} />
          {notificationCount > 0 && (
            <span className="bell-count">{notificationCount}</span>
          )}
        </button>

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
