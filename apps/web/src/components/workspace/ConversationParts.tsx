import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { AlertCircle } from 'lucide';
import { formatTime } from '../../lib/locale';
import type { RequestQueueView, RequestView, RunView } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { descendantRuns } from './ActivityBlock';
import { TERMINAL_RUN_STATUSES } from './apiLabels';
import { isProviderWait } from './ProviderStatus';

/**
 * Phần phụ của màn hội thoại (ConversationView): dòng lỗi/xếp hàng của request, nút hủy request đang chờ, các hàm suy
 * trạng thái request của viewer và tiện ích theo trình duyệt (vạch "Tin mới", media query). Tách khỏi ConversationView
 * cho file chính gọn hơn; hành vi giữ nguyên.
 */

const KNOWN_REQUEST_FAILURES = new Set(['attempts_exhausted', 'approval_expired', 'history_too_long', 'usage_cap_reached']);

/** Lỗi/backoff của request: câu hiển thị theo failure_code, next_attempt_at. */
export function RequestNotices({ requests }: { requests: RequestView[] }) {
  const { t } = useTranslation();
  const notices = requests.flatMap((request): { id: string; text: string; tone: 'red' | 'amber' }[] => {
    if (request.status === 'failed') {
      const code = request.failure_code ?? 'unknown';
      const text = KNOWN_REQUEST_FAILURES.has(code)
        ? t(`conversation.requestFailed.${code}`)
        : t('conversation.requestFailed.other', { code });
      return [{ id: request.request_id, text, tone: 'red' }];
    }
    if (request.next_attempt_at && !['finished', 'cancelled'].includes(request.status)) {
      const time = new Date(request.next_attempt_at);
      const label = Number.isNaN(time.getTime()) ? request.next_attempt_at : formatTime(time);
      return [{ id: request.request_id, text: t('conversation.retryAt', { time: label }), tone: 'amber' }];
    }
    return [];
  });
  if (!notices.length) return null;
  return (
    <div className="space-y-2">
      {notices.map((notice) => (
        <div
          key={notice.id}
          role={notice.tone === 'red' ? 'alert' : 'status'}
          className={`flex items-start gap-2 rounded-lg border p-3 text-[length:var(--chat-meta)] ${
            notice.tone === 'red'
              ? 'border-[var(--red)]/30 text-[var(--red)]'
              : 'border-[var(--amber)]/30 bg-[var(--amber-soft)] text-[var(--foreground)]'
          }`}
        >
          <MorphIcon icon={AlertCircle} size={14} className="mt-0.5 flex-none" />
          <span>{notice.text}</span>
        </div>
      ))}
    </div>
  );
}

/** Cây run (gốc + mọi cấp con) của request; rỗng khi chưa có run. */
export function requestTree(request: RequestView, runs: Record<string, RunView>): RunView[] {
  const root = request.run_id ? runs[request.run_id] : undefined;
  return root ? [root, ...descendantRuns(root, runs).map((item) => item.run)] : [];
}

/** Request active đứng chờ người (Spec 030 B1): run gốc chưa kết thúc, không run nào đang chạy, có run chờ người. */
export function isWaitingRequest(request: RequestView, runs: Record<string, RunView>): boolean {
  const tree = requestTree(request, runs);
  return request.status === 'active' && tree.length > 0 && !TERMINAL_RUN_STATUSES.includes(tree[0].status)
    && !tree.some((run) => run.status === 'running' || run.status === 'queued')
    && tree.some((run) => run.status === 'waiting_human');
}

/** Run chờ `input`/`access` của request active do chính viewer gửi (Spec 030 B3), theo thứ tự request (cũ trước): tin
 * trong khung soạn thành câu trả lời (Spec 062 D10: nhiều việc cùng hỏi → câu hỏi cũ nhất). */
export function replyableWaits(requests: RequestView[], runs: Record<string, RunView>, viewerId: string): RunView[] {
  const waits: RunView[] = [];
  for (const request of requests) {
    if (request.status !== 'active') continue;
    // Spec 055 §6: câu hỏi `ask_member` trong phòng — người được hỏi trả lời được, cùng requester.
    const waiting = requestTree(request, runs).find(
      (run) => run.status === 'waiting_human' && ['input', 'access'].includes(run.wait_reason ?? '')
        && (request.requester_id === viewerId || (run.wait_reason === 'input' && run.wait_addressee === viewerId)));
    if (waiting) waits.push(waiting);
  }
  return waits;
}

/** Spec 045: request active của chính viewer đang chạy (chưa có run, hoặc cây còn run chạy) và chưa có yêu cầu tạm dừng. */
export function runningOwnRequest(requests: RequestView[], runs: Record<string, RunView>, viewerId: string): RequestView | undefined {
  return requests.find((request) => {
    if (request.status !== 'active' || request.requester_id !== viewerId || request.pause_state) return false;
    const tree = requestTree(request, runs);
    // Spec 051: run chờ provider vẫn tính là đang chạy (tạm dừng chuyển nó sang `paused`).
    return tree.length === 0 || tree.some((run) => run.status === 'running' || run.status === 'queued'
      || isProviderWait(run));
  });
}

/** Issue #169: request của chính viewer xếp hàng lại sau lượt lỗi, chờ tới `next_attempt_at` để chạy lại (dòng "sẽ thử lại
 * lúc"). Chưa có run nào chạy nên không tạm dừng được; nút Dừng hủy request. */
export function retryingOwnRequests(requests: RequestView[], viewerId: string): RequestView[] {
  return requests.filter((request) => request.status === 'queued' && request.requester_id === viewerId
    && !!request.next_attempt_at);
}

/** Spec 085: ref của principal hệ thống của org (`system:<org>`) — tác giả của tin mở lượt khi người nhận gửi kết quả việc
 * giao qua effect. */
export function isSystemRef(ref: string | null | undefined): boolean {
  return !!ref && ref.startsWith('system:');
}

/** Spec 045: request active của chính viewer đang dừng (`pausing`) hoặc đã dừng (`paused`). */
export function pausedOwnRequest(requests: RequestView[], viewerId: string): RequestView | undefined {
  return requests.find((request) => request.status === 'active' && request.requester_id === viewerId && !!request.pause_state);
}

/** Spec 029 §2: dòng mờ dưới tin nhắn đang xếp hàng — vì sao chưa chạy, kèm link tới phiếu duyệt/câu hỏi đang chờ. */
export function QueueStatusLine({ queue, onOpenApproval }: {
  queue: RequestQueueView;
  onOpenApproval: (proposalId: string) => void;
}) {
  const { t } = useTranslation();
  const position = queue.position > 1 ? t('conversation.queue.position', { position: queue.position }) : '';
  const reason = !queue.ahead_request_id ? ''
    : queue.ahead_status === 'running' ? t('conversation.queue.running')
      : queue.wait_reason === 'approval'
        ? t(queue.waiting_on_viewer ? 'conversation.queue.approvalYou' : 'conversation.queue.approval')
        : queue.wait_reason === 'input'
          ? t(queue.waiting_on_viewer ? 'conversation.queue.inputYou' : 'conversation.queue.input')
          : queue.wait_reason === 'access' ? t('conversation.queue.access')
            : queue.wait_reason === 'paused' ? t('conversation.queue.paused')
              : t('conversation.queue.humanTask');
  const scrollToQuestion = () => {
    const target = queue.question_message_id ? document.getElementById(`message-${queue.question_message_id}`) : null;
    target?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
  };
  return (
    <div role="status" className="flex flex-wrap items-center gap-x-2 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">
      <span>{t('conversation.queue.label', { position })}{reason ? ` — ${reason}` : ''}</span>
      {queue.proposal_id && (
        <button type="button" className="underline underline-offset-2 hover:text-[var(--foreground)]"
          onClick={() => onOpenApproval(queue.proposal_id!)}>
          {t('conversation.queue.openApproval')}
        </button>
      )}
      {queue.question_message_id && (
        <button type="button" className="underline underline-offset-2 hover:text-[var(--foreground)]" onClick={scrollToQuestion}>
          {t('conversation.queue.openQuestion')}
        </button>
      )}
    </div>
  );
}

/** Spec 030 B1: nút hủy request đang chờ người, xác nhận một bước trước khi hủy. */
export function CancelWaitingControl({ disabled, onConfirm }: { disabled: boolean; onConfirm: () => void }) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  if (!confirming) {
    return (
      <div className="flex">
        <button type="button" className="btn ghost !h-7 text-xs" disabled={disabled} onClick={() => setConfirming(true)}>
          {t('conversation.cancelWaiting.action')}
        </button>
      </div>
    );
  }
  return (
    <div role="group" aria-label={t('conversation.cancelWaiting.action')}
      className="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--border)] p-2 text-xs text-[var(--foreground)]">
      <span>{t('conversation.cancelWaiting.confirm')}</span>
      <button type="button" className="btn primary !h-7 text-xs" disabled={disabled}
        onClick={() => { setConfirming(false); onConfirm(); }}>
        {t('conversation.cancelWaiting.yes')}
      </button>
      <button type="button" className="btn ghost !h-7 text-xs" onClick={() => setConfirming(false)}>
        {t('conversation.cancelWaiting.no')}
      </button>
    </div>
  );
}

/** Lỗi/backoff của request có gì để hiện không (mục hệ thống chỉ chèn khi có). */
export function hasRequestNotice(request: RequestView): boolean {
  return request.status === 'failed'
    || (!!request.next_attempt_at && !['finished', 'cancelled'].includes(request.status));
}


export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(query).matches);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, [query]);
  return matches;
}

/** Đã đọc tới tin nào (sequence) của hội thoại, theo trình duyệt: vạch "Tin mới" ở lần mở sau. Không có API "đã đọc"
 * nên chỉ là tiện ích theo máy; lỗi storage (chế độ riêng tư…) thì không có vạch. */
export const SEEN_KEY = 'cai.chat.seen';

export function readSeen(key: string | null): number | null {
  if (!key) return null;
  try {
    const raw = window.localStorage.getItem(key);
    const value = raw === null ? NaN : Number(raw);
    return Number.isFinite(value) ? value : null;
  } catch {
    return null;
  }
}

export function writeSeen(key: string, sequence: number): void {
  try {
    if ((readSeen(key) ?? -1) < sequence) window.localStorage.setItem(key, String(sequence));
  } catch { /* chỉ là tiện ích hiển thị */ }
}
