import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatTime } from '../../lib/locale';
import { Persona } from '../../types/cai-workspace';
import type {
  AgentThreadSummary,
  ApiError,
  ConversationFileView,
  DebateJudgmentCommand,
  Message,
  ConversationView as ConversationResource,
  PlanView,
  RequestQueueView,
  RequestView,
  RoomView,
  RunActivityItem,
  RunView,
  TaskView,
} from '../../api/client';
import { PrivateAnswerNote, RoomBar, SharedAnswerNote, WithheldAnswer, type RunningTask } from './RoomParts';
import type { AgentOption } from '../../api/useDirectory';
import { UPLOAD_ACCEPT, type ComposerAttachment } from '../../api/useConversation';
import {
  ComposerAttachmentChips, ConversationFilesPanel, MessageAttachments, useFileDrop,
} from './FileAttachments';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { TypingIndicator } from './TypingIndicator';
import { useTypingPeers, useTypingReporter } from '../../api/useTyping';
import { useAnswerDrafts } from '../../api/useAnswerDrafts';
import { MessageDetails, SHOW_ANSWER_DETAILS } from './MessageDetails';
import {
  buildConversationTimeline, groupTraces, TASK_MESSAGE_TOOL, isAgentDialogue, isPlanMessage, threadsInWindow, type ActivityWindow,
  type TimelineEntry,
} from './conversationTimeline';
import { groupRows, localDay, type RowItem } from './messageRows';
import { AgentAvatarBox, DayDivider, MessageRow, UnreadDivider, useIsAgent } from './MessageRow';
import { AnswerActions } from './AnswerActions';
import { RunSidePanel } from './RunStepsPanel';
import { ActivityBlock, descendantRuns } from './ActivityBlock';
import { FollowUpStatus, TaskStatus, WaitClock } from './InlineAgentThread';
import { DelegationMessage } from './StepCards';
import { ResultLine, RunActivitySource, RunPlanSource, TaskMessageLine, TraceGroup } from './TurnTrace';
import {
  HashTaskMenu, PinnedTaskCards, hashNote, ownTasks, parseHashMessage, waitingOnRequester, type OwnTask,
} from './PinnedTasks';
import { RunDetailsMenu } from './RunDetailsMenu';
import type { SourceRefExt } from './sourceTree';
import { indexFollowUps } from './followUps';
import { TaskPanel, type ThreadSteer } from './TaskPanel';
import { RequesterFilter, requesterPalette, WithRequesterBadges } from './RequesterChips';
import { Mention, MentionColorProvider, MentionText, useMarkdownMentions } from './Mentions';
import { ApprovalDialog } from './ApprovalDialog';
import { AutoApprovalNote } from './AutoApprovalNote';
import { SummarizingNotice, summaryMarkerPositions, useConversationSummaries, withSummaryMarkers } from './HistorySummary';
import { DebatePanel } from './DebatePanel';
import { PlanCard } from './PlanCard';
import { useSkillSlashMenu, type LoadSkills } from './SkillSlashMenu';
import { ApprovalModeChip } from './ApprovalModeChip';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { taskStatusLabel, TERMINAL_RUN_STATUSES } from './apiLabels';
import { formatPausedSince } from './pausedSince';
import { MorphIcon } from '../common/MorphIcon';
import { Skeleton } from '../common/Loading';
import { ChatComposer } from '../common/ChatComposer';
import { Markdown } from '../common/Markdown';
import { CaiMascot } from '../common/CaiMascot';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';
import { isProviderWait } from './ProviderStatus';
import { TopbarPortal } from './TopbarSlot';
import { useChatLayout } from '../../lib/chatLayout';
// Spec 055 §4 (slice 2): hàng đợi theo requester, @agent, Áp dụng; Điều hướng/Dừng chỉ còn cạnh khung soạn (run con chưa
// có thẻ việc) — dòng lượt agent gốc đã bỏ hai nút (06/10).
import { ActiveTaskControls } from './ActiveTaskControls';
import { ApplyGuidanceButton } from './ApplyGuidanceButton';
import { useMentionPicker } from './MentionPicker';
import { QueuedNotice } from './QueuedNotice';
import { applyTarget, guidanceAgent, ownActiveRuns, type SteerTarget } from './steerTargets';
import { sameData } from '../../api/sameData';
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  AtSign,
  BarChart3,
  CornerUpLeft,
  X,
  FileText,
  FolderOpen,
  Hash,
  PanelRight,
  PanelRightClose,
  ListTodo,
  Paperclip,
  Pause,
  Play,
  SquareSlash,
  Zap,
} from 'lucide';

export interface SentMessage {
  localId: string;
  text: string;
  sentAt: string;
  requestId?: string;
  messageId?: string;
  error?: ApiError | null;
  /** Nhắn tiếp trong luồng của việc này (assignment): tin chỉ hiện trong khung luồng, không ở luồng chính. */
  followUpAssignmentId?: string;
  /** Mục A: các request của tin (nhắc nhiều agent → mỗi agent một request). */
  requestIds?: string[];
  /** Mục A: tin chỉ được lưu, không thành việc (phòng, không @ agent nào) — không có chấm "đang viết". */
  posted?: boolean;
}

interface ConversationViewProps {
  conversation: ConversationResource | null;
  targetAgentId: string;
  history: Message[];
  outbox: SentMessage[];
  requests: RequestView[];
  runs: Record<string, RunView>;
  sending: boolean;
  replyPending: boolean;
  error: ApiError | null;
  polling: boolean;
  pollExhausted: boolean;
  onResumePolling: () => void;
  /** `mentions` (Spec 055 §4): ref được @ trong tin (`agent:<id>`); đúng một agent → việc mới giao thẳng agent đó. */
  onSendMessage: (text: string, mentions?: string[]) => void;
  onOpenApproval: (proposalId: string) => void;
  /** `judgment`: phân xử có cấu trúc cho wait phân xử tranh luận (Spec 019). */
  onReply: (run: RunView, text: string, judgment?: DebateJudgmentCommand) => void;
  /** Spec 030 B1: hủy request đang chờ người (chỉ hiện cho requester); không truyền thì ẩn nút. */
  onCancelWaiting?: (request: RequestView) => void;
  /** Spec 045: tạm dừng request đang chạy của viewer (phím Esc khi đúng một việc của viewer đang chạy — Spec 062 bỏ nút
   * Tạm dừng, thẻ việc ghim thay); không truyền thì Esc không làm gì. */
  onPauseRequest?: (request: RequestView) => void;
  /** Spec 045: tiếp tục request đã tạm dừng, kèm chỉ dẫn mới (`text`) hoặc không. */
  onResumeRequest?: (request: RequestView, text?: string) => void;
  /** Spec 055 §4: Điều hướng riêng một run của request đang chạy của viewer (`sourceMessageId` khi "Áp dụng" tin của
   * người khác); không truyền thì ẩn nút Điều hướng/Áp dụng. */
  onSteerRun?: (request: RequestView, run: RunView, text: string, sourceMessageId?: string) => void;
  /** Spec 055 §4: Dừng riêng một run; không truyền thì ẩn nút Dừng. */
  onStopRun?: (run: RunView) => void;
  /** Wireframe 04/10: nhắn tiếp trong luồng của một việc đã xong — việc MỚI giao cùng agent, tiếp nối luồng đó
   * (`follow_up_assignment_id`); không truyền thì luồng đã xong chỉ xem. */
  onFollowUpTask?: (thread: AgentThreadSummary, text: string) => void;
  currentPersona: Persona;
  /** Nguồn skill cho menu "/"; chỉ gọi khi người dùng gõ "/". */
  loadSkills?: LoadSkills;
  /** Agent đích chọn được khi mở hội thoại mới (GET /agents). */
  agentOptions?: AgentOption[];
  /** Task viewer được xem: hiện việc giao cho người trong khối hoạt động. */
  tasks?: TaskView[];
  onOpenTask?: (task: TaskView) => void;
  /** Spec 026: file đang soạn kèm tin nhắn (chip) và thao tác; không truyền thì ẩn đính kèm. */
  attachments?: ComposerAttachment[];
  onAttachFiles?: (files: File[]) => void;
  onRemoveAttachment?: (localId: string) => void;
  onAttachExisting?: (file: ConversationFileView) => void;
  uploading?: boolean;
  /** Spec 037: trao đổi giữa agent của hội thoại (thẻ giao việc) và mở trang trao đổi. */
  threads?: AgentThreadSummary[];
  onOpenThread?: (conversationId: string, threadId: string) => void;
  /** Đã gửi quyết định ở pop-up phiếu duyệt: theo dõi run sau quyết định. */
  onDecisionAccepted?: (runId: string, revision: number) => void;
  /** Pop-up phiếu duyệt đóng (tải lại task/thông báo). */
  onApprovalClosed?: () => void;
  /** Spec 055: hội thoại là phòng (đầu phòng: thành viên, agent) và chia sẻ câu trả lời "xem riêng" với cả phòng. */
  room?: RoomView;
  onShareMessage?: (messageId: string) => Promise<void>;
}

/** Lỗi/backoff của request: câu hiển thị theo failure_code, next_attempt_at. */
function RequestNotices({ requests }: { requests: RequestView[] }) {
  const { t } = useTranslation();
  const notices = requests.flatMap((request): { id: string; text: string; tone: 'red' | 'amber' }[] => {
    if (request.status === 'failed') {
      const code = request.failure_code ?? 'unknown';
      const text = code === 'attempts_exhausted' || code === 'approval_expired' || code === 'history_too_long'
        ? t(`conversation.requestFailed.${code}`)
        : t('conversation.requestFailed.other', { code });
      return [{ id: request.request_id, text, tone: 'red' }];
    }
    if (request.next_attempt_at && !['finished', 'cancelled'].includes(request.status)) {
      const time = new Date(request.next_attempt_at);
      const label = Number.isNaN(time.getTime()) ? request.next_attempt_at : formatTime(time);
      return [{ id: request.request_id, text: t('conversation.retryAt', { time: label }), tone: 'amber' }];
    }
    return [];
  });
  if (!notices.length) return null;
  return (
    <div className="space-y-2">
      {notices.map((notice) => (
        <div
          key={notice.id}
          role={notice.tone === 'red' ? 'alert' : 'status'}
          className={`flex items-start gap-2 rounded-lg border p-3 text-[length:var(--chat-meta)] ${
            notice.tone === 'red'
              ? 'border-[var(--red)]/30 text-[var(--red)]'
              : 'border-[var(--amber)]/30 bg-[var(--amber-soft)] text-[var(--foreground)]'
          }`}
        >
          <MorphIcon icon={AlertCircle} size={14} className="mt-0.5 flex-none" />
          <span>{notice.text}</span>
        </div>
      ))}
    </div>
  );
}

/** Cây run (gốc + mọi cấp con) của request; rỗng khi chưa có run. */
function requestTree(request: RequestView, runs: Record<string, RunView>): RunView[] {
  const root = request.run_id ? runs[request.run_id] : undefined;
  return root ? [root, ...descendantRuns(root, runs).map((item) => item.run)] : [];
}

/** Request active đứng chờ người (Spec 030 B1): run gốc chưa kết thúc, không run nào đang chạy, có run chờ người. */
function isWaitingRequest(request: RequestView, runs: Record<string, RunView>): boolean {
  const tree = requestTree(request, runs);
  return request.status === 'active' && tree.length > 0 && !TERMINAL_RUN_STATUSES.includes(tree[0].status)
    && !tree.some((run) => run.status === 'running' || run.status === 'queued')
    && tree.some((run) => run.status === 'waiting_human');
}

/** Run chờ `input`/`access` của request active do chính viewer gửi (Spec 030 B3), theo thứ tự request (cũ trước): tin
 * trong khung soạn thành câu trả lời (Spec 062 D10: nhiều việc cùng hỏi → câu hỏi cũ nhất). */
function replyableWaits(requests: RequestView[], runs: Record<string, RunView>, viewerId: string): RunView[] {
  const waits: RunView[] = [];
  for (const request of requests) {
    if (request.status !== 'active') continue;
    // Spec 055 §6: câu hỏi `ask_member` trong phòng — người được hỏi trả lời được, cùng requester.
    const waiting = requestTree(request, runs).find(
      (run) => run.status === 'waiting_human' && ['input', 'access'].includes(run.wait_reason ?? '')
        && (request.requester_id === viewerId || (run.wait_reason === 'input' && run.wait_addressee === viewerId)));
    if (waiting) waits.push(waiting);
  }
  return waits;
}

/** Spec 045: request active của chính viewer đang chạy (chưa có run, hoặc cây còn run chạy) và chưa có yêu cầu tạm dừng. */
function runningOwnRequest(requests: RequestView[], runs: Record<string, RunView>, viewerId: string): RequestView | undefined {
  return requests.find((request) => {
    if (request.status !== 'active' || request.requester_id !== viewerId || request.pause_state) return false;
    const tree = requestTree(request, runs);
    // Spec 051: run chờ provider vẫn tính là đang chạy (tạm dừng chuyển nó sang `paused`).
    return tree.length === 0 || tree.some((run) => run.status === 'running' || run.status === 'queued'
      || isProviderWait(run));
  });
}

/** Spec 045: request active của chính viewer đang dừng (`pausing`) hoặc đã dừng (`paused`). */
function pausedOwnRequest(requests: RequestView[], viewerId: string): RequestView | undefined {
  return requests.find((request) => request.status === 'active' && request.requester_id === viewerId && !!request.pause_state);
}

/** Spec 029 §2: dòng mờ dưới tin nhắn đang xếp hàng — vì sao chưa chạy, kèm link tới phiếu duyệt/câu hỏi đang chờ. */
function QueueStatusLine({ queue, onOpenApproval }: {
  queue: RequestQueueView;
  onOpenApproval: (proposalId: string) => void;
}) {
  const { t } = useTranslation();
  const position = queue.position > 1 ? t('conversation.queue.position', { position: queue.position }) : '';
  const reason = !queue.ahead_request_id ? ''
    : queue.ahead_status === 'running' ? t('conversation.queue.running')
      : queue.wait_reason === 'approval'
        ? t(queue.waiting_on_viewer ? 'conversation.queue.approvalYou' : 'conversation.queue.approval')
        : queue.wait_reason === 'input'
          ? t(queue.waiting_on_viewer ? 'conversation.queue.inputYou' : 'conversation.queue.input')
          : queue.wait_reason === 'access' ? t('conversation.queue.access')
            : queue.wait_reason === 'paused' ? t('conversation.queue.paused')
              : t('conversation.queue.humanTask');
  const scrollToQuestion = () => {
    const target = queue.question_message_id ? document.getElementById(`message-${queue.question_message_id}`) : null;
    target?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
  };
  return (
    <div role="status" className="flex flex-wrap items-center gap-x-2 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">
      <span>{t('conversation.queue.label', { position })}{reason ? ` — ${reason}` : ''}</span>
      {queue.proposal_id && (
        <button type="button" className="underline underline-offset-2 hover:text-[var(--foreground)]"
          onClick={() => onOpenApproval(queue.proposal_id!)}>
          {t('conversation.queue.openApproval')}
        </button>
      )}
      {queue.question_message_id && (
        <button type="button" className="underline underline-offset-2 hover:text-[var(--foreground)]" onClick={scrollToQuestion}>
          {t('conversation.queue.openQuestion')}
        </button>
      )}
    </div>
  );
}

/** Spec 030 B1: nút hủy request đang chờ người, xác nhận một bước trước khi hủy. */
function CancelWaitingControl({ disabled, onConfirm }: { disabled: boolean; onConfirm: () => void }) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  if (!confirming) {
    return (
      <div className="flex">
        <button type="button" className="btn ghost !h-7 text-xs" disabled={disabled} onClick={() => setConfirming(true)}>
          {t('conversation.cancelWaiting.action')}
        </button>
      </div>
    );
  }
  return (
    <div role="group" aria-label={t('conversation.cancelWaiting.action')}
      className="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--border)] p-2 text-xs text-[var(--foreground)]">
      <span>{t('conversation.cancelWaiting.confirm')}</span>
      <button type="button" className="btn primary !h-7 text-xs" disabled={disabled}
        onClick={() => { setConfirming(false); onConfirm(); }}>
        {t('conversation.cancelWaiting.yes')}
      </button>
      <button type="button" className="btn ghost !h-7 text-xs" onClick={() => setConfirming(false)}>
        {t('conversation.cancelWaiting.no')}
      </button>
    </div>
  );
}

/** Lỗi/backoff của request có gì để hiện không (mục hệ thống chỉ chèn khi có). */
function hasRequestNotice(request: RequestView): boolean {
  return request.status === 'failed'
    || (!!request.next_attempt_at && !['finished', 'cancelled'].includes(request.status));
}

/** Thẻ gợi ý khi hội thoại trống; tiêu đề/mô tả/prompt lấy theo ngôn ngữ (conversation.starters.<key>). */
const starterCards = [
  { key: 'ask', icon: FileText },
  { key: 'plan', icon: ListTodo },
  { key: 'analyze', icon: BarChart3 },
  { key: 'tools', icon: Zap },
] as const;

/* Tin của agent (render markdown, cả bản nháp đang stream): chữ chạy tối đa ~900px (`.msg-body .markdown`), bảng và code
   block dùng hết chiều rộng của luồng (tự cuộn ngang). */
const AGENT_TEXT = 'w-full min-w-0 break-words text-[length:var(--chat-body)] leading-[1.6] text-[var(--foreground)]';
/** Nhãn phụ phía trên nội dung tin (điều hướng việc của ai, trả lời ai): 12px, màu meta. */
const MESSAGE_LABEL = 'flex items-center gap-1 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]';

/** Câu xác nhận của platform sau khi effect giao việc được áp dụng (`effect.applied` — backend/harness/runtime/messages.py):
 * thẻ giao việc đã nói trạng thái nên câu này là trùng (phản hồi #3), luồng chính ẩn nó. */
const HANDOFF_ACKS = new Set(['Đã chuyển việc và gửi thông báo cho người nhận.']);

/** Cách đáy vùng tin nhắn dưới ngưỡng này (px) thì coi như đang ở đáy: tin mới tới sẽ tự cuộn theo. */
const STICK_TO_BOTTOM_PX = 80;

/** Spec 055 §3: khung bên phải (Tiến độ hoặc một luồng) nằm cạnh chat từ độ rộng này; hẹp hơn (điện thoại) thì toàn trang. */
const TASK_PANEL_SIDE_QUERY = '(min-width: 1024px)';

/**
 * Khung bên phải của màn hội thoại: mỗi lúc chỉ một thứ — bảng Tiến độ hoặc một luồng. `from: 'progress'`: luồng mở từ
 * Tiến độ, có nút quay lại Tiến độ.
 */
type RightPane = null | { kind: 'progress' } | { kind: 'thread'; id: string; from?: 'progress' };

function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(query).matches);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, [query]);
  return matches;
}

/** Đã đọc tới tin nào (sequence) của hội thoại, theo trình duyệt: vạch "Tin mới" ở lần mở sau. Không có API "đã đọc"
 * nên chỉ là tiện ích theo máy; lỗi storage (chế độ riêng tư…) thì không có vạch. */
const SEEN_KEY = 'cai.chat.seen';

function readSeen(key: string | null): number | null {
  if (!key) return null;
  try {
    const raw = window.localStorage.getItem(key);
    const value = raw === null ? NaN : Number(raw);
    return Number.isFinite(value) ? value : null;
  } catch {
    return null;
  }
}

function writeSeen(key: string, sequence: number): void {
  try {
    if ((readSeen(key) ?? -1) < sequence) window.localStorage.setItem(key, String(sequence));
  } catch { /* chỉ là tiện ích hiển thị */ }
}

/** Một mục của luồng chính trước khi gom hàng: mục của dòng thời gian, tin đang gửi, chữ đang stream. */
type StreamValue =
  | { kind: 'entry'; entry: TimelineEntry }
  /** Dòng "đang làm" của lượt đang chạy, ngay sau mục mới nhất của request. */
  | { kind: 'live'; turn: Extract<TimelineEntry, { kind: 'activity' }> }
  | { kind: 'outbox'; message: SentMessage }
  | { kind: 'draft'; runId: string; text: string };

/** Dòng hoạt động rỗng (run gốc chưa đọc xong) — tham chiếu ổn định. */
const NO_ITEMS: RunActivityItem[] = [];
const NO_THREADS: AgentThreadSummary[] = [];
/** Dải "đang làm" hiện tối đa ngần này dòng; còn lại gom thành "và N việc khác". */
const LIVE_STRIP_MAX = 3;
/** Spec 062 §6: thẻ việc vừa xong còn "✓ Xong" ngần này mili giây rồi ẩn. */
const DONE_CARD_MS = 4000;

export const ConversationView: React.FC<ConversationViewProps> = ({
  conversation,
  targetAgentId,
  history,
  outbox,
  requests,
  onOpenApproval,
  runs,
  sending,
  replyPending,
  error,
  polling,
  pollExhausted,
  onResumePolling,
  onSendMessage,
  onReply,
  onCancelWaiting,
  onPauseRequest,
  onResumeRequest,
  onSteerRun,
  onStopRun,
  onFollowUpTask,
  currentPersona,
  loadSkills,
  agentOptions = [],
  tasks = [],
  onOpenTask,
  attachments = [],
  onAttachFiles,
  onRemoveAttachment,
  onAttachExisting,
  uploading = false,
  threads = [],
  onOpenThread,
  onDecisionAccepted,
  onApprovalClosed,
  room,
  onShareMessage,
}) => {
  const { t, i18n } = useTranslation();
  const refDisplay = useRefDisplay();
  // Spec 054 §6: chữ của tin agent (kể cả câu platform dựng) hiện tên hiển thị thay cho id agent/member.
  const humanize = useHumanizeRefs();
  /* Phiếu duyệt trong hội thoại mở thành pop-up tối giản (ApprovalDialog); "Xem chi tiết đầy đủ" mới mở màn duyệt đầy đủ
     (`onOpenApproval`). Agent xin duyệt lấy từ run đang chờ phiếu đó. */
  const [dialogProposalId, setDialogProposalId] = useState<string | null>(null);
  const openApproval = (proposalId: string) => setDialogProposalId(proposalId);
  const closeApproval = () => { setDialogProposalId(null); onApprovalClosed?.(); };
  const dialogProposer = dialogProposalId
    ? Object.values(runs).find((item) => item.proposal_id === dialogProposalId)?.agent_ref : undefined;
  const [inputValue, setInputValue] = useState('');
  const [composerMenuOpen, setComposerMenuOpen] = useState(false);
  const composerMenuRef = useRef<HTMLDivElement>(null);
  const composerMenuButtonRef = useRef<HTMLButtonElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [filesPanelOpen, setFilesPanelOpen] = useState(false);
  const canAttach = !!onAttachFiles;
  const drop = useFileDrop((files) => onAttachFiles?.(files), canAttach);

  // Menu "+" đóng khi bấm ra ngoài hoặc nhấn Esc (Esc trả focus về nút "+").
  useEffect(() => {
    if (!composerMenuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!composerMenuRef.current?.contains(event.target as Node)) setComposerMenuOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setComposerMenuOpen(false);
      composerMenuButtonRef.current?.focus();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [composerMenuOpen]);
  // Cài đặt › Giao diện chat: "Slack – sát trái" bỏ cột giữa, luồng tin và ô soạn trải hết chiều ngang (màn trống vẫn ở giữa).
  const chatLayout = useChatLayout();
  // Mặc định đóng ở mọi kích thước (khối hoạt động trong luồng tin đã có tiến độ); nút trên header mở Tiến độ, bấm việc
  // mở luồng — luồng thay vào chỗ Tiến độ, không mở thêm cột.
  const [rightPane, setRightPane] = useState<RightPane>(null);
  const progressOpen = rightPane?.kind === 'progress';
  const scrollRef = useRef<HTMLDivElement>(null);
  const composerInputRef = useRef<HTMLTextAreaElement>(null);
  // Người dùng đang ở đáy (hoặc vừa gửi tin) thì tin mới kéo theo; đã cuộn lên đọc tin cũ thì giữ nguyên chỗ.
  const stickToBottom = useRef(true);
  const lastScrollTop = useRef(0);
  const [atBottom, setAtBottom] = useState(true);
  // Mép luồng tin mờ dần (như Claude desktop) ở phía còn nội dung bị cuộn khuất: trên khi đã cuộn khỏi đầu, dưới khi chưa tới đáy;
  // ở đỉnh/đáy thì không mờ để tin đầu và tin cuối rõ.
  const [scrolled, setScrolled] = useState(false);
  // Tin mới nhất lúc người dùng rời đáy (null = đang ở đáy).
  const [awaySequence, setAwaySequence] = useState<number | null>(null);
  const answerDrafts = useAnswerDrafts(conversation?.conversation_id ?? null, history, runs, currentPersona.id);

  // Vạch "Tin mới": đã đọc tới đâu ở lần mở trước (chụp lúc mở), rồi ghi lại tin mới nhất đang thấy.
  const seenKey = conversation ? `${SEEN_KEY}.${currentPersona.id}.${conversation.conversation_id}` : null;
  const [unreadAfter] = useState(() => readSeen(seenKey));
  // Các phép tính trên cả history/requests dưới đây bọc useMemo: không chạy lại theo từng phím gõ ở khung soạn.
  const latestSequence = React.useMemo(() => history.reduce((max, message) => Math.max(max, message.sequence), -1), [history]);
  useEffect(() => {
    if (seenKey && latestSequence >= 0) writeSeen(seenKey, latestSequence);
  }, [seenKey, latestSequence]);

  const messageByRunId = React.useMemo(() => {
    const map = new Map<string, Message>();
    // Spec 037: câu hỏi/duyệt của run con và câu người trả lời (có `thread_id`) không phải đầu ra của run.
    for (const message of history) {
      // Spec 054: câu tiến độ không phải đầu ra của run.
      if (message.run_id && !message.thread_id && message.kind !== 'progress') map.set(message.run_id, message);
    }
    return map;
  }, [history]);

  const threadById = React.useMemo(() => new Map(threads.map((thread) => [thread.thread_id, thread])), [threads]);
  /** Spec 066 §4: đoạn mới nhất của chuỗi việc tiếp nối chứa việc này (khung soạn/nhắn tiếp của luồng theo đoạn đó). */
  const latestOfChain = React.useMemo(() => {
    // Gốc chuỗi → đoạn tạo sau cùng (bằng giờ thì đoạn đứng sau trong danh sách, như sort ổn định rồi lấy phần tử cuối).
    const latest = new Map<string, { id: string; at: number }>();
    for (const thread of threads) {
      const root = thread.thread_root_id ?? thread.thread_id;
      const at = Date.parse(thread.created_at) || 0;
      const current = latest.get(root);
      if (!current || at >= current.at) latest.set(root, { id: thread.thread_id, at });
    }
    return latest;
  }, [threads]);
  const chainLatest = (threadId: string): string => {
    const root = threadById.get(threadId)?.thread_root_id ?? threadId;
    return latestOfChain.get(root)?.id ?? threadId;
  };
  /* Nhắn tiếp trong luồng (request mới cùng agent, `follow_up_assignment_id`): tin của các lượt này chỉ ở khung luồng của
     việc gốc; luồng chính chỉ có thẻ việc ("N trao đổi tiếp" + trạng thái). */
  const followUps = React.useMemo(() => indexFollowUps(requests, history, runs), [requests, history, runs]);
  const mainRequests = React.useMemo(() => requests.filter((request) => !followUps.requestIds.has(request.request_id)),
    [requests, followUps]);
  const mainHistory = React.useMemo(() => history.filter((message) => !followUps.messageIds.has(message.message_id)),
    [history, followUps]);
  const mainThreads = React.useMemo(() => threads.filter((thread) => !thread.request_id
    || !followUps.requestIds.has(thread.request_id)), [threads, followUps]);

  /* Phản hồi #3: run đã có thẻ giao việc được duyệt (phiếu effect đã duyệt hoặc mục tự duyệt) — câu "Đã chuyển việc…" cuối
     run là trùng, ẩn; việc giao cho người của run hiện trạng thái ngay trên thẻ. Backend thôi gửi câu này thì không có gì
     để ẩn. */
  const handoffRuns = React.useMemo(() => new Set(history.flatMap((message) => (message.run_id && (
    (message.kind === 'approval' && !isPlanMessage(message) && message.decision?.choice === 'approve')
    || message.kind === 'auto_approval')) ? [message.run_id] : [])), [history]);
  const hiddenAcks = React.useMemo(() => new Set(history.flatMap((message) => (message.run_id
    && handoffRuns.has(message.run_id) && message.message_id === `msg:${message.run_id}:final`
    && HANDOFF_ACKS.has((message.text ?? '').trim()) ? [message.message_id] : []))), [history, handoffRuns]);

  /* Chỉ mục tra cứu dựng một lần cho mỗi lần dữ liệu đổi: phần vẽ từng tin/lượt tra theo id thay vì quét lại cả danh sách
     (trước đây mỗi tin một lần `requests.find`/`history.find`/`tasks.filter` — O(n²) theo độ dài hội thoại). */
  const requestIndex = React.useMemo(() => {
    const byId = new Map<string, RequestView>();
    const byRun = new Map<string, RequestView>();
    const order = new Map<string, number>();
    requests.forEach((request, index) => {
      byId.set(request.request_id, request);
      order.set(request.request_id, index);
      // Như `requests.find(item => item.run_id === …)`: giữ request đầu tiên của run.
      if (request.run_id && !byRun.has(request.run_id)) byRun.set(request.run_id, request);
    });
    return { byId, byRun, order };
  }, [requests]);
  const messageById = React.useMemo(() => new Map(history.map((message) => [message.message_id, message])), [history]);
  const threadsByRoot = React.useMemo(() => {
    const map = new Map<string, AgentThreadSummary[]>();
    for (const thread of threads) map.set(thread.root_run_id, [...(map.get(thread.root_run_id) ?? []), thread]);
    return map;
  }, [threads]);
  const threadsOfRoot = (runId: string) => threadsByRoot.get(runId) ?? NO_THREADS;
  // Việc giao cho người theo run nguồn (thẻ giao việc) và danh sách task cho khối hoạt động (bỏ việc đã có thẻ).
  const userTasksByRun = React.useMemo(() => {
    const map = new Map<string, TaskView[]>();
    for (const task of tasks) {
      if (task.source_run_id && task.assignee_kind === 'user') map.set(task.source_run_id, [...(map.get(task.source_run_id) ?? []), task]);
    }
    return map;
  }, [tasks]);
  const blockTasks = React.useMemo(() => tasks.filter((task) => !task.source_run_id || !handoffRuns.has(task.source_run_id)),
    [tasks, handoffRuns]);
  // Tin "message" của từng người theo thứ tự sequence (câu hỏi mà một câu trả lời trả lời — mục G).
  const askedByAuthor = React.useMemo(() => {
    const map = new Map<string, Message[]>();
    for (const item of mainHistory) {
      if ((item.kind ?? 'message') !== 'message') continue;
      map.set(item.author_ref, [...(map.get(item.author_ref) ?? []), item]);
    }
    return map;
  }, [mainHistory]);

  /* Spec 055 §3 — "cho ai": thanh màu requester trên câu trả lời của agent, chấm màu trên avatar agent đang làm, "Lọc theo
     người"; hội thoại chỉ có một requester (hội thoại riêng) thì ẩn. */
  // Spec 055 §3/§6: thanh màu/huy hiệu/lọc chỉ trong phòng; màu theo `color_index` của thành viên phòng.
  const isRoom = conversation?.kind === 'room' || !!room;
  const palette = React.useMemo(() => requesterPalette(requests, threads, { room: isRoom, members: room?.members }),
    [requests, threads, isRoom, room]);
  // Spec 060: chỉ phòng có nhiều người mới cần chỉ báo "đang nhập"; hội thoại riêng chỉ có một người.
  const typingPeers = useTypingPeers(conversation?.conversation_id ?? null, currentPersona.id, isRoom);
  const typingReporter = useTypingReporter(conversation?.conversation_id ?? null, currentPersona.id, isRoom);
  // @nhắc, avatar, thanh màu của người theo cùng màu thành viên; agent theo màu avatar.
  const personHue = React.useCallback((ref: string) => palette.tone(ref).hue, [palette]);
  const markdownMentions = useMarkdownMentions();
  /** Requester của một mục: requester của yêu cầu chứa mục; tin lẻ theo `requester_ref` hoặc người gửi. */
  const entryRequester = (entry: TimelineEntry): string | undefined => {
    if (entry.request) return entry.request.requester_id;
    if (entry.kind !== 'message') return undefined;
    return entry.message.requester_ref
      ?? (palette.ids.includes(entry.message.author_ref) ? entry.message.author_ref : undefined);
  };
  const [requesterFilter, setRequesterFilter] = useState('');
  const activeFilter = palette.show && palette.ids.includes(requesterFilter) ? requesterFilter : '';
  /** Agent → requester mà agent đang làm cho (request active của agent gốc, việc đang chạy của agent con). */
  const workingFor = React.useMemo(() => {
    const map = new Map<string, string[]>();
    const add = (agent: string, requester: string | null | undefined) => {
      if (requester) map.set(agent, [...new Set([...(map.get(agent) ?? []), requester])]);
    };
    for (const request of requests) {
      const root = request.run_id ? runs[request.run_id] : undefined;
      if (request.status === 'active' && root && !TERMINAL_RUN_STATUSES.includes(root.status)) {
        add(root.agent_ref, request.requester_id);
      }
    }
    for (const thread of threads) {
      if (['working', 'waiting_human', 'waiting_parent'].includes(thread.status)) add(thread.to_agent_ref, thread.requester_ref);
    }
    return map;
  }, [requests, runs, threads]);

  /* Spec 054 §3c: dòng thời gian theo thứ tự xảy ra (không ghim): tin người dùng, câu tiến độ, thẻ kế hoạch, thẻ việc của
     agent (Spec 055), dòng lượt (theo đoạn, tách quanh chỉ dẫn của người dùng), tin chờ duyệt, câu trả lời cuối — xem
     `conversationTimeline`. Wireframe 04/10: dòng lượt đứng trên các thẻ việc của lượt. */
  /* Spec 062 (D19, D22): vết theo thời gian của lượt — dòng hoạt động và kế hoạch (các bản) của từng run gốc, đọc qua
     `RunActivitySource` / `RunPlanSource` (dùng chung bộ đệm với dòng lượt và thẻ kế hoạch). */
  const [activityByRun, setActivityByRun] = useState<Record<string, RunActivityItem[]>>({});
  const [planByRun, setPlanByRun] = useState<Record<string, PlanView | null>>({});
  const noteActivity = React.useCallback((runId: string, items: RunActivityItem[]) => {
    setActivityByRun((current) => (sameData(current[runId], items) ? current : { ...current, [runId]: items }));
  }, []);
  const notePlan = React.useCallback((runId: string, plan: PlanView | null) => {
    setPlanByRun((current) => (runId in current && sameData(current[runId], plan) ? current : { ...current, [runId]: plan }));
  }, []);
  const rootRuns = React.useMemo(() => [...new Map(mainRequests.flatMap((request) => {
    const root = request.run_id ? runs[request.run_id] : undefined;
    return root ? [[root.run_id, root] as const] : [];
  })).values()], [mainRequests, runs]);
  const timeline = React.useMemo(() => buildConversationTimeline(mainHistory, mainRequests, runs, mainThreads,
    activeFilter || undefined, { activity: activityByRun, plans: planByRun }),
  [mainHistory, mainRequests, runs, mainThreads, activeFilter, activityByRun, planByRun]);
  // Sửa đổi 12/10/2026: lọc mục không hiện trước, rồi gộp các việc liền nhau của agent gốc thành một dòng nhóm.
  const entries = React.useMemo(() => groupTraces(timeline.entries.filter((entry) => {
    if (entry.kind === 'notices') return hasRequestNotice(entry.request);
    if (entry.kind === 'message') return !hiddenAcks.has(entry.message.message_id);
    return true;
  })), [timeline, hiddenAcks]);
  /* Mục G: dòng lượt đã xong gắn vào tin cuối của agent gốc trong lượt (câu trả lời, câu hỏi, phiếu) — tin đó bị ẩn thì
     dòng lượt đứng riêng. Dòng lượt đang chạy đi theo cuối lượt như Claude (user yêu cầu 07/10, thay "ngay dưới tin của
     người gửi" của 06/10): đứng ngay sau mục mới nhất của request (tin người gửi, tin giao việc, câu tiến độ, thẻ kế
     hoạch…), nên agent giao thêm việc thì dòng xuống theo; request chưa có mục nào thì vẫn ở dải trên khung soạn. */
  const { attachedTurns, liveAfter, liveTurns } = React.useMemo(() => {
    const visible = new Set(entries.flatMap((entry) => (entry.kind === 'message' ? [entry.message.message_id] : [])));
    const attached = new Map<string, Extract<TimelineEntry, { kind: 'activity' }>>();
    const after = new Map<string, Extract<TimelineEntry, { kind: 'activity' }>[]>();
    const live: Extract<TimelineEntry, { kind: 'activity' }>[] = [];
    const lastOfRequest = new Map<string, string>();
    for (const entry of entries) {
      if ((entry.kind === 'message' || entry.kind === 'task' || entry.kind === 'plan' || entry.kind === 'trace'
        || entry.kind === 'traces' || entry.kind === 'result') && entry.request) {
        lastOfRequest.set(entry.request.request_id, entry.key);
      }
    }
    for (const entry of entries) {
      if (entry.kind !== 'activity') continue;
      const anchor = entry.live ? lastOfRequest.get(entry.request.request_id) : undefined;
      if (anchor) after.set(anchor, [...(after.get(anchor) ?? []), entry]);
      else if (entry.live) live.push(entry);
      else if (entry.attachTo && visible.has(entry.attachTo)) attached.set(entry.attachTo, entry);
    }
    return { attachedTurns: attached, liveAfter: after, liveTurns: live };
  }, [entries]);
  // Spec 055 §7: mốc "Đã tóm tắt N lượt trước" sau tin cuối đã được tóm.
  const summaries = useConversationSummaries(conversation?.conversation_id ?? null, currentPersona.id, history, requests);
  const summaryPositions = React.useMemo(() => summaryMarkerPositions(entries, summaries), [entries, summaries]);
  const summaryAgentLabel = summaries.length > 1 ? (agentId: string) => refDisplay(agentId).label : undefined;
  /** Dòng lượt cuối của mỗi run (khóa hàng để cuộn tới, khóa trạng thái mở/thu) — "Xem các bước", "Việc đang chạy". */
  const turnOfRun = React.useMemo(() => {
    const map = new Map<string, { key: string; stateKey: string }>();
    for (const entry of entries) {
      if (entry.kind === 'activity') {
        map.set(entry.run.run_id, { key: entry.key, stateKey: entry.current ? `${entry.run.run_id}:current` : entry.key });
      }
    }
    return map;
  }, [entries]);
  const showTurn = (runId: string) => {
    const turn = turnOfRun.get(runId);
    if (!turn) return;
    document.getElementById(`turn-${turn.key}`)?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
  };
  /** Cuộn tới một tin và nháy nền ngắn (câu hỏi được trích trên câu trả lời — mục G). */
  const jumpToMessage = (messageId: string) => {
    const target = document.getElementById(`message-${messageId}`);
    if (!target) return;
    target.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
    target.classList.add('msg-flash');
    window.setTimeout(() => target.classList.remove('msg-flash'), 1600);
  };
  /* Mục A: tin nhắc nhiều agent có nhiều request — nhớ các request của tin mình đã gửi (receipt) để báo "đang xếp hàng"
     cho từng việc, cả sau khi tin đã có trong history. */
  const sentRequests = useRef(new Map<string, string[]>());
  for (const item of outbox) {
    if (item.messageId && item.requestIds?.length) sentRequests.current.set(item.messageId, item.requestIds);
  }

  /* Spec 055 §3: bấm thẻ việc (hoặc bước giao việc) mở khung luồng của việc — bên phải trên desktop, toàn trang trên điện
     thoại; việc lồng mở tiếp trong cùng khung. */
  const openTaskId = rightPane?.kind === 'thread' ? rightPane.id : null;
  const openTask = (threadId: string) => setRightPane({ kind: 'thread', id: threadId });
  const openTaskFromProgress = (threadId: string) => setRightPane({ kind: 'thread', id: threadId, from: 'progress' });
  // Việc lồng / việc cấp trên mở trong cùng khung: giữ nguồn mở (nút quay lại Tiến độ) của luồng đang mở.
  const openNestedTask = (threadId: string) => setRightPane((current) =>
    ({ kind: 'thread', id: threadId, from: current?.kind === 'thread' ? current.from : undefined }));
  const taskPanelSide = useMediaQuery(TASK_PANEL_SIDE_QUERY);

  const slash = useSkillSlashMenu({ value: inputValue, setValue: setInputValue, agentId: targetAgentId, loadSkills });
  // Spec 055 §4: menu "@" (nhắc agent → giao thẳng); khi mở thì nhận phím thay menu "/".
  // Phòng (Spec 055 §6): nhắc được agent của phòng và thành viên phòng (trừ chính mình); agent chính đứng đầu (phản hồi #15).
  const mentionAgents = room
    ? agentOptions.filter((agent) => agent.agent_id === room.lead_agent_id || room.agent_ids.includes(agent.agent_id))
    : agentOptions;
  const mention = useMentionPicker({ value: inputValue, setValue: setInputValue, agents: mentionAgents,
    members: room?.members.filter((member) => member.principal_id !== currentPersona.id),
    leadAgentId: room?.lead_agent_id ?? conversation?.target_agent_id });
  const picker = mention.open ? mention : slash;
  // Spec 055 §4: việc đang chạy của viewer (Điều hướng/Dừng) và đích của "Áp dụng".
  const canSteer = !!(onSteerRun || onStopRun);
  const steerTargets = React.useMemo(() => (canSteer ? ownActiveRuns(requests, runs, currentPersona.id) : []),
    [canSteer, requests, runs, currentPersona.id]);
  const agentIds = React.useMemo(() => new Set([...agentOptions.map((agent) => agent.agent_id),
    ...Object.values(runs).map((run) => run.agent_ref)]), [agentOptions, runs]);
  const isAgent = useIsAgent(agentIds);
  const steerTarget = (target: SteerTarget, text: string, sourceMessageId?: string) =>
    onSteerRun?.(target.request, target.run, text, sourceMessageId);
  /* Spec 055 §3–4: dòng lượt agent gốc không có Điều hướng/Dừng (user bỏ 06/10; dừng bằng nút Tạm dừng ở khung soạn);
     việc agent giao có ở khung luồng; danh sách cạnh khung soạn chỉ còn việc không có chỗ nào khác (run con chưa có thẻ
     việc). */
  const composerTargets = React.useMemo(() => {
    const taskRunIds = new Set(threads.flatMap((thread) => (thread.child_run_id ? [thread.child_run_id] : [])));
    const pendingRunIds = new Set(timeline.pending.flatMap((request) => (request.run_id ? [request.run_id] : [])));
    return steerTargets.filter((target) => !taskRunIds.has(target.run.run_id)
      && !(target.depth === 0 && (turnOfRun.has(target.run.run_id) || pendingRunIds.has(target.run.run_id))));
  }, [steerTargets, threads, timeline.pending, turnOfRun]);
  const steerFor = (thread: AgentThreadSummary): ThreadSteer | undefined => {
    const latest = followUps.byThread.get(thread.thread_id)?.slice(-1)[0];
    const followUpRun = latest?.request?.run_id;
    const target = (thread.child_run_id ? steerTargets.find((item) => item.run.run_id === thread.child_run_id) : undefined)
      ?? (followUpRun ? steerTargets.find((item) => item.run.run_id === followUpRun) : undefined);
    return target ? { run: target.run, onSteer: (text) => steerTarget(target, text), onStop: (run) => onStopRun?.(run) }
      : undefined;
  };

  /* Dòng lượt của một đoạn trong request (Spec 054 §3c; Spec 062 D21): chỉ còn khi lượt đang chạy/đang chờ (cuối lượt
     hoặc dải trên khung soạn) và khi lượt lỗi/bị hủy — việc của lượt là các dòng vết trong luồng. Mục cần người dùng hành
     động (phân xử tranh luận đang chờ, hủy request đang chờ, việc giao cho người chưa xong) luôn hiện ở khối đang chạy.
     `window`: chỉ việc giao trong đoạn này; `current = false` là đoạn đã kết thúc. `traced`: dòng nằm trong luồng có vết. */
  const renderActivity = (run: RunView, key: string, window: ActivityWindow = { from: null, until: null },
    current = true, notes: Message[] = [], endedAsking?: string | null,
    { strip = false, traced = false }: { strip?: boolean; traced?: boolean } = {}) => {
    const request = requestIndex.byRun.get(run.run_id);
    const cancellable = !!onCancelWaiting && !!request && request.requester_id === currentPersona.id
      && isWaitingRequest(request, runs);
    const tree = [run, ...descendantRuns(run, runs).map((item) => item.run)];
    const judging = (item: RunView) => item.status === 'waiting_human' && item.wait_reason === 'input'
      && (item.wait_id ?? '').includes(':debate-judgment:');
    // Tranh luận (Spec 019): tổng hợp mặc định, mở rộng theo vòng, phân xử khi chờ requester.
    const debate = (item: RunView) => (
      <DebatePanel key={`debate-${item.run_id}`} run={item} devUser={currentPersona.id}
        busy={sending || replyPending} onJudge={onReply} />
    );
    const pendingDebates = current ? tree.filter((item) => item.has_debate && judging(item)) : [];
    const actions = pendingDebates.length > 0 || cancellable ? (
      <>
        {pendingDebates.map(debate)}
        {cancellable && (
          <CancelWaitingControl disabled={sending || replyPending} onConfirm={() => onCancelWaiting!(request!)} />
        )}
      </>
    ) : undefined;
    // Spec 055: việc đã giao là thẻ việc riêng trong dòng thời gian; khối chỉ dùng để nói "n/N việc xong".
    const teamThreads = threadsInWindow(threads, window)
      .filter((thread) => !thread.parent_thread_id && thread.root_run_id === run.run_id)
      .sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
    return (
      <ActivityBlock
        key={key}
        rootRun={run}
        runs={runs}
        onOpenApproval={openApproval}
        // Việc giao cho người của run đã có thẻ giao việc (trạng thái nhận việc ở thẻ) thì không lặp ở khối.
        tasks={blockTasks}
        onOpenTask={onOpenTask}
        threads={teamThreads}
        viewer={currentPersona.id}
        requester={request?.requester_id}
        actions={actions}
        current={current}
        notes={notes}
        window={window}
        endedAsking={endedAsking}
        traced={traced}
        // Nguồn của vết đã đọc dòng hoạt động (Spec 062): dòng lượt không tự đọc lại.
        items={activityByRun[run.run_id] ?? NO_ITEMS}
        strip={strip ? { requesterName: palette.show && request ? refDisplay(request.requester_id).label : null } : undefined}
      />
    );
  };
  /* Tranh luận đã kết thúc (Spec 019; trước ở "Chi tiết công việc"): dưới câu trả lời của lượt, thu gọn mặc định. Sửa đổi
     12/10/2026: thẻ "Code đã chạy trong sandbox" bỏ — code + output xem ở dòng vết "Chạy code" (bấm dòng). */
  const turnExtras = (run: RunView) => {
    const tree = [run, ...descendantRuns(run, runs).map((item) => item.run)];
    const debates = tree.filter((item) => item.has_debate && !(item.status === 'waiting_human'
      && item.wait_reason === 'input' && (item.wait_id ?? '').includes(':debate-judgment:')));
    if (!debates.length) return null;
    return (
      <div className="mt-2 space-y-2">
        {debates.map((item) => (
          <DebatePanel key={`debate-${item.run_id}`} run={item} devUser={currentPersona.id}
            busy={sending || replyPending} onJudge={onReply} />
        ))}
      </div>
    );
  };
  /* Kế hoạch (Spec 042): tin kế hoạch nằm theo dòng thời gian, tại chỗ tin kế hoạch (thay cho tin lặp các bước). Spec 062
     §1–2: tin chữ + thanh duyệt; có bản đã duyệt thì khối thẻ bước ngay dưới, bấm thẻ mở luồng của bước. */
  const renderPlan = (run: RunView, key: string, anchorId?: string, revision?: number) => (
    <div key={key} id={anchorId ? `message-${anchorId}` : undefined} className="msg-prose">
      <PlanCard run={run} runs={runs} devUser={currentPersona.id} onDecided={onDecisionAccepted}
        threads={threadsOfRoot(run.run_id)} activeThreadId={openTaskId}
        onOpenThread={(thread) => openTask(thread.thread_id)} revision={revision} />
    </div>
  );

  const scrollToBottom = React.useCallback((behavior: ScrollBehavior) => {
    const element = scrollRef.current;
    if (!element) return;
    if (typeof element.scrollTo === 'function') element.scrollTo({ top: element.scrollHeight, behavior });
    else element.scrollTop = element.scrollHeight;
  }, []);
  /* Bám đáy khi khối trong luồng cao lên (ResizeObserver — bắn nhiều lần khi khối hoạt động/bảng mở rộng, ảnh tải xong):
     gộp thành MỘT lần đọc scrollHeight + cuộn ở khung hình kế, không ép trình duyệt tính layout nhiều lần mỗi khung hình.
     Tin mới và chữ stream vẫn cuộn ngay trong commit của chúng (effect bên dưới). */
  const stickFrame = useRef(0);
  const stickToBottomSoon = React.useCallback(() => {
    if (stickFrame.current) return;
    if (typeof requestAnimationFrame !== 'function') { scrollToBottom('auto'); return; }
    stickFrame.current = requestAnimationFrame(() => {
      stickFrame.current = 0;
      if (stickToBottom.current) scrollToBottom('auto');
    });
  }, [scrollToBottom]);
  useEffect(() => () => { if (stickFrame.current) cancelAnimationFrame(stickFrame.current); }, []);
  // Chỉ cuộn lên mới bỏ bám đáy: cuộn xuống do chương trình (smooth) đi qua vị trí giữa không làm mất bám đáy.
  const handleScroll = () => {
    const element = scrollRef.current;
    if (!element) return;
    const nearBottom = element.scrollHeight - element.scrollTop - element.clientHeight < STICK_TO_BOTTOM_PX;
    if (nearBottom) stickToBottom.current = true;
    else if (element.scrollTop < lastScrollTop.current) stickToBottom.current = false;
    lastScrollTop.current = element.scrollTop;
    setAtBottom(nearBottom);
    setScrolled(element.scrollTop > 0);
    setAwaySequence((value) => (nearBottom ? null : value ?? latestSequence));
  };
  /* Nút "↓ N tin mới" (kiểu Slack): tin của người khác/agent tới sau lúc rời đáy — không tính câu tiến độ và trao đổi giữa
     agent chỉ nằm trong luồng của việc. */
  const newBelow = React.useMemo(() => (awaySequence === null ? 0 : mainHistory.filter((message) => message.sequence > awaySequence
    && message.author_ref !== currentPersona.id && message.kind !== 'progress'
    && (!isAgentDialogue(message) || message.kind === 'delegation')).length), [awaySequence, mainHistory, currentPersona.id]);
  // Chữ đang stream (Spec 021): mỗi đoạn mới chỉ cuộn tức thì, không smooth, để không chồng animation cuộn.
  const draftLength = answerDrafts.reduce((total, draft) => total + draft.text.length, 0);
  /* Đang bám đáy thì tin mới kéo theo tức thì: cuộn smooth đuổi theo nội dung đang cao lên (ResizeObserver bên dưới cuộn
     'auto' giữa chừng) làm màn hình khựng/nhảy (07/10). Smooth chỉ còn khi người dùng chủ động (gửi tin, "↓ N tin mới"). */
  useEffect(() => {
    if (stickToBottom.current) scrollToBottom('auto');
  }, [history.length, outbox.length, scrollToBottom]);
  useEffect(() => {
    if (draftLength && stickToBottom.current) scrollToBottom('auto');
  }, [draftLength, scrollToBottom]);

  // Spec 030 B3: chỉ khi chính viewer là người được hỏi (requester của request đang chờ) thì khung soạn thành câu trả lời;
  // còn lại tin gửi đi vẫn xếp hàng như tin mới. Chờ duyệt (approval) không bao giờ thành câu trả lời.
  // Người dùng bấm ✕ ở dòng "Đang trả lời …" thì tin gửi đi là yêu cầu mới (xếp hàng sau yêu cầu đang chờ, Spec 029);
  // bấm "Trả lời" ở câu hỏi thì quay lại chế độ trả lời.
  // Câu hỏi của lượt tiếp nối được trả lời trong khung luồng của nó, không ở khung soạn chính.
  // Spec 062 (D10): phòng — khung soạn không bao giờ tự thành câu trả lời; chỉ khi bấm "Trả lời" ở câu hỏi (`armedWait`)
  // hoặc gõ "#n …". Hội thoại riêng giữ nguyên (câu hỏi cũ nhất).
  const waitKey = (run: RunView) => `${run.wait_id}:${run.wait_revision}`;
  const [armedWait, setArmedWait] = useState<string | null>(null);
  const waits = React.useMemo(() => replyableWaits(mainRequests, runs, currentPersona.id), [mainRequests, runs, currentPersona.id]);
  const pendingWait = isRoom ? waits.find((run) => waitKey(run) === armedWait) : waits[0];
  const [dismissedWait, setDismissedWait] = useState<string | null>(null);
  const inputWait = pendingWait && waitKey(pendingWait) !== dismissedWait ? pendingWait : undefined;
  /** Bấm "Trả lời" ở câu hỏi: khung soạn thành câu trả lời của đúng lần chờ đó. */
  const armReply = (run: RunView | undefined) => {
    setDismissedWait(null);
    if (run) setArmedWait(waitKey(run));
    composerInputRef.current?.focus();
  };
  // Câu hỏi gần nhất của run đang chờ: duyệt ngược, không sao chép cả history.
  const waitRunId = pendingWait?.run_id;
  const waitQuestion = React.useMemo(() => {
    if (!waitRunId) return null;
    for (let index = history.length - 1; index >= 0; index -= 1) {
      const item = history[index];
      if (item.run_id === waitRunId && item.kind === 'question') return item.text ?? null;
    }
    return null;
  }, [history, waitRunId]);

  /* Run gốc của yêu cầu gần nhất: nguồn cho pop-up "Các bước / Đầu ra" trên thanh chat. */
  const latestRootRun = React.useMemo(() => {
    const latest = [...requests]
      .sort((a, b) => b.enqueue_sequence - a.enqueue_sequence)
      .find((request) => request.run_id && runs[request.run_id]);
    return latest ? runs[latest.run_id!] : undefined;
  }, [requests, runs]);

  const showSidePanel = progressOpen && !!latestRootRun;

  /* Spec 045: request của viewer đang chạy → Esc tạm dừng; đang dừng → chờ cây tới điểm an toàn; đã dừng → chữ gửi đi là
     chỉ dẫn mới (tiếp tục cùng run), có nút Tiếp tục. Agent đang hỏi thì chữ vẫn là câu trả lời. Spec 062 (D12): thẻ việc
     ghim thay nút Tạm dừng; Esc chỉ tạm dừng khi đúng một việc của viewer đang chạy. */
  const ownRunning = React.useMemo(() => requests.filter((request) => runningOwnRequest([request], runs, currentPersona.id)),
    [requests, runs, currentPersona.id]);
  const runningRequest = onPauseRequest && ownRunning.length === 1 ? ownRunning[0] : undefined;
  const pauseRequest = pausedOwnRequest(requests, currentPersona.id);
  const pausing = pauseRequest?.pause_state === 'pausing';
  const pausedRequest = pauseRequest?.pause_state === 'paused' ? pauseRequest : undefined;
  const guidanceMode = !!pausedRequest && !inputWait && !!onResumeRequest;
  /* Spec 062 §6: việc có số của viewer (thẻ ghim); việc vừa xong còn "✓ Xong" vài giây rồi ẩn. */
  const openNumbered = useRef(new Set<string>());
  const [recentDone, setRecentDone] = useState<ReadonlySet<string>>(() => new Set());
  /* Hẹn ẩn thẻ "✓ Xong" giữ ở ref, chỉ hủy khi rời màn: trước đây cleanup của effect hủy hẹn mỗi lần danh sách request
     đổi (mỗi lần đọc lại workspace), còn lần chạy sau không hẹn lại → thẻ nằm mãi tới khi tải lại trang (F3, 12/10). */
  const doneTimers = useRef(new Set<number>());
  useEffect(() => () => { doneTimers.current.forEach((timer) => window.clearTimeout(timer)); }, []);
  useEffect(() => {
    const finished: string[] = [];
    for (const request of mainRequests) {
      if (request.requester_id !== currentPersona.id || request.task_number == null) continue;
      if (['active', 'queued'].includes(request.status)) openNumbered.current.add(request.request_id);
      else if (openNumbered.current.delete(request.request_id) && request.status === 'finished') {
        finished.push(request.request_id);
      }
    }
    if (!finished.length) return;
    setRecentDone((current) => new Set([...current, ...finished]));
    const timer = window.setTimeout(() => {
      doneTimers.current.delete(timer);
      setRecentDone((current) => {
        const next = new Set(current);
        finished.forEach((id) => next.delete(id));
        return next;
      });
    }, DONE_CARD_MS);
    doneTimers.current.add(timer);
  }, [mainRequests, currentPersona.id]);
  const myTasks = React.useMemo(() => ownTasks(mainRequests, runs, threads, mainHistory, currentPersona.id, recentDone),
    [mainRequests, runs, threads, mainHistory, currentPersona.id, recentDone]);
  const runningTasksOfMine = myTasks.filter((task) => task.state !== 'done');
  /** Bấm thẻ việc: cuộn tới việc (tin mở việc) và chèn "#n " vào khung soạn. */
  const selectTask = (task: OwnTask) => {
    if (task.opening) jumpToMessage(task.opening.message_id);
    setInputValue((value) => `#${task.number} ${value.replace(/^#\d+\s*/, '')}`);
    composerInputRef.current?.focus();
  };
  const rootRef = useRef<HTMLDivElement>(null);
  const pauseNow = useRef<() => void>(() => {});
  pauseNow.current = () => { if (runningRequest) onPauseRequest?.(runningRequest); };
  // Esc tạm dừng (chỉ khi đúng một việc của viewer đang chạy) khi focus ở vùng hội thoại (hoặc không ở đâu) và không có
  // dialog/menu nào đang mở: không lấy Esc của dialog, menu "+", menu "/" (menu "/" tự preventDefault), panel file.
  const escPauses = !!runningRequest && !composerMenuOpen && !filesPanelOpen && !slash.open && !mention.open;
  useEffect(() => {
    if (!escPauses) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (document.querySelector('[role="dialog"], [aria-modal="true"], [role="menu"]')) return;
      const active = document.activeElement;
      if (active && active !== document.body && !rootRef.current?.contains(active)) return;
      event.preventDefault();
      pauseNow.current();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [escPauses]);

  /** Spec 062 §5 (D12): "#n <chữ>" — việc #n của chính viewer còn chạy: câu trả lời (run gốc đang hỏi viewer) hoặc điều
   * hướng; không phải việc của viewer / đã xong → tin thường (dòng mờ dưới tin). Trả true khi đã gửi vào việc. */
  const routeHash = (value: string): boolean => {
    const parsed = parseHashMessage(value);
    if (!parsed) return false;
    const target = mainRequests.find((request) => request.task_number === parsed.number);
    const root = target?.run_id ? runs[target.run_id] : undefined;
    if (!target || !root || target.requester_id !== currentPersona.id || target.status !== 'active'
      || TERMINAL_RUN_STATUSES.includes(root.status)) return false;
    if (waitingOnRequester(root, currentPersona.id)) onReply(root, parsed.body);
    else if (onSteerRun) onSteerRun(target, root, parsed.body);
    else return false;
    return true;
  };

  const sendText = (text: string) => {
    const value = text.trim();
    if (!value || sending || replyPending || uploading || pausing) return;
    if (routeHash(value)) { /* đã gửi vào việc #n */ }
    else if (inputWait) onReply(inputWait, value);
    else if (guidanceMode) onResumeRequest!(pausedRequest!, value);
    else {
      const mentions = mention.mentionsFor(value);
      if (mentions.length) onSendMessage(value, mentions);
      else onSendMessage(value);
    }
    setInputValue('');
    typingReporter.stopped();
    setComposerMenuOpen(false);
    // Tự gửi tin thì luôn kéo về đáy để thấy tin vừa gửi, kể cả khi đang đọc tin cũ.
    stickToBottom.current = true;
    scrollToBottom('smooth');
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    sendText(inputValue);
  };

  /** Thẻ gợi ý chỉ điền sẵn vào ô nhập để người dùng sửa trước khi gửi. */
  const fillPrompt = (prompt: string) => {
    setInputValue(prompt);
    composerInputRef.current?.focus();
  };
  /** Mục "Nhắc agent hoặc người" của menu "+": thêm "@" vào cuối chữ để mở menu nhắc agent/người. */
  const startMention = () => {
    setInputValue((value) => (value && !/\s$/.test(value) ? `${value} @` : `${value}@`));
    composerInputRef.current?.focus();
  };
  /** Mục "Chọn skill" của menu "+": menu skill chỉ mở khi "/" đứng đầu ô nhập trống. */
  const startSlash = () => {
    setInputValue('/');
    composerInputRef.current?.focus();
  };
  /** Mục của menu "+" — chỉ những mục dùng được lúc này; không còn mục nào thì không có nút "+". */
  const composerMenuItems: { key: string; label: string; icon: React.ReactNode; run: () => void; disabled?: boolean }[] = [
    ...(canAttach ? [{ key: 'attach', label: t('conversation.attach'), icon: <MorphIcon icon={Paperclip} size={16} />,
      run: () => fileInputRef.current?.click() }] : []),
    ...(canAttach && conversation ? [{ key: 'files', label: t('files.openPanel'),
      icon: <MorphIcon icon={FolderOpen} size={16} />, run: () => setFilesPanelOpen(true) }] : []),
    ...(mentionAgents.length > 0 ? [{ key: 'mention', label: t('conversation.composerMention'),
      icon: <MorphIcon icon={AtSign} size={16} />, run: startMention }] : []),
    // Menu skill chỉ mở khi "/" đứng đầu ô trống: có chữ rồi thì mục này tắt.
    ...(!inputWait && !guidanceMode ? [{ key: 'slash', label: t('conversation.composerSlash'),
      icon: <MorphIcon icon={SquareSlash} size={16} />, run: startSlash, disabled: !!inputValue }] : []),
  ];

  const isEmpty = history.length === 0 && outbox.length === 0 && !polling && !error;

  // Khối hoạt động/bảng mở rộng (poll cập nhật run) làm nội dung cao lên: vẫn bám đáy nếu người dùng đang ở đáy.
  useEffect(() => {
    const element = scrollRef.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => { if (stickToBottom.current) stickToBottomSoon(); });
    observer.observe(element);
    for (const child of Array.from(element.children)) observer.observe(child);
    return () => observer.disconnect();
  }, [stickToBottomSoon, isEmpty]);
  const targetMascotColor = agentMascotColor(targetAgentId);
  const investigateGate = inputWait?.wait_reason === 'input' && (inputWait.wait_id ?? '').endsWith(':investigate');
  /* Spec 062 §5 (D10): dòng "Đang trả lời #n …" ghi rõ việc nào khi có nhiều việc của viewer, hoặc khi trả lời trong phòng
     (đã bấm "Trả lời"); ✕ để gửi thành tin/yêu cầu mới. */
  const waitTask = inputWait ? myTasks.find((task) => task.root && (task.root.run_id === inputWait.run_id
    || descendantRuns(task.root, runs).some((item) => item.run.run_id === inputWait.run_id))) : undefined;
  const namedReply = !!inputWait && !!waitTask && (isRoom || runningTasksOfMine.length > 1);
  const debateJudgment = inputWait?.wait_reason === 'input' && (inputWait.wait_id ?? '').includes(':debate-judgment:');

  /* Bảng Tiến độ trong khung bên phải: header mỏng (tiêu đề + ✕, cùng kiểu header khung luồng) để đóng được cả khi khung
     chiếm toàn trang trên điện thoại. */
  const sidePanel = showSidePanel && latestRootRun ? (
    <section className="flex h-full min-h-0 w-full flex-col" data-testid="progress-panel">
      <header className="flex items-center gap-2 border-b border-[var(--border)] px-4 py-2.5">
        <h2 className="min-w-0 flex-1 truncate text-[length:var(--chat-title)] font-bold text-[var(--foreground)]">
          {t('conversation.sidePanel.progress')}
        </h2>
        <button type="button" onClick={() => setRightPane(null)} aria-label={t('conversation.sidePanel.close')}
          title={t('conversation.sidePanel.close')}
          className="grid h-7 w-7 flex-none place-items-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
          <MorphIcon icon={X} size={15} />
        </button>
      </header>
      <div className="no-scrollbar min-h-0 flex-1 overflow-y-auto">
        <RunSidePanel rootRun={latestRootRun} runs={runs} messageByRunId={messageByRunId}
          threads={threadsOfRoot(latestRootRun.run_id)} viewer={currentPersona.id}
          onOpenThread={openTaskFromProgress} />
      </div>
    </section>
  ) : null;

  /** Run có tin phiếu effect (không phải kế hoạch) trong history: kết quả effect hiện trên thẻ phiếu. */
  const approvalRuns = new Set(history.flatMap((message) => (message.kind === 'approval' && message.run_id
    && !isPlanMessage(message) ? [message.run_id] : [])));
  /** Phản hồi #3 (backend thôi gửi "Đã chuyển việc…" khi run đã có phiếu/mục tự duyệt): kết quả effect ngay trên thẻ —
   * việc giao cho người: "Đã gửi cho <tên> · Đang chờ <tên> nhận" (đồng hồ tĩnh) / "<tên> đã nhận" / "<tên> đã xong";
   * effect khác: "✓ Đã thực hiện" khi run xong. */
  const effectOutcome = (runId: string | null | undefined): React.ReactNode => {
    if (!runId) return null;
    const handoffTasks = userTasksByRun.get(runId) ?? [];
    if (handoffTasks.length) {
      return handoffTasks.map((task) => {
        const name = refDisplay(task.assignee_ref).label;
        const text = task.status === 'open' ? `${t('chat.outcome.sentTo', { name })} · ${t('activity.waitingAccept', { name })}`
          : task.status === 'in_progress' ? t('chat.outcome.accepted', { name })
          : task.status === 'completed' ? t('chat.outcome.done', { name })
          : t('chat.handoffState', { name, state: taskStatusLabel(task.status) });
        return (
          <p key={task.task_id} data-testid="handoff-status" data-status={task.status}
            className="flex items-center gap-1.5 text-[length:var(--chat-small)] text-[var(--foreground)]">
            {task.status === 'open' ? <WaitClock />
              : task.status === 'completed' ? <span aria-hidden="true" className="text-[var(--green)]">✓</span>
              : <span aria-hidden="true" className="text-[var(--muted-foreground)]">●</span>}
            <span>{text}</span>
          </p>
        );
      });
    }
    return runs[runId]?.status === 'succeeded' ? (
      <p data-testid="effect-outcome" className="flex items-center gap-1.5 text-[length:var(--chat-small)] text-[var(--green)]">
        <span aria-hidden="true">✓</span><span>{t('chat.outcome.applied')}</span>
      </p>
    ) : null;
  };

  /** Mục G: câu hỏi mà câu trả lời trả lời — tin mở request của người yêu cầu; request không có tin của người (nhắc
   * nhiều agent: tin thuộc request đầu) thì tin gần nhất của người đó nhắc agent này. */
  const questionOf = (answer: Message, requester: string, request?: RequestView): Message | undefined => {
    const asked = (askedByAuthor.get(requester) ?? []).filter((item) => item.sequence < answer.sequence);
    const opening = request ? asked.filter((item) => item.request_id === request.request_id)
      .sort((a, b) => a.sequence - b.sequence)[0] : undefined;
    return opening ?? asked.filter((item) => (item.addressed_to ?? []).includes(`agent:${answer.author_ref}`))
      .sort((a, b) => b.sequence - a.sequence)[0];
  };
  /** Mục H: báo cáo của agent con trong nguồn — giờ báo cáo và mở luồng của việc. */
  const resolveReport = (ref: SourceRefExt) => {
    const thread = ref.assignment_id ? threadById.get(ref.assignment_id) : undefined;
    const report = ref.message_id ? messageById.get(ref.message_id) : undefined;
    if (!thread && !report) return undefined;
    return { time: report?.created_at ?? thread?.updated_at ?? null,
      onOpen: thread ? () => openTask(thread.thread_id) : undefined };
  };

  /** Nội dung của một tin trong hàng (phần đầu hàng — avatar, tên, giờ — do `MessageRow` vẽ). Spec 054: câu tiến độ là
   * dòng nhẹ của agent (không nút, không nguồn); câu trả lời là summary markdown đầy đủ + "Chi tiết & nguồn" (§4); tin chờ
   * duyệt/câu hỏi đổi nhãn theo đúng phiếu/lần chờ của tin (không theo trạng thái hiện tại của run, vì run có thể đã chờ
   * phiếu khác). Trả về nội dung, thanh thao tác khi rê chuột và nhãn trợ năng của hàng. */
  const messageParts = (message: Message, request: RequestView | undefined, compactPlan: boolean,
    requester: string | undefined): { body: React.ReactNode; tools?: React.ReactNode; label: string } => {
    const label = t('conversation.messageFrom', { name: refDisplay(message.author_ref).label });
    // Spec 055 §6: câu trả lời "xem riêng" của người khác chỉ còn một dòng gọn.
    if (message.withheld) return { body: <WithheldAnswer message={message} />, label };
    const isOwnMessage = message.author_ref === currentPersona.id;
    const fromAgent = isAgent(message.author_ref);
    const rawText = message.text ?? t('conversation.attachment');
    const messageText = fromAgent ? humanize(rawText) : rawText;
    if (message.kind === 'joined') {
      // Spec 062 §5: tin của requester đã chuyển vào việc #n đang chạy (`task_join`) — dòng mờ, không phải câu trả lời.
      return { label, body: (
        <p data-testid="joined-note" className="msg-prose text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
          {messageText}
        </p>
      ) };
    }
    if (message.kind === 'auto_approval') {
      // Kết quả của effect nằm trên thẻ phiếu nếu run có tin phiếu; không có thì trên chính mục tự duyệt.
      return { body: <AutoApprovalNote message={message}
        outcome={message.run_id && approvalRuns.has(message.run_id) ? null : effectOutcome(message.run_id)} />, label };
    }
    if (fromAgent && message.kind === 'progress') {
      return {
        label: t('conversation.progressFrom', { name: refDisplay(message.author_ref).label }),
        body: <p data-testid="progress-note" className="msg-prose whitespace-pre-wrap break-words text-[length:var(--chat-body)] leading-6 text-[var(--foreground)]">{messageText}</p>,
      };
    }
    if (fromAgent && compactPlan) {
      // Bản kế hoạch cũ (đã có bản mới ở thẻ kế hoạch): chỉ còn dòng đầu.
      return { label, body: (
        <p data-testid="plan-superseded" className="text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
          {messageText.split('\n')[0]}
        </p>
      ) };
    }
    // Mục A: tin nhắc nhiều agent → mỗi agent một request; báo xếp hàng theo request đầu tiên còn chờ.
    const ownRequestIds = isOwnMessage
      ? [...new Set([message.request_id, ...(sentRequests.current.get(message.message_id) ?? [])].filter(Boolean))]
      : [];
    // Như `requests.find(...)`: request đang xếp hàng đứng trước nhất trong danh sách request.
    const queued = ownRequestIds.flatMap((id) => {
      const item = id ? requestIndex.byId.get(id) : undefined;
      return item?.status === 'queued' ? [item] : [];
    }).sort((a, b) => (requestIndex.order.get(a.request_id) ?? 0) - (requestIndex.order.get(b.request_id) ?? 0))[0];
    // Spec 055 §4 (Q25): việc của chính viewer đang chạy → "Chờ · bắt đầu sau việc hiện tại".
    const queueLine = queued?.queue && queued.queue.ahead_status === 'running' && queued.queue.position <= 1 ? (
      <QueuedNotice />
    ) : queued?.queue && (queued.queue.ahead_active || queued.queue.position > 1) ? (
      <QueueStatusLine queue={queued.queue} onOpenApproval={openApproval} />
    ) : null;
    // Spec 037: câu hỏi/phiếu duyệt của agent con ghi rõ agent nào hỏi; câu người trả lời ghi trả lời ai.
    const thread = message.thread_id ? threadById.get(message.thread_id) : undefined;
    const askKind = fromAgent && (message.kind === 'question' || message.kind === 'approval') ? message.kind : null;
    const copyTools = message.text ? <AnswerActions text={messageText} /> : undefined;

    if (!fromAgent) {
      // Tin của người: nội dung trong khung màu — của mình (căn phải, xem MessageRow `own`) khác màu tin người khác.
      const steeredAgent = guidanceAgent(message);
      const replyLabel = isOwnMessage && steeredAgent ? t('steer.label', { name: refDisplay(steeredAgent).label })
        : isOwnMessage && thread ? t('threads.replyTo', { name: refDisplay(thread.to_agent_ref).label }) : null;
      // Spec 055 §4 (Q10.3): tin của người khác nhắc agent đang làm việc cho viewer → nút "Áp dụng" (thành chỉ dẫn).
      const applyTo = !isOwnMessage && onSteerRun
        ? applyTarget(message, history, requests, runs, currentPersona.id, agentIds) : undefined;
      // Spec 062 §5: "#n …" gửi như tin thường (việc không phải của mình / không còn chạy) — dòng mờ cho người gửi.
      const note = isOwnMessage ? hashNote(message, mainRequests) : null;
      return { label, body: (
        <>
          {replyLabel && <div className={MESSAGE_LABEL}>{replyLabel}</div>}
          <div className={`msg-bubble ${isOwnMessage ? 'own' : 'other'}`}>
            <div data-testid="message-text" className="msg-prose whitespace-pre-wrap break-words text-[length:var(--chat-body)] leading-6 text-[var(--foreground)]">
              <MentionText text={messageText} addressedTo={message.addressed_to} />
            </div>
            <MessageAttachments attachments={message.attachments} devUser={currentPersona.id} />
          </div>
          {applyTo && (
            <div className="mt-1">
              <ApplyGuidanceButton agentName={refDisplay(applyTo.run.agent_ref).label} disabled={sending}
                onApply={() => steerTarget(applyTo, message.text ?? '', message.message_id)} />
            </div>
          )}
          {queueLine && <div className="mt-0.5">{queueLine}</div>}
          {note && (
            <p data-testid="hash-note" className="mt-0.5 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">
              {t(`taskCards.${note.key}`, { number: note.number })}
            </p>
          )}
        </>
      ) };
    }

    /* Câu hỏi/phiếu còn chờ người: run của tin đang chờ ĐÚNG lần chờ của tin (`msg:<run>:wait|proposal:<id>:<rev>`) →
       thẻ vàng có nút hành động. Đã trả lời/đã duyệt thì thẻ xám, không nút; phiếu đã quyết định ghi ai quyết định.
       Người được hỏi/người duyệt là requester (approver = người khởi tạo run). */
    const askRun = askKind && message.run_id ? runs[message.run_id] : undefined;
    const waitSuffix = askRun ? `:${askRun.wait_id}:${askRun.wait_revision}` : '';
    const askActive = !!askRun && !message.decision && askRun.status === 'waiting_human'
      && message.message_id.endsWith(waitSuffix) && (askKind === 'approval'
        ? askRun.wait_reason === 'approval' && !!askRun.proposal_id
        : askRun.wait_reason === 'input' || askRun.wait_reason === 'access');
    const askRequester = (request ?? (message.request_id
      ? requestIndex.byId.get(message.request_id) : undefined))?.requester_id;
    /* Spec 055 §6: trong phòng, phiếu chờ đúng người duyệt của phiếu ("Chờ <tên> duyệt"); câu hỏi `ask_member` chờ người
       được hỏi — requester trả lời thay hoặc bỏ chờ được. */
    const askTarget = askKind === 'approval' ? (message.approver_ref ?? askRequester)
      : (askActive && askRun?.wait_addressee) || askRequester;
    const askForViewer = !askTarget || askTarget === currentPersona.id;
    const askName = askForViewer ? t('approvalDialog.you') : refDisplay(askTarget!).label;
    const askMine = askActive && askForViewer;
    const answerForMember = askActive && askKind === 'question' && !!askRun?.wait_addressee && !askForViewer
      && askRequester === currentPersona.id;
    const decision = askKind === 'approval' ? message.decision ?? null : null;
    const decidedBy = decision
      ? (decision.actor_ref === currentPersona.id ? t('approvalDialog.you') : refDisplay(decision.actor_ref).label) : '';
    const threadLink = thread ? (
      <button type="button" className="font-medium text-[var(--blue)] hover:underline" onClick={() => openTask(thread.thread_id)}>
        {t('threads.open')}
      </button>
    ) : null;
    /* Phản hồi Project Lead: trong phòng, agent hỏi/xin duyệt một người là "@<Người>" theo màu của người đó (thay nhãn
       "hỏi <Người>"). Người được hỏi lấy từ `addressed_to` (`user:<id>`, câu hỏi `ask_member`), không có thì người chờ của
       phiếu/câu hỏi (requester). Hội thoại riêng giữ nhãn "hỏi bạn". */
    const askedPerson = askKind === 'question'
      ? (message.addressed_to ?? []).find((ref) => ref.startsWith('user:'))?.slice('user:'.length) ?? askTarget
      : askTarget;
    const askLabel = decision ? t(`conversation.ask.decided.${decision.choice}`, { name: decidedBy })
      : isRoom && askedPerson ? (
        <>
          <Mention refId={`user:${askedPerson}`} />
          {askKind === 'approval' && <span> {t('conversation.ask.approvalMention')}</span>}
        </>
      ) : t(askKind === 'question' ? 'conversation.ask.asks' : 'conversation.ask.asksApproval', { name: askName });
    // Phản hồi #3: phiếu effect đã duyệt → kết quả ngay trên thẻ (đã gửi cho <người> · chờ nhận / đã thực hiện).
    const outcome = decision?.choice === 'approve' && !isPlanMessage(message) ? effectOutcome(message.run_id) : null;
    const fileName = `cai-${message.message_id}.md`;

    if (askKind) {
      return { label, tools: copyTools, body: (
        /* Bản Slack tối giản: câu hỏi/phiếu là tin thường (không viền, không nền); việc chờ người chỉ mang màu vàng ở dòng
           "Cần bạn trả lời". */
        <div data-testid="ask-card" data-active={askActive} className="msg-prose mt-0.5 flex flex-col gap-1">
          <span className="flex flex-wrap items-center gap-x-2 text-[length:var(--chat-small)] text-[var(--muted-foreground)]" data-testid="asked-by">
            <span>{askLabel}</span>
            {threadLink}
          </span>
          {askActive && (
            <p className="text-[length:var(--chat-small)] font-semibold text-[var(--amber)]">
              {askMine
                ? t(askKind === 'question' ? 'conversation.ask.needAnswer' : 'conversation.ask.needApproval')
                : t(askKind === 'question' ? 'conversation.ask.waitingAnswer' : 'conversation.ask.waitingApproval', { name: askName })}
            </p>
          )}
          <div className="msg-bubble agent">
            <Markdown className={AGENT_TEXT} mentions={markdownMentions(message.addressed_to)}>{messageText}</Markdown>
          </div>
          {SHOW_ANSWER_DETAILS && (
            <MessageDetails report={message.report} sources={message.source_refs} devUser={currentPersona.id}
              hiddenIds={message.child_source_ids ?? []} humanize={humanize} resolveReport={resolveReport} />
          )}
          {outcome}
          {askMine && (
            <div className="flex gap-2">
              {askKind === 'approval' ? (
                <button type="button" className="btn primary !h-8 !px-3 text-xs" onClick={() => openApproval(askRun!.proposal_id!)}>
                  {t('activity.openApproval')}
                </button>
              ) : (
                <button type="button" className="btn !h-8 !px-3 text-xs"
                  onClick={() => armReply(askRun)}>
                  {t('conversation.ask.answer')}
                </button>
              )}
            </div>
          )}
          {answerForMember && (
            <div className="flex gap-2" data-testid="member-question-actions">
              <button type="button" className="btn !h-8 !px-3 text-xs"
                onClick={() => armReply(askRun)}>
                {t('rooms.answerInstead')}
              </button>
              <button type="button" className="btn ghost !h-8 !px-3 text-xs" disabled={sending || replyPending}
                onClick={() => onReply(askRun!, t('rooms.skipAnswerText', { name: askName }))}>
                {t('rooms.skipAnswer')}
              </button>
            </div>
          )}
        </div>
      ) };
    }

    /* Câu trả lời của agent. Phòng: dòng "trả lời @<Người>" (phản hồi #20); bản Slack tối giản bỏ thanh màu bên trái —
       màu người chỉ còn ở @nhắc và avatar. */
    const bar = palette.show && requester ? palette.tone(requester).hue : null;
    const answerRequest = request ?? (message.request_id ? requestIndex.byId.get(message.request_id) : undefined);
    const rootRun = answerRequest?.run_id ? runs[answerRequest.run_id] : message.run_id ? runs[message.run_id] : undefined;
    const tools = message.text ? (
      <>
        <AnswerActions text={messageText} fileName={fileName} />
        {/* Mục H: chi tiết vận hành (thời lượng, bước model, token, cấu hình) ở menu "⋯". */}
        {rootRun && <RunDetailsMenu rootRun={rootRun} viewer={currentPersona.id} />}
      </>
    ) : undefined;
    // Mục G: câu trả lời trích một dòng câu hỏi của người yêu cầu (bấm → cuộn tới và nháy câu hỏi).
    const question = bar !== null && requester ? questionOf(message, requester, answerRequest) : undefined;
    return { label, tools, body: (
      <div data-testid={bar !== null ? 'requester-answer' : undefined} data-requester={bar !== null ? requester : undefined}>
        {bar !== null && (
          <div className={`${MESSAGE_LABEL} min-w-0`} data-testid="reply-to-requester">
            <span className="flex-none">{t('chat.replyTo')} <Mention refId={`user:${requester}`} /></span>
            {question && (
              <button type="button" data-testid="reply-quote" onClick={() => jumpToMessage(question.message_id)}
                title={t('chat.jumpToQuestion')}
                className="min-w-0 truncate text-left text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:underline">
                · “{(question.text ?? '').replace(/\s+/g, ' ').trim()}”
              </button>
            )}
          </div>
        )}
        <div className="msg-bubble agent">
          <Markdown className={AGENT_TEXT} mentions={markdownMentions(message.addressed_to)}>{messageText}</Markdown>
        </div>
        <SharedAnswerNote message={message} />
        {/* Spec 063 §3 (C3): file agent (cả agent con) lưu trong yêu cầu → thẻ tải xuống dưới câu trả lời cuối. */}
        <MessageAttachments attachments={message.attachments} devUser={currentPersona.id} downloadCard />
        {/* Mục H: "Dựa trên: …" — cây nguồn hai tầng, cách tính, báo cáo của agent con; observation/giả thuyết/giới hạn
            trong cùng mục. Spec 040: nguồn agent con thu thập nằm dưới báo cáo của con / trong luồng. Tạm tắt:
            `SHOW_ANSWER_DETAILS`. */}
        {SHOW_ANSWER_DETAILS && (
          <MessageDetails report={message.report} sources={message.source_refs} devUser={currentPersona.id}
            hiddenIds={message.child_source_ids ?? []} humanize={humanize} resolveReport={resolveReport} />
        )}
        {message.visibility === 'private' && onShareMessage && (
          <div className="mt-1"><PrivateAnswerNote message={message} onShare={onShareMessage} /></div>
        )}
      </div>
    ) };
  };

  /** Người nói, giờ, sequence của một mục (để gom hàng kiểu Slack). Mục G: mỗi mục theo giờ của chính nó (dòng thời gian
   * đã xếp); đầu hàng là giờ của tin đầu hàng. Dòng lượt đang chạy ở dải trên khung soạn, dòng lượt đã xong gắn vào tin. */
  const streamItems: RowItem<StreamValue>[] = [];
  for (const entry of entries) {
    pushEntry(entry);
    for (const turn of liveAfter.get(entry.key) ?? []) {
      // Dòng hệ thống (không đầu hàng) ngay sau mục mới nhất của lượt.
      streamItems.push({ key: `live-${turn.key}`, author: null, time: entry.time, value: { kind: 'live', turn } });
    }
  }
  function pushEntry(entry: TimelineEntry) {
    const value: StreamValue = { kind: 'entry', entry };
    if (entry.kind === 'message') {
      // Spec 062 §5: dòng "→ Đã gửi vào #n …" là dòng hệ thống ngay dưới tin của người gửi (không đầu hàng của agent).
      streamItems.push({ key: entry.key, author: entry.message.kind === 'joined' ? null : entry.message.author_ref,
        time: entry.message.created_at, sequence: entry.message.sequence, value });
    } else if (entry.kind === 'plan') {
      streamItems.push({ key: entry.key, author: entry.run.agent_ref, time: entry.time, sequence: entry.message?.sequence,
        value });
    } else if (entry.kind === 'activity') {
      if (entry.live || (entry.attachTo && attachedTurns.get(entry.attachTo) === entry)) return;
      /* Bản Slack tối giản (Project Lead đồng ý 05/10): dòng lượt đứng riêng của đoạn đã qua ("⎿ Đã giao N việc…") lặp
         lại tin giao việc và hàng "N trả lời" — bỏ; các bước vẫn xem được ở bảng tiến độ và khung luồng. Spec 062 (D21):
         lượt đã xong không có dòng — chỉ lượt lỗi/bị hủy còn dòng đứng riêng. */
      if (!entry.current || !['failed', 'cancelled'].includes(entry.run.status)) return;
      streamItems.push({ key: entry.key, author: entry.run.agent_ref, time: entry.time, value });
    } else if (entry.kind === 'trace' || entry.kind === 'traces') {
      streamItems.push({ key: entry.key, author: entry.run.agent_ref, time: entry.time, value });
    } else if (entry.kind === 'result') {
      streamItems.push({ key: entry.key, author: entry.thread.from_agent_ref, time: entry.time, value });
    } else if (entry.kind === 'task') {
      streamItems.push({ key: entry.key, author: entry.thread.from_agent_ref, time: entry.time,
        sequence: entry.message?.sequence, value });
    } else {
      // Lỗi của request: dòng hệ thống, không đầu hàng.
      streamItems.push({ key: entry.key, author: null, time: entry.time, value });
    }
  }
  for (const message of outbox.filter((item) => !item.followUpAssignmentId)) {
    streamItems.push({ key: `outbox-${message.localId}`, author: currentPersona.id, time: null, value: { kind: 'outbox', message } });
  }
  for (const draft of answerDrafts.filter((item) => !followUps.runIds.has(item.runId))) {
    const author = runs[draft.runId]?.agent_ref ?? conversation?.target_agent_id ?? '';
    streamItems.push({ key: `draft-${draft.runId}`, author, time: null, value: { kind: 'draft', runId: draft.runId, text: draft.text } });
  }
  const rows = groupRows(streamItems, { unreadAfter, viewer: currentPersona.id, today: localDay(new Date().toISOString()) });

  /** Một mục trong hàng. `head`: mục đầu nhóm (avatar, tên, giờ). */
  const renderItem = (item: RowItem<StreamValue>, head: boolean): React.ReactNode => {
    const author = item.author;
    const agent = !!author && isAgent(author);
    const own = !agent && author === currentPersona.id;
    const value = item.value;
    // Chấm màu của người mà agent đang làm cho, trên avatar đầu hàng (chỉ phòng).
    const badges = agent && author ? (avatar: React.ReactNode) => (
      <WithRequesterBadges refs={workingFor.get(author) ?? []} palette={palette}>{avatar}</WithRequesterBadges>
    ) : undefined;
    if (value.kind === 'outbox') {
      return (
        <MessageRow key={item.key} author={author} agent={false} own={own} head={head} label={t('conversation.outgoing')}>
          {/* Tin đang gửi chỉ mờ đi (nhãn của hàng đã báo cho trình đọc màn hình); chấm "đang viết" bên dưới cho biết đã nhận. */}
          <div className="msg-bubble own">
            <div className="msg-prose whitespace-pre-wrap break-words leading-6 opacity-70">{value.message.text}</div>
          </div>
          {value.message.error && <div className="mt-1"><ApiErrorBanner error={value.message.error} /></div>}
        </MessageRow>
      );
    }
    if (value.kind === 'live') {
      const { turn } = value;
      return (
        <MessageRow key={item.key} as="div" author={null} head={false}>
          <div id={`turn-${turn.key}`} data-testid="live-turn-inline">
            {renderActivity(turn.run, turn.key, turn.window, true, turn.notes, null, { strip: true, traced: true })}
          </div>
        </MessageRow>
      );
    }
    if (value.kind === 'draft') {
      return (
        <MessageRow key={item.key} author={author} agent={agent} head={head} busy
          label={t('conversation.streamingFrom', { name: author ? refDisplay(author).label : '' })}>
          {/* Phần tạm khi stream render markdown như tin nhắn thật để khi thay vào không nhảy layout; con trỏ nối cuối chữ. */}
          <div className="msg-bubble agent min-w-0" data-testid="answer-draft">
            <Markdown className={AGENT_TEXT} trailing={
              <span aria-hidden="true" data-testid="answer-cursor" className="ml-0.5 inline-block h-4 w-[2px] translate-y-0.5 animate-pulse bg-[var(--foreground)]" />
            }>{value.text}</Markdown>
          </div>
        </MessageRow>
      );
    }
    const { entry } = value;
    let node: React.ReactNode;
    if (entry.kind === 'message') {
      const parts = messageParts(entry.message, entry.request, !!entry.compactPlan, entryRequester(entry));
      // Dòng lượt đã xong của lượt này (mục C) đứng ngay dưới tên agent, trên nội dung tin.
      const turn = attachedTurns.get(entry.message.message_id);
      node = (
        <MessageRow key={item.key} author={author} agent={agent} own={own} time={item.time} head={head} tools={parts.tools}
          id={`message-${entry.message.message_id}`} label={parts.label} avatarWrap={badges}>
          {turn && (
            <div id={`turn-${turn.key}`}>
              {renderActivity(turn.run, turn.key, turn.window, turn.current, turn.notes, turn.endedAsking)}
            </div>
          )}
          {parts.body}
          {turn?.current && turnExtras(turn.run)}
        </MessageRow>
      );
    } else if (entry.kind === 'plan') {
      node = (
        <MessageRow key={item.key} as="div" author={author} agent={agent} time={item.time} head={head}>
          {renderPlan(entry.run, `plan-${entry.key}`, entry.message?.message_id, entry.revision)}
        </MessageRow>
      );
    } else if (entry.kind === 'trace' && entry.item.tool_id === TASK_MESSAGE_TOOL) {
      /* Spec 066 §4: agent gốc nhắn vào việc đang chạy — chỉ một dòng vết "Nhắn @A02: …" (không câu trả lời thêm), bấm mở
         luồng của việc. */
      node = (
        <MessageRow key={item.key} as="div" author={author} agent={agent} time={item.time} head={head}>
          <TaskMessageLine item={entry.item} onOpen={openTask} />
        </MessageRow>
      );
    } else if (entry.kind === 'trace' || entry.kind === 'traces') {
      /* Spec 062 (D19) + sửa đổi 12/10/2026: các việc liền nhau của agent gốc là một dòng nhóm thu gọn ("✓ Đọc 2 kỹ năng ·
         tra 1 tài liệu ›"); mở ra mỗi việc một dòng, bấm dòng xem chi tiết. */
      node = (
        <MessageRow key={item.key} as="div" author={author} agent={agent} time={item.time} head={head}>
          <TraceGroup items={entry.kind === 'traces' ? entry.items : [entry.item]}
            ended={TERMINAL_RUN_STATUSES.includes(entry.run.status)} devUser={currentPersona.id} />
        </MessageRow>
      );
    } else if (entry.kind === 'result') {
      const thread = threadById.get(entry.thread.thread_id) ?? entry.thread;
      node = (
        <MessageRow key={item.key} as="div" author={author} agent={agent} time={item.time} head={head}>
          <ResultLine thread={thread} onOpen={(opened) => openTask(opened.thread_id)} />
        </MessageRow>
      );
    } else if (entry.kind === 'activity') {
      node = (
        <MessageRow key={item.key} as="div" author={author} agent={agent} time={item.time} head={head} id={`turn-${entry.key}`}
          avatarWrap={badges}>
          {renderActivity(entry.run, entry.key, entry.window, entry.current, entry.notes, entry.endedAsking)}
        </MessageRow>
      );
    } else if (entry.kind === 'task') {
      // Mục D + Spec 062 (D1, D5 sửa đổi 12/10/2026): giao việc không gắn bước kế hoạch là thẻ bước không số
      // ("tên ngắn · @agent"); brief, trạng thái, số trả lời chỉ ở khung luồng.
      const thread = threadById.get(entry.thread.thread_id) ?? entry.thread;
      node = (
        <MessageRow key={item.key} as="div" author={author} agent={agent} time={item.time} head={head}
          id={entry.message ? `message-${entry.message.message_id}` : undefined}>
          <DelegationMessage thread={thread} text={entry.message?.text}
            active={openTaskId === thread.thread_id} onOpen={(opened) => openTask(opened.thread_id)} />
        </MessageRow>
      );
    } else {
      // Lỗi/backoff của request đặt ngay sau các mục của chính request đó.
      node = (
        <MessageRow key={item.key} as="div" author={null} head={false}>
          <div className="msg-prose"><RequestNotices requests={[entry.request]} /></div>
        </MessageRow>
      );
    }
    return withSummaryMarkers(entry, node, summaryPositions, summaryAgentLabel);
  };

  /* Thanh phòng (phản hồi #16/#18): nhóm ảnh thành viên, "Việc đang chạy · N", lọc theo người, bảng tiến độ — vào thanh
     trên cùng cạnh tên phòng; không có thanh trên cùng thì đứng đầu khung chat. Hội thoại riêng không có thanh phòng. */
  const runningTasks: RunningTask[] = !room ? [] : [
    ...requests.flatMap((request): RunningTask[] => {
      const root = request.run_id ? runs[request.run_id] : undefined;
      if (request.status !== 'active' || !root || TERMINAL_RUN_STATUSES.includes(root.status)) return [];
      const original = request.follow_up_assignment_id ? threadById.get(request.follow_up_assignment_id) : undefined;
      if (original) {
        const followUp = followUps.byThread.get(original.thread_id)?.find((item) => item.requestId === request.request_id);
        return [{ key: `run-${root.run_id}`, agentRef: root.agent_ref, title: original.objective_preview,
          status: followUp ? <FollowUpStatus followUp={followUp} runs={runs} viewer={currentPersona.id} /> : t('room.running'),
          onOpen: () => openTask(original.thread_id) }];
      }
      return [{ key: `run-${root.run_id}`, agentRef: root.agent_ref,
        title: t('rooms.runningFor', { name: refDisplay(request.requester_id).label }),
        status: root.status === 'waiting_human' ? t('steer.waiting')
          : root.status === 'waiting_children' ? t('steer.waitingChildren') : t('room.running'),
        onOpen: () => showTurn(root.run_id) }];
    }),
    ...threads.filter((thread) => ['working', 'waiting_human', 'waiting_parent'].includes(thread.status))
      .map((thread): RunningTask => ({ key: `thread-${thread.thread_id}`, agentRef: thread.to_agent_ref,
        title: thread.objective_preview,
        status: <TaskStatus thread={thread} runs={runs} viewer={currentPersona.id} />,
        onOpen: () => openTask(thread.thread_id) })),
  ];
  /* Mục G: dải "đang làm" trên khung soạn (như "đang gõ…" của Slack) — chỉ cho lượt đang chạy chưa có chỗ trong luồng
     (xem `liveAfter`): request vừa gửi chưa có tin, lượt nhắn tiếp trong luồng. Mỗi lượt một dòng ("A01
     đang làm cho QX · chờ A02 · 2 phút"), tối đa 3 dòng + "và N việc khác"; bấm dòng mở các bước của lượt (hoặc luồng
     của lượt nhắn tiếp). Lượt xong thì dòng lượt về đúng chỗ trên câu trả lời. */
  const [stripAll, setStripAll] = useState(false);
  // Spec 062 §6: việc có số của viewer đã có thẻ ghim; dải chỉ còn việc khác (người khác, lượt nhắn tiếp, việc cũ không số).
  const pinned = new Set(myTasks.map((task) => task.request.request_id));
  const stripLines: { key: string; node: React.ReactNode }[] = [
    ...liveTurns.filter((entry) => !pinned.has(entry.request.request_id)).map((entry) => ({ key: entry.key, node: (
      <div id={`turn-${entry.key}`}>
        {renderActivity(entry.run, entry.key, entry.window, true, entry.notes, null, { strip: true })}
      </div>
    ) })),
    // Request vừa gửi (chưa có tin nào của nó trong history — vd việc thứ hai của tin nhắc nhiều agent).
    ...timeline.pending.flatMap((request) => {
      const root = request.run_id ? runs[request.run_id] : undefined;
      if (!root || TERMINAL_RUN_STATUSES.includes(root.status) || pinned.has(request.request_id)) return [];
      const key = `activity-${root.run_id}-pending`;
      return [{ key, node: (
        <div id={`turn-${key}`}>
          {root.has_plan && renderPlan(root, `plan-pending-${root.run_id}`)}
          {renderActivity(root, key, undefined, true, [], null, { strip: true })}
        </div>
      ) }];
    }),
    // Lượt nhắn tiếp trong luồng: tin của nó ở khung luồng, dòng ở đây mở luồng.
    ...requests.flatMap((request) => {
      const root = request.run_id ? runs[request.run_id] : undefined;
      const thread = request.follow_up_assignment_id ? threadById.get(request.follow_up_assignment_id) : undefined;
      if (!thread || !root || request.status !== 'active' || TERMINAL_RUN_STATUSES.includes(root.status)
        || (activeFilter && request.requester_id !== activeFilter)) return [];
      const followUp = followUps.byThread.get(thread.thread_id)?.find((item) => item.requestId === request.request_id);
      return [{ key: `follow-up-${request.request_id}`, node: (
        <button type="button" data-testid="live-follow-up" onClick={() => openTask(thread.thread_id)}
          className="-ml-1.5 flex min-w-0 max-w-full items-center gap-1.5 rounded-md px-1.5 py-0.5 text-left text-[length:var(--chat-small)] text-[var(--muted-foreground)] hover:bg-[var(--secondary)]">
          <AgentAvatarBox agentRef={root.agent_ref} size={20} />
          <span className="flex-none font-semibold text-[var(--foreground)]">{refDisplay(root.agent_ref).label}</span>
          <span className="flex-none">{palette.show ? t('live.workingFor', { name: refDisplay(request.requester_id).label })
            : t('live.working')}</span>
          <span aria-hidden="true">·</span>
          {followUp ? <FollowUpStatus followUp={followUp} runs={runs} viewer={currentPersona.id} /> : t('room.running')}
        </button>
      ) }];
    }),
  ];
  const liveStrip = stripLines.length > 0 ? (
    <section aria-label={t('live.region')} data-testid="live-strip" className="live-strip chat-column">
      {(stripAll ? stripLines : stripLines.slice(0, LIVE_STRIP_MAX)).map((line) => <div key={line.key}>{line.node}</div>)}
      {stripLines.length > LIVE_STRIP_MAX && (
        <button type="button" aria-expanded={stripAll} onClick={() => setStripAll(!stripAll)} data-testid="live-strip-more"
          className="text-[length:var(--chat-small)] font-medium text-[var(--blue)] hover:underline">
          {stripAll ? t('live.less') : t('live.more', { count: stripLines.length - LIVE_STRIP_MAX })}
        </button>
      )}
    </section>
  ) : null;
  const progressToggle = latestRootRun ? (
    <button
      type="button"
      // Đang mở luồng thì nút chuyển khung bên về Tiến độ.
      onClick={() => setRightPane(progressOpen ? null : { kind: 'progress' })}
      aria-pressed={progressOpen}
      aria-label={progressOpen ? t('conversation.sidePanel.hide') : t('conversation.sidePanel.show')}
      title={progressOpen ? t('conversation.sidePanel.hide') : t('conversation.sidePanel.show')}
      className={`flex h-8 w-8 flex-none items-center justify-center rounded-lg transition ${
        progressOpen
          ? 'bg-[var(--blue-soft)] text-[var(--blue)]'
          : 'text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]'
      }`}
    >
      <MorphIcon icon={progressOpen ? PanelRightClose : PanelRight} size={16} />
    </button>
  ) : null;
  const roomBar = room ? (
    <RoomBar room={room} viewer={currentPersona.id} running={runningTasks}>
      {/* Spec 055 §3: "Lọc theo người" trong phòng. */}
      <RequesterFilter palette={palette} value={activeFilter} onChange={setRequesterFilter} />
    </RoomBar>
  ) : null;
  const roomLoading = (
    <span role="status" data-testid="room-loading" className="flex min-w-0 items-center gap-2 text-[length:var(--chat-small)] font-normal text-[var(--muted-foreground)]">
      <Skeleton className="h-3 w-24" />
      <span className="sr-only">{t('chat.roomLoading')}</span>
    </span>
  );
  const roomPlaceholder = !isRoom ? null
    : room ? t('chat.roomPlaceholder', { name: room.name }) : t('chat.roomPlaceholderLoading');

  /* Luồng tin chỉ dựng lại khi dữ liệu của nó đổi — KHÔNG theo ô soạn (`inputValue`, menu "+", menu "/" và "@", kéo thả
     file): trước đây mỗi phím gõ dựng lại cả luồng (mọi tin, thẻ kế hoạch, khối hoạt động), hội thoại dài gõ bị khựng.
     Danh sách dưới đây là mọi prop/state/hook mà phần luồng đọc; thêm state mới mà luồng dùng thì phải thêm vào đây. */
  const logDeps: unknown[] = [
    conversation, targetAgentId, history, outbox, requests, onOpenApproval, runs, sending, replyPending, error, polling,
    pollExhausted, onResumePolling, onSendMessage, onReply, onCancelWaiting, onPauseRequest, onResumeRequest, onSteerRun,
    onStopRun, onFollowUpTask, currentPersona, loadSkills, agentOptions, tasks, onOpenTask, attachments, uploading, threads,
    onOpenThread, onDecisionAccepted, onApprovalClosed, room, onShareMessage,
    t, i18n.language, refDisplay, humanize, dialogProposalId, chatLayout, rightPane, answerDrafts, unreadAfter, typingPeers,
    markdownMentions, requesterFilter, activityByRun, planByRun, summaries, taskPanelSide, isAgent, armedWait, dismissedWait,
    recentDone, stripAll, awaySequence,
  ];
  const logNode = React.useMemo(() => (isEmpty ? null : (
      <div role="log" aria-label={t('conversation.log')} className="chat-stream chat-column flex flex-col">
        {/* Kiểu Slack: mọi mục căn trái theo người nói, gộp mục liền nhau của cùng người (≤ 5 phút); vạch ngày và
            "Tin mới". */}
        {rows.map((row) => {
          if (row.kind === 'day') return <DayDivider key={row.key} time={row.time} />;
          if (row.kind === 'unread') return <UnreadDivider key={row.key} />;
          return <React.Fragment key={row.key}>{row.items.map((item, index) => renderItem(item, index === 0))}</React.Fragment>;
        })}

        <SummarizingNotice requests={requests} />
        <div className="flex flex-col gap-2 px-5 empty:hidden">
          <RequestNotices requests={timeline.pending} />
          {error && !outbox.some((item) => item.followUpAssignmentId && item.error === error) && (
            <ApiErrorBanner error={error} onRetry={onResumePolling} />
          )}
          {pollExhausted && (
            <div role="alert" className="flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 text-[length:var(--chat-meta)] text-[var(--amber)]">
              <span>{t('conversation.pollExhausted')}</span>
              <button type="button" className="btn ghost text-xs" onClick={onResumePolling}>{t('conversation.resumePolling')}</button>
            </div>
          )}
        </div>
      </div>
  )), logDeps);

  return (
    <MentionColorProvider hueOf={personHue}>
    <div ref={rootRef} data-chat-layout={chatLayout}
      className={`relative flex h-[calc(100dvh-var(--topbar-height)-1.5rem)] w-full gap-3 ${chatLayout === 'wide' && !isEmpty ? 'chat-wide' : ''}`}>
    {/* Spec 062 (D19, D22): nguồn của vết theo thời gian — không vẽ gì. */}
    {rootRuns.map((run) => (
      <React.Fragment key={`sources-${run.run_id}`}>
        <RunActivitySource run={run} viewer={currentPersona.id} onItems={noteActivity} />
        {run.has_plan && <RunPlanSource run={run} runs={runs} viewer={currentPersona.id} onPlan={notePlan} />}
      </React.Fragment>
    ))}
    <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--card)]">
      {/* Nút bảng tiến độ: cùng một chỗ ở phòng và chat riêng — góc trên bên phải khung chat, nổi trên luồng tin. */}
      {progressToggle && <div className="absolute right-3 top-1.5 z-10">{progressToggle}</div>}
      {/* Phòng: thanh phòng ở thanh trên cùng (một hàng đầu trang); không có thanh trên cùng thì ở đây kèm tên phòng.
          Hội thoại riêng: header mỏng (có ngay khi có tin, để không nhảy layout khi run đầu tiên bắt đầu) với nút bảng
          tiến độ nằm trong luồng bố cục, không đè lên tin nhắn. */}
      {/* Phòng mà danh sách phòng chưa tải xong (`room` chưa có) vẫn là phòng: header phòng ở trạng thái đang tải, không
          rơi về header của hội thoại riêng. */}
      {isRoom ? (
        <TopbarPortal fallback={(
          <div className={`flex min-h-11 flex-none flex-wrap items-center gap-2 border-b border-[var(--border)] bg-[var(--background)] py-1.5 pl-5 ${
            progressToggle ? 'pr-14' : 'pr-5'}`}>
            <h2 className="flex min-w-0 flex-1 items-center gap-1.5 text-[length:var(--chat-title)] font-bold text-[var(--foreground)]">
              <MorphIcon icon={Hash} size={15} className="flex-none text-[var(--muted-foreground)]" />
              {room ? <span className="truncate">{room.name}</span> : roomLoading}
            </h2>
            {roomBar}
          </div>
        )}>{roomBar ?? roomLoading}</TopbarPortal>
      ) : null}

      {/* Lớp phủ bảng tiến độ (bố cục hẹp) nằm trong vùng tin nhắn, không bao giờ che khung soạn tin. */}
      <div className="relative flex min-h-0 flex-1 flex-col">
      {!isEmpty && <div aria-hidden="true" className={`chat-edge top ${scrolled ? 'show' : ''}`} />}
      {!isEmpty && <div aria-hidden="true" className={`chat-edge bottom ${atBottom ? '' : 'show'}`} />}
      <div ref={scrollRef} onScroll={handleScroll} className={`flex-1 overflow-y-auto bg-[var(--background)] ${isEmpty ? 'px-5 pb-5 pt-6 md:px-8' : ''}`}>
        {/* Màn trống: mascot nằm sát trên khung soạn (không còn chữ "Chưa có cuộc trò chuyện" — user bỏ 07/10); khung soạn
            và gợi ý ở giữa màn hình (xem vùng gợi ý bên dưới). */}
        {isEmpty && (
          <div className="flex min-h-full flex-col items-center justify-end text-center">
            <CaiMascot color={targetMascotColor} anim="wave" scale={3} className="flex-none" />
          </div>
        )}

        {logNode}

      </div>
      {!isEmpty && !atBottom && (newBelow > 0 ? (
        <button
          type="button"
          data-testid="new-messages"
          onClick={() => { stickToBottom.current = true; scrollToBottom('smooth'); }}
          className="absolute bottom-3 left-1/2 z-10 flex h-8 -translate-x-1/2 items-center gap-1.5 rounded-full bg-[var(--foreground)] px-3.5 text-[length:var(--chat-small)] font-semibold text-[var(--background)] shadow-md transition hover:opacity-90"
        >
          <MorphIcon icon={ArrowDown} size={14} />
          {t('conversation.newBelow', { count: newBelow })}
        </button>
      ) : (
        <button
          type="button"
          onClick={() => { stickToBottom.current = true; scrollToBottom('smooth'); }}
          aria-label={t('conversation.scrollToBottom')}
          title={t('conversation.scrollToBottom')}
          className="absolute bottom-3 left-1/2 z-10 flex h-8 w-8 -translate-x-1/2 items-center justify-center rounded-full border border-[var(--border)] bg-[var(--card)] text-[var(--muted-foreground)] shadow-md transition hover:text-[var(--foreground)]"
        >
          <MorphIcon icon={ArrowDown} size={16} />
        </button>
      ))}
      </div>

      {(pausing || pausedRequest) && (
        <div className="chat-column px-5 pb-2">
          <div
            role="status"
            className="flex flex-wrap items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--secondary)] px-4 py-2 text-[length:var(--chat-body)] leading-6 text-[var(--foreground)]"
          >
            <MorphIcon icon={Pause} size={16} className="flex-none text-[var(--muted-foreground)]" />
            <span className="min-w-0 flex-1">{pausing ? t('conversation.pause.pausing')
              : pausedRequest?.paused_at
                ? t('conversation.pause.pausedSinceHint', { time: formatPausedSince(pausedRequest.paused_at, i18n.language) })
                : t('conversation.pause.paused')}</span>
            {pausedRequest && onResumeRequest && (
              <button type="button" className="btn primary !h-7 gap-1 text-xs" disabled={sending}
                onClick={() => onResumeRequest(pausedRequest)}>
                <MorphIcon icon={Play} size={12} />
                {t('conversation.pause.continue')}
              </button>
            )}
          </div>
        </div>
      )}

      {composerTargets.length > 0 && (
        <div className="chat-column px-5 pb-2">
          <ActiveTaskControls targets={composerTargets} disabled={sending}
            onSteer={(target, text) => steerTarget(target, text)} onStop={(run) => onStopRun?.(run)} />
        </div>
      )}

      {liveStrip}
      <PinnedTaskCards tasks={myTasks} runs={runs} viewer={currentPersona.id} onSelect={selectTask} />

      <div
        className={`relative px-5 pb-3 pt-2 ${isEmpty ? 'bg-[var(--background)]' : 'bg-[var(--card)]'} ${drop.dragging ? 'outline-2 outline-dashed outline-[var(--blue)]' : ''}`}
        data-testid="composer-dropzone"
        {...drop.handlers}
      >
        {drop.dragging && (
          <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center bg-[var(--blue-soft)]/70 text-sm font-medium text-[var(--blue)]">
            {t('files.dropHere')}
          </div>
        )}
        {canAttach && (
          <input ref={fileInputRef} type="file" multiple accept={UPLOAD_ACCEPT} className="hidden"
            data-testid="file-input" aria-label={t('files.choose')}
            onChange={(event) => {
              const files = Array.from(event.target.files ?? []);
              if (files.length) onAttachFiles?.(files);
              event.target.value = '';
            }} />
        )}
        {/* Ô soạn thẳng cột với luồng tin (cột giữa): mép trái ở avatar, mép phải ở mép phải chữ của tin. */}
        <div className="composer-column mx-auto">
        <ComposerAttachmentChips items={attachments} onRemove={(id) => onRemoveAttachment?.(id)} />
        {isRoom && <TypingIndicator names={typingPeers.map((id) => refDisplay(id).label)} />}
        <ChatComposer
          compact
          header={inputWait && (replyPending || debateJudgment || inputWait.wait_reason === 'access' || investigateGate
            || namedReply || isRoom) ? (
            /* Dòng trạng thái trong khung soạn, chỉ khi cần (đang gửi trả lời, tranh luận, chờ quyền, nút trả lời nhanh);
               trả lời câu hỏi thường thì không có dòng "Trả lời <agent>" — nút Trả lời trên thẻ hỏi đưa con trỏ vào ô soạn. */
            <div role="status" data-testid="reply-to" className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 px-3 pt-2 text-xs">
              <MorphIcon icon={CornerUpLeft} size={13} className="flex-none text-[var(--amber)]" />
              <span className="flex-none font-semibold text-[var(--amber)]">
                {replyPending ? t('conversation.wait.replyPending')
                  : debateJudgment ? t('debate.waitBanner')
                  : inputWait.wait_reason === 'access' ? t('conversation.wait.access')
                  : namedReply ? t('taskCards.replyingTo', { number: waitTask!.number, name: refDisplay(inputWait.agent_ref).label })
                  : t('conversation.replyingTo', { name: refDisplay(inputWait.agent_ref).label })}
              </span>
              {waitQuestion && !replyPending && !debateJudgment && inputWait.wait_reason === 'input' && (
                <span className="min-w-0 flex-1 truncate text-[var(--muted-foreground)]">“{waitQuestion}”</span>
              )}
              {investigateGate && !replyPending && (
                <span className="flex gap-1.5" role="group" aria-label={t('conversation.quickReplies')}>
                  <button type="button" className="btn primary !h-6 !px-2 text-xs" disabled={sending}
                    onClick={() => onReply(inputWait!, t('conversation.investigateYes'))}>
                    {t('conversation.investigateYes')}
                  </button>
                  <button type="button" className="btn ghost !h-6 !px-2 text-xs" disabled={sending}
                    onClick={() => onReply(inputWait!, t('conversation.investigateNo'))}>
                    {t('conversation.investigateNo')}
                  </button>
                </span>
              )}
              {!replyPending && (
                <button type="button" onClick={() => {
                  setDismissedWait(waitKey(inputWait));
                  setArmedWait(null);
                  composerInputRef.current?.focus();
                }}
                  aria-label={t('conversation.leaveReply')} title={t('conversation.leaveReply')}
                  className="ml-auto grid h-6 w-6 flex-none place-items-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
                  <MorphIcon icon={X} size={13} />
                </button>
              )}
            </div>
          ) : null}
          inputRef={composerInputRef}
          onKeyDown={picker.onKeyDown}
          inputProps={picker.inputProps}
          popover={inputValue === '#' && runningTasksOfMine.length > 0 ? (
            <HashTaskMenu tasks={runningTasksOfMine} onPick={(task) => {
              setInputValue(`#${task.number} `);
              composerInputRef.current?.focus();
            }} />
          ) : picker.menu}
          className="w-full"
          value={inputValue}
          onChange={(value) => { setInputValue(value); typingReporter.typed(value); }}
          onSubmit={handleSubmit}
          ariaLabel={inputWait ? t('conversation.replyToQuestion')
            : guidanceMode ? t('conversation.pause.guidancePlaceholder')
            : roomPlaceholder ?? t('conversation.placeholder')}
          placeholder={inputWait ? t('conversation.replyToQuestion')
            : guidanceMode ? t('conversation.pause.guidancePlaceholder')
            // Phòng và chat riêng cùng một placeholder; tên phòng và gợi ý "@" vẫn có trong nhãn cho screen reader.
            : t('conversation.composerPlaceholder')}
          // Gợi ý luân phiên chỉ ở chế độ nhập thường; đang trả lời/hướng dẫn thì placeholder theo ngữ cảnh đứng yên.
          placeholderHints={inputWait || guidanceMode ? undefined : [
            ...(mentionAgents.length > 0 ? [t('conversation.hintMention')] : []),
            t('conversation.hintSlash'),
          ]}
          // Một dòng: menu "+" gồm đính kèm, tệp của hội thoại, nhắc agent/người ("@"), chọn skill ("/").
          leading={composerMenuItems.length === 0 ? undefined : (
            <div ref={composerMenuRef} className="relative flex-none">
              <button
                ref={composerMenuButtonRef}
                type="button"
                className="composer-tool text-base font-medium"
                aria-label={t('conversation.composerTools')}
                aria-expanded={composerMenuOpen}
                onClick={() => setComposerMenuOpen((value) => !value)}
              >
                +
              </button>
              {composerMenuOpen && (
                <div role="menu" aria-label={t('conversation.composerTools')}
                  className="absolute bottom-10 left-0 z-20 w-64 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] p-1.5 shadow-lg">
                  {composerMenuItems.map((item) => (
                    <button key={item.key} type="button" role="menuitem" data-testid={`composer-${item.key}`}
                      disabled={item.disabled}
                      className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-[var(--foreground)] transition hover:bg-[var(--secondary)] disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
                      onClick={() => { setComposerMenuOpen(false); item.run(); }}
                    >
                      <span className="flex w-4 flex-none justify-center text-[var(--muted-foreground)]">{item.icon}</span>
                      <span className="flex-1 whitespace-nowrap">{item.label}</span>
                    </button>
                  ))}
                </div>
              )}
              {filesPanelOpen && conversation && (
                <ConversationFilesPanel
                  conversationId={conversation.conversation_id}
                  devUser={currentPersona.id}
                  attachedIds={attachments.flatMap((item) => (item.fileId ? [item.fileId] : []))}
                  onAttach={(file) => onAttachExisting?.(file)}
                  onClose={() => setFilesPanelOpen(false)}
                />
              )}
            </div>
          )}
          trailing={
            <>
              {/* Spec 054 §1: chế độ duyệt của người dùng, áp cho yêu cầu kế tiếp. */}
              <ApprovalModeChip />
              {/* Spec 062 (D12): thẻ việc ghim thay nút Tạm dừng; Esc vẫn tạm dừng khi đúng một việc của viewer đang chạy. */}
              <button
                type="submit"
                disabled={!inputValue.trim() || sending || replyPending || uploading || pausing}
                aria-label={sending ? t('conversation.sendingStatus') : inputWait ? t('conversation.replyToAgent')
                  : guidanceMode ? t('conversation.pause.sendGuidance') : t('conversation.send')}
                aria-busy={sending || undefined}
                className="send-btn flex h-7 w-8 flex-none items-center justify-center rounded-md bg-[var(--foreground)] text-[var(--background)] hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
              >
                <MorphIcon icon={ArrowUp} size={14} />
              </button>
            </>
          }
        />
        </div>
      </div>
      {/* Màn trống: gợi ý là chip nhỏ một dòng dưới khung soạn; vùng này cao bằng vùng lời chào nên khung soạn nằm giữa. */}
      {isEmpty && (
        <div className="min-h-0 flex-1 overflow-y-auto bg-[var(--background)] px-5 pb-6 pt-1">
          <div className="mx-auto flex max-w-3xl flex-wrap justify-center gap-2">
            {starterCards.map((card) => (
              <button
                key={card.key}
                type="button"
                onClick={() => fillPrompt(t(`conversation.starters.${card.key}.prompt`))}
                className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--card)] px-3 py-1.5 text-xs font-medium text-[var(--foreground)] transition hover:border-[var(--blue)] hover:text-[var(--blue)]"
              >
                <MorphIcon icon={card.icon} size={14} className="flex-none text-[var(--muted-foreground)]" />
                {t(`conversation.starters.${card.key}.title`)}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
    {/* Một khung bên phải duy nhất: Tiến độ hoặc một luồng. Từ 1024px nằm cạnh chat (400px); hẹp hơn thì toàn trang. */}
    {(sidePanel || (conversation && openTaskId)) && (
      <aside aria-label={sidePanel ? t('conversation.sidePanel.region') : t('taskPanel.region')}
        className={taskPanelSide
          ? 'flex max-h-full w-[min(400px,40%)] flex-none self-stretch overflow-hidden border-l border-[var(--border)] bg-[var(--card)]'
          : 'fixed inset-0 z-40 flex overflow-hidden bg-[var(--card)]'}>
        {sidePanel ?? (conversation && openTaskId && (
          <TaskPanel key={openTaskId} conversationId={conversation.conversation_id} threadId={openTaskId}
            devUser={currentPersona.id} threads={threads} runs={runs} palette={palette} steerFor={steerFor}
            onFollowUp={onFollowUpTask} sending={sending}
            followUps={followUps.byThread.get(chainLatest(openTaskId))}
            pendingFollowUps={outbox.filter((item) => item.followUpAssignmentId === chainLatest(openTaskId))}
            onReplyFollowUp={(run, text) => onReply(run, text)}
            onClose={() => setRightPane(null)} onOpenThread={openNestedTask}
            onBack={rightPane?.kind === 'thread' && rightPane.from === 'progress'
              ? () => setRightPane({ kind: 'progress' }) : undefined}
            onOpenFull={onOpenThread ? (threadId) => onOpenThread(conversation.conversation_id, threadId) : undefined} />
        ))}
      </aside>
    )}
    </div>
    {dialogProposalId && (
      <ApprovalDialog
        key={dialogProposalId}
        proposalId={dialogProposalId}
        devUser={currentPersona.id}
        proposerRef={dialogProposer}
        onClose={closeApproval}
        onDecided={(view) => onDecisionAccepted?.(view.run_id, view.revision)}
        onOpenFull={() => { const id = dialogProposalId; setDialogProposalId(null); onOpenApproval(id); }}
      />
    )}
    </MentionColorProvider>
  );
};
