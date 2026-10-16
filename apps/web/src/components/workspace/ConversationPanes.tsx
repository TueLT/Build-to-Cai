import React from 'react';
import { useTranslation } from 'react-i18next';
import { Hash, X } from 'lucide';
import type { AgentThreadSummary, Message, RoomView, RunView } from '../../api/client';
import { Skeleton } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { useMediaQuery } from './ConversationParts';
import type { RequesterPalette } from './RequesterChips';
import { RunSidePanel } from './RunStepsPanel';
import { TaskPanel, type ThreadSteer } from './TaskPanel';
import type { FollowUp } from './followUps';
import type { SentMessage } from './ConversationView';

/**
 * Khung bên phải của màn hội thoại: mỗi lúc chỉ một thứ — bảng Tiến độ, một luồng, hồ sơ một agent (bấm agent trong
 * chat, như sơ đồ agent ở Workspace), hoặc agent chỉ có trong một đề xuất Template chưa duyệt (chip viền đứt, Spec 082;
 * `ref` = `proposed:agents:<id>`). `from: 'progress'`: luồng mở từ Tiến độ, có nút quay lại Tiến độ.
 */
export type RightPane = null | { kind: 'progress' } | { kind: 'thread'; id: string; from?: 'progress' }
  | { kind: 'agent'; id: string } | { kind: 'proposed'; ref: string };

/** Spec 055 §3: khung bên phải (Tiến độ hoặc một luồng) nằm cạnh chat từ độ rộng này; hẹp hơn (điện thoại) thì toàn trang. */
const TASK_PANEL_SIDE_QUERY = '(min-width: 1024px)';

/** Khung bên phải: bảng Tiến độ (run gốc của yêu cầu gần nhất) hoặc luồng của một việc. Từ 1024px nằm cạnh chat (400px);
 * hẹp hơn thì toàn trang. */
export function ConversationRightPane({ pane, onChangePane, conversationId, latestRootRun, runs, messageByRunId,
  progressThreads, threads, viewerId, palette, steerFor, onFollowUpTask, sending, followUpsOf, pendingFollowUpsOf, onReply,
  onOpenNested, onOpenFull, renderAgentProfile, renderProposed }: {
  pane: RightPane;
  onChangePane: (pane: RightPane) => void;
  conversationId: string | null;
  /** Run gốc của yêu cầu gần nhất — nguồn của bảng Tiến độ. */
  latestRootRun?: RunView;
  runs: Record<string, RunView>;
  messageByRunId: Map<string, Message>;
  /** Việc của run gốc gần nhất (bảng Tiến độ). */
  progressThreads: AgentThreadSummary[];
  threads: AgentThreadSummary[];
  viewerId: string;
  palette: RequesterPalette;
  steerFor: (thread: AgentThreadSummary) => ThreadSteer | undefined;
  onFollowUpTask?: (thread: AgentThreadSummary, text: string) => void;
  sending: boolean;
  /** Lượt nhắn tiếp và tin đang gửi của chuỗi việc chứa việc đang mở. */
  followUpsOf: (threadId: string) => FollowUp[] | undefined;
  pendingFollowUpsOf: (threadId: string) => SentMessage[];
  onReply: (run: RunView, text: string) => void;
  onOpenNested: (threadId: string) => void;
  onOpenFull?: (threadId: string) => void;
  /** Hồ sơ agent (`pane.kind = 'agent'`). */
  renderAgentProfile: (agentId: string) => React.ReactNode;
  /** Agent đang đề xuất (`pane.kind = 'proposed'`); null khi đề xuất không còn (đã duyệt/từ chối) → không mở khung. */
  renderProposed: (ref: string) => React.ReactNode | null;
}) {
  const { t } = useTranslation();
  const side = useMediaQuery(TASK_PANEL_SIDE_QUERY);
  const openTaskId = pane?.kind === 'thread' ? pane.id : null;
  const showProgress = pane?.kind === 'progress' && !!latestRootRun;
  const agentId = pane?.kind === 'agent' ? pane.id : null;
  const proposed = pane?.kind === 'proposed' ? renderProposed(pane.ref) : null;
  if (!showProgress && !agentId && !proposed && !(conversationId && openTaskId)) return null;

  /* Bảng Tiến độ: header mỏng (tiêu đề + ✕, cùng kiểu header khung luồng) để đóng được cả khi khung chiếm toàn trang trên
     điện thoại. */
  const progress = showProgress && latestRootRun ? (
    <section className="flex h-full min-h-0 w-full flex-col" data-testid="progress-panel">
      <header className="flex items-center gap-2 border-b border-[var(--border)] px-4 py-2.5">
        <h2 className="min-w-0 flex-1 truncate text-[length:var(--chat-title)] font-bold text-[var(--foreground)]">
          {t('conversation.sidePanel.progress')}
        </h2>
        <button type="button" onClick={() => onChangePane(null)} aria-label={t('conversation.sidePanel.close')}
          title={t('conversation.sidePanel.close')}
          className="grid h-7 w-7 flex-none place-items-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
          <MorphIcon icon={X} size={15} />
        </button>
      </header>
      <div className="no-scrollbar min-h-0 flex-1 overflow-y-auto">
        <RunSidePanel rootRun={latestRootRun} runs={runs} messageByRunId={messageByRunId}
          threads={progressThreads} viewer={viewerId}
          onOpenThread={(threadId) => onChangePane({ kind: 'thread', id: threadId, from: 'progress' })} />
      </div>
    </section>
  ) : null;

  const frame = side
    ? 'flex max-h-full w-[min(400px,40%)] flex-none self-stretch overflow-hidden border-l border-[var(--border)] bg-[var(--card)]'
    : 'fixed inset-0 z-40 flex overflow-hidden bg-[var(--card)]';
  // Hồ sơ agent tự là một <aside> có nhãn "Hồ sơ <tên>"; khung chỉ là vỏ.
  if (agentId) return <div className={frame} data-testid="agent-profile-pane">{renderAgentProfile(agentId)}</div>;
  if (proposed) return <div className={frame}>{proposed}</div>;

  return (
    <aside aria-label={progress ? t('conversation.sidePanel.region') : t('taskPanel.region')} className={frame}>
      {progress ?? (conversationId && openTaskId && (
        <TaskPanel key={openTaskId} conversationId={conversationId} threadId={openTaskId}
          devUser={viewerId} threads={threads} runs={runs} palette={palette} steerFor={steerFor}
          onFollowUp={onFollowUpTask} sending={sending}
          followUps={followUpsOf(openTaskId)}
          pendingFollowUps={pendingFollowUpsOf(openTaskId)}
          onReplyFollowUp={(run, text) => onReply(run, text)}
          onClose={() => onChangePane(null)} onOpenThread={onOpenNested}
          onBack={pane?.kind === 'thread' && pane.from === 'progress' ? () => onChangePane({ kind: 'progress' }) : undefined}
          onOpenFull={onOpenFull} />
      ))}
    </aside>
  );
}

/** Thanh đầu của phòng (Spec 055): luôn nằm đầu khung chat kèm tên phòng. Phòng mà danh sách phòng chưa tải xong (`room`
 * chưa có) vẫn là phòng: header ở trạng thái đang tải, không rơi về header của hội thoại riêng. */
export function RoomHeader({ room, bar, withProgressToggle }: {
  room?: RoomView;
  bar: React.ReactNode;
  /** Có nút bảng tiến độ nổi ở góc phải: chừa chỗ cho nút. */
  withProgressToggle: boolean;
}) {
  const { t } = useTranslation();
  const loading = (
    <span role="status" data-testid="room-loading" className="flex min-w-0 items-center gap-2 text-[length:var(--chat-small)] font-normal text-[var(--muted-foreground)]">
      <Skeleton className="h-3 w-24" />
      <span className="sr-only">{t('chat.roomLoading')}</span>
    </span>
  );
  return (
    <div className={`flex min-h-11 flex-none flex-wrap items-center gap-2 border-b border-[var(--border)] bg-[var(--background)] py-1.5 pl-5 ${
      withProgressToggle ? 'pr-14' : 'pr-5'}`}>
      <h2 className="flex min-w-0 flex-1 items-center gap-1.5 text-[length:var(--chat-title)] font-bold text-[var(--foreground)]">
        <MorphIcon icon={Hash} size={15} className="flex-none text-[var(--muted-foreground)]" />
        {room ? <span className="truncate">{room.name}</span> : loading}
      </h2>
      {bar}
    </div>
  );
}
