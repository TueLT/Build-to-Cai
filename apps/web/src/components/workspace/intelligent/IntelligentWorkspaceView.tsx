import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import {
  ArrowUp, GripVertical, LibraryBig, MessageSquare, Plus, RefreshCw, Sparkles, Trash2, X,
} from 'lucide';
import { useDirectory } from '../../../api/useDirectory';
import { ChatComposer } from '../../common/ChatComposer';
import { Dropdown } from '../../common/Dropdown';
import { MorphIcon } from '../../common/MorphIcon';
import { useRefDisplay, useHumanizeRefs } from '../identityDisplay';
import type { WorkspaceViewProps } from '../WorkspaceView';
import { AgentsWidget } from './AgentsWidget';
import { ActionWidget, OverviewWidget, RecentWidget } from './PlatformWidgets';
import { WidgetBody } from './WidgetBlocks';
import { useWidgetLibrarySlot } from './librarySlot';
import { PROMPT_SUGGESTIONS, sampleWidgetFor } from './prototypeSamples';
import { SIZE_CLASS, type PoolItem, type UserWidget, type WidgetSize } from './widgetSpec';

/**
 * Workspace kiểu Intelligent UI (bản dựng thử, nhánh feat/intelligent-workspace).
 *
 * Workspace là một "pool" widget người dùng tự sắp: kéo widget từ thư viện (panel phải) vào để xem, kéo ra thư viện
 * (hoặc bấm ×) để ẩn, kéo bằng tay nắm để đổi chỗ, đổi cỡ. Thư viện có hai nguồn: widget platform làm sẵn (dữ liệu thật
 * của API) và widget người dùng tự prompt ra — spec khối (`WidgetBlock[]`) vẽ bằng thư viện khối của web, hiện dần như
 * đang stream.
 *
 * Chuyển động: đổi chỗ/đổi cỡ dùng FLIP (đo vị trí trước và sau, animate phần chênh), widget bị ẩn thu nhỏ rồi mới rời
 * pool, widget mới phóng ra. Kéo gần mép trên/dưới thì vùng cuộn tự cuộn.
 *
 * Giới hạn bản thử: chưa có API sinh widget (dùng spec mẫu trong `prototypeSamples.ts`), bố cục và widget lưu ở
 * localStorage theo người dùng, chưa làm mới dữ liệu theo lịch.
 */

type PlatformId = 'platform:action' | 'platform:overview' | 'platform:agents' | 'platform:recent';

const PLATFORM_IDS: PlatformId[] = ['platform:action', 'platform:overview', 'platform:agents', 'platform:recent'];

const DEFAULT_POOL: PoolItem[] = [
  { id: 'platform:action', size: 'm' },
  { id: 'platform:overview', size: 'm' },
  { id: 'platform:agents', size: 'l' },
];

const SIZES: [WidgetSize, number][] = [['s', 1], ['m', 2], ['l', 3]];

const STORAGE_PREFIX = 'cai.intelligentWorkspace.v1:';
const THINK_MS = 900;
const BLOCK_MS = 520;
const MOVE_MS = 650;
const ENTER_MS = 560;
const LEAVE_MS = 420;
const EASE = 'cubic-bezier(0.16, 1, 0.3, 1)';
/** Vùng sát mép (px) bắt đầu tự cuộn khi kéo, và tốc độ tối đa (px mỗi khung hình). */
const SCROLL_ZONE = 120;
const SCROLL_MAX = 22;
/** Ô soạn giao việc dính đáy vùng cuộn; vùng tự cuộn dưới tính từ mép trên của nó. */
const COMPOSER_GUARD = 120;

interface Stored {
  pool: PoolItem[];
  widgets: UserWidget[];
}

function loadStored(devUser: string): Stored {
  try {
    const raw = window.localStorage.getItem(STORAGE_PREFIX + devUser);
    if (raw) {
      const parsed = JSON.parse(raw) as Stored;
      if (Array.isArray(parsed.pool) && Array.isArray(parsed.widgets)) return parsed;
    }
  } catch { /* bố cục chỉ là tiện ích theo trình duyệt */ }
  return { pool: DEFAULT_POOL, widgets: [] };
}

function saveStored(devUser: string, value: Stored) {
  try { window.localStorage.setItem(STORAGE_PREFIX + devUser, JSON.stringify(value)); } catch { /* bỏ qua */ }
}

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

  const [stored, setStored] = useState<Stored>(() => loadStored(devUser));
  useEffect(() => setStored(loadStored(devUser)), [devUser]);
  useEffect(() => saveStored(devUser, stored), [devUser, stored]);
  const { pool, widgets } = stored;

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
  /** id widget đang dựng → số khối đã hiện (-1: đang "nghĩ", chưa có khối nào). */
  const [streaming, setStreaming] = useState<Record<string, number>>({});
  const timers = useRef<number[]>([]);
  useEffect(() => () => timers.current.forEach((id) => window.clearTimeout(id)), []);

  const inPool = useMemo(() => new Set(pool.map((item) => item.id)), [pool]);
  const widgetById = useMemo(() => new Map(widgets.map((item) => [item.id, item])), [widgets]);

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
  useLayoutEffect(() => {
    const previous = before.current;
    before.current = null;
    if (previous) play(previous);
    settled.current = measure();
  }, [pool]);
  // Pool đổi kích thước mà không do thao tác pool (thu/mở panel trái/phải, cửa sổ đổi cỡ, widget cao thêm khi stream).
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

  const changePool = (update: (current: PoolItem[]) => PoolItem[]) => {
    takeSnapshot();
    setStored((value) => ({ ...value, pool: update(value.pool) }));
  };
  const addToPool = (id: string, beforeId?: string | null, size: WidgetSize = 'm') => changePool((current) => {
    const existing = current.find((item) => item.id === id);
    const rest = current.filter((item) => item.id !== id);
    const entry = existing ?? { id, size };
    const index = beforeId ? rest.findIndex((item) => item.id === beforeId) : -1;
    return index >= 0 ? [...rest.slice(0, index), entry, ...rest.slice(index)] : [...rest, entry];
  });
  /** Ẩn widget: thu nhỏ và mờ dần, xong mới rời pool (các widget còn lại dồn chỗ bằng FLIP). */
  const removeFromPool = (id: string, then?: () => void) => {
    const element = nodes.current.get(id);
    const finish = () => {
      changePool((current) => current.filter((item) => item.id !== id));
      setLeaving((value) => { const next = new Set(value); next.delete(id); return next; });
      then?.();
    };
    if (!element || reducedMotion()) { finish(); return; }
    setLeaving((value) => new Set(value).add(id));
    const animation = element.animate(
      [{ opacity: 1, transform: 'scale(1)' }, { opacity: 0, transform: 'scale(0.6)' }],
      { duration: LEAVE_MS, easing: 'cubic-bezier(0.4, 0, 1, 1)', fill: 'forwards' },
    );
    animation.onfinish = finish;
  };
  const resize = (id: string, size: WidgetSize) => changePool((current) => current.map((item) => (item.id === id ? { ...item, size } : item)));
  const deleteWidget = (id: string) => {
    const drop = () => setStored((value) => ({ ...value, widgets: value.widgets.filter((item) => item.id !== id) }));
    if (inPool.has(id)) removeFromPool(id, drop); else drop();
  };

  // ---------- dựng widget từ prompt (bản thử: spec mẫu, hiện dần từng khối) ----------
  const stream = (id: string, total: number) => {
    setStreaming((value) => ({ ...value, [id]: -1 }));
    const start = window.setTimeout(() => {
      for (let i = 0; i < total; i++) {
        const timer = window.setTimeout(() => {
          setStreaming((value) => {
            const next = { ...value, [id]: i + 1 };
            if (i + 1 >= total) delete next[id];
            return next;
          });
        }, i * BLOCK_MS);
        timers.current.push(timer);
      }
    }, THINK_MS);
    timers.current.push(start);
  };

  const createWidget = (text: string) => {
    const value = text.trim();
    if (!value) return;
    const sample = sampleWidgetFor(value);
    const id = `user:${Date.now().toString(36)}`;
    const widget: UserWidget = {
      id, title: sample.title, prompt: value, agentId: targetAgentId, blocks: sample.blocks,
      createdAt: new Date().toISOString(),
    };
    takeSnapshot();
    setStored((current) => ({ widgets: [widget, ...current.widgets], pool: [{ id, size: 'm' }, ...current.pool] }));
    setWidgetPrompt('');
    stream(id, sample.blocks.length);
    scroller.current?.scrollTo({ top: 0, behavior: reducedMotion() ? 'auto' : 'smooth' });
  };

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
        const rest = pool.filter((item) => item.id !== info.id);
        beforeId = rest[rest.findIndex((item) => item.id === targetId) + 1]?.id ?? null;
      }
      addToPool(info.id, beforeId);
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
  const platformTitle = (id: PlatformId) => t(`intelligentWs.platform.${id.split(':')[1]}`);
  const titleOf = (id: string) => (id.startsWith('platform:') ? platformTitle(id as PlatformId) : widgetById.get(id)?.title ?? id);

  const renderPlatform = (id: PlatformId, size: WidgetSize) => {
    switch (id) {
      case 'platform:action':
        return <ActionWidget size={size} unread={unread} waiting={waiting} humanize={humanize} refLabel={(ref) => refDisplay(ref).label}
          onOpenNotification={onOpenNotificationTarget} onSelectTask={onSelectTask} />;
      case 'platform:overview':
        return <OverviewWidget size={size} tasks={tasks} refLabel={(ref) => refDisplay(ref).label} />;
      case 'platform:agents':
        return <AgentsWidget size={size} devUser={devUser} tasks={tasks} selectedAgentId={selectedAgentId} onSelectAgent={onSelectAgent} />;
      case 'platform:recent':
        return <RecentWidget size={size} conversations={conversations} refLabel={(ref) => refDisplay(ref).label} onOpen={onOpenConversation} />;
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
        <div className="flex flex-wrap gap-1">
          {PROMPT_SUGGESTIONS.map((suggestion) => (
            <button key={suggestion} type="button" onClick={() => createWidget(suggestion)}
              className="rounded-full border border-[var(--border)] bg-[var(--background)] px-2 py-0.5 text-left text-[11px] text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
              {suggestion}
            </button>
          ))}
        </div>
        <div className="flex items-center justify-between gap-2 text-[11px] text-[var(--muted-foreground)]">
          <span className="min-w-0 truncate">{t('intelligentWs.createdBy', { agent: refDisplay(targetAgentId).label })}</span>
          <button type="submit" className="btn primary !h-7 flex-none gap-1 text-xs" disabled={!widgetPrompt.trim()}>
            <MorphIcon icon={Sparkles} size={12} />{t('intelligentWs.create')}
          </button>
        </div>
      </form>

      <LibrarySection title={t('intelligentWs.mine')} empty={t('intelligentWs.mineEmpty')}>
        {widgets.map((widget) => (
          <LibraryItem key={widget.id} title={widget.title} meta={widget.prompt} origin="user" shown={inPool.has(widget.id)}
            onDragStart={(event) => onDragStart(event, { id: widget.id, from: 'library' })} onDragEnd={onDragEnd}
            onToggle={() => (inPool.has(widget.id) ? removeFromPool(widget.id) : addToPool(widget.id))}
            onDelete={() => deleteWidget(widget.id)} />
        ))}
      </LibrarySection>
      <LibrarySection title={t('intelligentWs.platformSection')}>
        {PLATFORM_IDS.map((id) => (
          <LibraryItem key={id} title={platformTitle(id)} meta={t(`intelligentWs.platformHint.${id.split(':')[1]}`)} origin="platform"
            shown={inPool.has(id)}
            onDragStart={(event) => onDragStart(event, { id, from: 'library' })} onDragEnd={onDragEnd}
            onToggle={() => (inPool.has(id) ? removeFromPool(id) : addToPool(id))} />
        ))}
      </LibrarySection>
    </div>
  );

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
            <button type="button" className="btn ghost !h-8 text-xs" onClick={() => changePool(() => DEFAULT_POOL)}>
              {t('intelligentWs.resetLayout')}
            </button>
            <button type="button" aria-pressed={libraryOpen} className={`btn !h-8 gap-1.5 text-xs ${libraryOpen ? 'primary' : ''}`}
              onClick={onToggleLibrary}>
              <MorphIcon icon={LibraryBig} size={14} />{t('intelligentWs.library')}
            </button>
          </div>
        </header>

        {/* Pool: lưới 12 cột; thả lên nửa trái/phải một widget = chèn trước/sau nó, thả vào ô cuối = thêm vào cuối. */}
        <section ref={poolRef} aria-label={t('intelligentWs.poolLabel')} className="relative grid grid-cols-12 gap-4"
          onDragOver={(event) => { if (drag) event.preventDefault(); }}
          onDrop={(event) => dropOnPool(event, null)}>
          {pool.map((item) => {
            const user = widgetById.get(item.id);
            if (item.id.startsWith('platform:') ? !PLATFORM_IDS.includes(item.id as PlatformId) : !user) return null;
            const shown = streaming[item.id];
            const isStreaming = shown !== undefined;
            return (
              <WidgetFrame
                key={item.id}
                nodeRef={(element) => { if (element) nodes.current.set(item.id, element); else nodes.current.delete(item.id); }}
                id={item.id}
                size={item.size}
                title={titleOf(item.id)}
                origin={user ? 'user' : 'platform'}
                subtitle={user ? t('intelligentWs.fromPrompt', { prompt: user.prompt, agent: refDisplay(user.agentId).label }) : undefined}
                draggable={armed === item.id}
                dragging={drag?.id === item.id}
                leaving={leaving.has(item.id)}
                dropTarget={overId === item.id && drag?.id !== item.id ? overSide : null}
                generating={isStreaming}
                onArm={() => setArmed(item.id)}
                onDisarm={() => setArmed((value) => (value === item.id && !drag ? null : value))}
                onDragStart={(event) => onDragStart(event, { id: item.id, from: 'pool' })}
                onDragEnd={onDragEnd}
                onDragOver={(event) => { if (drag) { event.preventDefault(); setOverId(item.id); setOverSide(sideOf(event)); } }}
                onDragLeave={() => setOverId((value) => (value === item.id ? null : value))}
                onDrop={(event) => dropOnPool(event, item.id)}
                onResize={(size) => resize(item.id, size)}
                onRemove={() => removeFromPool(item.id)}
                onRefresh={user ? () => stream(item.id, user.blocks.length) : undefined}
              >
                {user ? (
                  shown === -1 ? <Thinking agent={refDisplay(user.agentId).label} /> : (
                    <WidgetBody blocks={isStreaming ? user.blocks.slice(0, shown) : user.blocks}
                      onAction={sending ? undefined : onAssignWork} />
                  )
                ) : renderPlatform(item.id as PlatformId, item.size)}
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
            {pool.length === 0 ? t('intelligentWs.emptyPool') : t('intelligentWs.dropHere')}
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

function WidgetFrame({
  nodeRef, id, size, title, subtitle, origin, draggable, dragging, leaving, dropTarget, generating, children,
  onArm, onDisarm, onDragStart, onDragEnd, onDragOver, onDragLeave, onDrop, onResize, onRemove, onRefresh,
}: {
  nodeRef: (element: HTMLElement | null) => void;
  id: string; size: WidgetSize; title: string; subtitle?: string; origin: 'platform' | 'user';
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
            <span className={`flex-none rounded-full px-1.5 py-px text-[10px] font-medium ${
              origin === 'user' ? 'bg-[var(--purple-soft)] text-[var(--purple)]' : 'bg-[var(--secondary)] text-[var(--muted-foreground)]'
            }`}>
              {origin === 'user' ? t('intelligentWs.originUser') : t('intelligentWs.originPlatform')}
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

function Thinking({ agent }: { agent: string }) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2" aria-busy="true">
      <p className="text-xs text-[var(--muted-foreground)]">{t('intelligentWs.thinking', { agent })}</p>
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
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">{title}</h3>
      {items.length === 0 && empty ? <p className="text-xs text-[var(--muted-foreground)]">{empty}</p> : <ul className="space-y-1.5">{items}</ul>}
    </div>
  );
}

function LibraryItem({ title, meta, origin, shown, onDragStart, onDragEnd, onToggle, onDelete }: {
  title: string; meta?: string; origin: 'platform' | 'user'; shown: boolean;
  onDragStart: (event: React.DragEvent) => void; onDragEnd: () => void; onToggle: () => void; onDelete?: () => void;
}) {
  const { t } = useTranslation();
  return (
    <li draggable onDragStart={onDragStart} onDragEnd={onDragEnd}
      className="group flex cursor-grab items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--background)] px-2.5 py-2 transition hover:border-[var(--foreground)]/25 active:cursor-grabbing">
      <MorphIcon icon={origin === 'user' ? Sparkles : GripVertical} size={13}
        className={origin === 'user' ? 'flex-none text-[var(--purple)]' : 'flex-none text-[var(--muted-foreground)]'} />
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
