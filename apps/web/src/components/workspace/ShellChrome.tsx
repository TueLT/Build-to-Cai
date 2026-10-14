import React from 'react';
import { useTranslation } from 'react-i18next';
import { Menu, PanelLeftOpen } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { useSidebarCollapsed } from '../../lib/sidebarCollapse';
import { NotificationBell } from './NotificationBell';

type BellProps = React.ComponentProps<typeof NotificationBell>;

interface ShellChromeProps extends BellProps {
  /** Mobile (< 768px): mở/đóng drawer sidebar; desktop: thu/hiện cột sidebar. */
  onToggleSidebar: () => void;
}

/**
 * Khung nổi thay thanh trên cùng: viên nang kính mở lại sidebar (trái) và chuông thông báo (phải).
 * Nằm trong `.main-column`, đè lên vùng đệm `--chrome-top` của <main> nên không chiếm chỗ của nội dung.
 */
const ShellChromeView: React.FC<ShellChromeProps> = ({ onToggleSidebar, ...bell }) => {
  const { t } = useTranslation();
  const sidebarCollapsed = useSidebarCollapsed();

  return (
    <>
      <div className="chrome-left">
        {/* Mobile: luôn có nút mở drawer (xem .sidebar-mobile-open). */}
        <button
          type="button"
          onClick={onToggleSidebar}
          className="chrome-bubble glass md:hidden"
          aria-label={t('common.toggleSidebar', 'Mở menu')}
        >
          <MorphIcon icon={Menu} size={18} />
        </button>
        {/* Desktop: chỉ hiện khi sidebar đã thu; nút thu nằm ở đầu sidebar. */}
        {sidebarCollapsed && (
          <button
            type="button"
            onClick={onToggleSidebar}
            data-testid="sidebar-collapse-toggle"
            className="chrome-bubble glass hidden md:inline-flex"
            aria-label={t('common.showSidebar')}
          >
            <MorphIcon icon={PanelLeftOpen} size={18} />
          </button>
        )}
      </div>
      <div className="chrome-right">
        <NotificationBell {...bell} />
      </div>
    </>
  );
};

export const ShellChrome = React.memo(ShellChromeView);
