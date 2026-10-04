import { useTranslation } from 'react-i18next';

/** Spec 055 §4 (Q25): tin của viewer xếp hàng sau việc của chính viewer đang chạy (mỗi requester một việc mỗi hội
 * thoại/phòng; requester khác chạy song song). */
export function QueuedNotice() {
  const { t } = useTranslation();
  return (
    <div role="status" data-testid="queued-notice"
      className="flex justify-end text-[11px] text-[var(--muted-foreground)]">
      {t('steer.queued')}
    </div>
  );
}
