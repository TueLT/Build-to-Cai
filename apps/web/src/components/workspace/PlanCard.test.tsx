import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Message, PlanView, RunView } from '../../api/client';
import { changeLanguage } from '../../i18n';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { WithDirectory, directoryValue, member } from '../../test/fixtures';
import { PlanCard } from './PlanCard';
import { RunSidePanel } from './RunStepsPanel';
import { HandoffCard } from './AgentThreads';

/** Dữ liệu tổng hợp cho kế hoạch của run (Spec 042); không phải dữ liệu thật. */
const OWNER = 'user-plan-owner';
const LEAD = 'agent-lead';
const A = 'agent-a';
const B = 'agent-b';

const RUN: RunView = {
  run_id: 'run-plan', status: 'waiting_human', wait_reason: 'approval', wait_id: 'run-plan:plan', wait_revision: 1,
  proposal_id: 'run-plan:plan', agent_ref: LEAD, child_refs: [], output_refs: [], version: 3, has_plan: true,
};

const STEPS = [
  { step_id: 's1', number: 1, title: 'Đọc số liệu', agent_ref: A, expected_output: 'Bảng số liệu', status: 'pending' as const },
  { step_id: 's2', number: 2, title: 'Đối chiếu quy định', agent_ref: B, expected_output: '', status: 'pending' as const },
  { step_id: 's3', number: 3, title: 'Tổng hợp', agent_ref: null, expected_output: '', status: 'pending' as const },
];

function pendingPlan(overrides: Partial<PlanView> = {}): PlanView {
  return {
    run_id: RUN.run_id, agent_ref: LEAD, plan_id: 'run-plan:plan', status: 'proposed', approved: null,
    pending: { revision: 1, title: 'Rà soát mẫu', scope: 'Kho mẫu', steps: STEPS, assumptions: ['Dữ liệu tổng hợp'],
               open_questions: ['Có so tuần trước?'], edited: false, approval: null, diff: null },
    pending_decision: { proposal_id: 'run-plan:plan', revision: 1, version: 4, expires_at: '2030-01-01T00:00:00Z',
                        approver_ref: OWNER, can_decide: true, allowed_agents: [LEAD, A, B] },
    decisions: [], updated_at: '2030-01-01T00:00:00Z', ...overrides,
  };
}

function approvedPlan(statuses: ('pending' | 'in_progress' | 'done' | 'partial' | 'failed')[]): PlanView {
  return {
    ...pendingPlan(), status: 'approved', pending: null, pending_decision: null,
    approved: { revision: 1, title: 'Rà soát mẫu', scope: 'Kho mẫu', assumptions: [], open_questions: [], edited: true,
                approval: 'human', diff: null,
                steps: STEPS.map((step, index) => ({ ...step, status: statuses[index], attempts: index === 0 ? 2 : 1 })) },
    decisions: [{ revision: 1, choice: 'approve', actor_ref: OWNER, comment: null, edited: true,
                  decided_at: '2030-01-01T00:00:00Z' }],
  };
}

const directory = directoryValue({ members: new Map([
  [LEAD, member({ member_id: LEAD, kind: 'agent', display_name: 'Agent điều phối (mẫu)' })],
  [A, member({ member_id: A, kind: 'agent', display_name: 'Agent A (mẫu)' })],
  [B, member({ member_id: B, kind: 'agent', display_name: 'Agent B (mẫu)' })],
  [OWNER, member({ member_id: OWNER, kind: 'user', display_name: 'Người duyệt (mẫu)' })],
]) });

function renderCard(view: PlanView, onDecided = vi.fn()) {
  const stub = stubFetch((url, init) => {
    if (url.includes('/runs/run-plan/plan')) return jsonResponse(view);
    if (url.includes('/approvals/') && init?.method === 'POST') {
      return jsonResponse({ decision_id: 'dec-1', proposal_id: 'run-plan:plan', proposal_revision: 1, choice: 'approve',
                            processing_status: 'accepted' }, 202);
    }
    return undefined;
  });
  render(<WithDirectory value={directory}>
    <PlanCard run={RUN} runs={{ [RUN.run_id]: RUN }} devUser={OWNER} onDecided={onDecided} />
  </WithDirectory>);
  return { stub, onDecided };
}

describe('PlanCard', () => {
  afterEach(async () => { await changeLanguage('vi'); });

  it('hiện kế hoạch chờ duyệt: các bước có agent, giả định, câu hỏi mở và ba thao tác', async () => {
    renderCard(pendingPlan());
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    expect(within(card).getByTestId('plan-status')).toHaveTextContent('Chờ duyệt');
    const steps = within(card).getAllByTestId('plan-step');
    expect(steps.map((item) => item.textContent)).toEqual([
      expect.stringContaining('Đọc số liệuAgent A (mẫu)'),
      expect.stringContaining('Đối chiếu quy địnhAgent B (mẫu)'),
      expect.stringContaining('Agent điều phối (mẫu) tự làm'),
    ]);
    expect(card).toHaveTextContent('Kết quả mong đợi: Bảng số liệu');
    expect(card).toHaveTextContent('Dữ liệu tổng hợp');
    expect(card).toHaveTextContent('Có so tuần trước?');
    expect(within(card).queryAllByTestId('plan-step-status')).toHaveLength(0);  // chưa duyệt: chưa có trạng thái
    for (const name of ['Duyệt kế hoạch', 'Sửa kế hoạch', 'Từ chối kèm lý do']) {
      expect(within(card).getByRole('button', { name })).toBeEnabled();
    }
  });

  it('bỏ mã trích dẫn thô trong phạm vi, bước, giả định và câu hỏi mở (AB-24)', async () => {
    const plan = pendingPlan();
    renderCard({ ...plan, pending: { ...plan.pending!,
      scope: 'Kho mẫu [51c3c6cba2364ac6b28efde5864f464c:0]',
      steps: [{ ...STEPS[0], title: 'Đọc số liệu [mau-ke-hoach/1o4mAbCdEf#Mục 4]' }, ...STEPS.slice(1)],
      assumptions: ['Dữ liệu tổng hợp [sandbox:call_1]'], open_questions: ['Có so tuần trước? [file:rf_123456]'] } });
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    expect(card).toHaveTextContent('Phạm vi: Kho mẫu');
    expect(card).toHaveTextContent('Đọc số liệu');
    expect(card).toHaveTextContent('Có so tuần trước?');
    expect(card.textContent).not.toMatch(/51c3c6|mau-ke-hoach|sandbox:|file:rf_/);
  });

  it('duyệt gửi đúng revision/version do API trả và báo theo dõi run', async () => {
    const { stub, onDecided } = renderCard(pendingPlan());
    fireEvent.click(await screen.findByRole('button', { name: 'Duyệt kế hoạch' }));
    await waitFor(() => expect(onDecided).toHaveBeenCalledWith('run-plan', 1));
    const [call] = stub.callsTo('/approvals/run-plan%3Aplan/decisions');
    expect(call.method).toBe('POST');
    expect(call.body).toEqual({ proposal_revision: 1, expected_version: 4, choice: 'approve', comment: null, plan: null });
    expect(call.headers['X-Dev-User']).toBe(OWNER);
  });

  it('sửa rồi duyệt: bản sửa (bỏ bước, đổi agent, sửa giả định) là bản gửi kèm decision', async () => {
    const { stub } = renderCard(pendingPlan());
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa kế hoạch' }));
    const editor = screen.getByTestId('plan-editor');
    fireEvent.change(within(editor).getByLabelText('Tiêu đề'), { target: { value: 'Rà soát (đã sửa)' } });
    fireEvent.click(within(editor).getByRole('button', { name: 'Bỏ bước 2' }));
    fireEvent.change(within(editor).getByLabelText('Agent làm bước 1'), { target: { value: B } });
    fireEvent.change(within(editor).getByLabelText('Giả định (mỗi dòng một ý)'), { target: { value: 'Một\n\nHai' } });
    fireEvent.click(within(editor).getByRole('button', { name: 'Lưu và duyệt' }));
    await waitFor(() => expect(stub.callsTo('/decisions')).toHaveLength(1));
    const body = stub.callsTo('/decisions')[0].body as { choice: string; plan: { title: string; steps: unknown[]; assumptions: string[] } };
    expect(body.choice).toBe('approve');
    expect(body.plan.title).toBe('Rà soát (đã sửa)');
    expect(body.plan.steps).toEqual([
      { step_id: 's1', title: 'Đọc số liệu', agent_ref: B, expected_output: 'Bảng số liệu' },
      { step_id: 's3', title: 'Tổng hợp', agent_ref: null, expected_output: '' },
    ]);
    expect(body.plan.assumptions).toEqual(['Một', 'Hai']);
  });

  it('từ chối cần lý do; gửi thành yêu cầu lập lại (revise) kèm lý do', async () => {
    const { stub } = renderCard(pendingPlan());
    fireEvent.click(await screen.findByRole('button', { name: 'Từ chối kèm lý do' }));
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu lập lại' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Cần ghi lý do');
    expect(stub.callsTo('/decisions')).toHaveLength(0);
    fireEvent.change(screen.getByLabelText('Lý do / cần sửa gì'), { target: { value: 'Thêm bước kiểm chứng' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu lập lại' }));
    await waitFor(() => expect(stub.callsTo('/decisions')).toHaveLength(1));
    expect(stub.callsTo('/decisions')[0].body).toMatchObject({ choice: 'revise', comment: 'Thêm bước kiểm chứng' });
  });

  it('người không phải người duyệt chỉ xem; sau quyết định thẻ chỉ xem và ghi ai duyệt', async () => {
    const view = pendingPlan({ pending_decision: { ...pendingPlan().pending_decision!, can_decide: false } });
    renderCard(view);
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    expect(within(card).queryByRole('button', { name: 'Duyệt kế hoạch' })).toBeNull();
    expect(card).toHaveTextContent('Chờ Người duyệt (mẫu) duyệt');
  });

  it('kế hoạch đã duyệt: trạng thái từng bước, số lần giao, người duyệt (đã sửa), không còn thao tác', async () => {
    renderCard(approvedPlan(['done', 'in_progress', 'pending']));
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    expect(within(card).getAllByTestId('plan-step-status').map((item) => item.textContent)).toEqual([
      'Xong', 'Đang làm', 'Chưa làm']);
    expect(card).toHaveTextContent('giao 2 lần');
    expect(within(card).getByTestId('plan-decided-by')).toHaveTextContent('Duyệt bởi Người duyệt (mẫu) (đã sửa)');
    expect(within(card).queryByRole('button')).toBeNull();
  });
});

describe('RunSidePanel với kế hoạch', () => {
  const ROOT: RunView = { ...RUN, status: 'waiting_children', wait_reason: null, wait_id: null, wait_revision: null,
                          proposal_id: null };

  it('Tiến độ là các bước của kế hoạch đã duyệt (nhãn + trạng thái), kể cả một phần và lỗi', async () => {
    stubFetch((url) => (url.includes('/runs/run-plan/plan') ? jsonResponse(approvedPlan(['done', 'partial', 'failed'])) : undefined));
    render(<WithDirectory value={directory}>
      <RunSidePanel rootRun={ROOT} runs={{ [ROOT.run_id]: ROOT }} messageByRunId={new Map<string, Message>()} viewer={OWNER} />
    </WithDirectory>);
    const steps = await screen.findAllByTestId('plan-progress-step');
    expect(steps.map((item) => item.textContent)).toEqual([
      expect.stringMatching(/Đọc số liệu.*Agent A \(mẫu\).*Xong/),
      expect.stringMatching(/Đối chiếu quy định.*Agent B \(mẫu\).*Một phần/),
      expect.stringMatching(/Tổng hợp.*tự làm.*Lỗi/),
    ]);
    expect(screen.getByRole('button', { name: /Tiến độ/ })).toHaveTextContent('3/3 bước');
    expect(screen.queryByRole('list', { name: 'Các bước xử lý yêu cầu' })).toBeNull();
  });

  it('không có kế hoạch: giữ các giai đoạn như cũ, không gọi API kế hoạch', () => {
    const stub = stubFetch(() => undefined);
    const plain = { ...ROOT, has_plan: false };
    render(<WithDirectory value={directory}>
      <RunSidePanel rootRun={plain} runs={{ [plain.run_id]: plain }} messageByRunId={new Map<string, Message>()} viewer={OWNER} />
    </WithDirectory>);
    expect(screen.getByRole('list', { name: 'Các bước xử lý yêu cầu' })).toBeInTheDocument();
    expect(stub.callsTo('/plan')).toHaveLength(0);
  });
});

describe('Thẻ giao việc theo kế hoạch', () => {
  const THREAD = {
    thread_id: 'asg-1', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: RUN.run_id,
    request_id: 'req-1', parent_run_id: RUN.run_id, child_run_id: 'run-child', from_agent_ref: LEAD, to_agent_ref: A,
    objective_preview: 'Đọc số liệu kho mẫu', status: 'working', wait_reason: null, message_count: 1,
    created_at: '2030-01-01T00:00:00Z', updated_at: '2030-01-01T00:00:00Z', with_state: 'working', with_ref: A,
    result_preview: null,
  } as const;

  it('ghi bước của kế hoạch mà việc giao thực hiện; không theo kế hoạch thì không có nhãn bước', () => {
    const { rerender } = render(<WithDirectory value={directory}>
      <HandoffCard thread={{ ...THREAD, plan_step: { step_id: 's1', number: 1, title: 'Đọc số liệu' } }} viewer={OWNER}
        onOpenThread={vi.fn()} />
    </WithDirectory>);
    expect(screen.getByTestId('handoff-plan-step')).toHaveTextContent('Bước 1: Đọc số liệu');
    rerender(<WithDirectory value={directory}><HandoffCard thread={THREAD} viewer={OWNER} onOpenThread={vi.fn()} /></WithDirectory>);
    expect(screen.queryByTestId('handoff-plan-step')).toBeNull();
  });
});
