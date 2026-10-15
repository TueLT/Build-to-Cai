import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import GridLayout, { useContainerWidth, type EventCallback, type Layout, type LayoutItem } from 'react-grid-layout';
import 'react-grid-layout/css/styles.css';
import {
  ArrowUp, Building2, Ellipsis, GripVertical, LayoutGrid, LibraryBig, MessageSquare, Plus, RefreshCw, RotateCcw, Sparkles, Trash2, X,
} from 'lucide';
import { asApiError, type UserWidgetView, type WorkspaceLayoutItem } from '../../../api/client';
import { hasNoAgentAccess, useDirectory } from '../../../api/useDirectory';
import { ChatComposer } from '../../common/ChatComposer';
import { Dropdown } from '../../common/Dropdown';
import { Modal } from '../../common/Modal';
import { InlineAlert } from '../../common/InlineAlert';
import { NoAccessNotice } from '../../common/NoAccessNotice';
import { toast } from '../../common/Toaster';
import { MorphIcon } from '../../common/MorphIcon';
import { ScrollEdges } from '../../common/ScrollEdges';
import { useMediaQuery } from '../ConversationParts';
import { useRefDisplay, useHumanizeRefs } from '../identityDisplay';
import type { WorkspaceViewProps } from '../WorkspaceView';
import { AgentsWidget } from './AgentsWidget';
import { ActionWidget, OverviewWidget, RecentWidget } from './PlatformWidgets';
import { HtmlCard } from './HtmlCard';
import { useWidgetLibrarySlot } from './librarySlot';
import { useWorkspace, useWidgetHtml, workspaceErrorMessage } from './useWorkspace';
import { abortWidgetRun, askAgain, checkWidgetRun, isRunActive, pendingRuns, startWidgetRun, usePendingRuns, type PendingRun } from './widgetRuns';
import { useAgentHierarchy } from '../../../api/useAgentHierarchy';
import {
  GRID_COLUMNS, GRID_GAP, MAX_ITEM_ROWS, MIN_ITEM_COLUMNS, MIN_ITEM_ROWS, ROW_HEIGHT, SIZE_GRID, sizeForWidth,
  type WidgetOrigin, type WidgetSize,
} from './widgetSpec';
import {
  applyCells, DEFAULT_PLATFORM_SIZES, defaultLayout, layoutBottom, matchTemplateCard, placeAt, placeAtTop, PLATFORM_REFS,
  removeItem, resizeItem, tidyLayout, type PlatformRef,
} from './workspaceLayout';

/**
 * Workspace kiểu Intelligent UI (bản dựng thử; lưu ở server theo Spec 068).
 *
 * Workspace là một "pool" widget người dùng tự sắp trên lưới 12 cột (react-grid-layout, kiểu dashboard Grafana — Spec 068
 * §5): mỗi widget một ô `{x, y, w, h}`; kéo ở tay nắm để đổi chỗ, kéo góc dưới phải để đổi cỡ cả ngang lẫn dọc (bám theo
 * ô, có ô giữ chỗ cho thấy chỗ sẽ thả); widget tự dồn lên chỗ trống phía trên. Nội dung dài hơn ô thì cuộn trong ô. Kéo
 * widget từ thư viện (panel phải) vào lưới để thêm đúng chỗ, kéo widget ra thư viện (hoặc bấm ×) để ẩn; nút cỡ nhỏ/vừa/lớn
 * là cỡ nhanh (và đường bàn phím). Thư viện có ba nguồn: widget platform làm sẵn (component của core, dữ liệu sống của
 * API), thẻ của tổ chức (khai trong Template) và thẻ người dùng nhờ agent dựng bằng prompt — HTML tĩnh agent dựng bằng tool
 * `widget_render`, render trong iframe sandbox (`HtmlCard`).
 *
 * Bố cục, thẻ và trạng thái thẻ (việc đã tick, bộ lọc…) lưu ở server theo người (`useWorkspace`): đổi máy hay trình duyệt
 * vẫn như cũ; hai tab cùng sửa thì tab lưu sau tự gộp. Bố cục chỉ lưu khi thả (kéo/đổi cỡ xong), không lưu mỗi lần di
 * chuột. Việc agent đang dựng chỉ giữ trong bộ nhớ của trang (`widgetRuns`).
 *
 * Màn hẹp (dưới breakpoint `md`): một cột, widget xếp theo hàng rồi cột, không kéo/đổi cỡ. Widget bị ẩn thu nhỏ rồi mới
 * rời lưới; kéo gần mép trên/dưới thì vùng cuộn tự cuộn.
 */

/** Nút cỡ nhanh: nhỏ = 1 ô vuông, vừa = 2, lớn = 3 (ô lưới theo `SIZE_GRID`). */
const SIZES: [WidgetSize, number][] = [['s', 1], ['m', 2], ['l', 3]];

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
  return SIZES.map(([size]) => size).find((size) => SIZE_GRID[size].w === item.w && SIZE_GRID[size].h === item.h) ?? null;
}

interface IntelligentWorkspaceProps extends WorkspaceViewProps {
  /** Thư viện widget đang mở ở Inspector. */
  libraryOpen: boolean;
  onToggleLibrary: () => void;
}

export const IntelligentWorkspaceView: React.FC<IntelligentWorkspaceProps> = (props) => {
  const {
    devUser, userName, tasks, notifications, onOpenNotificationTarget, conversations,
    onOpenConversation, onSelectTask, targetAgentId, onChangeTargetAgent, onAssignWork, sending,
    selectedAgentId, onSelectAgent, libraryOpen, onToggleLibrary,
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
  const { layout: pool, widgets, templates, states, stateEpoch, changeLayout } = workspace;
  const runs = usePendingRuns(devUser);

  const [drag, setDrag] = useState<DragInfo | null>(null);
  /** Cùng giá trị với `drag` cho callback của lưới (lưới giữ callback thả theo config đã memo). */
  const dragRef = useRef<DragInfo | null>(null);
  /** Đang kéo widget của lưới qua thư viện (thả = ẩn), hoặc kéo từ thư viện qua ô cuối. */
  const [overLibrary, setOverLibrary] = useState(false);
  const [overEnd, setOverEnd] = useState(false);
  const [leaving, setLeaving] = useState<Set<string>>(() => new Set());
  const [prompt, setPrompt] = useState('');
  const [widgetPrompt, setWidgetPrompt] = useState('');
  /** Prompt vừa khớp một thẻ của tổ chức (Q7): đã thêm thẻ đó; người dùng vẫn có thể nhờ agent dựng thẻ mới. */
  const [orgMatch, setOrgMatch] = useState<{ prompt: string; title: string } | null>(null);

  const inPool = useMemo(() => new Set(pool.map((item) => item.ref)), [pool]);
  const widgetByRef = useMemo(() => new Map(widgets.map((item) => [item.ref, item])), [widgets]);
  const templateByRef = useMemo(() => new Map(templates.map((item) => [item.ref, item])), [templates]);
  const rebuilding = useMemo(() => new Map(runs.filter((run) => run.widgetId).map((run) => [`user:${run.widgetId}`, run])), [runs]);
  const newRuns = runs.filter((run) => !run.widgetId);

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
  const deleteWidget = (widget: UserWidgetView) => {
    const archive = () => {
      workspace.archive(widget.widget_id).catch((cause) => { toast(workspaceErrorMessage(asApiError(cause)), { severity: 'error' }); });
    };
    if (inPool.has(widget.ref)) removeFromPool(widget.ref, archive); else archive();
  };

  // ---------- dựng thẻ bằng agent thật (widgetRuns.ts) ----------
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
      pendingRuns.update(devUser, id, { ...(await startWidgetRun(value, builderAgentId, devUser)), status: 'running' });
    } catch (cause) {
      pendingRuns.update(devUser, id, { status: 'failed', error: errorText(cause) });
    }
  };

  const createWidget = (text: string) => {
    const value = text.trim();
    if (!value || !builderAgentId) return;
    setWidgetPrompt('');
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
  const builderOf = (widget: UserWidgetView) => {
    const conversation = conversations.find((item) => item.conversation_id === widget.source.conversation_id);
    return conversation?.target_agent_id ?? widget.source.agent_id ?? builderAgentId;
  };
  /** "Dựng lại": hỏi lại agent trong hội thoại của thẻ để lấy số liệu mới, thẻ mới thành version mới của widget. */
  const rebuildWidget = async (widget: UserWidgetView) => {
    const id = `rebuild:${widget.widget_id}`;
    const conversationId = widget.source.conversation_id;
    const value = widget.source.prompt || t('intelligentWs.rebuildPrompt', { title: widget.title });
    const agentId = builderOf(widget);
    pendingRuns.add(devUser, { id, prompt: value, agentId, widgetId: widget.widget_id, status: 'starting' });
    try {
      if (!conversationId) throw new Error(t('intelligentWs.run.noConversation'));
      pendingRuns.update(devUser, id, {
        ...(await askAgain(conversationId, value, agentId, devUser, refDisplay(agentId).label)), status: 'running' });
    } catch (cause) {
      pendingRuns.update(devUser, id, { status: 'failed', error: errorText(cause) });
    }
  };
  /** Huỷ: dừng agent (xem `abortWidgetRun`) rồi bỏ việc đang dựng khỏi workspace; huỷ lỗi thì báo, vẫn giữ việc. */
  const cancelRun = async (run: PendingRun) => {
    try {
      await abortWidgetRun(run, devUser);
      pendingRuns.remove(devUser, run.id);
    } catch (cause) {
      toast(t('intelligentWs.run.cancelFailed', { reason: errorText(cause) }), { severity: 'error' });
    }
  };
  /** Thử lại: hỏi lại agent trong cùng hội thoại (chưa mở được hội thoại thì làm lại từ đầu). */
  const retryRun = async (run: PendingRun) => {
    if (!run.conversationId) {
      pendingRuns.remove(devUser, run.id);
      const widget = run.widgetId ? widgets.find((item) => item.widget_id === run.widgetId) : undefined;
      if (widget) void rebuildWidget(widget); else if (!run.widgetId) void runAgent(run.prompt);
      return;
    }
    pendingRuns.update(devUser, run.id, { status: 'starting', error: undefined });
    try {
      pendingRuns.update(devUser, run.id, {
        ...(await askAgain(run.conversationId, run.prompt, run.agentId, devUser,
          run.widgetId ? refDisplay(run.agentId).label : undefined)), status: 'running' });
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
          const check = await checkWidgetRun(run, devUser, controller.signal);
          if (check.state === 'needs_you' && run.status !== 'needs_you') pendingRuns.update(devUser, run.id, { status: 'needs_you' });
          if (check.state === 'running' && run.status === 'needs_you') pendingRuns.update(devUser, run.id, { status: 'running' });
          if (check.state !== 'answered') continue;
          if (!check.widgetFileId) {
            // Agent trả lời mà không dựng thẻ: không soạn thêm bằng model khác — báo rõ, mở hội thoại để xem câu trả lời.
            pendingRuns.update(devUser, run.id, { status: 'no_card' });
            continue;
          }
          saving.current.add(run.id);
          pendingRuns.update(devUser, run.id, { status: 'saving' });
          if (run.widgetId) await workspace.rebuild(run.widgetId, check.widgetFileId, run.prompt);
          else await workspace.pin(check.widgetFileId, run.prompt);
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
  // Hội thoại có agent đang chờ chính mình trả lời / cấp quyền: luôn là việc cần làm, kể cả khi thông báo đã đọc.
  const asking = conversations.filter((item) => item.waiting_reason);
  const platformTitle = (ref: PlatformRef) => t(`intelligentWs.platform.${ref.split(':')[1]}`);

  const renderPlatform = (ref: PlatformRef, size: WidgetSize) => {
    switch (ref) {
      case 'platform:action':
        return <ActionWidget size={size} unread={unread} waiting={waiting} asking={asking} humanize={humanize}
          refLabel={(id) => refDisplay(id).label} onOpenNotification={onOpenNotificationTarget} onSelectTask={onSelectTask}
          onOpenConversation={onOpenConversation} />;
      case 'platform:overview':
        return <OverviewWidget size={size} tasks={tasks} refLabel={(id) => refDisplay(id).label} />;
      case 'platform:agents':
        return <AgentsWidget size={size} devUser={devUser} tasks={tasks} selectedAgentId={selectedAgentId} onSelectAgent={onSelectAgent} />;
      case 'platform:recent':
        return <RecentWidget size={size} conversations={conversations} refLabel={(id) => refDisplay(id).label} onOpen={onOpenConversation} />;
    }
  };

  const locale = i18n.language === 'en' ? 'en-US' : 'vi-VN';
  const today = new Date().toLocaleDateString(locale, { weekday: 'long', day: 'numeric', month: 'numeric', year: 'numeric' });

  const submitWork = (event: React.FormEvent) => {
    event.preventDefault();
    if (!prompt.trim() || sending) return;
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
        onSubmit={(event) => { event.preventDefault(); createWidget(widgetPrompt); }}>
        <label htmlFor="iw-prompt" className="flex items-center gap-1.5 text-xs font-semibold text-[var(--foreground)]">
          <MorphIcon icon={Sparkles} size={13} className="text-[var(--purple)]" />{t('intelligentWs.createTitle')}
        </label>
        <textarea id="iw-prompt" rows={2} value={widgetPrompt} onChange={(event) => setWidgetPrompt(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); createWidget(widgetPrompt); } }}
          placeholder={t('intelligentWs.createPlaceholder')}
          className="control w-full resize-none" />
        {orgMatch && (
          <div role="status" className="space-y-1 rounded-md bg-[var(--info-soft)] px-2.5 py-1.5 text-[11px] text-[var(--info)]">
            <p>{t('intelligentWs.orgMatch', { title: orgMatch.title })}</p>
            <button type="button" className="font-medium underline" onClick={() => { const value = orgMatch.prompt; setOrgMatch(null); void runAgent(value); }}>
              {t('intelligentWs.orgMatchAgent')}
            </button>
          </div>
        )}
        <div className="flex flex-wrap gap-1">
          {suggestions.map((suggestion) => (
            <button key={suggestion} type="button" onClick={() => createWidget(suggestion)}
              className="rounded-full border border-[var(--border)] bg-[var(--background)] px-2 py-0.5 text-left text-[11px] text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
              {suggestion}
            </button>
          ))}
        </div>
        {/* Tự cập nhật từ tool: phần làm sau — hiện để người xem biết hướng đi. */}
        <label className="flex cursor-not-allowed items-start gap-2 rounded-md border border-dashed border-[var(--border)] px-2 py-1.5 text-[11px] text-[var(--muted-foreground)]"
          title={t('intelligentWs.liveDataHint')}>
          <input type="checkbox" disabled className="mt-0.5" />
          <span className="min-w-0 flex-1">
            <span className="font-medium text-[var(--foreground)]">{t('intelligentWs.liveData')}</span>
            <span className="ml-1.5 rounded-full bg-[var(--purple-soft)] px-1.5 py-px text-[10px] font-medium text-[var(--purple)]">{t('intelligentWs.soon')}</span>
            <span className="mt-0.5 block">{t('intelligentWs.liveDataHint')}</span>
          </span>
        </label>
        {/* Panel phải hẹp (~320px): ô chọn agent một hàng riêng, giãn hết bề ngang; nút Tạo hàng dưới, căn phải. */}
        <div className="flex items-center gap-2 text-[11px] text-[var(--muted-foreground)]">
          <span className="flex-none">{t('intelligentWs.builder')}</span>
          <Dropdown size="sm" width="full" className="min-w-0 flex-1" aria-label={t('intelligentWs.builder')}
            value={builderAgentId} onChange={setBuilderChoice}
            options={agents.map((agent) => ({ value: agent.agent_id, label: agent.name }))} />
        </div>
        <div className="flex justify-end">
          <button type="submit" className="btn primary !h-7 gap-1 text-xs" disabled={!widgetPrompt.trim()}>
            <MorphIcon icon={Sparkles} size={12} />{t('intelligentWs.create')}
          </button>
        </div>
      </form>

      <LibrarySection title={t('intelligentWs.mine')} empty={t('intelligentWs.mineEmpty')}>
        {newRuns.map((run) => (
          <li key={run.id} className="flex items-center gap-2 rounded-lg border border-dashed border-[var(--border)] px-2.5 py-2">
            <MorphIcon icon={Sparkles} size={13} className="flex-none text-[var(--purple)]" />
            <div className="min-w-0 flex-1">
              <div className="truncate text-[13px] font-medium text-[var(--foreground)]">{run.prompt}</div>
              <div className="truncate text-[11px] text-[var(--muted-foreground)]">{t(`intelligentWs.runStatus.${run.status}`)}</div>
            </div>
          </li>
        ))}
        {widgets.map((widget) => (
          <LibraryItem key={widget.widget_id} title={widget.title} meta={widget.source.prompt ?? undefined} origin="user"
            shown={inPool.has(widget.ref)}
            onDragStart={(event) => onDragStart(event, { id: widget.ref, from: 'library' })} onDragEnd={onDragEnd}
            onToggle={() => (inPool.has(widget.ref) ? removeFromPool(widget.ref) : addToPool(widget.ref))}
            onDelete={() => deleteWidget(widget)} />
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
  const cells = useMemo(() => pool.filter((item) => widgetByRef.has(item.ref) || templateByRef.has(item.ref)
    || PLATFORM_REFS.includes(item.ref as PlatformRef)), [pool, widgetByRef, templateByRef]);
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
      <StoredCard key={`${ref}:${revision}:${stateEpoch[ref] ?? 0}`} devUser={devUser} widgetRef={ref} title={title}
        sha256={sha256} initialState={saved?.widget_version === revision ? saved.state : undefined}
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

        <section aria-label={t('intelligentWs.poolLabel')} aria-busy={workspace.loading} className="space-y-4">
          {/* Thẻ agent đang dựng: hàng riêng trên lưới (chưa có ô); dựng xong thì ghim vào góc trên trái của lưới. */}
          {newRuns.length > 0 && (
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
                    <WidgetRunState run={run} agent={refDisplay(run.agentId).label}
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
            {gridMeasured && <GridLayout className={`iw-grid${narrow ? ' iw-grid-narrow' : ''}`} width={gridWidth} layout={gridLayout}
              gridConfig={gridConfig} dragConfig={dragConfig} resizeConfig={resizeConfig} dropConfig={dropConfig}
              onDragStart={onGridDragStart} onDrag={onGridDrag} onDragStop={onGridDragStop}
              onResizeStop={onGridResizeStop} onDrop={onGridDrop}>
              {cells.map((item) => {
                const user = widgetByRef.get(item.ref);
                const org = templateByRef.get(item.ref);
                const platform = PLATFORM_REFS.includes(item.ref as PlatformRef) ? (item.ref as PlatformRef) : null;
                const rebuild = rebuilding.get(item.ref);
                const origin: WidgetOrigin = user ? 'user' : org ? 'org' : 'platform';
                const title = user?.title ?? org?.title ?? platformTitle(platform!);
                const subtitle = user
                  ? (user.source.prompt
                    ? t('intelligentWs.fromPrompt', { prompt: user.source.prompt, agent: refDisplay(user.source.agent_id ?? '').label })
                    : t('intelligentWs.createdBy', { agent: refDisplay(user.source.agent_id ?? '').label }))
                  : org?.description || undefined;
                return (
                  <div key={item.ref}>
                    <WidgetFrame id={item.ref} preset={presetOf(item)} title={title} origin={origin} subtitle={subtitle}
                      nodeRef={(element) => { if (element) nodes.current.set(item.ref, element); else nodes.current.delete(item.ref); }}
                      movable={!narrow} leaving={leaving.has(item.ref)} generating={Boolean(rebuild && isRunActive(rebuild))}
                      onResize={(size) => resize(item.ref, size)} onRemove={() => removeFromPool(item.ref)}
                      onRefresh={user && !rebuild ? () => void rebuildWidget(user) : undefined}>
                      {user ? (
                        <>
                          {rebuild && <WidgetRunState run={rebuild} agent={refDisplay(rebuild.agentId).label} compact
                            onOpen={rebuild.conversationId ? () => onOpenConversation(rebuild.conversationId!) : undefined}
                            onRetry={() => void retryRun(rebuild)} onCancel={() => void cancelRun(rebuild)}
                            onDismiss={() => pendingRuns.remove(devUser, rebuild.id)} />}
                          <div className="min-h-0 flex-1">{card(item.ref, user.title, user.html_sha256, user.revision)}</div>
                          <WidgetSource version={user.version}
                            onOpen={user.source.conversation_id ? () => onOpenConversation(user.source.conversation_id!) : undefined} />
                        </>
                      ) : org ? (
                        <>
                          <div className="min-h-0 flex-1">{card(item.ref, org.title, org.html_sha256, org.revision)}</div>
                          <p className="mt-3 flex flex-none items-center gap-1.5 border-t border-[var(--border)] pt-2 text-[11px] text-[var(--muted-foreground)]">
                            <MorphIcon icon={Building2} size={11} />{t('intelligentWs.orgSource')}
                          </p>
                        </>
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

          {!noAccess && <div
            className={`flex min-h-[88px] items-center justify-center rounded-xl border border-dashed text-xs transition ${
              drag?.from === 'library' && overEnd ? 'border-[var(--selected)] bg-[var(--selected-soft)] text-[var(--foreground)]' : 'border-[var(--border)] text-[var(--muted-foreground)]'
            }`}
            onDragOver={(event) => { if (drag?.from === 'library' && !narrow) { event.preventDefault(); setOverEnd(true); } }}
            onDragLeave={() => setOverEnd(false)}
            onDrop={dropAtEnd}
          >
            {workspace.loading ? t('intelligentWs.loading') : pool.length === 0 && newRuns.length === 0 ? t('intelligentWs.emptyPool') : t('intelligentWs.dropHere')}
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
          </div>
          <ChatComposer
            compact
            value={prompt}
            onChange={setPrompt}
            onSubmit={submitWork}
            ariaLabel={t('workspace.composerLabel')}
            placeholder={t('workspace.assignPlaceholder')}
            leading={<span className="flex h-7 w-7 flex-none items-center justify-center text-[var(--muted-foreground)]"><MorphIcon icon={MessageSquare} size={14} /></span>}
            trailing={
              <button type="submit" disabled={!prompt.trim() || sending} aria-label={sending ? t('workspace.sending') : t('workspace.send')}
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

/** Thẻ HTML đã lưu ở server: tải HTML theo version (`GET …/widgets/{ref}/content`) rồi render trong HtmlCard. */
function StoredCard({ devUser, widgetRef, title, sha256, initialState, onAction, onStateChange }: {
  devUser: string; widgetRef: string; title: string; sha256: string; initialState?: unknown;
  onAction?: (prompt: string) => void; onStateChange: (state: unknown) => void;
}) {
  const { t } = useTranslation();
  const { html, error } = useWidgetHtml(devUser, widgetRef, sha256);
  if (error) {
    return <p className="rounded-lg bg-[var(--red-soft)] px-3 py-2 text-xs text-[var(--red)]">{t('intelligentWs.cardFailed')} {workspaceErrorMessage(error)}</p>;
  }
  if (html === null) return <div aria-busy="true" className="iw-shimmer h-24 rounded-lg" />;
  // Lấp đầy ô lưới; nội dung dài hơn ô thì cuộn trong thẻ (không đổi cỡ ô theo `cai-card:height`).
  return <HtmlCard html={html} title={title} onAction={onAction} initialState={initialState} onStateChange={onStateChange} fill />;
}

/** Cỡ nhanh bằng ô vuông: nhỏ = 1 ô, vừa = 2 ô, lớn = 3 ô; `size` null khi ô đã kéo đổi cỡ tự do (không cỡ nào sáng). */
function SizePicker({ size, onChange }: { size: WidgetSize | null; onChange: (size: WidgetSize) => void }) {
  const { t } = useTranslation();
  return (
    <div className="mr-1 flex items-center gap-0.5 rounded-md border border-[var(--border)] p-0.5" role="group" aria-label={t('intelligentWs.sizeLabel')}>
      {SIZES.map(([value, squares]) => (
        <button key={value} type="button" aria-pressed={size === value} onClick={() => onChange(value)}
          aria-label={t(`intelligentWs.size.${value}`)} title={t(`intelligentWs.size.${value}`)}
          className={`flex h-5 items-center gap-[2px] rounded px-1 transition-colors ${
            size === value ? 'bg-[var(--foreground)] text-[var(--background)]' : 'text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]'
          }`}>
          {Array.from({ length: squares }, (_, index) => <span key={index} className="h-[7px] w-[7px] rounded-[2px] bg-current" />)}
        </button>
      ))}
    </div>
  );
}

const ORIGIN_BADGE: Record<WidgetOrigin, string> = {
  user: 'bg-[var(--purple-soft)] text-[var(--purple)]',
  org: 'bg-[var(--info-soft)] text-[var(--info)]',
  platform: 'bg-[var(--green-soft)] text-[var(--green)]',
};

function WidgetFrame({
  nodeRef, id, preset, title, subtitle, origin, movable, leaving, generating, children, onResize, onRemove, onRefresh,
}: {
  nodeRef: (element: HTMLElement | null) => void;
  id: string; preset: WidgetSize | null; title: string; subtitle?: string; origin: WidgetOrigin;
  /** Lưới đang cho kéo/đổi cỡ (màn rộng): hiện tay nắm. */
  movable: boolean; leaving: boolean; generating: boolean; children: React.ReactNode;
  onResize: (size: WidgetSize) => void; onRemove: () => void; onRefresh?: () => void;
}) {
  const { t } = useTranslation();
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
      <header className="flex flex-none items-start gap-2 px-4 pb-2 pt-3.5">
        {/* Tay nắm: chỉ kéo được widget từ đây; kéo bên trong widget (vd. agent trên sơ đồ) không kéo cả khung. */}
        {movable && (
          <span role="presentation" title={t('intelligentWs.dragHandle', { title })}
            className="iw-drag-handle -ml-1 mt-px flex h-5 w-5 flex-none cursor-grab items-center justify-center rounded text-[var(--muted-foreground)] opacity-50 hover:bg-[var(--secondary)] hover:opacity-100 active:cursor-grabbing group-hover:opacity-100">
            <MorphIcon icon={GripVertical} size={14} />
          </span>
        )}
        <div className="min-w-0 flex-1">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-[var(--foreground)]">
            <span className="truncate">{title}</span>
            {/* Widget platform đọc lại dữ liệu theo event SSE của workspace (mất stream thì poll): chấm xanh = số hiện tại. */}
            <span title={origin === 'platform' ? t('intelligentWs.liveHint') : undefined}
              className={`flex flex-none items-center gap-1 rounded-full px-1.5 py-px text-[10px] font-medium ${ORIGIN_BADGE[origin]}`}>
              {origin === 'platform' && <span className="iw-live-dot" aria-hidden />}
              {t(`intelligentWs.origin.${origin}`)}
              {origin === 'platform' && <span className="sr-only"> · {t('intelligentWs.live')}</span>}
            </span>
          </h2>
          {subtitle && <p className="truncate text-xs text-[var(--muted-foreground)]" title={subtitle}>{subtitle}</p>}
        </div>
        {/* Nút điều khiển nổi đè lên góc phải khi hover/focus, không giữ chỗ nên tiêu đề dùng được hết bề ngang lúc ẩn. */}
        <div className="pointer-events-none absolute right-3 top-3 flex items-center gap-0.5 rounded-lg bg-[var(--card)] py-0.5 pl-1.5 opacity-0 shadow-[-12px_0_12px_var(--card)] transition group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100">
          <SizePicker size={preset} onChange={onResize} />
          {onRefresh && (
            <button type="button" className="btn ghost !h-6 !w-6 !p-0" aria-label={t('intelligentWs.rerun')} title={t('intelligentWs.rerun')} onClick={onRefresh}>
              <MorphIcon icon={RefreshCw} size={12} />
            </button>
          )}
          <button type="button" className="btn ghost !h-6 !w-6 !p-0" aria-label={t('intelligentWs.hide')} title={t('intelligentWs.hide')} onClick={onRemove}>
            <MorphIcon icon={X} size={13} />
          </button>
        </div>
      </header>
      <div className="flex min-h-0 flex-1 flex-col px-4 pb-4">{children}</div>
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
              <span className="block text-[11px] text-[var(--muted-foreground)]">{t('intelligentWs.resetHint')}</span>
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
function WidgetRunState({ run, agent, onOpen, onRetry, onCancel, onDismiss, compact = false }: {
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
        <p className="rounded-lg bg-[var(--amber-soft)] px-3 py-2 text-xs text-[var(--amber)]">{t('intelligentWs.run.needsYou', { agent })}</p>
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

/** Dòng nguồn dưới thẻ cá nhân: ảnh chụp lúc dựng, version, mở hội thoại agent đã trả lời. */
function WidgetSource({ version, onOpen }: { version: number; onOpen?: () => void }) {
  const { t } = useTranslation();
  return (
    <p className="mt-3 flex flex-none flex-wrap items-center gap-x-2 gap-y-1 border-t border-[var(--border)] pt-2 text-[11px] text-[var(--muted-foreground)]">
      {/* Thẻ người dùng tạo là ảnh chụp lúc dựng; tự cập nhật từ tool là phần làm sau. */}
      <span>{t('intelligentWs.snapshot')}</span>
      {version > 1 && <span>{t('intelligentWs.version', { version })}</span>}
      <span className="rounded-full border border-dashed border-[var(--border)] px-1.5 py-px" title={t('intelligentWs.liveDataHint')}>
        {t('intelligentWs.liveDataSoon')}
      </span>
      {onOpen && <button type="button" className="font-medium link" onClick={onOpen}>{t('intelligentWs.run.source')}</button>}
    </p>
  );
}

function LibrarySection({ title, empty, children }: { title: string; empty?: string; children: React.ReactNode }) {
  const items = React.Children.toArray(children);
  return (
    <div className="space-y-1.5">
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">{title}</h3>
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
        <div className="truncate text-[13px] font-medium text-[var(--foreground)]">{title}</div>
        {meta && <div className="truncate text-[11px] text-[var(--muted-foreground)]" title={meta}>{meta}</div>}
      </div>
      {onDelete && (
        <button type="button" className="btn ghost !h-6 !w-6 !p-0 opacity-0 group-hover:opacity-100" aria-label={t('intelligentWs.delete')} onClick={onDelete}>
          <MorphIcon icon={Trash2} size={12} />
        </button>
      )}
      <button type="button" onClick={onToggle}
        className={`flex-none rounded-full px-2 py-0.5 text-[11px] font-medium ${shown ? 'bg-[var(--green-soft)] text-[var(--green)]' : 'border border-[var(--border)] text-[var(--foreground)]'}`}>
        {shown ? t('intelligentWs.shown') : (<span className="inline-flex items-center gap-0.5"><MorphIcon icon={Plus} size={11} />{t('intelligentWs.add')}</span>)}
      </button>
    </li>
  );
}
