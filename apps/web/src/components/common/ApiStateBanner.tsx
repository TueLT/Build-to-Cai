import React from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, describeApiError } from '../../api/client';
import { LoadingText } from './Loading';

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
    className="flex items-start gap-3 p-3 rounded-lg border border-[var(--red)]/30 bg-[var(--red-soft)] text-xs text-[var(--foreground)]"
  >
    <div className="flex-1 space-y-1">
      <strong className="block font-semibold text-[var(--red)]">{describeApiError(error)}</strong>
      {/* Mã HTTP/code/correlation_id để đối chiếu log: thu vào "Chi tiết kỹ thuật", không đứng ở vị trí chính. */}
      <details className="text-xs text-[var(--muted-foreground)]">
        <summary className="cursor-pointer select-none">{t('apiError.technical')}</summary>
        <p className="mt-1">
          HTTP {error.status} · code <span className="mono">{error.code}</span>
          {error.correlationId ? (
            <>
              {' '}
              · correlation_id <span className="mono">{error.correlationId}</span>
            </>
          ) : null}
        </p>
        {error.message && error.message !== describeApiError(error) && <p className="mt-1">{error.message}</p>}
      </details>
    </div>
    {onRetry && (
      <button type="button" onClick={onRetry} className="btn ghost text-xs flex-none">
        {t('common.reload')}
      </button>
    )}
  </div>
  );
};

/** Trạng thái đang tải; luôn có text để người dùng biết UI chưa đứng hình. Xem common/Loading.tsx. */
export const ApiLoading = LoadingText;
