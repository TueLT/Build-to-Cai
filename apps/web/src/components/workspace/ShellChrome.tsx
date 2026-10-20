import React from 'react';
import { useTranslation } from 'react-i18next';
import { Menu } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { NotificationBell } from './NotificationBell';

type BellProps = React.ComponentProps<typeof NotificationBell>;

interface ShellChromeProps extends BellProps {
  /** Mobile (< 768px): mở/đóng drawer sidebar. Desktop thu/mở bằng nút trong chính sidebar (thanh thu gọn 64px). */
  onToggleSidebar: () => void;
}

/**
 * Khung nổi thay thanh trên cùng, chỉ ở mobile (< 768px): viên nang kính mở drawer sidebar (trái) và chuông thông báo
 * (phải). Nằm trong `.main-column`, đè lên vùng đệm `--chrome-top` của <main>. Desktop: chuông nằm ở đầu sidebar.
 */
const ShellChromeView: React.FC<ShellChromeProps> = ({ onToggleSidebar, ...bell }) => {
  const { t } = useTranslation();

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
      </div>
      <div className="chrome-right md:hidden">
        <NotificationBell {...bell} />
      </div>
    </>
  );
};

export const ShellChrome = React.memo(ShellChromeView);
