/**
 * Việc tiếp nối trong luồng (nhắn tiếp cho agent của một việc đã xong): backend tạo một request gốc MỚI giao cùng agent và
 * gắn `follow_up_assignment_id` = assignment gốc trên request và mọi tin của nó (tin của người, câu tiến độ, câu hỏi, kết
 * quả; `thread_id` của các tin này vẫn rỗng). Luồng chính không vẽ các tin này thành tin lẻ: chúng nằm trong khung luồng
 * của assignment gốc (sau kết quả gốc, có vạch "tiếp nối") và thẻ việc ở luồng chính chỉ nói "N trao đổi tiếp" + trạng thái
 * sống của lượt tiếp nối mới nhất. Thuần, không phụ thuộc React.
 */
import type { Message, RequestView, RunView } from '../../api/client';
import { descendantRuns } from './runTree';

export interface FollowUp {
  requestId: string;
  /** Request tiếp nối (chưa đọc được request thì rỗng — vẫn gom tin theo `follow_up_assignment_id`). */
  request?: RequestView;
  /** Tin của lượt tiếp nối theo thứ tự. */
  messages: Message[];
}

export interface FollowUpIndex {
  /** assignment gốc (`thread_id`) → các lượt tiếp nối, cũ → mới. */
  byThread: Map<string, FollowUp[]>;
  requestIds: Set<string>;
  /** Run gốc và mọi run con của các lượt tiếp nối. */
  runIds: Set<string>;
  /** Tin thuộc lượt tiếp nối (không vẽ ở luồng chính). */
  messageIds: Set<string>;
}

export function indexFollowUps(requests: RequestView[], history: Message[], runs: Record<string, RunView>): FollowUpIndex {
  const byThread = new Map<string, FollowUp[]>();
  const byRequest = new Map<string, FollowUp>();
  const requestIds = new Set<string>();
  const runIds = new Set<string>();
  const runRequest = new Map<string, string>();
  const add = (threadId: string, requestId: string, request?: RequestView): FollowUp => {
    let item = byRequest.get(requestId);
    if (!item) {
      item = { requestId, request, messages: [] };
      byRequest.set(requestId, item);
      byThread.set(threadId, [...(byThread.get(threadId) ?? []), item]);
    }
    if (request) item.request = request;
    return item;
  };
  for (const request of [...requests].sort((a, b) => a.enqueue_sequence - b.enqueue_sequence)) {
    if (!request.follow_up_assignment_id) continue;
    requestIds.add(request.request_id);
    add(request.follow_up_assignment_id, request.request_id, request);
    const root = request.run_id ? runs[request.run_id] : undefined;
    if (request.run_id) { runIds.add(request.run_id); runRequest.set(request.run_id, request.request_id); }
    if (root) {
      for (const { run } of descendantRuns(root, runs)) { runIds.add(run.run_id); runRequest.set(run.run_id, request.request_id); }
    }
  }
  const messageIds = new Set<string>();
  for (const message of [...history].sort((a, b) => a.sequence - b.sequence)) {
    const requestId = message.request_id && requestIds.has(message.request_id) ? message.request_id
      : message.run_id ? runRequest.get(message.run_id) : undefined;
    const threadId = message.follow_up_assignment_id
      ?? (requestId ? byRequest.get(requestId)?.request?.follow_up_assignment_id : undefined);
    if (!threadId) continue;
    const key = requestId ?? message.request_id ?? `message:${message.message_id}`;
    add(threadId, key).messages.push(message);
    messageIds.add(message.message_id);
  }
  return { byThread, requestIds, runIds, messageIds };
}

/** Trạng thái của một lượt tiếp nối cho thẻ việc / khung luồng. */
export type FollowUpState =
  | { kind: 'queued' }
  | { kind: 'working'; run: RunView }
  | { kind: 'waiting'; run: RunView; reason: string; person: string | null }
  | { kind: 'done'; at: string | null }
  | { kind: 'failed'; stopped: boolean };

export function followUpState(followUp: FollowUp, runs: Record<string, RunView>): FollowUpState {
  const request = followUp.request;
  const root = request?.run_id ? runs[request.run_id] : undefined;
  const last = followUp.messages[followUp.messages.length - 1];
  if (request?.status === 'cancelled') return { kind: 'failed', stopped: true };
  if (request?.status === 'failed') return { kind: 'failed', stopped: false };
  if (!root) return request?.status === 'finished' ? { kind: 'done', at: last?.created_at ?? null } : { kind: 'queued' };
  if (root.status === 'succeeded') return { kind: 'done', at: last?.created_at ?? null };
  if (root.status === 'failed' || root.status === 'cancelled') return { kind: 'failed', stopped: root.status === 'cancelled' };
  const tree = [root, ...descendantRuns(root, runs).map((item) => item.run)];
  const waiting = tree.find((run) => run.status === 'waiting_human' && run.wait_reason !== 'provider_backoff');
  if (waiting && !tree.some((run) => run.status === 'running' || run.status === 'queued')) {
    return { kind: 'waiting', run: waiting, reason: waiting.wait_reason ?? '',
      person: waiting.wait_addressee ?? request?.requester_id ?? null };
  }
  return { kind: 'working', run: root };
}

/** Lượt tiếp nối đang chờ viewer trả lời (câu hỏi `input`/`access`) — khung soạn của khung luồng thành câu trả lời. */
export function followUpReplyWait(followUp: FollowUp | undefined, runs: Record<string, RunView>, viewer: string): RunView | undefined {
  if (!followUp) return undefined;
  const state = followUpState(followUp, runs);
  if (state.kind !== 'waiting' || !['input', 'access'].includes(state.reason)) return undefined;
  const mine = followUp.request?.requester_id === viewer || (state.reason === 'input' && state.run.wait_addressee === viewer);
  return mine ? state.run : undefined;
}

/**
 * Run con của chính luồng đang chờ viewer trả lời (`input`/`access`, cùng quy tắc `replyableWait` ở ô soạn chính): người yêu
 * cầu của luồng, hoặc người được hỏi trực tiếp (`ask_member`). Chờ duyệt không thành câu trả lời; phân xử tranh luận có
 * giao diện riêng ở ô soạn chính.
 */
export function threadReplyWait(child: RunView | undefined, requesterRef: string | null | undefined, viewer: string): RunView | undefined {
  if (!child || child.status !== 'waiting_human') return undefined;
  if (!['input', 'access'].includes(child.wait_reason ?? '') || (child.wait_id ?? '').includes(':debate-judgment:')) return undefined;
  const mine = requesterRef === viewer || (child.wait_reason === 'input' && child.wait_addressee === viewer);
  return mine ? child : undefined;
}
