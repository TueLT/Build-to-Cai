/**
 * Dòng thời gian của hội thoại (Spec 054 §3c; phòng kiểu Slack — wireframe 04/10 và phản hồi vòng 2 của Project Lead).
 *
 * Luồng chính **theo đúng thời gian của từng mục** (mục G, như Slack): tin của người, tin giao việc của agent, sự kiện
 * "agent con báo xong", thẻ duyệt/giao việc, câu trả lời — mỗi mục đứng tại `created_at` của chính nó. Trước đây mục được
 * gom theo request và neo ở lúc request bắt đầu, nên câu trả lời 07:34 của A01 đứng trên tin 07:30 của người khác.
 *
 * Quy tắc:
 * - Tin thuộc request theo `request_id`, hoặc theo `run_id` thuộc cây run của request (câu trả lời của người, chỉ dẫn
 *   khi tiếp tục không mang `request_id`). Request vẫn được dùng để chia **lượt** (đoạn) của agent gốc.
 * - Mỗi tin của requester sau tin mở request (chỉ dẫn khi tiếp tục sau tạm dừng — Spec 045, câu trả lời cho câu hỏi) mở
 *   một đoạn mới. Mỗi đoạn có một **dòng lượt** (`activity`): đoạn còn chạy (`live`) nằm ở dải "đang làm" trên khung soạn
 *   (không ở luồng); đoạn đã xong gắn vào tin cuối của agent gốc trong đoạn (`attachTo` — câu trả lời, câu hỏi, phiếu),
 *   không có và đoạn kết thúc bằng câu hỏi (của agent con) thì vào tin giao việc cuối của đoạn,
 *   không có tin nào thì đứng riêng tại lúc đoạn kết thúc (vẽ như dòng hệ thống, không đầu hàng).
 * - Câu tiến độ của agent gốc gộp vào dòng lượt của đoạn (`notes`), mở ra mới thấy.
 * - Việc agent gốc giao là **tin giao việc** (`task`) tại lúc giao (hội thoại cũ không có tin giao việc: theo lúc tạo
 *   assignment). Tiến độ/kết quả của con, hỏi/đáp con ↔ cha, điều hướng chỉ nằm trong luồng của việc; luồng chính có
 *   thêm một dòng sự kiện (`childEvent`) lúc con báo xong / không làm xong / dừng / cần một người.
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

/** Khoảng thời gian một đoạn đã có mục (tin đầu … mục mới nhất): thời lượng ở dòng lượt. */
export interface ActivitySpan {
  from: string;
  to: string;
}

/** Sự kiện của việc agent con ở luồng chính (mục F): báo xong, không làm xong, đã dừng, hoặc cần một người. */
export type ChildEventKind = 'reported' | 'failed' | 'stopped' | 'asks';

export interface ChildEvent {
  kind: ChildEventKind;
  /** Kết quả (báo xong) hoặc lý do (không làm xong) — câu đầu do giao diện cắt. */
  text?: string | null;
  /** `asks`: người agent con đang chờ và chờ gì. */
  person?: string | null;
  need?: 'answer' | 'approval';
}

export type TimelineEntry =
  | { kind: 'message'; key: string; time: string; message: Message; request?: RequestView; compactPlan?: boolean }
  | { kind: 'plan'; key: string; time: string | null; run: RunView; message?: Message; request?: RequestView }
  /** `notes`: câu tiến độ của agent gốc trong đoạn. `endedAsking`: đoạn đã kết thúc bằng câu agent hỏi người này.
   * `live`: đoạn đang chạy (dải "đang làm" trên khung soạn). `attachTo`: khóa mục (`message_id` của tin của agent gốc, hoặc
   * `task-<thread_id>` của tin giao việc) mà dòng lượt gắn vào. */
  | { kind: 'activity'; key: string; time: string; run: RunView; request: RequestView; window: ActivityWindow;
    current: boolean; notes: Message[]; span: ActivitySpan; endedAsking?: string | null; live: boolean;
    attachTo: string | null }
  | { kind: 'notices'; key: string; time: string | null; request: RequestView }
  /** Tin giao việc của agent gốc (mục D) — việc agent gốc giao, tại lúc giao. */
  | { kind: 'task'; key: string; time: string; thread: AgentThreadSummary; request: RequestView; message?: Message }
  /** Mục F: dòng sự kiện một dòng khi việc của agent con kết thúc / cần người. */
  | { kind: 'childEvent'; key: string; time: string; thread: AgentThreadSummary; request: RequestView; event: ChildEvent };

export interface ConversationTimeline {
  /** Theo đúng thời gian của từng mục. */
  entries: TimelineEntry[];
  /** Request chưa có tin nào trong history (vừa gửi). */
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

const TERMINAL = new Set(['succeeded', 'failed', 'cancelled']);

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
      entries.push({ kind: 'message', key: block.message.message_id, time: block.message.created_at, message: block.message });
      continue;
    }
    const request = requestById.get(block.requestId!)!;
    entries.push(...requestEntries(request, groups.get(request.request_id)!, runs, threads));
  }
  const pending = requests.filter((request) => !groups.has(request.request_id)
    && (!requester || request.requester_id === requester));
  return { entries: chronological(entries), pending };
}

/** Thứ tự tin trong history của mục (mục dựng từ tin), nếu có. */
function entrySequence(entry: TimelineEntry): number | undefined {
  return entry.kind === 'message' || entry.kind === 'plan' || entry.kind === 'task' ? entry.message?.sequence : undefined;
}

/**
 * Mục G: xếp theo thời gian của chính từng mục; cùng giờ thì theo thứ tự tin trong history, rồi thứ tự dựng. Mục không có
 * giờ (hay không có sequence) lấy theo mục ngay trước nó trong thứ tự dựng.
 */
export function chronological(entries: TimelineEntry[]): TimelineEntry[] {
  let previousAt = -Infinity;
  let previousSequence = -Infinity;
  const keyed = entries.map((entry, index) => {
    const parsed = Date.parse(entry.time ?? '');
    const at = Number.isNaN(parsed) ? previousAt : parsed;
    const sequence = entrySequence(entry) ?? previousSequence;
    previousAt = at;
    previousSequence = sequence;
    return { entry, at, sequence, index };
  });
  keyed.sort((a, b) => (a.at - b.at) || (a.sequence - b.sequence) || (a.index - b.index));
  return keyed.map((item) => item.entry);
}

/** Một mục của request trước khi xếp đoạn: tin hoặc tin giao việc. */
type Item =
  | { kind: 'message'; message: Message; time: string }
  | { kind: 'task'; thread: AgentThreadSummary; message?: Message; time: string };

/** Tin và tin giao việc của request theo thứ tự xảy ra. Tin giữa agent chỉ ở luồng của việc. */
function requestItems(request: RequestView, messages: Message[], top: Map<string, AgentThreadSummary>): Item[] {
  const items: Item[] = [];
  const placed = new Set<string>();
  for (const message of messages) {
    if (!isAgentDialogue(message)) {
      items.push({ kind: 'message', message, time: message.created_at });
      continue;
    }
    const thread = message.thread_id ? top.get(message.thread_id) : undefined;
    if (!thread || message.kind !== 'delegation' || placed.has(thread.thread_id)) continue;
    placed.add(thread.thread_id);
    items.push({ kind: 'task', thread, message, time: message.created_at });
  }
  // Hội thoại cũ (không có tin giao việc): tin giao việc dựng từ assignment, theo thời điểm tạo assignment.
  for (const thread of [...top.values()].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at))) {
    if (placed.has(thread.thread_id)) continue;
    const at = Date.parse(thread.created_at);
    // Không bao giờ đứng trước tin mở request (tin của người).
    let index = items.findIndex((item, position) => position > 0 && Date.parse(item.time) > at);
    if (index < 0) index = items.length;
    const time = items.length && Date.parse(items[0].time) > at ? items[0].time : thread.created_at;
    items.splice(index, 0, { kind: 'task', thread, time });
  }
  return items;
}

/** Mục F: sự kiện của một việc agent con (thuộc request) ở luồng chính, nếu có. */
function childEvent(thread: AgentThreadSummary, request: RequestView, messages: Message[]): TimelineEntry | null {
  const own = messages.filter((message) => message.thread_id === thread.thread_id);
  const result = [...own].reverse().find((message) => message.kind === 'result');
  let event: ChildEvent | null = null;
  let time = thread.updated_at;
  if (thread.status === 'done' || thread.status === 'partial') {
    event = { kind: 'reported', text: result?.text ?? thread.result_preview ?? null };
    time = result?.created_at ?? thread.updated_at;
  } else if (thread.status === 'failed') {
    event = thread.with_state === 'stopped' ? { kind: 'stopped' }
      : { kind: 'failed', text: result?.text ?? thread.result_preview ?? null };
    time = result?.created_at ?? thread.updated_at;
  } else if (thread.status === 'waiting_human' && thread.with_ref
    && (thread.with_state === 'answer' || thread.with_state === 'approval')) {
    // Câu hỏi/phiếu của con đã là tin của luồng chính (gửi tới người đó) thì không lặp.
    const shown = own.some((message) => message.kind === 'question' || message.kind === 'approval');
    if (!shown) event = { kind: 'asks', person: thread.with_ref, need: thread.with_state };
  }
  if (!event) return null;
  return { kind: 'childEvent', key: `child-${thread.thread_id}-${event.kind}`, time, thread, request, event };
}

function requestEntries(request: RequestView, messages: Message[], runs: Record<string, RunView>,
  threads: AgentThreadSummary[]): TimelineEntry[] {
  const root = request.run_id ? runs[request.run_id] : undefined;
  // Bản kế hoạch mới nhất của mỗi run là thẻ kế hoạch; bản cũ chỉ còn một dòng.
  const latestPlan = new Map<string, string>();
  for (const message of messages) if (isPlanMessage(message)) latestPlan.set(message.run_id!, message.message_id);
  // Việc cấp cao nhất của request (agent gốc giao); việc lồng chỉ ở khung luồng.
  const top = new Map(threads.filter((thread) => thread.request_id === request.request_id && !thread.parent_thread_id)
    .map((thread) => [thread.thread_id, thread]));

  const toEntry = (item: Item): TimelineEntry => {
    if (item.kind === 'task') {
      return { kind: 'task', key: `task-${item.thread.thread_id}`, time: item.time, thread: item.thread, request,
        message: item.message };
    }
    const { message } = item;
    if (isPlanMessage(message) && runs[message.run_id!]?.has_plan) {
      if (latestPlan.get(message.run_id!) === message.message_id) {
        return { kind: 'plan', key: `plan-${message.message_id}`, time: message.created_at, run: runs[message.run_id!],
          message, request };
      }
      return { kind: 'message', key: message.message_id, time: message.created_at, message, request, compactPlan: true };
    }
    return { kind: 'message', key: message.message_id, time: message.created_at, message, request };
  };
  const fromRequester = (item: Item) => item.kind === 'message' && item.message.author_ref === request.requester_id;
  // Câu tiến độ của agent gốc (không thuộc việc nào): gộp vào dòng lượt của đoạn khi có.
  const rootNote = (item: Item) => item.kind === 'message' && item.message.kind === 'progress' && !item.message.thread_id;
  /** Tin của agent gốc mà dòng lượt gắn vào: câu trả lời, câu hỏi, phiếu (không phải câu tiến độ, không phải kế hoạch). */
  const rootOutput = (item: Item) => item.kind === 'message' && !!root && item.message.author_ref === root.agent_ref
    && item.message.kind !== 'progress' && !isPlanMessage(item.message);

  // Đoạn: tin mở request mở đoạn đầu; mỗi tin sau của requester (chỉ dẫn, câu trả lời) mở đoạn mới.
  const segments: Item[][] = [];
  requestItems(request, messages, top).forEach((item, index) => {
    if (index === 0 || fromRequester(item)) segments.push([item]);
    else segments[segments.length - 1].push(item);
  });

  const entries: TimelineEntry[] = [];
  let planShown = messages.some((message) => isPlanMessage(message) && message.run_id === root?.run_id);
  // Đoạn trước không vẽ dòng lượt (không có trao đổi nào) thì khoảng của nó gộp vào dòng của đoạn sau.
  let carried: string | null | undefined;
  const live = !!root && !TERMINAL.has(root.status);
  segments.forEach((segment, index) => {
    const last = index === segments.length - 1;
    const window: ActivityWindow = {
      from: carried !== undefined ? carried : index === 0 ? null : segment[0].time,
      until: last ? null : segments[index + 1][0].time,
    };
    const notes = segment.filter(rootNote).map((item) => (item as { message: Message }).message);
    const show = !!root && (last || notes.length > 0
      || threadsInWindow(threads.filter((thread) => thread.root_run_id === root.run_id), window).length > 0);
    carried = show ? undefined : window.from;
    const span: ActivitySpan = { from: segment[0].time, to: segment[segment.length - 1].time };
    const endedAsking = last ? null : askedPerson(segment, request);
    const output = [...segment].reverse().find(rootOutput);
    // Đoạn kết thúc bằng câu hỏi (của agent con) thì agent gốc không có tin nào trong đoạn: dòng lượt gắn vào tin giao việc.
    const delegation = endedAsking ? [...segment].reverse().find((item) => item.kind === 'task') : undefined;
    const attachTo = output && output.kind === 'message' ? output.message.message_id
      : delegation && delegation.kind === 'task' ? `task-${delegation.thread.thread_id}` : null;
    let anchorTime = segment[0].time;
    segment.forEach((item) => {
      // Có dòng lượt: câu tiến độ của agent gốc không đứng riêng (mở dòng lượt mới thấy).
      if (!(show && rootNote(item))) entries.push(toEntry(item));
      if (fromRequester(item) || item.kind !== 'message' || item.message.kind === 'progress') anchorTime = item.time;
    });
    if (!root || !show) return;
    if (!planShown && root.has_plan) {
      // Kế hoạch không có tin (vd tự áp dụng): thẻ đứng ngay sau mục mới nhất của tiến trình trong đoạn.
      entries.push({ kind: 'plan', key: `plan-${root.run_id}`, time: anchorTime, run: root, request });
      planShown = true;
    }
    entries.push({ kind: 'activity', key: `activity-${root.run_id}-${index}`, time: span.to, run: root, request,
      window, current: last, notes, span, endedAsking, live: last && live, attachTo: last && live ? null : attachTo });
  });
  for (const thread of top.values()) {
    const event = childEvent(thread, request, messages);
    if (event) entries.push(event);
  }
  const latest = entries.reduce<string | null>((max, entry) => {
    const at = entry.time ? Date.parse(entry.time) : NaN;
    return !Number.isNaN(at) && (!max || at > Date.parse(max)) ? entry.time : max;
  }, null);
  entries.push({ kind: 'notices', key: `notices-${request.request_id}`, time: latest, request });
  return entries;
}

/** Đoạn kết thúc bằng câu agent hỏi người (tin `question` cuối đoạn): người được hỏi (`addressed_to` `user:<id>`, không
 * có thì requester). */
function askedPerson(segment: Item[], request: RequestView): string | null {
  const last = [...segment].reverse().find((item) => item.kind === 'message' && item.message.kind !== 'progress');
  if (!last || last.kind !== 'message' || last.message.kind !== 'question') return null;
  return (last.message.addressed_to ?? []).find((ref) => ref.startsWith('user:'))?.slice('user:'.length)
    ?? request.requester_id;
}
