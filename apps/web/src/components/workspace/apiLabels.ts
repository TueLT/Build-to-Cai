/**
 * Nhãn (i18n `labels.*`) cho enum của contract và ánh xạ sang class màu sẵn có trong styles.css.
 * Chỉ để hiển thị; giá trị gửi/nhận với API luôn giữ nguyên identifier tiếng Anh.
 */

import i18n from '../../i18n';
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

export const TASK_STATUSES: TaskStatus[] = ['open', 'in_progress', 'waiting', 'completed', 'failed', 'cancelled'];

export const taskStatusLabel = (status: TaskStatus): string => i18n.t(`labels.taskStatus.${status}`);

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

export const proposalStatusLabel = (status: ProposalStatus): string => i18n.t(`labels.proposalStatus.${status}`);

/** Trạng thái effect: chuyển việc, hoặc gọi tool ghi (Spec 022) khi `toolEffect`. */
export const effectStatusLabel = (status: EffectStatus, toolEffect = false): string =>
  i18n.t(`labels.${toolEffect ? 'toolEffectStatus' : 'handoffStatus'}.${status}`);

export const HANDOFF_STATUS_TONE: Record<EffectStatus, StatusTone> = {
  pending: 'progress',
  waiting_access: 'waiting',
  succeeded: 'done',
  failed: 'blocked',
  executing: 'progress',
  unconfirmed: 'waiting',
};

/** Trạng thái request trong queue (backend: queued/active/finished/cancelled/failed). */
export function requestStatusLabel(status: string): string {
  return i18n.exists(`labels.requestStatus.${status}`) ? i18n.t(`labels.requestStatus.${status}`) : status;
}

export const TERMINAL_REQUEST_STATUSES = ['finished', 'cancelled', 'failed'];
export const TERMINAL_RUN_STATUSES: RunStatus[] = ['succeeded', 'failed', 'cancelled'];
