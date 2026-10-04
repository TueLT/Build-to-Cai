/**
 * Dòng thời gian của hội thoại (Spec 054 §3c): mọi mục của một request — tin người dùng, câu tiến độ, thẻ kế hoạch,
 * khối hoạt động, tin chờ duyệt/câu hỏi, câu trả lời cuối — nằm theo thứ tự thời gian, từ trên xuống; không ghim gì ở
 * đầu hội thoại hay đầu request.
 *
 * Trước Spec 054, `ConversationView` vẽ theo request: thẻ kế hoạch và khối hoạt động luôn đặt ngay dưới tin giao việc
 * (vẽ cùng tin nhắn của người dùng), nên mọi thứ xảy ra sau (kế hoạch, giao việc) bị "ghim" lên đầu request.
 *
 * Spec 055 §3 (phòng): việc agent gốc giao là **dòng việc** đứng đúng lúc giao (thay tin giao việc
 * `msg:<run cha>:delegation:<assignment>`; hội thoại cũ không có tin này thì chèn theo thời điểm tạo assignment). Tin giữa
 * agent của việc cấp cao nhất (hỏi/đáp con ↔ cha, điều hướng) là **dòng hội thoại agent**. Tin của việc lồng chỉ ở khung
 * việc. Phản hồi Project Lead (U-04/U-05, kiểu Claude Code): câu tiến độ và kết quả của con không thành dòng riêng — chúng
 * ở dòng "⎿" của dòng việc và khung việc; câu tiến độ của agent gốc gộp vào **một dòng tóm tắt mỗi lượt** (khối hoạt
 * động của đoạn, `notes`), mở ra mới thấy từng câu.
 *
 * Quy tắc:
 * - Request theo thứ tự xuất hiện (sequence nhỏ nhất của các tin thuộc request); tin của request gom liền nhau, nên
 *   request thứ hai luôn nằm hoàn toàn dưới request thứ nhất (tin xếp hàng gửi giữa chừng vẫn đứng sau).
 * - Tin thuộc request theo `request_id`, hoặc theo `run_id` thuộc cây run của request (câu trả lời của người, chỉ dẫn
 *   khi tiếp tục không mang `request_id`).
 * - Mỗi tin của requester sau tin giao việc (chỉ dẫn khi tiếp tục sau tạm dừng — Spec 045, câu trả lời cho câu hỏi) mở
 *   một đoạn mới: khối hoạt động của đoạn trước kết thúc tại đó, khối mới bắt đầu bên dưới. Tin điều hướng một agent con
 *   (Spec 055) không mở đoạn.
 * - Trong một đoạn, khối hoạt động (một dòng trạng thái chung) đứng ngay dưới mục mới nhất của tiến trình (tin người dùng,
 *   câu tiến độ, dòng việc, dòng hội thoại agent), trước các tin agent đang đứng cuối đoạn (thẻ kế hoạch chờ duyệt, tin chờ
 *   duyệt, câu hỏi, câu trả lời cuối): khi run còn chạy, khối đi xuống theo tiến trình; khi xong, khối thu gọn tại chỗ.
 * - Thẻ kế hoạch thay cho tin kế hoạch (bản mới nhất của mỗi run); bản cũ chỉ còn một dòng.
 * - `requester` (bộ lọc "Lọc theo người"): chỉ request của người đó và tin không thuộc request nào của người đó.
 */
import type { AgentThreadSummary, Message, RequestView, RunView } from '../../api/client';
import { descendantRuns } from './runTree';

/** Khoảng thời gian của một đoạn hoạt động: `from` (bao gồm) … `until` (không gồm); null = không chặn. */
export interface ActivityWindow {
  from: string | null;
  until: string | null;
}

/** Khoảng thời gian một đoạn đã có mục (tin đầu … mục mới nhất): thời lượng ở dòng tóm tắt khi xong. */
export interface ActivitySpan {
  from: string;
  to: string;
}

export type TimelineEntry =
  | { kind: 'message'; key: string; message: Message; request?: RequestView; compactPlan?: boolean }
  | { kind: 'plan'; key: string; run: RunView; message?: Message; request?: RequestView }
  /** `notes`: câu tiến độ của agent gốc trong đoạn (gộp vào dòng tóm tắt, mở ra mới thấy). */
  | { kind: 'activity'; key: string; run: RunView; request: RequestView; window: ActivityWindow; current: boolean;
    notes: Message[]; span: ActivitySpan }
  | { kind: 'notices'; key: string; request: RequestView }
  /** Spec 055: dòng việc của agent (việc agent gốc giao), tại lúc giao. */
  | { kind: 'task'; key: string; thread: AgentThreadSummary; request: RequestView; message?: Message }
  /** Spec 055: tin giữa agent của một việc cấp cao nhất (hỏi/đáp con ↔ cha, điều hướng). */
  | { kind: 'dialogue'; key: string; message: Message; thread: AgentThreadSummary; request: RequestView };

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

const DIALOGUE_KINDS = new Set<string>(['delegation', 'ask_parent', 'answer_child', 'guidance']);

/** Tin giữa agent (Spec 055 §2): thuộc một việc của agent — giao việc, câu tiến độ/kết quả của agent con, hỏi/đáp con ↔
 * cha, điều hướng. Câu hỏi/phiếu duyệt của agent con và câu người trả lời vẫn là tin của luồng chính. */
export function isAgentDialogue(message: Message): boolean {
  return DIALOGUE_KINDS.has(message.kind ?? 'message')
    || (!!message.thread_id && (message.kind === 'progress' || message.kind === 'result'));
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
  threads: AgentThreadSummary[] = [], requester?: string): ConversationTimeline {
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
      // Tin giữa agent luôn thuộc request của cây run; chưa đọc được request thì chờ lần đọc sau.
      if (isAgentDialogue(message)) continue;
      if (requester && (message.requester_ref ?? message.author_ref) !== requester) continue;
      blocks.push({ anchor: message.sequence, message });
      continue;
    }
    if (requester && request.requester_id !== requester) continue;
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
  const pending = requests.filter((request) => !groups.has(request.request_id)
    && (!requester || request.requester_id === requester));
  return { entries, pending };
}

/** Các mục liền nhau của cùng một yêu cầu (cùng requester): một viền màu requester ở phòng. */
export interface RailGroup {
  key: string;
  requester?: string;
  entries: TimelineEntry[];
}

/** Gom mục liền nhau cùng requester và cùng yêu cầu thành nhóm (phản hồi Project Lead: viền trái theo màu requester).
 * Mục không thuộc yêu cầu của ai đứng riêng. Yêu cầu của hai người xen nhau → các nhóm xen nhau, mỗi nhóm một màu. */
export function railGroups(entries: TimelineEntry[], requesterOf: (entry: TimelineEntry) => string | undefined): RailGroup[] {
  const groups: (RailGroup & { id: string })[] = [];
  for (const entry of entries) {
    const requester = requesterOf(entry);
    const requestId = entry.request?.request_id ?? (entry.kind === 'message' ? entry.message.request_id : undefined);
    const id = `${requester ?? ''}|${requestId ?? ''}`;
    const last = groups[groups.length - 1];
    if (requester && last?.id === id) last.entries.push(entry);
    else groups.push({ id, key: entry.key, requester, entries: [entry] });
  }
  return groups.map(({ key, requester, entries: items }) => ({ key, requester, entries: items }));
}

/** Một mục của request trước khi xếp đoạn: tin, dòng việc, hoặc dòng hội thoại agent. */
type Item =
  | { kind: 'message'; message: Message; time: string }
  | { kind: 'task'; thread: AgentThreadSummary; message?: Message; time: string }
  | { kind: 'dialogue'; message: Message; thread: AgentThreadSummary; time: string };

/** Tin, dòng việc và dòng hội thoại agent của request theo thứ tự xảy ra (Spec 055 §3). */
function requestItems(request: RequestView, messages: Message[], threads: AgentThreadSummary[]): Item[] {
  // Việc cấp cao nhất của request (agent gốc giao); việc lồng chỉ ở khung việc.
  const top = new Map(threads.filter((thread) => thread.request_id === request.request_id && !thread.parent_thread_id)
    .map((thread) => [thread.thread_id, thread]));
  const items: Item[] = [];
  const placed = new Set<string>();
  for (const message of messages) {
    if (!isAgentDialogue(message)) {
      items.push({ kind: 'message', message, time: message.created_at });
      continue;
    }
    const thread = message.thread_id ? top.get(message.thread_id) : undefined;
    if (!thread) continue; // việc lồng hoặc chưa đọc được việc
    if (message.kind === 'delegation') {
      if (placed.has(thread.thread_id)) continue;
      placed.add(thread.thread_id);
      items.push({ kind: 'task', thread, message, time: message.created_at });
      continue;
    }
    // U-04: câu tiến độ và kết quả của con chỉ ở dòng "⎿" của dòng việc (trạng thái sống, "Xong · <câu đầu kết quả>")
    // và khung việc; luồng chính không lặp lại.
    if (message.kind === 'progress' || message.kind === 'result') continue;
    items.push({ kind: 'dialogue', message, thread, time: message.created_at });
  }
  // Hội thoại cũ (không có tin giao việc): dòng việc chèn theo thời điểm tạo assignment.
  for (const thread of [...top.values()].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at))) {
    if (placed.has(thread.thread_id)) continue;
    const at = Date.parse(thread.created_at);
    // Không bao giờ đứng trước tin mở request (tin của người).
    let index = items.findIndex((item, position) => position > 0 && Date.parse(item.time) > at);
    if (index < 0) index = items.length;
    items.splice(index, 0, { kind: 'task', thread, time: thread.created_at });
  }
  return items;
}

function requestEntries(request: RequestView, messages: Message[], runs: Record<string, RunView>,
  threads: AgentThreadSummary[]): TimelineEntry[] {
  const root = request.run_id ? runs[request.run_id] : undefined;
  // Bản kế hoạch mới nhất của mỗi run là thẻ kế hoạch; bản cũ chỉ còn một dòng.
  const latestPlan = new Map<string, string>();
  for (const message of messages) if (isPlanMessage(message)) latestPlan.set(message.run_id!, message.message_id);

  const toEntry = (item: Item): TimelineEntry => {
    if (item.kind === 'task') {
      return { kind: 'task', key: `task-${item.thread.thread_id}`, thread: item.thread, request, message: item.message };
    }
    if (item.kind === 'dialogue') {
      return { kind: 'dialogue', key: item.message.message_id, message: item.message, thread: item.thread, request };
    }
    const { message } = item;
    if (isPlanMessage(message) && runs[message.run_id!]?.has_plan) {
      if (latestPlan.get(message.run_id!) === message.message_id) {
        return { kind: 'plan', key: `plan-${message.message_id}`, run: runs[message.run_id!], message, request };
      }
      return { kind: 'message', key: message.message_id, message, request, compactPlan: true };
    }
    return { kind: 'message', key: message.message_id, message, request };
  };
  const fromRequester = (item: Item) => item.kind === 'message' && item.message.author_ref === request.requester_id;
  // Câu tiến độ của agent gốc (không thuộc việc nào): gộp vào dòng tóm tắt của đoạn khi có khối hoạt động.
  const rootNote = (item: Item) => item.kind === 'message' && item.message.kind === 'progress' && !item.message.thread_id;

  // Đoạn: tin giao việc mở đoạn đầu; mỗi tin sau của requester (chỉ dẫn, câu trả lời) mở đoạn mới.
  const segments: Item[][] = [];
  requestItems(request, messages, threads).forEach((item, index) => {
    if (index === 0 || fromRequester(item)) segments.push([item]);
    else segments[segments.length - 1].push(item);
  });

  const entries: TimelineEntry[] = [];
  let planShown = messages.some((message) => isPlanMessage(message) && message.run_id === root?.run_id);
  // Đoạn trước không vẽ khối (không có trao đổi nào) thì khoảng của nó gộp vào khối của đoạn sau.
  let carried: string | null | undefined;
  segments.forEach((segment, index) => {
    const last = index === segments.length - 1;
    const window: ActivityWindow = {
      from: carried !== undefined ? carried : index === 0 ? null : segment[0].time,
      until: last ? null : segments[index + 1][0].time,
    };
    // Mục cuối của tiến trình trong đoạn: tin của requester, câu tiến độ, dòng việc, dòng hội thoại agent; khối hoạt
    // động đứng ngay sau nó.
    let anchor = 0;
    segment.forEach((item, position) => {
      if (fromRequester(item) || item.kind !== 'message' || item.message.kind === 'progress') anchor = position;
    });
    const notes = segment.filter(rootNote).map((item) => (item as { message: Message }).message);
    const show = !!root && (last || notes.length > 0
      || threadsInWindow(threads.filter((thread) => thread.root_run_id === root.run_id), window).length > 0);
    carried = show ? undefined : window.from;
    const span: ActivitySpan = { from: segment[0].time, to: segment[segment.length - 1].time };
    segment.forEach((item, position) => {
      // Có dòng tóm tắt: câu tiến độ của agent gốc không đứng riêng (mở dòng tóm tắt mới thấy).
      if (!(show && rootNote(item))) entries.push(toEntry(item));
      if (position !== anchor || !root || !show) return;
      if (!planShown && root.has_plan) {
        // Kế hoạch không có tin (vd tự áp dụng): thẻ đứng ngay trước khối hoạt động.
        entries.push({ kind: 'plan', key: `plan-${root.run_id}`, run: root, request });
        planShown = true;
      }
      entries.push({ kind: 'activity', key: `activity-${root.run_id}-${index}`, run: root, request, window,
        current: last, notes, span });
    });
  });
  entries.push({ kind: 'notices', key: `notices-${request.request_id}`, request });
  return entries;
}
