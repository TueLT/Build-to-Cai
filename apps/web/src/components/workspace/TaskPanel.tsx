/**
 * Khung luồng của một việc agent (Spec 055 §3; wireframe phòng kiểu Slack đã duyệt 04/10 — thay "khung việc"): bên phải
 * trên desktop, toàn trang trên điện thoại và ở route `/conversations/<id>/threads/<thread>`. Như mở luồng của Slack, nội
 * dung kiểu transcript subagent của Claude Code:
 *
 * - Tiêu đề là agent **nhận** việc ("Luồng · A03 Hạ tầng sạc" — phản hồi #2), meta Giao bởi / Cho (màu người) / Trạng
 *   thái; brief luôn hiện đầy đủ.
 * - Việc của agent con (dòng hoạt động của run con) xen theo thời gian với tin của luồng: điều hướng (nhãn "điều
 *   hướng"), hỏi/đáp con ↔ cha, câu hỏi/câu trả lời của người, kết quả của con, việc lồng (mở tiếp trong cùng khung).
 *   Sửa đổi 12/10/2026: cùng kiểu với luồng chính (`TraceGroup`) — việc liền nhau là một dòng nhóm thu gọn, câu tiến độ
 *   của con là chữ thường; mọi thứ khác ngắt nhóm.
 * - Khung soạn ở đáy: việc đang chạy → điều hướng (`POST /runs/{id}/guidance`) + nút Dừng; việc đã xong → nhắn tiếp thành
 *   việc MỚI giao cùng agent, tiếp nối luồng này (`follow_up_assignment_id`).
 * - Spec 066 §4: chuỗi việc tiếp nối (agent giao việc đặt `continue_task`, cùng `thread_root_id`) là **một luồng**: mở việc
 *   nào trong chuỗi cũng hiện từ việc đầu; mỗi lần giao tiếp nối là một đoạn sau vạch "tiếp nối", đầu đoạn là brief của lần
 *   giao đó kèm nhãn "tiếp nối việc trước". Trạng thái và khung soạn theo đoạn mới nhất. Tin agent giao việc nhắn vào việc
 *   (`task_message`) hiện như điều hướng: "A01 → @A02".
 *
 * Cập nhật theo stream (đọc lại khi có event; dòng hoạt động của cây run cũng báo), stream lỗi thì polling.
 */
import React from 'react';
import { useVisibleRevision } from '../../lib/pageVisibility';
import { useTranslation } from 'react-i18next';
import {
  describeApiError, getAgentThread, getRun, listAgentThreads, POLL_INTERVAL_MS, type AgentThreadItem, type AgentThreadSummary,
  type AgentThreadView as AgentThreadData, type ApiError, type Message, type RunActivityItem, type RunView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useRunActivity } from '../../api/useRunActivity';
import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, SkeletonList } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { ScrollEdges } from '../common/ScrollEdges';
import { Markdown } from '../common/Markdown';
import { ArrowLeft, CornerDownRight, Maximize2, Send, X } from 'lucide';
import { MessageAttachments } from './FileAttachments';
import { TraceGroup } from './TurnTrace';
import { MessageSources } from './MessageSources';
import { MessageDetails, SHOW_ANSWER_DETAILS } from './MessageDetails';
import { markThreadSeen } from './AgentThreads';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { AgentAvatarBox, AuthorName, formatClock, RowAvatar } from './MessageRow';
import { type RequesterPalette } from './RequesterChips';
import { FollowUpStatus, TaskStatus } from './InlineAgentThread';
import { followUpReplyWait, followUpState, type FollowUp } from './followUps';
import { ContinuesPreviousWork, isParentDialogue, ParentDialogueItem } from './ParentDialogue';
import { Mention } from './Mentions';
import { StopButton } from './StopButton';
import { TERMINAL_RUN_STATUSES } from './apiLabels';

/** Đọc một việc (trao đổi) và giữ cập nhật theo stream (stream lỗi thì polling); đánh dấu đã xem khi có dữ liệu mới. */
export function useAgentThread(conversationId: string, threadId: string, devUser: string) {
  const stream = useStreamUpdates();
  // Tab trình duyệt ẩn: không đọc lại theo event; hiện lại thì đọc bù một lần.
  const liveRevision = useVisibleRevision(stream.revision);
  const [activityTick, setActivityTick] = React.useState(0);
  const resource = useApiResource(
    (signal) => getAgentThread(conversationId, threadId, { devUser, signal }),
    [conversationId, threadId, devUser, liveRevision, activityTick],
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

/** Điều hướng/Dừng của việc đang mở khi nó đang chạy cho viewer (requester). */
export interface ThreadSteer {
  run: RunView;
  onSteer: (text: string) => void;
  onStop: (run: RunView) => void;
}

/** Việc của run con (lời gọi tool, chạy code) hoặc tin của luồng, xếp theo thời gian. */
type Entry = { kind: 'step'; at: number; item: RunActivityItem } | { kind: 'item'; at: number; item: AgentThreadItem };

const STEP_KINDS = new Set<RunActivityItem['kind']>(['tool_call', 'sandbox_exec']);

/**
 * Khung luồng. `page`: toàn trang (route riêng, điện thoại) — có nút về hội thoại thay cho nút đóng. `onOpenThread`: mở
 * việc khác (việc lồng, việc cấp trên) trong cùng khung. `onOpenFull`: mở route toàn trang (chỉ ở dạng khung bên).
 * `steerFor`/`onFollowUp`: khung soạn (không truyền → luồng chỉ xem, như route toàn trang).
 */
export function TaskPanel({ conversationId, threadId, devUser, threads, runs = {}, palette, page = false, steerFor,
  onFollowUp, followUps = [], pendingFollowUps = [], onReplyFollowUp, sending = false, onClose, onOpenThread,
  onOpenFull, onBack }: {
  conversationId: string;
  threadId: string;
  devUser: string;
  /** Việc của hội thoại (để việc lồng có trạng thái sống); thiếu thì chỉ dùng bản ghi của việc. */
  threads?: AgentThreadSummary[];
  runs?: Record<string, RunView>;
  palette?: RequesterPalette;
  page?: boolean;
  steerFor?: (thread: AgentThreadSummary) => ThreadSteer | undefined;
  onFollowUp?: (thread: AgentThreadSummary, text: string) => void;
  /** Các lượt nhắn tiếp trong luồng (request mới cùng agent, `follow_up_assignment_id` = việc này), cũ → mới. */
  followUps?: FollowUp[];
  /** Tin nhắn tiếp đang gửi / gửi lỗi (chưa có trong history). */
  pendingFollowUps?: { localId: string; text: string; error?: ApiError | null }[];
  /** Trả lời câu hỏi của lượt tiếp nối đang chờ viewer. */
  onReplyFollowUp?: (run: RunView, text: string) => void;
  sending?: boolean;
  onClose: () => void;
  onOpenThread: (threadId: string) => void;
  onOpenFull?: (threadId: string) => void;
  /** Luồng mở từ bảng Tiến độ: nút "← Tiến độ" đưa khung bên về Tiến độ (chỉ ở dạng khung bên). */
  onBack?: () => void;
}) {
  const { t } = useTranslation();
  const titleId = React.useId();
  const streamRef = React.useRef<HTMLDivElement>(null);
  const refDisplay = useRefDisplay();
  const name = (ref: string) => refDisplay(ref).label;
  const stream = useStreamUpdates();
  // Tab trình duyệt ẩn: không đọc lại theo event; hiện lại thì đọc bù một lần.
  const liveRevision = useVisibleRevision(stream.revision);
  const humanize = useHumanizeRefs();
  // Spec 066 §4: danh sách việc để gộp chuỗi tiếp nối (route toàn trang không có `threads`: tự đọc).
  const listed = useApiResource<{ items: AgentThreadSummary[] } | null>(
    (signal) => (threads ? Promise.resolve(null) : listAgentThreads(conversationId, { devUser, signal })),
    [conversationId, devUser, !!threads, liveRevision],
  );
  const known = React.useMemo(() => threads ?? listed.data?.items ?? [], [threads, listed.data]);
  const threadsById = React.useMemo(() => new Map(known.map((item) => [item.thread_id, item])), [known]);
  // Mở việc nào trong chuỗi tiếp nối cũng hiện luồng của việc đầu chuỗi.
  const chainRoot = threadsById.get(threadId)?.thread_root_id ?? threadId;
  const resource = useAgentThread(conversationId, chainRoot, devUser);
  const thread = resource.data;
  // Run con: lần chạy code trong sandbox của agent con.
  const childRun = useApiResource<RunView | null>(
    (signal) => (thread?.child_run_id ? getRun(thread.child_run_id, { devUser, signal }) : Promise.resolve(null)),
    [thread?.child_run_id, devUser, liveRevision],
  );
  const summary = thread ? threadsById.get(thread.thread_id) ?? thread : undefined;
  const childId = thread?.child_run_id ?? null;
  const child = childId ? runs[childId] ?? childRun.data ?? undefined : undefined;
  const running = !!summary && ['working', 'waiting_human', 'waiting_parent'].includes(summary.status)
    && !(child && TERMINAL_RUN_STATUSES.includes(child.status));
  // Việc của agent con: đọc dòng hoạt động của cây (sống khi con đang chạy, một lần khi đã xong).
  const activity = useRunActivity(thread?.root_run_id ?? '', devUser, running, !!thread && !!childId);
  // Spec 066 §4: các lần giao tiếp nối của chuỗi (cũ → mới); đoạn mới nhất quyết định trạng thái và khung soạn.
  const segments = known.filter((item) => item.thread_root_id === chainRoot && item.thread_id !== chainRoot)
    .sort((a, b) => (Date.parse(a.created_at) || 0) - (Date.parse(b.created_at) || 0));
  const latest = segments[segments.length - 1];
  const latestChild = latest?.child_run_id ? runs[latest.child_run_id] : undefined;
  const latestRunning = !!latest && ['working', 'waiting_human', 'waiting_parent'].includes(latest.status)
    && !(latestChild && TERMINAL_RUN_STATUSES.includes(latestChild.status));

  const shell = page
    ? 'mx-auto flex h-[calc(100dvh-var(--chrome-top)-0.75rem)] w-full max-w-3xl flex-col'
    : 'flex h-full min-h-0 w-full flex-col';
  const iconButton = 'grid h-7 w-7 flex-none place-items-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]';
  const closeButton = page ? (
    <button type="button" className="btn ghost !h-7 text-xs" onClick={onClose}>
      <MorphIcon icon={ArrowLeft} size={12} /> {t('threads.backToConversation')}
    </button>
  ) : (
    <button type="button" onClick={onClose} aria-label={t('taskPanel.close')} title={t('taskPanel.close')} className={iconButton}>
      <MorphIcon icon={X} size={15} />
    </button>
  );
  const backButton = !page && onBack ? (
    <button type="button" onClick={onBack} data-testid="task-panel-back" aria-label={t('taskPanel.backToProgressLabel')}
      title={t('taskPanel.backToProgressLabel')}
      className="flex h-7 flex-none items-center gap-1 rounded-md px-1.5 text-xs font-medium text-[var(--foreground)] hover:bg-[var(--secondary)]">
      <MorphIcon icon={ArrowLeft} size={13} /> {t('taskPanel.backToProgress')}
    </button>
  ) : null;

  if (!thread || !summary) {
    return (
      <section className={shell} aria-label={t('taskPanel.region')}>
        <header className="flex items-center gap-2 border-b border-[var(--border)] px-3 py-2">
          {backButton}<span className="flex-1" />{closeButton}
        </header>
        <div className="p-3">
          {resource.loading && <LoadingRegion loading label={t('threads.loading')}
            skeleton={<SkeletonList rows={3} lines={2} className="space-y-3" rowClassName="py-1" />} />}
          {resource.error && <ApiErrorBanner error={resource.error} onRetry={resource.reload} />}
        </div>
      </section>
    );
  }

  const from = name(thread.from_agent_ref);
  const to = name(thread.to_agent_ref);
  const blocks = threadBlocks(thread, activity.view?.items ?? [], childId);
  // Đoạn mới nhất của chuỗi (không có chuỗi: chính việc này) cho trạng thái và khung soạn.
  const current = latest ?? summary;
  const currentRunning = latest ? latestRunning : running;
  const latestFollowUp = followUps[followUps.length - 1];
  const followUpKind = latestFollowUp ? followUpState(latestFollowUp, runs).kind : null;
  const followUpActive = followUpKind === 'queued' || followUpKind === 'working' || followUpKind === 'waiting';
  // Khung soạn: lượt tiếp nối hỏi viewer → trả lời; đang chạy (việc gốc hoặc lượt tiếp nối) → điều hướng + Dừng; đã xong
  // → nhắn tiếp thành việc mới.
  const replyRun = onReplyFollowUp ? followUpReplyWait(latestFollowUp, runs, devUser) : undefined;
  const steer = !replyRun && (currentRunning || followUpActive) ? steerFor?.(current) : undefined;
  const canFollowUp = !currentRunning && !followUpActive && !!onFollowUp
    && ['done', 'partial', 'failed'].includes(current.status);
  const failedSend = [...pendingFollowUps].reverse().find((item) => item.error)?.error ?? null;

  return (
    // Tên vùng là tiêu đề "Luồng · <agent>": khung bọc ở ConversationView đã mang nhãn "Việc của agent".
    <section className={shell} aria-labelledby={titleId} data-testid="task-panel">
      <header className={`flex items-center gap-2 ${page ? 'pb-2' : 'border-b border-[var(--border)] px-4 py-2.5'}`}>
        {page && closeButton}
        {backButton}
        <AgentAvatarBox agentRef={thread.to_agent_ref} size={22} />
        <h2 id={titleId} className="min-w-0 flex-1 truncate text-[length:var(--chat-title)] font-bold text-[var(--foreground)]">
          {t('taskPanel.title', { name: to })}
        </h2>
        {!page && onOpenFull && (
          <button type="button" onClick={() => onOpenFull(thread.thread_id)} aria-label={t('threads.openFull')}
            title={t('threads.openFull')} className={iconButton}>
            <MorphIcon icon={Maximize2} size={14} />
          </button>
        )}
        {!page && closeButton}
      </header>

      <div className="relative flex min-h-0 flex-1 flex-col">
      <div ref={streamRef} role="log" aria-label={t('taskPanel.log')}
        className={`chat-stream flex min-h-0 flex-1 flex-col overflow-y-auto ${page ? 'pb-4' : 'pb-3'}`}>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 border-b border-[var(--border)] px-4 py-2.5 text-[length:var(--chat-small)]">
          <dt className="text-[var(--muted-foreground)]">{t('taskPanel.assignedBy')}</dt>
          <dd className="flex min-w-0 flex-wrap items-center gap-x-2 text-[var(--foreground)]">
            <span className="truncate">{from}{formatClock(thread.created_at) ? ` · ${formatClock(thread.created_at)}` : ''}</span>
            <ContinuesPreviousWork thread={thread} />
          </dd>
          {thread.requester_ref && (
            <>
              <dt className="text-[var(--muted-foreground)]">{t('taskPanel.forWhom')}</dt>
              <dd className="min-w-0 truncate" data-testid="task-for" data-hue={palette?.tone(thread.requester_ref).hue}>
                <Mention refId={`user:${thread.requester_ref}`} text={name(thread.requester_ref)} />
              </dd>
            </>
          )}
          <dt className="text-[var(--muted-foreground)]">{t('taskPanel.state')}</dt>
          <dd className="min-w-0 text-[var(--foreground)]">
            <TaskStatus thread={current} runs={runs} viewer={devUser} variant="meta" />
          </dd>
        </dl>

        {thread.parent_thread_id && (
          <button type="button" className="mx-4 mt-2 self-start text-[length:var(--chat-small)] link"
            onClick={() => onOpenThread(thread.parent_thread_id!)}>
            {t('threads.parentThread')}
          </button>
        )}

        <section aria-label={t('taskPanel.brief')}
          className="mx-4 mt-2.5 rounded-lg bg-[var(--msg-hover)] px-3 py-2 text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
          {/* Brief do agent viết theo markdown (mục tiêu + gạch đầu dòng — 07/10). */}
          <div data-testid="task-brief">
            <Markdown>{thread.objective}</Markdown>
          </div>
        </section>

        <ThreadBlocks blocks={blocks} running={running} fromRef={thread.from_agent_ref} devUser={devUser} name={name}
          humanize={humanize} threadsById={threadsById} runs={runs} onOpenThread={onOpenThread} />
        {segments.map((segment) => (
          <React.Fragment key={segment.thread_id}>
            <div role="separator" data-testid="continuation-separator" className="day-divider">
              {t('taskPanel.followUpSeparator')}
            </div>
            <ChainSegment conversationId={conversationId} segment={segment} devUser={devUser} name={name}
              humanize={humanize} threadsById={threadsById} runs={runs} onOpenThread={onOpenThread} />
          </React.Fragment>
        ))}
        {(followUps.length > 0 || pendingFollowUps.length > 0) && (
          <section aria-label={t('taskPanel.followUpRegion')} data-testid="follow-ups" className="flex flex-col gap-1">
            {followUps.map((followUp, index) => (
              <React.Fragment key={followUp.requestId}>
                <div role="separator" data-testid="follow-up-separator" className="day-divider">{t('taskPanel.followUpSeparator')}</div>
                {followUp.messages.map((message) => (
                  <FollowUpMessage key={message.message_id} message={message} devUser={devUser} />
                ))}
                {index === followUps.length - 1 && followUpActive && (
                  <div className="px-4 text-[length:var(--chat-small)]">
                    <FollowUpStatus followUp={followUp} runs={runs} viewer={devUser} />
                  </div>
                )}
              </React.Fragment>
            ))}
            {pendingFollowUps.length > 0 && followUps.length === 0 && (
              <div role="separator" className="day-divider">{t('taskPanel.followUpSeparator')}</div>
            )}
            {pendingFollowUps.map((item) => (
              <div key={item.localId} data-testid="follow-up-pending" aria-label={t('conversation.outgoing')}
                className={`msg-row !px-4 ${item.error ? '' : 'opacity-70'}`}>
                <span />
                <p className="msg-prose whitespace-pre-wrap break-words text-[length:var(--chat-body)] leading-6">{item.text}</p>
              </div>
            ))}
          </section>
        )}
        {resource.error && <div className="px-4"><ApiErrorBanner error={resource.error} onRetry={resource.reload} /></div>}
        {/* Sửa đổi 12/10/2026: không còn thẻ "Code đã chạy trong sandbox"; code + output xem ở dòng vết "Chạy code". */}
      </div>
      <ScrollEdges scrollRef={streamRef} />
      </div>

      {failedSend && (
        <p role="alert" data-testid="follow-up-error" className="mx-4 mb-1 text-[length:var(--chat-small)] text-[var(--red)]">
          {FOLLOW_UP_ERRORS.includes(failedSend.code) ? t(`taskPanel.followUpErrors.${failedSend.code}`) : describeApiError(failedSend)}
        </p>
      )}
      {replyRun && (
        <ThreadComposer mode="reply" agentName={to} disabled={sending} onSubmit={(text) => onReplyFollowUp!(replyRun, text)} />
      )}
      {steer && (
        <ThreadComposer mode="steer" agentName={to} disabled={sending} onSubmit={steer.onSteer}
          stop={<StopButton run={steer.run} agentName={to} disabled={sending} onStop={steer.onStop} />} />
      )}
      {canFollowUp && (
        <ThreadComposer mode="followUp" agentName={to} disabled={sending}
          onSubmit={(text) => onFollowUp!(current, text)} />
      )}
    </section>
  );
}

/** Khối của một việc: việc của run con (dòng hoạt động) xen theo thời gian với tin của việc (trừ mục giao việc — brief). */
function threadBlocks(thread: AgentThreadData, activity: RunActivityItem[], childId: string | null): Block[] {
  const steps = activity.filter((item) => item.run_id === childId && STEP_KINDS.has(item.kind));
  const entries: Entry[] = [
    ...steps.map((item): Entry => ({ kind: 'step', at: Date.parse(item.started_at), item })),
    ...thread.items.filter((item) => item.kind !== 'handoff')
      .map((item): Entry => ({ kind: 'item', at: Date.parse(item.created_at), item })),
  ].sort((a, b) => (a.at || 0) - (b.at || 0));
  return traceBlocks(entries);
}

/** Nội dung theo thời gian của một việc (hoặc một đoạn của chuỗi tiếp nối): nhóm việc, câu tiến độ, tin của luồng. */
function ThreadBlocks({ blocks, running, fromRef, devUser, name, humanize, threadsById, runs, onOpenThread }: {
  blocks: Block[];
  running: boolean;
  fromRef: string;
  devUser: string;
  name: (ref: string) => string;
  humanize: (text: string) => string;
  threadsById: Map<string, AgentThreadSummary>;
  runs: Record<string, RunView>;
  onOpenThread: (threadId: string) => void;
}) {
  return (
    <div className="mt-2 flex flex-col gap-1">
      {blocks.map((block) => block.kind === 'traces' ? (
        <div key={block.key} className="px-4">
          <TraceGroup items={block.items} ended={!running} devUser={devUser} />
        </div>
      ) : block.entry.item.kind === 'progress' ? (
        // Câu tiến độ của agent con: chữ thường như ở luồng chính (sửa đổi 12/10/2026).
        <p key={block.entry.item.item_id} data-testid="thread-item" data-kind="progress"
          className="msg-prose whitespace-pre-wrap break-words px-4 text-[length:var(--chat-body)] leading-6 text-[var(--foreground)]">
          {humanize(block.entry.item.text ?? '')}
        </p>
      ) : (
        <ThreadEntry key={block.entry.item.item_id} item={block.entry.item} fromRef={fromRef} devUser={devUser}
          name={name} threadsById={threadsById} runs={runs} onOpenThread={onOpenThread} />
      ))}
    </div>
  );
}

/** Spec 066 §4: một lần giao tiếp nối trong luồng của chuỗi — đầu đoạn là brief của lần giao đó (nhãn "tiếp nối việc
 * trước"), sau đó việc của agent con và tin của đoạn theo thời gian. */
function ChainSegment({ conversationId, segment, devUser, name, humanize, threadsById, runs, onOpenThread }: {
  conversationId: string;
  segment: AgentThreadSummary;
  devUser: string;
  name: (ref: string) => string;
  humanize: (text: string) => string;
  threadsById: Map<string, AgentThreadSummary>;
  runs: Record<string, RunView>;
  onOpenThread: (threadId: string) => void;
}) {
  const { t } = useTranslation();
  const resource = useAgentThread(conversationId, segment.thread_id, devUser);
  const thread = resource.data;
  const childId = thread?.child_run_id ?? null;
  const child = childId ? runs[childId] : undefined;
  const running = ['working', 'waiting_human', 'waiting_parent'].includes(segment.status)
    && !(child && TERMINAL_RUN_STATUSES.includes(child.status));
  const activity = useRunActivity(thread?.root_run_id ?? '', devUser, running, !!thread && !!childId);
  if (!thread) {
    return resource.error ? <div className="px-4"><ApiErrorBanner error={resource.error} onRetry={resource.reload} /></div>
      : <LoadingRegion loading label={t('threads.loading')} skeleton={<SkeletonList rows={1} lines={2} className="px-4" />} />;
  }
  return (
    <section data-testid="chain-segment" data-thread={segment.thread_id} aria-label={t('taskPanel.brief')}>
      <div className="mx-4 mt-1 flex flex-wrap items-center gap-x-2 text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
        <span className="truncate">
          {name(thread.from_agent_ref)}{formatClock(thread.created_at) ? ` · ${formatClock(thread.created_at)}` : ''}
        </span>
        <ContinuesPreviousWork thread={segment} inChain />
      </div>
      <div className="mx-4 mt-1.5 rounded-lg bg-[var(--msg-hover)] px-3 py-2 text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
        <div data-testid="task-brief"><Markdown>{thread.objective}</Markdown></div>
      </div>
      <ThreadBlocks blocks={threadBlocks(thread, activity.view?.items ?? [], childId)} running={running}
        fromRef={thread.from_agent_ref} devUser={devUser} name={name} humanize={humanize} threadsById={threadsById}
        runs={runs} onOpenThread={onOpenThread} />
    </section>
  );
}

/** Mã lỗi của `POST /messages` kèm `follow_up_assignment_id` có câu riêng (vi/en). */
const FOLLOW_UP_ERRORS = ['follow_up_not_found', 'follow_up_agent_mismatch', 'follow_up_not_finished', 'follow_up_not_readable'];

/** Một tin của lượt tiếp nối trong khung luồng: câu tiến độ là dòng "⎿"; tin của người/agent là hàng tin thu nhỏ. */
function FollowUpMessage({ message, devUser }: { message: Message; devUser: string }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const humanize = useHumanizeRefs();
  const isAgent = refDisplay(message.author_ref).kind !== 'user';
  const text = isAgent ? humanize(message.text ?? '') : message.text ?? '';
  if (message.kind === 'progress') {
    return (
      <div data-testid="follow-up-message" data-kind="progress"
        className="flex min-w-0 items-start gap-1.5 px-4 text-[length:var(--chat-small)] leading-5 text-[var(--muted-foreground)]">
        <span aria-hidden="true" className="select-none font-mono">⎿</span>
        <p className="min-w-0 break-words">{text}</p>
      </div>
    );
  }
  const verb = message.kind === 'question' ? t('threads.verb.question')
    : message.kind === 'approval' ? t('threads.verb.approval') : '';
  return (
    <article data-testid="follow-up-message" data-kind={message.kind ?? 'message'} id={`message-${message.message_id}`}
      aria-label={t('conversation.messageFrom', { name: refDisplay(message.author_ref).label })} className="msg-row !px-4">
      <div className="flex justify-end pt-0.5"><RowAvatar refId={message.author_ref} agent={isAgent} size={24} /></div>
      <div className="msg-body min-w-0">
        <div className="flex flex-wrap items-baseline gap-x-2 text-[length:var(--chat-small)]">
          <AuthorName refId={message.author_ref} agent={isAgent} />
          {verb && <span className="text-[var(--muted-foreground)]">{verb}</span>}
          {formatClock(message.created_at) && (
            <time className="text-[length:var(--chat-meta)] text-[var(--muted-foreground)]" dateTime={message.created_at}>
              {formatClock(message.created_at)}
            </time>
          )}
        </div>
        {isAgent ? (
          <Markdown className="text-[length:var(--chat-body)] leading-relaxed text-[var(--foreground)]">{text}</Markdown>
        ) : (
          <p className="msg-prose whitespace-pre-wrap break-words text-[length:var(--chat-body)] leading-6 text-[var(--foreground)]">{text}</p>
        )}
        <MessageAttachments attachments={message.attachments} devUser={devUser} />
        {SHOW_ANSWER_DETAILS && isAgent && <MessageDetails report={message.report} sources={message.source_refs} devUser={devUser}
          hiddenIds={message.child_source_ids ?? []} humanize={humanize} />}
      </div>
    </article>
  );
}

/** Khối của khung luồng: một nhóm việc liền nhau của agent con hoặc một tin của luồng (kể cả câu tiến độ). */
type Block = { kind: 'traces'; key: string; items: RunActivityItem[] } | { kind: 'entry'; entry: Extract<Entry, { kind: 'item' }> };

/** Sửa đổi 12/10/2026: gộp các việc liền nhau thành một nhóm; mọi tin của luồng (câu tiến độ, điều hướng, hỏi/đáp, kết
 * quả, việc lồng…) ngắt nhóm — khóa nhóm là việc đầu nhóm. */
function traceBlocks(entries: Entry[]): Block[] {
  const blocks: Block[] = [];
  for (const entry of entries) {
    if (entry.kind === 'item') { blocks.push({ kind: 'entry', entry }); continue; }
    const last = blocks[blocks.length - 1];
    if (last?.kind === 'traces') last.items.push(entry.item);
    else blocks.push({ kind: 'traces', key: `traces-${entry.item.step_id}`, items: [entry.item] });
  }
  return blocks;
}

/** Một tin của luồng trong khung luồng (kiểu hàng tin Slack thu nhỏ). */
function ThreadEntry({ item, fromRef, devUser, name, threadsById, runs, onOpenThread }: {
  item: AgentThreadItem;
  fromRef: string;
  devUser: string;
  name: (ref: string) => string;
  threadsById: Map<string, AgentThreadSummary>;
  runs: Record<string, RunView>;
  onOpenThread: (threadId: string) => void;
}) {
  const { t } = useTranslation();
  if (item.kind === 'delegation' && item.sub_thread_id) {
    const sub = threadsById.get(item.sub_thread_id);
    return (
      <div className="px-4">
        <button type="button" data-testid="task-nested" onClick={() => onOpenThread(item.sub_thread_id!)}
          className="task-card !my-1 text-[length:var(--chat-small)]">
          <span className="flex min-w-0 items-center gap-1.5">
            <MorphIcon icon={CornerDownRight} size={12} className="flex-none text-[var(--muted-foreground)]" />
            <span className="flex-none font-medium text-[var(--foreground)]">
              {t('room.taskHead', { from: name(item.author_ref), to: name(item.to_agent_ref ?? '') })}
            </span>
            {item.text && <span className="min-w-0 truncate text-[var(--muted-foreground)]">· {item.text}</span>}
          </span>
          {sub && <span className="mt-1 flex pl-5"><TaskStatus thread={sub} runs={runs} viewer={devUser} /></span>}
        </button>
      </div>
    );
  }
  return <ThreadItem item={item} fromRef={fromRef} devUser={devUser} name={name} onOpenSubThread={onOpenThread} compact />;
}

/** Khung soạn ở đáy khung luồng: điều hướng (việc đang chạy, kèm Dừng) hoặc nhắn tiếp thành việc mới (việc đã xong). */
function ThreadComposer({ mode, agentName, disabled, onSubmit, stop }: {
  mode: 'steer' | 'followUp' | 'reply';
  agentName: string;
  disabled: boolean;
  onSubmit: (text: string) => void;
  stop?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const [text, setText] = React.useState('');
  const value = text.trim();
  const label = mode === 'steer' ? t('taskPanel.steerPlaceholder', { name: agentName })
    : mode === 'reply' ? t('taskPanel.replyPlaceholder', { name: agentName })
    : t('taskPanel.followUpPlaceholder', { name: agentName });
  const submit = (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!value || disabled) return;
    onSubmit(value);
    setText('');
  };
  return (
    <form onSubmit={submit} data-testid="thread-composer" data-mode={mode}
      className="mx-4 mb-3 mt-1 flex-none rounded-xl border border-[var(--border)] bg-[var(--background)]">
      <textarea rows={2} value={text} onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Escape') { event.stopPropagation(); return; }
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit(); }
        }}
        aria-label={label} placeholder={label}
        className="block min-h-10 w-full resize-none bg-transparent px-3 pt-2 text-[length:var(--chat-body)] leading-6 text-[var(--foreground)] outline-none placeholder:text-[var(--muted-foreground)]" />
      <div className="flex flex-wrap items-center gap-2 border-t border-[var(--border)] px-2 py-1.5 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">
        <span className="min-w-0 flex-1 truncate px-1">
          {mode === 'steer' ? t('taskPanel.steerHint') : mode === 'reply' ? t('taskPanel.replyHint') : t('taskPanel.followUpHint')}
        </span>
        {stop}
        <button type="submit" disabled={!value || disabled}
          aria-label={mode === 'steer' ? t('steer.send') : mode === 'reply' ? t('conversation.replyToAgent') : t('taskPanel.followUpSend')}
          title={mode === 'steer' ? t('steer.send') : mode === 'reply' ? t('conversation.replyToAgent') : t('taskPanel.followUpSend')}
          className="flex h-7 w-7 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30">
          <MorphIcon icon={Send} size={13} />
        </button>
      </div>
    </form>
  );
}

/** Một mục của việc. `onOpenMain` bỏ trống khi đang hiện ngay trong hội thoại chính (không cần link về đó).
 *  `compact`: dạng hàng tin của khung luồng — avatar · tên · giờ, nội dung markdown, không bong bóng. */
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
  if (isParentDialogue(item.kind)) return <div className="px-4 py-1"><ParentDialogueItem item={item} name={name} /></div>;
  if (compact && item.kind !== 'delegation' && item.kind !== 'human_task') {
    const verb = item.kind === 'handoff'
      ? t('threads.verb.handoff', { to: name(item.to_agent_ref ?? '') })
      : t(`threads.verb.${item.kind}`);
    const isAgent = refDisplay(item.author_ref).kind !== 'user';
    return (
      <article data-testid="thread-item" data-kind={item.kind} aria-label={`${author} ${verb}`}
        className="msg-row !px-4">
        <div className="flex justify-end pt-0.5"><RowAvatar refId={item.author_ref} agent={isAgent} size={24} /></div>
        <div className="msg-body min-w-0">
          <div className="flex flex-wrap items-baseline gap-x-2 text-[length:var(--chat-small)]">
            <AuthorName refId={item.author_ref} agent={isAgent} />
            {/* Spec 066 §4: agent giao việc nhắn vào việc (`task_message`) — "A01 → @A02". */}
            {item.kind === 'guidance' && item.to_agent_ref && (
              <span data-testid="guidance-target" className="flex items-baseline gap-1 text-[var(--muted-foreground)]">
                <span aria-hidden="true">→</span><Mention refId={`agent:${item.to_agent_ref}`} />
              </span>
            )}
            {item.kind === 'guidance' && <span className="font-semibold text-[var(--info)]">{t('taskPanel.steerTag')}</span>}
            {item.kind !== 'guidance' && item.kind !== 'reply' && (
              <span className={item.kind === 'failure' ? 'text-[var(--red)]' : 'text-[var(--muted-foreground)]'}>{verb}</span>
            )}
            {formatClock(item.created_at) && (
              <time className="text-[length:var(--chat-meta)] text-[var(--muted-foreground)]" dateTime={item.created_at}>
                {formatClock(item.created_at)}
              </time>
            )}
          </div>
          {item.text && (
            <Markdown className={`text-[length:var(--chat-body)] leading-relaxed ${item.kind === 'failure' ? 'text-[var(--red)]' : 'text-[var(--foreground)]'}`}>
              {item.text}
            </Markdown>
          )}
          <MessageAttachments attachments={item.attachments} devUser={devUser} />
          {/* Spec 054 §4: kết quả/phiếu có report → "Chi tiết & nguồn" (observation, giả thuyết, giới hạn, nguồn). Tạm
              tắt cùng nguồn rời: `SHOW_ANSWER_DETAILS`. */}
          {SHOW_ANSWER_DETAILS && (item.report ? <MessageDetails report={item.report} sources={item.source_refs ?? []} devUser={devUser} />
            : <MessageSources sources={item.source_refs ?? []} devUser={devUser} />)}
        </div>
      </article>
    );
  }
  if (item.kind === 'delegation' || item.kind === 'human_task') {
    return (
      <div data-testid="thread-item" data-kind={item.kind} className="mx-4 flex flex-wrap items-center gap-2 rounded-lg border border-dashed border-[var(--border)] px-3 py-2 text-[length:var(--chat-small)]">
        <span className="font-medium text-[var(--foreground)]">
          {t(item.kind === 'delegation' ? 'threads.item.delegation' : 'threads.item.humanTask',
            { from: author, to: name(item.to_agent_ref ?? '') })}
        </span>
        {item.text && <span className="min-w-0 flex-1 truncate text-[var(--muted-foreground)]" title={item.text}>{item.text}</span>}
        {item.sub_thread_id && (
          <button type="button" className="flex-none link" onClick={() => onOpenSubThread(item.sub_thread_id!)}>
            {t('threads.open')} →
          </button>
        )}
      </div>
    );
  }
  if (item.kind === 'failure') {
    return (
      <div data-testid="thread-item" data-kind={item.kind} role="status" className="rounded-lg border border-[var(--red)]/30 px-3 py-2 text-[length:var(--chat-small)] text-[var(--red)]">
        {t('threads.item.failure', { name: author })}{item.text ? `: ${item.text}` : ''}
        {item.failure_code ? ` (${item.failure_code})` : ''}
      </div>
    );
  }
  // Dạng đầy đủ (trang trao đổi cũ): tin căn trái kiểu hàng tin, nhãn ai nói với ai.
  const label = item.kind === 'handoff'
    ? t('threads.item.handoff', { from: author, to: name(item.to_agent_ref ?? '') })
    : t(`threads.item.${item.kind}`, { name: author });
  return (
    <article data-testid="thread-item" data-kind={item.kind} data-from-parent={item.author_ref === fromRef || undefined}
      aria-label={label} className="flex min-w-0 flex-col gap-1">
      <div className="flex flex-wrap items-center gap-x-2 text-[length:var(--chat-meta)] font-semibold text-[var(--muted-foreground)]">
        <span>{label}</span>
        {item.in_main_conversation && onOpenMain && (
          <button type="button" className="font-normal link" onClick={onOpenMain}>
            {t('threads.item.inMain')}
          </button>
        )}
      </div>
      {item.text && <div className="whitespace-pre-wrap break-words text-[length:var(--chat-body)] leading-6 text-[var(--foreground)]">{item.text}</div>}
      <MessageAttachments attachments={item.attachments} devUser={devUser} />
      {SHOW_ANSWER_DETAILS && (item.report ? <MessageDetails report={item.report} sources={item.source_refs ?? []} devUser={devUser} />
        : <MessageSources sources={item.source_refs ?? []} devUser={devUser} />)}
    </article>
  );
}
