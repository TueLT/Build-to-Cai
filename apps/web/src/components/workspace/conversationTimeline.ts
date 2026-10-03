/**
 * Dòng thời gian của hội thoại (Spec 054 §3c): mọi mục của một request — tin người dùng, câu tiến độ, thẻ kế hoạch,
 * khối hoạt động, tin chờ duyệt/câu hỏi, câu trả lời cuối — nằm theo thứ tự thời gian, từ trên xuống; không ghim gì ở
 * đầu hội thoại hay đầu request.
 *
 * Trước Spec 054, `ConversationView` vẽ theo request: thẻ kế hoạch và khối hoạt động luôn đặt ngay dưới tin giao việc
 * (vẽ cùng tin nhắn của người dùng), nên mọi thứ xảy ra sau (kế hoạch, giao việc) bị "ghim" lên đầu request.
 *
 * Quy tắc:
 * - Request theo thứ tự xuất hiện (sequence nhỏ nhất của các tin thuộc request); tin của request gom liền nhau, nên
 *   request thứ hai luôn nằm hoàn toàn dưới request thứ nhất (tin xếp hàng gửi giữa chừng vẫn đứng sau).
 * - Tin thuộc request theo `request_id`, hoặc theo `run_id` thuộc cây run của request (câu trả lời của người, chỉ dẫn
 *   khi tiếp tục không mang `request_id`).
 * - Mỗi tin của requester sau tin giao việc (chỉ dẫn khi tiếp tục sau tạm dừng — Spec 045, câu trả lời cho câu hỏi) mở
 *   một đoạn mới: khối hoạt động của đoạn trước kết thúc tại đó, khối mới bắt đầu bên dưới.
 * - Trong một đoạn, khối hoạt động đứng ngay dưới mục mới nhất của tiến trình (tin người dùng hoặc câu tiến độ), trước
 *   các tin agent đang đứng cuối đoạn (thẻ kế hoạch chờ duyệt, tin chờ duyệt, câu hỏi, câu trả lời cuối): khi run còn
 *   chạy, khối đi xuống theo câu tiến độ; khi xong, khối thu gọn tại chỗ, trên câu trả lời.
 * - Thẻ kế hoạch thay cho tin kế hoạch (bản mới nhất của mỗi run); bản cũ chỉ còn một dòng.
 */
import type { AgentThreadSummary, Message, RequestView, RunView } from '../../api/client';
import { descendantRuns } from './runTree';

/** Khoảng thời gian của một đoạn hoạt động: `from` (bao gồm) … `until` (không gồm); null = không chặn. */
export interface ActivityWindow {
  from: string | null;
  until: string | null;
}

export type TimelineEntry =
  | { kind: 'message'; key: string; message: Message; request?: RequestView; compactPlan?: boolean }
  | { kind: 'plan'; key: string; run: RunView; message?: Message }
  | { kind: 'activity'; key: string; run: RunView; request: RequestView; window: ActivityWindow; current: boolean }
  | { kind: 'notices'; key: string; request: RequestView };

export interface ConversationTimeline {
  entries: TimelineEntry[];
  /** Request chưa có tin nào trong history (vừa gửi): vẽ sau outbox như trước. */
  pending: RequestView[];
}

/** Tin kế hoạch (Spec 042): phiếu `plan.approval` có proposal `<run>:plan`. */
export function isPlanMessage(message: Message): boolean {
  return message.kind === 'approval' && !!message.run_id
    && message.message_id.startsWith(`msg:${message.run_id}:proposal:${message.run_id}:plan:`);
}

function within(time: string, window: ActivityWindow): boolean {
  const value = Date.parse(time);
  if (Number.isNaN(value)) return true;
  if (window.from && value < Date.parse(window.from)) return false;
  if (window.until && value >= Date.parse(window.until)) return false;
  return true;
}

/** Trao đổi giữa agent (Spec 037) bắt đầu trong khoảng của một đoạn hoạt động. */
export function threadsInWindow(threads: AgentThreadSummary[], window: ActivityWindow): AgentThreadSummary[] {
  return threads.filter((thread) => within(thread.created_at, window));
}

export function inWindow(time: string, window: ActivityWindow): boolean {
  return within(time, window);
}

export function buildConversationTimeline(history: Message[], requests: RequestView[], runs: Record<string, RunView>,
  threads: AgentThreadSummary[] = []): ConversationTimeline {
  const requestById = new Map(requests.map((request) => [request.request_id, request]));
  const runRequest = new Map<string, RequestView>();
  for (const request of requests) {
    const root = request.run_id ? runs[request.run_id] : undefined;
    if (!root) continue;
    runRequest.set(root.run_id, request);
    for (const { run } of descendantRuns(root, runs)) runRequest.set(run.run_id, request);
  }
  const requestOf = (message: Message): RequestView | undefined =>
    (message.request_id ? requestById.get(message.request_id) : undefined)
    ?? (message.run_id ? runRequest.get(message.run_id) : undefined);

  const sorted = [...history].sort((a, b) => a.sequence - b.sequence);
  const groups = new Map<string, Message[]>();
  const blocks: { anchor: number; requestId?: string; message?: Message }[] = [];
  for (const message of sorted) {
    const request = requestOf(message);
    if (!request) {
      blocks.push({ anchor: message.sequence, message });
      continue;
    }
    const group = groups.get(request.request_id);
    if (group) group.push(message);
    else {
      groups.set(request.request_id, [message]);
      blocks.push({ anchor: message.sequence, requestId: request.request_id });
    }
  }
  blocks.sort((a, b) => a.anchor - b.anchor);

  const entries: TimelineEntry[] = [];
  for (const block of blocks) {
    if (block.message) {
      entries.push({ kind: 'message', key: block.message.message_id, message: block.message });
      continue;
    }
    const request = requestById.get(block.requestId!)!;
    entries.push(...requestEntries(request, groups.get(request.request_id)!, runs, threads));
  }
  const pending = requests.filter((request) => !groups.has(request.request_id));
  return { entries, pending };
}

function requestEntries(request: RequestView, messages: Message[], runs: Record<string, RunView>,
  threads: AgentThreadSummary[]): TimelineEntry[] {
  const root = request.run_id ? runs[request.run_id] : undefined;
  // Bản kế hoạch mới nhất của mỗi run là thẻ kế hoạch; bản cũ chỉ còn một dòng.
  const latestPlan = new Map<string, string>();
  for (const message of messages) if (isPlanMessage(message)) latestPlan.set(message.run_id!, message.message_id);

  const toEntry = (message: Message): TimelineEntry => {
    if (isPlanMessage(message) && runs[message.run_id!]?.has_plan) {
      if (latestPlan.get(message.run_id!) === message.message_id) {
        return { kind: 'plan', key: `plan-${message.message_id}`, run: runs[message.run_id!], message };
      }
      return { kind: 'message', key: message.message_id, message, request, compactPlan: true };
    }
    return { kind: 'message', key: message.message_id, message, request };
  };

  // Đoạn: tin giao việc mở đoạn đầu; mỗi tin sau của requester (chỉ dẫn, câu trả lời) mở đoạn mới.
  const segments: Message[][] = [];
  messages.forEach((message, index) => {
    if (index === 0 || message.author_ref === request.requester_id) segments.push([message]);
    else segments[segments.length - 1].push(message);
  });

  const entries: TimelineEntry[] = [];
  let planShown = messages.some((message) => isPlanMessage(message) && message.run_id === root?.run_id);
  // Đoạn trước không vẽ khối (không có trao đổi nào) thì khoảng của nó gộp vào khối của đoạn sau.
  let carried: string | null | undefined;
  segments.forEach((segment, index) => {
    const last = index === segments.length - 1;
    const window: ActivityWindow = {
      from: carried !== undefined ? carried : index === 0 ? null : segment[0].created_at,
      until: last ? null : segments[index + 1][0].created_at,
    };
    // Mục cuối của tiến trình trong đoạn: tin của requester hoặc câu tiến độ; khối hoạt động đứng ngay sau nó.
    let anchor = 0;
    segment.forEach((message, position) => {
      if (message.author_ref === request.requester_id || message.kind === 'progress') anchor = position;
    });
    const show = !!root && (last || threadsInWindow(threads.filter((thread) => thread.root_run_id === root.run_id),
      window).length > 0);
    carried = show ? undefined : window.from;
    segment.forEach((message, position) => {
      entries.push(toEntry(message));
      if (position !== anchor || !root || !show) return;
      if (!planShown && root.has_plan) {
        // Kế hoạch không có tin (vd tự áp dụng): thẻ đứng ngay trước khối hoạt động.
        entries.push({ kind: 'plan', key: `plan-${root.run_id}`, run: root });
        planShown = true;
      }
      entries.push({ kind: 'activity', key: `activity-${root.run_id}-${index}`, run: root, request, window,
        current: last });
    });
  });
  entries.push({ kind: 'notices', key: `notices-${request.request_id}`, request });
  return entries;
}
