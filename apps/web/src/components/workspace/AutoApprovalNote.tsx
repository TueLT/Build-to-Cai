import React, { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Message } from '../../api/client';

/**
 * Mục "Đã tự duyệt" (Spec 054 §7, ADR 014): bộ duyệt tự động đã duyệt một effect thay requester ở chế độ Tự động. Phản
 * hồi #12: một dòng "✓ Tự duyệt theo quy tắc của bạn · Xem lý do"; bấm "Xem lý do" mới hiện hành động và lý do đầy đủ.
 * Không có nút hủy (Q20). `outcome`: kết quả của effect (đã gửi cho <người> · chờ nhận / đã thực hiện) khi run không có
 * thẻ phiếu riêng — backend không còn gửi câu "Đã chuyển việc…" riêng.
 */
export function AutoApprovalNote({ message, outcome }: { message: Message; outcome?: React.ReactNode }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const detailId = useId();
  const note = message.auto_approval;
  const detail = note ? `${note.action} — ${t('autoApproval.reason')}: ${note.reason}` : message.text ?? '';
  return (
    <div id={`message-${message.message_id}`} data-testid="auto-approval-note" role="group"
      aria-label={t('autoApproval.label')} className="text-[length:var(--chat-small)] leading-relaxed">
      <p className="flex flex-wrap items-center gap-x-1.5 text-[var(--green)]">
        <span aria-hidden="true">✓</span>
        <span>{t('autoApproval.oneLine')}</span>
        {detail && (
          <>
            <span aria-hidden="true" className="text-[var(--muted-foreground)]">·</span>
            <button type="button" aria-expanded={open} aria-controls={detailId} onClick={() => setOpen(!open)}
              className="font-medium text-[var(--blue)] hover:underline">
              {open ? t('autoApproval.hideReason') : t('autoApproval.showReason')}
            </button>
          </>
        )}
      </p>
      {outcome && <div className="mt-0.5 flex flex-col gap-0.5">{outcome}</div>}
      {open && detail && (
        <p id={detailId} data-testid="auto-approval-detail" className="msg-prose mt-1 text-[var(--muted-foreground)]">
          {detail}
        </p>
      )}
    </div>
  );
}
