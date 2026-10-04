/**
 * Dòng việc của agent trong phòng/hội thoại (Spec 055 §3, wireframe đã duyệt; kiểu dòng subagent của Claude Code). Mỗi
 * lần agent giao việc là một dòng đứng đúng lúc giao trong dòng thời gian (không còn nằm trong khối hoạt động cuối):
 *
 *   ● A01 → @A02 · <objective>
 *     ⎿ đang chạy · <tool hiện tại> · N bước
 *
 * Dòng phụ là trạng thái sống: đang chạy (bước tool đang chạy của run con + số bước tool), "API status: down …" khi run
 * con chờ provider (Spec 051), chờ người thì nói chờ ai, "Xong · <câu đầu kết quả> · thời lượng", lỗi. Bấm dòng mở khung
 * việc (brief, bước, tin). Hội thoại cũ (trước tin giao việc) dựng dòng từ assignment, không cần message. Câu tiến độ và
 * kết quả của con chỉ ở dòng "⎿" này và khung việc, không thành dòng riêng ở luồng chính (U-04). "@A02" là @nhắc theo
 * màu avatar của agent; dòng nằm trong viền màu requester của yêu cầu (thay chip "cho <Người>").
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, Message, RunView } from '../../api/client';
import { useRunActivity } from '../../api/useRunActivity';
import { useHolderLabel } from './AgentThreads';
import { RefAvatar, useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { AgentRefAvatar } from './AgentAvatar';
import { isProviderWait, ProviderDownStatus } from './ProviderStatus';
import { WithRequesterBadges, type RequesterPalette } from './RequesterChips';
import { addresseeId, Mention, MentionText } from './Mentions';
import { taskLiveStatus } from './liveStatus';
import { firstSentence, formatDuration } from './runTree';
import { ContinuesPreviousWork } from './ParentDialogue';

const DOT: Record<AgentThreadSummary['status'], string> = {
  working: 'text-[var(--blue)] animate-pulse',
  waiting_human: 'text-[var(--amber)]',
  waiting_parent: 'text-[var(--amber)]',
  done: 'text-[var(--green)]',
  partial: 'text-[var(--amber)]',
  failed: 'text-[var(--red)]',
};

/** Run con đang chạy thật (không chờ người/provider): đọc dòng hoạt động để biết tool hiện tại. */
function isLive(thread: AgentThreadSummary, child: RunView | undefined): boolean {
  return thread.status === 'working' && !isProviderWait(child)
    && (!child || ['running', 'queued', 'waiting_children'].includes(child.status));
}

/**
 * Dòng phụ "⎿ …" của một việc. `bare`: không có ký tự ⎿ (dùng trong khung việc).
 */
export function TaskStatusLine({ thread, runs, viewer, bare = false }: {
  thread: AgentThreadSummary;
  runs: Record<string, RunView>;
  viewer: string;
  bare?: boolean;
}) {
  const { t } = useTranslation();
  const holderLabel = useHolderLabel(viewer);
  const refDisplay = useRefDisplay();
  const child = thread.child_run_id ? runs[thread.child_run_id] : undefined;
  const live = isLive(thread, child);
  const activity = useRunActivity(thread.root_run_id, viewer, live, live);
  const prefix = bare ? null : <span aria-hidden="true" className="flex-none select-none">⎿</span>;
  const duration = formatDuration(Date.parse(thread.updated_at) - Date.parse(thread.created_at));
  let body: React.ReactNode;
  let tone = 'text-[var(--muted-foreground)]';
  if (thread.status === 'working' && isProviderWait(child)) {
    body = <ProviderDownStatus run={child!} />;
  } else if (thread.status === 'working') {
    const status = thread.child_run_id
      ? taskLiveStatus(activity.view?.items ?? [], thread.child_run_id, t) : null;
    const parts = [t('room.running')];
    if (status) {
      parts.push(child?.status === 'waiting_children' ? t('activity.childDelegating') : status.activity);
      if (status.steps > 0) parts.push(t('room.steps', { count: status.steps }));
    }
    body = parts.join(' · ');
  } else if (thread.status === 'waiting_parent') {
    // Spec 055 §5: con đang hỏi cha ("A02 đang hỏi A01").
    body = t('room.askingParent', { from: refDisplay(thread.to_agent_ref).label, to: refDisplay(thread.from_agent_ref).label });
    tone = 'text-[var(--amber)]';
  } else if (thread.status === 'waiting_human') {
    body = holderLabel(thread);
    tone = thread.with_ref === viewer ? 'font-medium text-[var(--amber)]' : 'text-[var(--amber)]';
  } else if (thread.status === 'failed') {
    body = t('room.failed');
    tone = 'text-[var(--red)]';
  } else {
    const head = firstSentence(thread.result_preview);
    body = [t(thread.status === 'partial' ? 'room.partial' : 'room.done'), head, duration].filter(Boolean).join(' · ');
  }
  return (
    <span data-testid="task-status" data-status={thread.status} className={`flex min-w-0 items-center gap-1.5 text-xs ${tone}`}>
      {prefix}
      <span className="min-w-0 truncate">{body}</span>
    </span>
  );
}

/**
 * Tin giữa agent của một việc trong phòng (Spec 055 §2–3): "A02 → @A01 · <chữ>" — hỏi/đáp con ↔ cha, điều hướng (câu
 * tiến độ và kết quả của con chỉ ở dòng "⎿" của dòng việc và khung việc — U-04; component vẫn vẽ được chúng). "@A01" là
 * @nhắc theo màu của người nhận (`addressed_to`). Dòng nhẹ; bấm mở khung việc.
 */
export function AgentDialogueLine({ message, thread, onOpen }: {
  message: Message;
  thread: AgentThreadSummary;
  onOpen: (thread: AgentThreadSummary) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const humanize = useHumanizeRefs();
  const author = refDisplay(message.author_ref);
  const addressees = message.addressed_to ?? [];
  const to = addressees.map((ref) => refDisplay(addresseeId(ref)).label).join(', ');
  const raw = humanize(message.text ?? '');
  const text = message.kind === 'result' ? firstSentence(raw, 160) : raw;
  const verb = message.kind === 'progress' ? '' : t(`room.verb.${message.kind}`, { defaultValue: '' });
  return (
    <button type="button" onClick={() => onOpen(thread)} data-testid="agent-dialogue" data-kind={message.kind}
      id={`message-${message.message_id}`}
      aria-label={t('room.dialogueRegion', { from: author.label, to })}
      className="-ml-2 flex w-[calc(100%+0.5rem)] min-w-0 items-start gap-2 rounded-lg px-2 py-1 text-left text-[13px] leading-5 text-[var(--muted-foreground)] transition-colors hover:bg-[var(--secondary)]">
      {author.kind === 'user' ? <RefAvatar refId={message.author_ref} size="tiny" />
        : <AgentRefAvatar agentRef={message.author_ref} size={16} />}
      <span className="min-w-0 flex-1 break-words">
        <span data-testid="dialogue-head" className="font-medium text-[var(--foreground)]">
          {author.label}
          {addressees.map((ref, index) => (
            <React.Fragment key={ref}>{index === 0 ? ' → ' : ', '}<Mention refId={ref} /></React.Fragment>
          ))}
        </span>
        {verb && <span> · {verb}</span>}
        {text && <span>: <MentionText text={text} addressedTo={addressees} /></span>}
      </span>
    </button>
  );
}

export function TaskLine({ thread, runs, viewer, palette, active = false, controls, onOpen }: {
  thread: AgentThreadSummary;
  runs: Record<string, RunView>;
  viewer: string;
  palette: RequesterPalette;
  /** Việc đang mở trong khung việc. */
  active?: boolean;
  /** Spec 055 §4: nút Điều hướng/Dừng khi việc đang chạy cho viewer (ngoài nút mở khung việc). */
  controls?: React.ReactNode;
  onOpen: (thread: AgentThreadSummary) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const names = { from: refDisplay(thread.from_agent_ref).label, to: refDisplay(thread.to_agent_ref).label };
  const working = thread.status === 'working' || thread.status === 'waiting_human' || thread.status === 'waiting_parent';
  return (
    <section aria-label={t('room.taskRegion', names)} data-testid="task-line" data-thread={thread.thread_id}
      className="text-[13px]">
      <button
        type="button"
        onClick={() => onOpen(thread)}
        aria-pressed={active}
        title={thread.objective_preview}
        className={`-ml-2 flex w-[calc(100%+0.5rem)] min-w-0 flex-col gap-0.5 rounded-lg px-2 py-1.5 text-left transition-colors hover:bg-[var(--secondary)] ${active ? 'bg-[var(--secondary)]' : ''}`}
      >
        <span className="flex min-w-0 items-center gap-2">
          <span aria-hidden="true" className={`flex-none text-[10px] leading-none ${DOT[thread.status]}`}>●</span>
          <WithRequesterBadges refs={working && thread.requester_ref ? [thread.requester_ref] : []} palette={palette}>
            <AgentRefAvatar agentRef={thread.to_agent_ref} size={18} />
          </WithRequesterBadges>
          <span data-testid="task-head" className="flex-none font-medium text-[var(--foreground)]">
            {names.from} → <Mention refId={`agent:${thread.to_agent_ref}`} />
          </span>
          <span className="min-w-0 flex-1 truncate text-[var(--muted-foreground)]">· {thread.objective_preview}</span>
          <ContinuesPreviousWork thread={thread} />
        </span>
        <span className="pl-[26px]">
          <TaskStatusLine thread={thread} runs={runs} viewer={viewer} />
        </span>
      </button>
      {controls && <div className="pl-[26px] pt-1">{controls}</div>}
    </section>
  );
}
