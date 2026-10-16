import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Message } from '../../api/client';
import { AutoApprovalNote } from './AutoApprovalNote';

/** Dữ liệu tổng hợp cho test; không phải dữ liệu thật. */
const MESSAGE: Message = {
  message_id: 'msg:run-1:auto_approval:run-1:proposal:1', conversation_id: 'conv-1', sequence: 7,
  author_ref: 'sample-orchestrator', request_id: 'req-1', run_id: 'run-1', kind: 'auto_approval',
  text: 'Đã tự duyệt: Giao rà soát cổng 04 (Giao việc → Người duyệt mẫu) — lý do: Đúng việc requester nhờ.',
  content_ref: null, source_refs: [], created_at: '2000-01-01T00:00:00Z', attachments: [],
  auto_approval: {
    proposal_id: 'run-1:proposal', proposal_revision: 1,
    action: 'Giao rà soát cổng 04 (Giao việc → Người duyệt mẫu)', reason: 'Đúng việc requester nhờ.',
  },
};

describe('AutoApprovalNote — mục "Đã tự duyệt" (Spec 054 §7)', () => {
  it('phản hồi #12: một dòng "✓ Tự duyệt theo quy tắc của bạn · Xem lý do"; mở ra mới thấy hành động và lý do; không có nút hủy', () => {
    render(<AutoApprovalNote message={MESSAGE} />);
    const note = screen.getByTestId('auto-approval-note');
    expect(note).toHaveAccessibleName('Bộ duyệt tự động đã duyệt thay bạn');
    expect(note).toHaveTextContent('✓Tự duyệt theo quy tắc của bạn·Xem lý do');
    expect(note).not.toHaveTextContent('Đúng việc requester nhờ.');
    const toggle = within(note).getByRole('button', { name: 'Xem lý do' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(screen.getByTestId('auto-approval-detail'))
      .toHaveTextContent('Giao rà soát cổng 04 (Giao việc → Người duyệt mẫu) — lý do: Đúng việc requester nhờ.');
    // Chỉ có nút mở/thu lý do, không có nút hủy.
    expect(within(note).getAllByRole('button').map((button) => button.textContent)).toEqual(['Ẩn lý do']);
  });

  it('Spec 081: có kết quả thì kết quả · tự duyệt nằm trên một dòng (cùng kiểu dòng người duyệt); "Xem lý do" vẫn mở lý do', () => {
    render(<AutoApprovalNote message={MESSAGE} outcome={[{ key: 'applied', testId: 'effect-outcome', status: 'done',
      tone: 'success', mark: <span aria-hidden="true">✓</span>, text: 'Đã thực hiện' }]} />);
    const note = screen.getByTestId('auto-approval-note');
    expect(note.querySelectorAll('p')).toHaveLength(1);
    expect(within(note).getByTestId('effect-outcome'))
      .toHaveTextContent(/^✓Đã thực hiện·tự duyệt theo quy tắc của bạn·Xem lý do$/);
    fireEvent.click(within(note).getByRole('button', { name: 'Xem lý do' }));
    expect(screen.getByTestId('auto-approval-detail')).toHaveTextContent('lý do: Đúng việc requester nhờ.');
  });

  it('thiếu chi tiết có cấu trúc thì phần mở ra là nguyên chữ của message', () => {
    render(<AutoApprovalNote message={{ ...MESSAGE, auto_approval: null }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Xem lý do' }));
    expect(screen.getByTestId('auto-approval-detail')).toHaveTextContent(MESSAGE.text!);
  });
});
