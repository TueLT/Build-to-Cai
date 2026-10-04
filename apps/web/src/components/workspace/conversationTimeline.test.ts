import { describe, expect, it } from 'vitest';
import type { AgentThreadSummary, Message, RequestView, RunView } from '../../api/client';
import { buildConversationTimeline, isPlanMessage, railGroups, type TimelineEntry } from './conversationTimeline';

/** Spec 054 §3c: dòng thời gian theo thứ tự xảy ra. Dữ liệu tổng hợp. */
const USER = 'user-sample-manager';
const AGENT = 'sample-orchestrator';
const at = (minute: number) => `2026-10-03T08:${String(minute).padStart(2, '0')}:00Z`;

function message(id: string, sequence: number, extra: Partial<Message> = {}): Message {
  return { message_id: id, conversation_id: 'c', sequence, author_ref: AGENT, request_id: null, run_id: 'run-1',
    text: id, source_refs: [], created_at: at(sequence), kind: 'message', ...extra } as Message;
}

const ROOT = { run_id: 'run-1', status: 'running', agent_ref: AGENT, child_refs: ['run-2'], has_plan: false } as unknown as RunView;
const CHILD = { run_id: 'run-2', status: 'running', agent_ref: 'stock-analyst', child_refs: [] } as unknown as RunView;
const REQUEST = { request_id: 'req-1', requester_id: USER, run_id: 'run-1', enqueue_sequence: 1, status: 'active' } as RequestView;

const activities = (entries: TimelineEntry[]) =>
  entries.flatMap((entry) => (entry.kind === 'activity' ? [entry] : []));

describe('buildConversationTimeline', () => {
  it('gom tin theo request (kể cả câu trả lời không có request_id, qua cây run); câu tiến độ của agent gốc gộp vào dòng tóm tắt của lượt', () => {
    const history = [
      message('u1', 1, { author_ref: USER, request_id: 'req-1', run_id: null }),
      message('msg:run-1:progress:1', 2, { kind: 'progress' }),
      message('msg:run-2:wait:w:1', 3, { author_ref: 'stock-analyst', run_id: 'run-2', kind: 'question', request_id: 'req-1' }),
      message('reply', 4, { author_ref: USER, run_id: 'run-2' }),
      message('msg:run-1:progress:5', 5, { kind: 'progress' }),
      message('msg:run-1:final', 6, { kind: 'result' }),
    ];
    const { entries, pending } = buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT, 'run-2': CHILD });
    expect(pending).toEqual([]);
    // Mỗi lượt (đoạn) một dòng tóm tắt đứng sau mục mới nhất của tiến trình; câu tiến độ không đứng riêng.
    expect(entries.map((entry) => entry.kind === 'message' ? entry.message.message_id : entry.kind)).toEqual([
      'u1', 'activity', 'msg:run-2:wait:w:1', 'reply', 'activity', 'msg:run-1:final', 'notices']);
    const [first, second] = activities(entries);
    expect(first.notes.map((note) => note.message_id)).toEqual(['msg:run-1:progress:1']);
    expect(first.window).toEqual({ from: null, until: at(4) });
    expect(first.current).toBe(false);
    expect(second.notes.map((note) => note.message_id)).toEqual(['msg:run-1:progress:5']);
    expect(second.span).toEqual({ from: at(4), to: at(6) });
  });

  it('đoạn không có câu tiến độ, không có trao đổi: không vẽ dòng rỗng, khoảng của nó gộp vào dòng sau', () => {
    const history = [
      message('u1', 1, { author_ref: USER, request_id: 'req-1', run_id: null }),
      message('msg:run-2:wait:w:1', 2, { author_ref: 'stock-analyst', run_id: 'run-2', kind: 'question', request_id: 'req-1' }),
      message('reply', 3, { author_ref: USER, run_id: 'run-2' }),
    ];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT, 'run-2': CHILD });
    expect(entries.map((entry) => entry.kind === 'message' ? entry.message.message_id : entry.kind)).toEqual([
      'u1', 'msg:run-2:wait:w:1', 'reply', 'activity', 'notices']);
    expect(activities(entries)[0].window).toEqual({ from: null, until: null });
  });

  it('tin kế hoạch: bản mới nhất là thẻ kế hoạch, bản cũ chỉ còn một dòng', () => {
    const planned = { ...ROOT, child_refs: [], has_plan: true } as RunView;
    const plan1 = message('msg:run-1:proposal:run-1:plan:1', 2, { kind: 'approval' });
    const plan2 = message('msg:run-1:proposal:run-1:plan:2', 3, { kind: 'approval' });
    expect(isPlanMessage(plan1)).toBe(true);
    expect(isPlanMessage(message('msg:run-1:proposal:run-1:proposal:1', 2, { kind: 'approval' }))).toBe(false);
    const { entries } = buildConversationTimeline(
      [message('u1', 1, { author_ref: USER, request_id: 'req-1', run_id: null }), plan1, plan2], [REQUEST],
      { 'run-1': planned });
    expect(entries.map((entry) => entry.kind === 'message' ? `${entry.kind}:${entry.compactPlan ?? false}` : entry.kind))
      .toEqual(['message:false', 'activity', 'message:true', 'plan', 'notices']);
  });
});

describe('buildConversationTimeline — phòng (Spec 055 §3)', () => {
  const thread = (id: string, extra: Partial<AgentThreadSummary> = {}) => ({
    thread_id: id, conversation_id: 'c', parent_thread_id: null, depth: 0, root_run_id: 'run-1', request_id: 'req-1',
    parent_run_id: 'run-1', child_run_id: `run-${id}`, from_agent_ref: AGENT, to_agent_ref: 'stock-analyst',
    objective_preview: id, status: 'working', wait_reason: null, message_count: 0, created_at: at(2), updated_at: at(2),
    with_state: 'working', with_ref: null, result_preview: null, requester_ref: USER, ...extra,
  } as AgentThreadSummary);
  const user = message('u1', 1, { author_ref: USER, request_id: 'req-1', run_id: null });
  const delegation = (id: string, sequence: number) => message(`msg:run-1:delegation:${id}`, sequence, {
    kind: 'delegation', thread_id: id, request_id: 'req-1', addressed_to: ['agent:stock-analyst'] });
  const childNote = (id: string, sequence: number, kind = 'progress') => message(`msg:run-${id}:${kind}:${sequence}`,
    sequence, { kind, thread_id: id, run_id: `run-${id}`, request_id: 'req-1', author_ref: 'stock-analyst',
      addressed_to: [`agent:${AGENT}`] } as Partial<Message>);
  const label = (entry: TimelineEntry) => entry.kind === 'message' ? entry.message.message_id
    : entry.kind === 'task' ? `task:${entry.thread.thread_id}`
      : entry.kind === 'dialogue' ? `dialogue:${entry.message.message_id}` : entry.kind;

  it('tin giao việc thành dòng việc; U-04: câu tiến độ/kết quả của con không thành dòng riêng; hỏi cha vẫn là dòng; việc lồng chỉ ở khung việc', () => {
    const nested = thread('n1', { parent_thread_id: 'a', depth: 1, parent_run_id: 'run-a' });
    const history = [user, message('msg:run-1:progress:2', 2, { kind: 'progress', request_id: 'req-1' }),
      delegation('a', 3), delegation('b', 4), childNote('a', 5), childNote('a', 6), childNote('b', 7),
      childNote('a', 8, 'ask_parent'), childNote('b', 9, 'result'),
      message('msg:run-a:delegation:n1', 10, { kind: 'delegation', thread_id: 'n1', run_id: 'run-a', request_id: 'req-1' }),
      childNote('n1', 11)];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT },
      [thread('a'), thread('b'), nested]);
    expect(entries.map(label)).toEqual(['u1', 'task:a', 'task:b', 'dialogue:msg:run-a:ask_parent:8', 'activity',
      'notices']);
    expect(activities(entries)[0].notes.map((note) => note.message_id)).toEqual(['msg:run-1:progress:2']);
  });

  it('hội thoại cũ (không có tin giao việc): dòng việc chèn theo lúc tạo assignment', () => {
    const history = [user, message('msg:run-1:progress:2', 2, { kind: 'progress', request_id: 'req-1' }),
      message('msg:run-1:final', 5, { kind: 'result', request_id: 'req-1' })];
    const { entries } = buildConversationTimeline(history, [REQUEST], { 'run-1': ROOT },
      [thread('old', { created_at: at(3) })]);
    expect(entries.map(label)).toEqual(['u1', 'task:old', 'activity', 'msg:run-1:final', 'notices']);
  });

  it('lọc theo người: chỉ request và tin của requester được chọn', () => {
    const other = { ...REQUEST, request_id: 'req-2', requester_id: 'user-khac', run_id: null, enqueue_sequence: 2 } as RequestView;
    const history = [user, message('u2', 2, { author_ref: 'user-khac', request_id: 'req-2', run_id: null })];
    const mine = buildConversationTimeline(history, [REQUEST, other], { 'run-1': ROOT }, [], USER);
    expect(mine.entries.map(label)).toEqual(['u1', 'activity', 'notices']);
    const theirs = buildConversationTimeline(history, [REQUEST, other], { 'run-1': ROOT }, [], 'user-khac');
    expect(theirs.entries.map(label)).toEqual(['u2', 'notices']);
  });

  it('viền màu requester: mục liền nhau của một yêu cầu thành một nhóm; yêu cầu của hai người xen nhau → nhóm xen nhau', () => {
    const other = { ...REQUEST, request_id: 'req-2', requester_id: 'user-khac', run_id: null, enqueue_sequence: 2 } as RequestView;
    const third = { ...REQUEST, request_id: 'req-3', run_id: null, enqueue_sequence: 3 } as RequestView;
    const history = [user, message('u2', 2, { author_ref: 'user-khac', request_id: 'req-2', run_id: null }),
      message('u3', 3, { author_ref: USER, request_id: 'req-3', run_id: null }), message('lone', 4, { run_id: null })];
    const { entries } = buildConversationTimeline(history, [REQUEST, other, third], { 'run-1': ROOT });
    const groups = railGroups(entries, (entry) => entry.request?.requester_id);
    expect(groups.map((group) => [group.requester, group.entries.map(label)])).toEqual([
      [USER, ['u1', 'activity', 'notices']],
      ['user-khac', ['u2', 'notices']],
      [USER, ['u3', 'notices']],
      [undefined, ['lone']],
    ]);
  });
});
