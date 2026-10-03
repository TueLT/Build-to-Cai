import { render, screen, within } from '@testing-library/react';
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
  it('hiện hành động và lý do của bộ duyệt tự động, không có nút hủy', () => {
    render(<AutoApprovalNote message={MESSAGE} />);
    const note = screen.getByTestId('auto-approval-note');
    expect(note).toHaveAccessibleName('Bộ duyệt tự động đã duyệt thay bạn');
    expect(note).toHaveTextContent('Đã tự duyệt: Giao rà soát cổng 04 (Giao việc → Người duyệt mẫu) — lý do: Đúng việc requester nhờ.');
    expect(within(note).queryByRole('button')).toBeNull();
  });

  it('thiếu chi tiết có cấu trúc thì hiện nguyên chữ của message', () => {
    render(<AutoApprovalNote message={{ ...MESSAGE, auto_approval: null }} />);
    expect(screen.getByTestId('auto-approval-note')).toHaveTextContent(MESSAGE.text!);
  });
});
