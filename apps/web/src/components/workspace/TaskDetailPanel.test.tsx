import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TaskDetailPanel } from './TaskDetailPanel';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';

const detail = {
  task: { task_id: 'task-hr', objective: 'Old list title', status: 'open', assignee_ref: 'user-hr' },
  canonical_payload: { title: 'Đề nghị đã duyệt', summary: 'Nội dung đã duyệt', assignee_user_id: 'user-hr', requested_followup: 'Xác minh nguyên nhân', observations: [{ statement: 'Quan sát fixture', source_refs: ['fixture-source'] }], hypotheses: [{ statement: 'Giả thuyết fixture', basis: 'Cơ sở cần kiểm chứng', needs_verification: 'Cần phỏng vấn', source_refs: ['fixture-source'] }], limitations: ['Chưa kết luận'], source_refs: ['fixture-source'] },
  source_refs: [], proposal_id: 'proposal-1', proposal_revision: 2,
};

describe('Chi tiết task HR', () => {
  it('hiện đúng nội dung đã duyệt với quan sát, giả thuyết và giới hạn', async () => {
    const stub = stubFetch(() => jsonResponse(detail));
    render(<TaskDetailPanel taskId="task-hr" devUser="user-hr" onClose={() => {}} />);
    await screen.findByText('Nội dung đã duyệt');
    for (const text of ['Đề nghị đã duyệt', 'Quan sát fixture', 'Giả thuyết fixture', 'Chưa kết luận', 'Xác minh nguyên nhân']) expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.queryByText('Old list title')).not.toBeInTheDocument();
    expect(stub.calls[0].url).toBe('/api/v1/tasks/task-hr/detail');
    expect(stub.calls[0].headers['X-Dev-User']).toBe('user-hr');
  });
  it('thu hồi quyền xóa nội dung đã tải thay vì fallback sang title cũ', async () => {
    let revoked = false;
    stubFetch(() => revoked ? errorResponse(403, 'denied', 'Không đủ quyền nguồn') : jsonResponse(detail));
    render(<TaskDetailPanel taskId="task-hr" devUser="user-hr" onClose={() => {}} />);
    await screen.findByText('Nội dung đã duyệt');
    revoked = true; fireEvent.click(screen.getByRole('button', { name: 'Tải lại nội dung' }));
    await screen.findByRole('alert');
    expect(screen.queryByText('Nội dung đã duyệt')).not.toBeInTheDocument();
    expect(screen.queryByText('Đề nghị đã duyệt')).not.toBeInTheDocument();
  });
});
