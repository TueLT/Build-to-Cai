import { useTranslation } from 'react-i18next';
import { ShieldCheck } from 'lucide';
import type { Message } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';

/**
 * Mục "Đã tự duyệt: … — lý do: …" (Spec 054 §7, ADR 014): bộ duyệt tự động đã duyệt một effect thay requester ở chế độ
 * Tự động. Nằm theo thứ tự thời gian trong hội thoại như một dòng nhẹ; không có nút hủy (Q20).
 */
export function AutoApprovalNote({ message }: { message: Message }) {
  const { t } = useTranslation();
  const note = message.auto_approval;
  return (
    <article id={`message-${message.message_id}`} data-testid="auto-approval-note" aria-label={t('autoApproval.label')}
      className="flex items-start gap-2 pl-7 text-xs leading-relaxed text-[var(--muted-foreground)]">
      <span className="mt-0.5 flex-none text-[var(--green)]"><MorphIcon icon={ShieldCheck} size={14} /></span>
      {note ? (
        <p className="min-w-0">
          <span className="font-medium text-[var(--foreground)]">{t('autoApproval.title')}:</span>{' '}
          {note.action} — {t('autoApproval.reason')}: {note.reason}
        </p>
      ) : (
        <p className="min-w-0">{message.text}</p>
      )}
    </article>
  );
}
