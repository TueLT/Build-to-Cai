import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Message } from '../../api/client';
import { OutcomeStatus, type OutcomeLine } from './StatusLine';

/**
 * Mục "Đã tự duyệt" (Spec 054 §7, ADR 014): bộ duyệt tự động đã duyệt một effect thay requester ở chế độ Tự động. Phản
 * hồi #12: một dòng "✓ Tự duyệt theo quy tắc của bạn · Xem lý do"; bấm "Xem lý do" mới hiện hành động và lý do đầy đủ.
 * Không có nút hủy (Q20). `outcome`: kết quả của effect khi run không có thẻ phiếu riêng — backend không còn gửi câu
 * "Đã chuyển việc…" riêng. Spec 081: cùng kiểu dòng với dòng người duyệt (`StatusLine`); có kết quả thì quyết định nối sau
 * kết quả trên cùng một dòng: "✓ Đã thực hiện · tự duyệt theo quy tắc của bạn · Xem lý do".
 */
export function AutoApprovalNote({ message, outcome = [] }: { message: Message; outcome?: OutcomeLine[] }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const detailId = useId();
  const note = message.auto_approval;
  const detail = note ? `${note.action} — ${t('autoApproval.reason')}: ${note.reason}` : message.text ?? '';
  const toggle = detail ? [(
    <button key="reason" type="button" aria-expanded={open} aria-controls={detailId} onClick={() => setOpen(!open)}
      className="font-medium link">
      {open ? t('autoApproval.hideReason') : t('autoApproval.showReason')}
    </button>
  )] : [];
  return (
    <div id={`message-${message.message_id}`} data-testid="auto-approval-note" role="group"
      aria-label={t('autoApproval.label')} className="flex flex-col gap-0.5 text-[length:var(--chat-small)] leading-relaxed">
      <OutcomeStatus outcome={outcome} decision={{
        head: { mark: <span aria-hidden="true">✓</span>, tone: 'success', text: t('autoApproval.oneLine') },
        rest: toggle, after: [t('chat.outcome.autoApproved'), ...toggle],
      }} />
      {open && detail && (
        <p id={detailId} data-testid="auto-approval-detail" className="msg-prose mt-0.5 text-[var(--muted-foreground)]">
          {detail}
        </p>
      )}
    </div>
  );
}
