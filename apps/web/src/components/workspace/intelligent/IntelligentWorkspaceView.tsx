import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import GridLayout, { useContainerWidth, type EventCallback, type Layout, type LayoutItem } from 'react-grid-layout';
import 'react-grid-layout/css/styles.css';
import {
  ArrowUp, Building2, Ellipsis, GripVertical, LayoutGrid, LibraryBig, MessageSquare, Plus, RotateCcw, Sparkles, Trash2, X,
} from 'lucide';
import { asApiError, type ArtifactView, type WorkspaceLayoutItem } from '../../../api/client';
import { hasNoAgentAccess, useDirectory } from '../../../api/useDirectory';
import { ChatComposer } from '../../common/ChatComposer';
import { Dropdown } from '../../common/Dropdown';
import { Modal } from '../../common/Modal';
import { InlineAlert } from '../../common/InlineAlert';
import { NoAccessNotice } from '../../common/NoAccessNotice';
import { toast } from '../../common/Toaster';
import { MorphIcon } from '../../common/MorphIcon';
import { GettingStartedCard, useGettingStartedData } from '../GettingStarted';
import { ScrollEdges } from '../../common/ScrollEdges';
import { useMediaQuery } from '../ConversationParts';
import { useRefDisplay, useHumanizeRefs } from '../identityDisplay';
import type { WorkspaceViewProps } from '../WorkspaceView';
import { AgentsWidget } from './AgentsWidget';
import { ActionWidget, OverviewWidget, RecentWidget } from './PlatformWidgets';
import { HtmlCard, type CardData } from './HtmlCard';
import { CardMenu, CardStamp, type CardMenuItem } from './WidgetFrameParts';
import { useWidgetLibrarySlot } from './librarySlot';
import { useWorkspace, useArtifactHtml, workspaceErrorMessage } from './useWorkspace';
import { useArtifactData, type DataCard, type ArtifactDataState } from './useArtifactData';
import {
  abortArtifactRun, askAgain, checkArtifactRun, isRunActive, pendingRuns, rebuildPrompt, startArtifactRun, usePendingRuns, type PendingRun,
} from './artifactRuns';
import { useAgentHierarchy } from '../../../api/useAgentHierarchy';
import {
  GRID_COLUMNS, GRID_GAP, MAX_ITEM_ROWS, MIN_ITEM_COLUMNS, MIN_ITEM_ROWS, ROW_HEIGHT, SIZE_GRID, sizeForWidth,
  type WidgetOrigin, type WidgetSize,
} from './widgetSpec';
import {
  applyCells, DEFAULT_PLATFORM_SIZES, defaultLayout, layoutBottom, matchTemplateCard, placeAt, placeAtTop, PLATFORM_REFS,
  removeItem, resizeItem, tidyLayout, type PlatformRef,
} from './workspaceLayout';
import { dateOptions } from '../../../lib/locale';

/**
 * Workspace kiểu Intelligent UI (bản dựng thử; lưu ở server theo Spec 068).
 *
 * Workspace là một "pool" widget người dùng tự sắp trên lưới 12 cột (react-grid-layout, kiểu dashboard Grafana — Spec 068
 * §5): mỗi widget một ô `{x, y, w, h}`; kéo ở tay nắm để đổi chỗ, kéo góc dưới phải để đổi cỡ cả ngang lẫn dọc (bám theo
 * ô, có ô giữ chỗ cho thấy chỗ sẽ thả); widget tự dồn lên chỗ trống phía trên. Nội dung dài hơn ô thì cuộn trong ô. Kéo
 * widget từ thư viện (panel phải) vào lưới để thêm đúng chỗ, kéo widget ra thư viện (hoặc bấm ×) để ẩn; nút cỡ nhỏ/vừa/lớn
 * là cỡ nhanh (và đường bàn phím). Thư viện có ba nguồn: widget platform làm sẵn (component của core, dữ liệu sống của
 * API), thẻ của tổ chức (khai trong Template) và thẻ người dùng nhờ agent dựng bằng prompt — HTML tĩnh agent dựng bằng tool
 * `artifact_render`, render trong iframe sandbox (`HtmlCard`).
 *
 * Bố cục, thẻ và trạng thái thẻ (việc đã tick, bộ lọc…) lưu ở server theo người (`useWorkspace`): đổi máy hay trình duyệt
 * vẫn như cũ; hai tab cùng sửa thì tab lưu sau tự gộp. Bố cục chỉ lưu khi thả (kéo/đổi cỡ xong), không lưu mỗi lần di
 * chuột. Việc agent đang dựng chỉ giữ trong bộ nhớ của trang (`artifactRuns`).
 *
 * Màn hẹp (dưới breakpoint `md`): một cột, widget xếp theo hàng rồi cột, không kéo/đổi cỡ. Widget bị ẩn thu nhỏ rồi mới
 * rời lưới; kéo gần mép trên/dưới thì vùng cuộn tự cuộn.
 *
 * Mặt thẻ gọn (Spec 068 §8.3): chỉ tiêu đề và nội dung. Thẻ có nguồn số liệu có mốc + nút Làm mới ở góc phải header; mọi
 * thao tác phụ (Dựng lại giữ bố cục, Mở hội thoại nguồn, cỡ nhanh, Ẩn khỏi workspace, "Version n · agent") ở menu ⋯ của thẻ —
 * cùng khung với thẻ dưới câu trả lời trong hội thoại (`WidgetFrameParts`).
 */

/** Cỡ nhanh trong menu ⋯ của thẻ: nhỏ, vừa, lớn (ô lưới theo `SIZE_GRID`). */
const SIZES: WidgetSize[] = ['s', 'm', 'l'];

const LEAVE_MS = 420;
/** Vùng sát mép (px) bắt đầu tự cuộn khi kéo, và tốc độ tối đa (px mỗi khung hình). */
const SCROLL_ZONE = 120;
const SCROLL_MAX = 22;
/** Ô soạn giao việc dính đáy vùng cuộn; vùng tự cuộn dưới tính từ mép trên của nó. */
const COMPOSER_GUARD = 120;
const POLL_MS = 4000;
/**
 * Màn hẹp = dưới breakpoint `md` của Tailwind (768px, theo màn như lưới CSS cũ). Không đo theo bề ngang khung: laptop
 * 1366px mở cả sidebar lẫn thư viện thì khung chỉ còn ~730px, đo theo khung sẽ tắt kéo thả đúng lúc đang mở thư viện.
 */
const NARROW_QUERY = '(max-width: 767px)';
/** id react-grid-layout đặt cho ô giữ chỗ khi kéo từ thư viện vào lưới. */
const DROPPING_ID = '__dropping-elem__';
const PLATFORM_SIZE = new Map<string, WidgetSize>(DEFAULT_PLATFORM_SIZES);

function reducedMotion() {
  return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
}

const DRAG_TYPE = 'application/x-cai-widget';

/** Widget đang kéo: từ lưới (`pool`, kéo bằng chuột/chạm của react-grid-layout) hoặc từ thư viện (kéo thả HTML5). */
interface DragInfo { id: string; from: 'pool' | 'library' }

/** Toạ độ con trỏ của sự kiện chuột/chạm mà lưới truyền cho callback kéo. */
function pointerOf(event: Event | undefined): { x: number; y: number } | null {
  if (!event) return null;
  if ('changedTouches' in event) {
    const touch = (event as TouchEvent).changedTouches[0];
    return touch ? { x: touch.clientX, y: touch.clientY } : null;
  }
  return 'clientX' in event ? { x: (event as MouseEvent).clientX, y: (event as MouseEvent).clientY } : null;
}

/** Bố cục lưới (react-grid-layout) → mục bố cục lưu ở server; bỏ ô giữ chỗ của widget đang thả. */
function fromGrid(layout: Layout): WorkspaceLayoutItem[] {
  return layout.filter((item) => item.i !== DROPPING_ID).map(({ i, x, y, w, h }) => ({ ref: i, x, y, w, h }));
}

/** Cỡ nhanh đang khớp đúng ô của widget (không khớp: null — đã kéo đổi cỡ tự do). */
function presetOf(item: WorkspaceLayoutItem): WidgetSize | null {
  return SIZES.find((size) => SIZE_GRID[size].w === item.w && SIZE_GRID[size].h === item.h) ?? null;
}

interface IntelligentWorkspaceProps extends WorkspaceViewProps {
  /** Thư viện widget đang mở ở Inspector. */
  libraryOpen: boolean;
  onToggleLibrary: () => void;
  /** Spec 140 §1: mở hội thoại trống với agent (thẻ "Bắt đầu"); không truyền thì không có thẻ. */
  onStartWithAgent?: (agentId: string) => void;
  /** Spec 140 §6: mở phiếu duyệt đang chờ của một hội thoại ("Cần bạn xử lý"). */
  onOpenProposal?: (proposalId: string) => void;
}

export const IntelligentWorkspaceView: React.FC<IntelligentWorkspaceProps> = (props) => {
  const {
    devUser, userName, tasks, notifications, onOpenNotificationTarget, conversations,
    onOpenConversation, onSelectTask, targetAgentId, onChangeTargetAgent, onAssignWork, sending,
    selectedAgentId, onSelectAgent, libraryOpen, onToggleLibrary, onStartWithAgent, onOpenProposal,
  } = props;
  const { t, i18n } = useTranslation();
  const refDisplay = useRefDisplay();
  const humanize = useHumanizeRefs();
  const directory = useDirectory();
  const { agents } = directory;
  // Chưa chạy được agent nào (tài khoản chưa được gắn role): lời nhắn chờ cấp quyền thay cho lỗi 403 và ô giao việc.
  const noAccess = hasNoAgentAccess(directory);
  const librarySlot = useWidgetLibrarySlot();

  const workspace = useWorkspace(devUser);
  const { layout: pool, artifacts, templates, states, stateEpoch, changeLayout } = workspace;
  // Spec 140 D16 (CLS): thẻ "Bắt đầu" và lưới widget hiện cùng một lần, khi đã biết bố cục và thẻ có hiện không (tính
  // từ hội thoại, việc, danh bạ, preference). Một khi đã hiện thì giữ, kể cả khi các nguồn đó đọc lại.
  const showStart = !noAccess && Boolean(onStartWithAgent);
  const start = useGettingStartedData(devUser);
  const [homeReady, setHomeReady] = useState(false);
  if (!homeReady && !workspace.loading
    && (!showStart || (start.ready && !props.conversationsLoading && !props.tasksLoading))) setHomeReady(true);
  const runs = usePendingRuns(devUser);

  const [drag, setDrag] = useState<DragInfo | null>(null);
  /** Cùng giá trị với `drag` cho callback của lưới (lưới giữ callback thả theo config đã memo). */
  const dragRef = useRef<DragInfo | null>(null);
  /** Đang kéo widget của lưới qua thư viện (thả = ẩn), hoặc kéo từ thư viện qua ô cuối. */
  const [overLibrary, setOverLibrary] = useState(false);
  const [overEnd, setOverEnd] = useState(false);
  const [leaving, setLeaving] = useState<Set<string>>(() => new Set());
  const [prompt, setPrompt] = useState('');
  const [artifactPrompt, setArtifactPrompt] = useState('');
  /** Prompt vừa khớp một thẻ của tổ chức (Q7): đã thêm thẻ đó; người dùng vẫn có thể nhờ agent dựng thẻ mới. */
  const [orgMatch, setOrgMatch] = useState<{ prompt: string; title: string } | null>(null);

  const inPool = useMemo(() => new Set(pool.map((item) => item.ref)), [pool]);
  const artifactByRef = useMemo(() => new Map(artifacts.map((item) => [item.ref, item])), [artifacts]);
  const templateByRef = useMemo(() => new Map(templates.map((item) => [item.ref, item])), [templates]);
  const rebuilding = useMemo(() => new Map(runs.filter((run) => run.artifactId).map((run) => [`user:${run.artifactId}`, run])), [runs]);
  const newRuns = runs.filter((run) => !run.artifactId);

  // ---------- widget trên lưới ----------
  /** Khung (`section`) của từng widget đang hiện: để thu nhỏ khi ẩn. */
  const nodes = useRef(new Map<string, HTMLElement>());
  const changePool = changeLayout;
  /** Cỡ khởi đầu: thẻ của tổ chức theo `default_size`, platform như bố cục mặc định, còn lại cỡ vừa. */
  const startSize = (ref: string): WidgetSize => templateByRef.get(ref)?.default_size ?? PLATFORM_SIZE.get(ref) ?? 'm';
  /** Bấm "Thêm" ở thư viện: vào góc trên bên trái với cỡ khởi đầu, widget khác dời xuống. */
  const addToPool = (ref: string) => changePool((current) => placeAtTop(current, ref, startSize(ref)));
  /** Ẩn widget: thu nhỏ và mờ dần, xong mới rời lưới (widget bên dưới dồn lên). */
  const removeFromPool = (ref: string, then?: () => void) => {
    const element = nodes.current.get(ref);
    const finish = () => {
      changePool((current) => removeItem(current, ref));
      setLeaving((value) => { const next = new Set(value); next.delete(ref); return next; });
      then?.();
    };
    if (!element || reducedMotion()) { finish(); return; }
    setLeaving((value) => new Set(value).add(ref));
    const animation = element.animate(
      [{ opacity: 1, transform: 'scale(1)' }, { opacity: 0, transform: 'scale(0.6)' }],
      { duration: LEAVE_MS, easing: 'cubic-bezier(0.4, 0, 1, 1)', fill: 'forwards' },
    );
    animation.onfinish = finish;
  };
  /** Nút cỡ nhanh s/m/l: đặt ô theo `SIZE_GRID`. */
  const resize = (ref: string, size: WidgetSize) => changePool((current) => resizeItem(current, ref, size));
  /** Xoá thẻ khỏi thư viện (lưu trữ ở server — server cũng gỡ khỏi bố cục; ở đây gỡ ngay để UI đổi liền). */
  const deleteArtifact = (artifact: ArtifactView) => {
    const archive = () => {
      workspace.archive(artifact.artifact_id).catch((cause) => { toast(workspaceErrorMessage(asApiError(cause)), { severity: 'error' }); });
    };
    if (inPool.has(artifact.ref)) removeFromPool(artifact.ref, archive); else archive();
  };

  // ---------- dựng thẻ bằng agent thật (artifactRuns.ts) ----------
  const errorText = (cause: unknown) => {
    const error = asApiError(cause);
    return error.status ? workspaceErrorMessage(error) : (error.message || t('intelligentWs.run.failed'));
  };

  // Agent dựng mặc định: agent giao việc cho nhiều agent nhất (điều phối, lấy được dữ liệu của mọi mảng); đổi được ở form.
  const hierarchy = useAgentHierarchy(devUser);
  const defaultBuilder = useMemo(() => {
    const counts = new Map<string, number>();
    Object.values(hierarchy.parentOf).forEach((parent) => { if (parent) counts.set(parent, (counts.get(parent) ?? 0) + 1); });
    const best = [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
    return best ?? agents[0]?.agent_id ?? targetAgentId;
  }, [hierarchy.parentOf, agents, targetAgentId]);
  const [builderChoice, setBuilderChoice] = useState<string | null>(null);
  const builderAgentId = builderChoice ?? defaultBuilder;

  const runAgent = async (value: string) => {
    const id = `run:${Date.now().toString(36)}`;
    pendingRuns.add(devUser, { id, prompt: value, agentId: builderAgentId, status: 'starting' });
    scroller.current?.scrollTo({ top: 0, behavior: reducedMotion() ? 'auto' : 'smooth' });
    try {
      pendingRuns.update(devUser, id, { ...(await startArtifactRun(value, builderAgentId, devUser)), status: 'running' });
    } catch (cause) {
      pendingRuns.update(devUser, id, { status: 'failed', error: errorText(cause) });
    }
  };

  const buildArtifact = (text: string) => {
    const value = text.trim();
    if (!value || !builderAgentId) return;
    setArtifactPrompt('');
    // Q7: prompt nhắc đúng tên một thẻ của tổ chức → thêm thẻ đó (không cần agent dựng lại); vẫn nhờ agent được.
    const card = matchTemplateCard(value, templates);
    if (card) {
      if (!inPool.has(card.ref)) changePool((current) => placeAtTop(current, card.ref, card.default_size));
      setOrgMatch({ prompt: value, title: card.title });
      scroller.current?.scrollTo({ top: 0, behavior: reducedMotion() ? 'auto' : 'smooth' });
      return;
    }
    setOrgMatch(null);
    void runAgent(value);
  };

  /** Agent dựng lại thẻ: hội thoại gốc của thẻ, agent đích của hội thoại đó. */
  const builderOf = (artifact: ArtifactView) => {
    const conversation = conversations.find((item) => item.conversation_id === artifact.source.conversation_id);
    return conversation?.target_agent_id ?? artifact.source.agent_id ?? builderAgentId;
  };
  /**
   * "Dựng lại" (Spec 068 §8.4): hỏi lại agent trong hội thoại của thẻ, câu hỏi kèm file_id file thẻ của version hiện hành để
   * agent đọc thẻ cũ (files_read) và giữ bố cục, chỉ thay số liệu; thẻ mới thành version mới của widget. `prompt` của việc là
   * câu người dùng gõ lúc tạo thẻ (ghi lại cho version mới); `message` là câu thật sự gửi agent (cũng là câu "Thử lại").
   */
  const rebuildArtifact = async (artifact: ArtifactView) => {
    const id = `rebuild:${artifact.artifact_id}`;
    const conversationId = artifact.source.conversation_id;
    const message = rebuildPrompt({ title: artifact.title, fileId: artifact.source.file_id, prompt: artifact.source.prompt });
    const agentId = builderOf(artifact);
    pendingRuns.add(devUser, { id, prompt: artifact.source.prompt ?? '', message, agentId, artifactId: artifact.artifact_id, status: 'starting' });
    try {
      if (!conversationId) throw new Error(t('intelligentWs.run.noConversation'));
      pendingRuns.update(devUser, id, {
        ...(await askAgain(conversationId, message, agentId, devUser, refDisplay(agentId).label)), status: 'running' });
    } catch (cause) {
      pendingRuns.update(devUser, id, { status: 'failed', error: errorText(cause) });
    }
  };
  /** Huỷ: dừng agent (xem `abortArtifactRun`) rồi bỏ việc đang dựng khỏi workspace; huỷ lỗi thì báo, vẫn giữ việc. */
  const cancelRun = async (run: PendingRun) => {
    try {
      await abortArtifactRun(run, devUser);
      pendingRuns.remove(devUser, run.id);
    } catch (cause) {
      toast(t('intelligentWs.run.cancelFailed', { reason: errorText(cause) }), { severity: 'error' });
    }
  };
  /** Thử lại: hỏi lại agent trong cùng hội thoại (chưa mở được hội thoại thì làm lại từ đầu). */
  const retryRun = async (run: PendingRun) => {
    if (!run.conversationId) {
      pendingRuns.remove(devUser, run.id);
      const artifact = run.artifactId ? artifacts.find((item) => item.artifact_id === run.artifactId) : undefined;
      if (artifact) void rebuildArtifact(artifact); else if (!run.artifactId) void runAgent(run.prompt);
      return;
    }
    pendingRuns.update(devUser, run.id, { status: 'starting', error: undefined });
    try {
      pendingRuns.update(devUser, run.id, {
        ...(await askAgain(run.conversationId, run.message ?? run.prompt, run.agentId, devUser,
          run.artifactId ? refDisplay(run.agentId).label : undefined)), status: 'running' });
    } catch (cause) {
      pendingRuns.update(devUser, run.id, { status: 'failed', error: errorText(cause) });
    }
  };

  // Theo dõi việc đang dựng: hỏi lại hội thoại mỗi 4 giây; có kết quả kèm file thẻ thì ghim (thẻ mới) hoặc thêm version.
  const saving = useRef(new Set<string>());
  const activeKey = runs.filter(isRunActive).map((run) => `${run.id}:${run.status}:${run.askedMessageId ?? ''}`).join('|');
  useEffect(() => {
    const active = runs.filter(isRunActive);
    if (!active.length) return;
    const controller = new AbortController();
    const poll = async () => {
      for (const run of active) {
        if (saving.current.has(run.id) || !run.askedMessageId) continue;
        try {
          const check = await checkArtifactRun(run, devUser, controller.signal);
          if (check.state === 'needs_you' && run.status !== 'needs_you') pendingRuns.update(devUser, run.id, { status: 'needs_you' });
          if (check.state === 'running' && run.status === 'needs_you') pendingRuns.update(devUser, run.id, { status: 'running' });
          if (check.state !== 'answered') continue;
          if (!check.artifactFileId) {
            // Agent trả lời mà không dựng thẻ: không soạn thêm bằng model khác — báo rõ, mở hội thoại để xem câu trả lời.
            pendingRuns.update(devUser, run.id, { status: 'no_card' });
            continue;
          }
          saving.current.add(run.id);
          pendingRuns.update(devUser, run.id, { status: 'saving' });
          if (run.artifactId) await workspace.rebuild(run.artifactId, check.artifactFileId, run.prompt || undefined);
          else await workspace.pin(check.artifactFileId, run.prompt);
          pendingRuns.remove(devUser, run.id);
        } catch (cause) {
          if (cause instanceof DOMException && cause.name === 'AbortError') return;
          pendingRuns.update(devUser, run.id, { status: 'failed', error: errorText(cause) });
        } finally {
          saving.current.delete(run.id);
        }
      }
    };
    const timer = window.setInterval(() => void poll(), POLL_MS);
    void poll();
    return () => { controller.abort(); window.clearInterval(timer); };
    // Chỉ chạy lại khi tập việc đang chờ đổi, không phải mỗi lần một widget khác đổi chỗ.
  }, [devUser, activeKey]);

  // ---------- tự cuộn khi kéo gần mép ----------
  const scroller = useRef<HTMLDivElement>(null);
  const scrollSpeed = useRef(0);
  const scrollFrame = useRef(0);
  const stopAutoScroll = () => {
    scrollSpeed.current = 0;
    if (scrollFrame.current) cancelAnimationFrame(scrollFrame.current);
    scrollFrame.current = 0;
  };
  useEffect(() => stopAutoScroll, []);
  const tick = () => {
    const element = scroller.current;
    if (!element || !scrollSpeed.current) { scrollFrame.current = 0; return; }
    element.scrollTop += scrollSpeed.current;
    scrollFrame.current = requestAnimationFrame(tick);
  };
  const autoScroll = (clientY: number) => {
    const element = scroller.current;
    if (!element) return;
    const rect = element.getBoundingClientRect();
    const top = rect.top + SCROLL_ZONE;
    const bottom = rect.bottom - COMPOSER_GUARD - SCROLL_ZONE;
    let speed = 0;
    if (clientY < top) speed = -Math.ceil(Math.min(1, (top - clientY) / SCROLL_ZONE) * SCROLL_MAX);
    else if (clientY > bottom) speed = Math.ceil(Math.min(1, (clientY - bottom) / SCROLL_ZONE) * SCROLL_MAX);
    scrollSpeed.current = speed;
    if (speed && !scrollFrame.current) scrollFrame.current = requestAnimationFrame(tick);
  };

  // ---------- kéo thả ----------
  const startDrag = (info: DragInfo | null) => {
    dragRef.current = info;
    setDrag(info);
  };
  /** Kéo từ thư viện (kéo thả HTML5): lưới hiện ô giữ chỗ đúng cỡ khi con trỏ vào lưới. */
  const onDragStart = (event: React.DragEvent, info: DragInfo) => {
    event.dataTransfer.setData(DRAG_TYPE, JSON.stringify(info));
    event.dataTransfer.setData('text/plain', info.id);
    event.dataTransfer.effectAllowed = 'move';
    startDrag(info);
  };
  const onDragEnd = () => {
    startDrag(null);
    setOverLibrary(false);
    setOverEnd(false);
    stopAutoScroll();
  };
  const readDrag = (event: React.DragEvent): DragInfo | null => {
    try { return JSON.parse(event.dataTransfer.getData(DRAG_TYPE)) as DragInfo; } catch { return dragRef.current; }
  };
  /** Ô của widget kéo từ thư viện: đang hiện thì giữ cỡ hiện tại, chưa hiện thì cỡ khởi đầu. */
  const cellSize = (ref: string) => {
    const shown = pool.find((item) => item.ref === ref);
    return shown ? { w: shown.w, h: shown.h } : SIZE_GRID[startSize(ref)];
  };
  const cellSizeRef = useRef(cellSize);
  cellSizeRef.current = cellSize;
  /** Con trỏ đang nằm trên thư viện (panel phải): thả widget của lưới ở đó = ẩn. */
  const overLibraryAt = (point: { x: number; y: number } | null) => {
    const rect = librarySlot?.getBoundingClientRect();
    return Boolean(point && rect && rect.width > 0
      && point.x >= rect.left && point.x <= rect.right && point.y >= rect.top && point.y <= rect.bottom);
  };
  // Kéo trên lưới (react-grid-layout, chuột/chạm): lưu một lần khi thả, không lưu mỗi lần di chuột.
  const onGridDragStart: EventCallback = (_layout, item) => { if (item) startDrag({ id: item.i, from: 'pool' }); };
  const onGridDrag: EventCallback = (_layout, _old, _item, _placeholder, event) => {
    const point = pointerOf(event);
    if (point) autoScroll(point.y);
    setOverLibrary(overLibraryAt(point));
  };
  const onGridDragStop: EventCallback = (layout, _old, item, _placeholder, event) => {
    const hide = Boolean(item) && overLibraryAt(pointerOf(event));
    onDragEnd();
    if (!item) return;
    if (hide) removeFromPool(item.i);
    else changePool((current) => applyCells(current, fromGrid(layout)));
  };
  const onGridResizeStop: EventCallback = (layout) => changePool((current) => applyCells(current, fromGrid(layout)));
  /** Thả từ thư viện vào lưới: widget vào đúng ô giữ chỗ (widget đang ở đó bị đẩy xuống). */
  const onGridDrop = (_layout: Layout, item: LayoutItem | undefined) => {
    const info = dragRef.current;
    onDragEnd();
    if (info?.from !== 'library' || !item) return;
    changePool((current) => placeAt(current, info.id, { x: item.x, y: item.y, w: item.w, h: item.h }));
  };
  /** Thả vào ô cuối (dưới lưới): thêm vào cuối bố cục, sát lề trái. */
  const dropAtEnd = (event: React.DragEvent) => {
    event.preventDefault();
    const info = readDrag(event);
    onDragEnd();
    if (info?.from !== 'library') return;
    changePool((current) => placeAt(current, info.id,
      { x: 0, y: layoutBottom(current.filter((item) => item.ref !== info.id)), ...cellSize(info.id) }));
  };

  // ---------- dữ liệu widget platform ----------
  const unread = notifications.filter((item) => !item.read_at);
  // Cùng tập với badge Công việc: việc đang chờ, cộng việc giao cho chính mình còn chờ nhận (plan UI/UX 14/10, T5).
  const waiting = tasks.filter((task) => task.status === 'waiting' || (task.status === 'open' && task.assignee_ref === devUser));
  // Hội thoại có agent đang chờ chính mình trả lời / cấp quyền / duyệt: luôn là việc cần làm, kể cả khi thông báo đã đọc.
  const asking = conversations.filter((item) => item.waiting_reason);
  const platformTitle = (ref: PlatformRef) => t(`intelligentWs.platform.${ref.split(':')[1]}`);

  const renderPlatform = (ref: PlatformRef, size: WidgetSize) => {
    switch (ref) {
      case 'platform:action':
        return <ActionWidget size={size} unread={unread} waiting={waiting} asking={asking} humanize={humanize}
          refLabel={(id) => refDisplay(id).label} onOpenNotification={onOpenNotificationTarget} onSelectTask={onSelectTask}
          onOpenConversation={onOpenConversation} onOpenProposal={onOpenProposal} />;
      case 'platform:overview':
        return <OverviewWidget size={size} tasks={tasks} refLabel={(id) => refDisplay(id).label} />;
      case 'platform:agents':
        return <AgentsWidget size={size} devUser={devUser} tasks={tasks} selectedAgentId={selectedAgentId} onSelectAgent={onSelectAgent} />;
      case 'platform:recent':
        return <RecentWidget size={size} conversations={conversations} refLabel={(id) => refDisplay(id).label} onOpen={onOpenConversation} />;
    }
  };

  const locale = i18n.language === 'en' ? 'en-US' : 'vi-VN';
  const today = new Date().toLocaleDateString(locale, dateOptions({ weekday: 'long', day: 'numeric', month: 'numeric', year: 'numeric' }));

  // Danh bạ agent chưa về (hoặc org chưa có agent): chưa biết giao cho ai, nên giữ nút gửi thay vì báo lỗi `no_target_agent`.
  const canSend = Boolean(prompt.trim()) && !sending && Boolean(targetAgentId);
  const submitWork = (event: React.FormEvent) => {
    event.preventDefault();
    if (!canSend) return;
    onAssignWork(prompt.trim());
    setPrompt('');
  };

  const suggestions = [t('intelligentWs.suggestions.todo'), t('intelligentWs.suggestions.numbers')];
  const saveMessage = workspace.saveError ? workspaceErrorMessage(workspace.saveError)
    : workspace.notice ? t(`intelligentWs.notice.${workspace.notice}`) : null;

  const library = (
    // Kéo widget của lưới tới đây rồi thả = ẩn (lưới đo vị trí con trỏ khi thả, xem `onGridDragStop`).
    <div className={`-m-2 min-h-full space-y-4 rounded-xl p-2 transition-colors ${overLibrary && drag?.from === 'pool' ? 'bg-[var(--red-soft)] ring-2 ring-[var(--red)]/30' : ''}`}>
      {drag?.from === 'pool' && <p className="text-xs font-medium text-[var(--red)]">{t('intelligentWs.dropToHide')}</p>}

      <form className="space-y-2 rounded-lg bg-[var(--secondary)] p-3"
        onSubmit={(event) => { event.preventDefault(); buildArtifact(artifactPrompt); }}>
        <label htmlFor="iw-prompt" className="flex items-center gap-1.5 text-xs font-semibold text-[var(--foreground)]">
          <MorphIcon icon={Sparkles} size={13} className="text-[var(--purple)]" />{t('intelligentWs.createTitle')}
        </label>
        <textarea id="iw-prompt" rows={2} value={artifactPrompt} onChange={(event) => setArtifactPrompt(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); buildArtifact(artifactPrompt); } }}
          placeholder={t('intelligentWs.createPlaceholder')}
          className="control w-full resize-none" />
        {orgMatch && (
          <div role="status" className="space-y-1 rounded-md bg-[var(--info-soft)] px-2.5 py-1.5 text-2xs text-[var(--info)]">
            <p>{t('intelligentWs.orgMatch', { title: orgMatch.title })}</p>
            <button type="button" className="font-medium underline" onClick={() => { const value = orgMatch.prompt; setOrgMatch(null); void runAgent(value); }}>
              {t('intelligentWs.orgMatchAgent')}
            </button>
          </div>
        )}
        <div className="flex flex-wrap gap-1">
          {suggestions.map((suggestion) => (
            <button key={suggestion} type="button" onClick={() => buildArtifact(suggestion)}
              className="rounded-full border border-[var(--border)] bg-[var(--background)] px-2 py-0.5 text-left text-2xs text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
              {suggestion}
            </button>
          ))}
        </div>
        {/* Panel phải hẹp (~320px): ô chọn agent một hàng riêng, giãn hết bề ngang; nút Tạo hàng dưới, căn phải. */}
        <div className="flex items-center gap-2 text-2xs text-[var(--muted-foreground)]">
          <span className="flex-none">{t('intelligentWs.builder')}</span>
          <Dropdown size="sm" width="full" className="min-w-0 flex-1" aria-label={t('intelligentWs.builder')}
            value={builderAgentId} onChange={setBuilderChoice}
            options={agents.map((agent) => ({ value: agent.agent_id, label: agent.name }))} />
        </div>
        <div className="flex justify-end">
          <button type="submit" className="btn primary !h-7 gap-1 text-xs" disabled={!artifactPrompt.trim()}>
            <MorphIcon icon={Sparkles} size={12} />{t('intelligentWs.create')}
          </button>
        </div>
      </form>

      <LibrarySection title={t('intelligentWs.mine')} empty={t('intelligentWs.mineEmpty')}>
        {newRuns.map((run) => (
          <li key={run.id} className="flex items-center gap-2 rounded-lg border border-dashed border-[var(--border)] px-2.5 py-2">
            <MorphIcon icon={Sparkles} size={13} className="flex-none text-[var(--purple)]" />
            <div className="min-w-0 flex-1">
              <div className="truncate text-xs font-medium text-[var(--foreground)]">{run.prompt}</div>
              <div className="truncate text-2xs text-[var(--muted-foreground)]">{t(`intelligentWs.runStatus.${run.status}`)}</div>
            </div>
          </li>
        ))}
        {artifacts.map((artifact) => (
          <LibraryItem key={artifact.artifact_id} title={artifact.title} meta={artifact.source.prompt ?? undefined} origin="user"
            shown={inPool.has(artifact.ref)}
            onDragStart={(event) => onDragStart(event, { id: artifact.ref, from: 'library' })} onDragEnd={onDragEnd}
            onToggle={() => (inPool.has(artifact.ref) ? removeFromPool(artifact.ref) : addToPool(artifact.ref))}
            onDelete={() => deleteArtifact(artifact)} />
        ))}
      </LibrarySection>
      {templates.length > 0 && (
        <LibrarySection title={t('intelligentWs.orgSection')}>
          {templates.map((card) => (
            <LibraryItem key={card.ref} title={card.title} meta={card.description || undefined} origin="org"
              shown={inPool.has(card.ref)}
              onDragStart={(event) => onDragStart(event, { id: card.ref, from: 'library' })} onDragEnd={onDragEnd}
              onToggle={() => (inPool.has(card.ref) ? removeFromPool(card.ref) : addToPool(card.ref))} />
          ))}
        </LibrarySection>
      )}
      <LibrarySection title={t('intelligentWs.platformSection')}>
        {PLATFORM_REFS.map((ref) => (
          <LibraryItem key={ref} title={platformTitle(ref)} meta={t(`intelligentWs.platformHint.${ref.split(':')[1]}`)} origin="platform"
            shown={inPool.has(ref)}
            onDragStart={(event) => onDragStart(event, { id: ref, from: 'library' })} onDragEnd={onDragEnd}
            onToggle={() => (inPool.has(ref) ? removeFromPool(ref) : addToPool(ref))} />
        ))}
      </LibrarySection>
    </div>
  );

  // ---------- lưới ----------
  const narrow = useMediaQuery(NARROW_QUERY);
  // Đo bề ngang khung trước khi vẽ lưới: widget không trượt từ bề ngang mặc định sang bề ngang thật lúc mở trang.
  const { width: gridWidth, containerRef: gridRef, mounted: gridMeasured } = useContainerWidth({ measureBeforeMount: true });
  /** Widget vẽ được (biết là thẻ nào); mục lạ vẫn giữ trong bố cục, chỉ không vẽ. */
  const cells = useMemo(() => pool.filter((item) => artifactByRef.has(item.ref) || templateByRef.has(item.ref)
    || PLATFORM_REFS.includes(item.ref as PlatformRef)), [pool, artifactByRef, templateByRef]);
  // Số liệu làm mới được (Spec 068 §7): thẻ có nguồn đang hiện; thẻ Template tự làm mới một lần nếu chưa có snapshot.
  const dataCards = useMemo<DataCard[]>(() => cells.flatMap<DataCard>((item) => {
    const user = artifactByRef.get(item.ref);
    const org = templateByRef.get(item.ref);
    if (user?.refreshable) return [{ ref: item.ref, revision: user.revision, auto: false }];
    return org?.refreshable ? [{ ref: item.ref, revision: org.revision, auto: true }] : [];
  }), [cells, artifactByRef, templateByRef]);
  const artifactData = useArtifactData(devUser, dataCards,
    (error) => toast(`${t('intelligentWs.data.failed')} ${workspaceErrorMessage(error)}`, { severity: 'error' }));
  /** Màn rộng: đúng ô đã lưu. Màn hẹp: một cột, theo hàng rồi cột, giữ chiều cao. */
  const gridLayout = useMemo<LayoutItem[]>(() => {
    if (!narrow) {
      return cells.map(({ ref, x, y, w, h }) => ({
        i: ref, x, y, w, h, minW: MIN_ITEM_COLUMNS, minH: MIN_ITEM_ROWS, maxH: MAX_ITEM_ROWS,
      }));
    }
    let top = 0;
    return [...cells].sort((a, b) => a.y - b.y || a.x - b.x).map(({ ref, h }) => {
      const item = { i: ref, x: 0, y: top, w: 1, h };
      top += h;
      return item;
    });
  }, [cells, narrow]);
  const gridConfig = useMemo(() => ({
    cols: narrow ? 1 : GRID_COLUMNS, rowHeight: ROW_HEIGHT, margin: [GRID_GAP, GRID_GAP] as [number, number],
    containerPadding: [0, 0] as [number, number],
  }), [narrow]);
  // Chỉ kéo từ tay nắm: thao tác bên trong widget (chọn agent trên sơ đồ, tick việc) không dời widget.
  const dragConfig = useMemo(() => ({ enabled: !narrow, handle: '.iw-drag-handle' }), [narrow]);
  const resizeConfig = useMemo(() => ({
    enabled: !narrow, handles: ['se'] as const,
    handleComponent: (axis: string, ref: React.Ref<HTMLElement>) => (
      <span ref={ref as React.Ref<HTMLSpanElement>} title={t('intelligentWs.resizeHandle')}
        className={`react-resizable-handle react-resizable-handle-${axis}`} />
    ),
  }), [narrow, t]);
  // Thả từ thư viện: ô giữ chỗ đúng cỡ widget sẽ thêm; thứ khác kéo vào (file…) thì không nhận.
  const dropConfig = useMemo(() => ({
    enabled: !narrow,
    onDragOver: () => {
      const info = dragRef.current;
      return info?.from === 'library' ? cellSizeRef.current(info.id) : false;
    },
  }), [narrow]);

  /** Thẻ HTML (cá nhân hoặc của tổ chức): HTML theo version, state của người xem cho đúng version đó. */
  const card = (ref: string, title: string, sha256: string, revision: string) => {
    const saved = states[ref];
    return (
      <ArtifactWidget key={`${ref}:${revision}:${stateEpoch[ref] ?? 0}`} devUser={devUser} artifactRef={ref} title={title}
        sha256={sha256} initialState={saved?.artifact_version === revision ? saved.state : undefined}
        data={artifactData.stateOf(ref).card}
        onAction={sending ? undefined : onAssignWork}
        onStateChange={(state) => workspace.saveState(ref, revision, state)} />
    );
  };

  return (
    // Bắt ở pha capture: lưới chặn lan sự kiện kéo thả, vẫn phải tự cuộn khi kéo từ thư viện qua lưới.
    // overflow-x-hidden: widget đang kéo ra ngoài lưới (về phía thư viện) không làm hiện thanh cuộn ngang.
    <div className="relative h-full">
    <div ref={scroller} className="flex h-full flex-col overflow-y-auto overflow-x-hidden bg-[var(--background)] px-4 pt-6 sm:px-6"
      onDragOverCapture={(event) => { if (drag) autoScroll(event.clientY); }}
      onDropCapture={stopAutoScroll}>
      <div className="mx-auto w-full max-w-6xl flex-1 space-y-4">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-xs capitalize text-[var(--muted-foreground)]">{today}</p>
            <h1 className="text-xl font-semibold tracking-tight text-[var(--foreground)]">
              {t('workspace.greeting', { name: userName })}
            </h1>
          </div>
          <div className="flex items-center gap-1.5">
            {/* Sắp xếp gọn: giữ mọi widget đang hiện. Đặt lại (bỏ widget đã thêm) giấu trong menu ⋯ và cần xác nhận. */}
            <button type="button" className="btn ghost !h-8 gap-1.5 text-xs" title={t('intelligentWs.tidyHint')}
              onClick={() => changePool((current) => tidyLayout(current, templates))}>
              <MorphIcon icon={LayoutGrid} size={13} />{t('intelligentWs.tidyLayout')}
            </button>
            <LayoutMenu onReset={() => changePool(() => defaultLayout(templates))} />
            <button type="button" aria-pressed={libraryOpen} className={`btn !h-8 gap-1.5 text-xs ${libraryOpen ? 'primary' : ''}`}
              onClick={onToggleLibrary}>
              <MorphIcon icon={LibraryBig} size={14} />{t('intelligentWs.library')}
            </button>
          </div>
        </header>

        {noAccess && <NoAccessNotice onReload={() => window.location.reload()} />}
        {showStart && onStartWithAgent && homeReady && (
          <GettingStartedCard devUser={devUser} conversations={conversations} tasks={tasks} onStartWithAgent={onStartWithAgent}
            data={start} />
        )}
        {workspace.error && !noAccess && (
          <div role="alert" className="flex items-center gap-2 rounded-lg bg-[var(--red-soft)] px-3 py-2 text-xs text-[var(--red)]">
            <span className="flex-1">{t('intelligentWs.loadFailed')} {workspaceErrorMessage(workspace.error)}</span>
            <button type="button" className="btn ghost !h-6 text-xs" onClick={workspace.reload}>{t('intelligentWs.run.retry')}</button>
          </div>
        )}
        {saveMessage && (
          // Trạng thái của bố cục/thẻ (không lưu được, bản mới hơn đã tải): giữ trong trang, đóng được.
          <InlineAlert severity="warning" live="status" onClose={workspace.clearMessages} className="text-xs">{saveMessage}</InlineAlert>
        )}

        {/* Chưa biết bố cục widget và thẻ "Bắt đầu" có hiện không: vùng widget còn rỗng (vẫn gắn để lưới đo được bề ngang),
            chỉ báo cho trình đọc màn hình. Vẽ dần từng phần thì phần hiện sau đẩy phần đã hiện xuống (CLS, Spec 140 D16). */}
        <section aria-label={t('intelligentWs.poolLabel')} aria-busy={!homeReady} className="space-y-4">
          {!homeReady && <span role="status" className="sr-only">{t('intelligentWs.loading')}</span>}
          {/* Thẻ agent đang dựng: hàng riêng trên lưới (chưa có ô); dựng xong thì ghim vào góc trên trái của lưới. */}
          {homeReady && newRuns.length > 0 && (
            <div className="grid grid-cols-12 gap-4">
              {newRuns.map((run) => (
                <section key={run.id} aria-label={run.prompt}
                  className="iw-generating relative col-span-12 min-w-0 self-start rounded-xl border border-[var(--border)] bg-[var(--card)] md:col-span-6">
                  <header className="flex items-start gap-2 px-4 pb-2 pt-3.5">
                    <h2 className="min-w-0 flex-1 truncate text-sm font-semibold text-[var(--foreground)]">{run.prompt}</h2>
                    {!isRunActive(run) && run.status !== 'saving' && (
                      <button type="button" className="btn ghost !h-6 !w-6 !p-0" aria-label={t('intelligentWs.dismiss')}
                        onClick={() => pendingRuns.remove(devUser, run.id)}>
                        <MorphIcon icon={X} size={13} />
                      </button>
                    )}
                  </header>
                  <div className="px-4 pb-4">
                    <ArtifactRunState run={run} agent={refDisplay(run.agentId).label}
                      onOpen={run.conversationId ? () => onOpenConversation(run.conversationId!) : undefined}
                      onRetry={() => void retryRun(run)} onCancel={() => void cancelRun(run)}
                      onDismiss={() => pendingRuns.remove(devUser, run.id)} />
                  </div>
                </section>
              ))}
            </div>
          )}

          {/* Lưới 12 cột × hàng 40px, cách nhau 16px; ô giữ chỗ hiện chỗ sẽ thả khi kéo/đổi cỡ. */}
          <div ref={gridRef}>
            {homeReady && gridMeasured && <GridLayout className={`iw-grid${narrow ? ' iw-grid-narrow' : ''}`} width={gridWidth} layout={gridLayout}
              gridConfig={gridConfig} dragConfig={dragConfig} resizeConfig={resizeConfig} dropConfig={dropConfig}
              onDragStart={onGridDragStart} onDrag={onGridDrag} onDragStop={onGridDragStop}
              onResizeStop={onGridResizeStop} onDrop={onGridDrop}>
              {cells.map((item) => {
                const user = artifactByRef.get(item.ref);
                const org = templateByRef.get(item.ref);
                const platform = PLATFORM_REFS.includes(item.ref as PlatformRef) ? (item.ref as PlatformRef) : null;
                const rebuild = rebuilding.get(item.ref);
                const origin: WidgetOrigin = user ? 'user' : org ? 'org' : 'platform';
                const title = user?.title ?? org?.title ?? platformTitle(platform!);
                // Menu ⋯ (Spec 068 §8.3): thẻ của người dùng có Dựng lại và Mở hội thoại nguồn; thẻ Template chỉ có mục áp dụng được.
                const conversationId = user?.source.conversation_id;
                const menuItems: CardMenuItem[] = user ? [
                  ...(!rebuild ? [{ key: 'rebuild', label: t('intelligentWs.rerun'), hint: t('intelligentWs.rerunHint'),
                    onSelect: () => void rebuildArtifact(user) }] : []),
                  ...(conversationId ? [{ key: 'source', label: t('intelligentWs.openSource'),
                    onSelect: () => onOpenConversation(conversationId) }] : []),
                ] : [];
                const agentLabel = user?.source.agent_id ? refDisplay(user.source.agent_id).label : '';
                const caption = user
                  ? (agentLabel ? t('intelligentWs.cardCaption', { version: user.version, agent: agentLabel })
                    : t('intelligentWs.cardCaptionNoAgent', { version: user.version }))
                  : org ? t('intelligentWs.orgSource') : undefined;
                return (
                  <div key={item.ref}>
                    <WidgetFrame id={item.ref} preset={presetOf(item)} title={title} origin={origin}
                      nodeRef={(element) => { if (element) nodes.current.set(item.ref, element); else nodes.current.delete(item.ref); }}
                      movable={!narrow} leaving={leaving.has(item.ref)} generating={Boolean(rebuild && isRunActive(rebuild))}
                      onResize={(size) => resize(item.ref, size)} onRemove={() => removeFromPool(item.ref)}
                      menuItems={menuItems} caption={caption}
                      data={user?.refreshable || org?.refreshable
                        ? { ...artifactData.stateOf(item.ref), onRefresh: () => artifactData.refresh(item.ref) } : undefined}>
                      {user ? (
                        <>
                          {rebuild && <ArtifactRunState run={rebuild} agent={refDisplay(rebuild.agentId).label} compact
                            onOpen={rebuild.conversationId ? () => onOpenConversation(rebuild.conversationId!) : undefined}
                            onRetry={() => void retryRun(rebuild)} onCancel={() => void cancelRun(rebuild)}
                            onDismiss={() => pendingRuns.remove(devUser, rebuild.id)} />}
                          <div className="min-h-0 flex-1">{card(item.ref, user.title, user.html_sha256, user.revision)}</div>
                        </>
                      ) : org ? (
                        <div className="min-h-0 flex-1">{card(item.ref, org.title, org.html_sha256, org.revision)}</div>
                      ) : (
                        // Widget platform trình bày theo bề ngang ô (≤ 4 cột: nhỏ, ≤ 8: vừa, còn lại: lớn), cuộn trong ô.
                        <div className="min-h-0 flex-1 overflow-auto">{renderPlatform(platform!, sizeForWidth(item.w))}</div>
                      )}
                    </WidgetFrame>
                  </div>
                );
              })}
            </GridLayout>}
          </div>

          {homeReady && !noAccess && <div
            className={`flex min-h-[88px] items-center justify-center rounded-xl border border-dashed text-xs transition ${
              drag?.from === 'library' && overEnd ? 'border-[var(--selected)] bg-[var(--selected-soft)] text-[var(--foreground)]' : 'border-[var(--border)] text-[var(--muted-foreground)]'
            }`}
            onDragOver={(event) => { if (drag?.from === 'library' && !narrow) { event.preventDefault(); setOverEnd(true); } }}
            onDragLeave={() => setOverEnd(false)}
            onDrop={dropAtEnd}
          >
            {pool.length === 0 && newRuns.length === 0 ? t('intelligentWs.emptyPool') : t('intelligentWs.dropHere')}
          </div>}
        </section>
      </div>

      {/* Render vào panel phải khi khung thư viện còn trên màn (kể cả lúc đang trượt ra). */}
      {librarySlot && createPortal(library, librarySlot)}

      {/* Giao việc: giữ như workspace cũ. Ẩn khi chưa chạy được agent nào (không gợi ý agent không được phép). */}
      {!noAccess && <section aria-label={t('workspace.send')} className="sticky bottom-0 z-20 -mx-4 mt-5 border-t border-[var(--border)] bg-[var(--background)] px-4 pb-4 pt-3 sm:-mx-6 sm:px-6">
        <div className="mx-auto w-full max-w-6xl space-y-2">
          <div className="flex items-center gap-2 text-xs text-[var(--muted-foreground)]">
            <span>{t('workspace.assignTo')}</span>
            <Dropdown size="sm" placement="top" aria-label={t('workspace.assignTarget')} value={targetAgentId} onChange={onChangeTargetAgent}
              options={agents.map((agent) => ({ value: agent.agent_id, label: agent.name }))} />
            {!targetAgentId && (
              <span role="status">{directory.agentsLoading ? t('workspace.loadingAgents') : t('workspace.noAgents')}</span>
            )}
          </div>
          <ChatComposer
            compact
            value={prompt}
            onChange={setPrompt}
            onSubmit={submitWork}
            ariaLabel={t('workspace.composerLabel')}
            placeholder={t('workspace.assignPlaceholder')}
            dictation
            leading={<span className="flex h-7 w-7 flex-none items-center justify-center text-[var(--muted-foreground)]"><MorphIcon icon={MessageSquare} size={14} /></span>}
            trailing={
              <button type="submit" disabled={!canSend} aria-label={sending ? t('workspace.sending') : t('workspace.send')}
                className="send-btn flex h-7 w-7 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30">
                <MorphIcon icon={ArrowUp} size={14} />
              </button>
            }
          />
        </div>
      </section>}
    </div>
    {/* Chỉ mép trên: đáy đã có thanh giao việc nền đặc. */}
    <ScrollEdges scrollRef={scroller} edges="top" />
    </div>
  );
};

// ---------------------------------------------------------------------------------------------------------------------

/** Thẻ HTML đã lưu ở server: tải HTML theo version (`GET /me/artifacts/{ref}/content`) rồi render trong HtmlCard. */
function ArtifactWidget({ devUser, artifactRef, title, sha256, initialState, data, onAction, onStateChange }: {
  devUser: string; artifactRef: string; title: string; sha256: string; initialState?: unknown; data?: CardData | null;
  onAction?: (prompt: string) => void; onStateChange: (state: unknown) => void;
}) {
  const { t } = useTranslation();
  const { html, error } = useArtifactHtml(devUser, artifactRef, sha256);
  if (error) {
    return <p className="rounded-lg bg-[var(--red-soft)] px-3 py-2 text-xs text-[var(--red)]">{t('intelligentWs.cardFailed')} {workspaceErrorMessage(error)}</p>;
  }
  if (html === null) return <div aria-busy="true" className="iw-shimmer h-24 rounded-lg" />;
  // Lấp đầy ô lưới; nội dung dài hơn ô thì cuộn trong thẻ (không đổi cỡ ô theo `cai-card:height`).
  return <HtmlCard html={html} title={title} onAction={onAction} initialState={initialState} onStateChange={onStateChange}
    data={data} fill />;
}

const ORIGIN_BADGE: Record<WidgetOrigin, string> = {
  user: 'bg-[var(--purple-soft)] text-[var(--purple)]',
  org: 'bg-[var(--info-soft)] text-[var(--info)]',
  platform: 'bg-[var(--green-soft)] text-[var(--green)]',
};

/**
 * Khung của một widget trên lưới (Spec 068 §8.3): header chỉ có tay nắm, tiêu đề, nhãn nguồn, và ở góc phải — thẻ có nguồn số
 * liệu thì dấu lỗi nguồn, mốc ngắn "HH:MM DD/MM" và nút Làm mới (platform gọi lại tool theo quyền người xem), rồi menu ⋯.
 * Không dòng phụ, không chân thẻ.
 */
function WidgetFrame({
  nodeRef, id, preset, title, origin, movable, leaving, generating, children, onResize, onRemove, data, menuItems, caption,
}: {
  nodeRef: (element: HTMLElement | null) => void;
  id: string; preset: WidgetSize | null; title: string; origin: WidgetOrigin;
  /** Lưới đang cho kéo/đổi cỡ (màn rộng): hiện tay nắm. */
  movable: boolean; leaving: boolean; generating: boolean; children: React.ReactNode;
  onResize: (size: WidgetSize) => void; onRemove: () => void;
  /** Mục thao tác của menu ⋯ theo loại thẻ (Dựng lại, Mở hội thoại nguồn…) và dòng chú thích cuối menu. */
  menuItems: CardMenuItem[]; caption?: string;
  /** Thẻ có nguồn số liệu (Spec 068 §7): mốc, nút Làm mới, dấu lỗi nguồn. */
  data?: ArtifactDataState & { onRefresh: () => void };
}) {
  const { t } = useTranslation();
  const locked = data !== undefined && data.lockedUntil !== null && data.lockedUntil > Date.now();
  return (
    <section
      ref={nodeRef}
      aria-label={title}
      data-widget-id={id}
      // Lấp đầy ô lưới: header luôn thấy, thân chiếm phần còn lại và tự cuộn khi nội dung dài hơn ô.
      className={`iw-enter group relative flex h-full min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] transition-[opacity,border-color,box-shadow] ${
        leaving ? 'pointer-events-none' : ''
      } ${generating ? 'iw-generating' : ''}`}
    >
      <header className="flex flex-none items-center gap-2 px-3 pb-1 pt-2.5">
        {/* Tay nắm: chỉ kéo được widget từ đây; kéo bên trong widget (vd. agent trên sơ đồ) không kéo cả khung. */}
        {movable && (
          <span role="presentation" title={t('intelligentWs.dragHandle', { title })}
            className="iw-drag-handle flex h-5 w-5 flex-none cursor-grab items-center justify-center rounded text-[var(--muted-foreground)] opacity-50 hover:bg-[var(--secondary)] hover:opacity-100 active:cursor-grabbing group-hover:opacity-100">
            <MorphIcon icon={GripVertical} size={14} />
          </span>
        )}
        <h2 className="flex min-w-0 flex-1 items-center gap-2 text-sm font-semibold text-[var(--foreground)]">
          <span className="truncate">{title}</span>
          {/* Widget platform đọc lại dữ liệu theo event SSE của workspace (mất stream thì poll): chấm xanh = số hiện tại. */}
          <span title={origin === 'platform' ? t('intelligentWs.liveHint') : undefined}
            className={`flex flex-none items-center gap-1 rounded-full px-1.5 py-px text-[10px] font-medium ${ORIGIN_BADGE[origin]}`}>
            {origin === 'platform' && <span className="iw-live-dot" aria-hidden />}
            {t(`intelligentWs.origin.${origin}`)}
            {origin === 'platform' && <span className="sr-only"> · {t('intelligentWs.live')}</span>}
          </span>
        </h2>
        <div className="flex flex-none items-center gap-0.5">
          {data && <CardStamp asOf={data.asOf} errors={data.errors} refreshing={data.refreshing} locked={locked} onRefresh={data.onRefresh} />}
          <CardMenu items={menuItems} size={preset} onResize={onResize} onHide={onRemove} caption={caption} />
        </div>
      </header>
      <div className="flex min-h-0 flex-1 flex-col px-4 pb-4 pt-2">{children}</div>
    </section>
  );
}

/** Menu ⋯ của workspace: chứa "Đặt lại bố cục trang" (bỏ mọi widget đã thêm), đặt xa tay và luôn hỏi lại trước khi làm. */
function LayoutMenu({ onReset }: { onReset: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === 'Escape' : !menuRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close); };
  }, [open]);
  return (
    <div ref={menuRef} className="relative">
      <button type="button" className="btn ghost !h-8 !w-8 !p-0" aria-haspopup="menu" aria-expanded={open}
        aria-label={t('intelligentWs.moreActions')} title={t('intelligentWs.moreActions')} onClick={() => setOpen((value) => !value)}>
        <MorphIcon icon={Ellipsis} size={15} />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 top-9 z-30 w-60 rounded-lg border border-[var(--border)] bg-[var(--card)] p-1 shadow-lg">
          <button type="button" role="menuitem" onClick={() => { setOpen(false); setConfirming(true); }}
            className="flex w-full items-start gap-2 rounded-md px-2.5 py-2 text-left text-xs text-[var(--red)] hover:bg-[var(--red-soft)]">
            <MorphIcon icon={RotateCcw} size={13} className="mt-0.5 flex-none" />
            <span>
              <span className="block font-medium">{t('intelligentWs.resetLayout')}</span>
              <span className="block text-2xs text-[var(--muted-foreground)]">{t('intelligentWs.resetHint')}</span>
            </span>
          </button>
        </div>
      )}
      <Modal isOpen={confirming} onClose={() => setConfirming(false)} size="sm" title={t('intelligentWs.resetConfirmTitle')}
        footer={(
          <div className="flex justify-end gap-2">
            <button type="button" className="btn ghost !h-8 text-xs" onClick={() => setConfirming(false)}>{t('intelligentWs.resetCancel')}</button>
            <button type="button" className="btn danger !h-8 text-xs"
              onClick={() => { setConfirming(false); onReset(); }}>{t('intelligentWs.resetConfirm')}</button>
          </div>
        )}>
        <p className="text-sm text-[var(--muted-foreground)]">{t('intelligentWs.resetConfirmBody')}</p>
      </Modal>
    </div>
  );
}

/** Việc agent đang dựng thẻ: tiến độ, cần người dùng, chưa có thẻ, hoặc lỗi. `compact`: dải trên thẻ đang dựng lại. */
function ArtifactRunState({ run, agent, onOpen, onRetry, onCancel, onDismiss, compact = false }: {
  run: PendingRun; agent: string; onOpen?: () => void; onRetry: () => void; onCancel?: () => void; onDismiss?: () => void;
  compact?: boolean;
}) {
  const { t } = useTranslation();
  const [cancelling, setCancelling] = useState(false);
  const cancel = onCancel && (
    <button type="button" disabled={cancelling} onClick={() => { setCancelling(true); onCancel(); }}
      className="font-medium text-[var(--red)] hover:underline disabled:opacity-50">
      {cancelling ? t('intelligentWs.run.cancelling') : t('intelligentWs.run.cancel')}
    </button>
  );
  const open = onOpen && <button type="button" className="btn ghost !h-7 text-xs" onClick={onOpen}>{t('intelligentWs.run.open')}</button>;
  const dismiss = onDismiss && <button type="button" className="btn ghost !h-7 text-xs" onClick={onDismiss}>{t('intelligentWs.dismiss')}</button>;
  if (run.status === 'failed' || run.status === 'no_card') {
    return (
      <div className={`space-y-2 ${compact ? 'mb-3 flex-none' : ''}`}>
        <p className={`rounded-lg px-3 py-2 text-xs ${run.status === 'failed' ? 'bg-[var(--red-soft)] text-[var(--red)]' : 'bg-[var(--amber-soft)] text-[var(--amber)]'}`}>
          {run.status === 'failed' ? (run.error ?? t('intelligentWs.run.failed')) : t('intelligentWs.run.noCard', { agent })}
        </p>
        <div className="flex gap-1.5">
          {open}
          <button type="button" className="btn !h-7 text-xs" onClick={onRetry}>{t('intelligentWs.run.retry')}</button>
          {dismiss}
        </div>
      </div>
    );
  }
  if (run.status === 'needs_you') {
    return (
      <div className={`space-y-2 ${compact ? 'mb-3 flex-none' : ''}`}>
        <p className="rounded-lg bg-[var(--decide-soft)] px-3 py-2 text-xs text-[var(--decide)]">{t('intelligentWs.run.needsYou', { agent })}</p>
        <div className="flex items-center gap-3 text-xs">
          {onOpen && <button type="button" className="btn primary !h-7 text-xs" onClick={onOpen}>{t('intelligentWs.run.open')}</button>}
          {cancel}
        </div>
      </div>
    );
  }
  const status = (
    <p className="text-xs text-[var(--muted-foreground)]">
      {run.status === 'saving' ? t('intelligentWs.run.saving') : t('intelligentWs.run.running', { agent })}
      {onOpen && <> · <button type="button" className="font-medium link" onClick={onOpen}>{t('intelligentWs.run.watch')}</button></>}
      {run.status !== 'saving' && cancel && <> · {cancel}</>}
    </p>
  );
  if (compact) return <div className="mb-3 flex-none" aria-busy="true">{status}</div>;
  return (
    <div className="space-y-2" aria-busy="true">
      {status}
      <div className="iw-shimmer h-14 rounded-lg" />
      <div className="iw-shimmer h-3 w-3/4 rounded" />
      <div className="iw-shimmer h-3 w-1/2 rounded" />
    </div>
  );
}

function LibrarySection({ title, empty, children }: { title: string; empty?: string; children: React.ReactNode }) {
  const items = React.Children.toArray(children);
  return (
    <div className="space-y-1.5">
      <h3 className="text-2xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">{title}</h3>
      {items.length === 0 && empty ? <p className="text-xs text-[var(--muted-foreground)]">{empty}</p> : <ul className="space-y-1.5">{items}</ul>}
    </div>
  );
}

const LIBRARY_ICON: Record<WidgetOrigin, { icon: typeof Sparkles; className: string }> = {
  user: { icon: Sparkles, className: 'flex-none text-[var(--purple)]' },
  org: { icon: Building2, className: 'flex-none text-[var(--muted-foreground)]' },
  platform: { icon: GripVertical, className: 'flex-none text-[var(--muted-foreground)]' },
};

function LibraryItem({ title, meta, origin, shown, onDragStart, onDragEnd, onToggle, onDelete }: {
  title: string; meta?: string; origin: WidgetOrigin; shown: boolean;
  onDragStart: (event: React.DragEvent) => void; onDragEnd: () => void; onToggle: () => void; onDelete?: () => void;
}) {
  const { t } = useTranslation();
  return (
    <li draggable onDragStart={onDragStart} onDragEnd={onDragEnd}
      className="group flex cursor-grab items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--background)] px-2.5 py-2 transition hover:border-[var(--foreground)]/25 active:cursor-grabbing">
      <MorphIcon icon={LIBRARY_ICON[origin].icon} size={13} className={LIBRARY_ICON[origin].className} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-xs font-medium text-[var(--foreground)]">{title}</div>
        {meta && <div className="truncate text-2xs text-[var(--muted-foreground)]" title={meta}>{meta}</div>}
      </div>
      {onDelete && (
        <button type="button" className="btn ghost !h-6 !w-6 !p-0 opacity-0 group-hover:opacity-100" aria-label={t('intelligentWs.delete')} onClick={onDelete}>
          <MorphIcon icon={Trash2} size={12} />
        </button>
      )}
      <button type="button" onClick={onToggle}
        className={`flex-none rounded-full px-2 py-0.5 text-2xs font-medium ${shown ? 'bg-[var(--green-soft)] text-[var(--green)]' : 'border border-[var(--border)] text-[var(--foreground)]'}`}>
        {shown ? t('intelligentWs.shown') : (<span className="inline-flex items-center gap-0.5"><MorphIcon icon={Plus} size={11} />{t('intelligentWs.add')}</span>)}
      </button>
    </li>
  );
}
