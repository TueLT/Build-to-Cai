import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApprovalPanel } from './ApprovalPanel';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const PROPOSAL_ID = 'run-1:proposal';

const APPROVAL = {
  proposal_id: PROPOSAL_ID,
  run_id: 'run-1',
  revision: 2,
  version: 5,
  status: 'pending',
  action: 'create_hr_handoff',
  recipient_ref: 'user-nhan-luc',
  approver_ref: 'user-van-hanh',
  canonical_payload: {
    title: 'Xác minh danh sách tài xế không hoạt động',
    summary: 'Chưa đủ dữ liệu để kết luận có bất thường; đề nghị nhân sự phối hợp xác minh.',
    requested_followup: 'Phê duyệt việc chuyển báo cáo cho nhân sự xử lý.',
    assignee_user_id: 'user-nhan-luc',
    observations: [{ statement: 'Số liệu không có dòng nào cho khu vực yêu cầu.', source_refs: [] }],
    hypotheses: [
      { statement: 'Có thể bất thường nhưng chưa xác minh.', basis: 'Thiếu baseline.', needs_verification: 'Bổ sung số liệu vận hành.', source_refs: [] },
    ],
    limitations: ['Nguồn là fixture mô phỏng, chưa qua retrieval thật.'],
  },
  content_digest: 'a'.repeat(64),
  expires_at: '2099-01-01T00:00:00Z',
  source_refs: [],
  effect_ref: 'effect-1',
};

function routes(url: string, init?: RequestInit): Response | undefined {
  if (url.includes(`/api/v1/approvals/${encodeURIComponent(PROPOSAL_ID)}/decisions`)) {
    return jsonResponse(
      {
        decision_id: 'dec-1',
        proposal_id: PROPOSAL_ID,
        proposal_revision: 2,
        choice: JSON.parse(String(init?.body)).choice,
        processing_status: 'accepted',
      },
      202
    );
  }
  if (url.includes('/handoff')) {
    return jsonResponse({
      handoff_id: 'handoff-1',
      proposal_id: PROPOSAL_ID,
      proposal_revision: 2,
      status: 'succeeded',
      version: 1,
      task_ref: 'task-009',
    });
  }
  if (url.includes('/api/v1/approvals/')) return jsonResponse(APPROVAL);
  return undefined;
}

describe('Màn duyệt', () => {
  it.each(['approved', 'rejected', 'superseded'])('không cho gửi lại phiếu %s', async (status) => {
    stubFetch(url => url.includes('/approvals/') ? jsonResponse({ ...APPROVAL, status }) : undefined);
    render(<ApprovalPanel proposalId={PROPOSAL_ID} devUser="user-van-hanh" onClose={() => {}} />);
    await screen.findByLabelText('Nội dung đề xuất');
    expect(screen.queryByRole('button', { name: 'Gửi quyết định' })).not.toBeInTheDocument();
  });

  it('không cho gửi phiếu hết hạn', async () => {
    stubFetch(url => url.includes('/approvals/') ? jsonResponse({ ...APPROVAL, expires_at: '2000-01-01T00:00:00Z' }) : undefined);
    render(<ApprovalPanel proposalId={PROPOSAL_ID} devUser="user-van-hanh" onClose={() => {}} />);
    await screen.findByLabelText('Nội dung đề xuất');
    expect(screen.queryByRole('button', { name: 'Gửi quyết định' })).not.toBeInTheDocument();
  });

  it('hiển thị tóm tắt dễ hiểu: agent đề xuất gì, chuyển cho ai, cần làm gì tiếp', async () => {
    stubFetch(routes);
    render(<ApprovalPanel proposalId={PROPOSAL_ID} devUser="user-van-hanh" onClose={() => {}} />);

    await screen.findByLabelText('Nội dung đề xuất');
    expect(screen.getByText('Xác minh danh sách tài xế không hoạt động')).toBeVisible();
    expect(screen.getByText('Trưởng phòng nhân lực (demo)')).toBeVisible();
    expect(screen.getByText(APPROVAL.canonical_payload.summary)).toBeVisible();
    expect(screen.getByText(APPROVAL.canonical_payload.requested_followup)).toBeVisible();
    expect(screen.getByText('Chờ duyệt')).toBeVisible();

    // Chi tiết kỹ thuật (revision/digest/run) thu gọn mặc định, chỉ hiện khi mở.
    expect(screen.queryByText('a'.repeat(64))).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Chi tiết kỹ thuật' }));
    expect(screen.getByText('r2 · v5')).toBeVisible();
    expect(screen.getByText('a'.repeat(64))).toBeVisible();
  });

  it('gửi quyết định duyệt đúng endpoint, body và header rồi đọc trạng thái handoff', async () => {
    const stub = stubFetch(routes);
    render(<ApprovalPanel proposalId={PROPOSAL_ID} devUser="user-van-hanh" onClose={() => {}} />);
    await screen.findByLabelText('Nội dung đề xuất');

    fireEvent.click(screen.getByRole('button', { name: 'Gửi quyết định' }));

    await vi.waitFor(() => {
      expect(stub.callsTo('/decisions')).toHaveLength(1);
    });
    const call = stub.callsTo('/decisions')[0];
    expect(call.method).toBe('POST');
    expect(call.url).toContain(`/api/v1/approvals/${encodeURIComponent(PROPOSAL_ID)}/decisions`);
    expect(call.body).toEqual({
      proposal_revision: 2,
      expected_version: 5,
      choice: 'approve',
      comment: null,
    });
    expect(call.headers['Idempotency-Key']).toBeTruthy();
    expect(call.headers['X-Dev-User']).toBe('user-van-hanh');

    expect(await screen.findByText('Đã chuyển việc')).toBeVisible();
    const handoffCall = stub.callsTo('/handoff')[0];
    expect(handoffCall.url).toContain('revision=2');
  });

  it('bắt buộc có comment khi chọn yêu cầu sửa', async () => {
    const stub = stubFetch(routes);
    render(<ApprovalPanel proposalId={PROPOSAL_ID} devUser="user-van-hanh" onClose={() => {}} />);
    await screen.findByLabelText('Nội dung đề xuất');

    fireEvent.click(screen.getByRole('radio', { name: /Yêu cầu sửa/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Gửi quyết định' }));

    expect(await screen.findByText('Yêu cầu sửa bắt buộc có nội dung góp ý.')).toBeVisible();
    expect(stub.callsTo('/decisions')).toHaveLength(0);

    fireEvent.change(screen.getByLabelText(/Góp ý/), { target: { value: 'Thiếu nguồn dẫn chứng' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi quyết định' }));

    await vi.waitFor(() => {
      expect(stub.callsTo('/decisions')).toHaveLength(1);
    });
    expect(stub.callsTo('/decisions')[0].body).toEqual({
      proposal_revision: 2,
      expected_version: 5,
      choice: 'revise',
      comment: 'Thiếu nguồn dẫn chứng',
    });
  });

  it('báo xung đột phiên bản khi API trả 409', async () => {
    stubFetch((url, init) => {
      if (url.includes('/decisions')) {
        return errorResponse(409, 'conflict', 'expected_version không khớp.');
      }
      return routes(url, init);
    });
    render(<ApprovalPanel proposalId={PROPOSAL_ID} devUser="user-van-hanh" onClose={() => {}} />);
    await screen.findByLabelText('Nội dung đề xuất');

    fireEvent.click(screen.getByRole('button', { name: 'Gửi quyết định' }));

    expect(
      await screen.findByText('Dữ liệu đã đổi phiên bản ở máy chủ. Hãy tải lại rồi thao tác trên bản mới.')
    ).toBeVisible();
    expect(screen.getByRole('button', { name: 'Tải lại phiếu duyệt bản mới' })).toBeVisible();
  });

  it('báo không đủ quyền khi đọc phiếu duyệt trả 403', async () => {
    stubFetch((url) => {
      if (url.includes('/api/v1/approvals/')) {
        return errorResponse(403, 'forbidden', 'Không đủ quyền (approval_read_denied).');
      }
      return undefined;
    });
    render(<ApprovalPanel proposalId={PROPOSAL_ID} devUser="user-nhan-luc" onClose={() => {}} />);

    expect(await screen.findByText('Không đủ quyền với danh tính đang chọn.')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Gửi quyết định' })).toBeNull();
  });
});
