import { useTranslation } from 'react-i18next';
import { ListChecks, Zap } from 'lucide';
import { useApprovalMode } from '../../api/useApprovalMode';
import { MorphIcon } from '../common/MorphIcon';

/**
 * Chip chế độ duyệt cạnh ô nhập (Spec 054 §1): bấm để đổi nhanh giữa "Tự động" và "Duyệt kế hoạch trước" (lưu theo tài
 * khoản, áp cho yêu cầu kế tiếp). Admin org tắt `auto` thì chip khóa ở "Duyệt kế hoạch" và nói rõ lý do (chữ hiện trong
 * nhãn đọc màn hình và tooltip; trang Cài đặt ghi lý do bằng chữ cho màn cảm ứng).
 */
export function ApprovalModeChip() {
  const { t } = useTranslation();
  const approval = useApprovalMode();
  const mode = approval.effective;
  const next = mode === 'auto' ? 'plan_first' : 'auto';
  const label = approval.orgDisabled
    ? t('conversation.approvalMode.orgDisabled')
    : t('conversation.approvalMode.label', {
      mode: t(`settings.approval.modes.${mode}.label`), next: t(`settings.approval.modes.${next}.label`) });
  return (
    <button
      type="button"
      data-testid="approval-mode-chip"
      aria-label={label}
      title={approval.error ? t('conversation.approvalMode.saveFailed') : label}
      disabled={approval.orgDisabled || approval.saving}
      onClick={() => void approval.setMode(next)}
      className={`flex h-7 flex-none items-center gap-1 rounded-full px-2.5 text-xs font-medium transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)] disabled:cursor-not-allowed disabled:opacity-60 ${approval.error ? 'text-[var(--red)]' : 'text-[var(--muted-foreground)]'}`}
    >
      <MorphIcon icon={mode === 'auto' ? Zap : ListChecks} size={12} className="flex-none" />
      {/* Dưới 480px chỉ còn icon (nhãn đọc màn hình và tooltip vẫn đủ chữ) để ô soạn còn chỗ cho chữ. */}
      <span className="truncate max-[479px]:hidden">{t(`conversation.approvalMode.short.${mode}`)}</span>
    </button>
  );
}
