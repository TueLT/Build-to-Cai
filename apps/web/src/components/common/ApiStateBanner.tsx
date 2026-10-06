import React from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, describeApiError } from '../../api/client';

/**
 * Hiển thị lỗi API thật cho người dùng: nói rõ 401/403/404/409/503 và giữ correlation_id để
 * đối chiếu log backend. Không nuốt lỗi, không hiển thị dữ liệu giả thay cho lỗi.
 */
export const ApiErrorBanner: React.FC<{ error: ApiError; onRetry?: () => void }> = ({
  error,
  onRetry,
}) => {
  const { t } = useTranslation();
  return (
  <div
    role="alert"
    className="flex items-start gap-3 p-3 rounded-lg border border-[var(--red)]/30 bg-rose-50 dark:bg-rose-950/30 text-xs text-[var(--foreground)]"
  >
    <div className="flex-1 space-y-1">
      <strong className="block font-semibold text-[var(--red)]">{describeApiError(error)}</strong>
      <p className="text-[11px] text-[var(--muted-foreground)]">
        HTTP {error.status} · code <span className="mono">{error.code}</span>
        {error.correlationId ? (
          <>
            {' '}
            · correlation_id <span className="mono">{error.correlationId}</span>
          </>
        ) : null}
      </p>
      {error.message && error.message !== describeApiError(error) && (
        <p className="text-[11px] text-[var(--muted-foreground)]">{error.message}</p>
      )}
    </div>
    {onRetry && (
      <button type="button" onClick={onRetry} className="btn ghost text-xs flex-none">
        {t('common.reload')}
      </button>
    )}
  </div>
  );
};

/** Trạng thái đang tải; luôn có text để người dùng biết UI chưa đứng hình. */
export const ApiLoading: React.FC<{ label?: string }> = ({ label }) => {
  const { t } = useTranslation();
  return (
    <p className="text-xs text-[var(--muted-foreground)] flex items-center gap-2 p-3">
      <span className="w-2 h-2 rounded-full bg-[var(--amber)] animate-pulse" />
      {label ?? t('common.loading')}
    </p>
  );
};
