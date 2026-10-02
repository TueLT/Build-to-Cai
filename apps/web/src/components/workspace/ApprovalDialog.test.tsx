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
    // Mở xong thì focus nút Duyệt; không có chi tiết kỹ thuật trong pop-up.
    await waitFor(() => expect(within(decision).getByRole('button', { name: 'Duyệt' })).toHaveFocus());
    expect(dialog).not.toHaveTextContent('canonical');
    expect(dialog).not.toHaveTextContent('digest');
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
    expect(dialog).toHaveTextContent('Đang chờ user-khac duyệt. Bạn chỉ xem được phiếu này.');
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
});
