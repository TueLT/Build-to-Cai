import { describe, expect, it } from 'vitest';
import type { Message, RequestView, RunView } from '../../api/client';
import { buildConversationTimeline, isPlanMessage } from './conversationTimeline';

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

describe('buildConversationTimeline', () => {
  it('gom tin theo request (kể cả câu trả lời không có request_id, qua cây run); khối đứng sau mục mới nhất của tiến trình', () => {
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
    expect(entries.map((entry) => entry.kind === 'message' ? entry.message.message_id : entry.kind)).toEqual([
      'u1', 'msg:run-1:progress:1', 'msg:run-2:wait:w:1', 'reply', 'msg:run-1:progress:5', 'activity',
      'msg:run-1:final', 'notices']);
    // Đoạn đầu không có trao đổi nào: không vẽ khối rỗng, khoảng của nó gộp vào khối sau.
    const activity = entries.find((entry) => entry.kind === 'activity');
    expect(activity && activity.kind === 'activity' && activity.window).toEqual({ from: null, until: null });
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
