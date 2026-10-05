/**
 * Trao đổi giữa agent (Spec 037): phần dùng chung cho sidebar, thẻ giao việc trong hội thoại chính và trang trao đổi.
 *
 * Một trao đổi = một lần agent giao việc cho agent khác (assignment). Con người chỉ xem; câu hỏi/phiếu duyệt của agent
 * con vẫn ở hội thoại chính. Đánh dấu "có cập nhật" chỉ là tiện ích theo trình duyệt (localStorage, lỗi thì bỏ qua).
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { listAgentThreads, type AgentThreadStatus, type AgentThreadSummary } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { useRefDisplay } from './identityDisplay';

export function threadPath(conversationId: string, threadId: string): string {
  return `/conversations/${encodeURIComponent(conversationId)}/threads/${encodeURIComponent(threadId)}`;
}

/** `/conversations/<id>/threads/<thread>` → id trao đổi; route khác → null. */
export function threadIdFromPath(pathname: string): string | null {
  const match = /^\/conversations\/[^/]+\/threads\/([^/]+)/.exec(pathname);
  return match ? decodeURIComponent(match[1]) : null;
}

const STATUS_CLASS: Record<AgentThreadStatus, string> = {
  working: 'bg-[var(--blue-soft)] text-[var(--blue)]',
  waiting_human: 'bg-[var(--secondary)] text-[var(--foreground)]',
  waiting_parent: 'bg-[var(--blue-soft)] text-[var(--blue)]',
  done: 'bg-[var(--green-soft)] text-[var(--green)]',
  partial: 'bg-[var(--amber-soft)] text-[var(--foreground)]',
  failed: 'bg-[var(--red-soft)] text-[var(--red)]',
};

export function ThreadStatusBadge({ status }: { status: AgentThreadStatus }) {
  const { t } = useTranslation();
  return (
    <span data-testid="thread-status" className={`flex-none rounded-full px-1.5 py-px text-[10px] font-medium ${STATUS_CLASS[status]}`}>
      {t(`threads.status.${status}`)}
    </span>
  );
}

/**
 * Trao đổi "đang ở chỗ ai" (Q37.2), từ `with_state`/`with_ref` do API suy ra: "A02 đang làm", "chờ bạn trả lời",
 * "chờ A01 tổng hợp", "xong"… `viewer` là danh tính đang xem (để nói "bạn").
 */
export function useHolderLabel(viewer: string): (thread: AgentThreadSummary) => string {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  return React.useCallback((thread) => {
    const ref = thread.with_ref ?? null;
    const name = ref ? refDisplay(ref).label : '';
    switch (thread.with_state) {
      case 'answer': return ref === viewer ? t('threads.with.answerYou') : t('threads.with.answer', { name });
      case 'approval':
        if (ref === viewer) return t('threads.with.approvalYou');
        return ref ? t('threads.with.approval', { name }) : t('threads.with.approvalAnyone');
      case 'done': return t('threads.with.done');
      case 'stopped': return t('threads.with.stopped');
      default: return t(`threads.with.${thread.with_state}`, { name });
    }
  }, [t, refDisplay, viewer]);
}

export function ThreadHolder({ thread, viewer, className = '' }: {
  thread: AgentThreadSummary;
  viewer: string;
  className?: string;
}) {
  const label = useHolderLabel(viewer)(thread);
  return <span data-testid="thread-holder" className={`truncate text-[10px] text-[var(--muted-foreground)] ${className}`}>{label}</span>;
}

// --- Đã xem tới đâu (theo trình duyệt) ---

const SEEN_KEY = 'cai.agentThreads.seen';

function readSeen(viewer: string): Record<string, string> {
  try {
    const raw = window.localStorage.getItem(`${SEEN_KEY}.${viewer}`);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === 'object' ? parsed as Record<string, string> : {};
  } catch {
    return {};
  }
}

/** Ghi lần cập nhật đã xem của trao đổi; lỗi storage (chế độ riêng tư…) thì bỏ qua. */
export function markThreadSeen(viewer: string, threadId: string, updatedAt: string): void {
  try {
    const seen = readSeen(viewer);
    if (seen[threadId] === updatedAt) return;
    seen[threadId] = updatedAt;
    window.localStorage.setItem(`${SEEN_KEY}.${viewer}`, JSON.stringify(seen));
    window.dispatchEvent(new Event(SEEN_KEY));
  } catch { /* chỉ là tiện ích hiển thị */ }
}

/** Trao đổi có thay đổi sau lần xem cuối (chưa xem lần nào cũng tính là mới). */
export function useThreadUnseen(viewer: string): (thread: AgentThreadSummary) => boolean {
  const [seen, setSeen] = React.useState(() => readSeen(viewer));
  React.useEffect(() => {
    const refresh = () => setSeen(readSeen(viewer));
    refresh();
    window.addEventListener(SEEN_KEY, refresh);
    return () => window.removeEventListener(SEEN_KEY, refresh);
  }, [viewer]);
  return React.useCallback((thread) => seen[thread.thread_id] !== thread.updated_at, [seen]);
}

/** Thứ tự cây: mỗi trao đổi kèm các trao đổi con ngay dưới (theo `parent_thread_id`). */
export function threadTree(threads: AgentThreadSummary[]): AgentThreadSummary[] {
  const ids = new Set(threads.map((thread) => thread.thread_id));
  const children = new Map<string | null, AgentThreadSummary[]>();
  for (const thread of threads) {
    const parent = thread.parent_thread_id && ids.has(thread.parent_thread_id) ? thread.parent_thread_id : null;
    children.set(parent, [...(children.get(parent) ?? []), thread]);
  }
  const ordered: AgentThreadSummary[] = [];
  const visit = (parent: string | null, seen: Set<string>) => {
    for (const thread of children.get(parent) ?? []) {
      if (seen.has(thread.thread_id)) continue;
      ordered.push(thread);
      visit(thread.thread_id, new Set(seen).add(thread.thread_id));
    }
  };
  visit(null, new Set());
  return ordered;
}

/** Sidebar: các trao đổi giữa agent của một hội thoại, lồng theo cấp; tải khi mở, đọc lại theo stream. */
export function SidebarThreadList({ conversationId, viewer, activeThreadId, onOpenThread }: {
  conversationId: string;
  viewer: string;
  activeThreadId?: string | null;
  onOpenThread: (conversationId: string, threadId: string) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const stream = useStreamUpdates();
  const resource = useApiResource(
    (signal) => listAgentThreads(conversationId, { devUser: viewer, signal }),
    [conversationId, viewer, stream.revision],
  );
  const unseen = useThreadUnseen(viewer);
  const threads = threadTree(resource.data?.items ?? []);
  if (!threads.length) return null;
  return (
    <ul className="ml-5 border-l border-[var(--border)] pl-1.5" aria-label={t('threads.region')}>
      {threads.map((thread) => {
        const active = thread.thread_id === activeThreadId;
        const label = t('threads.sidebarLabel', {
          from: refDisplay(thread.from_agent_ref).label, to: refDisplay(thread.to_agent_ref).label,
        });
        return (
          <li key={thread.thread_id} style={{ paddingLeft: thread.depth * 10 }}>
            <button
              type="button"
              aria-current={active ? 'page' : undefined}
              onClick={() => onOpenThread(conversationId, thread.thread_id)}
              title={thread.objective_preview}
              className={`conversation !py-1 text-[11px] ${active ? 'active' : ''}`}
            >
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="title truncate">{label}</span>
                <ThreadHolder thread={thread} viewer={viewer} />
              </span>
              {!active && unseen(thread) && (
                <span role="img" aria-label={t('threads.updated')} className="h-1.5 w-1.5 flex-none rounded-full bg-[var(--blue)]" />
              )}
              <ThreadStatusBadge status={thread.status} />
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/** Thẻ giao việc trong hội thoại chính: "A01 giao việc cho A02 → Xem trao đổi", kèm trạng thái sống. */
export function HandoffCard({ thread, viewer, onOpenThread }: {
  thread: AgentThreadSummary;
  viewer: string;
  onOpenThread: (conversationId: string, threadId: string) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  return (
    <div className="flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 text-xs" data-testid="handoff-card">
      {/* Spec 042: việc giao theo kế hoạch đã duyệt ghi bước của kế hoạch. */}
      {thread.plan_step && (
        <span className="max-w-[45%] flex-none truncate rounded bg-[var(--secondary)] px-1 text-[10px] text-[var(--muted-foreground)]"
          data-testid="handoff-plan-step" title={thread.plan_step.title}>
          {t('plan.handoffStep', { number: thread.plan_step.number, title: thread.plan_step.title })}
        </span>
      )}
      <span className="min-w-0 truncate text-[var(--foreground)]" title={thread.objective_preview}>
        {t('threads.handoff', { from: refDisplay(thread.from_agent_ref).label, to: refDisplay(thread.to_agent_ref).label })}
      </span>
      <ThreadStatusBadge status={thread.status} />
      <ThreadHolder thread={thread} viewer={viewer} className="min-w-0 text-[11px]" />
      <button
        type="button"
        className="flex-none text-[var(--blue)] underline-offset-2 hover:underline"
        onClick={() => onOpenThread(thread.conversation_id, thread.thread_id)}
      >
        {t('threads.open')} →
      </button>
    </div>
  );
}

/** Bảng "Tiến độ/Đầu ra" (Q37.4): mỗi kết quả của agent con một dòng (agent, trạng thái, trích đoạn) mở trao đổi. */
export function ChildResultRows({ threads, viewer, onOpenThread }: {
  threads: AgentThreadSummary[];
  viewer: string;
  onOpenThread?: (conversationId: string, threadId: string) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  if (!threads.length) return null;
  return (
    <ul className="mb-3 space-y-1" aria-label={t('threads.childResults')}>
      {threads.map((thread) => (
        <li key={thread.thread_id}>
          <button
            type="button"
            disabled={!onOpenThread}
            onClick={() => onOpenThread?.(thread.conversation_id, thread.thread_id)}
            className="flex w-full min-w-0 flex-col gap-0.5 rounded-lg px-1.5 py-1.5 text-left hover:bg-[var(--secondary)]"
          >
            <span className="flex min-w-0 items-center gap-1.5">
              <span className="min-w-0 flex-1 truncate text-xs font-medium text-[var(--foreground)]">
                {refDisplay(thread.to_agent_ref).label}
              </span>
              <ThreadStatusBadge status={thread.status} />
            </span>
            {/* Chưa có kết quả thì không có dòng "Chưa có kết quả" lặp lại: huy hiệu trạng thái đã nói. */}
            {thread.result_preview && (
              <span className="line-clamp-2 text-[11px] text-[var(--muted-foreground)]" data-testid="result-excerpt">
                {thread.result_preview}
              </span>
            )}
            <ThreadHolder thread={thread} viewer={viewer} />
          </button>
        </li>
      ))}
    </ul>
  );
}
