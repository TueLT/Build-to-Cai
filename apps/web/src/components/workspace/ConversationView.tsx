import React, { useEffect, useRef, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { Persona } from '../../types/cai-workspace';
import type {
  AgentThreadSummary,
  ApiError,
  ChoiceAnswerCommand,
  ConversationFileView,
  DebateJudgmentCommand,
  EffectStatus,
  Message,
  ConversationView as ConversationResource,
  PlanView,
  RequestView,
  RoomView,
  RunActivityItem,
  RunView,
  TaskView,
} from '../../api/client';
import { PrivateAnswerNote, RoomBar, SharedAnswerNote, WithheldAnswer, type RunningTask } from './RoomParts';
import { useDirectory, type AgentOption } from '../../api/useDirectory';
import type { ComposerAttachment } from '../../api/useConversation';
import { MessageAttachments } from './FileAttachments';
import { toast } from '../common/Toaster';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { previewText } from './displayText';
import { useAnswerDrafts } from '../../api/useAnswerDrafts';
import { MessageDetails, SHOW_ANSWER_DETAILS } from './MessageDetails';
import {
  buildConversationTimeline, groupTraces, TASK_MESSAGE_TOOL, isPlanMessage, threadsInWindow, type ActivityWindow,
  type TimelineEntry,
} from './conversationTimeline';
import { groupRows, localDay, type RowItem } from './messageRows';
import { AgentAvatarBox, DayDivider, MessageRow, UnreadDivider, useIsAgent } from './MessageRow';
import { AnswerActions } from './AnswerActions';
import { ActivityBlock, descendantRuns } from './ActivityBlock';
import { FollowUpStatus, TaskStatus, WaitClock } from './InlineAgentThread';
import { DelegationMessage } from './StepCards';
import { ResultLine, RunActivitySource, RunPlanSource, TaskMessageLine, TraceGroup } from './TurnTrace';
import { ConnectCards } from './ConnectCard';
import {
  PinnedTaskCards, hashNote, ownTasks, parseHashMessage, waitingOnRequester, type OwnTask, type TaskCardExtras,
} from './PinnedTasks';
import { RunDetailsMenu } from './RunDetailsMenu';
import type { SourceRefExt } from './sourceTree';
import { indexFollowUps } from './followUps';
import type { ThreadSteer } from './TaskPanel';
import { RequesterFilter, requesterPalette, WithRequesterBadges } from './RequesterChips';
import { Mention, MentionColorProvider, MentionText, useMarkdownMentions } from './Mentions';
import { AutoApprovalNote } from './AutoApprovalNote';
import { DECISION_MARK, OutcomeStatus, type OutcomeLine } from './StatusLine';
import { SummarizingNotice, summaryMarkerPositions, useConversationSummaries, withSummaryMarkers } from './HistorySummary';
import { DebatePanel } from './DebatePanel';
import { ChoiceAnswerCard, ChoiceCard } from './ChoiceCard';
import { PlanCard } from './PlanCard';
import type { LoadSkills } from './SkillSlashMenu';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { taskStatusLabel, TERMINAL_RUN_STATUSES } from './apiLabels';
import { formatPausedSince } from './pausedSince';
import { MorphIcon } from '../common/MorphIcon';
import { Skeleton } from '../common/Loading';
import { ConversationComposer, type ConversationComposerHandle } from './ConversationComposer';
import { ConversationScrollChrome } from './ConversationScrollChrome';
import { ConversationRightPane, RoomHeader, type RightPane } from './ConversationPanes';
import { ComputerPanel } from './computer/ComputerPanel';
import { ComputerStripLine, useConversationComputers } from './computer/ComputerStripLine';
import { OpenAgentProfileProvider } from './agentProfileLink';
import { EntityChipsScope, ProposedChip, ProposedEntityPanel, TaskChip, useProposedEntities, type ProposalRef } from './EntityChips';
import type { EntityToken } from '../common/entityTokens';
import type { ProposedEntity } from './proposedEntities';
import { RegistryAgentProfile } from './RegistryAgentProfile';
import type { TicketDraft } from './TicketsView';
import { Markdown } from '../common/Markdown';
import { StreamingDraft } from './StreamingDraft';
import { CaiMascot } from '../common/CaiMascot';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';
import { MASCOT_COLORS } from '../../lib/caiMascotSprite';
import { useChatLayout } from '../../lib/chatLayout';
import { useChatStyle } from '../../lib/chatStyle';
// Spec 055 §4 (slice 2): hàng đợi theo requester, @agent, Áp dụng; Điều hướng/Dừng chỉ còn cạnh khung soạn (run con chưa
// có thẻ việc) — dòng lượt agent gốc đã bỏ hai nút (06/10).
import { ActiveTaskControls } from './ActiveTaskControls';
import { ApplyGuidanceButton } from './ApplyGuidanceButton';
import { QueuedNotice } from './QueuedNotice';
import { isLayoutTransitioning } from '../../lib/motion';
import { applyTarget, guidanceAgent, ownActiveRuns, type SteerTarget } from './steerTargets';
import { sameData } from '../../api/sameData';
import { agentSuggestions } from './agentStarters';
import {
  CancelWaitingControl, QueueStatusLine, RequestNotices, SEEN_KEY, hasRequestNotice, isSystemRef, isWaitingRequest,
  pausedOwnRequest, readSeen, replyableWaits, retryingOwnRequests, runningOwnRequest, writeSeen,
} from './ConversationParts';
import {
  CornerUpLeft,
  X,
  Pause,
  Play,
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
  /** Spec 086: trả lời thẻ trắc nghiệm (`choice_answers` thay chữ); trả lỗi để thẻ hiện tại chỗ và giữ lựa chọn. Không
   * truyền thì thẻ chỉ xem, câu hỏi trả lời bằng chữ như cũ. */
  onChoiceReply?: (run: RunView, answers: ChoiceAnswerCommand[]) => Promise<ApiError | null>;
  /** Spec 030 B1: hủy request đang chờ người (chỉ hiện cho requester); không truyền thì ẩn nút. */
  onCancelWaiting?: (request: RequestView) => void;
  /** Spec 045: tạm dừng request đang chạy của viewer (phím Esc khi đúng một việc của viewer đang chạy — Spec 062 bỏ nút
   * Tạm dừng, thẻ việc ghim thay); không truyền thì Esc không làm gì. */
  onPauseRequest?: (request: RequestView) => void;
  /** Issue #169: hủy request của viewer đang xếp hàng chờ thử lại sau lượt lỗi (nút Dừng/Esc khi không việc nào của viewer
   * đang chạy); không truyền thì việc chờ thử lại không dừng được. */
  onCancelQueued?: (request: RequestView) => void;
  /** Spec 045: tiếp tục request đã tạm dừng, kèm chỉ dẫn mới (`text`) hoặc không. */
  onResumeRequest?: (request: RequestView, text?: string) => void;
  /** Spec 055 §4: Điều hướng riêng một run của request đang chạy của viewer (`sourceMessageId` khi "Áp dụng" tin của
   * người khác); không truyền thì ẩn nút Điều hướng/Áp dụng. */
  onSteerRun?: (request: RequestView, run: RunView, text: string, sourceMessageId?: string) => void;
  /** Spec 049: chữ gõ khi việc của viewer đang chạy → chỉ dẫn cho run gốc (Spec 055 §4); việc đã xong trước khi chỉ dẫn
   * tới (409) thì gửi thành tin mới. Không truyền thì Enter xếp tin mới như trước. */
  onRedirectRun?: (request: RequestView, run: RunView, text: string) => void;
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
  /** Spec 085: mở việc theo ID (dòng hệ thống "… đã báo xong việc …" của lượt do kết quả việc mở). */
  onOpenTaskId?: (taskId: string) => void;
  /** Spec 026: file đang soạn kèm tin nhắn (chip) và thao tác; không truyền thì ẩn đính kèm. */
  attachments?: ComposerAttachment[];
  onAttachFiles?: (files: File[]) => void;
  onRemoveAttachment?: (localId: string) => void;
  onAttachExisting?: (file: ConversationFileView) => void;
  uploading?: boolean;
  /** Spec 037: trao đổi giữa agent của hội thoại (thẻ giao việc) và mở trang trao đổi. */
  threads?: AgentThreadSummary[];
  onOpenThread?: (conversationId: string, threadId: string) => void;
  /** Đã gửi quyết định ở thẻ kế hoạch: theo dõi run sau quyết định. */
  onDecisionAccepted?: (runId: string, revision: number) => void;
  /** Spec 055: hội thoại là phòng (đầu phòng: thành viên, agent) và chia sẻ câu trả lời "xem riêng" với cả phòng. */
  room?: RoomView;
  onShareMessage?: (messageId: string) => Promise<void>;
  /** Hồ sơ agent ở khung bên phải (bấm agent trong chat): mở hội thoại riêng với agent, mở cấu hình agent, mở hội thoại
   * theo id (tab Routine). Không truyền thì hồ sơ ẩn các nút tương ứng. */
  onStartAgentConversation?: (agentId: string) => void;
  onConfigureAgent?: (agentId: string) => void;
  onOpenConversationById?: (conversationId: string) => void;
  /** Khi agent chờ quyền: mở form "Tạo ticket" điền sẵn để xin quyền (Spec 065). Không có = người xem không tạo được ticket. */
  onRequestAccessTicket?: (draft: TicketDraft) => void;
  /** Người xem có trang Quản trị: mở thẳng tab Role & quyền để tự cấp quyền thay vì gửi ticket. */
  onOpenAccessSettings?: () => void;
  /** URL đã trỏ tới một hội thoại có sẵn nhưng hội thoại chưa mở xong (deep link): hiện khung chờ, không hiện màn trống. */
  opening?: boolean;
}

/** Proposal của tin phiếu duyệt còn chờ (`msg:<run>:proposal:<proposal_id>:<revision>`; proposal id có thể chứa ":"). */
function proposalOfMessage(message: Message): string | null {
  const prefix = message.run_id ? `msg:${message.run_id}:proposal:` : '';
  if (!prefix || !message.message_id.startsWith(prefix)) return null;
  const rest = message.message_id.slice(prefix.length);
  const end = rest.lastIndexOf(':');
  return end > 0 ? rest.slice(0, end) : null;
}

/** Câu chào của màn trống (conversation.greeting.<key>), giữa mascot và khung soạn. Mỗi agent một câu cố định theo id
 * (không đổi giữa các lần mở) nên các agent "có giọng" khác nhau. */
const GREETINGS = ['help', 'listen', 'start', 'tricky'] as const;

function greetingKey(agentId: string): (typeof GREETINGS)[number] {
  let hash = 0;
  for (const char of agentId) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return GREETINGS[hash % GREETINGS.length];
}

/* Tin của agent (render markdown, cả bản nháp đang stream): chữ chạy tối đa ~900px (`.msg-body .markdown`), bảng và code
   block dùng hết chiều rộng của luồng (tự cuộn ngang). */
const AGENT_TEXT = 'w-full min-w-0 break-words text-[length:var(--chat-body)] leading-[1.6] text-[var(--foreground)]';
/** Nhãn phụ phía trên nội dung tin (điều hướng việc của ai, trả lời ai): 12px, màu meta. */
const MESSAGE_LABEL = 'flex items-center gap-1 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]';
/** Spec 094: ticket điền sẵn từ câu trả lời thiếu tool — giới hạn của `CreateTicketCommand` (tiêu đề 120, mô tả 8000; phần
 * còn lại của mô tả dành cho link hội thoại). */
const TICKET_TITLE_MAX = 120;
const TICKET_ANSWER_MAX = 7000;

/** Câu xác nhận của platform sau khi effect giao việc được áp dụng (`effect.applied` — backend/harness/runtime/messages.py):
 * thẻ giao việc đã nói trạng thái nên câu này là trùng (phản hồi #3), luồng chính ẩn nó. */
const HANDOFF_ACKS = new Set(['Đã chuyển việc và gửi thông báo cho người nhận.']);

/** Một mục của luồng chính trước khi gom hàng: mục của dòng thời gian, tin đang gửi, chữ đang stream. */
type StreamValue =
  | { kind: 'entry'; entry: TimelineEntry }
  /** Dòng "đang làm" của lượt đang chạy, ngay sau mục mới nhất của request. */
  | { kind: 'live'; turn: Extract<TimelineEntry, { kind: 'activity' }> }
  | { kind: 'outbox'; message: SentMessage }
  | { kind: 'draft'; runId: string; streamId: string; text: string; done: boolean };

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
  onChoiceReply,
  onCancelWaiting,
  onPauseRequest,
  onCancelQueued,
  onResumeRequest,
  onSteerRun,
  onRedirectRun,
  onStopRun,
  onFollowUpTask,
  currentPersona,
  loadSkills,
  agentOptions = [],
  tasks = [],
  onOpenTask,
  onOpenTaskId,
  attachments = [],
  onAttachFiles,
  onRemoveAttachment,
  onAttachExisting,
  uploading = false,
  threads = [],
  onOpenThread,
  onDecisionAccepted,
  room,
  onShareMessage,
  onStartAgentConversation,
  onConfigureAgent,
  onOpenConversationById,
  onRequestAccessTicket,
  onOpenAccessSettings,
  opening = false,
}) => {
  const { t, i18n } = useTranslation();
  const refDisplay = useRefDisplay();
  // Spec 054 §6: chữ của tin agent (kể cả câu platform dựng) hiện tên hiển thị thay cho id agent/member.
  const humanize = useHumanizeRefs();
  // Phiếu duyệt trong hội thoại mở thẳng màn duyệt đầy đủ (`onOpenApproval`, ApprovalPanel ở App).
  const openApproval = onOpenApproval;
  /* Khung soạn tin là component riêng (ConversationComposer): chữ đang gõ, menu "+"/"/"/"@", đính kèm nằm trong đó nên
     gõ phím không render lại màn này. Màn này chỉ điều khiển qua handle (focus, đặt chữ) và nhận tin cần gửi. */
  const composerRef = useRef<ConversationComposerHandle>(null);
  // Có menu/panel của khung soạn đang mở: Esc khi đó thuộc về menu, không tạm dừng việc.
  const [composerOverlay, setComposerOverlay] = useState(false);

  // Cài đặt › Giao diện chat: "Slack – sát trái" bỏ cột giữa, luồng tin và ô soạn trải hết chiều ngang (màn trống vẫn ở giữa).
  const chatLayout = useChatLayout();
  // Spec 099: Style 1 (tối giản) / Style 2 (bong bóng) / Style 3 (Mực), chọn riêng với bố cục; CSS đọc `data-chat-style`.
  const chatStyle = useChatStyle();
  // Khung bên phải mặc định đóng; bấm agent mở hồ sơ/cấu hình agent, bấm việc mở luồng (không mở thêm cột).
  const [rightPane, setRightPane] = useState<RightPane>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  // Người dùng đang ở đáy (hoặc vừa gửi tin) thì tin mới kéo theo; đã cuộn lên đọc tin cũ thì giữ nguyên chỗ.
  const stickToBottom = useRef(true);
  const lastScrollTop = useRef(0);
  // Mép mờ, nút về đáy / "↓ N tin mới" và trạng thái cuộn: ConversationScrollChrome (cuộn không render lại màn này).
  const answerDrafts = useAnswerDrafts(conversation?.conversation_id ?? null, history, runs, currentPersona.id);

  // Vạch "Tin mới": đã đọc tới đâu ở lần mở trước (chụp lúc mở), rồi ghi lại tin mới nhất đang thấy.
  const seenKey = conversation ? `${SEEN_KEY}.${currentPersona.id}.${conversation.conversation_id}` : null;
  // Chụp khi hội thoại có mặt: mở thẳng (F5, deep link) thì view dựng trước, lúc hội thoại chưa về (App giữ key theo id).
  const [seen, setSeen] = useState(() => ({ key: seenKey, after: readSeen(seenKey) }));
  if (seen.key === null && seenKey !== null) setSeen({ key: seenKey, after: readSeen(seenKey) });
  const unreadAfter = seen.after;
  // Các phép tính trên cả history/requests dưới đây bọc useMemo: không chạy lại theo từng phím gõ ở khung soạn.
  const latestSequence = React.useMemo(() => history.reduce((max, message) => Math.max(max, message.sequence), -1), [history]);
  useEffect(() => {
    if (seenKey && latestSequence >= 0) writeSeen(seenKey, latestSequence);
  }, [seenKey, latestSequence]);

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
  // Bấm agent trong chat (avatar/tên, @nhắc, danh sách agent của phòng): hồ sơ agent ở khung bên phải, như Workspace.
  const openAgentProfile = React.useCallback((agentId: string) => setRightPane({ kind: 'agent', id: agentId }), []);
  const openTask = (threadId: string) => setRightPane({ kind: 'thread', id: threadId });
  // Việc lồng / việc cấp trên mở trong cùng khung.
  const openNestedTask = openTask;

  // Phòng (Spec 055 §6): menu "@" nhắc được agent của phòng và thành viên phòng (trừ chính mình); agent chính đứng đầu
  // (phản hồi #15). Chat riêng không có "@" (cả menu "+" lẫn gợi ý ô soạn): tin luôn gửi cho agent của hội thoại.
  const mentionAgents = React.useMemo(() => (room
    ? agentOptions.filter((agent) => agent.agent_id === room.lead_agent_id || room.agent_ids.includes(agent.agent_id))
    : []), [room, agentOptions]);
  const mentionMembers = React.useMemo(() => room?.members.filter((member) => member.principal_id !== currentPersona.id),
    [room, currentPersona.id]);
  // Spec 055 §4: việc đang chạy của viewer (Điều hướng/Dừng) và đích của "Áp dụng".
  const canSteer = !!(onSteerRun || onStopRun);
  const steerTargets = React.useMemo(() => (canSteer ? ownActiveRuns(requests, runs, currentPersona.id) : []),
    [canSteer, requests, runs, currentPersona.id]);
  const agentIds = React.useMemo(() => new Set([...agentOptions.map((agent) => agent.agent_id),
    ...Object.values(runs).map((run) => run.agent_ref)]), [agentOptions, runs]);
  const isAgent = useIsAgent(agentIds);
  // Agent của chính hội thoại này (không phải mọi agent trong danh bạ): agent đích/của phòng và agent đã chạy ở đây.
  const conversationAgents = React.useMemo(() => [
    ...(room ? [room.lead_agent_id, ...room.agent_ids] : [targetAgentId]),
    ...Object.values(runs).map((run) => run.agent_ref),
  ].filter(Boolean), [room, targetAgentId, runs]);
  const computers = useConversationComputers(currentPersona.id, conversationAgents, Boolean(conversation));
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
  /* Spec 137 (AP-4): lời gọi tool của lượt (cả agent con) cần tài khoản connector → thẻ "Kết nối" dưới câu trả lời (Spec
     164: thẻ "Cho phép" khi người hỏi chưa cho agent dùng tài khoản riêng); "Làm tiếp" gửi agent đã trả lời một câu nhờ
     làm tiếp như gõ ở ô soạn. */
  const connectCards = (run: RunView, agentId?: string) => (
    <ConnectCards items={activityByRun[run.run_id] ?? NO_ITEMS} devUser={currentPersona.id}
      requester={requestIndex.byRun.get(run.run_id)?.requester_id} conversationId={conversation?.conversation_id}
      onContinue={agentId ? (prompt) => assignFromCard(agentId, prompt) : undefined} />
  );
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
  const jumpToBottom = React.useCallback(() => { stickToBottom.current = true; scrollToBottom('smooth'); }, [scrollToBottom]);
  /* Đang bám đáy thì tin mới kéo theo tức thì: cuộn smooth đuổi theo nội dung đang cao lên (ResizeObserver bên dưới cuộn
     'auto' giữa chừng) làm màn hình khựng/nhảy (07/10). Smooth chỉ còn khi người dùng chủ động (gửi tin, "↓ N tin mới"). */
  useEffect(() => {
    if (stickToBottom.current) scrollToBottom('auto');
  }, [history.length, outbox.length, scrollToBottom]);
  // Chữ đang stream (Spec 021): mỗi khung hình chữ dài thêm thì cuộn tức thì (không smooth, không chồng animation cuộn),
  // ngay trong lần vẽ đó — phần tạm tự báo (`StreamingDraft.onProgress`), không qua render lại cả luồng.
  const followDraft = React.useCallback(() => {
    if (stickToBottom.current) scrollToBottom('auto');
  }, [scrollToBottom]);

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
    composerRef.current?.focus();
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

  /* Spec 045: request của viewer đang chạy → Esc tạm dừng; đang dừng → chờ cây tới điểm an toàn; đã dừng → chữ gửi đi là
     chỉ dẫn mới (tiếp tục cùng run), có nút Tiếp tục. Agent đang hỏi thì chữ vẫn là câu trả lời. Spec 062 (D12): thẻ việc
     ghim thay nút Tạm dừng; Esc chỉ tạm dừng khi đúng một việc của viewer đang chạy. */
  const ownRunning = React.useMemo(() => requests.filter((request) => runningOwnRequest([request], runs, currentPersona.id)),
    [requests, runs, currentPersona.id]);
  const runningRequest = onPauseRequest && ownRunning.length === 1 ? ownRunning[0] : undefined;
  /* Issue #169: không việc nào của viewer đang chạy mà đúng một việc chờ thử lại sau lượt lỗi → nút Dừng/Esc hủy việc đó. */
  const ownRetrying = retryingOwnRequests(requests, currentPersona.id);
  const retryingRequest = onCancelQueued && ownRunning.length === 0 && ownRetrying.length === 1 ? ownRetrying[0]
    : undefined;
  const pauseRequest = pausedOwnRequest(requests, currentPersona.id);
  const pausing = pauseRequest?.pause_state === 'pausing';
  const pausedRequest = pauseRequest?.pause_state === 'paused' ? pauseRequest : undefined;
  const guidanceMode = !!pausedRequest && !inputWait && !!onResumeRequest;
  /* Spec 049: đúng một việc của viewer đang chạy trong hội thoại riêng → Enter gửi chữ làm chỉ dẫn cho run gốc, agent đọc ở
     bước kế tiếp (không ngắt bước đang chạy); Alt+Enter hoặc nút cạnh nút gửi xếp thành việc mới. Có file đính kèm, đang
     trả lời câu hỏi hoặc phòng nhóm (tin không @ là tin giữa người) thì như cũ. */
  const redirectRun = runningRequest?.run_id ? runs[runningRequest.run_id] : undefined;
  const redirectMode = !!onRedirectRun && !!redirectRun && !TERMINAL_RUN_STATUSES.includes(redirectRun.status)
    && !inputWait && !guidanceMode && !isRoom && attachments.length === 0;
  const redirectName = redirectMode ? refDisplay(redirectRun!.agent_ref).label : '';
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
    composerRef.current?.setText((value) => `#${task.number} ${value.replace(/^#\d+\s*/, '')}`);
    composerRef.current?.focus();
  };

  /* Spec 082: chip riêng của hội thoại — `#n` việc của viewer (bấm cuộn tới tin mở việc) và agent/skill mới trong đề xuất
     Template của trợ lý quản trị (đọc từ thẻ duyệt: còn chờ → chip viền đứt; đã duyệt → chip thường). */
  const directory = useDirectory();
  const templateAgents = React.useMemo(() => new Set(directory.agents.flatMap((agent) =>
    (agent.administers_template ? [agent.agent_id] : []))), [directory.agents]);
  const proposalRefs = React.useMemo(() => {
    const refs = new Map<string, ProposalRef>();
    for (const message of history) {
      if (message.kind !== 'approval' || isPlanMessage(message) || !templateAgents.has(message.author_ref)) continue;
      const proposalId = message.decision?.proposal_id ?? proposalOfMessage(message);
      if (!proposalId) continue;
      const key = `${proposalId}:${message.decision?.choice ?? 'pending'}`;
      refs.set(key, { proposalId, key });
    }
    return [...refs.values()];
  }, [history, templateAgents]);
  const proposals = useProposedEntities(proposalRefs, currentPersona.id);
  const proposedByRef = React.useMemo(() => {
    const byRef = new Map<string, ProposedEntity>();
    for (const proposal of proposals) {
      if (proposal.status !== 'pending') continue;
      for (const entity of proposal.entities) byRef.set(`proposed:${entity.section}:${entity.id}`, entity);
    }
    return byRef;
  }, [proposals]);
  const scopeTokenList: EntityToken[] = myTasks.map((task) => ({ token: `#${task.number}`, ref: `task:${task.number}` }));
  for (const proposal of proposals) {
    if (proposal.status !== 'pending' && proposal.status !== 'approved') continue;
    for (const entity of proposal.entities) {
      const ref = proposal.status === 'pending' ? `proposed:${entity.section}:${entity.id}`
        : `${entity.section === 'agents' ? 'agent' : 'skill'}:${entity.id}`;
      scopeTokenList.push({ token: entity.id, ref }, ...(entity.name ? [{ token: entity.name, ref }] : []));
    }
  }
  // So theo nội dung: `myTasks` đổi tham chiếu mỗi lần có cập nhật run, còn token thì hiếm khi đổi (tránh parse lại markdown).
  const scopeTokenKey = scopeTokenList.map((item) => `${item.ref}\u0000${item.token}`).join('\u0001');
  const scopeTokens = React.useMemo(() => scopeTokenList, [scopeTokenKey]);
  const chipHandlers = useRef({ myTasks, proposedByRef, jumpToMessage, openApproval, setRightPane });
  chipHandlers.current = { myTasks, proposedByRef, jumpToMessage, openApproval, setRightPane };
  const renderScopedChip = React.useCallback((ref: string, text: string): React.ReactNode | undefined => {
    const handlers = chipHandlers.current;
    if (ref.startsWith('task:')) {
      const number = Number(ref.slice('task:'.length));
      const opening = handlers.myTasks.find((task) => task.number === number)?.opening;
      return <TaskChip number={number} text={text}
        onClick={opening ? () => chipHandlers.current.jumpToMessage(opening.message_id) : undefined} />;
    }
    if (!ref.startsWith('proposed:')) return undefined;
    const entity = handlers.proposedByRef.get(ref);
    if (!entity) return text;
    return <ProposedChip entity={entity} text={text} onClick={() => (entity.section === 'agents'
      ? chipHandlers.current.setRightPane({ kind: 'proposed', ref })
      : chipHandlers.current.openApproval(entity.proposalId))} />;
  }, []);

  const rootRef = useRef<HTMLDivElement>(null);
  const pauseNow = useRef<() => void>(() => {});
  pauseNow.current = () => {
    if (runningRequest) onPauseRequest?.(runningRequest);
    else if (retryingRequest) onCancelQueued?.(retryingRequest);
  };
  // Esc tạm dừng (chỉ khi đúng một việc của viewer đang chạy, hoặc hủy việc chờ thử lại) khi focus ở vùng hội thoại (hoặc
  // không ở đâu) và không có dialog/menu nào đang mở: không lấy Esc của dialog, menu "+", menu "/" (menu "/" tự
  // preventDefault), panel file.
  const escPauses = !!(runningRequest || retryingRequest) && !composerOverlay;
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
  const routeHashRef = useRef<(value: string) => boolean>(() => false);
  routeHashRef.current = (value: string): boolean => {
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

  /** Khung soạn gửi chữ (đã trim) và ref được @; trả true khi đã gửi (khung soạn xóa chữ). */
  const sendText = React.useCallback((value: string, mentions: string[], queue = false): boolean => {
    if (!value || sending || replyPending || uploading || pausing) return false;
    if (routeHashRef.current(value)) { /* đã gửi vào việc #n */ }
    else if (inputWait) onReply(inputWait, value);
    else if (guidanceMode) onResumeRequest!(pausedRequest!, value);
    // Spec 049: "/skill …" mở việc mới với skill đó, không phải chỉ dẫn.
    else if (redirectMode && !queue && !mentions.length && !value.startsWith('/')) {
      onRedirectRun!(runningRequest!, redirectRun!, value);
    }
    else if (mentions.length) onSendMessage(value, mentions);
    else onSendMessage(value);
    // Tự gửi tin thì luôn kéo về đáy để thấy tin vừa gửi, kể cả khi đang đọc tin cũ.
    stickToBottom.current = true;
    scrollToBottom('smooth');
    return true;
  }, [sending, replyPending, uploading, pausing, inputWait, guidanceMode, onReply, onResumeRequest, pausedRequest,
    redirectMode, onRedirectRun, runningRequest, redirectRun, onSendMessage, scrollToBottom]);

  /** Nút giao việc trong artifact của agent (`data-cai-action`, Spec 068 §7.5): gửi câu giao việc như gõ ở ô soạn của hội
   * thoại này, tới agent đã dựng thẻ (tác giả câu trả lời mang thẻ); phòng nhóm kèm @tên agent — tin không nhắc agent chỉ là tin
   * giữa người, không tạo request (như "Dựng lại" ở workspace, `askAgain`). */
  const assignFromCard = React.useCallback((agentId: string, prompt: string) => {
    const text = isRoom ? `@${refDisplay(agentId).label} ${prompt}` : prompt;
    if (!sendText(text, [`agent:${agentId}`])) toast(t('intelligentWs.card.busy'), { severity: 'warning' });
  }, [isRoom, refDisplay, sendText, t]);

  const isEmpty = history.length === 0 && outbox.length === 0 && !polling && !error && !opening;
  // Lần đọc đầu của hội thoại có sẵn (deep link, thông báo): khung chờ dạng hàng tin thay cho vùng trắng.
  const firstLoad = !error && history.length === 0 && outbox.length === 0
    && (opening || (polling && !!conversation && requests.length === 0));

  // Khối hoạt động/bảng mở rộng (poll cập nhật run) làm nội dung cao lên: vẫn bám đáy nếu người dùng đang ở đáy.
  // Bỏ qua lúc sidebar đang trượt (lib/motion.ts): độ rộng khung đổi tức thì theo layout (kỹ thuật FLIP của
  // sidebarCollapse.ts) làm tin nhắn xuống dòng lại khác, bắn ResizeObserver giữa lúc sidebar còn đang trượt mượt →
  // cuộn 'auto' tức thì ngay lúc đó trông như giật. Trượt xong (`cai:layout-settled`) mới chỉnh lại một lần cho đúng.
  useEffect(() => {
    const element = scrollRef.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => {
      if (stickToBottom.current && !isLayoutTransitioning()) stickToBottomSoon();
    });
    observer.observe(element);
    for (const child of Array.from(element.children)) observer.observe(child);
    const onSettled = () => { if (stickToBottom.current) stickToBottomSoon(); };
    window.addEventListener('cai:layout-settled', onSettled);
    return () => { observer.disconnect(); window.removeEventListener('cai:layout-settled', onSettled); };
  }, [stickToBottomSoon, isEmpty]);
  const targetMascotColor = agentMascotColor(targetAgentId);
  /* Spec 140 §1 (D1, D2; ON-4, ON-8): hội thoại riêng còn trống thì agent tự giới thiệu (việc nó làm, từ Template) và gợi ý
     việc đầu tiên (`starters` của Template, rồi skill đang bind). Phòng luôn giữ gợi ý của lead agent để người dùng có thể tái
     sử dụng và tự điền @lead để câu hỏi tạo request thay vì chỉ thành tin giữa người. Bấm gợi ý chỉ điền ô nhập. */
  const targetAgent = directory.agents.find((agent) => agent.agent_id === targetAgentId);
  const suggestionAgentId = isRoom ? (room?.lead_agent_id ?? conversation?.target_agent_id ?? targetAgentId) : targetAgentId;
  const suggestionAgent = directory.agents.find((agent) => agent.agent_id === suggestionAgentId);
  const suggestions = isEmpty || isRoom ? agentSuggestions(suggestionAgent) : [];
  const applySuggestion = (text: string) => {
    composerRef.current?.setText(isRoom ? `@${refDisplay(suggestionAgentId).label} ${text}` : text);
    composerRef.current?.focus();
  };
  const investigateGate = inputWait?.wait_reason === 'input' && (inputWait.wait_id ?? '').endsWith(':investigate');
  /* Spec 062 §5 (D10): dòng "Đang trả lời #n …" ghi rõ việc nào khi có nhiều việc của viewer, hoặc khi trả lời trong phòng
     (đã bấm "Trả lời"); ✕ để gửi thành tin/yêu cầu mới. */
  const waitTask = inputWait ? myTasks.find((task) => task.root && (task.root.run_id === inputWait.run_id
    || descendantRuns(task.root, runs).some((item) => item.run.run_id === inputWait.run_id))) : undefined;
  const namedReply = !!inputWait && !!waitTask && (isRoom || runningTasksOfMine.length > 1);
  const debateJudgment = inputWait?.wait_reason === 'input' && (inputWait.wait_id ?? '').includes(':debate-judgment:');

  /* Dòng trạng thái trong khung soạn, chỉ khi cần (đang gửi trả lời, tranh luận, chờ quyền, nút trả lời nhanh); trả lời
     câu hỏi thường thì không có dòng "Trả lời <agent>" — nút Trả lời trên thẻ hỏi đưa con trỏ vào ô soạn. */
  // Trả lời một việc có thẻ ghim: thẻ đã nói đang trả lời việc nào (nút "Đang trả lời ✕"), không lặp dòng trong khung soạn.
  const composerHeader = inputWait && (replyPending || debateJudgment || inputWait.wait_reason === 'access' || investigateGate
            || (isRoom && !waitTask)) ? (
            <div role="status" data-testid="reply-to" className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 px-3 pt-2 text-xs">
              <MorphIcon icon={CornerUpLeft} size={13} className="flex-none text-[var(--decide)]" />
              {/* min-w-0 (không flex-none): ở màn hẹp câu trạng thái xuống dòng thay vì tràn khỏi khung soạn. */}
              <span className="min-w-0 font-semibold text-[var(--decide)]">
                {replyPending ? t('conversation.wait.replyPending')
                  : debateJudgment ? t('debate.waitBanner')
                  : inputWait.wait_reason === 'access' ? t('conversation.wait.access')
                  : namedReply ? t('taskCards.replyingTo', { number: waitTask!.number, name: refDisplay(inputWait.agent_ref).label })
                  : t('conversation.replyingTo', { name: refDisplay(inputWait.agent_ref).label })}
              </span>
              {inputWait.wait_reason === 'access' && !replyPending && onOpenAccessSettings && (
                <button type="button" className="btn primary !h-6 !px-2 text-xs" onClick={onOpenAccessSettings}>
                  {t('conversation.wait.openAccessSettings')}
                </button>
              )}
              {inputWait.wait_reason === 'access' && !replyPending && onRequestAccessTicket && !onOpenAccessSettings && (
                <button type="button" className="btn ghost !h-6 !px-2 text-xs"
                  onClick={() => onRequestAccessTicket({
                    type: 'access',
                    title: t('conversation.wait.accessTicketTitle', { name: refDisplay(inputWait.agent_ref).label }),
                    description: t('conversation.wait.accessTicketBody', {
                      question: waitQuestion ?? '', link: typeof window === 'undefined' ? '' : window.location.href }),
                  })}>
                  {t('conversation.wait.accessTicket')}
                </button>
              )}
              {waitQuestion && !replyPending && !debateJudgment && inputWait.wait_reason === 'input' && (
                <span data-testid="wait-question" title={previewText(humanize(waitQuestion), Infinity)}
                  className="min-w-0 flex-1 truncate text-[var(--muted-foreground)]">“{previewText(humanize(waitQuestion))}”</span>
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
                  composerRef.current?.focus();
                }}
                  aria-label={t('conversation.leaveReply')} title={t('conversation.leaveReply')}
                  className="ml-auto grid h-6 w-6 flex-none place-items-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
                  <MorphIcon icon={X} size={13} />
                </button>
              )}
            </div>
          ) : null;
  /* Thẻ việc ghim gộp việc cần bạn làm (14/10): trả lời câu agent hỏi, xem & duyệt phiếu, tiếp tục việc đã tạm dừng —
     nút ngay trên thẻ, câu hỏi/gợi ý ở dòng phụ. */
  const waitQuestionOf = (runId: string): string | null => {
    for (let index = history.length - 1; index >= 0; index -= 1) {
      const item = history[index];
      if (item.run_id === runId && item.kind === 'question') return item.text ?? null;
    }
    return null;
  };
  const treeOfTask = (task: OwnTask): RunView[] => (task.root
    ? [task.root, ...descendantRuns(task.root, runs).map((item) => item.run)] : []);
  /** Lần chờ viewer trả lời được của việc đang hỏi: thẻ có nút "Trả lời" cho nó. */
  const askingWaitOf = (task: OwnTask): RunView | undefined => {
    if (task.state !== 'asking') return undefined;
    const tree = treeOfTask(task);
    return waits.find((run) => tree.some((item) => item.run_id === run.run_id));
  };
  /* 15/10: nút "Trả lời" nằm ở thẻ việc ngay trên khung soạn, không lặp ở tin hỏi. Tin hỏi chỉ giữ nút khi không có thẻ
     nào trả lời được (phòng: agent hỏi một thành viên không phải người giao việc — người đó không có thẻ). */
  const cardWaitRuns = new Set(myTasks.flatMap((task) => askingWaitOf(task)?.run_id ?? []));
  const taskExtras = (task: OwnTask): TaskCardExtras | undefined => {
    const tree = treeOfTask(task);
    if (task.state === 'asking') {
      const wait = askingWaitOf(task);
      if (wait) {
        const question = waitQuestionOf(wait.run_id);
        const replying = !!inputWait && waitKey(inputWait) === waitKey(wait);
        // Spec 097: câu hỏi ở dòng phụ là chữ thường cắt gọn; tooltip là cả câu (không markdown).
        const asked = (max?: number) => question
          ? t('taskCards.asked', { name: refDisplay(wait.agent_ref).label, question: previewText(humanize(question), max) })
          : undefined;
        return {
          detail: asked(),
          detailTitle: asked(Infinity),
          action: replying
            ? { label: t('taskCards.action.replying'), pressed: true, onClick: () => {
              setDismissedWait(waitKey(wait));
              setArmedWait(null);
              composerRef.current?.focus();
            } }
            : { label: t('taskCards.action.reply'), onClick: () => armReply(wait) },
        };
      }
      // Agent con hỏi trong luồng việc: trả lời ở khung luồng của việc đó.
      const thread = threads.find((item) => item.request_id === task.request.request_id && item.with_state === 'answer'
        && item.with_ref === currentPersona.id);
      return thread ? { action: { label: t('taskCards.action.reply'), onClick: () => openTask(thread.thread_id) } } : undefined;
    }
    if (task.state === 'approval') {
      const waiting = tree.find((run) => run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id);
      return waiting ? { action: { label: t('taskCards.action.review'), onClick: () => openApproval(waiting.proposal_id!) } }
        : undefined;
    }
    if (task.state === 'pausing') return { detail: t('taskCards.pausingHint') };
    if (task.state === 'paused') {
      const since = task.request.paused_at;
      return {
        detail: since ? t('taskCards.pausedSinceHint', { time: formatPausedSince(since, i18n.language) })
          : t('taskCards.pausedHint'),
        action: onResumeRequest ? { label: t('taskCards.action.continue'), disabled: sending,
          onClick: () => onResumeRequest(task.request) } : undefined,
      };
    }
    return undefined;
  };
  // Việc đang dừng/đã dừng có thẻ ghim thì thẻ nói trạng thái và có nút Tiếp tục: không cần thanh tạm dừng riêng.
  const pauseOnCard = !!pauseRequest && myTasks.some((task) => task.request.request_id === pauseRequest.request_id);

  const placeholderHints = React.useMemo(() => [
    ...(mentionAgents.length > 0 ? [t('conversation.hintMention')] : []),
    t('conversation.hintSlash'),
  ], [mentionAgents.length, t]);

  /** Run có tin phiếu effect (không phải kế hoạch) trong history: kết quả effect hiện trên thẻ phiếu. */
  const approvalRuns = new Set(history.flatMap((message) => (message.kind === 'approval' && message.run_id
    && !isPlanMessage(message) ? [message.run_id] : [])));
  /** Phản hồi #3 (backend thôi gửi "Đã chuyển việc…" khi run đã có phiếu/mục tự duyệt): kết quả effect ngay trên thẻ —
   * việc giao cho người: "Đã gửi cho <tên> · chờ <tên> nhận" (đồng hồ tĩnh) / "<tên> đã nhận việc" / "<tên> đã xong";
   * effect khác theo trạng thái effect của chính phiếu (`effectStatus`): "✓ Đã thực hiện" khi effect xong, "✕ Không thực
   * hiện được" khi effect lỗi (dù run sau đó vẫn xong), "Chờ cấp quyền", "Chưa rõ kết quả"; effect chưa tới bước áp thì
   * "Đang thực hiện" khi run chưa xong (Spec 081). Phiếu không có effect (vd duyệt bước): "✓ Đã thực hiện" khi run xong.
   * Run lỗi/hủy hoặc chưa tải: không có kết quả. Mỗi kết quả là một dòng trạng thái (`StatusLine`); quyết định nối sau ở
   * `OutcomeStatus`. */
  const effectOutcome = (runId: string | null | undefined, effectStatus?: EffectStatus | null): OutcomeLine[] => {
    if (!runId) return [];
    const handoffTasks = userTasksByRun.get(runId) ?? [];
    if (handoffTasks.length) {
      return handoffTasks.map((task): OutcomeLine => {
        const name = refDisplay(task.assignee_ref).label;
        const text = task.status === 'open'
          ? `${t('chat.outcome.sentTo', { name })} · ${t('chat.outcome.waitingAccept', { name })}`
          : task.status === 'in_progress' ? t('chat.outcome.accepted', { name })
          : task.status === 'completed' ? t('chat.outcome.done', { name })
          : t('chat.handoffState', { name, state: taskStatusLabel(task.status) });
        const mark = task.status === 'open' ? <WaitClock />
          : task.status === 'completed' ? <span aria-hidden="true" className="text-[var(--green)]">✓</span>
          : <span aria-hidden="true" className="text-[var(--muted-foreground)]">●</span>;
        return { key: task.task_id, testId: 'handoff-status', status: task.status, tone: 'neutral', mark, text };
      });
    }
    if (effectStatus === 'failed') {
      return [{ key: 'failed', testId: 'effect-outcome', status: 'failed', tone: 'danger',
        mark: <span aria-hidden="true">✕</span>, text: t('chat.outcome.failed') }];
    }
    if (effectStatus === 'waiting_access') {
      return [{ key: 'waiting-access', testId: 'effect-outcome', status: 'waiting_access', tone: 'neutral',
        mark: <WaitClock />, text: t('chat.outcome.waitingAccess') }];
    }
    if (effectStatus === 'unconfirmed') {
      return [{ key: 'unconfirmed', testId: 'effect-outcome', status: 'unconfirmed', tone: 'muted',
        mark: <span aria-hidden="true">?</span>, text: t('chat.outcome.unconfirmed') }];
    }
    const status = runs[runId]?.status;
    if (effectStatus === 'succeeded' || (!effectStatus && status === 'succeeded')) {
      return [{ key: 'applied', testId: 'effect-outcome', status: 'done', tone: 'success',
        mark: <span aria-hidden="true">✓</span>, text: t('chat.outcome.applied') }];
    }
    return status && !TERMINAL_RUN_STATUSES.includes(status) ? [{ key: 'running', testId: 'effect-outcome',
      status: 'running', tone: 'neutral', mark: <span aria-hidden="true" className="text-[var(--muted-foreground)]">●</span>,
      text: t('chat.outcome.running') }] : [];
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
    if (message.withheld) {
      // Ẩn vì thiếu quyền nguồn: cho cách đi tiếp ngay tại tin (xin quyền bằng ticket), không để thành ngõ cụt.
      const action = message.withheld_reason === 'access' && onRequestAccessTicket ? (
        <button type="button" className="btn ghost !h-6 !px-2 text-xs"
          onClick={() => onRequestAccessTicket({
            type: 'access',
            title: t('conversation.withheld.ticketTitle', { name: refDisplay(message.author_ref).label }),
            description: t('conversation.withheld.ticketBody', {
              link: typeof window === 'undefined' ? '' : window.location.href }),
          })}>
          {t('conversation.wait.accessTicket')}
        </button>
      ) : undefined;
      return { body: <WithheldAnswer message={message} action={action} />, label };
    }
    if (isSystemRef(message.author_ref)) {
      // Spec 085: lượt platform mở khi người nhận gửi kết quả việc giao qua effect — dòng mờ, không phải tin của requester.
      const taskId = request?.result_task_id;
      return { label: t('conversation.systemNote'), body: (
        <p data-testid="system-note" className="msg-prose text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
          {message.text}
          {taskId && onOpenTaskId && (
            <>
              {' '}
              <button type="button" className="underline underline-offset-2 hover:text-[var(--foreground)]"
                onClick={() => onOpenTaskId(taskId)}>
                {t('conversation.openResultTask')}
              </button>
            </>
          )}
        </p>
      ) };
    }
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
        outcome={message.run_id && approvalRuns.has(message.run_id) ? []
          : effectOutcome(message.run_id, message.auto_approval?.effect_status)} />, label };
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
      // Spec 049: chỉ dẫn tới khi agent đã viết xong câu trả lời → platform mở việc mới bằng chính tin này.
      const lateTask = steeredAgent && message.run_id && message.request_id
        ? requests.find((item) => item.request_id === message.request_id && item.run_id !== message.run_id) : undefined;
      const replyLabel = isOwnMessage && steeredAgent && lateTask?.task_number != null
        ? t('steer.lateLabel', { name: refDisplay(steeredAgent).label, number: lateTask.task_number })
        : isOwnMessage && steeredAgent ? t('steer.label', { name: refDisplay(steeredAgent).label })
        : isOwnMessage && thread ? t('threads.replyTo', { name: refDisplay(thread.to_agent_ref).label }) : null;
      // Spec 055 §4 (Q10.3): tin của người khác nhắc agent đang làm việc cho viewer → nút "Áp dụng" (thành chỉ dẫn).
      const applyTo = !isOwnMessage && onSteerRun
        ? applyTarget(message, history, requests, runs, currentPersona.id, agentIds) : undefined;
      // Spec 062 §5: "#n …" gửi như tin thường (việc không phải của mình / không còn chạy) — dòng mờ cho người gửi.
      const note = isOwnMessage ? hashNote(message, mainRequests) : null;
      return { label, body: (
        <>
          {replyLabel && <div className={MESSAGE_LABEL}>{replyLabel}</div>}
          {message.choice_answers?.length ? (
            // Spec 086: trả lời trên thẻ trắc nghiệm → thẻ hỏi–đáp (câu hỏi + lựa chọn), không phải chữ server dựng.
            <ChoiceAnswerCard answers={message.choice_answers} />
          ) : (
            <div className={`msg-bubble ${isOwnMessage ? 'own' : 'other'}`}>
              <div data-testid="message-text" className="msg-prose whitespace-pre-wrap break-words text-[length:var(--chat-body)] leading-6 text-[var(--foreground)]">
                <MentionText text={messageText} addressedTo={message.addressed_to} />
              </div>
              <MessageAttachments attachments={message.attachments} devUser={currentPersona.id} />
            </div>
          )}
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
    /* Spec 086 §5: câu hỏi trắc nghiệm còn chờ — người được hỏi bấm phương án trên thẻ (thay nút "Trả lời", thẻ có dòng
       "Hoặc trả lời bằng chữ"); phòng: requester cũng bấm được (trả lời thay), giữ "Trả lời thay"/"Bỏ chờ" như cũ; thành
       viên khác chỉ xem. Đã trả lời thì chỉ còn câu dẫn (tin trả lời do server dựng nằm ngay dưới). */
    const choices = askKind === 'question' && askActive && message.choices?.length ? message.choices : null;
    const canChoose = !!choices && !!onChoiceReply && askRun?.wait_reason === 'input' && (askMine || answerForMember);
    const decision = askKind === 'approval' ? message.decision ?? null : null;
    const decidedByViewer = decision?.actor_ref === currentPersona.id;
    const decidedBy = decision ? (decidedByViewer ? t('approvalDialog.you') : refDisplay(decision.actor_ref).label) : '';
    const threadLink = thread ? (
      <button type="button" className="font-medium link" onClick={() => openTask(thread.thread_id)}>
        {t('threads.open')}
      </button>
    ) : null;
    /* Phản hồi Project Lead: trong phòng, agent hỏi/xin duyệt một người là "@<Người>" theo màu của người đó (thay nhãn
       "hỏi <Người>"). Người được hỏi lấy từ `addressed_to` (`user:<id>`, câu hỏi `ask_member`), không có thì người chờ của
       phiếu/câu hỏi (requester). Hội thoại riêng giữ nhãn "hỏi bạn". */
    const askedPerson = askKind === 'question'
      ? (message.addressed_to ?? []).find((ref) => ref.startsWith('user:'))?.slice('user:'.length) ?? askTarget
      : askTarget;
    /* Spec 081: phiếu đã quyết định thì dòng trên chỉ còn ngữ cảnh (link "Xem trao đổi" của agent con; không có thì ẩn cả
       dòng); quyết định xuống dòng cuối thẻ. Phiếu đang chờ giữ nguyên như trước. */
    const askLabel = decision ? null
      : isRoom && askedPerson ? (
        <>
          <Mention refId={`user:${askedPerson}`} />
          {askKind === 'approval' && <span> {t('conversation.ask.approvalMention')}</span>}
        </>
      ) : t(askKind === 'question' ? 'conversation.ask.asks' : 'conversation.ask.asksApproval', { name: askName });
    /* Spec 081: một dòng trạng thái cuối thẻ "kết quả · quyết định" — phiếu effect đã duyệt: "✓ Đã thực hiện · bạn đã
       duyệt", "Đang thực hiện · <tên> đã duyệt", "Đã gửi cho <người> · chờ <người> nhận · bạn đã duyệt" (phản hồi #3).
       Không có kết quả (từ chối, yêu cầu sửa, kế hoạch, run lỗi/hủy): quyết định đứng đầu dòng — "✕ Bạn đã từ chối". Nhãn
       theo quyết định của chính phiếu (`message.decision`, Spec 054 §6), không theo lần chờ hiện tại của run. */
    const decisionLine = decision ? (
      <OutcomeStatus outcome={decision.choice === 'approve' && !isPlanMessage(message)
        ? effectOutcome(message.run_id, decision.effect_status) : []}
        decision={{
          testId: 'decision-status', status: decision.choice,
          head: { ...DECISION_MARK[decision.choice], text: (
            <span data-testid="decided-by">
              {t(`conversation.ask.decided.lead.${decision.choice}`,
                { name: decidedByViewer ? t('conversation.ask.decided.leadYou') : decidedBy })}
            </span>
          ) },
          after: [<span key="decided" data-testid="decided-by">{t('conversation.ask.decided.approve', { name: decidedBy })}</span>],
        }} />
    ) : null;
    const fileName = `cai-${message.message_id}.md`;

    if (askKind) {
      return { label, tools: copyTools, body: (
        /* Bản Slack tối giản: câu hỏi/phiếu là tin thường (không viền, không nền); việc chờ người chỉ mang màu vàng ở dòng
           "Cần bạn trả lời". */
        <div data-testid="ask-card" data-active={askActive} className="msg-prose mt-0.5 flex flex-col gap-1">
          {(askLabel || threadLink) && (
            <span className="flex flex-wrap items-center gap-x-2 text-[length:var(--chat-small)] text-[var(--muted-foreground)]" data-testid="asked-by">
              {askLabel && <span>{askLabel}</span>}
              {threadLink}
            </span>
          )}
          {askActive && (
            <p className={`text-[length:var(--chat-small)] font-semibold ${askMine ? 'text-[var(--decide)]' : 'text-[var(--amber)]'}`}>
              {askMine
                ? t(askKind === 'question' ? 'conversation.ask.needAnswer' : 'conversation.ask.needApproval')
                : t(askKind === 'question' ? 'conversation.ask.waitingAnswer' : 'conversation.ask.waitingApproval', { name: askName })}
            </p>
          )}
          <div className="msg-bubble agent">
            <Markdown className={AGENT_TEXT} mentions={markdownMentions(message.addressed_to)}>{messageText}</Markdown>
          </div>
          {choices && (
            <ChoiceCard key={message.message_id} choices={choices} busy={sending || replyPending}
              onSubmit={canChoose ? (answers) => onChoiceReply!(askRun!, answers) : undefined}
              onReplyInText={canChoose && askMine ? () => armReply(askRun) : undefined} />
          )}
          {SHOW_ANSWER_DETAILS && (
            <MessageDetails report={message.report} sources={message.source_refs} devUser={currentPersona.id}
              hiddenIds={message.child_source_ids ?? []} humanize={humanize} resolveReport={resolveReport} />
          )}
          {decisionLine}
          {/* Phiếu duyệt: nút "Mở yêu cầu duyệt" chỉ ở dòng hoạt động bên dưới (ActivityBlock), không lặp ở tin hỏi. */}
          {/* Thẻ trắc nghiệm có sẵn "Hoặc trả lời bằng chữ" thay nút này. */}
          {askMine && askKind !== 'approval' && !cardWaitRuns.has(askRun!.run_id) && !canChoose && (
            <div className="flex gap-2">
              <button type="button" className="btn !h-8 !px-3 text-xs"
                onClick={() => armReply(askRun)}>
                {t('conversation.ask.answer')}
              </button>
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
    const missingCapability = message.report?.missing_capability?.trim();
    return { label, tools, body: (
      <div data-testid={bar !== null ? 'requester-answer' : undefined} data-requester={bar !== null ? requester : undefined}>
        {bar !== null && (
          <div className={`${MESSAGE_LABEL} min-w-0`} data-testid="reply-to-requester">
            <span className="flex-none">{t('chat.replyTo')} <Mention refId={`user:${requester}`} /></span>
            {question && (
              <button type="button" data-testid="reply-quote" onClick={() => jumpToMessage(question.message_id)}
                title={t('chat.jumpToQuestion')}
                className="min-w-0 truncate text-left text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:underline">
                · “{previewText(question.text)}”
              </button>
            )}
          </div>
        )}
        <div className="msg-bubble agent">
          <Markdown className={AGENT_TEXT} mentions={markdownMentions(message.addressed_to)}>{messageText}</Markdown>
        </div>
        <SharedAnswerNote message={message} />
        {/* Spec 063 §3 (C3): file agent (cả agent con) lưu trong yêu cầu → thẻ tải xuống dưới câu trả lời cuối. */}
        <MessageAttachments attachments={message.attachments} devUser={currentPersona.id} downloadCard
          onCardAction={(prompt) => assignFromCard(message.author_ref, prompt)} />
        {/* Spec 094: agent thiếu tool/nguồn (không phải người xem thiếu quyền) → đề xuất bổ sung cho admin bằng ticket
            `new_capability` điền sẵn. Người không gửi được ticket chỉ còn câu trả lời (đã nói thứ còn thiếu). */}
        {missingCapability && onRequestAccessTicket && (
          <div className="mt-1">
            <button type="button" className="btn ghost !h-6 !px-2 text-xs" data-testid="propose-capability"
              title={t('conversation.missingTool.hint', { missing: missingCapability })}
              onClick={() => onRequestAccessTicket({
                type: 'new_capability',
                title: t('conversation.missingTool.ticketTitle', { name: refDisplay(message.author_ref).label,
                  missing: missingCapability }).slice(0, TICKET_TITLE_MAX),
                description: t('conversation.missingTool.ticketBody', {
                  answer: messageText.slice(0, TICKET_ANSWER_MAX),
                  link: typeof window === 'undefined' ? '' : window.location.href }),
              })}>
              {t('conversation.missingTool.propose')}
            </button>
          </div>
        )}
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
      // Spec 085: tin của `system:<org>` cũng là dòng hệ thống.
      const systemLine = entry.message.kind === 'joined' || isSystemRef(entry.message.author_ref);
      streamItems.push({ key: entry.key, author: systemLine ? null : entry.message.author_ref,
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
    streamItems.push({ key: `draft-${draft.runId}`, author, time: null, value: { kind: 'draft', runId: draft.runId,
      streamId: draft.streamId, text: draft.text, done: draft.done } });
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
          {/* Phần tạm khi stream render markdown như tin nhắn thật để khi thay vào không nhảy layout; chữ nhả dần từng ký tự,
              con trỏ nằm sau chữ cuối. Stream mới của run (lượt thử lại) dựng lại từ đầu. */}
          <div className="msg-bubble agent min-w-0" data-testid="answer-draft">
            <StreamingDraft key={value.streamId} className={AGENT_TEXT} text={value.text} done={value.done}
              onProgress={followDraft} />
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
          {turn?.current && connectCards(turn.run, entry.message.author_ref)}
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
          {entry.current && connectCards(entry.run)}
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

  /* Thanh phòng (phản hồi #16/#18): nhóm ảnh thành viên, "Việc đang chạy · N", lọc theo người, bảng tiến độ — đứng đầu
     khung chat cạnh tên phòng. Hội thoại riêng không có thanh phòng. */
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
  // Spec 171 §1: agent của hội thoại đang dùng máy tính → một dòng "Xem" mở live view ở khung bên phải.
  for (const session of computers) {
    stripLines.push({ key: `computer-${session.session_id}`, node: (
      <ComputerStripLine session={session} onOpen={(id) => setRightPane({ kind: 'computer', id })} />
    ) });
  }
  const liveStrip = stripLines.length > 0 ? (
    <section aria-label={t('live.region')} data-testid="live-strip" className="live-strip chat-column">
      {(stripAll ? stripLines : stripLines.slice(0, LIVE_STRIP_MAX)).map((line) => <div key={line.key}>{line.node}</div>)}
      {stripLines.length > LIVE_STRIP_MAX && (
        <button type="button" aria-expanded={stripAll} onClick={() => setStripAll(!stripAll)} data-testid="live-strip-more"
          className="text-[length:var(--chat-small)] font-medium link">
          {stripAll ? t('live.less') : t('live.more', { count: stripLines.length - LIVE_STRIP_MAX })}
        </button>
      )}
    </section>
  ) : null;
  const roomBar = room ? (
    <RoomBar room={room} viewer={currentPersona.id} running={runningTasks}>
      {/* Spec 055 §3: "Lọc theo người" trong phòng. */}
      <RequesterFilter palette={palette} value={activeFilter} onChange={setRequesterFilter} />
    </RoomBar>
  ) : null;
  const roomPlaceholder = !isRoom ? null
    : room ? t('chat.roomPlaceholder', { name: room.name }) : t('chat.roomPlaceholderLoading');

  /* Luồng tin dựng thẳng trong render: màn này không còn render lại theo phím gõ (chữ ở ConversationComposer) hay theo
     cuộn (ConversationScrollChrome), nên không cần memo với danh sách phụ thuộc viết tay như trước. */
  const logNode = isEmpty ? null : (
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
          {/* Lỗi gửi tin đã hiện ngay dưới tin chưa gửi được (ở đây hoặc ở thread việc) thì không lặp lại ở cuối hội thoại. */}
          {error && !outbox.some((item) => item.error === error) && (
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
  );

  return (
    <MentionColorProvider hueOf={personHue}>
    <OpenAgentProfileProvider onOpen={openAgentProfile}>
    <EntityChipsScope tokens={scopeTokens} render={renderScopedChip}>
    <div ref={rootRef} data-chat-layout={chatLayout} data-chat-style={chatStyle}
      className={`relative flex h-[calc(100dvh-var(--chrome-top)-0.75rem)] w-full gap-3 ${chatLayout === 'wide' && !isEmpty ? 'chat-wide' : ''}`}>
    {/* Spec 062 (D19, D22): nguồn của vết theo thời gian — không vẽ gì. */}
    {rootRuns.map((run) => (
      <React.Fragment key={`sources-${run.run_id}`}>
        <RunActivitySource run={run} viewer={currentPersona.id} onItems={noteActivity} />
        {run.has_plan && <RunPlanSource run={run} runs={runs} viewer={currentPersona.id} onPlan={notePlan} />}
      </React.Fragment>
    ))}
    {/* Mặt chat một màu (--background) — vùng tin, dải "đang làm", thẻ việc ghim, khung soạn; --card ở chế độ tối khác màu,
        thành các dải riêng. */}
    <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--background)]">
      {/* Phòng: header trong khung chat gồm tên phòng và thanh phòng. Hội thoại riêng: không có header. */}
      {/* Phòng mà danh sách phòng chưa tải xong (`room` chưa có) vẫn là phòng: header phòng ở trạng thái đang tải, không
          rơi về header của hội thoại riêng. */}
      {isRoom && <RoomHeader room={room} bar={roomBar} />}

      <div className="relative flex min-h-0 flex-1 flex-col">
      <div ref={scrollRef} className={`flex-1 overflow-y-auto bg-[var(--background)] ${isEmpty ? 'px-5 pb-5 pt-6 md:px-8' : ''}`}>
        {/* Màn trống: mascot và một câu chào nằm sát trên khung soạn (không còn chữ "Chưa có cuộc trò chuyện" — user bỏ
            07/10, không còn thẻ gợi ý — user bỏ 14/10); khung soạn ở giữa màn hình (xem vùng đệm bên dưới). */}
        {isEmpty && (
          <div className="flex min-h-full flex-col items-center justify-end text-center">
            <CaiMascot color={targetMascotColor} anim="wave" scale={3} className="flex-none" />
            {/* Câu chào là tiêu đề của màn trống: chữ lớn, tên agent theo màu mascot (cùng màu @nhắc agent). */}
            <p data-testid="empty-greeting"
              className="mt-4 max-w-2xl text-balance text-2xl font-bold leading-tight tracking-tight text-[var(--foreground)] md:text-[28px]">
              <Trans i18nKey={`conversation.greeting.${greetingKey(targetAgentId)}`}
                values={{ agent: refDisplay(targetAgentId).label }}
                components={{ b: <span className="mention mention-agent whitespace-nowrap !font-bold" style={{
                  '--mention': MASCOT_COLORS[targetMascotColor].T, '--mention-dark': MASCOT_COLORS[targetMascotColor].A,
                } as React.CSSProperties} /> }} />
            </p>
            {!isRoom && targetAgent?.description ? (
              <p data-testid="empty-intro" className="mt-2 max-w-xl text-balance text-sm text-[var(--muted-foreground)]">
                {t('conversation.intro', { description: targetAgent.description })}
              </p>
            ) : null}
          </div>
        )}

        {firstLoad && (
          <div role="status" data-testid="conversation-loading" className="chat-column space-y-5 py-6">
            <span className="sr-only">{t('conversation.loading')}</span>
            {[0, 1, 2].map((index) => (
              <div key={index} aria-hidden="true" className="msg-row">
                <Skeleton className="h-9 w-9 rounded-[var(--radius-md)]" />
                <div className="space-y-2 pt-1">
                  <Skeleton className="h-3 w-28" />
                  <Skeleton className={`h-3.5 ${index % 2 ? 'w-2/5' : 'w-4/5'}`} />
                  {index !== 1 && <Skeleton className="h-3.5 w-3/5" />}
                </div>
              </div>
            ))}
          </div>
        )}
        {logNode}

      </div>
      <ConversationScrollChrome scrollRef={scrollRef} stickToBottom={stickToBottom} lastScrollTop={lastScrollTop}
        latestSequence={latestSequence} history={mainHistory} viewerId={currentPersona.id} isEmpty={isEmpty}
        onJumpToBottom={jumpToBottom} />
      </div>

      {(pausing || pausedRequest) && !pauseOnCard && (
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
      <PinnedTaskCards tasks={myTasks} runs={runs} viewer={currentPersona.id} onSelect={selectTask} extrasOf={taskExtras} />

      <ConversationComposer
        ref={composerRef}
        conversationId={conversation?.conversation_id ?? null}
        viewerId={currentPersona.id}
        isRoom={isRoom}
        targetAgentId={targetAgentId}
        loadSkills={loadSkills}
        mentionAgents={mentionAgents}
        mentionMembers={mentionMembers}
        leadAgentId={room?.lead_agent_id ?? conversation?.target_agent_id}
        attachments={attachments}
        onAttachFiles={onAttachFiles}
        onRemoveAttachment={onRemoveAttachment}
        onAttachExisting={onAttachExisting}
        header={composerHeader}
        hashTasks={runningTasksOfMine}
        ariaLabel={inputWait ? t('conversation.replyToQuestion')
          : guidanceMode ? t('conversation.pause.guidancePlaceholder')
          : redirectMode ? t('conversation.redirect.placeholder', { name: redirectName })
          : roomPlaceholder ?? t('conversation.placeholder')}
        placeholder={inputWait ? t('conversation.replyToQuestion')
          : guidanceMode ? t('conversation.pause.guidancePlaceholder')
          : redirectMode ? t('conversation.redirect.placeholder', { name: redirectName })
          // Phòng và chat riêng cùng một placeholder; tên phòng và gợi ý "@" vẫn có trong nhãn cho screen reader.
          : t('conversation.composerPlaceholder')}
        placeholderHints={inputWait || guidanceMode || redirectMode ? undefined : placeholderHints}
        allowSlash={!inputWait && !guidanceMode && !redirectMode}
        // Hội thoại mới mà danh bạ agent chưa về: chưa biết gửi cho ai, giữ nút gửi thay vì báo lỗi `no_target_agent`.
        sendBlocked={sending || replyPending || uploading || pausing || (!conversation && !targetAgentId)}
        sending={sending}
        sendLabel={sending ? t('conversation.sendingStatus') : inputWait ? t('conversation.replyToAgent')
          : guidanceMode ? t('conversation.pause.sendGuidance')
          : redirectMode ? t('conversation.redirect.send', { name: redirectName }) : t('conversation.send')}
        onSend={sendText}
        queueLabel={redirectMode ? t('conversation.redirect.queue') : undefined}
        onOverlayChange={setComposerOverlay}
        onStop={runningRequest || retryingRequest ? () => pauseNow.current() : undefined}
        stopping={pausing}
      />
      {/* Gợi ý nằm ngay dưới khung soạn; trong phòng chúng luôn hiện để có thể dùng lại. */}
      {suggestions.length > 0 && (
        <div role="group" aria-label={t('conversation.suggestionsLabel')}
          className="chat-column flex flex-wrap justify-center gap-2 bg-[var(--background)] px-5 pt-1">
          {suggestions.map((item) => (
            <button key={item.key} type="button" title={item.hint} onClick={() => applySuggestion(item.text)}
              className="max-w-full truncate rounded-full border border-[var(--border)] bg-[var(--background)] px-3 py-1 text-xs text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
              {item.label}
            </button>
          ))}
        </div>
      )}
      {/* Màn trống: vùng đệm dưới khung soạn cao bằng vùng lời chào nên khung soạn nằm giữa màn hình. */}
      {isEmpty && <div className="min-h-0 flex-1 bg-[var(--background)]" />}
    </div>
    <ConversationRightPane pane={rightPane} onChangePane={setRightPane}
      conversationId={conversation?.conversation_id ?? null} runs={runs}
      threads={threads} viewerId={currentPersona.id} palette={palette} steerFor={steerFor} onFollowUpTask={onFollowUpTask}
      sending={sending} followUpsOf={(threadId) => followUps.byThread.get(chainLatest(threadId))}
      pendingFollowUpsOf={(threadId) => outbox.filter((item) => item.followUpAssignmentId === chainLatest(threadId))}
      onReply={(run, text) => onReply(run, text)} onOpenNested={openNestedTask}
      onOpenFull={onOpenThread && conversation
        ? (threadId) => onOpenThread(conversation.conversation_id, threadId) : undefined}
      renderAgentProfile={(agentId) => (
        <RegistryAgentProfile key={agentId} embedded agentId={agentId} devUser={currentPersona.id} tasks={tasks}
          onClose={() => setRightPane(null)} onSelectAgent={openAgentProfile}
          onSelectTask={(task) => onOpenTask?.(task)} onStartConversation={onStartAgentConversation}
          onConfigureAgent={onConfigureAgent} onOpenConversation={onOpenConversationById} />
      )}
      renderComputer={(sessionId) => (
        <ComputerPanel key={sessionId} sessionId={sessionId} devUser={currentPersona.id} onClose={() => setRightPane(null)}
          pendingOpener={(agentId) => {
            // Yêu cầu duyệt đang chờ của agent dùng máy (bước hệ trọng, đăng nhập riêng): mở như nút "Xem & duyệt".
            const waiting = Object.values(runs).find((run) => run.agent_ref === agentId && run.status === 'waiting_human'
              && run.wait_reason === 'approval' && run.proposal_id);
            return waiting ? () => openApproval(waiting.proposal_id!) : undefined;
          }} />
      )}
      renderProposed={(ref) => {
        const entity = proposedByRef.get(ref);
        return entity ? <ProposedEntityPanel key={ref} entity={entity} onClose={() => setRightPane(null)}
          onOpenApproval={openApproval} /> : null;
      }} />
    </div>
    </EntityChipsScope>
    </OpenAgentProfileProvider>
    </MentionColorProvider>
  );
};
