import React from 'react';
import { useTranslation } from 'react-i18next';
import { CheckSquare, LayoutGrid, ShieldOff, Users } from 'lucide';
import type { NavPage } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';

/**
 * Trang thay cho màn chỉ dành cho quản trị khi danh tính đang chọn không có quyền (vd. đổi người mẫu ngay trên màn
 * Quản trị): không hiện lỗi 403 mà mời chọn một màn khác.
 */
export function AccessDeniedPage({ onNavigate }: { onNavigate: (page: NavPage) => void }) {
  const { t } = useTranslation();
  const choices: { page: NavPage; label: string; icon: typeof LayoutGrid }[] = [
    { page: 'workspace', label: t('nav.workspace'), icon: LayoutGrid },
    { page: 'tasks', label: t('nav.tasks'), icon: CheckSquare },
    { page: 'members', label: t('nav.members'), icon: Users },
  ];
  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center px-6 text-center">
      <span className="mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-[var(--secondary)] text-[var(--muted-foreground)]">
        <MorphIcon icon={ShieldOff} size={22} />
      </span>
      <h1 className="text-lg font-semibold text-[var(--foreground)]">{t('accessDenied.title')}</h1>
      <p className="mt-1 max-w-sm text-sm text-[var(--muted-foreground)]">{t('accessDenied.body')}</p>
      <div className="mt-5 flex flex-wrap justify-center gap-2">
        {choices.map(({ page, label, icon }, index) => (
          <button key={page} type="button" onClick={() => onNavigate(page)}
            className={`btn !h-9 gap-1.5 text-sm ${index === 0 ? 'primary' : ''}`}>
            <MorphIcon icon={icon} size={15} />{label}
          </button>
        ))}
      </div>
    </div>
  );
}
