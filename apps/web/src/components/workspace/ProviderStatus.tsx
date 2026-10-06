import { useTranslation } from 'react-i18next';
import { formatTime } from '../../lib/locale';
import type { RunView } from '../../api/client';

/** Spec 051: run đang chờ provider model (lỗi tạm thời hết retry trong lượt). Không phải chờ người: không vào "Cần xử lý",
 *  không có nút Tiếp tục; worker tự chạy tiếp cùng run sau `resume_after`. */
export function isProviderWait(run: RunView | undefined): boolean {
  return !!run && run.status === 'waiting_human' && run.wait_reason === 'provider_backoff';
}

/** Run chờ người thật (duyệt, trả lời, cấp quyền, tạm dừng) — không gồm chờ provider. */
export function isHumanWait(run: RunView | undefined): boolean {
  return !!run && run.status === 'waiting_human' && run.wait_reason !== 'provider_backoff';
}

/** Chuỗi cố định "API status: down" (không dịch) và giờ thử lại từ `RunView.resume_after` là phần tử riêng. */
export function ProviderDownStatus({ run, className = '', label = true }: {
  run: RunView; className?: string; /** false: chỉ giờ thử lại (chuỗi đã có ở dòng tóm tắt). */ label?: boolean;
}) {
  const { t } = useTranslation();
  const at = run.resume_after ? new Date(run.resume_after) : null;
  const valid = at && !Number.isNaN(at.getTime());
  if (!label && !valid) return null;
  return (
    <span className={`inline-flex min-w-0 items-baseline gap-1.5 text-xs ${className}`} data-testid="provider-down">
      {label && <span className="flex-none font-medium text-[var(--amber)]">{t('activity.providerDown')}</span>}
      {valid && (
        <time dateTime={run.resume_after ?? undefined} data-testid="provider-retry-at"
          className="truncate text-[var(--muted-foreground)]">
          {t('activity.providerRetryAt', { time: formatTime(at) })}
        </time>
      )}
    </span>
  );
}
