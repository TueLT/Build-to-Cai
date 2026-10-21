import React from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, describeApiError } from '../../api/client';
import { LoadingText } from './Loading';
import { MorphIcon } from './MorphIcon';
import { Check, Copy, X } from 'lucide';

/**
 * Hiển thị lỗi API thật cho người dùng (Spec 140 D11, ER-1): câu dễ hiểu ở vị trí chính; mã yêu cầu (correlation_id)
 * sao chép được bằng một nút để gửi cho quản trị viên; HTTP/code nằm trong "Chi tiết kỹ thuật". `onDismiss` thì có nút
 * đóng. Không nuốt lỗi, không hiển thị dữ liệu giả thay cho lỗi.
 */
export const ApiErrorBanner: React.FC<{ error: ApiError; onRetry?: () => void; onDismiss?: () => void }> = ({
  error,
  onRetry,
  onDismiss,
}) => {
  const { t } = useTranslation();
  return (
  <div
    role="alert"
    className="flex items-start gap-3 p-3 rounded-lg border border-[var(--red)]/30 bg-[var(--red-soft)] text-xs text-[var(--foreground)]"
  >
    <div className="flex-1 space-y-1">
      <strong className="block font-semibold text-[var(--red)]">{describeApiError(error)}</strong>
      {error.correlationId && <CopyRequestId id={error.correlationId} />}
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
    {onDismiss && (
      <button type="button" onClick={onDismiss} aria-label={t('apiError.dismiss')}
        className="flex-none rounded p-1 text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
        <MorphIcon icon={X} size={14} />
      </button>
    )}
  </div>
  );
};

/** Nút "Sao chép mã yêu cầu": người dùng gửi mã này cho quản trị viên để tra log (correlation_id). */
export function CopyRequestId({ id }: { id: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = React.useState(false);
  const copy = () => {
    void navigator.clipboard?.writeText(id).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    }).catch(() => undefined);
  };
  return (
    <button type="button" onClick={copy} title={`${t('apiError.requestId')}: ${id}`}
      className="inline-flex items-center gap-1 text-xs text-[var(--muted-foreground)] underline-offset-2 hover:text-[var(--foreground)] hover:underline">
      <MorphIcon icon={copied ? Check : Copy} size={12} />
      <span aria-live="polite">{copied ? t('apiError.copied') : t('apiError.copyRequestId')}</span>
    </button>
  );
}

/** Trạng thái đang tải; luôn có text để người dùng biết UI chưa đứng hình. Xem common/Loading.tsx. */
export const ApiLoading = LoadingText;
