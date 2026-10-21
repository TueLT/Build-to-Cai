import React from 'react';
import { useTranslation } from 'react-i18next';
import { Menu, Search } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { NotificationBell } from './NotificationBell';

type BellProps = React.ComponentProps<typeof NotificationBell>;

interface ShellChromeProps extends BellProps {
  /** Mobile (< 768px): mở/đóng drawer sidebar. Desktop thu/mở bằng nút trong chính sidebar (thanh thu gọn 64px). */
  onToggleSidebar: () => void;
  /** Spec 140 §3 (north-star NV-3): trên điện thoại mở bảng tìm kiếm bằng nút ở thanh trên (desktop: nút trong sidebar). */
  onOpenSearch?: () => void;
}

/**
 * Khung nổi: nút mở drawer sidebar (trái, chỉ mobile) và chuông thông báo (góc phải khung nhìn, mọi kích thước).
 * Vùng đệm `--chrome-top` của <main> chừa chỗ cho các nút; chuông giữ vị trí khi sidebar/Inspector thu hoặc mở.
 */
const ShellChromeView: React.FC<ShellChromeProps> = ({ onToggleSidebar, onOpenSearch, ...bell }) => {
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
        {onOpenSearch && (
          <button type="button" onClick={onOpenSearch} className="chrome-bubble glass md:hidden" aria-label={t('nav.search')}>
            <MorphIcon icon={Search} size={18} />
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
