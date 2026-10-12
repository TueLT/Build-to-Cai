import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { RequestView, RunActivityItem, RunView } from '../../api/client';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { AgentThreadView } from './AgentThreadView';
import { groupTraces, TASK_MESSAGE_TOOL, type TimelineEntry } from './conversationTimeline';
import { TaskMessageLine } from './TurnTrace';

/** Spec 066 §4: chuỗi việc tiếp nối là một luồng; tin agent giao việc nhắn vào việc. Dữ liệu tổng hợp, không phải dữ liệu
 * thật. */
const ORCH = 'sample-orchestrator';
const CHILD = 'stock-analyst';
const AT = '2026-10-12T08:00:00Z';
const LATER = '2026-10-12T09:00:00Z';

function item(id: string, kind: string, author: string, text: string, extra: Record<string, unknown> = {}) {
  return { item_id: id, kind, author_ref: author, text, created_at: AT, message_id: null, source_refs: [],
    attachments: [], in_main_conversation: false, to_agent_ref: null, sub_thread_id: null, task_id: null,
    failure_code: null, ...extra };
}

function summary(id: string, extra: Record<string, unknown> = {}) {
  return { thread_id: id, conversation_id: 'conv-1', parent_thread_id: null, depth: 0, root_run_id: `run-${id}`,
    request_id: `req-${id}`, parent_run_id: `run-${id}`, child_run_id: `child-${id}`, from_agent_ref: ORCH,
    to_agent_ref: CHILD, objective_preview: `Viec ${id}`, status: 'done', wait_reason: null, message_count: 1,
    created_at: AT, updated_at: AT, with_state: 'done', with_ref: null, result_preview: null, requester_ref: MANAGER,
    reference_assignment_ids: [], thread_root_id: null, ...extra };
}

const ROOT = summary('asg-x');
const NEXT = summary('asg-y', { created_at: LATER, updated_at: LATER, status: 'working', with_state: 'working',
  reference_assignment_ids: ['asg-x'], thread_root_id: 'asg-x' });
const OTHER = summary('asg-z', { created_at: LATER, updated_at: LATER });

const VIEWS: Record<string, unknown> = {
  'asg-x': { ...ROOT, objective: 'Brief viec X kho a', items: [
    item('x-h', 'handoff', ORCH, 'Brief viec X kho a', { to_agent_ref: CHILD }),
    item('x-r', 'result', CHILD, 'Ket qua X') ] },
  'asg-y': { ...NEXT, objective: 'Brief viec Y tiep X', items: [
    item('y-h', 'handoff', ORCH, 'Brief viec Y tiep X', { to_agent_ref: CHILD }),
    item('y-g', 'guidance', ORCH, 'Chi xem kho a', { to_agent_ref: CHILD, created_at: LATER }) ] },
  'asg-z': { ...OTHER, objective: 'Brief viec Z', items: [] },
};

function renderPage(threadId: string) {
  stubFetch((url) => {
    const one = /\/conversations\/conv-1\/threads\/([^/?]+)/.exec(url);
    if (one) return jsonResponse(VIEWS[one[1]]);
    if (url.includes('/conversations/conv-1/threads')) return jsonResponse({ items: [ROOT, NEXT, OTHER], next_cursor: null });
    return undefined;
  });
  const onOpenThread = vi.fn();
  render(
    <WithDirectory>
      <AgentThreadView conversationId="conv-1" threadId={threadId} devUser={MANAGER} onOpenThread={onOpenThread}
        onOpenConversation={vi.fn()} />
    </WithDirectory>,
  );
  return onOpenThread;
}

describe('Chuỗi việc tiếp nối trong một luồng (Spec 066 §4)', () => {
  it('mở việc tiếp nối hiện cả chuỗi từ việc đầu: vạch "tiếp nối", đầu đoạn là brief + nhãn; việc khác không lẫn vào', async () => {
    renderPage('asg-y');
    const segment = await screen.findByTestId('chain-segment');
    const briefs = screen.getAllByTestId('task-brief');
    expect(briefs.map((node) => node.textContent)).toEqual(['Brief viec X kho a', 'Brief viec Y tiep X']);
    expect(screen.getAllByTestId('continuation-separator')).toHaveLength(1);
    expect(screen.getByTestId('continuation-separator')).toHaveTextContent('tiếp nối');
    // Nhãn "tiếp nối việc trước" chỉ ở đầu đoạn, không ở meta của luồng.
    expect(within(segment).getByTestId('continues-previous')).toHaveTextContent('tiếp nối việc trước');
    expect(screen.getAllByTestId('continues-previous')).toHaveLength(1);
    expect(screen.queryByText('Brief viec Z')).toBeNull();
    // Trạng thái theo đoạn mới nhất (đang làm), không theo việc đầu (đã xong).
    expect(screen.getByTestId('task-status')).not.toHaveTextContent(/^Xong/);
  });

  it('tin agent giao việc nhắn vào việc hiện như điều hướng "A01 → @A02"', async () => {
    renderPage('asg-x');
    const segment = await screen.findByTestId('chain-segment');
    const guidance = await within(segment).findByText('Chi xem kho a');
    const row = guidance.closest('[data-testid="thread-item"]') as HTMLElement;
    expect(row).toHaveAttribute('data-kind', 'guidance');
    expect(within(row).getByTestId('guidance-target')).toHaveTextContent('Phân tích mẫu');
    expect(row).toHaveTextContent('Điều phối mẫu');
    expect(row).toHaveTextContent('điều hướng');
  });

  it('việc không tiếp nối (liên kết cũ không có thread_root_id) vẫn là luồng riêng với nhãn ở meta như trước', async () => {
    const legacy = summary('asg-l', { reference_assignment_ids: ['asg-x'] });
    stubFetch((url) => {
      if (url.includes('/conversations/conv-1/threads/asg-l')) return jsonResponse({ ...legacy, objective: 'Viec cu',
        items: [item('l-h', 'handoff', ORCH, 'Viec cu', { to_agent_ref: CHILD })] });
      if (url.includes('/conversations/conv-1/threads')) return jsonResponse({ items: [ROOT, legacy], next_cursor: null });
      return undefined;
    });
    render(<WithDirectory><AgentThreadView conversationId="conv-1" threadId="asg-l" devUser={MANAGER}
      onOpenThread={vi.fn()} onOpenConversation={vi.fn()} /></WithDirectory>);
    expect(await screen.findByTestId('continues-previous')).toHaveTextContent('tiếp nối việc trước');
    expect(screen.queryByTestId('chain-segment')).toBeNull();
    expect(screen.getAllByTestId('task-brief')).toHaveLength(1);
  });
});

const traceItem = (id: string, extra: Partial<RunActivityItem> = {}): RunActivityItem => ({
  step_id: id, run_id: 'run-1', agent_ref: ORCH, kind: 'tool_call', status: 'ok', step_no: 2, tool_id: 'knowledge_search',
  activity_label: 'tra cứu tài liệu FIXTURE', reasoning_requested: false, started_at: AT, ...extra } as RunActivityItem);

describe('Dòng vết "Nhắn @A02" của agent gốc (Spec 066 §4)', () => {
  const message = traceItem('tm', { tool_id: TASK_MESSAGE_TOOL, activity_label: 'Nhắn @Phân tích mẫu: Chỉ xem kho-a',
    args_preview: '{"assignment_id":"asg-y"}' });

  it('một dòng chữ, bấm mở luồng của việc', () => {
    const onOpen = vi.fn();
    render(<TaskMessageLine item={message} onOpen={onOpen} />);
    const line = screen.getByTestId('trace-task-message');
    expect(line).toHaveTextContent(/^Nhắn @Phân tích mẫu: Chỉ xem kho-a›$/);
    fireEvent.click(line);
    expect(onOpen).toHaveBeenCalledWith('asg-y');
  });

  it('không gộp vào nhóm việc liền nhau: đứng riêng và ngắt nhóm', () => {
    const run = { run_id: 'run-1', status: 'running' } as RunView;
    const request = { request_id: 'req-1' } as RequestView;
    const trace = (value: RunActivityItem) => ({ kind: 'trace', key: `trace-${value.step_id}`, time: AT, run, request,
      item: value }) as TimelineEntry;
    const grouped = groupTraces([trace(traceItem('a')), trace(message), trace(traceItem('b')), trace(traceItem('c'))]);
    expect(grouped.map((entry) => entry.kind === 'traces' ? entry.items.map((step) => step.step_id).join('+')
      : entry.kind === 'trace' ? `trace:${entry.item.step_id}` : entry.kind)).toEqual(['a', 'trace:tm', 'b+c']);
  });
});
