import React from 'react';
import { useTranslation } from 'react-i18next';
import { KeyRound } from 'lucide';
import { MorphIcon } from './MorphIcon';

/**
 * Tài khoản chưa chạy được agent nào (`hasNoAgentAccess`, thường là chưa được gắn vào role): lời nhắn trung tính thay cho
 * banner lỗi 403 — đây là trạng thái chờ quản trị viên cấp quyền, không phải sự cố. `compact` cho thanh bên.
 */
export const NoAccessNotice: React.FC<{ compact?: boolean; onReload?: () => void }> = ({ compact = false, onReload }) => {
  const { t } = useTranslation();
  if (compact) {
    return (
      <p role="status" className="rounded-lg border border-[var(--border)] bg-[var(--muted)] px-3 py-2 text-xs text-[var(--muted-foreground)]">
        {t('noAccess.short')}
      </p>
    );
  }
  return (
    <div role="status" className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-[var(--border)] px-6 py-10 text-center">
      <span className="flex h-10 w-10 items-center justify-center rounded-full bg-[var(--muted)] text-[var(--muted-foreground)]">
        <MorphIcon icon={KeyRound} size={18} />
      </span>
      <div className="max-w-md space-y-1">
        <p className="text-sm font-semibold text-[var(--foreground)]">{t('noAccess.title')}</p>
        <p className="text-xs text-[var(--muted-foreground)]">{t('noAccess.body')}</p>
      </div>
      {onReload && (
        <button type="button" className="btn !h-8 text-xs" onClick={onReload}>{t('noAccess.reload')}</button>
      )}
    </div>
  );
};
