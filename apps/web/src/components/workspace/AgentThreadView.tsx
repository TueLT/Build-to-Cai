/**
 * Trang trao đổi giữa agent (Spec 037), `/conversations/<id>/threads/<thread>`: bản ghi chỉ xem giữa agent giao việc và
 * agent nhận việc — việc giao, câu hỏi/duyệt (đã gửi ở hội thoại chính) và câu người trả lời, việc giao tiếp (trỏ trao đổi
 * con), kết quả hoặc lỗi. Không có khung soạn tin. Cập nhật theo stream (đọc lại khi có event; dòng hoạt động của cây run
 * cũng báo), stream lỗi thì polling.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { getAgentThread, getRun, POLL_INTERVAL_MS, type AgentThreadItem, type RunView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { ArrowLeft, Eye } from 'lucide';
import { MessageAttachments } from './FileAttachments';
import { MessageSources } from './MessageSources';
import { MessageDetails } from './MessageDetails';
import { RunTimeline } from './RunTimeline';
import { SandboxPanel } from './SandboxPanel';
import { markThreadSeen, ThreadHolder, ThreadStatusBadge } from './AgentThreads';
import { RefAvatar, useRefDisplay } from './identityDisplay';
import { AgentRefAvatar } from './AgentAvatar';
import { Markdown } from '../common/Markdown';

const BUBBLE = 'whitespace-pre-wrap break-words rounded-[18px] px-4 py-2.5 text-sm leading-6';

/** Đọc một trao đổi và giữ cập nhật theo stream (stream lỗi thì polling); đánh dấu đã xem khi có dữ liệu mới. */
export function useAgentThread(conversationId: string, threadId: string, devUser: string) {
  const stream = useStreamUpdates();
  const [activityTick, setActivityTick] = React.useState(0);
  const resource = useApiResource(
    (signal) => getAgentThread(conversationId, threadId, { devUser, signal }),
    [conversationId, threadId, devUser, stream.revision, activityTick],
    stream.status === 'fallback' ? POLL_INTERVAL_MS : undefined,
  );
  const thread = resource.data;
  const rootRunId = thread?.root_run_id;
  // Bước mới trong cây run (Spec 025) không tăng revision: đọc lại trao đổi khi cây của nó có thay đổi.
  React.useEffect(() => stream.subscribeActivity((signal) => {
    if (signal.kind === 'changed' && signal.rootRunId === rootRunId) setActivityTick((value) => value + 1);
  }), [stream, rootRunId]);
  React.useEffect(() => {
    if (thread) markThreadSeen(devUser, thread.thread_id, thread.updated_at);
  }, [devUser, thread?.thread_id, thread?.updated_at]);
  return resource;
}

export function AgentThreadView({ conversationId, threadId, devUser, onOpenThread, onOpenConversation }: {
  conversationId: string;
  threadId: string;
  devUser: string;
  onOpenThread: (conversationId: string, threadId: string) => void;
  onOpenConversation: (conversationId: string) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const name = (ref: string) => refDisplay(ref).label;
  const stream = useStreamUpdates();
  const resource = useAgentThread(conversationId, threadId, devUser);
  const thread = resource.data;

  const [stepsOpen, setStepsOpen] = React.useState(false);
  // Run con: các bước (khi mở) và lần chạy code trong sandbox của agent con (Spec 040: không còn ở hội thoại chính).
  const childRun = useApiResource<RunView | null>(
    (signal) => (thread?.child_run_id ? getRun(thread.child_run_id, { devUser, signal }) : Promise.resolve(null)),
    [thread?.child_run_id, devUser, stream.revision],
  );

  if (!thread) {
    return (
      <div className="mx-auto max-w-3xl py-6">
        {resource.loading && <ApiLoading label={t('threads.loading')} />}
        {resource.error && <ApiErrorBanner error={resource.error} onRetry={resource.reload} />}
      </div>
    );
  }

  const from = name(thread.from_agent_ref);
  const to = name(thread.to_agent_ref);
  return (
    <div className="mx-auto flex h-[calc(100vh-var(--topbar-height)-1.5rem)] max-w-3xl flex-col" aria-label={t('threads.region')}>
      <header className="flex flex-wrap items-center gap-2 pb-2">
        <button type="button" className="btn ghost !h-7 text-xs" onClick={() => onOpenConversation(conversationId)}>
          <MorphIcon icon={ArrowLeft} size={12} /> {t('threads.backToConversation')}
        </button>
        {thread.parent_thread_id && (
          <button type="button" className="btn ghost !h-7 text-xs" onClick={() => onOpenThread(conversationId, thread.parent_thread_id!)}>
            {t('threads.parentThread')}
          </button>
        )}
        <h2 className="min-w-0 flex-1 truncate text-sm font-semibold text-[var(--foreground)]">
          {t('threads.title', { from, to })}
        </h2>
        <ThreadStatusBadge status={thread.status} />
        <ThreadHolder thread={thread} viewer={devUser} className="!text-xs" />
      </header>
      <div role="note" className="mb-3 flex items-start gap-2 rounded-lg border border-[var(--border)] bg-[var(--secondary)] px-3 py-2 text-xs text-[var(--muted-foreground)]">
        <MorphIcon icon={Eye} size={14} className="mt-0.5 flex-none" />
        <span><strong className="text-[var(--foreground)]">{t('threads.readOnly')}</strong> · {t('threads.readOnlyHint')}</span>
      </div>

      <div role="log" aria-label={t('threads.region')} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto pb-4">
        {thread.items.map((item) => (
          <ThreadItem key={item.item_id} item={item} fromRef={thread.from_agent_ref} devUser={devUser}
            name={name} onOpenSubThread={(id) => onOpenThread(conversationId, id)}
            onOpenMain={() => onOpenConversation(conversationId)} />
        ))}
        {resource.error && <ApiErrorBanner error={resource.error} onRetry={resource.reload} />}
        {childRun.data?.has_sandbox && <SandboxPanel run={childRun.data} devUser={devUser} />}
        {thread.child_run_id && (
          <div className="space-y-2">
            <button type="button" className="btn ghost !h-7 text-xs" aria-expanded={stepsOpen} onClick={() => setStepsOpen((value) => !value)}>
              {stepsOpen ? t('threads.hideSteps') : t('threads.showSteps', { name: to })}
            </button>
            {stepsOpen && childRun.data && (
              <RunTimeline rootRun={childRun.data} runs={{ [childRun.data.run_id]: childRun.data }} devUser={devUser} />
            )}
            {stepsOpen && childRun.error && <ApiErrorBanner error={childRun.error} onRetry={childRun.reload} />}
          </div>
        )}
      </div>
    </div>
  );
}

/** Một mục của trao đổi. `onOpenMain` bỏ trống khi đang hiện ngay trong hội thoại chính (không cần link về đó).
 *  `compact`: dạng gọn trong khối hoạt động của hội thoại chính — avatar + tên + động từ, nội dung markdown, không bong bóng. */
export function ThreadItem({ item, fromRef, devUser, name, onOpenSubThread, onOpenMain, compact = false }: {
  item: AgentThreadItem;
  fromRef: string;
  devUser: string;
  name: (ref: string) => string;
  onOpenSubThread: (threadId: string) => void;
  onOpenMain?: () => void;
  compact?: boolean;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const author = name(item.author_ref);
  if (compact && item.kind !== 'delegation' && item.kind !== 'human_task') {
    const verb = item.kind === 'handoff'
      ? t('threads.verb.handoff', { to: name(item.to_agent_ref ?? '') })
      : t(`threads.verb.${item.kind}`);
    const isPerson = refDisplay(item.author_ref).kind === 'user';
    return (
      <article data-testid="thread-item" data-kind={item.kind} aria-label={`${author} ${verb}`} className="flex min-w-0 flex-col gap-1">
        <div className="flex min-w-0 items-center gap-2 text-xs text-[var(--muted-foreground)]">
          {isPerson ? <RefAvatar refId={item.author_ref} size="tiny" /> : <AgentRefAvatar agentRef={item.author_ref} size={16} />}
          <span className="flex-none font-medium text-[var(--foreground)]">{author}</span>
          <span className={`min-w-0 truncate ${item.kind === 'failure' ? 'text-[var(--red)]' : ''}`}>{verb}</span>
        </div>
        {item.text && (
          <Markdown className={`pl-6 text-[13px] leading-relaxed ${item.kind === 'failure' ? 'text-[var(--red)]' : 'text-[var(--foreground)]'}`}>
            {item.text}
          </Markdown>
        )}
        <div className="pl-6">
          <MessageAttachments attachments={item.attachments} devUser={devUser} />
          {/* Spec 054 §4: kết quả/phiếu có report → "Chi tiết & nguồn" (observation, giả thuyết, giới hạn, nguồn). */}
          {item.report ? <MessageDetails report={item.report} sources={item.source_refs ?? []} devUser={devUser} />
            : <MessageSources sources={item.source_refs ?? []} devUser={devUser} />}
        </div>
      </article>
    );
  }
  if (item.kind === 'delegation' || item.kind === 'human_task') {
    return (
      <div data-testid="thread-item" data-kind={item.kind} className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed border-[var(--border)] px-3 py-2 text-xs">
        <span className="font-medium text-[var(--foreground)]">
          {t(item.kind === 'delegation' ? 'threads.item.delegation' : 'threads.item.humanTask',
            { from: author, to: name(item.to_agent_ref ?? '') })}
        </span>
        {item.text && <span className="min-w-0 flex-1 truncate text-[var(--muted-foreground)]" title={item.text}>{item.text}</span>}
        {item.sub_thread_id && (
          <button type="button" className="flex-none text-[var(--blue)] hover:underline" onClick={() => onOpenSubThread(item.sub_thread_id!)}>
            {t('threads.open')} →
          </button>
        )}
      </div>
    );
  }
  if (item.kind === 'failure') {
    return (
      <div data-testid="thread-item" data-kind={item.kind} role="status" className="rounded-lg border border-[var(--red)]/30 px-3 py-2 text-xs text-[var(--red)]">
        {t('threads.item.failure', { name: author })}{item.text ? `: ${item.text}` : ''}
        {item.failure_code ? ` (${item.failure_code})` : ''}
      </div>
    );
  }
  // Agent giao việc ở bên phải, agent nhận việc và người trả lời ở bên trái.
  const outgoing = item.author_ref === fromRef && item.kind === 'handoff';
  const label = item.kind === 'handoff'
    ? t('threads.item.handoff', { from: author, to: name(item.to_agent_ref ?? '') })
    : t(`threads.item.${item.kind}`, { name: author });
  const fill = item.kind === 'reply'
    ? 'border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)]'
    : outgoing ? 'rounded-br-md bg-[var(--sidebar-accent)] text-[var(--foreground)]'
      : 'rounded-bl-md bg-[var(--secondary)] text-[var(--foreground)]';
  return (
    <article data-testid="thread-item" data-kind={item.kind} className={outgoing ? 'flex justify-end' : 'flex justify-start'}
      aria-label={label}>
      <div className={`flex min-w-0 max-w-[80%] flex-col gap-1 ${outgoing ? 'items-end' : 'items-start'}`}>
        <div className="flex flex-wrap items-center gap-x-2 px-1 text-[10px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
          <span>{label}</span>
          {item.in_main_conversation && onOpenMain && (
            <button type="button" className="normal-case font-normal text-[var(--blue)] hover:underline" onClick={onOpenMain}>
              {t('threads.item.inMain')}
            </button>
          )}
        </div>
        {item.text && <div className={`${BUBBLE} ${fill}`}>{item.text}</div>}
        <MessageAttachments attachments={item.attachments} devUser={devUser} align={outgoing ? 'end' : undefined} />
        {item.report ? <MessageDetails report={item.report} sources={item.source_refs ?? []} devUser={devUser} />
          : <MessageSources sources={item.source_refs ?? []} devUser={devUser} />}
      </div>
    </article>
  );
}
