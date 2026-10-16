import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AgentThreadSummary, Message, PlanStepView, PlanView, RunView } from '../../api/client';
import { changeLanguage } from '../../i18n';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { WithDirectory, directoryValue, member } from '../../test/fixtures';
import { PlanCard } from './PlanCard';
import { RunSidePanel } from './RunStepsPanel';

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

  it('hiện kế hoạch chờ duyệt: các bước có agent, câu hỏi mở và ba thao tác (không phạm vi, giả định)', async () => {
    renderCard(pendingPlan());
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    expect(within(card).getByTestId('plan-status')).toHaveTextContent('Chờ duyệt');
    const steps = within(card).getAllByTestId('plan-step');
    expect(steps.map((item) => item.textContent)).toEqual([
      expect.stringContaining('Đọc số liệu — Agent A (mẫu)'),
      expect.stringContaining('Đối chiếu quy định — Agent B (mẫu)'),
      expect.stringContaining('Agent điều phối (mẫu) tự làm'),
    ]);
    expect(card).toHaveTextContent('Kết quả mong đợi: Bảng số liệu');
    expect(card).not.toHaveTextContent('Dữ liệu tổng hợp');
    expect(card).not.toHaveTextContent('Phạm vi');
    expect(card).toHaveTextContent('Có so tuần trước?');
    // Spec 062 (AC 3): chưa duyệt thì không có thẻ bước.
    expect(within(card).queryByTestId('plan-step-cards')).toBeNull();
    for (const name of ['Duyệt kế hoạch', 'Sửa kế hoạch', 'Từ chối kèm lý do']) {
      expect(within(card).getByRole('button', { name })).toBeEnabled();
    }
  });

  it('bỏ mã trích dẫn thô trong bước và câu hỏi mở (AB-24)', async () => {
    const plan = pendingPlan();
    renderCard({ ...plan, pending: { ...plan.pending!,
      scope: 'Kho mẫu [51c3c6cba2364ac6b28efde5864f464c:0]',
      steps: [{ ...STEPS[0], title: 'Đọc số liệu [mau-ke-hoach/1o4mAbCdEf#Mục 4]' }, ...STEPS.slice(1)],
      assumptions: ['Dữ liệu tổng hợp [sandbox:call_1]'], open_questions: ['Có so tuần trước? [file:rf_123456]'] } });
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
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

  it('sửa rồi duyệt: bản sửa (bỏ bước, đổi agent) là bản gửi kèm decision; phạm vi, giả định giữ nguyên', async () => {
    const { stub } = renderCard(pendingPlan());
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa kế hoạch' }));
    const editor = screen.getByTestId('plan-editor');
    fireEvent.change(within(editor).getByLabelText('Tiêu đề'), { target: { value: 'Rà soát (đã sửa)' } });
    fireEvent.click(within(editor).getByRole('button', { name: 'Bỏ bước 2' }));
    fireEvent.click(within(editor).getByLabelText('Agent làm bước 1'));
    fireEvent.click(screen.getByRole('option', { name: 'Agent B (mẫu)' }));
    expect(within(editor).queryByLabelText('Giả định (mỗi dòng một ý)')).toBeNull();
    expect(within(editor).queryByLabelText('Phạm vi')).toBeNull();
    fireEvent.click(within(editor).getByRole('button', { name: 'Lưu và duyệt' }));
    await waitFor(() => expect(stub.callsTo('/decisions')).toHaveLength(1));
    const body = stub.callsTo('/decisions')[0].body as { choice: string; plan: { title: string; steps: unknown[]; assumptions: string[] } };
    expect(body.choice).toBe('approve');
    expect(body.plan.title).toBe('Rà soát (đã sửa)');
    expect(body.plan.steps).toEqual([
      { step_id: 's1', title: 'Đọc số liệu', agent_ref: B, expected_output: 'Bảng số liệu' },
      { step_id: 's3', title: 'Tổng hợp', agent_ref: null, expected_output: '' },
    ]);
    expect(body.plan.assumptions).toEqual(['Dữ liệu tổng hợp']);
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

  it('kế hoạch đã duyệt: chữ không mang trạng thái; thẻ bước chỉ số · tên · @agent (trạng thái ở data-status); ghi người duyệt (đã sửa)', async () => {
    renderCard(approvedPlan(['done', 'in_progress', 'pending']));
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    expect(within(card).queryAllByTestId('plan-step-status')).toHaveLength(0);
    const cards = within(card).getAllByTestId('step-card');
    expect(cards.map((item) => item.getAttribute('data-status'))).toEqual(['done', 'in_progress', 'pending']);
    expect(cards[0]).toHaveTextContent('Đọc số liệu');
    expect(cards[0]).toHaveTextContent('@Agent A (mẫu)');
    expect(cards[0]).not.toHaveTextContent('lần 2');
    // Bước agent gốc tự làm vẫn có thẻ nhưng không ghi ai làm (sửa đổi 12/10).
    expect(cards[2]).toHaveTextContent('Tổng hợp');
    expect(cards[2]).not.toHaveTextContent('tự làm');
    expect(within(cards[2]).queryByTestId('step-card-agent')).toBeNull();
    expect(within(card).getByTestId('plan-decided-by')).toHaveTextContent('Duyệt bởi Người duyệt (mẫu) (đã sửa)');
    expect(within(card).queryByRole('button')).toBeNull();
  });

  it('Spec 062: chế độ Tự động ghi "Đã duyệt thay bạn"; bản sửa đổi ghi "Đã sửa kế hoạch (bản n)" + khác biệt theo tên bước, bước bỏ gạch ngang', async () => {
    const base = approvedPlan(['done', 'in_progress', 'pending']);
    const approved = base.approved!;
    renderCard({ ...base, decisions: [], approved: { ...approved, revision: 2, approval: 'auto', edited: false,
      diff: { added: [], removed: ['s0'], reassigned: [], changed: [], reordered: false },
      removed_steps: [{ step_id: 's0', number: 1, title: 'Hỏi lại kho', agent_ref: A, expected_output: '', status: 'pending',
                        attempts: 0, thread_ids: [] }] } });
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    expect(within(card).getByTestId('plan-head')).toHaveTextContent('Đã sửa kế hoạch (bản 2):');
    expect(within(card).getByTestId('plan-diff')).toHaveTextContent('Bỏ bước: Hỏi lại kho');
    expect(within(card).getByTestId('plan-applied')).toHaveTextContent('Đã duyệt thay bạn');
    const removed = within(card).getAllByTestId('step-card').find((item) => item.getAttribute('data-status') === 'removed');
    expect(removed).toHaveTextContent('Hỏi lại kho');
    expect(within(removed!).getByTestId('step-card-title')).toHaveClass('line-through');
  });

  const follows = (first: Element, second: Element) =>
    !!(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);

  it('Spec 081: dòng "Duyệt bởi …" đứng dưới các thẻ bước, đọc sau các bước', async () => {
    renderCard(approvedPlan(['done', 'in_progress', 'pending']));
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    const cards = within(card).getAllByTestId('step-card');
    const decided = within(card).getByTestId('plan-decided-by');
    expect(follows(cards[cards.length - 1], decided)).toBe(true);
    expect(follows(within(card).getAllByTestId('plan-step').at(-1)!, cards[0])).toBe(true);
    expect(card.lastElementChild).toBe(decided);
  });

  it('Spec 081: chế độ Tự động — "Đã duyệt thay bạn" cũng đứng dưới các thẻ bước', async () => {
    const base = approvedPlan(['done', 'in_progress', 'pending']);
    renderCard({ ...base, decisions: [], approved: { ...base.approved!, approval: 'auto', edited: false } });
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    const applied = within(card).getByTestId('plan-applied');
    expect(applied).toHaveTextContent('Đã duyệt thay bạn');
    expect(follows(within(card).getAllByTestId('step-card').at(-1)!, applied)).toBe(true);
    expect(card.lastElementChild).toBe(applied);
  });

  it('bấm thẻ bước đã giao mở luồng của lần giao gần nhất; bước chưa giao không bấm được', async () => {
    const base = approvedPlan(['done', 'in_progress', 'pending']);
    const approved = base.approved!;
    const thread = (id: string, created: string) => ({
      thread_id: id, conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: RUN.run_id, request_id: 'req-1',
      parent_run_id: RUN.run_id, child_run_id: null, from_agent_ref: LEAD, to_agent_ref: A, objective_preview: 'brief',
      status: 'done', wait_reason: null, message_count: 1, created_at: created, updated_at: created, with_state: 'done',
      with_ref: null, result_preview: null }) as AgentThreadSummary;
    const threads = [thread('asg-old', '2030-01-01T00:00:00Z'), thread('asg-new', '2030-01-01T00:05:00Z')];
    stubFetch((url) => (url.includes('/runs/run-plan/plan') ? jsonResponse({ ...base, approved: { ...approved,
      steps: approved.steps.map((step, index) => (index === 0 ? { ...step, thread_ids: ['asg-old', 'asg-new'] } : step)) } })
      : undefined));
    const onOpenThread = vi.fn();
    render(<WithDirectory value={directory}>
      <PlanCard run={RUN} runs={{ [RUN.run_id]: RUN }} devUser={OWNER} threads={threads} onOpenThread={onOpenThread} />
    </WithDirectory>);
    const cards = await screen.findAllByTestId('step-card');
    expect(cards[0].tagName).toBe('BUTTON');
    expect(cards[2].tagName).toBe('DIV');
    fireEvent.click(cards[0]);
    expect(onOpenThread).toHaveBeenCalledWith(expect.objectContaining({ thread_id: 'asg-new' }));
  });
});

describe('PlanCard — bản sửa thêm vào, không ghi đè (Spec 062 D22–D23)', () => {
  const DONE_RUN: RunView = { ...RUN, status: 'succeeded', wait_reason: null, wait_id: null, wait_revision: null,
                              proposal_id: null };
  const step = (step_id: string, title: string, agent_ref: string | null, extra: Partial<PlanStepView> = {}): PlanStepView =>
    ({ step_id, number: 1, title, agent_ref, expected_output: '', status: 'pending', attempts: 0, thread_ids: [], ...extra });
  const v1 = { revision: 1, title: 'Rà soát mẫu', scope: 'Kho mẫu', assumptions: ['Dữ liệu tổng hợp'], open_questions: [],
    edited: false, approval: 'auto' as const, diff: null, removed_steps: [], created_at: '2030-01-01T00:01:00Z',
    steps: [step('s1', 'Kiểm tra xe', A, { status: 'done' }), step('s2', 'Kiểm tra trạm', B, { status: 'done' }),
      step('demand', 'Kiểm tra nhu cầu theo điểm', A, { status: 'done', thread_ids: ['asg-d'] }),
      step('s4', 'Tổng hợp', null, { status: 'done' })] };
  const v2 = { ...v1, revision: 2, created_at: '2030-01-01T00:05:00Z',
    diff: { added: ['demand_night', 'demand_morning'], removed: ['demand'], reassigned: [], changed: ['s1', 's2'],
            reordered: false },
    steps: [step('s1', 'Kiểm tra xe ca sáng', A, { status: 'done' }),
      step('s2', 'Kiểm tra trạm', B, { status: 'done', expected_output: 'Thêm cột giờ' }),
      step('demand_night', 'Đối chiếu nhu cầu ca đêm', A), step('demand_morning', 'Đối chiếu nhu cầu ca sáng', A,
        { status: 'done', thread_ids: ['asg-m'] }), step('s4', 'Tổng hợp', null, { status: 'done' })],
    removed_steps: [step('demand', 'Kiểm tra nhu cầu theo điểm', A, { status: 'done', thread_ids: ['asg-d'] })] };
  const view: PlanView = { ...approvedPlan(['done', 'done', 'done']), decisions: [], approved: v2, history: [v1] };
  const thread = (id: string) => ({
    thread_id: id, conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: RUN.run_id, request_id: 'req-1',
    parent_run_id: RUN.run_id, child_run_id: null, from_agent_ref: LEAD, to_agent_ref: A, objective_preview: 'brief',
    status: 'done', wait_reason: null, message_count: 2, created_at: '2030-01-01T00:02:00Z',
    updated_at: '2030-01-01T00:03:00Z', with_state: 'done', with_ref: null, result_preview: null }) as AgentThreadSummary;

  function renderBoth(onOpenThread = vi.fn()) {
    stubFetch((url) => (url.includes('/runs/run-plan/plan') ? jsonResponse(view) : undefined));
    render(<WithDirectory value={directory}>
      {[1, 2].map((revision) => (
        <PlanCard key={revision} run={DONE_RUN} runs={{ [RUN.run_id]: DONE_RUN }} devUser={OWNER} revision={revision}
          threads={[thread('asg-d'), thread('asg-m')]} onOpenThread={onOpenThread} />
      ))}
    </WithDirectory>);
    return onOpenThread;
  }
  const numberOf = (card: HTMLElement) => card.textContent?.match(/^\d+/)?.[0];

  it('bản 1 giữ nguyên chỗ: đủ chữ + 4 thẻ sống, nhãn "đã sửa ở bản 2", bước bị bỏ gạch ngang tại thẻ của bản 1 (vẫn mở được luồng)', async () => {
    const onOpenThread = renderBoth();
    const [first] = await screen.findAllByTestId('plan-card');
    expect(first).toHaveAttribute('data-revision', '1');
    expect(within(first).queryByTestId('plan-trace')).toBeNull();
    expect(first).not.toHaveTextContent('Lập kế hoạch 4 bước');
    expect(within(first).getByTestId('plan-revised-in')).toHaveTextContent('đã sửa ở bản 2');
    expect(within(first).getAllByTestId('plan-step')).toHaveLength(4);
    const cards = within(first).getAllByTestId('step-card');
    expect(cards.map((card) => card.getAttribute('data-status'))).toEqual(['done', 'done', 'removed', 'done']);
    expect(cards.map(numberOf)).toEqual(['1', '2', '3', '4']);
    // Tên ở bản 1 (không ghi đè bằng tên ở bản 2); bước bị bỏ: gạch ngang + "Đã bỏ ở bản 2" (không chữ trạng thái).
    expect(cards[0]).toHaveTextContent('Kiểm tra xe');
    expect(cards[0]).not.toHaveTextContent('ca sáng');
    expect(within(cards[2]).getByTestId('step-card-title')).toHaveClass('line-through');
    expect(cards[2]).toHaveTextContent('Đã bỏ ở bản 2');
    expect(cards[2]).not.toHaveTextContent(/xong/);
    fireEvent.click(cards[2]);
    expect(onOpenThread).toHaveBeenCalledWith(expect.objectContaining({ thread_id: 'asg-d' }));
  });

  it('bản 2 chỉ có phần đổi: thẻ mới số 5–6, bỏ / đổi tên (chỉ khi tên đổi) một dòng; bước không chạy sau khi xong là "Không thực hiện"', async () => {
    renderBoth();
    const second = (await screen.findAllByTestId('plan-card'))[1];
    expect(second).toHaveAttribute('data-revision', '2');
    expect(within(second).getByTestId('plan-head')).toHaveTextContent('Đã sửa kế hoạch (bản 2)');
    expect(within(second).queryByTestId('plan-revised-in')).toBeNull();
    expect(within(second).getByTestId('plan-head')).toHaveTextContent('Đã sửa kế hoạch (bản 2):');
    const diff = within(second).getByTestId('plan-diff');
    expect(diff).toHaveTextContent('Bỏ bước: Kiểm tra nhu cầu theo điểm');
    expect(diff).toHaveTextContent('Đổi tên: “Kiểm tra xe” → “Kiểm tra xe ca sáng”');
    // D23: chỉ đổi kết quả mong đợi thì không liệt kê.
    expect(diff).not.toHaveTextContent('Kiểm tra trạm');
    expect(within(second).getAllByTestId('plan-step').map((item) => item.textContent)).toEqual([
      expect.stringMatching(/^5\.Đối chiếu nhu cầu ca đêm/), expect.stringMatching(/^6\.Đối chiếu nhu cầu ca sáng/)]);
    // Giả định không đổi: không lặp ở bản 2.
    expect(second).not.toHaveTextContent('Dữ liệu tổng hợp');
    const cards = within(second).getAllByTestId('step-card');
    expect(cards.map(numberOf)).toEqual(['5', '6']);
    // Sửa đổi 12/10: thẻ chỉ có số · tên · @agent — không trạng thái ("Không thực hiện"/"Chờ" chỉ còn ở data-status).
    expect(within(cards[0]).queryByTestId('step-card-status')).toBeNull();
    expect(cards[0]).not.toHaveTextContent('Không thực hiện');
    // Không bước nào có hai thẻ.
    const titles = screen.getAllByTestId('step-card-title').map((item) => item.textContent);
    expect(new Set(titles).size).toBe(titles.length);
  });

  it('kế hoạch chưa có lịch sử bản: một mục như cũ; thẻ không có chữ trạng thái', async () => {
    renderCard({ ...approvedPlan(['done', 'in_progress', 'pending']) });
    const card = await screen.findByRole('region', { name: 'Kế hoạch: Rà soát mẫu' });
    expect(card).not.toHaveTextContent('Lập kế hoạch 3 bước');
    const cards = within(card).getAllByTestId('step-card');
    expect(cards.map((item) => item.getAttribute('data-status'))).toEqual(['done', 'in_progress', 'pending']);
    expect(cards[2]).not.toHaveTextContent('Chờ');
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

  it('bấm bước có luồng mở luồng đầu tiên của bước; bước chưa có luồng không bấm được', async () => {
    const plan = approvedPlan(['done', 'in_progress', 'pending']);
    plan.approved!.steps[0] = { ...plan.approved!.steps[0], thread_ids: ['asg-1', 'asg-9'] };
    plan.approved!.steps[1] = { ...plan.approved!.steps[1], thread_ids: [] };
    stubFetch((url) => (url.includes('/runs/run-plan/plan') ? jsonResponse(plan) : undefined));
    const onOpenThread = vi.fn();
    render(<WithDirectory value={directory}>
      <RunSidePanel rootRun={ROOT} runs={{ [ROOT.run_id]: ROOT }} messageByRunId={new Map<string, Message>()} viewer={OWNER}
        onOpenThread={onOpenThread} />
    </WithDirectory>);
    const steps = await screen.findAllByTestId('plan-progress-step');
    const open = within(steps[0]).getByRole('button', { name: 'Mở luồng của bước 1: Đọc số liệu' });
    expect(within(steps[1]).queryByRole('button')).toBeNull();
    expect(within(steps[2]).queryByRole('button')).toBeNull();
    fireEvent.click(open);
    expect(onOpenThread).toHaveBeenCalledWith('asg-1');
  });

  const CHILD_THREAD = {
    thread_id: 'asg-1', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: ROOT.run_id,
    request_id: 'req-1', parent_run_id: ROOT.run_id, child_run_id: 'run-child', from_agent_ref: LEAD, to_agent_ref: A,
    objective_preview: 'Đọc số liệu kho mẫu', status: 'done', wait_reason: null, message_count: 2,
    created_at: '2030-01-01T00:00:00Z', updated_at: '2030-01-01T00:00:00Z', with_state: 'done', with_ref: null,
    result_preview: 'Kho mẫu đủ số liệu',
  } as const;

  it('có kế hoạch đã duyệt: "Đầu ra" không còn dòng kết quả con (đã có trong luồng của bước)', async () => {
    stubFetch((url) => (url.includes('/runs/run-plan/plan') ? jsonResponse(approvedPlan(['done', 'pending', 'pending'])) : undefined));
    render(<WithDirectory value={directory}>
      <RunSidePanel rootRun={ROOT} runs={{ [ROOT.run_id]: ROOT }} messageByRunId={new Map<string, Message>()} viewer={OWNER}
        threads={[CHILD_THREAD]} onOpenThread={vi.fn()} />
    </WithDirectory>);
    await screen.findAllByTestId('plan-progress-step');
    expect(screen.queryByRole('list', { name: 'Kết quả của agent con' })).toBeNull();
    expect(screen.queryByText('Kho mẫu đủ số liệu')).toBeNull();
  });

  it('không có kế hoạch: "Đầu ra" vẫn có dòng kết quả con làm lối mở luồng', () => {
    stubFetch(() => undefined);
    const plain = { ...ROOT, has_plan: false };
    const onOpenThread = vi.fn();
    render(<WithDirectory value={directory}>
      <RunSidePanel rootRun={plain} runs={{ [plain.run_id]: plain }} messageByRunId={new Map<string, Message>()} viewer={OWNER}
        threads={[CHILD_THREAD]} onOpenThread={onOpenThread} />
    </WithDirectory>);
    const rows = screen.getByRole('list', { name: 'Kết quả của agent con' });
    fireEvent.click(within(rows).getByRole('button'));
    expect(onOpenThread).toHaveBeenCalledWith('asg-1');
  });
});
