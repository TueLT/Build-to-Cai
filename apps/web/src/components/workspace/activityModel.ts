import {
  cancelRequest, cancelWaitingRequest, stopRun, type ActivityWorkItem, type CallOptions,
} from '../../api/client';

export type ActivityState = ActivityWorkItem['state'];

/** Spec 166: số dòng Đã xong mỗi lần tải; API trả tối đa 100 (CAI_PAGE_MAX_LIMIT), việc cũ hơn xem trong hội thoại. */
export const COMPLETED_STEP = 20;
export const COMPLETED_MAX = 100;

export const STATE_BADGE: Record<ActivityState, string> = {
  queued: '', working: 'info', waiting_you: 'amber', paused: '', finished: 'green', failed: 'red', cancelled: '',
};

/** Dừng một việc bằng route sẵn có theo `stop` do server tính (Spec 166 §1); null = không dừng được. */
export function stopWork(item: ActivityWorkItem, options: CallOptions): Promise<unknown> | null {
  if (item.stop === 'cancel') return cancelRequest(item.request_id, item.version, options);
  if (item.stop === 'cancel_waiting') return cancelWaitingRequest(item.request_id, item.version, options);
  if (item.stop === 'stop_run' && item.run_id) return stopRun(item.run_id, options);
  return null;
}

/** Thời điểm hiện trên dòng: đang làm theo lúc bắt đầu (chưa bắt đầu thì lúc gửi), đã xong theo lúc xong. */
export function workTime(item: ActivityWorkItem): { key: 'queuedAt' | 'startedAt' | 'finishedAt'; value: string } {
  if (item.finished_at) return { key: 'finishedAt', value: item.finished_at };
  if (item.started_at && item.state !== 'queued') return { key: 'startedAt', value: item.started_at };
  return { key: 'queuedAt', value: item.created_at };
}

/** Tiêu đề dòng: tên hội thoại nếu có, không thì đoạn đầu của việc. */
export function workTitle(item: ActivityWorkItem): string {
  return item.conversation_title?.trim() || item.text || item.request_id;
}
