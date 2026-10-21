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
 *   không có tin nào thì đứng riêng tại lúc đoạn kết thúc.
 * - Câu tiến độ ngay trước tin giao việc hiện riêng trước việc được giao; các câu tiến độ khác của agent gốc
 *   gộp vào dòng lượt của đoạn (`notes`), mở ra mới thấy.
 * - Việc agent gốc giao là **tin giao việc** (`task`) tại lúc giao (hội thoại cũ không có tin giao việc: theo lúc tạo
 *   assignment). Tiến độ/kết quả của con, hỏi/đáp con ↔ cha, điều hướng chỉ nằm trong luồng của việc; trạng thái của việc
 *   (xong, không xong, dừng, chờ người) chỉ ở hàng "N trả lời" dưới tin giao việc (bản Slack tối giản, Project Lead đồng ý
 *   05/10 — bỏ dòng sự kiện mục F).
 * - Thẻ kế hoạch thay cho tin kế hoạch (bản mới nhất của mỗi run); bản cũ chỉ còn một dòng. Spec 062 §2: việc giao theo
 *   kế hoạch (`plan_step`) không có tin giao việc riêng — thẻ bước dưới tin kế hoạch thay nó (brief chỉ ở luồng, D1).
 * - `requester` (bộ lọc "Lọc theo người"): chỉ request của người đó và tin không thuộc request nào của người đó.
 *
 * Spec 062 (D19–D22, 10/10/2026) — **vết theo thời gian của lượt** (kiểu transcript Claude Code), khi có `extras`:
 * - Mỗi việc của agent gốc là một mục tại lúc xảy ra: lời gọi tool / đọc kỹ năng / chạy code (`trace`, từ dòng hoạt động
 *   của run gốc — không có suy nghĩ của model), câu tiến độ của agent gốc (tin `progress`, luôn đứng riêng, không gộp),
 *   việc giao (`task` hoặc thẻ bước), agent con xong (`result`, lúc luồng của việc kết thúc), câu hỏi/phiếu, câu trả lời.
 * - Kế hoạch: mỗi bản đã áp dụng (`PlanView.history` + `approved`) và bản đang chờ duyệt là **một mục riêng** tại lúc agent
 *   gọi tool `plan_update` (`created_at`) — bản sửa thêm vào sau những gì đã xảy ra, không ghi đè bản cũ; tin phiếu kế hoạch đã
 *   được bản đó thay thì ẩn. Kế hoạch chưa đọc được / ghi trước sửa đổi (không `created_at`): như cũ, một thẻ.
 * - Dòng lượt (`activity`) chỉ còn hiện cho lượt đang chạy (dòng "đang làm" cuối lượt) và lượt lỗi/bị hủy; không còn
 *   "Chi tiết công việc" (D21).
 */
import type { AgentThreadSummary, Message, PlanView, RequestView, RunActivityItem, RunView } from '../../api/client';
import { descendantRuns } from './runTree';

/** Khoảng thời gian của một đoạn hoạt động: `from` (bao gồm) … `until` (không gồm); null = không chặn. */
export interface ActivityWindow {
  from: string | null;
  until: string | null;
}

export type TimelineEntry =
  | { kind: 'message'; key: string; time: string; message: Message; request?: RequestView; compactPlan?: boolean }
  /** `revision` (Spec 062 D22): mục của một bản kế hoạch (bản đã áp dụng hoặc đang chờ duyệt); không có = bản mới nhất
   * (kế hoạch chưa có lịch sử bản). */
  | { kind: 'plan'; key: string; time: string | null; run: RunView; message?: Message; request?: RequestView;
    revision?: number }
  /** Spec 062 (D19): một việc của agent gốc trong dòng hoạt động (lời gọi tool, đọc kỹ năng, chạy code). */
  | { kind: 'trace'; key: string; time: string; run: RunView; request: RequestView; item: RunActivityItem }
  /** Sửa đổi 12/10/2026: các việc liền nhau của run gốc (không có gì xen giữa) gộp thành một mục — xem `groupTraces`. */
  | { kind: 'traces'; key: string; time: string; run: RunView; request: RequestView; items: RunActivityItem[] }
  /** Spec 062 (D19): việc agent gốc giao đã kết thúc (agent con xong / không xong) — lúc luồng của việc kết thúc. */
  | { kind: 'result'; key: string; time: string; thread: AgentThreadSummary; request: RequestView }
  /** `notes`: câu tiến độ của agent gốc trong đoạn. `endedAsking`: đoạn đã kết thúc bằng câu agent hỏi người này.
   * `live`: đoạn đang chạy (dải "đang làm" trên khung soạn). `attachTo`: tin của agent gốc mà dòng lượt gắn vào. */
  | { kind: 'activity'; key: string; time: string; run: RunView; request: RequestView; window: ActivityWindow;
    current: boolean; notes: Message[]; endedAsking?: string | null; live: boolean;
    attachTo: string | null }
  | { kind: 'notices'; key: string; time: string | null; request: RequestView }
  /** Tin giao việc của agent gốc (mục D) — việc agent gốc giao, tại lúc giao. */
  | { kind: 'task'; key: string; time: string; thread: AgentThreadSummary; request: RequestView; message?: Message };

/** Dữ liệu thêm cho vết của lượt (Spec 062 D19–D22), theo run gốc: dòng hoạt động và kế hoạch đã đọc. */
export interface TimelineExtras {
  activity?: Record<string, RunActivityItem[] | undefined>;
  plans?: Record<string, PlanView | null | undefined>;
}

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
  // Spec 049: chỉ dẫn người gửi cho run gốc (gõ khi agent đang chạy; không thuộc việc nào, `thread_id` NULL) là tin của
  // luồng chính; chỉ dẫn cho việc agent giao (có `thread_id`) ở luồng của việc đó.
  if (message.kind === 'guidance' && !message.thread_id) return false;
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
  threads: AgentThreadSummary[] = [], requester?: string, extras?: TimelineExtras): ConversationTimeline {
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
    entries.push(...requestEntries(request, groups.get(request.request_id)!, runs, threads, extras));
  }
  const pending = requests.filter((request) => !groups.has(request.request_id)
    && (!requester || request.requester_id === requester));
  return { entries: chronological(entries), pending };
}

/**
 * Sửa đổi 12/10/2026 (kiểu Claude Code: agent nói → nhóm việc → agent nói → nhóm việc): các mục `trace` liền nhau của
 * cùng run gốc gộp thành một mục `traces` (khóa theo việc đầu nhóm, nên nhóm đang lớn giữ nguyên khóa). Mọi mục hiện ra
 * khác — câu tiến độ, thẻ kế hoạch, thẻ bước/giao việc, dòng "✓ @A02 xong", câu hỏi, phiếu, câu trả lời, tin của người
 * khác, thông báo lỗi — ngắt nhóm. Dòng lượt (`activity`) không đứng tại chỗ của nó nên không ngắt nhóm; nó đi sau nhóm.
 */
export function groupTraces(entries: TimelineEntry[]): TimelineEntry[] {
  const grouped: TimelineEntry[] = [];
  let group: Extract<TimelineEntry, { kind: 'traces' }> | null = null;
  let deferred: TimelineEntry[] = [];
  const close = () => {
    if (group) grouped.push(group);
    grouped.push(...deferred);
    group = null;
    deferred = [];
  };
  for (const entry of entries) {
    if (entry.kind === 'trace' && entry.item.tool_id === TASK_MESSAGE_TOOL) {
      // Spec 066 §4: "Nhắn @A02: …" là một dòng riêng (bấm mở luồng), ngắt nhóm như mục hiện ra khác.
      close();
      grouped.push(entry);
      continue;
    }
    if (entry.kind === 'trace') {
      if (group && group.run.run_id === entry.run.run_id) {
        group.items.push(entry.item);
        continue;
      }
      close();
      group = { kind: 'traces', key: `traces-${entry.item.step_id}`, time: entry.time, run: entry.run,
        request: entry.request, items: [entry.item] };
      continue;
    }
    if (group && entry.kind === 'activity') {
      deferred.push(entry);
      continue;
    }
    close();
    grouped.push(entry);
  }
  close();
  return grouped;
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
function requestItems(messages: Message[], top: Map<string, AgentThreadSummary>): Item[] {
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

/** Spec 062 (D22): các bản kế hoạch có mục riêng — bản đã áp dụng (cũ trước mới sau) và bản đang chờ duyệt. */
export function planRevisions(plan: PlanView): { revision: number; created_at: string | null; pending: boolean }[] {
  const applied = [...(plan.history ?? []), ...(plan.approved ? [plan.approved] : [])];
  return [...applied.map((version) => ({ revision: version.revision, created_at: version.created_at ?? null, pending: false })),
    ...(plan.pending ? [{ revision: plan.pending.revision, created_at: plan.pending.created_at ?? null, pending: true }] : [])];
}

/** Kế hoạch có giờ của từng bản (Spec 062 D22): dòng thời gian dựng mục theo bản; không có thì như cũ (một thẻ). */
function revisioned(plan: PlanView | null | undefined): plan is PlanView {
  return !!plan && !!(plan.approved?.created_at || plan.pending?.created_at);
}

const TRACE_KINDS = new Set(['tool_call', 'sandbox_exec']);
/** Spec 066 §4: dòng vết của lần agent nhắn vào việc đang chạy (`task_message`): đứng riêng, không gộp nhóm. */
export const TASK_MESSAGE_TOOL = 'task_message';
const FINISHED_THREADS = new Set(['done', 'partial', 'failed']);

function requestEntries(request: RequestView, messages: Message[], runs: Record<string, RunView>,
  threads: AgentThreadSummary[], extras?: TimelineExtras): TimelineEntry[] {
  const root = request.run_id ? runs[request.run_id] : undefined;
  const plan = root ? extras?.plans?.[root.run_id] : undefined;
  const byRevision = revisioned(plan) && !!root?.has_plan;
  // Bản kế hoạch mới nhất của mỗi run là thẻ kế hoạch; bản cũ chỉ còn một dòng.
  const latestPlan = new Map<string, string>();
  for (const message of messages) if (isPlanMessage(message)) latestPlan.set(message.run_id!, message.message_id);
  // Việc cấp cao nhất của request (agent gốc giao); việc lồng chỉ ở khung luồng.
  const top = new Map(threads.filter((thread) => thread.request_id === request.request_id && !thread.parent_thread_id)
    .map((thread) => [thread.thread_id, thread]));
  // Spec 062 §2: việc giao theo kế hoạch của run gốc — thẻ bước dưới tin kế hoạch thay tin giao việc.
  const planTask = (item: Item) => item.kind === 'task' && !!item.thread.plan_step && !!root?.has_plan
    && item.thread.parent_run_id === root.run_id;

  // Spec 062 (D22): tin phiếu kế hoạch mà một mục bản kế hoạch thay (đã duyệt, hoặc bản đang chờ) thì ẩn.
  const latestPending = plan?.pending && root ? latestPlan.get(root.run_id) : undefined;
  const replacedPlanMessage = (message: Message) => byRevision && message.run_id === root!.run_id
    && (message.decision?.choice === 'approve' || (!message.decision && message.message_id === latestPending));
  const toEntry = (item: Item): TimelineEntry | null => {
    if (item.kind === 'task') {
      return { kind: 'task', key: `task-${item.thread.thread_id}`, time: item.time, thread: item.thread, request,
        message: item.message };
    }
    const { message } = item;
    if (isPlanMessage(message) && replacedPlanMessage(message)) return null;
    if (isPlanMessage(message) && byRevision && message.run_id === root!.run_id) {
      return { kind: 'message', key: message.message_id, time: message.created_at, message, request, compactPlan: true };
    }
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
  // Câu tiến độ của agent gốc (không thuộc việc nào).
  const rootNote = (item: Item) => item.kind === 'message' && item.message.kind === 'progress' && !item.message.thread_id;
  /** Tin của agent gốc mà dòng lượt gắn vào: câu trả lời, câu hỏi, phiếu (không phải câu tiến độ, không phải kế hoạch). */
  const rootOutput = (item: Item) => item.kind === 'message' && !!root && item.message.author_ref === root.agent_ref
    && item.message.kind !== 'progress' && !isPlanMessage(item.message);

  // Đoạn: tin mở request mở đoạn đầu; mỗi tin sau của requester (chỉ dẫn, câu trả lời) mở đoạn mới.
  const segments: Item[][] = [];
  requestItems(messages, top).forEach((item, index) => {
    if (index === 0 || fromRequester(item)) segments.push([item]);
    else segments[segments.length - 1].push(item);
  });

  const entries: TimelineEntry[] = [];
  let planShown = byRevision || messages.some((message) => isPlanMessage(message) && message.run_id === root?.run_id);
  // Đoạn trước không vẽ dòng lượt (không có trao đổi nào) thì khoảng của nó gộp vào dòng của đoạn sau.
  let carried: string | null | undefined;
  const live = !!root && !TERMINAL.has(root.status);
  segments.forEach((segment, index) => {
    const last = index === segments.length - 1;
    const window: ActivityWindow = {
      from: carried !== undefined ? carried : index === 0 ? null : segment[0].time,
      until: last ? null : segments[index + 1][0].time,
    };
    // Giữ câu tổng quan ngay trước mỗi đợt giao việc. Không suy ra từ assignment cũ thiếu tin giao việc.
    const delegationNotes = new Set<string>();
    segment.forEach((item, position) => {
      const previous = segment[position - 1];
      if (item.kind === 'task' && item.message && !planTask(item) && previous?.kind === 'message' && rootNote(previous)
        && previous.message.run_id === item.thread.parent_run_id) {
        delegationNotes.add(previous.message.message_id);
      }
    });
    const foldedNote = (item: Item) => rootNote(item) && item.kind === 'message'
      && !delegationNotes.has(item.message.message_id);
    const notes = segment.filter(foldedNote).map((item) => (item as { message: Message }).message);
    const show = !!root && (last || notes.length > 0
      || threadsInWindow(threads.filter((thread) => thread.root_run_id === root.run_id), window).length > 0);
    carried = show ? undefined : window.from;
    // Dòng lượt đứng ở thời điểm mục mới nhất của đoạn.
    const lastTime = segment[segment.length - 1].time;
    const endedAsking = last ? null : askedPerson(segment, request);
    const output = [...segment].reverse().find(rootOutput);
    const attachTo = output && output.kind === 'message' ? output.message.message_id : null;
    let anchorTime = segment[0].time;
    let executing = false;
    segment.forEach((item) => {
      if (planTask(item)) {
        // Thẻ kế hoạch tự áp dụng đứng trước lúc bắt đầu thực hiện (lần giao việc đầu theo kế hoạch).
        executing = true;
        return;
      }
      // Spec 062 (D19): có vết của lượt (`extras`) thì mọi câu tiến độ đứng riêng tại lúc của nó; không có thì như cũ —
      // câu tổng quan trước giao việc đứng riêng, các câu khác gộp vào dòng lượt.
      const entry = extras || !(show && foldedNote(item)) ? toEntry(item) : null;
      if (entry) entries.push(entry);
      if (!executing && (fromRequester(item) || item.kind !== 'message' || item.message.kind === 'progress')) {
        anchorTime = item.time;
      }
    });
    if (!root || !show) return;
    if (!planShown && root.has_plan) {
      // Kế hoạch không có tin (vd tự áp dụng): thẻ đứng ngay sau mục mới nhất của tiến trình trong đoạn.
      entries.push({ kind: 'plan', key: `plan-${root.run_id}`, time: anchorTime, run: root, request });
      planShown = true;
    }
    entries.push({ kind: 'activity', key: `activity-${root.run_id}-${index}`, time: lastTime, run: root, request,
      window, current: last, notes, endedAsking, live: last && live, attachTo: last && live ? null : attachTo });
  });
  // Mục theo giờ của chính nó (thêm sau các tin để cùng giờ thì đứng sau tin).
  if (byRevision && root) {
    // Spec 062 (D22): mỗi bản kế hoạch một mục tại lúc agent gọi tool `plan_update`; bản đang chờ không có giờ thì theo tin phiếu.
    const pendingAt = latestPending ? messages.find((message) => message.message_id === latestPending)?.created_at : undefined;
    for (const item of planRevisions(plan)) {
      entries.push({ kind: 'plan', key: `plan-${root.run_id}-r${item.revision}${item.pending ? '-pending' : ''}`,
        time: item.created_at ?? (item.pending ? pendingAt ?? null : null), run: root, request, revision: item.revision });
    }
  }
  if (root && extras) {
    // Spec 062 (D19): mỗi việc của agent gốc (tool, đọc kỹ năng, chạy code) một dòng tại lúc bắt đầu; không có suy nghĩ.
    for (const item of extras.activity?.[root.run_id] ?? []) {
      if (item.run_id !== root.run_id || !TRACE_KINDS.has(item.kind)) continue;
      entries.push({ kind: 'trace', key: `trace-${item.step_id}`, time: item.started_at, run: root, request, item });
    }
    // Agent con xong (việc agent gốc giao): một dòng lúc luồng kết thúc.
    for (const thread of top.values()) {
      if (thread.parent_run_id !== root.run_id || !FINISHED_THREADS.has(thread.status)) continue;
      entries.push({ kind: 'result', key: `result-${thread.thread_id}`, time: thread.updated_at, thread, request });
    }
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
