import type React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { ApprovalDialog } from './ApprovalDialog';

/** Dữ liệu tổng hợp cho test; không phải dữ liệu thật. */
const AGENT = 'sample-orchestrator';
const VIEW = {
  proposal_id: 'prop-1', run_id: 'run-1', revision: 2, version: 5, status: 'pending', kind: 'effect',
  action: 'tool.write', approver_ref: MANAGER, recipient_ref: AGENT, candidates: [], content_digest: 'digest',
  expires_at: '2099-01-01T00:00:00Z', source_refs: [], effect_ref: null, step: null,
  canonical_payload: { title: 'Cập nhật giá 12 SKU', summary: 'Giảm trung bình 6%.', fields: { range: 'F2:F6' } },
  tool_effect: {
    connector: 'mcp', connector_id: 'gsheets', input_schema: {}, remote_tool: 'update_cells', risk_tier: 'W',
    server_origin: 'https://sheets.example.test', tool_id: 'sheets.update_cells',
    preview: { status: 'ok', name: 'Giá bán', target: 'Sheet1!F2:F6', changes_total: 5, changes_truncated: false,
      changes: [2, 3, 4, 5, 6].map((row) => ({ cell: `F${row}`, before: `${row}00000`, after: `${row}50000` })) },
  },
};

function open(view: object = VIEW, extra: Partial<React.ComponentProps<typeof ApprovalDialog>> = {}) {
  const stub = stubFetch((url, init) => {
    if (url.endsWith('/approvals/prop-1/decisions') && init?.method === 'POST') {
      return jsonResponse({ proposal_id: 'prop-1', revision: 2, choice: 'approve', processing_status: 'accepted' }, 202);
    }
    if (url.endsWith('/approvals/prop-1')) return jsonResponse(view);
    return undefined;
  });
  const onClose = vi.fn();
  const onDecided = vi.fn();
  render(
    <WithDirectory>
      <ApprovalDialog proposalId="prop-1" devUser={MANAGER} proposerRef={AGENT} onClose={onClose} onDecided={onDecided} {...extra} />
    </WithDirectory>,
  );
  return { stub, onClose, onDecided };
}

afterEach(() => vi.unstubAllGlobals());

describe('ApprovalDialog — phiếu duyệt tối giản trong hội thoại', () => {
  it('chỉ giữ ai xin, việc gì, đúng nội dung sẽ chạy (3 thay đổi đầu, xem cả N) và ba nút quyết định', async () => {
    open();
    const dialog = await screen.findByRole('dialog', { name: 'Cập nhật giá 12 SKU' });
    expect(dialog).toHaveTextContent('Điều phối mẫu xin bạn duyệt');
    const runs = within(dialog).getByTestId('approval-runs');
    expect(runs).toHaveTextContent('Sẽ ghi vào Giá bán');
    expect(runs).toHaveTextContent('5 thay đổi');
    expect(within(runs).getByText('F2')).toBeInTheDocument();
    expect(within(runs).queryByText('F6')).toBeNull();
    fireEvent.click(within(runs).getByRole('button', { name: 'Xem cả 5 thay đổi' }));
    expect(within(runs).getByText('F6')).toBeInTheDocument();
    const decision = within(dialog).getByRole('group', { name: 'Quyết định' });
    expect(within(decision).getAllByRole('button').map((button) => button.textContent)).toEqual(['Từ chối', 'Yêu cầu sửa', 'Duyệt']);
    // Mở xong thì focus tiêu đề, không focus nút Duyệt (Enter theo phản xạ không duyệt nhầm); không có chi tiết kỹ thuật.
    await waitFor(() => expect(within(dialog).getByRole('heading', { name: 'Cập nhật giá 12 SKU' })).toHaveFocus());
    expect(within(decision).getByRole('button', { name: 'Duyệt' })).not.toHaveFocus();
    expect(dialog).not.toHaveTextContent('canonical');
    expect(dialog).not.toHaveTextContent('digest');
  });

  it('Spec 063 §3: đề xuất routine của requester hiện tiêu đề và mô tả lịch — không trường thô (F12), không "chuyển cho" ai', async () => {
    open({
      ...VIEW, action: 'routine_create', recipient_ref: 'tool:routine_create', tool_effect: null,
      canonical_payload: { title: 'Tạo lịch chạy 07:00 (Thứ 2–Thứ 6): Liệt kê xe chưa sẵn sàng',
        summary: 'Lịch chạy định kỳ mới: lúc 07:00 (Asia/Ho_Chi_Minh), Thứ 2–Thứ 6.',
        fields: { schedule: '07:00', weekdays: '1,2,3,4,5' } },
    });
    const dialog = await screen.findByRole('dialog');
    const runs = within(dialog).getByTestId('approval-runs');
    expect(runs).toHaveTextContent('Lịch chạy định kỳ của bạn');
    expect(runs).toHaveTextContent('Thứ 2–Thứ 6');
    expect(runs).not.toHaveTextContent('1,2,3,4,5');
    expect(runs).not.toHaveTextContent('weekdays');
    expect(runs).not.toHaveTextContent('Sẽ chuyển cho');
  });

  it('Spec 065 §7: đề xuất template_update của trợ lý quản trị hiện diff trước → sau theo mục, ticket và ghi chú', async () => {
    open({
      ...VIEW, action: 'template_update', recipient_ref: 'tool:template_update', tool_effect: null,
      canonical_payload: { title: 'Sửa Template: skills/planning-work', summary: 'T-3: Sửa giờ ca', fields: {} },
      template_update: { status: 'ok', base_version: 12, note: 'Sửa giờ ca sáng', ticket_refs: ['T-3'], items: [
        { section: 'skills', id: 'planning-work', change: 'update',
          diff: ['--- skills/planning-work (trước)', '+++ skills/planning-work (sau)', '@@ -1,2 +1,2 @@',
            ' instructions: |', '-  Ca sáng 9h', '+  Ca sáng 7h'].join('\n') },
      ] },
    });
    const dialog = await screen.findByRole('dialog');
    const card = within(dialog).getByTestId('template-update');
    expect(card).toHaveTextContent('Template version mới từ v12');
    expect(within(card).getByTestId('template-update-tickets')).toHaveTextContent('T-3');
    expect(card).toHaveTextContent('Sửa giờ ca sáng');
    expect(within(card).getByText('skills/planning-work')).toBeInTheDocument();
    expect(within(card).getByText('-  Ca sáng 9h', { normalizer: (text) => text })).toBeInTheDocument();
    expect(within(card).getByText('+  Ca sáng 7h', { normalizer: (text) => text })).toBeInTheDocument();
    expect(card).not.toHaveTextContent('+++');
    expect(within(dialog).getByRole('button', { name: 'Duyệt' })).toBeEnabled();
  });

  it('Spec 065: template_update không dựng được thì báo duyệt sẽ thất bại', async () => {
    open({ ...VIEW, action: 'template_update', recipient_ref: 'tool:template_update', tool_effect: null,
      template_update: { status: 'unavailable', code: 'invalid_change', message: 'skills/x không tồn tại.' } });
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByTestId('template-update-unavailable')).toHaveTextContent('skills/x không tồn tại.');
  });

  it('Duyệt gửi đúng revision + version, báo đã quyết định rồi đóng', async () => {
    const { stub, onClose, onDecided } = open();
    fireEvent.click(await screen.findByRole('button', { name: 'Duyệt' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    const [post] = stub.callsTo('/decisions');
    expect(post.body).toEqual({ proposal_revision: 2, expected_version: 5, choice: 'approve', comment: null });
    expect(onDecided).toHaveBeenCalledWith(expect.objectContaining({ run_id: 'run-1', revision: 2 }), 'approve');
  });

  it('Yêu cầu sửa mới hiện ô góp ý; gửi trống thì báo lỗi, có góp ý thì gửi kèm', async () => {
    const { stub } = open();
    fireEvent.click(await screen.findByRole('button', { name: 'Yêu cầu sửa' }));
    const box = screen.getByRole('textbox', { name: 'Góp ý cho agent' });
    await waitFor(() => expect(box).toHaveFocus());
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu sửa' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Viết góp ý để agent biết phải sửa gì.');
    expect(stub.callsTo('/decisions')).toHaveLength(0);
    fireEvent.change(box, { target: { value: 'Giữ giá quạt đứng' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu sửa' }));
    await waitFor(() => expect(stub.callsTo('/decisions')).toHaveLength(1));
    expect(stub.callsTo('/decisions')[0].body).toMatchObject({ choice: 'revise', comment: 'Giữ giá quạt đứng' });
  });

  it('Esc đóng pop-up', async () => {
    const { onClose } = open();
    await screen.findByRole('dialog');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('không phải người duyệt hoặc phiếu đã xử lý: chỉ xem, không có nút quyết định', async () => {
    open({ ...VIEW, approver_ref: 'user-khac' });
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByRole('group', { name: 'Quyết định' })).toBeNull();
    expect(dialog).toHaveTextContent('Đang chờ user-khac duyệt. Bạn chỉ xem được yêu cầu duyệt này.');
  });

  it('Spec 054 §5: phiếu effect task nói rõ "Duyệt" tạo việc gì, giao cho ai (tên + role), không chép phân tích', async () => {
    open({ ...VIEW, action: 'assign_task', recipient_ref: 'user-sample-reviewer-1', tool_effect: null,
      canonical_payload: { title: 'Kiểm tra trạm sạc khu A', summary: 'Phân tích dài: tỷ lệ giảm do trạm sạc lỗi.',
        requested_followup: 'Kiểm tra 3 trạm trước 09:00', fields: { due_date: '2030-01-01' } },
      task_effect: { effect_type: 'assign_task', description: 'Giao việc kiểm tra thực tế', recipient_role: 'reviewer',
        recipient_role_title: 'Chuyên viên rà soát tồn kho' } });
    const dialog = await screen.findByRole('dialog', { name: 'Kiểm tra trạm sạc khu A' });
    expect(within(dialog).getByTestId('approval-will-do')).toHaveTextContent('Khi bấm Duyệt');
    const runs = within(dialog).getByTestId('approval-runs');
    expect(within(runs).getByTestId('approval-task-title')).toHaveTextContent('Tạo việc “Kiểm tra trạm sạc khu A”');
    expect(within(runs).getByTestId('approval-recipient')).toHaveTextContent('Chuyên viên rà soát 1');
    expect(runs).toHaveTextContent('vai trò Chuyên viên rà soát tồn kho');
    expect(runs).toHaveTextContent('Kiểm tra 3 trạm trước 09:00');
    expect(runs).toHaveTextContent('due_date');
    expect(runs).toHaveTextContent('Loại: Giao việc kiểm tra thực tế');
    // Phân tích nằm ở câu trả lời trong chat, không lặp ở phiếu.
    expect(dialog).not.toHaveTextContent('Phân tích dài');
  });

  it('phiếu một bước giao việc: hiện agent nhận và việc được giao', async () => {
    open({ ...VIEW, kind: 'step', tool_effect: null, step: {
      agent_ref: AGENT, description: 'Giao rà soát cho agent phân tích', reason: 'Cần số liệu', origin: 'approval_rule',
      corpus_refs: [], action: { outcome_kind: 'delegate', assignments: [{ target_agent_id: 'sample-analyst', objective: 'Đọc số liệu kho' }] },
    } });
    const dialog = await screen.findByRole('dialog', { name: 'Giao rà soát cho agent phân tích' });
    const runs = within(dialog).getByTestId('approval-runs');
    expect(runs).toHaveTextContent('sample-analyst');
    expect(runs).toHaveTextContent('Đọc số liệu kho');
  });

  it('Spec 054 §7: phiếu bộ duyệt tự động chặn hiện lý do cho requester, vẫn có ba nút quyết định', async () => {
    open({ ...VIEW, auto_review: { verdict: 'block', reason: 'Yêu cầu chỉ nhờ phân tích, không nhờ ghi Sheet.' } });
    const dialog = await screen.findByRole('dialog', { name: 'Cập nhật giá 12 SKU' });
    expect(within(dialog).getByTestId('auto-review')).toHaveTextContent(
      'Bộ duyệt tự động không duyệt thay bạn: Yêu cầu chỉ nhờ phân tích, không nhờ ghi Sheet.');
    expect(within(dialog).getByRole('button', { name: 'Duyệt' })).toBeInTheDocument();
  });

  it('phiếu không qua bộ duyệt tự động không có dòng lý do', async () => {
    open();
    const dialog = await screen.findByRole('dialog', { name: 'Cập nhật giá 12 SKU' });
    expect(within(dialog).queryByTestId('auto-review')).toBeNull();
  });
});
