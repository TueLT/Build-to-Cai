/**
 * Dòng lượt nói bằng lời việc đã làm (phản hồi Project Lead sau wireframe phòng 04/10, mục C/E): thay "✓ Xong · 4 bước ·
 * 4m 15s" bằng câu tóm tắt dựng từ dòng hoạt động của lượt — "Đã giao 1 việc cho A02 · tra 1 tài liệu · 4 phút". Đếm
 * theo loại việc (giao việc, tra tài liệu, đọc dữ liệu, chạy phép tính, hỏi người, đề xuất…), không bao giờ nói số bước
 * hay giới hạn bước. Dùng chung cho dòng lượt ở luồng chính, dải "đang làm" trên khung soạn và dòng gộp "⎿" của khung
 * luồng. Thuần, không phụ thuộc React.
 */
import type { TFunction } from 'i18next';
import type { RunActivityItem } from '../../api/client';

/** Loại việc của một bước, theo lời người vận hành hiểu được (không phải tên tool). */
export type ActionKind = 'delegate' | 'document' | 'data' | 'file' | 'calc' | 'memory' | 'skill' | 'tool';

/** Tool có sẵn của platform (`backend/harness/runtime/activity.py`); tool connector (MCP) là đọc dữ liệu. */
const BUILT_IN: Record<string, ActionKind> = {
  knowledge_search: 'document',
  knowledge_read: 'document',
  metrics_query: 'data',
  files_list: 'file',
  files_read: 'file',
  files_save: 'file',
  memory: 'memory',
  sandbox_run: 'calc',
  // Spec 062 (D24): đọc thân skill của agent.
  skill_load: 'skill',
  // Spec 063 §3: routine của requester, thông báo cho requester.
  routine_list: 'tool',
  notify: 'tool',
};

/** Loại việc của một mục dòng hoạt động; bước model (suy nghĩ) không phải việc → null. */
export function actionOf(item: RunActivityItem): ActionKind | null {
  if (item.kind === 'delegation') return 'delegate';
  if (item.kind === 'sandbox_exec') return 'calc';
  if (item.kind !== 'tool_call') return null;
  const tool = item.tool_id ?? '';
  return BUILT_IN[tool] ?? (tool ? 'data' : 'tool');
}

/** Nhãn việc platform dựng kiểu cũ cho tool connector ("gọi sheets_read raw__geo!A1:H13", trước 12/10/2026): chứa tool id
 * và args thô — người dùng không đọc được. Dòng hoạt động đã lưu từ trước vẫn mang nhãn này; web thay bằng loại việc
 * (args vẫn xem ở chi tiết dòng vết). Nhãn mới của platform ("đọc dữ liệu: <tên>") và nhãn model viết giữ nguyên. */
export function isRawToolLabel(label: string, toolId: string | null | undefined): boolean {
  const name = (toolId ?? '').split('.').pop() ?? '';
  if (!name) return false;
  const text = label.trim().toLocaleLowerCase();
  const raw = name.toLocaleLowerCase();
  return text === `gọi ${raw}` || text.startsWith(`gọi ${raw} `);
}

/** Nhãn đọc được của một lời gọi tool: `activity_label` (bỏ nhãn thô kiểu cũ); rỗng khi không có. */
export function readableToolLabel(item: RunActivityItem): string {
  const label = (item.activity_label ?? '').trim();
  return label && !isRawToolLabel(label, item.tool_id) ? label : '';
}

/** Đếm việc của một lượt (hoặc một nhóm bước). `delegatedTo`: agent nhận việc theo thứ tự giao (không lặp). */
export interface ActionTally {
  delegations: number;
  delegatedTo: string[];
  document: number;
  data: number;
  file: number;
  calc: number;
  memory: number;
  skill: number;
  tool: number;
  /** Đề xuất cần duyệt (bước model kết thúc bằng `effect`). */
  proposals: number;
  /** Người agent đã hỏi trong lượt (không làm lượt thành "có việc" — hỏi lại là trò chuyện). */
  asked: string[];
}

export function emptyTally(): ActionTally {
  return { delegations: 0, delegatedTo: [], document: 0, data: 0, file: 0, calc: 0, memory: 0, skill: 0, tool: 0, proposals: 0,
    asked: [] };
}

export function tallyActions(items: RunActivityItem[]): ActionTally {
  const tally = emptyTally();
  for (const item of items) {
    if (item.kind === 'model_step') {
      if (item.outcome_kind === 'effect') tally.proposals += 1;
      continue;
    }
    const kind = actionOf(item);
    if (!kind) continue;
    if (kind === 'delegate') {
      tally.delegations += 1;
      const target = item.target_agent_ref;
      if (target && !tally.delegatedTo.includes(target)) tally.delegatedTo.push(target);
      continue;
    }
    tally[kind] += 1;
  }
  return tally;
}

/** Lượt "trò chuyện" (phản hồi B: "@A01 cảm ơn"): không dùng tool, không giao việc, không đề xuất. */
export function isPlainTally(tally: ActionTally): boolean {
  return tally.delegations + tally.document + tally.data + tally.file + tally.calc + tally.memory + tally.skill + tally.tool
    + tally.proposals === 0;
}

/** Các vế của câu tóm tắt, theo thứ tự cố định: giao việc, tra tài liệu, đọc dữ liệu, đọc tệp, chạy phép tính, ghi
 * nhớ, công cụ khác, hỏi người, đề xuất. `name`: tên hiển thị của agent/người. */
export function tallyParts(tally: ActionTally, t: TFunction, name: (ref: string) => string): string[] {
  const parts: string[] = [];
  if (tally.delegations) {
    parts.push(t('turn.delegate', { count: tally.delegations, names: tally.delegatedTo.map(name).join(', ') }));
  }
  for (const kind of ['document', 'data', 'file', 'calc', 'memory', 'skill', 'tool'] as const) {
    if (tally[kind]) parts.push(t(`turn.${kind}`, { count: tally[kind] }));
  }
  if (tally.asked.length) parts.push(t('turn.ask', { names: tally.asked.map(name).join(', ') }));
  if (tally.proposals) parts.push(t('turn.propose', { count: tally.proposals }));
  return parts;
}

/** Viết hoa chữ đầu (câu tóm tắt đứng đầu dòng). */
export function capitalize(text: string): string {
  return text ? text.charAt(0).toLocaleUpperCase() + text.slice(1) : text;
}

/** Hạ chữ đầu (vế đứng sau tên agent trong dải "đang làm"). */
export function lowerFirst(text: string): string {
  return text ? text.charAt(0).toLocaleLowerCase() + text.slice(1) : text;
}

/** Câu tóm tắt lượt đã xong: "Đã giao 1 việc cho A02 · tra 1 tài liệu" (rỗng khi không có việc gì). */
export function doneSummary(tally: ActionTally, t: TFunction, name: (ref: string) => string): string {
  const parts = tallyParts(tally, t, name);
  if (!parts.length) return '';
  return capitalize(t('turn.donePrefix', { text: parts.join(' · ') }));
}

/** Việc đang làm theo lời thường: "tra tài liệu", "đọc dữ liệu", "chạy phép tính", "suy nghĩ". */
export function activityPhrase(item: RunActivityItem | undefined, t: TFunction): string {
  const kind = item ? actionOf(item) : null;
  return t(`turn.activity.${kind ?? 'thinking'}`);
}

/** Việc cụ thể đang làm ("đọc dữ liệu", "tra tài liệu"…); bước model ("suy nghĩ") thì rỗng — đứng sau "đang làm" chỉ
 * lặp ý (user bỏ 07/10). */
export function doingPhrase(item: RunActivityItem | undefined, t: TFunction): string {
  const kind = item ? actionOf(item) : null;
  return kind ? t(`turn.activity.${kind}`) : '';
}

/** Thời lượng theo phút cho người vận hành: "dưới 1 phút", "4 phút", "1 giờ 5 phút", "3 ngày". */
export function formatMinutes(ms: number, t: TFunction): string {
  if (!Number.isFinite(ms) || ms < 0) return '';
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return t('turn.underMinute');
  if (minutes < 60) return t('turn.minutes', { count: minutes });
  if (minutes >= 24 * 60) return t('turn.days', { count: Math.floor(minutes / (24 * 60)) });
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? t('turn.hoursMinutes', { hours, minutes: rest }) : t('turn.hours', { count: hours });
}

/** Câu đầu của một đoạn chữ (kết quả của agent con cho dòng "Báo cáo xong: …"), tối đa `max` ký tự. */
export function firstSentence(text: string | null | undefined, max = 140): string {
  const clean = (text ?? '').replace(/[#*_`>|]/g, ' ').replace(/\s+/g, ' ').trim();
  if (!clean) return '';
  const match = /^(.+?[.!?…])(\s|$)/.exec(clean);
  const sentence = match ? match[1] : clean;
  return sentence.length > max ? `${sentence.slice(0, max - 1).trimEnd()}…` : sentence;
}
