import { useTranslation } from 'react-i18next';
import { CornerDownRight } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';

/** Spec 055 §4 (Q10.3): tin của người khác gửi agent đang làm việc cho viewer chỉ là tin thường; viewer (requester) bấm
 * "Áp dụng" để gửi đúng chữ đó làm chỉ dẫn (ghi tin gốc). */
export function ApplyGuidanceButton({ agentName, disabled = false, onApply }: {
  agentName: string;
  disabled?: boolean;
  onApply: () => void;
}) {
  const { t } = useTranslation();
  return (
    <button type="button" className="btn ghost !h-7 gap-1 text-xs" disabled={disabled}
      title={t('steer.applyHint', { name: agentName })} onClick={onApply}>
      <MorphIcon icon={CornerDownRight} size={12} />
      {t('steer.apply')}
    </button>
  );
}
