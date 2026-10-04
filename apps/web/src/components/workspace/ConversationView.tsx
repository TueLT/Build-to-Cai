import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Persona } from '../../types/cai-workspace';
import type {
  AgentThreadSummary,
  ApiError,
  ConversationFileView,
  DebateJudgmentCommand,
  Message,
  ConversationView as ConversationResource,
  RequestQueueView,
  RequestView,
  RoomView,
  RunView,
  TaskView,
} from '../../api/client';
import { PrivateAnswerNote, RoomHeader, WithheldAnswer } from './RoomParts';
import type { AgentOption } from '../../api/useDirectory';
import { UPLOAD_ACCEPT, type ComposerAttachment } from '../../api/useConversation';
import {
  ComposerAttachmentChips, ConversationFilesPanel, MessageAttachments, useFileDrop,
} from './FileAttachments';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { useAnswerDrafts } from '../../api/useAnswerDrafts';
import { MessageDetails } from './MessageDetails';
import {
  buildConversationTimeline, railGroups, threadsInWindow, type ActivitySpan, type ActivityWindow, type TimelineEntry,
} from './conversationTimeline';
import { AnswerActions } from './AnswerActions';
import { RunSidePanel } from './RunStepsPanel';
import { ActivityBlock, descendantRuns } from './ActivityBlock';
import { AgentDialogueLine, TaskLine } from './InlineAgentThread';
import { TaskPanel } from './TaskPanel';
import { RequesterFilter, requesterPalette, RequesterRail, WithRequesterBadges, type RequesterPalette } from './RequesterChips';
import { Mention, MentionColorProvider, MentionText, useMarkdownMentions } from './Mentions';
import { AgentColorProvider, AgentRefAvatar } from './AgentAvatar';
import { ApprovalDialog } from './ApprovalDialog';
import { AutoApprovalNote } from './AutoApprovalNote';
import { SummarizingNotice, summaryMarkerPositions, useConversationSummaries, withSummaryMarkers } from './HistorySummary';
import { DebatePanel } from './DebatePanel';
import { PlanCard } from './PlanCard';
import { SandboxPanel } from './SandboxPanel';
import { RunTimeline } from './RunTimeline';
import { useSkillSlashMenu, type LoadSkills } from './SkillSlashMenu';
import { ApprovalModeChip } from './ApprovalModeChip';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { TERMINAL_RUN_STATUSES } from './apiLabels';
import { formatPausedSince } from './pausedSince';
import { MorphIcon } from '../common/MorphIcon';
import { ChatComposer } from '../common/ChatComposer';
import { Markdown } from '../common/Markdown';
import { CaiMascot } from '../common/CaiMascot';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';
import { AgentPicker } from './AgentPicker';
import { isProviderWait } from './ProviderStatus';
// Spec 055 §4 (slice 2): Điều hướng/Dừng, hàng đợi theo requester, @agent, Áp dụng.
import { ActiveTaskControls, TaskControls } from './ActiveTaskControls';
import { ApplyGuidanceButton } from './ApplyGuidanceButton';
import { useMentionPicker } from './MentionPicker';
import { QueuedNotice } from './QueuedNotice';
import { applyTarget, guidanceAgent, ownActiveRuns, type SteerTarget } from './steerTargets';
import {
  AlertCircle,
  ArrowDown,
  BarChart3,
  CornerUpLeft,
  X,
  FileText,
  FolderOpen,
  PanelRight,
  PanelRightClose,
  ListTodo,
  Paperclip,
  Pause,
  Play,
  Send,
  Zap,
} from 'lucide';

/** Bản sao của tập id đã đổi trạng thái mở/thu của `id`. */
function toggled(current: ReadonlySet<string>, id: string): ReadonlySet<string> {
  const next = new Set(current);
  if (!next.delete(id)) next.add(id);
  return next;
}

export interface SentMessage {
  localId: string;
  text: string;
  sentAt: string;
  requestId?: string;
  messageId?: string;
  error?: ApiError | null;
}

interface ConversationViewProps {
  conversation: ConversationResource | null;
  targetAgentId: string;
  onChangeTargetAgent: (agentId: string) => void;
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
  /** Spec 045: tạm dừng request đang chạy của viewer (nút Tạm dừng thay nút gửi, phím Esc); không truyền thì giữ nút gửi. */
  onPauseRequest?: (request: RequestView) => void;
  /** Spec 045: tiếp tục request đã tạm dừng, kèm chỉ dẫn mới (`text`) hoặc không. */
  onResumeRequest?: (request: RequestView, text?: string) => void;
  /** Spec 055 §4: Điều hướng riêng một run của request đang chạy của viewer (`sourceMessageId` khi "Áp dụng" tin của
   * người khác); không truyền thì ẩn nút Điều hướng/Áp dụng. */
  onSteerRun?: (request: RequestView, run: RunView, text: string, sourceMessageId?: string) => void;
  /** Spec 055 §4: Dừng riêng một run; không truyền thì ẩn nút Dừng. */
  onStopRun?: (run: RunView) => void;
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
      const label = Number.isNaN(time.getTime()) ? request.next_attempt_at : time.toLocaleTimeString();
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
          className={`flex items-start gap-2 rounded-lg border p-3 text-xs ${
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
export function isWaitingRequest(request: RequestView, runs: Record<string, RunView>): boolean {
  const tree = requestTree(request, runs);
  return request.status === 'active' && tree.length > 0 && !TERMINAL_RUN_STATUSES.includes(tree[0].status)
    && !tree.some((run) => run.status === 'running' || run.status === 'queued')
    && tree.some((run) => run.status === 'waiting_human');
}

/** Run chờ `input`/`access` của request active do chính viewer gửi (Spec 030 B3): tin trong khung soạn thành câu trả lời. */
export function replyableWait(requests: RequestView[], runs: Record<string, RunView>, viewerId: string): RunView | undefined {
  for (const request of requests) {
    if (request.status !== 'active') continue;
    // Spec 055 §6: câu hỏi `ask_member` trong phòng — người được hỏi trả lời được, cùng requester.
    const waiting = requestTree(request, runs).find(
      (run) => run.status === 'waiting_human' && ['input', 'access'].includes(run.wait_reason ?? '')
        && (request.requester_id === viewerId || (run.wait_reason === 'input' && run.wait_addressee === viewerId)));
    if (waiting) return waiting;
  }
  return undefined;
}

/** Spec 045: request active của chính viewer đang chạy (chưa có run, hoặc cây còn run chạy) và chưa có yêu cầu tạm dừng. */
export function runningOwnRequest(requests: RequestView[], runs: Record<string, RunView>, viewerId: string): RequestView | undefined {
  return requests.find((request) => {
    if (request.status !== 'active' || request.requester_id !== viewerId || request.pause_state) return false;
    const tree = requestTree(request, runs);
    // Spec 051: run chờ provider vẫn tính là đang chạy (tạm dừng chuyển nó sang `paused`).
    return tree.length === 0 || tree.some((run) => run.status === 'running' || run.status === 'queued'
      || isProviderWait(run));
  });
}

/** Spec 045: request active của chính viewer đang dừng (`pausing`) hoặc đã dừng (`paused`). */
export function pausedOwnRequest(requests: RequestView[], viewerId: string): RequestView | undefined {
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
    <div role="status" className="flex flex-wrap items-center justify-end gap-x-2 text-[11px] text-[var(--muted-foreground)]">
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

/** Thẻ gợi ý khi hội thoại trống; tiêu đề/mô tả/prompt lấy theo ngôn ngữ (conversation.starters.<key>). */
const starterCards = [
  { key: 'ask', icon: FileText },
  { key: 'plan', icon: ListTodo },
  { key: 'analyze', icon: BarChart3 },
  { key: 'tools', icon: Zap },
] as const;

/* Tin người dùng: bong bóng bo tròn đều bên phải. Tin agent (render markdown, cả bản nháp đang stream): văn bản trải
   hết chiều rộng cột, không nền/không bo, để bảng và code block không bị bóp hẹp. */
const SENT_BUBBLE = 'rounded-[18px] bg-[var(--sidebar-accent)] px-4 py-2.5 text-sm leading-6 text-[var(--foreground)] whitespace-pre-wrap break-words';
const AGENT_TEXT = 'w-full min-w-0 break-words text-[15px] leading-[1.75] text-[var(--foreground)]';
/** Nhãn phụ phía trên tin nhắn (ai hỏi, trả lời ai): chữ thường, nhỏ, màu mờ. */
const MESSAGE_LABEL = 'flex items-center gap-1 px-1 text-xs text-[var(--muted-foreground)]';

/** Đầu tin của agent: mascot + tên (nhiều agent cùng hội thoại nên luôn ghi rõ ai nói). Ref đầy đủ trong tooltip.
 * Spec 055 §3: huy hiệu chữ đầu tên các requester mà agent đang làm cho (`workingFor`); tin thuộc yêu cầu của ai thì
 * xem viền màu requester bao quanh (không còn chip "cho <Người>"). */
function AgentHead({ agentRef, suffix, palette, workingFor = [] }: {
  agentRef: string;
  suffix?: React.ReactNode;
  palette?: RequesterPalette;
  workingFor?: string[];
}) {
  const refDisplay = useRefDisplay();
  const avatar = <AgentRefAvatar agentRef={agentRef} size={20} />;
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
      <span className="flex items-center gap-2" data-testid="message-author">
        {palette ? <WithRequesterBadges refs={workingFor} palette={palette}>{avatar}</WithRequesterBadges> : avatar}
        <span className="text-[13px] font-semibold text-[var(--foreground)]" title={agentRef}>{refDisplay(agentRef).label}</span>
      </span>
      {suffix}
    </div>
  );
}

/** Cách đáy vùng tin nhắn dưới ngưỡng này (px) thì coi như đang ở đáy: tin mới tới sẽ tự cuộn theo. */
const STICK_TO_BOTTOM_PX = 80;

/** Bảng tiến độ đặt cạnh khung chat từ độ rộng này; hẹp hơn thì thành lớp phủ trong vùng tin nhắn. */
const SIDE_PANEL_WIDE_QUERY = '(min-width: 1280px)';
/** Spec 055 §3: khung việc của agent nằm bên phải từ độ rộng này; hẹp hơn (điện thoại) thì toàn trang. */
const TASK_PANEL_SIDE_QUERY = '(min-width: 1024px)';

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

export const ConversationView: React.FC<ConversationViewProps> = ({
  conversation,
  targetAgentId,
  onChangeTargetAgent,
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
  const wideLayout = useMediaQuery(SIDE_PANEL_WIDE_QUERY);
  // Mặc định đóng ở mọi kích thước (khối hoạt động trong luồng tin đã có tiến độ); bấm nút trên header thì mở.
  const [sidePanelOpen, setSidePanelOpen] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const composerInputRef = useRef<HTMLTextAreaElement>(null);
  // Người dùng đang ở đáy (hoặc vừa gửi tin) thì tin mới kéo theo; đã cuộn lên đọc tin cũ thì giữ nguyên chỗ.
  const stickToBottom = useRef(true);
  const lastScrollTop = useRef(0);
  const [atBottom, setAtBottom] = useState(true);
  const answerDrafts = useAnswerDrafts(conversation?.conversation_id ?? null, history, runs, currentPersona.id);

  const messageByRunId = React.useMemo(() => {
    const map = new Map<string, Message>();
    // Spec 037: câu hỏi/duyệt của run con và câu người trả lời (có `thread_id`) không phải đầu ra của run.
    for (const message of history) {
      // Spec 054: câu tiến độ không phải đầu ra của run.
      if (message.run_id && !message.thread_id && message.kind !== 'progress') map.set(message.run_id, message);
    }
    return map;
  }, [history]);

  /* Spec 055 §2: history gồm cả tin giữa agent (có `thread_id`); dòng thời gian tự xếp thành dòng việc / dòng hội thoại
     agent. Câu agent con hỏi người / xin duyệt và câu người trả lời vẫn là tin của luồng chính, gắn `thread_id`. */
  const visibleHistory = history;
  const threadById = React.useMemo(() => new Map(threads.map((thread) => [thread.thread_id, thread])), [threads]);

  /* Spec 055 §3 — "cho ai": viền trái theo màu requester cho mọi mục của một yêu cầu, huy hiệu trên avatar agent đang
     làm, "Lọc theo người"; hội thoại chỉ có một requester (hội thoại riêng) thì ẩn. */
  // Spec 055 §3/§6: viền/huy hiệu/lọc chỉ trong phòng; màu theo `color_index` của thành viên phòng.
  const isRoom = conversation?.kind === 'room' || !!room;
  const palette = React.useMemo(() => requesterPalette(requests, threads, { room: isRoom, members: room?.members }),
    [requests, threads, isRoom, room]);
  // @nhắc có màu: người theo màu thành viên (cùng màu viền), agent theo màu avatar; ai được nhắc lấy từ `addressed_to`.
  const personHue = React.useCallback((ref: string) => palette.tone(ref).hue, [palette]);
  const markdownMentions = useMarkdownMentions();
  /** Requester của một mục (viền màu): requester của yêu cầu chứa mục; tin lẻ theo `requester_ref` hoặc người gửi. */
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

  /* Spec 054 §3c: dòng thời gian theo thứ tự xảy ra (không ghim): tin người dùng, câu tiến độ, thẻ kế hoạch, dòng việc
     của agent (Spec 055), khối hoạt động (theo đoạn, tách quanh chỉ dẫn của người dùng), tin chờ duyệt, câu trả lời cuối
     — xem `conversationTimeline`. */
  const timeline = React.useMemo(() => buildConversationTimeline(visibleHistory, requests, runs, threads,
    activeFilter || undefined), [visibleHistory, requests, runs, threads, activeFilter]);
  // Spec 055 §7: mốc "Đã tóm tắt N lượt trước" sau tin cuối đã được tóm.
  const summaries = useConversationSummaries(conversation?.conversation_id ?? null, currentPersona.id, history, requests);
  const summaryPositions = React.useMemo(() => summaryMarkerPositions(timeline.entries, summaries), [timeline, summaries]);
  const summaryAgentLabel = summaries.length > 1 ? (agentId: string) => refDisplay(agentId).label : undefined;
  // Mở/thu khối hoạt động theo đoạn (khóa của mục trong dòng thời gian); xong thì khối thu gọn tại chỗ.
  const [expandedActivity, setExpandedActivity] = useState<ReadonlySet<string>>(() => new Set());
  const toggleActivity = (key: string) => setExpandedActivity((current) => toggled(current, key));

  /* Spec 055 §3: bấm dòng việc (hoặc dòng hội thoại agent, bước giao việc) mở khung việc của agent — bên phải trên
     desktop, toàn trang trên điện thoại; việc lồng mở tiếp trong cùng khung. */
  const [openTaskId, setOpenTaskId] = useState<string | null>(null);
  const openTask = (threadId: string) => setOpenTaskId(threadId);
  const openTaskThread = (_conversationId: string, threadId: string) => setOpenTaskId(threadId);
  const taskPanelSide = useMediaQuery(TASK_PANEL_SIDE_QUERY);
  /* Khối hoạt động của một đoạn trong request (Spec 054 §3c): dòng tóm tắt thu gọn; mở ra mới thấy checklist, bước chạy,
     tranh luận, sandbox. Mục cần người dùng hành động (phân xử tranh luận đang chờ, hủy request đang chờ) luôn hiện ở
     khối đang chạy. `window`: chỉ việc giao/bước trong đoạn này; `current = false` là đoạn đã kết thúc. */
  const renderActivity = (run: RunView, key: string, window: ActivityWindow = { from: null, until: null },
    current = true, notes: Message[] = [], span?: ActivitySpan) => {
    const request = requests.find((item) => item.run_id === run.run_id);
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
    const debates = current ? tree.filter((item) => item.has_debate) : [];
    const pendingDebates = debates.filter(judging);
    const actions = pendingDebates.length > 0 || cancellable ? (
      <>
        {pendingDebates.map(debate)}
        {cancellable && (
          <CancelWaitingControl disabled={sending || replyPending} onConfirm={() => onCancelWaiting!(request!)} />
        )}
      </>
    ) : undefined;
    // Trạng thái mở/thu đi theo khối đang chạy của run: khi một đoạn kết thúc (chỉ dẫn mới), khối mới bên dưới giữ trạng thái
    // người dùng đã chọn; khối của đoạn cũ thu gọn tại chỗ.
    const stateKey = current ? `${run.run_id}:current` : key;
    // Spec 055: việc đã giao là dòng việc riêng trong dòng thời gian; khối chỉ dùng để nói "đang làm việc với N agent".
    const teamThreads = threadsInWindow(threads, window)
      .filter((thread) => !thread.parent_thread_id && thread.root_run_id === run.run_id)
      .sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
    return (
      <ActivityBlock
        key={key}
        rootRun={run}
        runs={runs}
        onOpenApproval={openApproval}
        tasks={tasks}
        onOpenTask={onOpenTask}
        threads={teamThreads}
        viewer={currentPersona.id}
        expanded={expandedActivity.has(stateKey)}
        onToggle={() => toggleActivity(stateKey)}
        actions={actions}
        current={current}
        notes={notes}
        window={window}
        span={span}
        details={
          <>
            {/* Spec 040: chỉ bước của agent gốc; bước của agent con nằm trong trao đổi của nó. */}
            <RunTimeline rootRun={run} runs={runs} devUser={currentPersona.id} ownStepsOnly
              threads={threads} onOpenThread={openTaskThread} window={window} />
            {debates.filter((item) => !judging(item)).map(debate)}
            {/* Sandbox chạy code (Spec 024): code + output, thu gọn mặc định. Spec 040: chỉ lần chạy của agent gốc; lần
                chạy của agent con nằm trong trao đổi của nó. */}
            {current && run.has_sandbox && <SandboxPanel key={`sandbox-${run.run_id}`} run={run} devUser={currentPersona.id} />}
          </>
        }
      />
    );
  };
  // Kế hoạch (Spec 042): thẻ kế hoạch nằm theo dòng thời gian, tại chỗ tin kế hoạch (thay cho tin lặp các bước).
  const renderPlan = (run: RunView, key: string, anchorId?: string) => (
    <div key={key} id={anchorId ? `message-${anchorId}` : undefined}>
      <PlanCard run={run} runs={runs} devUser={currentPersona.id} onDecided={onDecisionAccepted} />
    </div>
  );
  const hasActiveRootRun = requests.some((request) =>
    request.run_id && runs[request.run_id] && !TERMINAL_RUN_STATUSES.includes(runs[request.run_id].status)
  );

  const scrollToBottom = React.useCallback((behavior: ScrollBehavior) => {
    const element = scrollRef.current;
    if (!element) return;
    if (typeof element.scrollTo === 'function') element.scrollTo({ top: element.scrollHeight, behavior });
    else element.scrollTop = element.scrollHeight;
  }, []);
  // Chỉ cuộn lên mới bỏ bám đáy: cuộn xuống do chương trình (smooth) đi qua vị trí giữa không làm mất bám đáy.
  const handleScroll = () => {
    const element = scrollRef.current;
    if (!element) return;
    const nearBottom = element.scrollHeight - element.scrollTop - element.clientHeight < STICK_TO_BOTTOM_PX;
    if (nearBottom) stickToBottom.current = true;
    else if (element.scrollTop < lastScrollTop.current) stickToBottom.current = false;
    lastScrollTop.current = element.scrollTop;
    setAtBottom(nearBottom);
  };
  // Chữ đang stream (Spec 021): mỗi đoạn mới chỉ cuộn tức thì, không smooth, để không chồng animation cuộn.
  const draftLength = answerDrafts.reduce((total, draft) => total + draft.text.length, 0);
  useEffect(() => {
    if (stickToBottom.current) scrollToBottom('smooth');
  }, [history.length, outbox.length, scrollToBottom]);
  useEffect(() => {
    if (draftLength && stickToBottom.current) scrollToBottom('auto');
  }, [draftLength, scrollToBottom]);

  // Spec 030 B3: chỉ khi chính viewer là người được hỏi (requester của request đang chờ) thì khung soạn thành câu trả lời;
  // còn lại tin gửi đi vẫn xếp hàng như tin mới. Chờ duyệt (approval) không bao giờ thành câu trả lời.
  // Người dùng bấm ✕ ở dòng "Đang trả lời …" thì tin gửi đi là yêu cầu mới (xếp hàng sau yêu cầu đang chờ, Spec 029);
  // bấm "Trả lời" ở câu hỏi thì quay lại chế độ trả lời.
  const pendingWait = replyableWait(requests, runs, currentPersona.id);
  const [dismissedWait, setDismissedWait] = useState<string | null>(null);
  const waitKey = (run: RunView) => `${run.wait_id}:${run.wait_revision}`;
  const inputWait = pendingWait && waitKey(pendingWait) !== dismissedWait ? pendingWait : undefined;
  const waitQuestion = pendingWait
    ? [...history].reverse().find((item) => item.run_id === pendingWait.run_id && item.kind === 'question')?.text ?? null
    : null;
  /* Chỉ báo "đang viết": chỉ khi request đang hoạt động chưa có khối hoạt động (vừa gửi, chưa có run); có run rồi thì
     dòng tóm tắt của khối hoạt động đã cho biết agent đang làm gì. */
  const awaitingRun = requests.some((request) => request.status === 'active' && !(request.run_id && runs[request.run_id]));
  const agentTyping = answerDrafts.length === 0
    && (awaitingRun || (!hasActiveRootRun && polling && outbox.some((message) => !message.error)));

  /* Run gốc của yêu cầu gần nhất: nguồn cho pop-up "Các bước / Đầu ra" trên thanh chat. */
  const latestRootRun = React.useMemo(() => {
    const latest = [...requests]
      .sort((a, b) => b.enqueue_sequence - a.enqueue_sequence)
      .find((request) => request.run_id && runs[request.run_id]);
    return latest ? runs[latest.run_id!] : undefined;
  }, [requests, runs]);

  const showSidePanel = sidePanelOpen && !!latestRootRun;

  const slash = useSkillSlashMenu({ value: inputValue, setValue: setInputValue, agentId: targetAgentId, loadSkills });
  // Spec 055 §4: menu "@" (nhắc agent → giao thẳng); khi mở thì nhận phím thay menu "/".
  // Phòng (Spec 055 §6): nhắc được agent của phòng và thành viên phòng (trừ chính mình).
  const mentionAgents = room
    ? agentOptions.filter((agent) => agent.agent_id === room.lead_agent_id || room.agent_ids.includes(agent.agent_id))
    : agentOptions;
  const mention = useMentionPicker({ value: inputValue, setValue: setInputValue, agents: mentionAgents,
    members: room?.members.filter((member) => member.principal_id !== currentPersona.id) });
  const picker = mention.open ? mention : slash;
  // Spec 055 §4: việc đang chạy của viewer (Điều hướng/Dừng) và đích của "Áp dụng".
  const steerTargets = onSteerRun || onStopRun ? ownActiveRuns(requests, runs, currentPersona.id) : [];
  const agentIds = React.useMemo(() => new Set([...agentOptions.map((agent) => agent.agent_id),
    ...Object.values(runs).map((run) => run.agent_ref)]), [agentOptions, runs]);
  const steerTarget = (target: SteerTarget, text: string, sourceMessageId?: string) =>
    onSteerRun?.(target.request, target.run, text, sourceMessageId);
  /* Spec 055 §3–4: Điều hướng/Dừng của việc agent giao nằm trên dòng việc và khung việc của nó; danh sách cạnh khung soạn
     chỉ còn việc không có dòng việc (run gốc). */
  const taskRunIds = new Set(threads.flatMap((thread) => (thread.child_run_id ? [thread.child_run_id] : [])));
  const composerTargets = steerTargets.filter((target) => !taskRunIds.has(target.run.run_id));
  const taskControls = (thread: AgentThreadSummary) => {
    const target = thread.child_run_id ? steerTargets.find((item) => item.run.run_id === thread.child_run_id) : undefined;
    return target ? (
      <TaskControls bare target={target} disabled={sending} onSteer={(item, text) => steerTarget(item, text)}
        onStop={(run) => onStopRun?.(run)} />
    ) : null;
  };

  /* Spec 045: request của viewer đang chạy → nút Tạm dừng (và Esc); đang dừng → chờ cây tới điểm an toàn; đã dừng → chữ
     gửi đi là chỉ dẫn mới (tiếp tục cùng run), có nút Tiếp tục. Agent đang hỏi thì chữ vẫn là câu trả lời. */
  const runningRequest = onPauseRequest ? runningOwnRequest(requests, runs, currentPersona.id) : undefined;
  const pauseRequest = pausedOwnRequest(requests, currentPersona.id);
  const pausing = pauseRequest?.pause_state === 'pausing';
  const pausedRequest = pauseRequest?.pause_state === 'paused' ? pauseRequest : undefined;
  const guidanceMode = !!pausedRequest && !inputWait && !!onResumeRequest;
  const showPauseButton = !!runningRequest || pausing;
  const rootRef = useRef<HTMLDivElement>(null);
  const pauseNow = useRef<() => void>(() => {});
  pauseNow.current = () => { if (runningRequest) onPauseRequest?.(runningRequest); };
  // Esc tạm dừng khi focus ở vùng hội thoại (hoặc không ở đâu) và không có dialog/menu nào đang mở: không lấy Esc của
  // dialog, menu "+", menu "/" (menu "/" tự preventDefault), panel file.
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

  const sendText = (text: string) => {
    const value = text.trim();
    if (!value || sending || replyPending || uploading || pausing) return;
    if (inputWait) onReply(inputWait, value);
    else if (guidanceMode) onResumeRequest!(pausedRequest!, value);
    else {
      const mentions = mention.mentionsFor(value);
      if (mentions.length) onSendMessage(value, mentions);
      else onSendMessage(value);
    }
    mention.reset();
    setInputValue('');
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

  const isEmpty = history.length === 0 && outbox.length === 0 && !polling && !error;

  // Khối hoạt động/bảng mở rộng (poll cập nhật run) làm nội dung cao lên: vẫn bám đáy nếu người dùng đang ở đáy.
  useEffect(() => {
    const element = scrollRef.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => { if (stickToBottom.current) scrollToBottom('auto'); });
    observer.observe(element);
    for (const child of Array.from(element.children)) observer.observe(child);
    return () => observer.disconnect();
  }, [scrollToBottom, isEmpty]);
  const targetMascotColor = agentMascotColor(Math.max(0, agentOptions.findIndex((agent) => agent.agent_id === targetAgentId)));
  const investigateGate = inputWait?.wait_reason === 'input' && (inputWait.wait_id ?? '').endsWith(':investigate');
  const debateJudgment = inputWait?.wait_reason === 'input' && (inputWait.wait_id ?? '').includes(':debate-judgment:');

  const sidePanel = showSidePanel && latestRootRun ? (
    <aside
      aria-label={t('conversation.sidePanel.region')}
      className={wideLayout
        ? 'no-scrollbar max-h-full w-[300px] flex-none self-start overflow-y-auto rounded-xl border border-[var(--border)] bg-[var(--card)]'
        : 'no-scrollbar absolute bottom-2 right-2 top-2 z-20 w-[min(300px,calc(100%-1rem))] overflow-y-auto rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-lg'}
    >
      <RunSidePanel rootRun={latestRootRun} runs={runs} messageByRunId={messageByRunId}
        threads={threads.filter((thread) => thread.root_run_id === latestRootRun.run_id)} viewer={currentPersona.id}
        onOpenThread={openTaskThread} />
    </aside>
  ) : null;

  /** Một tin của hội thoại. Spec 054: câu tiến độ là dòng nhẹ của agent (không nút, không nguồn); tin của agent hiện tên
   * hiển thị thay cho id (§6); câu trả lời là summary markdown đầy đủ + "Chi tiết & nguồn" (§4); tin chờ duyệt/câu hỏi đổi
   * nhãn theo đúng phiếu/lần chờ của tin (không theo trạng thái hiện tại của run, vì run có thể đã chờ phiếu khác). */
  const renderMessage = (message: Message, request?: RequestView, compactPlan = false) => {
    // Spec 055 §6: câu trả lời "xem riêng" của người khác chỉ còn một dòng gọn.
    if (message.withheld) return <WithheldAnswer key={message.message_id} message={message} />;
    const isOwnMessage = message.author_ref === currentPersona.id;
    const rawText = message.text ?? t('conversation.attachment');
    const messageText = isOwnMessage ? rawText : humanize(rawText);
    const ownRequest = isOwnMessage && message.request_id
      ? requests.find((item) => item.request_id === message.request_id)
      : undefined;
    const queued = ownRequest?.status === 'queued' ? ownRequest : undefined;
    // Spec 055 §4 (Q25): việc của chính viewer đang chạy → "Chờ · bắt đầu sau việc hiện tại".
    const queueLine = queued?.queue && queued.queue.ahead_status === 'running' && queued.queue.position <= 1 ? (
      <QueuedNotice />
    ) : queued?.queue && (queued.queue.ahead_active || queued.queue.position > 1) ? (
      <QueueStatusLine queue={queued.queue} onOpenApproval={openApproval} />
    ) : null;
    if (!isOwnMessage && message.kind === 'progress') {
      return (
        <article key={message.message_id} id={`message-${message.message_id}`} data-testid="progress-note"
          aria-label={t('conversation.progressFrom', { name: refDisplay(message.author_ref).label })}
          className="flex items-start gap-2 text-[13px] leading-5 text-[var(--muted-foreground)]">
          <AgentRefAvatar agentRef={message.author_ref} size={16} />
          <p className="min-w-0 break-words">{messageText}</p>
        </article>
      );
    }
    if (!isOwnMessage && compactPlan) {
      // Bản kế hoạch cũ (đã có bản mới ở thẻ kế hoạch): chỉ còn dòng đầu.
      return (
        <p key={message.message_id} id={`message-${message.message_id}`} data-testid="plan-superseded"
          className="text-xs text-[var(--muted-foreground)]">{messageText.split('\n')[0]}</p>
      );
    }
    // Spec 037: câu hỏi/phiếu duyệt của agent con ghi rõ agent nào hỏi; câu người trả lời ghi trả lời ai.
    const thread = message.thread_id ? threadById.get(message.thread_id) : undefined;
    const askKind = !isOwnMessage && (message.kind === 'question' || message.kind === 'approval') ? message.kind : null;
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
      ? requests.find((item) => item.request_id === message.request_id) : undefined))?.requester_id;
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
    const steeredAgent = guidanceAgent(message);
    const replyLabel = isOwnMessage && steeredAgent ? t('steer.label', { name: refDisplay(steeredAgent).label })
      : isOwnMessage && thread ? t('threads.replyTo', { name: refDisplay(thread.to_agent_ref).label }) : null;
    // Spec 055 §4 (Q10.3): tin của người khác nhắc agent đang làm việc cho viewer → nút "Áp dụng" (thành chỉ dẫn).
    const applyTo = !isOwnMessage && onSteerRun
      ? applyTarget(message, history, requests, runs, currentPersona.id, agentIds) : undefined;
    const threadLink = thread ? (
      <button type="button" className="text-xs text-[var(--muted-foreground)] underline decoration-[var(--border)] underline-offset-[3px] hover:text-[var(--foreground)] hover:decoration-current"
        onClick={() => openTask(thread.thread_id)}>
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

    return (
      <React.Fragment key={message.message_id}>
      <article
        id={`message-${message.message_id}`}
        className={isOwnMessage ? 'flex justify-end' : 'flex justify-start'}
        aria-label={t('conversation.messageFrom', { name: refDisplay(message.author_ref).label })}
      >
        {isOwnMessage ? (
          <div className="flex max-w-[75%] flex-col items-end gap-1">
            {replyLabel && <div className={MESSAGE_LABEL}>{replyLabel}</div>}
            <div className={SENT_BUBBLE}><MentionText text={messageText} addressedTo={message.addressed_to} /></div>
            <MessageAttachments attachments={message.attachments} devUser={currentPersona.id} align="end" />
          </div>
        ) : (
          <div className="flex w-full min-w-0 flex-col items-start gap-1.5">
            <AgentHead agentRef={message.author_ref} palette={palette} workingFor={workingFor.get(message.author_ref)}
              suffix={askKind ? (
              <span className="flex flex-wrap items-center gap-x-2 text-xs text-[var(--muted-foreground)]" data-testid="asked-by">
                <span>{askLabel}</span>
                {threadLink}
              </span>
            ) : null} />
            <div className="flex w-full min-w-0 flex-col items-start gap-1 pl-7">
            {askKind ? (
              <div data-testid="ask-card" data-active={askActive}
                className="w-full">
                {askActive && (
                  <p className="mb-1 text-xs font-semibold text-[var(--foreground)]">
                    {askMine
                      ? t(askKind === 'question' ? 'conversation.ask.needAnswer' : 'conversation.ask.needApproval')
                      : t(askKind === 'question' ? 'conversation.ask.waitingAnswer' : 'conversation.ask.waitingApproval', { name: askName })}
                  </p>
                )}
                <Markdown className={AGENT_TEXT} mentions={markdownMentions(message.addressed_to)}>{messageText}</Markdown>
                {askMine && (
                  <div className="mt-3 flex gap-2">
                    {askKind === 'approval' ? (
                      <button type="button" className="btn primary !h-8 !px-3 text-xs" onClick={() => openApproval(askRun!.proposal_id!)}>
                        {t('activity.openApproval')}
                      </button>
                    ) : (
                      <button type="button" className="btn !h-8 !px-3 text-xs"
                        onClick={() => { setDismissedWait(null); composerInputRef.current?.focus(); }}>
                        {t('conversation.ask.answer')}
                      </button>
                    )}
                  </div>
                )}
                {answerForMember && (
                  <div className="mt-3 flex gap-2" data-testid="member-question-actions">
                    <button type="button" className="btn !h-8 !px-3 text-xs"
                      onClick={() => { setDismissedWait(null); composerInputRef.current?.focus(); }}>
                      {t('rooms.answerInstead')}
                    </button>
                    <button type="button" className="btn ghost !h-8 !px-3 text-xs" disabled={sending || replyPending}
                      onClick={() => onReply(askRun!, t('rooms.skipAnswerText', { name: askName }))}>
                      {t('rooms.skipAnswer')}
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <Markdown className={AGENT_TEXT} mentions={markdownMentions(message.addressed_to)}>{messageText}</Markdown>
            )}
            <MessageAttachments attachments={message.attachments} devUser={currentPersona.id} />
            {/* Spec 054 §4: observation/giả thuyết/giới hạn + nguồn thu gọn trong "Chi tiết & nguồn". Spec 040: nguồn agent
                con thu thập (agent gốc không tự dẫn) xem trong trao đổi. */}
            <MessageDetails report={message.report} sources={message.source_refs} devUser={currentPersona.id}
              hiddenIds={message.child_source_ids ?? []} humanize={humanize} />
            {message.visibility === 'private' && onShareMessage && (
              <PrivateAnswerNote message={message} onShare={onShareMessage} />
            )}
            {message.kind !== 'question' && message.kind !== 'approval' && message.text && (
              <AnswerActions text={messageText} fileName={`cai-${message.message_id}.md`} />
            )}
            {applyTo && (
              <ApplyGuidanceButton agentName={refDisplay(applyTo.run.agent_ref).label} disabled={sending}
                onApply={() => steerTarget(applyTo, message.text ?? '', message.message_id)} />
            )}
            </div>
          </div>
        )}
      </article>
      {queueLine}
      </React.Fragment>
    );
  };

  const renderEntry = (entry: TimelineEntry) => {
    // Spec 054 §7: bộ duyệt tự động đã duyệt effect thay requester — một dòng nhẹ theo thứ tự thời gian.
    if (entry.kind === 'message' && entry.message.kind === 'auto_approval') {
      return <AutoApprovalNote key={entry.message.message_id} message={entry.message} />;
    }
    if (entry.kind === 'message') return renderMessage(entry.message, entry.request, entry.compactPlan);
    if (entry.kind === 'plan') return renderPlan(entry.run, entry.key, entry.message?.message_id);
    if (entry.kind === 'activity') {
      return renderActivity(entry.run, entry.key, entry.window, entry.current, entry.notes, entry.span);
    }
    // Spec 055 §3: dòng việc của agent tại lúc giao, và tin giữa agent của việc đó.
    if (entry.kind === 'task') {
      return (
        <TaskLine key={entry.key} thread={threadById.get(entry.thread.thread_id) ?? entry.thread} runs={runs}
          viewer={currentPersona.id} palette={palette} active={openTaskId === entry.thread.thread_id}
          controls={taskControls(threadById.get(entry.thread.thread_id) ?? entry.thread)}
          onOpen={(thread) => openTask(thread.thread_id)} />
      );
    }
    if (entry.kind === 'dialogue') {
      return (
        <AgentDialogueLine key={entry.key} message={entry.message} thread={entry.thread}
          onOpen={(thread) => openTask(thread.thread_id)} />
      );
    }
    // Lỗi/backoff của request đặt ngay sau các mục của chính request đó.
    return <RequestNotices key={entry.key} requests={[entry.request]} />;
  };

  return (
    <AgentColorProvider agents={agentOptions}>
    <MentionColorProvider hueOf={personHue}>
    <div ref={rootRef} className={`relative mx-auto flex h-[calc(100dvh-var(--topbar-height)-1.5rem)] gap-3 ${showSidePanel && wideLayout ? 'max-w-[88rem]' : 'max-w-6xl'}`}>
    <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--card)]">
      {/* Header mỏng đầu vùng chat (có ngay khi có tin, để không nhảy layout khi run đầu tiên bắt đầu): nút bảng tiến độ
          nằm trong luồng bố cục, không đè lên tin nhắn. */}
      {(!isEmpty || room) && (
        <div className="flex h-10 flex-none items-center justify-end gap-2 border-b border-[var(--border)] bg-[var(--background)] px-3">
          {room && <RoomHeader room={room} viewer={currentPersona.id} />}
          {/* Spec 055 §3: "Lọc theo người" trong phòng. */}
          <RequesterFilter palette={palette} value={activeFilter} onChange={setRequesterFilter} />
          {latestRootRun && (
            <button
              type="button"
              onClick={() => setSidePanelOpen(!sidePanelOpen)}
              aria-pressed={sidePanelOpen}
              aria-label={sidePanelOpen ? t('conversation.sidePanel.hide') : t('conversation.sidePanel.show')}
              title={sidePanelOpen ? t('conversation.sidePanel.hide') : t('conversation.sidePanel.show')}
              className={`flex h-7 w-7 items-center justify-center rounded-lg transition ${
                sidePanelOpen
                  ? 'bg-[var(--blue-soft)] text-[var(--blue)]'
                  : 'text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]'
              }`}
            >
              <MorphIcon icon={sidePanelOpen ? PanelRightClose : PanelRight} size={16} />
            </button>
          )}
        </div>
      )}

      {/* Lớp phủ bảng tiến độ (bố cục hẹp) nằm trong vùng tin nhắn, không bao giờ che khung soạn tin. */}
      <div className="relative flex min-h-0 flex-1 flex-col">
      <div ref={scrollRef} onScroll={handleScroll} className={`flex-1 overflow-y-auto bg-[var(--background)] px-5 md:px-8 ${isEmpty ? 'pb-5 pt-6' : 'py-6'}`}>
        {/* Màn trống: lời chào nằm sát trên khung soạn; khung soạn và gợi ý ở giữa màn hình (xem vùng gợi ý bên dưới). */}
        {isEmpty && (
          <div className="flex min-h-full flex-col items-center justify-end text-center">
            <div className="flex items-center gap-2.5">
              <CaiMascot color={targetMascotColor} anim="wave" scale={3} className="flex-none" />
              <h3 className="text-xl font-semibold tracking-tight text-[var(--foreground)]">{t('conversation.emptyTitle')}</h3>
            </div>
          </div>
        )}

        {!isEmpty && (
          <div role="log" aria-label={t('conversation.log')} className="mx-auto flex w-full max-w-3xl flex-col gap-4">
            {/* Phòng: các mục liền nhau của một yêu cầu nằm trong một viền màu requester (RequesterRail). */}
            {railGroups(timeline.entries, entryRequester).map((group) => (
              <RequesterRail key={`rail-${group.key}`} refId={group.requester} palette={palette}>
                {group.entries.map((entry) => withSummaryMarkers(entry, renderEntry(entry), summaryPositions,
                  summaryAgentLabel))}
              </RequesterRail>
            ))}

            {outbox.length > 0 && (
              <RequesterRail refId={currentPersona.id} palette={palette}>
                {outbox.map((message) => (
                  <article key={message.localId} className="flex justify-end" aria-label={t('conversation.outgoing')}>
                    <div className="flex max-w-[75%] flex-col items-end gap-1">
                      {/* Tin đang gửi chỉ mờ đi (nhãn của article đã báo cho trình đọc màn hình); chấm "đang viết" bên dưới cho biết đã nhận. */}
                      <div className={`${SENT_BUBBLE} opacity-70`}>{message.text}</div>
                      {message.error && (
                        <div className="mt-1 w-full text-left">
                          <ApiErrorBanner error={message.error} />
                        </div>
                      )}
                    </div>
                  </article>
                ))}
              </RequesterRail>
            )}

            {/* Request vừa gửi chưa có tin trong history: khối hoạt động sau tin đang gửi. */}
            {timeline.pending.map((request) => {
              const root = request.run_id ? runs[request.run_id] : undefined;
              if (!root) return null;
              return (
                <RequesterRail key={`pending-${request.request_id}`} refId={request.requester_id} palette={palette}>
                  {root.has_plan && renderPlan(root, `plan-pending-${root.run_id}`)}
                  {renderActivity(root, `activity-${root.run_id}-pending`)}
                </RequesterRail>
              );
            })}

            {answerDrafts.map((draft) => {
              const author = runs[draft.runId]?.agent_ref ?? conversation?.target_agent_id ?? '';
              const draftRequester = requests.find((request) => request.run_id === draft.runId)?.requester_id;
              return (
                <RequesterRail key={`draft-${draft.runId}`} refId={draftRequester} palette={palette}>
                  <article
                    className="flex justify-start"
                    aria-label={t('conversation.streamingFrom', { name: refDisplay(author).label })}
                    aria-busy="true"
                  >
                    {/* Phần tạm khi stream render markdown như tin nhắn thật để khi thay vào không nhảy layout; con trỏ nối cuối chữ. */}
                    <div className="flex w-full min-w-0 flex-col items-start gap-1.5">
                      <AgentHead agentRef={author} />
                      <div className="w-full min-w-0 pl-7" data-testid="answer-draft">
                        <Markdown className={AGENT_TEXT} trailing={
                          <span aria-hidden="true" data-testid="answer-cursor" className="ml-0.5 inline-block h-4 w-[2px] translate-y-0.5 animate-pulse bg-[var(--foreground)]" />
                        }>{draft.text}</Markdown>
                      </div>
                    </div>
                  </article>
                </RequesterRail>
              );
            })}

            {agentTyping && (
              <div role="status" aria-label={t('conversation.thinking')} className="flex justify-start" data-testid="typing-indicator">
                <div className="flex items-center gap-1 py-2">

                  {[0, 1, 2].map((dot) => (
                    <span key={dot} aria-hidden="true" className="typing-dot h-1.5 w-1.5 rounded-full bg-[var(--muted-foreground)]" />
                  ))}
                </div>
              </div>
            )}

            <SummarizingNotice requests={requests} />
            <RequestNotices requests={timeline.pending} />
            {error && <ApiErrorBanner error={error} onRetry={onResumePolling} />}
            {pollExhausted && (
              <div role="alert" className="flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 text-[11px] text-[var(--amber)]">
                <span>{t('conversation.pollExhausted')}</span>
                <button type="button" className="btn ghost text-xs" onClick={onResumePolling}>{t('conversation.resumePolling')}</button>
              </div>
            )}
          </div>
        )}

      </div>
      {!isEmpty && !atBottom && (
        <button
          type="button"
          onClick={() => { stickToBottom.current = true; scrollToBottom('smooth'); }}
          aria-label={t('conversation.scrollToBottom')}
          title={t('conversation.scrollToBottom')}
          className="absolute bottom-3 left-1/2 z-10 flex h-8 w-8 -translate-x-1/2 items-center justify-center rounded-full border border-[var(--border)] bg-[var(--card)] text-[var(--muted-foreground)] shadow-md transition hover:text-[var(--foreground)]"
        >
          <MorphIcon icon={ArrowDown} size={16} />
        </button>
      )}
      {!wideLayout && sidePanel}
      </div>

      {(pausing || pausedRequest) && (
        <div className="px-5 pb-2">
          <div
            role="status"
            className="mx-auto flex max-w-3xl flex-wrap items-center gap-2 rounded-2xl border border-[var(--border)] bg-[var(--secondary)] px-4 py-2 text-sm leading-6 text-[var(--foreground)]"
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
        <div className="px-5 pb-2">
          <ActiveTaskControls targets={composerTargets} disabled={sending}
            onSteer={(target, text) => steerTarget(target, text)} onStop={(run) => onStopRun?.(run)} />
        </div>
      )}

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
        <ComposerAttachmentChips items={attachments} onRemove={(id) => onRemoveAttachment?.(id)} />
        <ChatComposer
          compact
          header={inputWait && (replyPending || debateJudgment || inputWait.wait_reason === 'access' || investigateGate) ? (
            /* Dòng trạng thái trong khung soạn, chỉ khi cần (đang gửi trả lời, tranh luận, chờ quyền, nút trả lời nhanh);
               trả lời câu hỏi thường thì không có dòng "Trả lời <agent>" — nút Trả lời trên thẻ hỏi đưa con trỏ vào ô soạn. */
            <div role="status" data-testid="reply-to" className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 px-3 pt-2 text-xs">
              <MorphIcon icon={CornerUpLeft} size={13} className="flex-none text-[var(--amber)]" />
              <span className="flex-none font-semibold text-[var(--amber)]">
                {replyPending ? t('conversation.wait.replyPending')
                  : debateJudgment ? t('debate.waitBanner')
                  : inputWait.wait_reason === 'access' ? t('conversation.wait.access')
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
                <button type="button" onClick={() => { setDismissedWait(waitKey(inputWait)); composerInputRef.current?.focus(); }}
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
          popover={picker.menu}
          className="mx-auto w-full max-w-3xl"
          value={inputValue}
          onChange={setInputValue}
          onSubmit={handleSubmit}
          ariaLabel={inputWait ? t('conversation.replyToQuestion')
            : guidanceMode ? t('conversation.pause.guidancePlaceholder') : t('conversation.placeholder')}
          placeholder={inputWait ? t('conversation.replyToQuestion')
            : guidanceMode ? t('conversation.pause.guidancePlaceholder') : t('conversation.composerPlaceholder')}
          // Menu "+" hiện chỉ khi có mục dùng được (đính kèm); không có thì chừa khoảng trống để chữ không sát mép.
          leading={!canAttach ? <span aria-hidden="true" className="w-1.5 flex-none" /> : (
            <div ref={composerMenuRef} className="relative flex-none">
              <button
                ref={composerMenuButtonRef}
                type="button"
                className="flex h-7 w-7 items-center justify-center rounded-full text-base font-medium text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)]"
                aria-label={t('conversation.composerTools')}
                aria-expanded={composerMenuOpen}
                onClick={() => setComposerMenuOpen((value) => !value)}
              >
                +
              </button>
              {composerMenuOpen && (
                <div className="absolute bottom-10 left-0 z-20 w-44 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] p-1.5 shadow-lg">
                  <button
                    type="button"
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-[var(--foreground)] transition hover:bg-[var(--secondary)]"
                    onClick={() => { setComposerMenuOpen(false); fileInputRef.current?.click(); }}
                  >
                    <MorphIcon icon={Paperclip} size={16} />
                    <span>{t('conversation.attach')}</span>
                  </button>
                  {conversation && (
                    <button
                      type="button"
                      className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-[var(--foreground)] transition hover:bg-[var(--secondary)]"
                      onClick={() => { setComposerMenuOpen(false); setFilesPanelOpen(true); }}
                    >
                      <MorphIcon icon={FolderOpen} size={16} />
                      <span>{t('files.openPanel')}</span>
                    </button>
                  )}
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
              {/* Hội thoại mới: chọn agent đích ngay cạnh nút gửi (như bộ chọn model). */}
              {!conversation && agentOptions.length > 0 && (
                <AgentPicker agents={agentOptions} value={targetAgentId} onChange={onChangeTargetAgent} />
              )}
              {/* Spec 045: đang chạy thì nút Tạm dừng thay nút gửi; ô nhập có chữ thì vẫn có nút gửi (tin mới xếp hàng). */}
              {(!showPauseButton || inputValue.trim()) && (
                <button
                  type="submit"
                  disabled={!inputValue.trim() || sending || replyPending || uploading || pausing}
                  aria-label={sending ? t('conversation.sendingStatus') : inputWait ? t('conversation.replyToAgent')
                    : guidanceMode ? t('conversation.pause.sendGuidance') : t('conversation.send')}
                  className="flex h-7 w-7 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
                >
                  <MorphIcon icon={Send} size={13} />
                </button>
              )}
              {showPauseButton && (
                <button
                  type="button"
                  disabled={pausing}
                  onClick={() => pauseNow.current()}
                  aria-label={pausing ? t('conversation.pause.pausing') : t('conversation.pause.action')}
                  title={pausing ? t('conversation.pause.pausing') : t('conversation.pause.actionHint')}
                  className="flex h-7 w-7 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
                >
                  <MorphIcon icon={Pause} size={13} />
                </button>
              )}
            </>
          }
        />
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
    {wideLayout && sidePanel}
    {conversation && openTaskId && (
      <aside aria-label={t('taskPanel.region')}
        className={taskPanelSide
          ? 'flex max-h-full w-[min(420px,40%)] flex-none self-stretch overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)]'
          : 'fixed inset-0 z-40 flex overflow-hidden bg-[var(--card)]'}>
        <TaskPanel key={openTaskId} conversationId={conversation.conversation_id} threadId={openTaskId}
          devUser={currentPersona.id} threads={threads} runs={runs} palette={palette} controls={taskControls}
          onClose={() => setOpenTaskId(null)} onOpenThread={openTask}
          onOpenFull={onOpenThread ? (threadId) => onOpenThread(conversation.conversation_id, threadId) : undefined} />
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
    </AgentColorProvider>
  );
};
