import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DebateView, RunView } from '../../api/client';
import { changeLanguage } from '../../i18n';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { WithDirectory, directoryValue, member } from '../../test/fixtures';
import { DebatePanel } from './DebatePanel';

/** Dữ liệu tổng hợp theo Template test `_sample_debate` (Spec 019); không phải dữ liệu thật. */
const OWNER = 'user-debate-owner';
const A = 'option-a-advocate';
const B = 'option-b-advocate';

const RUN: RunView = {
  run_id: 'run-debate', status: 'waiting_human', wait_reason: 'input', wait_id: 'run-debate:debate-judgment:1',
  wait_revision: 1, proposal_id: null, agent_ref: 'debate-moderator', child_refs: [], output_refs: [], version: 7,
  has_debate: true,
};

function debate(overrides: Partial<DebateView> = {}): DebateView {
  return {
    run_id: RUN.run_id, moderator_ref: 'debate-moderator', question: 'Nên chọn phương án A hay B?',
    participants: [A, B], max_rounds: 3, stop: 'consensus_or_max_rounds', judge: 'requester',
    status: 'awaiting_judgment', end_reason: 'consensus', rounds_completed: 2,
    rounds: [1, 2].map((round) => ({
      round,
      arguments: [
        { participant_id: A, status: 'succeeded' as const, argument: `A lập luận vòng ${round}`,
          citations: [{ source_id: 'option-a-brief', label: 'Phương án A §1' }], withheld: false },
        { participant_id: B, status: 'succeeded' as const, argument: `B lập luận vòng ${round}`,
          citations: [{ source_id: 'option-b-brief', label: 'Phương án B §2' }], withheld: false },
      ],
      assessment: { round, consensus: round === 2, agreed_points: [], open_points: round === 1 ? ['Chi phí'] : [] },
    })),
    summary: {
      agreed_points: ['Cả hai khả thi'], disputed_points: [{ point: 'Chi phí', positions: [
        { participant_id: A, position: 'A rẻ hơn', source_refs: ['option-a-brief'] }] }],
      recommendation: 'Cân nhắc khối lượng', conclusion: null, limitations: [], platform_generated: false,
    },
    summary_withheld: false, judgments: [],
    pending_judgment: { wait_id: RUN.wait_id!, wait_revision: 1, more_round_allowed: true, can_judge: true },
    ...overrides,
  };
}

const directory = directoryValue({ members: new Map([
  [A, member({ member_id: A, kind: 'agent', display_name: 'Bên A (mẫu)' })],
  [B, member({ member_id: B, kind: 'agent', display_name: 'Bên B (mẫu)' })],
]) });

function renderPanel(view: DebateView, onJudge = vi.fn(), busy = false) {
  const stub = stubFetch((url) => (url.includes(`/runs/${RUN.run_id}/debate`) ? jsonResponse(view) : undefined));
  render(<WithDirectory value={directory}><DebatePanel run={RUN} devUser={OWNER} busy={busy} onJudge={onJudge} /></WithDirectory>);
  return { stub, onJudge };
}

describe('DebatePanel', () => {
  afterEach(async () => { await changeLanguage('vi'); });

  it('hiện tổng hợp mặc định; mở rộng mới thấy lập luận theo vòng kèm citation', async () => {
    const { stub } = renderPanel(debate());
    const region = await screen.findByRole('region', { name: 'Tranh luận: Nên chọn phương án A hay B?' });
    expect(within(region).getByText('Tổng hợp của moderator')).toBeInTheDocument();
    expect(region).toHaveTextContent('Cả hai khả thi');
    expect(region).toHaveTextContent('Khuyến nghị: Cân nhắc khối lượng');
    expect(within(region).getByTestId('debate-status')).toHaveTextContent('Chờ bạn phân xử');
    expect(region).not.toHaveTextContent('A lập luận vòng 1');
    expect(stub.callsTo('/debate')[0].headers['X-Dev-User']).toBe(OWNER);

    const toggle = within(region).getByRole('button', { name: 'Xem tranh luận (2 vòng)' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(within(region).getByRole('button', { name: 'Ẩn tranh luận' })).toHaveAttribute('aria-expanded', 'true');
    const round1A = within(region).getByRole('listitem', { name: 'Bên A (mẫu) — Vòng 1' });
    expect(round1A).toHaveTextContent('A lập luận vòng 1');
    expect(round1A).toHaveTextContent('Phương án A §1 (option-a-brief)');
    expect(region).toHaveTextContent('Moderator đánh giá: còn bất đồng · Còn bất đồng: Chi phí');
    expect(region).toHaveTextContent('Moderator đánh giá: đã đồng thuận');
  });

  it('lựa chọn phân xử: chọn một bên, thêm vòng, kết luận khác đều gửi judgment đúng wait', async () => {
    const { onJudge } = renderPanel(debate());
    const group = await screen.findByRole('group', { name: 'Phân xử tranh luận' });
    fireEvent.click(within(group).getByRole('button', { name: 'Chọn lập luận của Bên B (mẫu)' }));
    expect(onJudge).toHaveBeenLastCalledWith(
      expect.objectContaining({ run_id: RUN.run_id, wait_id: RUN.wait_id, wait_revision: 1 }),
      'Tôi chọn lập luận của Bên B (mẫu).', { choice: 'side', participant_id: B });

    fireEvent.click(within(group).getByRole('button', { name: 'Thêm một vòng' }));
    expect(onJudge).toHaveBeenLastCalledWith(expect.anything(), 'Tôi yêu cầu thêm một vòng tranh luận.',
      { choice: 'more_round' });

    const submit = within(group).getByRole('button', { name: 'Gửi kết luận' });
    expect(submit).toBeDisabled();
    fireEvent.change(within(group).getByLabelText('Kết luận khác'), { target: { value: 'Làm thử A trước' } });
    fireEvent.click(submit);
    expect(onJudge).toHaveBeenLastCalledWith(expect.anything(), 'Làm thử A trước', { choice: 'conclusion' });
    expect(onJudge).toHaveBeenCalledTimes(3);
  });

  it('đã chạm số vòng tối đa: không cho thêm vòng', async () => {
    renderPanel(debate({ rounds_completed: 3, end_reason: 'max_rounds',
      pending_judgment: { wait_id: RUN.wait_id!, wait_revision: 1, more_round_allowed: false, can_judge: true } }));
    const group = await screen.findByRole('group', { name: 'Phân xử tranh luận' });
    expect(within(group).getByRole('button', { name: 'Thêm một vòng' })).toBeDisabled();
    expect(group).toHaveTextContent('Đã chạy đủ 3 vòng nên không thêm vòng được.');
  });

  it('không phải requester hoặc đã phân xử: không hiện lựa chọn; hiện phân xử đã ghi', async () => {
    renderPanel(debate({ status: 'concluded', pending_judgment: null,
      judgments: [{ choice: 'side', participant_id: A, text: 'Chọn A', actor_id: OWNER, after_round: 2 }] }));
    const region = await screen.findByRole('region', { name: /Tranh luận:/ });
    expect(screen.queryByRole('group', { name: 'Phân xử tranh luận' })).toBeNull();
    expect(region).toHaveTextContent('Chọn lập luận của Bên A (mẫu)');
    expect(within(region).getByTestId('debate-status')).toHaveTextContent('Đã kết thúc');
  });

  it('hết budget: tổng hợp do platform lập kèm giới hạn, không có phân xử', async () => {
    renderPanel(debate({ status: 'concluded', end_reason: 'tree_budget', pending_judgment: null, summary: {
      agreed_points: [], disputed_points: [], recommendation: '', conclusion: null, platform_generated: true,
      limitations: ['Tranh luận dừng sau 2 vòng vì cây run đã dùng hết budget lượt model.'] } }));
    const region = await screen.findByRole('region', { name: /Tranh luận:/ });
    expect(region).toHaveTextContent('Tổng hợp do platform lập từ phần đã có');
    expect(region).toHaveTextContent('Dừng sớm: hết budget lượt model của cây run');
    expect(region).toHaveTextContent('Giới hạn: Tranh luận dừng sau 2 vòng');
  });

  it('i18n tiếng Anh', async () => {
    await changeLanguage('en');
    renderPanel(debate());
    const region = await screen.findByRole('region', { name: 'Debate: Nên chọn phương án A hay B?' });
    expect(within(region).getByRole('button', { name: 'Show debate (2 rounds)' })).toBeInTheDocument();
    expect(within(region).getByRole('group', { name: 'Judge the debate' })).toBeInTheDocument();
    expect(within(region).getByRole('button', { name: 'One more round' })).toBeEnabled();
  });

  it('lỗi tải tranh luận hiện thông báo', async () => {
    stubFetch(() => errorResponse(403, 'forbidden', 'Không đủ quyền'));
    render(<WithDirectory value={directory}><DebatePanel run={RUN} devUser={OWNER} onJudge={vi.fn()} /></WithDirectory>);
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Không tải được tranh luận.'));
  });
});
