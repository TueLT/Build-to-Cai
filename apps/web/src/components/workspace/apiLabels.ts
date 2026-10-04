/**
 * Nhãn tiếng Việt cho enum của contract và ánh xạ sang class màu sẵn có trong styles.css.
 * Chỉ để hiển thị; giá trị gửi/nhận với API luôn giữ nguyên identifier tiếng Anh.
 */

import type {
  EffectStatus,
  ProposalStatus,
  RunStatus,
  TaskStatus,
} from '../../api/client';

/** Class màu có sẵn: running/progress, review, waiting, done, blocked. */
export type StatusTone = 'progress' | 'review' | 'waiting' | 'done' | 'blocked' | 'planned';

/** Map tone sang biến CSS màu tương ứng — dùng cho accent (border-left, dot) ngoài class `.status`. */
export const STATUS_TONE_COLOR_VAR: Record<StatusTone, string> = {
  planned: 'var(--muted-foreground)',
  progress: 'var(--blue)',
  waiting: 'var(--amber)',
  done: 'var(--green)',
  blocked: 'var(--red)',
  review: 'var(--purple)',
};

export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  open: 'Chờ nhận',
  in_progress: 'Đang chạy',
  waiting: 'Đang chờ',
  completed: 'Hoàn tất',
  failed: 'Thất bại',
  cancelled: 'Đã hủy',
};

export const TASK_STATUS_TONE: Record<TaskStatus, StatusTone> = {
  open: 'planned',
  in_progress: 'progress',
  waiting: 'waiting',
  completed: 'done',
  failed: 'blocked',
  cancelled: 'blocked',
};

/** Map tone sang class màu của `.badge` (styles.css) để hiển thị status dạng pill kiểu Jira. */
export const STATUS_TONE_BADGE_CLASS: Record<StatusTone, string> = {
  planned: '',
  progress: 'blue',
  waiting: 'amber',
  done: 'green',
  blocked: 'red',
  review: 'purple',
};

// Nhãn trạng thái run và lý do chờ: i18n `labels.runStatus.*`, `labels.waitReason.*`.

export const RUN_STATUS_TONE: Record<RunStatus, StatusTone> = {
  queued: 'planned',
  running: 'progress',
  waiting_children: 'progress',
  waiting_human: 'waiting',
  waiting_parent: 'progress',
  succeeded: 'done',
  failed: 'blocked',
  cancelled: 'blocked',
};

export const PROPOSAL_STATUS_LABEL: Record<ProposalStatus, string> = {
  pending: 'Chờ duyệt',
  approved: 'Đã duyệt',
  rejected: 'Đã từ chối',
  superseded: 'Đã bị thay thế',
};

export const HANDOFF_STATUS_LABEL: Record<EffectStatus, string> = {
  pending: 'Đang chuyển việc',
  waiting_access: 'Chờ cấp quyền',
  succeeded: 'Đã chuyển việc',
  failed: 'Chuyển việc thất bại',
  // Effect gọi tool ghi (Spec 022).
  executing: 'Đang gọi tool',
  unconfirmed: 'Chưa xác nhận kết quả',
};

export const HANDOFF_STATUS_TONE: Record<EffectStatus, StatusTone> = {
  pending: 'progress',
  waiting_access: 'waiting',
  succeeded: 'done',
  failed: 'blocked',
  executing: 'progress',
  unconfirmed: 'waiting',
};

/** Nhãn trạng thái của effect gọi tool ghi (Spec 022): không phải "chuyển việc". */
export const TOOL_EFFECT_STATUS_LABEL: Record<EffectStatus, string> = {
  pending: 'Chờ gọi tool',
  waiting_access: 'Chờ cấp quyền dùng tool',
  succeeded: 'Tool đã chạy xong',
  failed: 'Gọi tool thất bại',
  executing: 'Đang gọi tool',
  unconfirmed: 'Chưa xác nhận kết quả',
};

/** Trạng thái request trong queue (backend: queued/active/finished/cancelled/failed). */
export function requestStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    queued: 'Đã xếp hàng',
    active: 'Đang xử lý',
    finished: 'Đã xử lý xong',
    cancelled: 'Đã hủy',
    failed: 'Không hoàn tất',
  };
  return labels[status] ?? status;
}

export const TERMINAL_REQUEST_STATUSES = ['finished', 'cancelled', 'failed'];
export const TERMINAL_RUN_STATUSES: RunStatus[] = ['succeeded', 'failed', 'cancelled'];
