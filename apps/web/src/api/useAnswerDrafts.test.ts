import { describe, expect, it } from 'vitest';
import type { Message, RunView } from './client';
import { DRAFT_DONE_TTL_MS, applyAnswerDelta, visibleAnswerDrafts, type AnswerDrafts } from './useAnswerDrafts';
import { parseAnswerDelta, type AnswerDelta } from './useWorkspaceStream';

/** Dữ liệu tổng hợp cho test phần tạm của câu trả lời (Spec 021). */
const VIEWER = 'user-mau';
const delta = (overrides: Partial<AnswerDelta>): AnswerDelta => ({
  conversation_id: 'conv-1', run_id: 'run-1', stream_id: 's1', seq: 0, delta: '', done: false, final: null, ...overrides,
});
const run = (status: RunView['status'], version: number) => ({ run_id: 'run-1', status, version }) as RunView;
const message = (id: string, author = 'agent-mau') => ({ message_id: id, run_id: 'run-1', author_ref: author }) as Message;
const empty = { history: [] as Message[], runs: {} as Record<string, RunView> };

function feed(deltas: AnswerDelta[], snapshot = empty, now = 0): AnswerDrafts {
  return deltas.reduce<AnswerDrafts>((drafts, item) => applyAnswerDelta(drafts, item, snapshot, now), {});
}

describe('parseAnswerDelta', () => {
  it('nhận frame đúng contract, bỏ frame sai hình dạng', () => {
    const good = { conversation_id: 'c', run_id: 'r', stream_id: 's', seq: 0, delta: 'x', done: false };
    expect(parseAnswerDelta(good)).toEqual({ ...good, final: null });
    expect(parseAnswerDelta({ ...good, seq: -1 })).toBeNull();
    expect(parseAnswerDelta({ ...good, seq: 1.5 })).toBeNull();
    expect(parseAnswerDelta({ ...good, run_id: '' })).toBeNull();
    expect(parseAnswerDelta({ ...good, delta: 3 })).toBeNull();
    expect(parseAnswerDelta({ ...good, final: 'yes' })).toBeNull();
  });
});

describe('phần tạm của câu trả lời', () => {
  it('ghép theo seq; tin nhắn mới của run (không phải của viewer) thay phần tạm', () => {
    const snapshot = { history: [message('msg-cu')], runs: { 'run-1': run('running', 3) } };
    const drafts = feed([delta({ seq: 0, delta: 'Mot ' }), delta({ seq: 1, delta: 'hai' })], snapshot);
    expect(visibleAnswerDrafts(drafts, snapshot.history, snapshot.runs, VIEWER, 0).map(d => d.text)).toEqual(['Mot hai']);
    // Tin nhắn cũ của run (câu hỏi trước đó) và tin trả lời của chính viewer không thay phần tạm.
    const withReply = [message('msg-cu'), message('msg-reply', VIEWER)];
    expect(visibleAnswerDrafts(drafts, withReply, snapshot.runs, VIEWER, 0)).toHaveLength(1);
    expect(visibleAnswerDrafts(drafts, [...withReply, message('msg-final')], snapshot.runs, VIEWER, 0)).toEqual([]);
  });

  it('run đổi sang trạng thái dừng/chờ sau khi stream bắt đầu thì bỏ; snapshot cũ không làm mất phần tạm', () => {
    const snapshot = { history: [], runs: { 'run-1': run('waiting_human', 3) } };
    const drafts = feed([delta({ seq: 0, delta: 'x' })], snapshot);
    expect(visibleAnswerDrafts(drafts, [], { 'run-1': run('waiting_human', 3) }, VIEWER, 0)).toHaveLength(1);
    expect(visibleAnswerDrafts(drafts, [], { 'run-1': run('running', 4) }, VIEWER, 0)).toHaveLength(1);
    expect(visibleAnswerDrafts(drafts, [], { 'run-1': run('failed', 5) }, VIEWER, 0)).toEqual([]);

    const unknown = feed([delta({ seq: 0, delta: 'x' })]);
    expect(visibleAnswerDrafts(unknown, [], { 'run-1': run('waiting_human', 3) }, VIEWER, 0)).toHaveLength(1);
    expect(visibleAnswerDrafts(unknown, [], { 'run-1': run('succeeded', 3) }, VIEWER, 0)).toEqual([]);
  });

  it('done+final giữ tới khi có bản thật nhưng hết hạn sau TTL; done+final=false bỏ ngay', () => {
    const kept = feed([delta({ seq: 0, delta: 'x' }), delta({ seq: 1, done: true, final: true })], empty, 1000);
    expect(visibleAnswerDrafts(kept, [], {}, VIEWER, 1000 + DRAFT_DONE_TTL_MS)).toHaveLength(1);
    expect(visibleAnswerDrafts(kept, [], {}, VIEWER, 1001 + DRAFT_DONE_TTL_MS)).toEqual([]);
    expect(feed([delta({ seq: 0, delta: 'x' }), delta({ seq: 1, done: true, final: false })])).toEqual({});
  });

  it('F1 12/10: tin kết quả của run hoặc run đã kết thúc thay phần tạm kể cả khi tin đó có trong snapshot lúc dựng', () => {
    const final = { ...message('msg:run-1:final'), kind: 'result' } as Message;
    const late = { history: [final], runs: { 'run-1': run('succeeded', 4) } };
    const drafts = feed([delta({ seq: 0, delta: 'x' }), delta({ seq: 1, done: true, final: true })], late);
    expect(drafts['run-1'].baseMessageIds).toContain('msg:run-1:final');
    expect(visibleAnswerDrafts(drafts, late.history, late.runs, VIEWER, 0)).toEqual([]);
    expect(visibleAnswerDrafts(drafts, [], late.runs, VIEWER, 0)).toEqual([]);
    expect(visibleAnswerDrafts(drafts, late.history, {}, VIEWER, 0)).toEqual([]);
  });

  it('stream mới thay stream cũ; hụt seq hoặc vào giữa stream thì ẩn', () => {
    const replaced = feed([delta({ seq: 0, delta: 'cu' }), delta({ stream_id: 's2', seq: 0, delta: 'moi' })]);
    expect(replaced['run-1'].text).toBe('moi');
    expect(feed([delta({ seq: 0, delta: 'a' }), delta({ seq: 2, delta: 'c' })])['run-1'].broken).toBe(true);
    expect(feed([delta({ seq: 3, delta: 'giua' })])['run-1'].broken).toBe(true);
  });
});
