/**
 * Khung việc của agent (Spec 055 §3; thay trang trao đổi chỉ xem của Spec 037): bên phải trên desktop, toàn trang trên
 * điện thoại và ở route `/conversations/<id>/threads/<thread>`. Như mở transcript của một subagent trong Claude Code:
 * brief (việc được giao), giao bởi ai / cho ai, trạng thái sống, các bước tool của agent con, mọi tin của việc (câu tiến
 * độ, hỏi/đáp, kết quả, lỗi) và việc lồng — mở tiếp trong cùng khung. Cập nhật theo stream (đọc lại khi có event; dòng
 * hoạt động của cây run cũng báo), stream lỗi thì polling.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import {
  getAgentThread, getRun, POLL_INTERVAL_MS, type AgentThreadItem, type AgentThreadSummary, type RunView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { Markdown } from '../common/Markdown';
import { ArrowLeft, CornerDownRight, Maximize2, X } from 'lucide';
import { MessageAttachments } from './FileAttachments';
import { MessageSources } from './MessageSources';
import { MessageDetails } from './MessageDetails';
import { RunTimeline } from './RunTimeline';
import { SandboxPanel } from './SandboxPanel';
import { markThreadSeen, ThreadStatusBadge } from './AgentThreads';
import { RefAvatar, useRefDisplay } from './identityDisplay';
import { AgentRefAvatar } from './AgentAvatar';
import { requesterPalette, RequesterSwatch, type RequesterPalette } from './RequesterChips';
import { TaskStatusLine } from './InlineAgentThread';
import { ContinuesPreviousWork, isParentDialogue, ParentDialogueItem } from './ParentDialogue';

const BUBBLE = 'whitespace-pre-wrap break-words rounded-[18px] px-4 py-2.5 text-sm leading-6';

/** Đọc một việc (trao đổi) và giữ cập nhật theo stream (stream lỗi thì polling); đánh dấu đã xem khi có dữ liệu mới. */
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
  // Bước mới trong cây run (Spec 025) không tăng revision: đọc lại việc khi cây của nó có thay đổi.
  React.useEffect(() => stream.subscribeActivity((signal) => {
    if (signal.kind === 'changed' && signal.rootRunId === rootRunId) setActivityTick((value) => value + 1);
  }), [stream, rootRunId]);
  React.useEffect(() => {
    if (thread) markThreadSeen(devUser, thread.thread_id, thread.updated_at);
  }, [devUser, thread?.thread_id, thread?.updated_at]);
  return resource;
}

/**
 * Khung việc. `page`: toàn trang (route riêng, điện thoại) — có nút về hội thoại thay cho nút đóng. `onOpenThread`: mở
 * việc khác (việc lồng, việc cấp trên) trong cùng khung. `onOpenFull`: mở route toàn trang (chỉ ở dạng khung bên).
 */
export function TaskPanel({ conversationId, threadId, devUser, threads, runs = {}, palette, page = false, controls,
  onClose, onOpenThread, onOpenFull }: {
  conversationId: string;
  threadId: string;
  devUser: string;
  /** Việc của hội thoại (để việc lồng có trạng thái sống); thiếu thì chỉ dùng bản ghi của việc. */
  threads?: AgentThreadSummary[];
  runs?: Record<string, RunView>;
  palette?: RequesterPalette;
  page?: boolean;
  /** Spec 055 §4: Điều hướng/Dừng việc đang mở khi nó đang chạy cho viewer. */
  controls?: (thread: AgentThreadSummary) => React.ReactNode;
  onClose: () => void;
  onOpenThread: (threadId: string) => void;
  onOpenFull?: (threadId: string) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const name = (ref: string) => refDisplay(ref).label;
  const stream = useStreamUpdates();
  const resource = useAgentThread(conversationId, threadId, devUser);
  const thread = resource.data;
  const [stepsOpen, setStepsOpen] = React.useState(false);
  // Run con: các bước (khi mở) và lần chạy code trong sandbox của agent con.
  const childRun = useApiResource<RunView | null>(
    (signal) => (thread?.child_run_id ? getRun(thread.child_run_id, { devUser, signal }) : Promise.resolve(null)),
    [thread?.child_run_id, devUser, stream.revision],
  );
  const threadsById = React.useMemo(() => new Map((threads ?? []).map((item) => [item.thread_id, item])), [threads]);
  const shownPalette = palette ?? requesterPalette([], threads ?? []);

  const shell = page
    ? 'mx-auto flex h-[calc(100dvh-var(--topbar-height)-1.5rem)] w-full max-w-3xl flex-col'
    : 'flex h-full min-h-0 w-full flex-col';
  const closeButton = page ? (
    <button type="button" className="btn ghost !h-7 text-xs" onClick={onClose}>
      <MorphIcon icon={ArrowLeft} size={12} /> {t('threads.backToConversation')}
    </button>
  ) : (
    <button type="button" onClick={onClose} aria-label={t('taskPanel.close')} title={t('taskPanel.close')}
      className="grid h-7 w-7 flex-none place-items-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
      <MorphIcon icon={X} size={15} />
    </button>
  );

  if (!thread) {
    return (
      <section className={shell} aria-label={t('taskPanel.region')}>
        <header className="flex items-center gap-2 border-b border-[var(--border)] px-3 py-2">{closeButton}</header>
        <div className="p-3">
          {resource.loading && <ApiLoading label={t('threads.loading')} />}
          {resource.error && <ApiErrorBanner error={resource.error} onRetry={resource.reload} />}
        </div>
      </section>
    );
  }

  const from = name(thread.from_agent_ref);
  const to = name(thread.to_agent_ref);
  const summary = threadsById.get(thread.thread_id) ?? thread;
  return (
    <section className={shell} aria-label={t('taskPanel.region')} data-testid="task-panel">
      <header className={`flex flex-wrap items-center gap-2 ${page ? 'pb-2' : 'border-b border-[var(--border)] px-3 py-2'}`}>
        {page && closeButton}
        <AgentRefAvatar agentRef={thread.to_agent_ref} size={18} />
        <h2 className="min-w-0 flex-1 truncate text-sm font-semibold text-[var(--foreground)]">
          {t('taskPanel.title', { from, to })}
        </h2>
        <ContinuesPreviousWork thread={thread} className="!text-xs" />
        <ThreadStatusBadge status={thread.status} />
        {!page && onOpenFull && (
          <button type="button" onClick={() => onOpenFull(thread.thread_id)} aria-label={t('threads.openFull')}
            title={t('threads.openFull')}
            className="grid h-7 w-7 flex-none place-items-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
            <MorphIcon icon={Maximize2} size={14} />
          </button>
        )}
        {!page && closeButton}
      </header>

      <div role="log" aria-label={t('taskPanel.region')}
        className={`flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto ${page ? 'pb-4' : 'px-3 py-3'}`}>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
          <dt className="text-[var(--muted-foreground)]">{t('taskPanel.assignedBy')}</dt>
          <dd className="min-w-0 truncate text-[var(--foreground)]">{from}</dd>
          {thread.requester_ref && (
            <>
              <dt className="text-[var(--muted-foreground)]">{t('taskPanel.forWhom')}</dt>
              <dd className="flex min-w-0 items-center gap-1.5 text-[var(--foreground)]">
                <span className="truncate">{name(thread.requester_ref)}</span>
                <RequesterSwatch refId={thread.requester_ref} palette={shownPalette} />
              </dd>
            </>
          )}
          <dt className="text-[var(--muted-foreground)]">{t('taskPanel.state')}</dt>
          <dd className="min-w-0 text-[var(--foreground)]">
            <TaskStatusLine thread={summary} runs={runs} viewer={devUser} bare />
          </dd>
        </dl>
        {controls?.(summary)}
        {thread.parent_thread_id && (
          <button type="button" className="self-start text-xs text-[var(--blue)] hover:underline"
            onClick={() => onOpenThread(thread.parent_thread_id!)}>
            {t('threads.parentThread')}
          </button>
        )}

        <section aria-label={t('taskPanel.brief')} className="rounded-lg border border-[var(--border)] bg-[var(--secondary)] px-3 py-2">
          <p className="mb-1 text-[11px] font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
            {t('taskPanel.brief')}
          </p>
          <p data-testid="task-brief" className="whitespace-pre-wrap break-words text-[13px] leading-relaxed text-[var(--foreground)]">
            {thread.objective}
          </p>
        </section>

        {thread.child_run_id && (
          <div className="space-y-2">
            <button type="button" className="btn ghost !h-7 text-xs" aria-expanded={stepsOpen}
              onClick={() => setStepsOpen((value) => !value)}>
              {stepsOpen ? t('threads.hideSteps') : t('threads.showSteps', { name: to })}
            </button>
            {stepsOpen && childRun.data && (
              <RunTimeline rootRun={childRun.data} runs={{ [childRun.data.run_id]: childRun.data }} devUser={devUser} />
            )}
            {stepsOpen && childRun.error && <ApiErrorBanner error={childRun.error} onRetry={childRun.reload} />}
          </div>
        )}

        {thread.items.filter((item) => item.kind !== 'handoff').map((item) => {
          const sub = item.kind === 'delegation' && item.sub_thread_id ? threadsById.get(item.sub_thread_id) : undefined;
          if (item.kind === 'delegation' && item.sub_thread_id) {
            return (
              <button key={item.item_id} type="button" data-testid="task-nested"
                onClick={() => onOpenThread(item.sub_thread_id!)}
                className="flex min-w-0 flex-col gap-0.5 rounded-lg border border-[var(--border)] px-3 py-2 text-left text-xs hover:bg-[var(--secondary)]">
                <span className="flex min-w-0 items-center gap-1.5">
                  <MorphIcon icon={CornerDownRight} size={12} className="flex-none text-[var(--muted-foreground)]" />
                  <span className="flex-none font-medium text-[var(--foreground)]">
                    {t('room.taskHead', { from: name(item.author_ref), to: name(item.to_agent_ref ?? '') })}
                  </span>
                  {item.text && <span className="min-w-0 truncate text-[var(--muted-foreground)]">· {item.text}</span>}
                </span>
                {sub && <span className="pl-5"><TaskStatusLine thread={sub} runs={runs} viewer={devUser} /></span>}
              </button>
            );
          }
          return (
            <ThreadItem key={item.item_id} item={item} fromRef={thread.from_agent_ref} devUser={devUser} name={name}
              compact onOpenSubThread={onOpenThread} />
          );
        })}
        {resource.error && <ApiErrorBanner error={resource.error} onRetry={resource.reload} />}
        {childRun.data?.has_sandbox && <SandboxPanel run={childRun.data} devUser={devUser} />}
      </div>
    </section>
  );
}

/** Một mục của việc. `onOpenMain` bỏ trống khi đang hiện ngay trong hội thoại chính (không cần link về đó).
 *  `compact`: dạng gọn của khung việc — avatar + tên + động từ, nội dung markdown, không bong bóng. */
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
  // Spec 055 §5: con hỏi cha / cha trả lời con.
  if (isParentDialogue(item.kind)) return <ParentDialogueItem item={item} name={name} />;
  if (compact && item.kind !== 'delegation' && item.kind !== 'human_task') {
    const verb = item.kind === 'handoff'
      ? t('threads.verb.handoff', { to: name(item.to_agent_ref ?? '') })
      : t(`threads.verb.${item.kind}`);
    const isPerson = refDisplay(item.author_ref).kind === 'user';
    // Spec 055: câu tiến độ là dòng nhẹ (như trong phòng), không nguồn, không đính kèm.
    if (item.kind === 'progress') {
      return (
        <article data-testid="thread-item" data-kind={item.kind} aria-label={`${author} ${verb}`}
          className="flex min-w-0 items-start gap-2 text-[13px] leading-5 text-[var(--muted-foreground)]">
          <AgentRefAvatar agentRef={item.author_ref} size={16} />
          <p className="min-w-0 break-words">{item.text}</p>
        </article>
      );
    }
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
  const outgoing = item.author_ref === fromRef && (item.kind === 'handoff' || item.kind === 'answer_child');
  const label = item.kind === 'handoff'
    ? t('threads.item.handoff', { from: author, to: name(item.to_agent_ref ?? '') })
    : t(`threads.item.${item.kind}`, { name: author });
  const fill = item.kind === 'reply' || item.kind === 'guidance'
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
