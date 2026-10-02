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
  RunView,
  TaskView,
} from '../../api/client';
import type { AgentOption } from '../../api/useDirectory';
import { UPLOAD_ACCEPT, type ComposerAttachment } from '../../api/useConversation';
import {
  ComposerAttachmentChips, ConversationFilesPanel, MessageAttachments, useFileDrop,
} from './FileAttachments';
import { useRefDisplay } from './identityDisplay';
import { useAnswerDrafts } from '../../api/useAnswerDrafts';
import { MessageSources } from './MessageSources';
import { RunSidePanel } from './RunStepsPanel';
import { ActivityBlock, descendantRuns } from './ActivityBlock';
import { DebatePanel } from './DebatePanel';
import { PlanCard } from './PlanCard';
import { SandboxPanel } from './SandboxPanel';
import { RunTimeline } from './RunTimeline';
import { useSkillSlashMenu, type LoadSkills } from './SkillSlashMenu';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { TERMINAL_RUN_STATUSES } from './apiLabels';
import { MorphIcon } from '../common/MorphIcon';
import { ChatComposer } from '../common/ChatComposer';
import { Markdown } from '../common/Markdown';
import { CaiMascot } from '../common/CaiMascot';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';
import { AgentPicker } from './AgentPicker';
import {
  AlertCircle,
  ArrowDown,
  BarChart3,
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
  onSendMessage: (text: string) => void;
  onOpenApproval: (proposalId: string) => void;
  /** `judgment`: phân xử có cấu trúc cho wait phân xử tranh luận (Spec 019). */
  onReply: (run: RunView, text: string, judgment?: DebateJudgmentCommand) => void;
  /** Spec 030 B1: hủy request đang chờ người (chỉ hiện cho requester); không truyền thì ẩn nút. */
  onCancelWaiting?: (request: RequestView) => void;
  /** Spec 045: tạm dừng request đang chạy của viewer (nút Tạm dừng thay nút gửi, phím Esc); không truyền thì giữ nút gửi. */
  onPauseRequest?: (request: RequestView) => void;
  /** Spec 045: tiếp tục request đã tạm dừng, kèm chỉ dẫn mới (`text`) hoặc không. */
  onResumeRequest?: (request: RequestView, text?: string) => void;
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
  /** Spec 042: quyết định trên thẻ kế hoạch đã được ghi nhận → theo dõi tiếp run (như sau khi duyệt ở ApprovalPanel). */
  onDecisionAccepted?: (runId: string, revision: number) => void;
}

/** Lỗi/backoff của request: câu hiển thị theo failure_code, next_attempt_at. */
function RequestNotices({ requests }: { requests: RequestView[] }) {
  const { t } = useTranslation();
  const notices = requests.flatMap((request): { id: string; text: string; tone: 'red' | 'amber' }[] => {
    if (request.status === 'failed') {
      const code = request.failure_code ?? 'unknown';
      const text = code === 'attempts_exhausted' || code === 'approval_expired'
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
    if (request.status !== 'active' || request.requester_id !== viewerId) continue;
    const waiting = requestTree(request, runs).find(
      (run) => run.status === 'waiting_human' && ['input', 'access'].includes(run.wait_reason ?? ''));
    if (waiting) return waiting;
  }
  return undefined;
}

/** Spec 045: request active của chính viewer đang chạy (chưa có run, hoặc cây còn run chạy) và chưa có yêu cầu tạm dừng. */
export function runningOwnRequest(requests: RequestView[], runs: Record<string, RunView>, viewerId: string): RequestView | undefined {
  return requests.find((request) => {
    if (request.status !== 'active' || request.requester_id !== viewerId || request.pause_state) return false;
    const tree = requestTree(request, runs);
    return tree.length === 0 || tree.some((run) => run.status === 'running' || run.status === 'queued');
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
const AGENT_TEXT = 'w-full min-w-0 break-words text-[15px] leading-7 text-[var(--foreground)]';
/** Nhãn phụ phía trên tin nhắn (ai hỏi, trả lời ai): chữ thường, nhỏ, màu mờ. */
const MESSAGE_LABEL = 'flex items-center gap-1 px-1 text-xs text-[var(--muted-foreground)]';

/** Cách đáy vùng tin nhắn dưới ngưỡng này (px) thì coi như đang ở đáy: tin mới tới sẽ tự cuộn theo. */
const STICK_TO_BOTTOM_PX = 80;

/** Bảng tiến độ đặt cạnh khung chat từ độ rộng này; hẹp hơn thì thành lớp phủ trong vùng tin nhắn. */
const SIDE_PANEL_WIDE_QUERY = '(min-width: 1280px)';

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
}) => {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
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
  const composerInputRef = useRef<HTMLInputElement>(null);
  // Người dùng đang ở đáy (hoặc vừa gửi tin) thì tin mới kéo theo; đã cuộn lên đọc tin cũ thì giữ nguyên chỗ.
  const stickToBottom = useRef(true);
  const lastScrollTop = useRef(0);
  const [atBottom, setAtBottom] = useState(true);
  const answerDrafts = useAnswerDrafts(conversation?.conversation_id ?? null, history, runs, currentPersona.id);

  const messageByRunId = React.useMemo(() => {
    const map = new Map<string, Message>();
    // Spec 037: câu hỏi/duyệt của run con và câu người trả lời (có `thread_id`) không phải đầu ra của run.
    for (const message of history) {
      if (message.run_id && !message.thread_id) map.set(message.run_id, message);
    }
    return map;
  }, [history]);

  const topLevelRunIds = React.useMemo(
    () => new Set(requests.map((request) => request.run_id).filter((id): id is string => !!id)),
    [requests]
  );

  /* Spec 037: kết quả cuối của run con nằm trong trao đổi giữa agent (API không trả ở hội thoại chính); câu agent con
     hỏi người / xin duyệt và câu người trả lời vẫn ở đây, gắn `thread_id` của trao đổi. */
  const visibleHistory = history;
  const threadById = React.useMemo(() => new Map(threads.map((thread) => [thread.thread_id, thread])), [threads]);

  /* ActivityBlock đặt ngay sau tin nhắn giao việc của người dùng (cùng request_id); request chưa có
     tin nhắn người dùng trong history (vừa gửi) thì vẽ ở cuối luồng. */
  const userRequestIds = React.useMemo(
    () => new Set(visibleHistory.filter((m) => m.author_ref === currentPersona.id && m.request_id).map((m) => m.request_id!)),
    [visibleHistory, currentPersona.id]
  );
  const rootRunOf = (requestId: string | null | undefined) => {
    const request = requestId ? requests.find((item) => item.request_id === requestId) : undefined;
    return request?.run_id ? runs[request.run_id] : undefined;
  };
  /* Khối hoạt động (Spec 025): trong lúc chạy nằm dưới tin giao việc (chỗ câu trả lời sẽ tới); run xong và đã có câu
     trả lời thì thu lại ngay dưới tin nhắn cuối của run gốc. */
  const timelineUnderAnswer = (run: RunView) =>
    TERMINAL_RUN_STATUSES.includes(run.status) && messageByRunId.has(run.run_id);
  // Mở/thu khối hoạt động theo run gốc; giữ ở đây để không mất khi khối chuyển xuống dưới câu trả lời.
  const [expandedActivity, setExpandedActivity] = useState<ReadonlySet<string>>(() => new Set());
  const toggleActivity = (runId: string) => setExpandedActivity((current) => {
    const next = new Set(current);
    if (!next.delete(runId)) next.add(runId);
    return next;
  });
  /* Một khối duy nhất cho mỗi request: dòng tóm tắt thu gọn; mở ra mới thấy bước chạy, tranh luận, sandbox. Mục cần
     người dùng hành động (phân xử tranh luận đang chờ, hủy request đang chờ) luôn hiện. */
  const renderActivity = (run: RunView) => {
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
    const debates = tree.filter((item) => item.has_debate);
    const pendingDebates = debates.filter(judging);
    const actions = pendingDebates.length > 0 || cancellable ? (
      <>
        {pendingDebates.map(debate)}
        {cancellable && (
          <CancelWaitingControl disabled={sending || replyPending} onConfirm={() => onCancelWaiting!(request!)} />
        )}
      </>
    ) : undefined;
    // Kế hoạch (Spec 042): thẻ kế hoạch của run gốc và run con có kế hoạch, luôn hiện (có thể đang chờ người duyệt).
    const plans = tree.filter((item) => item.has_plan).map((item) => (
      <PlanCard key={`plan-${item.run_id}`} run={item} runs={runs} devUser={currentPersona.id}
        onDecided={onDecisionAccepted} />
    ));
    return (
      <React.Fragment key={`activity-${run.run_id}`}>
      {plans}
      <ActivityBlock
        rootRun={run}
        runs={runs}
        devUser={currentPersona.id}
        onOpenApproval={onOpenApproval}
        tasks={tasks}
        onOpenTask={onOpenTask}
        threads={threads}
        onOpenThread={onOpenThread}
        expanded={expandedActivity.has(run.run_id)}
        onToggle={() => toggleActivity(run.run_id)}
        actions={actions}
        details={
          <>
            {/* Spec 040: chỉ bước của agent gốc; bước của agent con nằm trong trao đổi của nó. */}
            <RunTimeline rootRun={run} runs={runs} devUser={currentPersona.id} ownStepsOnly
              threads={threads} onOpenThread={onOpenThread} />
            {debates.filter((item) => !judging(item)).map(debate)}
            {/* Sandbox chạy code (Spec 024): code + output, thu gọn mặc định. Spec 040: chỉ lần chạy của agent gốc; lần
                chạy của agent con nằm trong trao đổi của nó. */}
            {run.has_sandbox && <SandboxPanel key={`sandbox-${run.run_id}`} run={run} devUser={currentPersona.id} />}
          </>
        }
      />
      </React.Fragment>
    );
  };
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
  const inputWait = replyableWait(requests, runs, currentPersona.id);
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
  const escPauses = !!runningRequest && !composerMenuOpen && !filesPanelOpen && !slash.open;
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
    else onSendMessage(value);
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
        onOpenThread={onOpenThread} />
    </aside>
  ) : null;

  return (
    <div ref={rootRef} className={`relative mx-auto flex h-[calc(100dvh-var(--topbar-height)-1.5rem)] gap-3 ${showSidePanel && wideLayout ? 'max-w-[88rem]' : 'max-w-6xl'}`}>
    <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--card)]">
      {/* Header mỏng đầu vùng chat (có ngay khi có tin, để không nhảy layout khi run đầu tiên bắt đầu): nút bảng tiến độ
          nằm trong luồng bố cục, không đè lên tin nhắn. */}
      {!isEmpty && (
        <div className="flex h-10 flex-none items-center justify-end border-b border-[var(--border)] bg-[var(--background)] px-3">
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
            {visibleHistory.map(message => {
              const isOwnMessage = message.author_ref === currentPersona.id;
              const messageText = message.text ?? t('conversation.attachment');
              const tiedRun = message.run_id ? runs[message.run_id] : undefined;
              const activityRun = isOwnMessage ? rootRunOf(message.request_id) : undefined;
              const ownRequest = isOwnMessage && message.request_id
                ? requests.find((item) => item.request_id === message.request_id)
                : undefined;
              const queued = ownRequest?.status === 'queued' ? ownRequest : undefined;
              // Spec 037: câu hỏi/phiếu duyệt của agent con ghi rõ agent nào hỏi; câu người trả lời ghi trả lời ai.
              const thread = message.thread_id ? threadById.get(message.thread_id) : undefined;
              const askedLabel = !isOwnMessage && message.thread_id && (message.kind === 'question' || message.kind === 'approval')
                ? t(message.kind === 'question' ? 'threads.askedBy' : 'threads.approvalBy', { name: refDisplay(message.author_ref).label })
                : null;
              const replyLabel = isOwnMessage && thread ? t('threads.replyTo', { name: refDisplay(thread.to_agent_ref).label }) : null;
              // Spec 042: phiếu duyệt kế hoạch hiện đầy đủ ở thẻ kế hoạch; bong bóng chỉ giữ dòng đầu (tiêu đề kế hoạch).
              const planApproval = !isOwnMessage && message.kind === 'approval' && !!tiedRun?.has_plan;
              const threadLink = thread && onOpenThread ? (
                <button type="button" className="px-1 text-[11px] text-[var(--blue)] hover:underline"
                  onClick={() => onOpenThread(thread.conversation_id, thread.thread_id)}>
                  {t('threads.open')} →
                </button>
              ) : null;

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
                      <div className={SENT_BUBBLE}>{messageText}</div>
                      <MessageAttachments attachments={message.attachments} devUser={currentPersona.id} align="end" />
                    </div>
                  ) : (
                    <div className="flex w-full min-w-0 flex-col items-start gap-1">
                      {askedLabel && (
                        <div className={MESSAGE_LABEL} data-testid="asked-by">
                          <span>{askedLabel}</span>{threadLink}
                        </div>
                      )}
                      <Markdown className={AGENT_TEXT}>{planApproval ? messageText.split('\n')[0] : messageText}</Markdown>
                      <MessageAttachments attachments={message.attachments} devUser={currentPersona.id} />
                      {/* Spec 040: một chip "N nguồn"; nguồn agent con thu thập (agent gốc không tự dẫn) xem trong trao đổi. */}
                      <MessageSources sources={message.source_refs} devUser={currentPersona.id}
                        hiddenIds={message.child_source_ids ?? []} />
                    </div>
                  )}
                </article>
                {queued?.queue && (queued.queue.ahead_active || queued.queue.position > 1) && (
                  <QueueStatusLine queue={queued.queue} onOpenApproval={onOpenApproval} />
                )}
                {activityRun && !timelineUnderAnswer(activityRun) && renderActivity(activityRun)}
                {/* Lỗi/backoff của request đặt ngay dưới tin giao việc (và khối hoạt động) của chính request đó. */}
                {ownRequest && <RequestNotices requests={[ownRequest]} />}
                {!isOwnMessage && tiedRun && topLevelRunIds.has(tiedRun.run_id) && timelineUnderAnswer(tiedRun)
                  && messageByRunId.get(tiedRun.run_id)?.message_id === message.message_id && renderActivity(tiedRun)}
                </React.Fragment>
              );
            })}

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

            {requests
              .filter((request) => !userRequestIds.has(request.request_id))
              .map((request) => rootRunOf(request.request_id))
              .filter((run): run is RunView => !!run && !timelineUnderAnswer(run))
              .map((run) => renderActivity(run))}

            {answerDrafts.map((draft) => {
              const author = runs[draft.runId]?.agent_ref ?? conversation?.target_agent_id ?? '';
              return (
                <article
                  key={`draft-${draft.runId}`}
                  className="flex justify-start"
                  aria-label={t('conversation.streamingFrom', { name: refDisplay(author).label })}
                  aria-busy="true"
                >
                  {/* Phần tạm khi stream render markdown như tin nhắn thật để khi thay vào không nhảy layout; con trỏ nối cuối chữ. */}
                  <div className="w-full min-w-0" data-testid="answer-draft">
                    <Markdown className={AGENT_TEXT} trailing={
                      <span aria-hidden="true" data-testid="answer-cursor" className="ml-0.5 inline-block h-4 w-[2px] translate-y-0.5 animate-pulse bg-[var(--foreground)]" />
                    }>{draft.text}</Markdown>
                  </div>
                </article>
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

            <RequestNotices requests={requests.filter((request) => !userRequestIds.has(request.request_id))} />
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

      {inputWait && (
        <div className="px-5 pb-2">
          <div
            role="status"
            className="mx-auto flex max-w-3xl items-start gap-2 rounded-2xl border border-[var(--amber)]/30 bg-[var(--amber-soft)] px-4 py-2.5 text-sm leading-6 text-[var(--foreground)]"
          >
            <MorphIcon icon={AlertCircle} size={16} className="mt-0.5 flex-none text-[var(--amber)]" />
            <span>
              {replyPending
                ? t('conversation.wait.replyPending')
                : inputWait.wait_reason === 'access'
                  ? t('conversation.wait.access')
                  : debateJudgment
                    ? t('debate.waitBanner')
                    : t('conversation.wait.input')}
            </span>
          </div>
          {investigateGate && !replyPending && (
            <div className="mx-auto mt-2 flex max-w-3xl gap-2" role="group" aria-label={t('conversation.quickReplies')}>
              <button type="button" className="btn primary !h-7 text-xs" disabled={sending}
                onClick={() => onReply(inputWait!, t('conversation.investigateYes'))}>
                {t('conversation.investigateYes')}
              </button>
              <button type="button" className="btn ghost !h-7 text-xs" disabled={sending}
                onClick={() => onReply(inputWait!, t('conversation.investigateNo'))}>
                {t('conversation.investigateNo')}
              </button>
            </div>
          )}
        </div>
      )}

      {(pausing || pausedRequest) && (
        <div className="px-5 pb-2">
          <div
            role="status"
            className="mx-auto flex max-w-3xl flex-wrap items-center gap-2 rounded-2xl border border-[var(--border)] bg-[var(--secondary)] px-4 py-2 text-sm leading-6 text-[var(--foreground)]"
          >
            <MorphIcon icon={Pause} size={16} className="flex-none text-[var(--muted-foreground)]" />
            <span className="min-w-0 flex-1">{pausing ? t('conversation.pause.pausing') : t('conversation.pause.paused')}</span>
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
          inputRef={composerInputRef}
          onKeyDown={slash.onKeyDown}
          inputProps={slash.inputProps}
          popover={slash.menu}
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
    </div>
  );
};
