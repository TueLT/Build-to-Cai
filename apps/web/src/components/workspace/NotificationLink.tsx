import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router-dom';
import { ApiError, asApiError, markNotificationRead, type NotificationView } from '../../api/client';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { NotFoundPage } from '../common/PageStates';

/**
 * `/notifications/:notificationId` (Spec 168 §4–§5): link trong web push và email. Đánh dấu đọc (idempotent, trả thông báo)
 * rồi mở đúng chỗ như bấm trong chuông (`onOpen`), thay URL này bằng trang chủ để nút Back không quay lại link.
 * Thông báo của người khác hoặc của space khác → "Không tìm thấy trang" như mọi link không mở được.
 */
export function NotificationLink({ devUser, onOpen, onDone }: {
  devUser: string;
  onOpen: (notification: NotificationView) => void;
  /** Rời URL của link (thay bằng trang chủ) trước khi mở đích. */
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const { notificationId = '' } = useParams();
  const [error, setError] = useState<ApiError | null>(null);
  const [attempt, setAttempt] = useState(0);
  const latest = useRef({ onOpen, onDone });
  latest.current = { onOpen, onDone };
  const retry = useCallback(() => { setError(null); setAttempt((value) => value + 1); }, []);

  useEffect(() => {
    const controller = new AbortController();
    markNotificationRead(notificationId, { devUser, signal: controller.signal })
      .then((notification) => {
        latest.current.onDone();
        latest.current.onOpen(notification);
      })
      .catch((cause: unknown) => { if (!controller.signal.aborted) setError(asApiError(cause)); });
    return () => controller.abort();
  }, [notificationId, devUser, attempt]);

  if (error && (error.kind === 'not_found' || error.kind === 'forbidden')) return <NotFoundPage />;
  if (error) return <div className="p-6"><ApiErrorBanner error={error} onRetry={retry} /></div>;
  return <LoadingRegion loading label={t('notifications.opening')} />;
}
