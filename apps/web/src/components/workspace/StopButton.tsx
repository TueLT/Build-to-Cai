import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Square } from 'lucide';
import type { RunView } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';

/** Spec 055 §4: nút "Dừng" riêng một việc, xác nhận một bước. Đã bấm (`stop_requested`) → "Đang dừng…" tới khi run kết
 * thúc ở điểm an toàn kế tiếp. */
export function StopButton({ run, agentName, disabled = false, onStop }: {
  run: RunView;
  agentName: string;
  disabled?: boolean;
  onStop: (run: RunView) => void;
}) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  if (run.stop_requested) {
    return <span role="status" className="text-xs text-[var(--muted-foreground)]">{t('steer.stopping')}</span>;
  }
  if (!confirming) {
    return (
      <button type="button" className="btn ghost !h-7 gap-1 text-xs" disabled={disabled} title={t('steer.stopHint')}
        onClick={() => setConfirming(true)}>
        <MorphIcon icon={Square} size={11} />
        {t('steer.stop')}
      </button>
    );
  }
  return (
    <span role="group" aria-label={t('steer.stop')} className="flex flex-wrap items-center gap-2 text-xs text-[var(--foreground)]">
      <span>{t('steer.stopConfirm', { name: agentName })}</span>
      <button type="button" className="btn primary !h-7 text-xs" disabled={disabled}
        onClick={() => { setConfirming(false); onStop(run); }}>
        {t('steer.stopYes')}
      </button>
      <button type="button" className="btn ghost !h-7 text-xs" onClick={() => setConfirming(false)}>{t('steer.stopNo')}</button>
    </span>
  );
}
