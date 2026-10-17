import React from 'react';
import type { DecisionChoice } from '../../api/client';

/**
 * Dòng trạng thái ở cuối tin xin duyệt và mục tự duyệt (Spec 081): một dòng "<dấu> <kết quả> · <quyết định>", vd
 * "✓ Đã thực hiện · bạn đã duyệt", "Đã gửi cho X · chờ X nhận · bạn đã duyệt", "✕ Bạn đã từ chối",
 * "✓ Tự duyệt theo quy tắc của bạn · Xem lý do". Người duyệt, bộ duyệt tự động (ADR 014) và người khác trong phòng dùng
 * chung một kiểu dòng, chỉ khác chữ. Phần đầu (dấu + chữ) mang màu của trạng thái; các phần sau màu chữ phụ, cách nhau
 * bằng "·".
 */

export type StatusTone = 'success' | 'danger' | 'neutral' | 'muted';

const TONE: Record<StatusTone, string> = {
  success: 'text-[var(--green)]',
  danger: 'text-[var(--red)]',
  neutral: 'text-[var(--foreground)]',
  muted: 'text-[var(--muted-foreground)]',
};

/** Phần đầu dòng: dấu, chữ và màu. */
export type StatusHead = { mark?: React.ReactNode; tone: StatusTone; text: React.ReactNode };

/** Dấu và màu khi quyết định đứng đầu dòng (không có kết quả): "✓ Bạn đã duyệt", "✕ Bạn đã từ chối", "↺ Bạn đã yêu cầu
 * sửa". Từ chối/yêu cầu sửa là lựa chọn của người, không phải lỗi: màu chữ phụ. */
export const DECISION_MARK: Record<DecisionChoice, Pick<StatusHead, 'mark' | 'tone'>> = {
  approve: { mark: <span aria-hidden="true">✓</span>, tone: 'success' },
  reject: { mark: <span aria-hidden="true">✕</span>, tone: 'muted' },
  revise: { mark: <span aria-hidden="true">↺</span>, tone: 'muted' },
};

/** Một dòng kết quả của effect: việc giao cho người, "Đang thực hiện", "Đã thực hiện" hoặc "Không thực hiện được". */
export type OutcomeLine = StatusHead & { key: string; testId: string; status: string };

/** Quyết định của dòng. Không có kết quả: `head` đứng đầu dòng ("✕ Bạn đã từ chối"), `rest` đi sau (vd nút "Xem lý do").
 * Có kết quả: `after` nối sau dòng kết quả cuối ("✓ Đã thực hiện · bạn đã duyệt"). */
export type StatusDecision = {
  head: StatusHead; rest?: React.ReactNode[]; after: React.ReactNode[]; testId?: string; status?: string;
};

export function StatusLine({ head, rest = [], testId, status }: {
  head: StatusHead; rest?: React.ReactNode[]; testId?: string; status?: string;
}) {
  return (
    <p data-testid={testId} data-status={status}
      className="flex flex-wrap items-center gap-x-1.5 text-[length:var(--chat-small)] leading-relaxed">
      <span className={`flex items-center gap-1.5 ${TONE[head.tone]}`}>
        {head.mark}
        <span>{head.text}</span>
      </span>
      {rest.map((part, index) => (
        <React.Fragment key={index}>
          <span aria-hidden="true" className="text-[var(--muted-foreground)]">·</span>
          <span className="text-[var(--muted-foreground)]">{part}</span>
        </React.Fragment>
      ))}
    </p>
  );
}

/** Kết quả · quyết định: có kết quả thì quyết định nối sau dòng kết quả cuối (giao nhiều việc: mỗi việc một dòng); không
 * có kết quả thì một dòng chỉ có quyết định. */
export function OutcomeStatus({ outcome, decision }: { outcome: OutcomeLine[]; decision?: StatusDecision }) {
  if (!outcome.length) {
    return decision
      ? <StatusLine head={decision.head} rest={decision.rest} testId={decision.testId} status={decision.status} />
      : null;
  }
  return (
    <>
      {outcome.map(({ key, testId, status, ...head }, index) => (
        <StatusLine key={key} head={head} testId={testId} status={status}
          rest={index === outcome.length - 1 ? decision?.after : undefined} />
      ))}
    </>
  );
}
