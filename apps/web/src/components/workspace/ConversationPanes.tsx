import React from 'react';
import { useTranslation } from 'react-i18next';
import { Hash, X } from 'lucide';
import type { AgentThreadSummary, RoomView, RunView } from '../../api/client';
import { Skeleton } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { useMediaQuery } from './ConversationParts';
import type { RequesterPalette } from './RequesterChips';
import { TaskPanel, type ThreadSteer } from './TaskPanel';
import type { FollowUp } from './followUps';
import type { SentMessage } from './ConversationView';

/**
 * Khung bên phải của màn hội thoại: mỗi lúc chỉ một thứ — hồ sơ và cấu hình một agent (bấm agent trong chat, như sơ đồ
 * agent ở Workspace), agent chỉ có trong một đề xuất Template chưa duyệt (chip viền đứt, Spec 082; `ref` =
 * `proposed:agents:<id>`), một luồng việc, hoặc máy tính của agent (`id` = phiên, Spec 171 §1). Bảng Tiến độ đã bỏ
 * (20/10/2026).
 */
export type RightPane = null | { kind: 'thread'; id: string } | { kind: 'agent'; id: string } | { kind: 'proposed'; ref: string }
  | { kind: 'computer'; id: string };

/** Spec 055 §3: khung bên phải (Tiến độ hoặc một luồng) nằm cạnh chat từ độ rộng này; hẹp hơn (điện thoại) thì toàn trang. */
const TASK_PANEL_SIDE_QUERY = '(min-width: 1024px)';

/** Khung bên phải: hồ sơ agent, agent đang đề xuất hoặc luồng của một việc. Từ 1024px nằm cạnh chat (400px); hẹp hơn
 * thì toàn trang. */
export function ConversationRightPane({ pane, onChangePane, conversationId, runs, threads, viewerId, palette, steerFor, onFollowUpTask, sending, followUpsOf, pendingFollowUpsOf, onReply,
  onOpenNested, onOpenFull, renderAgentProfile, renderProposed, renderComputer }: {
  pane: RightPane;
  onChangePane: (pane: RightPane) => void;
  conversationId: string | null;
  runs: Record<string, RunView>;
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
  /** Máy tính của agent (`pane.kind = 'computer'`, id phiên): live view, tiếp quản, hoạt động. */
  renderComputer: (sessionId: string) => React.ReactNode;
}) {
  const { t } = useTranslation();
  const side = useMediaQuery(TASK_PANEL_SIDE_QUERY);
  const openTaskId = pane?.kind === 'thread' ? pane.id : null;
  const agentId = pane?.kind === 'agent' ? pane.id : null;
  const proposed = pane?.kind === 'proposed' ? renderProposed(pane.ref) : null;
  const computerId = pane?.kind === 'computer' ? pane.id : null;
  if (!agentId && !proposed && !computerId && !(conversationId && openTaskId)) return null;

  // Điện thoại: toàn trang, chừa `--chrome-top` cho các nút nổi (menu, tìm kiếm, chuông) như <main>.
  const frame = side
    ? 'flex max-h-full w-[min(400px,40%)] flex-none self-stretch overflow-hidden border-l border-[var(--border)] bg-[var(--card)]'
    : 'fixed inset-0 z-40 flex overflow-hidden bg-[var(--card)] pt-[var(--chrome-top)]';
  // Hồ sơ agent tự là một <aside> có nhãn "Hồ sơ <tên>"; khung chỉ là vỏ.
  if (agentId) return <div className={frame} data-testid="agent-profile-pane">{renderAgentProfile(agentId)}</div>;
  if (proposed) return <div className={frame}>{proposed}</div>;
  // Khung hình cần rộng hơn hồ sơ/luồng; vẫn là cột cạnh chat từ 1024px, nhỏ hơn thì toàn trang.
  if (computerId) {
    return (
      <div data-testid="computer-pane" className={side
        ? 'flex max-h-full w-[min(520px,45%)] flex-none self-stretch overflow-hidden border-l border-[var(--border)] bg-[var(--card)]'
        : frame}>
        {renderComputer(computerId)}
      </div>
    );
  }

  return (
    <aside aria-label={t('taskPanel.region')} className={frame}>
      {conversationId && openTaskId && (
        <TaskPanel key={openTaskId} conversationId={conversationId} threadId={openTaskId}
          devUser={viewerId} threads={threads} runs={runs} palette={palette} steerFor={steerFor}
          onFollowUp={onFollowUpTask} sending={sending}
          followUps={followUpsOf(openTaskId)}
          pendingFollowUps={pendingFollowUpsOf(openTaskId)}
          onReplyFollowUp={(run, text) => onReply(run, text)}
          onClose={() => onChangePane(null)} onOpenThread={onOpenNested}
          onOpenFull={onOpenFull} />
      )}
    </aside>
  );
}

/** Thanh đầu của phòng (Spec 055): luôn nằm đầu khung chat kèm tên phòng. Phòng mà danh sách phòng chưa tải xong (`room`
 * chưa có) vẫn là phòng: header ở trạng thái đang tải, không rơi về header của hội thoại riêng. */
export function RoomHeader({ room, bar }: {
  room?: RoomView;
  bar: React.ReactNode;
}) {
  const { t } = useTranslation();
  const loading = (
    <span role="status" data-testid="room-loading" className="flex min-w-0 items-center gap-2 text-[length:var(--chat-small)] font-normal text-[var(--muted-foreground)]">
      <Skeleton className="h-3 w-24" />
      <span className="sr-only">{t('chat.roomLoading')}</span>
    </span>
  );
  return (
    <div className="flex min-h-11 flex-none flex-wrap items-center gap-2 border-b border-[var(--border)] bg-[var(--background)] px-5 py-1.5">
      <h2 className="flex min-w-0 flex-1 items-center gap-1.5 text-[length:var(--chat-title)] font-bold text-[var(--foreground)]">
        <MorphIcon icon={Hash} size={15} className="flex-none text-[var(--muted-foreground)]" />
        {room ? <span className="truncate">{room.name}</span> : loading}
      </h2>
      {bar}
    </div>
  );
}
