/**
 * Khung luồng của một việc agent (Spec 055 §3; wireframe phòng kiểu Slack đã duyệt 04/10 — thay "khung việc"): bên phải
 * trên desktop, toàn trang trên điện thoại và ở route `/conversations/<id>/threads/<thread>`. Như mở luồng của Slack, nội
 * dung kiểu transcript subagent của Claude Code:
 *
 * - Tiêu đề là agent **nhận** việc ("Luồng · A03 Hạ tầng sạc" — phản hồi #2), meta Giao bởi / Cho (màu người) / Trạng
 *   thái; brief luôn hiện đầy đủ.
 * - Các bước "⎿" của agent con (dòng hoạt động của run con) xen theo thời gian với tin của luồng: điều hướng (nhãn
 *   "điều hướng"), hỏi/đáp con ↔ cha, câu hỏi/câu trả lời của người, kết quả của con, việc lồng (mở tiếp trong cùng khung).
 * - Khung soạn ở đáy: việc đang chạy → điều hướng (`POST /runs/{id}/guidance`) + nút Dừng; việc đã xong → nhắn tiếp thành
 *   việc MỚI giao cùng agent, tiếp nối luồng này (`follow_up_assignment_id`).
 *
 * Cập nhật theo stream (đọc lại khi có event; dòng hoạt động của cây run cũng báo), stream lỗi thì polling.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import {
  describeApiError, getAgentThread, getRun, POLL_INTERVAL_MS, type AgentThreadItem, type AgentThreadSummary, type ApiError,
  type Message, type RunActivityItem, type RunView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useRunActivity } from '../../api/useRunActivity';
import { useStreamUpdates } from '../../api/useWorkspaceStream';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, SkeletonList } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { Markdown } from '../common/Markdown';
import { ArrowLeft, CornerDownRight, Maximize2, Send, X } from 'lucide';
import { MessageAttachments } from './FileAttachments';
import { MessageSources } from './MessageSources';
import { MessageDetails, SHOW_ANSWER_DETAILS } from './MessageDetails';
import { SandboxPanel } from './SandboxPanel';
import { markThreadSeen } from './AgentThreads';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { AgentAvatarBox, AuthorName, formatClock, RowAvatar } from './MessageRow';
import { type RequesterPalette } from './RequesterChips';
import { FollowUpStatus, Spinner, TaskStatus } from './InlineAgentThread';
import { followUpReplyWait, followUpState, type FollowUp } from './followUps';
import { ContinuesPreviousWork, isParentDialogue, ParentDialogueItem } from './ParentDialogue';
import { Mention } from './Mentions';
import { itemActivity } from './liveStatus';
import { StopButton } from './StopButton';
import { TERMINAL_RUN_STATUSES } from './apiLabels';
import { activityPhrase, capitalize, tallyActions, tallyParts } from './turnSummary';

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

/** Điều hướng/Dừng của việc đang mở khi nó đang chạy cho viewer (requester). */
export interface ThreadSteer {
  run: RunView;
  onSteer: (text: string) => void;
  onStop: (run: RunView) => void;
}

/** Bước "⎿" của run con hoặc tin của luồng, xếp theo thời gian. */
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
  const refDisplay = useRefDisplay();
  const name = (ref: string) => refDisplay(ref).label;
  const stream = useStreamUpdates();
  const resource = useAgentThread(conversationId, threadId, devUser);
  const thread = resource.data;
  // Mục E: nhóm bước nào đang mở (khóa = mục đầu của nhóm).
  const [openGroups, setOpenGroups] = React.useState<ReadonlySet<string>>(() => new Set());
  const toggleGroup = (key: string) => setOpenGroups((current) => {
    const next = new Set(current);
    if (!next.delete(key)) next.add(key);
    return next;
  });
  // Run con: lần chạy code trong sandbox của agent con.
  const childRun = useApiResource<RunView | null>(
    (signal) => (thread?.child_run_id ? getRun(thread.child_run_id, { devUser, signal }) : Promise.resolve(null)),
    [thread?.child_run_id, devUser, stream.revision],
  );
  const threadsById = React.useMemo(() => new Map((threads ?? []).map((item) => [item.thread_id, item])), [threads]);
  const summary = thread ? threadsById.get(thread.thread_id) ?? thread : undefined;
  const childId = thread?.child_run_id ?? null;
  const child = childId ? runs[childId] ?? childRun.data ?? undefined : undefined;
  const running = !!summary && ['working', 'waiting_human', 'waiting_parent'].includes(summary.status)
    && !(child && TERMINAL_RUN_STATUSES.includes(child.status));
  // Các bước "⎿" của agent con: đọc dòng hoạt động của cây (sống khi con đang chạy, một lần khi đã xong).
  const activity = useRunActivity(thread?.root_run_id ?? '', devUser, running, !!thread && !!childId);

  const shell = page
    ? 'mx-auto flex h-[calc(100dvh-var(--topbar-height)-1.5rem)] w-full max-w-3xl flex-col'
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
      className="flex h-7 flex-none items-center gap-1 rounded-md px-1.5 text-xs font-medium text-[var(--blue)] hover:bg-[var(--secondary)]">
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
  const steps = (activity.view?.items ?? []).filter((item) => item.run_id === childId && STEP_KINDS.has(item.kind));
  const entries: Entry[] = [
    ...steps.map((item): Entry => ({ kind: 'step', at: Date.parse(item.started_at), item })),
    ...thread.items.filter((item) => item.kind !== 'handoff')
      .map((item): Entry => ({ kind: 'item', at: Date.parse(item.created_at), item })),
  ].sort((a, b) => (a.at || 0) - (b.at || 0));
  const blocks = workBlocks(entries);
  const sandboxGrouped = steps.some((item) => item.kind === 'sandbox_exec' && !!item.call_id);
  const latestFollowUp = followUps[followUps.length - 1];
  const followUpKind = latestFollowUp ? followUpState(latestFollowUp, runs).kind : null;
  const followUpActive = followUpKind === 'queued' || followUpKind === 'working' || followUpKind === 'waiting';
  // Khung soạn: lượt tiếp nối hỏi viewer → trả lời; đang chạy (việc gốc hoặc lượt tiếp nối) → điều hướng + Dừng; đã xong
  // → nhắn tiếp thành việc mới.
  const replyRun = onReplyFollowUp ? followUpReplyWait(latestFollowUp, runs, devUser) : undefined;
  const steer = !replyRun && (running || followUpActive) ? steerFor?.(summary) : undefined;
  const canFollowUp = !running && !followUpActive && !!onFollowUp && ['done', 'partial', 'failed'].includes(summary.status);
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

      <div role="log" aria-label={t('taskPanel.log')}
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
            <TaskStatus thread={summary} runs={runs} viewer={devUser} variant="meta" />
          </dd>
        </dl>

        {thread.parent_thread_id && (
          <button type="button" className="mx-4 mt-2 self-start text-[length:var(--chat-small)] text-[var(--blue)] hover:underline"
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

        <div className="mt-2 flex flex-col gap-1">
          {blocks.map((block, index) => block.kind === 'work' ? (
            <WorkGroup key={block.key} entries={block.entries} live={running && index === blocks.length - 1}
              expanded={openGroups.has(block.key)} onToggle={() => toggleGroup(block.key)}
              sandboxRun={child?.has_sandbox ? child : undefined} devUser={devUser} />
          ) : (
            <ThreadEntry key={block.entry.item.item_id} item={block.entry.item} fromRef={thread.from_agent_ref} devUser={devUser}
              name={name} threadsById={threadsById} runs={runs} onOpenThread={onOpenThread} />
          ))}
        </div>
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
        {/* Lần chạy code nằm trong nhóm bước nơi chúng xảy ra; chưa có dòng hoạt động nào nói về lần chạy (run cũ) thì
            thẻ code đứng cuối như trước. */}
        {child?.has_sandbox && !sandboxGrouped && <div className="px-4 pt-2"><SandboxPanel run={child} devUser={devUser} /></div>}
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
          onSubmit={(text) => onFollowUp!(summary, text)} />
      )}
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

/** Khối của khung luồng: một nhóm việc liền nhau (bước tool, chạy code, câu tiến độ) hoặc một tin thật. */
type Block = { kind: 'work'; key: string; entries: Entry[] } | { kind: 'entry'; entry: Extract<Entry, { kind: 'item' }> };

/** Việc (không phải tin thật): bước tool/chạy code và câu tiến độ của agent con. */
function isWork(entry: Entry): boolean {
  return entry.kind === 'step' || entry.item.kind === 'progress';
}

/** Mục E: gộp các việc liền nhau thành một nhóm; tin thật (điều hướng, hỏi/đáp, kết quả, việc lồng…) ngắt nhóm. */
function workBlocks(entries: Entry[]): Block[] {
  const blocks: Block[] = [];
  for (const entry of entries) {
    const last = blocks[blocks.length - 1];
    if (!isWork(entry)) { blocks.push({ kind: 'entry', entry: entry as Extract<Entry, { kind: 'item' }> }); continue; }
    if (last?.kind === 'work') last.entries.push(entry);
    else blocks.push({ kind: 'work', key: entry.kind === 'step' ? entry.item.step_id : entry.item.item_id, entries: [entry] });
  }
  return blocks;
}

/**
 * Mục E (kiểu Claude Code): một nhóm việc liền nhau thu thành một dòng "⎿ Đọc dữ liệu 2 lần · chạy phép tính 5 lần ›"
 * bằng lời thường; nhóm đang chạy nói việc mới nhất. Mở ra mới thấy từng bước theo thứ tự (chi tiết máy: nhãn tool,
 * args) và thẻ code của các lần chạy trong nhóm. Một câu tiến độ đứng riêng thì hiện thẳng.
 */
function WorkGroup({ entries, live, expanded, onToggle, sandboxRun, devUser }: {
  entries: Entry[];
  live: boolean;
  expanded: boolean;
  onToggle: () => void;
  sandboxRun?: RunView;
  devUser: string;
}) {
  const { t } = useTranslation();
  const humanize = useHumanizeRefs();
  const steps = entries.flatMap((entry) => (entry.kind === 'step' ? [entry.item] : []));
  const notes = entries.flatMap((entry) => (entry.kind === 'item' ? [entry.item] : []));
  if (!steps.length && notes.length === 1) return <ProgressLine text={notes[0].text ?? ''} />;
  const running = live ? [...steps].reverse().find((item) => item.status === 'running') : undefined;
  const latest = entries[entries.length - 1];
  const parts = tallyParts(tallyActions(steps), t, (ref) => ref);
  const summary = running ? capitalize(t('turn.doing', { activity: activityPhrase(running, t) }))
    : live && latest.kind === 'item' ? humanize(latest.item.text ?? '')
    : parts.length ? capitalize(parts.join(' · ')) : t('turn.notes', { count: notes.length });
  const callIds = steps.flatMap((item) => (item.kind === 'sandbox_exec' && item.call_id ? [item.call_id] : []));
  return (
    <div data-testid="work-group" data-live={live || undefined} className="px-4">
      <button type="button" aria-expanded={expanded} onClick={onToggle} data-testid="work-group-summary"
        className="flex min-w-0 max-w-full items-start gap-1.5 rounded-md text-left text-[length:var(--chat-small)] leading-5 text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
        {running ? <span className="mt-[5px] flex"><Spinner /></span> : <span aria-hidden="true" className="select-none font-mono">⎿</span>}
        <span className="min-w-0 break-words">{summary}</span>
        <span aria-hidden="true" className="flex-none">{expanded ? '⌄' : '›'}</span>
      </button>
      {expanded && (
        <div className="ml-3 mt-1 flex flex-col gap-1 border-l border-[var(--border)] pb-1 pl-2" data-testid="work-group-items">
          {entries.map((entry) => entry.kind === 'step'
            ? <StepLine key={entry.item.step_id} item={entry.item} inset />
            : <ProgressLine key={entry.item.item_id} text={entry.item.text ?? ''} inset />)}
          {sandboxRun && callIds.length > 0 && <SandboxPanel run={sandboxRun} devUser={devUser} callIds={callIds} />}
        </div>
      )}
    </div>
  );
}

/** Câu tiến độ của agent con: một dòng "⎿". */
function ProgressLine({ text, inset = false }: { text: string; inset?: boolean }) {
  return (
    <div data-testid="thread-item" data-kind="progress"
      className={`flex min-w-0 items-start gap-1.5 ${inset ? '' : 'px-4'} text-[length:var(--chat-small)] leading-5 text-[var(--muted-foreground)]`}>
      <span aria-hidden="true" className="select-none font-mono">⎿</span>
      <p className="min-w-0 break-words">{text}</p>
    </div>
  );
}

/** Một bước "⎿" của agent con (gọi tool, chạy code); bước đang chạy có vòng quay. */
function StepLine({ item, inset = false }: { item: RunActivityItem; inset?: boolean }) {
  const { t } = useTranslation();
  const runningNow = item.status === 'running';
  return (
    <div data-testid="thread-step" data-status={item.status}
      className={`flex min-w-0 items-start gap-1.5 ${inset ? '' : 'px-4'} font-mono text-[length:var(--chat-meta)] leading-5 ${
        runningNow ? 'text-[var(--foreground)]' : 'text-[var(--muted-foreground)]'}`}>
      {runningNow ? <span className="mt-[5px] flex"><Spinner /></span> : <span aria-hidden="true" className="select-none">⎿</span>}
      <span className="min-w-0 break-words">{itemActivity(item, t)}{item.status === 'error' ? ` · ${t('timeline.stepError')}` : ''}</span>
    </div>
  );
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
            {item.kind === 'guidance' && <span className="font-semibold text-[var(--blue)]">{t('taskPanel.steerTag')}</span>}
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
          <button type="button" className="flex-none text-[var(--blue)] hover:underline" onClick={() => onOpenSubThread(item.sub_thread_id!)}>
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
          <button type="button" className="font-normal text-[var(--blue)] hover:underline" onClick={onOpenMain}>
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
