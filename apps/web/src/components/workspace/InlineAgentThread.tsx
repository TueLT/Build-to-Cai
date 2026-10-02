/**
 * Trao đổi giữa agent ngay trong hội thoại chính (Spec 037, Spec 040). Mỗi lần agent giao việc là một chip "A đã thêm B
 * vào cuộc trò chuyện" kèm trạng thái và đang ở chỗ ai; thu gọn mặc định (Spec 040: nội dung trao đổi nằm sau một nút
 * mở). Mở ra thì đọc đoạn chat A ↔ B tại chỗ (chỉ tải khi mở); việc B giao tiếp là chip lồng, mở được. Trang trao đổi
 * riêng vẫn còn ("Mở toàn trang") cho các bước và sandbox của B.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { ChevronDown, UserPlus } from 'lucide';
import { ThreadHolder, ThreadStatusBadge } from './AgentThreads';
import { ThreadItem, useAgentThread } from './AgentThreadView';
import { useRefDisplay } from './identityDisplay';

type OpenThread = (conversationId: string, threadId: string) => void;

export function InlineAgentThread({ thread, threadsById, viewer, expanded, onToggle, onOpenThread }: {
  thread: AgentThreadSummary;
  /** Mọi trao đổi của hội thoại (kể cả lồng), để chip lồng có trạng thái. */
  threadsById: ReadonlyMap<string, AgentThreadSummary>;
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
      <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={onToggle}
          data-testid="agent-join-chip"
          className="group inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--card)] px-2.5 py-1 text-xs text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)]"
        >
          <MorphIcon icon={UserPlus} size={13} className="flex-none" />
          <span className="min-w-0 truncate" title={thread.objective_preview}>{t('threads.joined', names)}</span>
          <ThreadStatusBadge status={thread.status} />
          <MorphIcon
            icon={ChevronDown}
            size={13}
            className={`flex-none opacity-60 transition-transform group-hover:opacity-100 ${expanded ? '' : '-rotate-90'}`}
          />
        </button>
        <ThreadHolder thread={thread} viewer={viewer} className="min-w-0 text-[11px]" />
      </div>
      {expanded && <InlineThreadBody thread={thread} threadsById={threadsById} viewer={viewer} onOpenThread={onOpenThread} />}
    </section>
  );
}

function InlineThreadBody({ thread, threadsById, viewer, onOpenThread }: {
  thread: AgentThreadSummary;
  threadsById: ReadonlyMap<string, AgentThreadSummary>;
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
      className="ml-3 mt-2 flex flex-col gap-3 border-l border-[var(--border)] pl-4">
      {!detail && resource.loading && <ApiLoading label={t('threads.loading')} />}
      {detail?.items.map((item) => {
        const sub = item.kind === 'delegation' && item.sub_thread_id ? threadsById.get(item.sub_thread_id) : undefined;
        if (sub) {
          return (
            <InlineAgentThread key={item.item_id} thread={sub} threadsById={threadsById} viewer={viewer}
              expanded={openSubs.has(sub.thread_id)} onToggle={() => toggleSub(sub.thread_id)} onOpenThread={onOpenThread} />
          );
        }
        return (
          <ThreadItem key={item.item_id} item={item} fromRef={detail.from_agent_ref} devUser={viewer} name={name}
            onOpenSubThread={(threadId) => openFull?.(threadId)} />
        );
      })}
      {resource.error && <ApiErrorBanner error={resource.error} onRetry={resource.reload} />}
      {openFull && (
        <button type="button" className="self-start text-[11px] text-[var(--blue)] underline-offset-2 hover:underline"
          onClick={() => openFull(thread.thread_id)}>
          {t('threads.openFull')} →
        </button>
      )}
    </div>
  );
}
