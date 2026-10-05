import { describe, expect, it } from 'vitest';
import type { Message, RequestView, RunView } from '../../api/client';
import { followUpReplyWait, followUpState, indexFollowUps, threadReplyWait } from './followUps';

/** Nhắn tiếp trong luồng: gom lượt tiếp nối theo assignment gốc. Dữ liệu tổng hợp. */
const USER = 'user-sample-manager';
const AGENT = 'stock-analyst';
const at = (minute: number) => `2026-10-04T08:${String(minute).padStart(2, '0')}:00Z`;

const message = (id: string, sequence: number, extra: Partial<Message> = {}) => ({
  message_id: id, conversation_id: 'c', sequence, author_ref: AGENT, request_id: null, run_id: null, text: id,
  source_refs: [], created_at: at(sequence), ...extra }) as Message;
const run = (id: string, extra: Partial<RunView> = {}) => ({ run_id: id, status: 'running', agent_ref: AGENT, child_refs: [],
  wait_reason: null, wait_id: null, wait_revision: null, ...extra }) as unknown as RunView;
const request = (id: string, extra: Partial<RequestView> = {}) => ({ request_id: id, requester_id: USER, run_id: `run-${id}`,
  enqueue_sequence: 1, status: 'active', follow_up_assignment_id: 'asg-1', ...extra }) as RequestView;

describe('indexFollowUps / followUpState', () => {
  it('gom mọi tin của lượt tiếp nối (theo field, request_id hoặc run của cây) vào assignment gốc; tin thường không bị gom', () => {
    const runs = { 'run-f1': run('run-f1', { child_refs: ['run-c'] }), 'run-c': run('run-c') };
    const history = [
      message('plain', 1, { author_ref: USER, request_id: 'req-0' }),
      message('u', 2, { author_ref: USER, request_id: 'f1', follow_up_assignment_id: 'asg-1' }),
      message('p', 3, { kind: 'progress', run_id: 'run-f1' }),
      message('reply', 4, { author_ref: USER, run_id: 'run-c' }),
    ];
    const index = indexFollowUps([request('f1')], history, runs);
    expect([...index.messageIds]).toEqual(['u', 'p', 'reply']);
    expect(index.byThread.get('asg-1')!.map((item) => item.messages.map((m) => m.message_id))).toEqual([['u', 'p', 'reply']]);
    expect([...index.runIds].sort()).toEqual(['run-c', 'run-f1']);
    expect(followUpState(index.byThread.get('asg-1')![0], runs).kind).toBe('working');
  });

  it('trạng thái: chờ người (ai được hỏi), xong (giờ tin cuối), dừng; câu hỏi cho viewer → trả lời trong khung luồng', () => {
    const waiting = { 'run-f1': run('run-f1', { status: 'waiting_human', wait_reason: 'input', wait_addressee: null }) };
    const followUp = indexFollowUps([request('f1')], [message('q', 2, { kind: 'question', run_id: 'run-f1' })], waiting)
      .byThread.get('asg-1')![0];
    expect(followUpState(followUp, waiting)).toMatchObject({ kind: 'waiting', person: USER });
    expect(followUpReplyWait(followUp, waiting, USER)?.run_id).toBe('run-f1');
    expect(followUpReplyWait(followUp, waiting, 'user-khac')).toBeUndefined();
    const done = { 'run-f1': run('run-f1', { status: 'succeeded' }) };
    expect(followUpState(followUp, done)).toEqual({ kind: 'done', at: at(2) });
    expect(followUpState({ ...followUp, request: request('f1', { status: 'cancelled' }) }, done))
      .toEqual({ kind: 'failed', stopped: true });
  });
});

describe('threadReplyWait', () => {
  const asking = run('run-c', { status: 'waiting_human', wait_reason: 'input', wait_id: 'w1', wait_addressee: null });

  it('run con của luồng đang hỏi viewer (requester hoặc người được hỏi) → trả lời; người khác thì không', () => {
    expect(threadReplyWait(asking, USER, USER)?.run_id).toBe('run-c');
    expect(threadReplyWait(asking, USER, 'user-khac')).toBeUndefined();
    const asked = { ...asking, wait_addressee: 'user-khac' } as RunView;
    expect(threadReplyWait(asked, USER, 'user-khac')?.run_id).toBe('run-c');
  });

  it('chỉ input/access đang chờ: chạy tiếp, chờ duyệt, phân xử tranh luận không thành câu trả lời', () => {
    expect(threadReplyWait(undefined, USER, USER)).toBeUndefined();
    expect(threadReplyWait({ ...asking, status: 'running' } as RunView, USER, USER)).toBeUndefined();
    expect(threadReplyWait({ ...asking, wait_reason: 'approval' } as RunView, USER, USER)).toBeUndefined();
    expect(threadReplyWait({ ...asking, wait_id: 'r:debate-judgment:1' } as RunView, USER, USER)).toBeUndefined();
    // Quyền "access" chỉ requester trả lời được, người được hỏi trực tiếp thì không.
    const access = { ...asking, wait_reason: 'access', wait_addressee: 'user-khac' } as RunView;
    expect(threadReplyWait(access, USER, 'user-khac')).toBeUndefined();
  });
});
