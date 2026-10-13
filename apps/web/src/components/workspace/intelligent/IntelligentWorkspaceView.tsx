import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import {
  ArrowUp, Building2, Ellipsis, GripVertical, LayoutGrid, LibraryBig, MessageSquare, Plus, RefreshCw, RotateCcw, Sparkles, Trash2, X,
} from 'lucide';
import { asApiError, type UserWidgetView, type WorkspaceLayoutItem } from '../../../api/client';
import { useDirectory } from '../../../api/useDirectory';
import { ChatComposer } from '../../common/ChatComposer';
import { Dropdown } from '../../common/Dropdown';
import { Modal } from '../../common/Modal';
import { MorphIcon } from '../../common/MorphIcon';
import { useRefDisplay, useHumanizeRefs } from '../identityDisplay';
import type { WorkspaceViewProps } from '../WorkspaceView';
import { AgentsWidget } from './AgentsWidget';
import { ActionWidget, OverviewWidget, RecentWidget } from './PlatformWidgets';
import { HtmlCard } from './HtmlCard';
import { useWidgetLibrarySlot } from './librarySlot';
import { useWorkspace, useWidgetHtml, workspaceErrorMessage } from './useWorkspace';
import { abortWidgetRun, askAgain, checkWidgetRun, isRunActive, pendingRuns, startWidgetRun, usePendingRuns, type PendingRun } from './widgetRuns';
import { useAgentHierarchy } from '../../../api/useAgentHierarchy';
import { SIZE_CLASS, type WidgetOrigin, type WidgetSize } from './widgetSpec';
import { defaultLayout, matchTemplateCard, PLATFORM_REFS, tidyLayout, type PlatformRef } from './workspaceLayout';

/**
 * Workspace kiểu Intelligent UI (bản dựng thử; lưu ở server theo Spec 068).
 *
 * Workspace là một "pool" widget người dùng tự sắp: kéo widget từ thư viện (panel phải) vào để xem, kéo ra thư viện
 * (hoặc bấm ×) để ẩn, kéo bằng tay nắm để đổi chỗ, đổi cỡ. Thư viện có ba nguồn: widget platform làm sẵn (component của
 * core, dữ liệu sống của API), thẻ của tổ chức (khai trong Template) và thẻ người dùng nhờ agent dựng bằng prompt — HTML
 * tĩnh agent dựng bằng tool `widget_render`, render trong iframe sandbox (`HtmlCard`).
 *
 * Bố cục, thẻ và trạng thái thẻ (việc đã tick, bộ lọc…) lưu ở server theo người (`useWorkspace`): đổi máy hay trình duyệt
 * vẫn như cũ; hai tab cùng sửa thì tab lưu sau tự gộp. Việc agent đang dựng chỉ giữ trong bộ nhớ của trang (`widgetRuns`).
 *
 * Chuyển động: đổi chỗ/đổi cỡ dùng FLIP (đo vị trí trước và sau, animate phần chênh), widget bị ẩn thu nhỏ rồi mới rời
 * pool, widget mới phóng ra. Kéo gần mép trên/dưới thì vùng cuộn tự cuộn.
 */

const SIZES: [WidgetSize, number][] = [['s', 1], ['m', 2], ['l', 3]];

const MOVE_MS = 650;
const ENTER_MS = 560;
const LEAVE_MS = 420;
const EASE = 'cubic-bezier(0.16, 1, 0.3, 1)';
/** Vùng sát mép (px) bắt đầu tự cuộn khi kéo, và tốc độ tối đa (px mỗi khung hình). */
const SCROLL_ZONE = 120;
const SCROLL_MAX = 22;
/** Ô soạn giao việc dính đáy vùng cuộn; vùng tự cuộn dưới tính từ mép trên của nó. */
const COMPOSER_GUARD = 120;
const POLL_MS = 4000;

function reducedMotion() {
  return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
}

const DRAG_TYPE = 'application/x-cai-widget';

interface DragInfo { id: string; from: 'pool' | 'library' }

interface Box { x: number; y: number; w: number; h: number }

type DropSide = 'before' | 'after';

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
  const { agents } = useDirectory();
  const librarySlot = useWidgetLibrarySlot();

  const workspace = useWorkspace(devUser);
  const { layout: pool, widgets, templates, states, stateEpoch, changeLayout } = workspace;
  const runs = usePendingRuns(devUser);

  const [drag, setDrag] = useState<DragInfo | null>(null);
  /** Widget đang được "cầm" ở tay nắm: chỉ khi đó khung mới draggable (kéo bên trong widget không kéo cả khung). */
  const [armed, setArmed] = useState<string | null>(null);
  const [overId, setOverId] = useState<string | null>(null);
  /** Thả vào nửa trái widget = chèn trước nó, nửa phải = chèn sau nó. */
  const [overSide, setOverSide] = useState<DropSide>('before');
  const [overLibrary, setOverLibrary] = useState(false);
  const [leaving, setLeaving] = useState<Set<string>>(() => new Set());
  const [prompt, setPrompt] = useState('');
  const [widgetPrompt, setWidgetPrompt] = useState('');
  /** Prompt vừa khớp một thẻ của tổ chức (Q7): đã thêm thẻ đó; người dùng vẫn có thể nhờ agent dựng thẻ mới. */
  const [orgMatch, setOrgMatch] = useState<{ prompt: string; title: string } | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const inPool = useMemo(() => new Set(pool.map((item) => item.ref)), [pool]);
  const widgetByRef = useMemo(() => new Map(widgets.map((item) => [item.ref, item])), [widgets]);
  const templateByRef = useMemo(() => new Map(templates.map((item) => [item.ref, item])), [templates]);
  const rebuilding = useMemo(() => new Map(runs.filter((run) => run.widgetId).map((run) => [`user:${run.widgetId}`, run])), [runs]);
  const newRuns = runs.filter((run) => !run.widgetId);

  // ---------- FLIP: đo vị trí theo layout (offset*, không bị transform đang chạy làm sai), animate phần chênh ----------
  const nodes = useRef(new Map<string, HTMLElement>());
  const poolRef = useRef<HTMLElement>(null);
  const before = useRef<Map<string, Box> | null>(null);
  /** Bố cục đã vẽ xong gần nhất: mốc để animate khi pool đổi cỡ (thu/mở panel bên, widget đang dựng cao thêm). */
  const settled = useRef<Map<string, Box>>(new Map());
  const measure = () => {
    const boxes = new Map<string, Box>();
    nodes.current.forEach((element, id) => boxes.set(id, {
      x: element.offsetLeft, y: element.offsetTop, w: element.offsetWidth, h: element.offsetHeight,
    }));
    return boxes;
  };
  const takeSnapshot = () => { before.current = measure(); };
  const play = (previous: Map<string, Box>) => {
    if (reducedMotion()) return;
    const current = measure();
    current.forEach((next, id) => {
      const element = nodes.current.get(id);
      const prev = previous.get(id);
      if (!element) return;
      if (!prev) {
        element.animate([{ opacity: 0, transform: 'scale(0.88)' }, { opacity: 1, transform: 'none' }], { duration: ENTER_MS, easing: EASE });
        return;
      }
      const dx = prev.x - next.x;
      const dy = prev.y - next.y;
      // Chỉ thu/phóng khi bề ngang đổi (đổi cỡ, thu/mở panel); cao thêm vì nội dung thì chỉ trượt, không bóp chữ.
      const resized = Math.abs(prev.w - next.w) > 1;
      const sx = resized ? prev.w / Math.max(1, next.w) : 1;
      const sy = resized ? prev.h / Math.max(1, next.h) : 1;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1 && sx === 1 && sy === 1) return;
      element.animate([
        { transformOrigin: 'top left', transform: `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})` },
        { transformOrigin: 'top left', transform: 'none' },
      ], { duration: MOVE_MS, easing: EASE });
    });
  };
  const poolKey = `${newRuns.map((run) => run.id).join('|')}#${pool.map((item) => `${item.ref}:${item.size}`).join('|')}`;
  useLayoutEffect(() => {
    const previous = before.current;
    before.current = null;
    if (previous) play(previous);
    settled.current = measure();
  }, [poolKey]);
  // Pool đổi kích thước mà không do thao tác pool (thu/mở panel trái/phải, cửa sổ đổi cỡ, thẻ cao thêm khi tải xong).
  useEffect(() => {
    const element = poolRef.current;
    if (!element || typeof ResizeObserver !== 'function') return;
    const observer = new ResizeObserver(() => {
      if (before.current) return;
      play(settled.current);
      settled.current = measure();
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const changePool = (update: (current: WorkspaceLayoutItem[]) => WorkspaceLayoutItem[]) => {
    takeSnapshot();
    changeLayout(update);
  };
  const addToPool = (ref: string, beforeRef?: string | null, size: WidgetSize = 'm') => changePool((current) => {
    const existing = current.find((item) => item.ref === ref);
    const rest = current.filter((item) => item.ref !== ref);
    const entry = existing ?? { ref, size };
    const index = beforeRef ? rest.findIndex((item) => item.ref === beforeRef) : -1;
    return index >= 0 ? [...rest.slice(0, index), entry, ...rest.slice(index)] : [...rest, entry];
  });
  /** Ẩn widget: thu nhỏ và mờ dần, xong mới rời pool (các widget còn lại dồn chỗ bằng FLIP). */
  const removeFromPool = (ref: string, then?: () => void) => {
    const element = nodes.current.get(ref);
    const finish = () => {
      changePool((current) => current.filter((item) => item.ref !== ref));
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
  const resize = (ref: string, size: WidgetSize) => changePool((current) => current.map((item) => (item.ref === ref ? { ...item, size } : item)));
  /** Xoá thẻ khỏi thư viện (lưu trữ ở server — server cũng gỡ khỏi bố cục; ở đây gỡ ngay để UI đổi liền). */
  const deleteWidget = (widget: UserWidgetView) => {
    const archive = () => {
      workspace.archive(widget.widget_id).catch((cause) => setActionError(workspaceErrorMessage(asApiError(cause))));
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
    takeSnapshot();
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
    setActionError(null);
    // Q7: prompt nhắc đúng tên một thẻ của tổ chức → thêm thẻ đó (không cần agent dựng lại); vẫn nhờ agent được.
    const card = matchTemplateCard(value, templates);
    if (card) {
      if (!inPool.has(card.ref)) changePool((current) => [{ ref: card.ref, size: card.default_size }, ...current.filter((item) => item.ref !== card.ref)]);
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
      pendingRuns.update(devUser, id, { ...(await askAgain(conversationId, value, agentId, devUser)), status: 'running' });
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
      setActionError(t('intelligentWs.run.cancelFailed', { reason: errorText(cause) }));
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
        ...(await askAgain(run.conversationId, run.prompt, run.agentId, devUser)), status: 'running' });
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
          takeSnapshot();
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
  const onDragStart = (event: React.DragEvent, info: DragInfo) => {
    event.dataTransfer.setData(DRAG_TYPE, JSON.stringify(info));
    event.dataTransfer.setData('text/plain', info.id);
    event.dataTransfer.effectAllowed = 'move';
    setDrag(info);
  };
  const onDragEnd = () => {
    setDrag(null); setArmed(null); setOverId(null); setOverLibrary(false);
    stopAutoScroll();
  };
  const readDrag = (event: React.DragEvent): DragInfo | null => {
    try { return JSON.parse(event.dataTransfer.getData(DRAG_TYPE)) as DragInfo; } catch { return drag; }
  };
  const sideOf = (event: React.DragEvent): DropSide => {
    const rect = event.currentTarget.getBoundingClientRect();
    return event.clientX > rect.left + rect.width / 2 ? 'after' : 'before';
  };
  /** Thả lên widget `targetId` (null = ô cuối): chèn trước hoặc sau nó tùy nửa đang trỏ. */
  const dropOnPool = (event: React.DragEvent, targetId: string | null) => {
    event.preventDefault();
    event.stopPropagation();
    const info = readDrag(event);
    if (info && info.id !== targetId) {
      let beforeId = targetId;
      if (targetId && sideOf(event) === 'after') {
        // "Sau target" = "trước widget kế tiếp" (bỏ qua chính widget đang kéo); target cuối thì thêm vào cuối.
        const rest = pool.filter((item) => item.ref !== info.id);
        beforeId = rest[rest.findIndex((item) => item.ref === targetId) + 1]?.ref ?? null;
      }
      addToPool(info.id, beforeId, templateByRef.get(info.id)?.default_size ?? 'm');
    }
    onDragEnd();
  };
  const dropOnLibrary = (event: React.DragEvent) => {
    event.preventDefault();
    const info = readDrag(event);
    if (info?.from === 'pool') removeFromPool(info.id);
    onDragEnd();
  };

  // ---------- dữ liệu widget platform ----------
  const unread = notifications.filter((item) => !item.read_at);
  const waiting = tasks.filter((task) => task.status === 'waiting');
  const platformTitle = (ref: PlatformRef) => t(`intelligentWs.platform.${ref.split(':')[1]}`);

  const renderPlatform = (ref: PlatformRef, size: WidgetSize) => {
    switch (ref) {
      case 'platform:action':
        return <ActionWidget size={size} unread={unread} waiting={waiting} humanize={humanize} refLabel={(id) => refDisplay(id).label}
          onOpenNotification={onOpenNotificationTarget} onSelectTask={onSelectTask} />;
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
    : workspace.notice ? t(`intelligentWs.notice.${workspace.notice}`) : actionError;

  const library = (
    <div
      className={`-m-2 min-h-full space-y-4 rounded-xl p-2 transition-colors ${overLibrary && drag?.from === 'pool' ? 'bg-[var(--red-soft)] ring-2 ring-[var(--red)]/30' : ''}`}
      onDragOver={(event) => { if (drag?.from === 'pool') { event.preventDefault(); setOverLibrary(true); } }}
      onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOverLibrary(false); }}
      onDrop={dropOnLibrary}
    >
      {drag?.from === 'pool' && <p className="text-xs font-medium text-[var(--red)]">{t('intelligentWs.dropToHide')}</p>}

      <form className="space-y-2 rounded-lg bg-[var(--secondary)] p-3"
        onSubmit={(event) => { event.preventDefault(); createWidget(widgetPrompt); }}>
        <label htmlFor="iw-prompt" className="flex items-center gap-1.5 text-xs font-semibold text-[var(--foreground)]">
          <MorphIcon icon={Sparkles} size={13} className="text-[var(--purple)]" />{t('intelligentWs.createTitle')}
        </label>
        <textarea id="iw-prompt" rows={2} value={widgetPrompt} onChange={(event) => setWidgetPrompt(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); createWidget(widgetPrompt); } }}
          placeholder={t('intelligentWs.createPlaceholder')}
          className="w-full resize-none rounded-md border border-[var(--border)] bg-[var(--background)] px-2.5 py-2 text-[13px] text-[var(--foreground)] outline-none focus:border-[var(--ring)]" />
        {orgMatch && (
          <div role="status" className="space-y-1 rounded-md bg-[var(--blue-soft)] px-2.5 py-1.5 text-[11px] text-[var(--blue)]">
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
            onToggle={() => (inPool.has(widget.ref) ? removeFromPool(widget.ref) : addToPool(widget.ref, pool[0]?.ref))}
            onDelete={() => deleteWidget(widget)} />
        ))}
      </LibrarySection>
      {templates.length > 0 && (
        <LibrarySection title={t('intelligentWs.orgSection')}>
          {templates.map((card) => (
            <LibraryItem key={card.ref} title={card.title} meta={card.description || undefined} origin="org"
              shown={inPool.has(card.ref)}
              onDragStart={(event) => onDragStart(event, { id: card.ref, from: 'library' })} onDragEnd={onDragEnd}
              onToggle={() => (inPool.has(card.ref) ? removeFromPool(card.ref) : addToPool(card.ref, pool[0]?.ref, card.default_size))} />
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

  const frameProps = (ref: string) => ({
    nodeRef: (element: HTMLElement | null) => { if (element) nodes.current.set(ref, element); else nodes.current.delete(ref); },
    id: ref,
    draggable: armed === ref,
    dragging: drag?.id === ref,
    leaving: leaving.has(ref),
    dropTarget: overId === ref && drag?.id !== ref ? overSide : null,
    onArm: () => setArmed(ref),
    onDisarm: () => setArmed((value) => (value === ref && !drag ? null : value)),
    onDragStart: (event: React.DragEvent) => onDragStart(event, { id: ref, from: 'pool' }),
    onDragEnd,
    onDragOver: (event: React.DragEvent) => { if (drag) { event.preventDefault(); setOverId(ref); setOverSide(sideOf(event)); } },
    onDragLeave: () => setOverId((value) => (value === ref ? null : value)),
    onDrop: (event: React.DragEvent) => dropOnPool(event, ref),
  });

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
    <div ref={scroller} className="flex h-full flex-col overflow-y-auto bg-[var(--background)] px-4 pt-6 sm:px-6"
      onDragOver={(event) => { if (drag) autoScroll(event.clientY); }}
      onDrop={stopAutoScroll}>
      <div className="mx-auto w-full max-w-6xl flex-1 space-y-4">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-xs capitalize text-[var(--muted-foreground)]">{today}</p>
            <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight text-[var(--foreground)]">
              {t('workspace.greeting', { name: userName })}
              <span className="rounded-full bg-[var(--purple-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--purple)]">
                {t('intelligentWs.prototype')}
              </span>
            </h1>
            <p className="mt-0.5 text-xs text-[var(--muted-foreground)]">{t('intelligentWs.subtitle')}</p>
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

        {workspace.error && (
          <div role="alert" className="flex items-center gap-2 rounded-lg bg-[var(--red-soft)] px-3 py-2 text-xs text-[var(--red)]">
            <span className="flex-1">{t('intelligentWs.loadFailed')} {workspaceErrorMessage(workspace.error)}</span>
            <button type="button" className="btn ghost !h-6 text-xs" onClick={workspace.reload}>{t('intelligentWs.run.retry')}</button>
          </div>
        )}
        {saveMessage && (
          <div role="status" className="flex items-center gap-2 rounded-lg bg-[var(--amber-soft)] px-3 py-2 text-xs text-[var(--amber)]">
            <span className="flex-1">{saveMessage}</span>
            <button type="button" className="btn ghost !h-6 !w-6 !p-0" aria-label={t('intelligentWs.dismiss')}
              onClick={() => { workspace.clearMessages(); setActionError(null); }}>
              <MorphIcon icon={X} size={12} />
            </button>
          </div>
        )}

        {/* Pool: lưới 12 cột; thả lên nửa trái/phải một widget = chèn trước/sau nó, thả vào ô cuối = thêm vào cuối. */}
        <section ref={poolRef} aria-label={t('intelligentWs.poolLabel')} aria-busy={workspace.loading} className="relative grid grid-cols-12 gap-4"
          onDragOver={(event) => { if (drag) event.preventDefault(); }}
          onDrop={(event) => dropOnPool(event, null)}>
          {newRuns.map((run) => (
            <section key={run.id} ref={(element) => { if (element) nodes.current.set(run.id, element); else nodes.current.delete(run.id); }}
              aria-label={run.prompt} className={`iw-generating relative min-w-0 self-start rounded-xl border border-[var(--border)] bg-[var(--card)] ${SIZE_CLASS.m}`}>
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
          {pool.map((item) => {
            const user = widgetByRef.get(item.ref);
            const org = templateByRef.get(item.ref);
            const platform = PLATFORM_REFS.includes(item.ref as PlatformRef) ? (item.ref as PlatformRef) : null;
            if (!user && !org && !platform) return null;
            const rebuild = rebuilding.get(item.ref);
            const origin: WidgetOrigin = user ? 'user' : org ? 'org' : 'platform';
            const title = user?.title ?? org?.title ?? platformTitle(platform!);
            const subtitle = user
              ? (user.source.prompt
                ? t('intelligentWs.fromPrompt', { prompt: user.source.prompt, agent: refDisplay(user.source.agent_id ?? '').label })
                : t('intelligentWs.createdBy', { agent: refDisplay(user.source.agent_id ?? '').label }))
              : org?.description || undefined;
            return (
              <WidgetFrame key={item.ref} {...frameProps(item.ref)} size={item.size} title={title} origin={origin}
                subtitle={subtitle} generating={Boolean(rebuild && isRunActive(rebuild))}
                onResize={(size) => resize(item.ref, size)} onRemove={() => removeFromPool(item.ref)}
                onRefresh={user && !rebuild ? () => void rebuildWidget(user) : undefined}>
                {user ? (
                  <>
                    {rebuild && <WidgetRunState run={rebuild} agent={refDisplay(rebuild.agentId).label} compact
                      onOpen={rebuild.conversationId ? () => onOpenConversation(rebuild.conversationId!) : undefined}
                      onRetry={() => void retryRun(rebuild)} onCancel={() => void cancelRun(rebuild)}
                      onDismiss={() => pendingRuns.remove(devUser, rebuild.id)} />}
                    {card(item.ref, user.title, user.html_sha256, user.revision)}
                    <WidgetSource version={user.version}
                      onOpen={user.source.conversation_id ? () => onOpenConversation(user.source.conversation_id!) : undefined} />
                  </>
                ) : org ? (
                  <>
                    {card(item.ref, org.title, org.html_sha256, org.revision)}
                    <p className="mt-3 flex items-center gap-1.5 border-t border-[var(--border)] pt-2 text-[11px] text-[var(--muted-foreground)]">
                      <MorphIcon icon={Building2} size={11} />{t('intelligentWs.orgSource')}
                    </p>
                  </>
                ) : renderPlatform(platform!, item.size)}
              </WidgetFrame>
            );
          })}
          <div
            className={`col-span-12 flex min-h-[88px] items-center justify-center rounded-xl border border-dashed text-xs transition ${
              drag && overId === '__end' ? 'border-[var(--blue)] bg-[var(--blue-soft)] text-[var(--blue)]' : 'border-[var(--border)] text-[var(--muted-foreground)]'
            }`}
            onDragOver={(event) => { if (drag) { event.preventDefault(); setOverId('__end'); } }}
            onDragLeave={() => setOverId((value) => (value === '__end' ? null : value))}
            onDrop={(event) => dropOnPool(event, null)}
          >
            {workspace.loading ? t('intelligentWs.loading') : pool.length === 0 && newRuns.length === 0 ? t('intelligentWs.emptyPool') : t('intelligentWs.dropHere')}
          </div>
        </section>
      </div>

      {/* Render vào panel phải khi khung thư viện còn trên màn (kể cả lúc đang trượt ra). */}
      {librarySlot && createPortal(library, librarySlot)}

      {/* Giao việc: giữ như workspace cũ. */}
      <section aria-label={t('workspace.send')} className="sticky bottom-0 z-20 -mx-4 mt-5 border-t border-[var(--border)] bg-[var(--background)] px-4 pb-4 pt-3 sm:-mx-6 sm:px-6">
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
      </section>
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
  return <HtmlCard html={html} title={title} onAction={onAction} initialState={initialState} onStateChange={onStateChange} />;
}

/** Chọn cỡ bằng ô vuông: nhỏ = 1 ô, vừa = 2 ô, lớn = 3 ô. */
function SizePicker({ size, onChange }: { size: WidgetSize; onChange: (size: WidgetSize) => void }) {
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
  org: 'bg-[var(--blue-soft)] text-[var(--blue)]',
  platform: 'bg-[var(--green-soft)] text-[var(--green)]',
};

function WidgetFrame({
  nodeRef, id, size, title, subtitle, origin, draggable, dragging, leaving, dropTarget, generating, children,
  onArm, onDisarm, onDragStart, onDragEnd, onDragOver, onDragLeave, onDrop, onResize, onRemove, onRefresh,
}: {
  nodeRef: (element: HTMLElement | null) => void;
  id: string; size: WidgetSize; title: string; subtitle?: string; origin: WidgetOrigin;
  draggable: boolean; dragging: boolean; leaving: boolean; dropTarget: DropSide | null; generating: boolean; children: React.ReactNode;
  onArm: () => void; onDisarm: () => void;
  onDragStart: (event: React.DragEvent) => void; onDragEnd: () => void;
  onDragOver: (event: React.DragEvent) => void; onDragLeave: () => void; onDrop: (event: React.DragEvent) => void;
  onResize: (size: WidgetSize) => void; onRemove: () => void; onRefresh?: () => void;
}) {
  const { t } = useTranslation();
  return (
    <section
      ref={nodeRef}
      aria-label={title}
      data-widget-id={id}
      draggable={draggable}
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
      // self-start: mỗi widget cao theo nội dung, không bị lưới kéo cao bằng widget cao nhất cùng hàng.
      className={`group relative min-w-0 self-start rounded-xl border bg-[var(--card)] transition-[opacity,border-color,box-shadow] ${SIZE_CLASS[size]} ${
        dragging ? 'opacity-40' : ''
      } ${leaving ? 'pointer-events-none' : ''} ${
        dropTarget ? 'border-[var(--blue)] ring-2 ring-[var(--blue)]/25' : 'border-[var(--border)]'
      } ${generating ? 'iw-generating' : ''}`}
    >
      {dropTarget && <span className={`absolute top-3 bottom-3 w-1 rounded-full bg-[var(--blue)] ${dropTarget === 'after' ? '-right-2.5' : '-left-2.5'}`} aria-hidden />}
      <header className="flex items-start gap-2 px-4 pb-2 pt-3.5">
        {/* Tay nắm: chỉ kéo được widget từ đây; kéo bên trong widget (vd. agent trên sơ đồ) không kéo cả khung. */}
        <span role="presentation" title={t('intelligentWs.dragHandle', { title })}
          onPointerDown={onArm} onPointerUp={onDisarm}
          className="-ml-1 mt-px flex h-5 w-5 flex-none cursor-grab items-center justify-center rounded text-[var(--muted-foreground)] opacity-50 hover:bg-[var(--secondary)] hover:opacity-100 active:cursor-grabbing group-hover:opacity-100">
          <MorphIcon icon={GripVertical} size={14} />
        </span>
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
          <SizePicker size={size} onChange={onResize} />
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
      <div className="px-4 pb-4">{children}</div>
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
      <div className={`space-y-2 ${compact ? 'mb-3' : ''}`}>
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
      <div className={`space-y-2 ${compact ? 'mb-3' : ''}`}>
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
      {onOpen && <> · <button type="button" className="font-medium text-[var(--blue)] hover:underline" onClick={onOpen}>{t('intelligentWs.run.watch')}</button></>}
      {run.status !== 'saving' && cancel && <> · {cancel}</>}
    </p>
  );
  if (compact) return <div className="mb-3" aria-busy="true">{status}</div>;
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
    <p className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-[var(--border)] pt-2 text-[11px] text-[var(--muted-foreground)]">
      {/* Thẻ người dùng tạo là ảnh chụp lúc dựng; tự cập nhật từ tool là phần làm sau. */}
      <span>{t('intelligentWs.snapshot')}</span>
      {version > 1 && <span>{t('intelligentWs.version', { version })}</span>}
      <span className="rounded-full border border-dashed border-[var(--border)] px-1.5 py-px" title={t('intelligentWs.liveDataHint')}>
        {t('intelligentWs.liveDataSoon')}
      </span>
      {onOpen && <button type="button" className="font-medium text-[var(--blue)] hover:underline" onClick={onOpen}>{t('intelligentWs.run.source')}</button>}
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
  org: { icon: Building2, className: 'flex-none text-[var(--blue)]' },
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
