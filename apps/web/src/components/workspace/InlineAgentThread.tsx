/**
 * Trao đổi giữa agent ngay trong hội thoại chính (Spec 037, Spec 040), nằm trong khối hoạt động của request. Mỗi lần
 * agent giao việc là một dòng thu gọn: agent nhận, việc được giao, đang ở chỗ ai. Lần đầu một agent vào hội thoại có
 * thêm dòng "A đã thêm B vào cuộc trò chuyện" (như thêm người vào nhóm chat). Mở ra thì đọc đoạn chat A ↔ B tại chỗ
 * (chỉ tải khi mở); việc B giao tiếp là dòng lồng, mở được. Con người chỉ xem; câu hỏi/phiếu duyệt nằm ở hội thoại
 * chính. Trang trao đổi riêng vẫn còn ("Mở toàn trang") cho các bước và sandbox của B.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { Check, ChevronDown, UserPlus, X } from 'lucide';
import { useHolderLabel } from './AgentThreads';
import { ThreadItem, useAgentThread } from './AgentThreadView';
import { useRefDisplay } from './identityDisplay';
import { AgentRefAvatar } from './AgentAvatar';
import { firstSentence } from './runTree';

type OpenThread = (conversationId: string, threadId: string) => void;

/** Lần đầu mỗi agent được thêm vào hội thoại (theo thời điểm giao việc): chỉ các trao đổi này có dòng "đã thêm". */
export function firstJoinThreadIds(threads: AgentThreadSummary[]): ReadonlySet<string> {
  const seen = new Set<string>();
  const first = new Set<string>();
  for (const thread of [...threads].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at))) {
    if (seen.has(thread.to_agent_ref)) continue;
    seen.add(thread.to_agent_ref);
    first.add(thread.thread_id);
  }
  return first;
}

/** Trạng thái của trao đổi theo người đang giữ việc: "chờ bạn trả lời" nổi bật, chờ người khác thì chữ thường. */
function ThreadState({ thread, viewer }: { thread: AgentThreadSummary; viewer: string }) {
  const label = useHolderLabel(viewer)(thread);
  const mine = thread.status === 'waiting_human' && thread.with_ref === viewer;
  const icon = thread.status === 'working'
    ? <span aria-hidden="true" className="h-3 w-3 flex-none animate-spin rounded-full border-[1.5px] border-[var(--blue)] border-t-transparent" />
    : thread.status === 'done' ? <MorphIcon icon={Check} size={13} className="flex-none text-[var(--green)]" />
    : thread.status === 'failed' ? <MorphIcon icon={X} size={13} className="flex-none text-[var(--red)]" />
    : <span aria-hidden="true" className={`h-[7px] w-[7px] flex-none rounded-full ${mine ? 'bg-[var(--amber)]' : 'border-[1.5px] border-[var(--amber)]'}`} />;
  const tone = mine ? 'font-medium text-[var(--amber)]'
    : thread.status === 'working' ? 'text-[var(--blue)]'
    : thread.status === 'failed' ? 'text-[var(--red)]'
    : thread.status === 'waiting_human' ? 'text-[var(--foreground)]'
    : 'text-[var(--muted-foreground)]';
  return (
    <span data-testid="thread-holder" className={`flex min-w-0 max-w-[45%] flex-none items-center gap-1.5 pr-1 text-xs ${tone}`}>
      {icon}<span className="truncate">{label}</span>
    </span>
  );
}

export function InlineAgentThread({ thread, threadsById, firstJoins, viewer, expanded, onToggle, onOpenThread }: {
  thread: AgentThreadSummary;
  /** Mọi trao đổi của hội thoại (kể cả lồng), để dòng lồng có trạng thái. */
  threadsById: ReadonlyMap<string, AgentThreadSummary>;
  /** Trao đổi là lần đầu agent nhận được thêm vào hội thoại (`firstJoinThreadIds`). */
  firstJoins: ReadonlySet<string>;
  viewer: string;
  expanded: boolean;
  onToggle: () => void;
  onOpenThread?: OpenThread;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const names = { from: refDisplay(thread.from_agent_ref).label, to: refDisplay(thread.to_agent_ref).label };
  return (
    <section aria-label={t('threads.inlineRegion', names)} data-testid="agent-thread-inline" className="text-[13px]">
      {firstJoins.has(thread.thread_id) && (
        <p data-testid="agent-joined" className="mb-1 flex items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
          <MorphIcon icon={UserPlus} size={13} className="flex-none" />
          <span>{t('threads.joined', names)}</span>
        </p>
      )}
      <div className="-ml-2 flex min-w-0 items-center gap-2">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={onToggle}
          data-testid="agent-thread-row"
          title={thread.objective_preview}
          className="group flex min-w-0 flex-1 items-center gap-2 rounded-lg px-2 py-1.5 text-left transition-colors hover:bg-[var(--secondary)]"
        >
          <MorphIcon icon={ChevronDown} size={13}
            className={`flex-none text-[var(--muted-foreground)] transition-transform ${expanded ? '' : '-rotate-90'}`} />
          <AgentRefAvatar agentRef={thread.to_agent_ref} size={18} />
          <span className="min-w-0 truncate font-medium text-[var(--foreground)]">{names.to}</span>
          <span className="hidden min-w-0 flex-1 truncate text-[var(--muted-foreground)] sm:inline">{thread.objective_preview}</span>
        </button>
        <ThreadState thread={thread} viewer={viewer} />
      </div>
      {/* Spec 054 §3: việc đã xong có câu đầu của kết quả (vd xác minh tiền đề trước kế hoạch). */}
      {thread.status === 'done' && thread.result_preview && !expanded && (
        <p data-testid="thread-result" className="ml-[27px] truncate text-xs text-[var(--muted-foreground)]">
          → {firstSentence(thread.result_preview)}
        </p>
      )}
      {expanded && (
        <InlineThreadBody thread={thread} threadsById={threadsById} firstJoins={firstJoins} viewer={viewer} onOpenThread={onOpenThread} />
      )}
    </section>
  );
}

function InlineThreadBody({ thread, threadsById, firstJoins, viewer, onOpenThread }: {
  thread: AgentThreadSummary;
  threadsById: ReadonlyMap<string, AgentThreadSummary>;
  firstJoins: ReadonlySet<string>;
  viewer: string;
  onOpenThread?: OpenThread;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const name = (ref: string) => refDisplay(ref).label;
  const resource = useAgentThread(thread.conversation_id, thread.thread_id, viewer);
  const detail = resource.data;
  const [openSubs, setOpenSubs] = React.useState<ReadonlySet<string>>(() => new Set());
  const toggleSub = (threadId: string) => setOpenSubs((current) => {
    const next = new Set(current);
    if (!next.delete(threadId)) next.add(threadId);
    return next;
  });
  const openFull = onOpenThread ? (threadId: string) => onOpenThread(thread.conversation_id, threadId) : undefined;

  return (
    <div role="log" aria-label={t('threads.inlineRegion', { from: name(thread.from_agent_ref), to: name(thread.to_agent_ref) })}
      className="mb-1 ml-[7px] mt-1 flex flex-col gap-3 border-l border-[var(--border)] pl-4">
      {!detail && resource.loading && <ApiLoading label={t('threads.loading')} />}
      {detail?.items.map((item) => {
        const sub = item.kind === 'delegation' && item.sub_thread_id ? threadsById.get(item.sub_thread_id) : undefined;
        if (sub) {
          return (
            <InlineAgentThread key={item.item_id} thread={sub} threadsById={threadsById} firstJoins={firstJoins} viewer={viewer}
              expanded={openSubs.has(sub.thread_id)} onToggle={() => toggleSub(sub.thread_id)} onOpenThread={onOpenThread} />
          );
        }
        return (
          <ThreadItem key={item.item_id} item={item} fromRef={detail.from_agent_ref} devUser={viewer} name={name} compact
            onOpenSubThread={(threadId) => openFull?.(threadId)} />
        );
      })}
      {resource.error && <ApiErrorBanner error={resource.error} onRetry={resource.reload} />}
      {openFull && (
        <button type="button" className="self-start text-xs text-[var(--muted-foreground)] underline decoration-[var(--border)] underline-offset-[3px] hover:text-[var(--foreground)] hover:decoration-current"
          onClick={() => openFull(thread.thread_id)}>
          {t('threads.openFull')}
        </button>
      )}
    </div>
  );
}
