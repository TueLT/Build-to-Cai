import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { RunView } from '../../api/client';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { TaskPanel } from './TaskPanel';

/** Khung soạn của khung luồng. Dữ liệu tổng hợp; không phải dữ liệu thật. */
const ORCH = 'sample-orchestrator';
const CHILD = 'stock-analyst';
const AT = '2026-10-05T00:00:00Z';

const THREAD = {
  thread_id: 'asg-1', conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: 'run-1',
  request_id: 'req-1', parent_run_id: 'run-1', child_run_id: 'run-child', from_agent_ref: ORCH, to_agent_ref: CHILD,
  objective_preview: 'Doc so lieu kho a', status: 'waiting_human', wait_reason: 'input', message_count: 1, created_at: AT,
  updated_at: AT, objective: 'Doc so lieu kho a', with_state: 'waiting', with_ref: MANAGER, result_preview: null,
  requester_ref: MANAGER, items: [],
};
const asking = { run_id: 'run-child', status: 'waiting_human', wait_reason: 'input', wait_id: 'w1', wait_revision: 1,
  wait_addressee: null, proposal_id: null, agent_ref: CHILD, child_refs: [], output_refs: [], version: 2, has_debate: false,
  has_sandbox: false } as unknown as RunView;

function renderPanel(viewer: string, run: RunView = asking) {
  stubFetch((url) => (url.includes('/conversations/conv-1/threads/asg-1') ? jsonResponse(THREAD) : undefined));
  const onReplyFollowUp = vi.fn();
  const onSteer = vi.fn();
  render(
    <WithDirectory>
      <TaskPanel conversationId="conv-1" threadId="asg-1" devUser={viewer} runs={{ 'run-child': run }}
        steerFor={() => ({ run, onSteer, onStop: vi.fn() })} onReplyFollowUp={onReplyFollowUp} onClose={vi.fn()}
        onOpenThread={vi.fn()} />
    </WithDirectory>
  );
  return { onReplyFollowUp, onSteer };
}

describe('TaskPanel — khung soạn khi agent con đang hỏi', () => {
  it('viewer là người được hỏi → khung soạn thành "Trả lời", gửi đúng run đang chờ; không thành chỉ dẫn', async () => {
    const { onReplyFollowUp, onSteer } = renderPanel(MANAGER);
    const composer = await screen.findByTestId('thread-composer');
    expect(composer).toHaveAttribute('data-mode', 'reply');
    const box = screen.getByRole('textbox');
    fireEvent.change(box, { target: { value: 'Kho a' } });
    fireEvent.submit(composer);
    expect(onReplyFollowUp).toHaveBeenCalledWith(asking, 'Kho a');
    expect(onSteer).not.toHaveBeenCalled();
  });

  it('viewer không phải người được hỏi → khung luồng vẫn là Điều hướng', async () => {
    const { onReplyFollowUp } = renderPanel('user-khac');
    const composer = await screen.findByTestId('thread-composer');
    expect(composer).toHaveAttribute('data-mode', 'steer');
    expect(onReplyFollowUp).not.toHaveBeenCalled();
  });

  it('hết chờ (agent con chạy tiếp) → quay về Điều hướng', async () => {
    renderPanel(MANAGER, { ...asking, status: 'running', wait_reason: null, wait_id: null } as RunView);
    expect(await screen.findByTestId('thread-composer')).toHaveAttribute('data-mode', 'steer');
  });
});
