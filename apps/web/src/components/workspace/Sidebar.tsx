import { compareAgentNames } from '../../lib/agentOrder';
import React from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { NavPage, Persona } from '../../types/cai-workspace';
import { runnableAgents, type AgentOption } from '../../api/useDirectory';
import { MorphIcon } from '../common/MorphIcon';
import { CaiMascot } from '../common/CaiMascot';
import { CaiWorkspaceLogo } from '../common/CaiWorkspaceLogo';
import type { CaiMascotAnim, CaiMascotColor } from '../../lib/caiMascotSprite';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { NoAccessNotice } from '../common/NoAccessNotice';
import { LoadingRegion, SkeletonList } from '../common/Loading';
import { SidebarThreadList } from './AgentThreads';
import { useHiddenAgents } from '../../api/useHiddenAgents';
import { usePinnedAgents } from '../../api/usePinnedAgents';
import { isApiError, type ConversationView, type ApiError, type RoomView, type OrgMembership } from '../../api/client';
import { SidebarRooms } from './RoomParts';
import { toastApiError, toastWarning } from '../common/Toaster';
import {
  LayoutGrid, CheckSquare, Users, ChevronDown, ChevronRight, Plus, MessageSquare, ShieldCheck,
  Pin, PinOff, Pause, Ticket, LayoutDashboard, FileCog, LibraryBig, Trash2, PanelLeftClose, PanelLeftOpen, Pencil,
  Search, Inbox, CircleHelp, AlertCircle, EyeOff, Eye, Activity,
} from 'lucide';
import { usePausedSinceLabel } from './pausedSince';
import { previewText } from './displayText';
import { prefetchPage } from '../../lazyPages';
import { useSidebarCollapsed } from '../../lib/sidebarCollapse';
import { SidebarAccountMenu } from './SidebarAccountMenu';
import { isMacPlatform, modKeyLabel } from '../../lib/hotkeys';

const randomBetween = (min: number, max: number) => min + Math.random() * (max - min);
const MASCOT_ACTIONS: CaiMascotAnim[] = ['wave', 'jump', 'walk'];

/**
 * Mascot agent trong sidebar: phần lớn thời gian đứng yên, thỉnh thoảng làm một hành động ngẫu nhiên
 * với nhịp riêng từng con, để nhiều agent không cùng chuyển động một lúc. Chỉ để trang trí.
 */
/** Ảnh kéo chỉ gồm con mascot (bản sao canvas, phóng nhẹ + nghiêng + đổ bóng) để trông như đang cầm con vật lên, thay vì ảnh mờ của cả dòng. */
function setMascotDragImage(event: React.DragEvent<HTMLElement>): void {
  const source = event.currentTarget.querySelector('canvas');
  if (!source || typeof event.dataTransfer.setDragImage !== 'function') return;
  const holder = document.createElement('div');
  holder.style.cssText = 'position:fixed;top:-200px;left:-200px;padding:14px;pointer-events:none;';
  const copy = document.createElement('canvas');
  copy.width = source.width;
  copy.height = source.height;
  copy.getContext('2d')?.drawImage(source, 0, 0);
  const { width, height } = source.getBoundingClientRect();
  copy.style.cssText = `width:${width}px;height:${height}px;display:block;image-rendering:pixelated;`
    + 'transform:scale(1.35) rotate(-6deg);filter:drop-shadow(0 6px 5px rgba(0,0,0,.28));';
  holder.appendChild(copy);
  document.body.appendChild(holder);
  event.dataTransfer.setDragImage(holder, 14 + width / 2, 14 + height / 2);
  window.setTimeout(() => holder.remove(), 0);
}

/** Chiều rộng một ô ghim (cũng là độ rộng khe chèn); 3 ô vừa một hàng sidebar mặc định. */
const PIN_TILE_WIDTH = '4.75rem';
const MASCOT_BOX = { row: 'h-[25.2px] w-[36px]', tile: 'h-[33.6px] w-[48px]', hero: 'h-[49px] w-[70px]' } as const;
const MASCOT_SCALE = { row: 4, tile: 5, hero: 7 } as const;

/**
 * Spec 140 §6 (AC-3): trạng thái gộp của một agent ở thanh bên — có hội thoại đang chờ chính người xem (trả lời, cấp quyền)
 * thì "cần bạn", không thì có hội thoại đang chạy thì "đang chạy". Hội thoại tạm dừng đã có dòng riêng nên không tính.
 */
type AgentAttention = { kind: 'needs'; count: number } | { kind: 'working' } | null;

function agentAttention(items: ConversationView[]): AgentAttention {
  const needs = items.filter((item) => item.waiting_reason).length;
  if (needs) return { kind: 'needs', count: needs };
  return items.some((item) => item.working && !item.paused_at) ? { kind: 'working' } : null;
}

/** Chấm trạng thái đè góc mascot (cả khi thanh bên thu gọn); chữ cho trình đọc màn hình nằm ở nhãn của nút. */
function AttentionDot({ attention }: { attention: AgentAttention }) {
  if (!attention) return null;
  return (
    <span aria-hidden="true" data-attention={attention.kind}
      className={`absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full border-2 border-[var(--sidebar)] ${
        attention.kind === 'needs' ? 'bg-[var(--decide)]' : 'bg-[var(--info)] animate-pulse motion-reduce:animate-none'}`} />
  );
}

const SidebarMascot: React.FC<{ color: CaiMascotColor; size?: 'row' | 'tile' | 'hero'; lifted?: boolean }> = ({ color, size = 'row', lifted = false }) => {
  const [anim, setAnim] = React.useState<CaiMascotAnim>('idle');
  const [flip, setFlip] = React.useState(() => Math.random() < 0.5);

  React.useEffect(() => {
    // jump không lặp: quay về idle qua onAnimEnd.
    if (anim === 'jump') return;
    const timer = window.setTimeout(() => {
      if (anim === 'idle') {
        setFlip(Math.random() < 0.5);
        setAnim(MASCOT_ACTIONS[Math.floor(Math.random() * MASCOT_ACTIONS.length)]);
      } else {
        setAnim('idle');
      }
    }, anim === 'idle' ? randomBetween(2500, 9000) : randomBetween(1500, 3000));
    return () => window.clearTimeout(timer);
  }, [anim]);

  return (
    // Vẽ khoảng gấp đôi rồi hiển thị 1/2 để pixel vẫn sắc trên màn hình retina: dòng 36×25px, thẻ agent ghim 48×34px, agent ghim
    // duy nhất 70×49px (phóng to 15/10/2026). Bấm giữ thì con vật nhấc lên (`.mascot-grab`); đang kéo thì chỗ cũ chỉ còn bóng mờ của riêng nó.
    <span className={`mascot-grab flex-none ${lifted ? 'is-lifted' : ''}`}>
      <CaiMascot
        color={color}
        anim={anim}
        flip={flip}
        scale={MASCOT_SCALE[size]}
        className={`${MASCOT_BOX[size]} flex-none`}
        onAnimEnd={anim === 'jump' ? () => setAnim('idle') : undefined}
      />
    </span>
  );
};

/** Thanh thu gọn chỉ có ở desktop; drawer mobile luôn là bản đầy đủ. */
const DESKTOP_QUERY = '(min-width: 768px)';
function subscribeDesktop(listener: () => void): () => void {
  const query = typeof window.matchMedia === 'function' ? window.matchMedia(DESKTOP_QUERY) : null;
  query?.addEventListener?.('change', listener);
  return () => query?.removeEventListener?.('change', listener);
}
const readDesktop = () => (typeof window.matchMedia === 'function' ? window.matchMedia(DESKTOP_QUERY).matches : true);

/**
 * Tooltip của thanh thu gọn: một bộ nghe chung trên <aside> đọc `data-rail-tip` của mục đang rê/focus, vẽ ra body (fixed,
 * cạnh phải mục) để không bị vùng cuộn cắt. Chỉ để nhìn — chữ của mục vẫn còn trong DOM (ẩn bằng opacity) nên vẫn có tên.
 */
function useRailTooltip(enabled: boolean) {
  const [tip, setTip] = React.useState<{ label: string; top: number; left: number } | null>(null);
  React.useEffect(() => { if (!enabled) setTip(null); }, [enabled]);
  const showFrom = (target: EventTarget) => {
    const element = (target as HTMLElement).closest?.<HTMLElement>('[data-rail-tip]');
    const label = element?.dataset.railTip;
    if (!element || !label) { setTip(null); return; }
    const rect = element.getBoundingClientRect();
    setTip({ label, top: rect.top + rect.height / 2, left: rect.right + 10 });
  };
  const hide = () => setTip(null);
  const handlers = enabled ? {
    onPointerOver: (event: React.PointerEvent) => showFrom(event.target),
    onPointerLeave: hide,
    onFocus: (event: React.FocusEvent) => showFrom(event.target),
    onBlur: hide,
    onScroll: hide,
    onClick: hide,
  } : {};
  const node = enabled && tip ? createPortal(
    <div role="tooltip" className="rail-tooltip" style={{ top: tip.top, left: tip.left }}>{tip.label}</div>, document.body) : null;
  return { handlers, node };
}

interface SidebarProps {
  currentPage: NavPage;
  onSelectPage: (page: NavPage) => void;
  currentPersona: Persona;
  onLogout: () => void;
  pendingTaskCount: number;
  /** Spec 140 §6: số trên mục "Cần bạn xử lý" (App.tsx `inboxCount`). */
  inboxCount?: number;
  /** Agent đích thật (GET /agents). */
  agents: AgentOption[];
  /** Danh bạ đã tải và viewer chưa chạy được agent nào (`hasNoAgentAccess`): mục agent nói rõ thay vì để trống. */
  noAgentAccess?: boolean;
  /** Danh bạ agent đang tải lần đầu: chưa biết hội thoại thuộc nhóm agent nào. */
  agentsLoading?: boolean;
  activeConversationId?: string | null;
  conversations: ConversationView[];
  conversationsLoading: boolean;
  conversationsError: ApiError | null;
  onReloadConversations: () => void;
  /** Mở hội thoại mới; có agentId thì chọn sẵn agent đích. */
  onNewConversation: (agentId?: string) => void;
  onSelectConversation: (c: ConversationView) => void;
  /** Xóa (mềm) hội thoại riêng sau khi người dùng xác nhận; reject bằng `ApiError` để dòng hiện lý do (409 còn việc…). */
  onDeleteConversation?: (c: ConversationView) => Promise<void>;
  /** Spec 140 D18: đặt tên hội thoại riêng (`null` = tên tự động); reject bằng `ApiError` để báo bằng toast. */
  onRenameConversation?: (c: ConversationView, title: string | null) => Promise<void>;
  /** Spec 140 §3: mở bảng tìm kiếm và lệnh (nút "Tìm kiếm" đầu thanh bên). */
  onOpenSearch?: () => void;
  /** Spec 140 §7: "Gửi góp ý" trong menu tài khoản. */
  onSendFeedback?: () => void;
  isMobileOpen: boolean;
  onCloseMobile: () => void;
  /** Desktop: thu sidebar (nut o dau sidebar); nut mo lai nam o ShellChrome. */
  onToggleSidebar: () => void;
  /** Hiện mục "Quản trị" (Spec 013): chỉ khi `GET /admin/overview` trả 200 cho danh tính hiện tại. */
  showAdmin?: boolean;
  /** Hiện mục "Cài đặt": khi `GET /settings/model` (Spec 033) hoặc `GET /connectors` (Spec 016, connector.manage) trả 200. */
  showSettings?: boolean;
  /** Hiện mục "Tickets" (Spec 065 §7): khi caller có `ticket.create` hoặc `ticket.manage` (`GET /tickets` báo). */
  showTickets?: boolean;
  /** Chưa biết người dùng có quyền Quản trị không: hiện khung chờ thay cho mục điều hướng, tránh nháy menu người dùng thường
   * rồi đổi sang menu admin (todo bố cục trang Template, H). */
  navPending?: boolean;
  /** Tay kéo đổi độ rộng (desktop), đặt ở mép phải sidebar. */
  resizeHandle?: React.ReactNode;
  /** Spec 037: trao đổi giữa agent đang mở và mở một trao đổi (dưới hội thoại của nó). */
  activeThreadId?: string | null;
  onOpenThread?: (conversationId: string, threadId: string) => void;
  /** Spec 055: phòng mà người dùng là thành viên (mục "Phòng" trên danh sách hội thoại riêng) và mở một phòng. */
  rooms?: RoomView[];
  onOpenRoom?: (room: RoomView) => void;
  /** Spec 087 §7: org của người dùng và chọn org đang làm việc (menu tài khoản; chỉ hiện khi từ hai org). */
  orgs?: OrgMembership[];
  onSwitchOrg?: (orgId: string) => void;
}

const SidebarView: React.FC<SidebarProps> = ({
  currentPage,
  onSelectPage,
  currentPersona,
  onLogout,
  pendingTaskCount,
  inboxCount,
  agents,
  noAgentAccess = false,
  agentsLoading = false,
  activeConversationId,
  onSelectConversation, conversations, conversationsLoading, conversationsError, onReloadConversations, onNewConversation,
  onDeleteConversation, onRenameConversation, onOpenSearch, onSendFeedback, isMobileOpen, onCloseMobile, onToggleSidebar, showAdmin = false, showSettings = false, showTickets = false, navPending = false, resizeHandle,
  activeThreadId = null, onOpenThread, rooms = [], onOpenRoom, orgs, onSwitchOrg,
}) => {
  const { t } = useTranslation();
  // Desktop: cột sidebar đang thu (`.sidebar-collapsed`); không ảnh hưởng drawer mobile. Store riêng: lib/sidebarCollapse.ts.
  const collapsed = useSidebarCollapsed();
  const isDesktop = React.useSyncExternalStore(subscribeDesktop, readDesktop, () => true);
  const rail = collapsed && isDesktop;
  const tooltip = useRailTooltip(rail);
  const pausedSince = usePausedSinceLabel();
  const attentionLabel = (attention: AgentAttention) => (!attention ? ''
    : attention.kind === 'needs' ? t('nav.status.agentNeedsYou', { count: attention.count }) : t('nav.status.agentWorking'));
  // Nhóm thu/mở bằng bấm tiêu đề (không mũi tên). Thanh thu gọn không có tiêu đề để bấm nên luôn hiện nội dung.
  const [agentsSectionToggled, setIsAgentsSectionOpen] = React.useState(true);
  const isAgentsSectionOpen = agentsSectionToggled || rail;
  const [expandedAgentIds, setExpandedAgentIds] = React.useState<Set<string>>(new Set());
  // Thẻ agent ghim đang mở danh sách hội thoại (hiện dưới lưới thẻ, mỗi lúc một thẻ).
  const [openPinnedId, setOpenPinnedId] = React.useState<string | null>(null);
  // Kéo một agent trong danh sách lên vùng ghim để ghim (thay cho bấm nút ghim). `dropActive`: đang kéo ngang vùng thả.
  const [draggingAgentId, setDraggingAgentId] = React.useState<string | null>(null);
  const [dropActive, setDropActive] = React.useState(false);
  // Kéo một thẻ đã ghim ra ngoài vùng ghim (thả ở đâu khác, kể cả xuống danh sách) thì bỏ ghim; thả lại trong vùng thì giữ.
  const [draggingPinnedId, setDraggingPinnedId] = React.useState<string | null>(null);
  const droppedInPinZone = React.useRef(false);
  // Vị trí khe chèn (0..n) theo con trỏ khi kéo ngang vùng ghim; null = không có khe. `settling`: vừa thả, khe đóng ngay (không
  // chạy transition) vì thẻ mới đã chiếm đúng chỗ khe. `landedId`: thẻ vừa ghim, chạy animation "đáp" xuống.
  const [insertIndex, setInsertIndex] = React.useState<number | null>(null);
  const [settling, setSettling] = React.useState(false);
  const [landedId, setLandedId] = React.useState<string | null>(null);
  const pinZoneRef = React.useRef<HTMLDivElement>(null);
  const insertIndexAt = (clientX: number, clientY: number): number => {
    const tiles = Array.from(pinZoneRef.current?.querySelectorAll<HTMLElement>('[data-pin-tile]') ?? []);
    return tiles.filter((tile) => {
      const rect = tile.getBoundingClientRect();
      return clientY > rect.bottom || (clientY >= rect.top && clientX > rect.left + rect.width / 2);
    }).length;
  };
  // Hội thoại đang mở danh sách trao đổi giữa agent; hội thoại đang xem tự mở (trừ khi người dùng đã đóng).
  const [threadToggles, setThreadToggles] = React.useState<Record<string, boolean>>({});
  const threadsOpen = (id: string) => threadToggles[id] ?? id === activeConversationId;
  const toggleThreads = (id: string) => setThreadToggles((prev) => ({ ...prev, [id]: !threadsOpen(id) }));
  // Xóa hội thoại riêng: nút thùng rác đổi dòng thành câu hỏi xác nhận; không xóa được thì báo bằng toast dùng chung (còn việc
  // đang chạy/chờ → nhắc hủy việc trước).
  const [confirmDeleteId, setConfirmDeleteId] = React.useState<string | null>(null);
  const [deletingId, setDeletingId] = React.useState<string | null>(null);
  const deleteConversation = async (c: ConversationView) => {
    if (!onDeleteConversation) return;
    setDeletingId(c.conversation_id);
    try {
      await onDeleteConversation(c);
    } catch (cause) {
      const code = isApiError(cause) ? cause.code : '';
      if (code === 'conversation_busy') toastWarning(t('nav.deleteConversationBusy'));
      else if (code === 'conversation_not_deletable') toastWarning(t('nav.deleteConversationNotAllowed'));
      else toastApiError(cause, t('nav.deleteConversationFailed'));
    } finally {
      setDeletingId(null);
      setConfirmDeleteId(null);
    }
  };
  // Đổi tên tại chỗ (Spec 140 D18): bút chì đổi dòng thành ô nhập; Enter hoặc rời ô thì lưu, Esc hủy; để trống = tên tự động.
  const [renamingId, setRenamingId] = React.useState<string | null>(null);
  const [renameDraft, setRenameDraft] = React.useState('');
  // Ref: Enter, Esc và rời ô có thể nối nhau trong một khung hình; chỉ lần đầu được tính.
  const renameRef = React.useRef<{ id: string; initial: string } | null>(null);
  const startRename = (c: ConversationView, initial: string) => {
    setConfirmDeleteId(null);
    renameRef.current = { id: c.conversation_id, initial };
    setRenamingId(c.conversation_id);
    setRenameDraft(initial);
  };
  const cancelRename = () => { renameRef.current = null; setRenamingId(null); };
  const saveRename = async (c: ConversationView) => {
    const editing = renameRef.current;
    if (!onRenameConversation || editing?.id !== c.conversation_id) return;
    cancelRename();
    const next = renameDraft.trim().replace(/\s+/g, ' ');
    if (next === editing.initial.trim()) return;
    try {
      await onRenameConversation(c, next || null);
    } catch (cause) {
      if (isApiError(cause) && cause.code === 'version_conflict') toastWarning(t('nav.renameConversationConflict'));
      else toastApiError(cause, t('nav.renameConversationFailed'));
    }
  };
  const toggleAgent = (id: string) => {
    setExpandedAgentIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  };

  // Người có quyền Quản trị (`showAdmin`): thanh bên gọn — Tổng quan, Template (mục riêng, yêu cầu Project Lead 13/10/2026),
  // Thư viện (Spec 162, chỉ ở org gốc: space không có thư viện), Quản trị, Tickets (xử lý ticket, Spec 065); Cài đặt (Model,
  // Kết nối) nằm ở menu tài khoản;
  // khối hội thoại vẫn có nhưng chỉ gồm agent họ chạy được (trợ lý quản trị). Không có Trang chính, Công việc, Agent, Thành viên
  // và phòng chat.
  const inSpace = Boolean(orgs?.find((org) => org.current)?.parent_org_id);
  const allNavItems: { id: NavPage; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'workspace', label: t('nav.workspace'), icon: <MorphIcon icon={LayoutGrid} size={16} /> },
    // Spec 140 §6 (AC-4): một chỗ cho việc chờ chính mình; số = duyệt, agent đang hỏi/chờ quyền, ticket mới.
    { id: 'inbox', label: t('nav.inbox'), icon: <MorphIcon icon={Inbox} size={16} />, badge: inboxCount },
    { id: 'tasks', label: t('nav.tasks'), icon: <MorphIcon icon={CheckSquare} size={16} />, badge: pendingTaskCount },
    { id: 'activity', label: t('nav.activity'), icon: <MorphIcon icon={Activity} size={16} /> },
    { id: 'members', label: t('nav.members'), icon: <MorphIcon icon={Users} size={16} /> },
    ...(showTickets ? [{ id: 'tickets' as NavPage, label: t('nav.tickets'), icon: <MorphIcon icon={Ticket} size={16} /> }] : []),
    ...(showAdmin ? [
      { id: 'overview' as NavPage, label: t('nav.overview'), icon: <MorphIcon icon={LayoutDashboard} size={16} /> },
      { id: 'template' as NavPage, label: t('nav.template'), icon: <MorphIcon icon={FileCog} size={16} /> },
      ...(inSpace ? [] : [{ id: 'library' as NavPage, label: t('nav.library'), icon: <MorphIcon icon={LibraryBig} size={16} /> }]),
      { id: 'admin' as NavPage, label: t('nav.admin'), icon: <MorphIcon icon={ShieldCheck} size={16} /> },
    ] : []),
    // Cài đặt: chỉ còn trong menu tài khoản ở chân sidebar (15/10/2026), không lặp ở đây.
  ];
  const ADMIN_NAV: NavPage[] = ['overview', 'template', 'library', 'admin', 'tickets'];
  const navItems = showAdmin
    ? ADMIN_NAV.flatMap((id) => allNavItems.filter((item) => item.id === id))
    : allNavItems;
  // F9 (sửa đổi 12/10/2026): chỉ agent viewer chạy được (admin: trợ lý quản trị); hội thoại với agent khác vào "Hội thoại khác".
  const shownAgents = runnableAgents(agents);
  const agentIds = new Set(shownAgents.map((agent) => agent.agent_id));
  const otherConversations = conversations.filter((c) => !agentIds.has(c.target_agent_id));
  // Agent ghim (Spec 040): lưới thẻ mascot (tên dưới chân) ở đầu mục, theo thứ tự ghim; còn lại là danh sách dòng.
  // Màu mascot theo agent_id: không đổi khi ghim hay khi danh bạ thêm/bớt agent.
  const pinned = usePinnedAgents();
  // Spec 140 §6 (AG-4): agent người dùng ẩn khỏi thanh bên nằm trong nhóm "Agent đã ẩn" ở cuối mục (không ở thanh thu gọn).
  const hiddenAgents = useHiddenAgents();
  const [hiddenOpen, setHiddenOpen] = React.useState(false);
  type AgentRow = { id: string; name: string; isAgent: boolean; color: CaiMascotColor | undefined };
  // Danh sách theo tên hiển thị (A01, A02, … — số theo giá trị, không theo chữ): API trả theo mã agent nên A03 đứng trước A01.
  // Màu theo agent_id nên không đổi khi sắp xếp lại.
  const agentRows: AgentRow[] = shownAgents.map((agent) => ({
    id: agent.agent_id, name: agent.name, isAgent: true, color: agentMascotColor(agent.agent_id),
  })).sort(compareAgentNames);
  // Agent đứng đầu theo tên (A01, agent điều phối) luôn có mascot lớn hơn khi ghim.
  const leadId = agentRows[0]?.id;
  const pinnedRows = pinned.pins.flatMap((id) => agentRows.filter((row) => row.id === id && !hiddenAgents.isHidden(row.id)));
  const hiddenRows = agentRows.filter((row) => hiddenAgents.isHidden(row.id));
  const listRows: AgentRow[] = [...agentRows.filter((row) => !pinned.isPinned(row.id) && !hiddenAgents.isHidden(row.id)),
    ...(otherConversations.length ? [{ id: '__other__', name: t('nav.otherConversations'), isAgent: false, color: undefined }] : [])];
  const openPinned = pinnedRows.find((row) => row.id === openPinnedId);
  // Vào thẳng một hội thoại (deep link, thông báo): mở nhóm của agent chứa nó (thẻ ghim hoặc dòng) và cuộn mục đó vào tầm
  // nhìn — một lần cho mỗi hội thoại, sau đó người dùng tự đóng mở.
  const revealedRef = React.useRef<string | null>(null);
  const activeOwner = activeConversationId
    ? conversations.find((c) => c.conversation_id === activeConversationId) : undefined;
  React.useEffect(() => {
    // Danh bạ chưa về thì mọi hội thoại tạm nằm ở "Hội thoại khác": chờ danh bạ, không mở nhầm nhóm đó (mở thẳng hội thoại
    // không còn chờ đọc lại danh sách hội thoại, nên có thể xong trước danh bạ).
    if (agentsLoading || !activeConversationId || !activeOwner || revealedRef.current === activeConversationId) return;
    revealedRef.current = activeConversationId;
    const ownerId = agentIds.has(activeOwner.target_agent_id) ? activeOwner.target_agent_id : '__other__';
    if (pinned.isPinned(ownerId)) setOpenPinnedId(ownerId);
    else {
      setIsAgentsSectionOpen(true);
      setExpandedAgentIds((prev) => (prev.has(ownerId) ? prev : new Set(prev).add(ownerId)));
    }
    window.requestAnimationFrame(() => {
      document.querySelector('.sidebar .conversation.active')?.scrollIntoView?.({ block: 'nearest' });
    });
  }, [agentsLoading, activeConversationId, activeOwner, agentIds, pinned]);
  // Mới nhất lên đầu; hội thoại chưa có tiêu đề (Spec 020) hiện số theo thời điểm tạo (cũ nhất = 1).
  const conversationsOf = (row: AgentRow) => (row.isAgent
    ? conversations.filter((c) => c.target_agent_id === row.id) : otherConversations)
    .slice().sort((a, b) => b.created_at.localeCompare(a.created_at));
  const hideAgent = async (agentId: string) => {
    if (pinned.isPinned(agentId)) await pinned.togglePin(agentId);
    await hiddenAgents.hide(agentId);
  };
  // Thanh thu gọn: bấm mascot mở cuộc trò chuyện mới nhất của agent (chưa có thì mở cuộc mới).
  const openLatest = (row: AgentRow) => {
    const latest = conversationsOf(row)[0];
    if (latest) onSelectConversation(latest);
    else if (row.isAgent) onNewConversation(row.id);
  };

  // Nút "Hội thoại mới" rồi danh sách hội thoại của một agent (mở từ dòng hoặc từ thẻ ghim).
  // `data-agent-threads`: neo ổn định theo agent_id (tên hiển thị đổi theo Template) cho test trình duyệt.
  const renderThreads = (agent: AgentRow, agentConversations: ConversationView[]) => (
    <div className="agent-threads" data-agent-threads={agent.isAgent ? agent.id : undefined}>
      {/* "Hội thoại mới" ở đầu danh sách để mở ngay, không phải cuộn xuống cuối. */}
      {agent.isAgent && (
        <button type="button" className="btn ghost small" onClick={() => onNewConversation(agent.id)}>
          <MorphIcon icon={Plus} size={12} />
          {t('nav.newConversation')}
        </button>
      )}
      {agentConversations.map((c, index) => {
        const hasThreads = !!onOpenThread && (c.thread_count ?? 0) > 0;
        const open = hasThreads && threadsOpen(c.conversation_id);
        // Spec 097: tiêu đề (từ tin nhắn đầu) là chữ thường, không còn markdown.
        const title = previewText(c.title) || t('nav.conversationN', { n: agentConversations.length - index });
        if (renamingId === c.conversation_id) {
          return (
            <form key={c.conversation_id} className="px-1 py-0.5"
              onSubmit={(event) => { event.preventDefault(); void saveRename(c); }}>
              <input
                autoFocus
                value={renameDraft}
                maxLength={80}
                aria-label={t('nav.renameConversationInput')}
                aria-describedby={`rename-hint-${c.conversation_id}`}
                placeholder={t('nav.conversationN', { n: agentConversations.length - index })}
                onChange={(event) => setRenameDraft(event.target.value)}
                onFocus={(event) => event.currentTarget.select()}
                onKeyDown={(event) => { if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); cancelRename(); } }}
                onBlur={() => { void saveRename(c); }}
                className="w-full rounded-md border border-[var(--ring)] bg-[var(--background)] px-2 py-1 text-xs outline-none"
              />
              <span id={`rename-hint-${c.conversation_id}`} className="sr-only">{t('nav.renameConversationHint')}</span>
            </form>
          );
        }
        if (confirmDeleteId === c.conversation_id) {
          const deleting = deletingId === c.conversation_id;
          return (
            <div key={c.conversation_id} role="group" aria-label={t('nav.deleteConversationLabel', { title })}
              className="flex items-center gap-1 rounded-md bg-[var(--secondary)] py-1 pl-2 pr-1 text-xs">
              <span className="min-w-0 flex-1 truncate">{t('nav.deleteConversationConfirm')}</span>
              <button type="button" className="btn ghost small flex-none text-[var(--red)]" disabled={deleting}
                onClick={() => void deleteConversation(c)}>
                {deleting ? t('nav.deletingConversation') : t('nav.deleteConversationYes')}
              </button>
              <button type="button" className="btn ghost small flex-none" disabled={deleting}
                onClick={() => setConfirmDeleteId(null)}>
                {t('nav.deleteConversationNo')}
              </button>
            </div>
          );
        }
        return (
          <div key={c.conversation_id}>
            <div className="group flex items-center">
              <button
                type="button"
                aria-current={activeConversationId === c.conversation_id && !activeThreadId ? 'page' : undefined}
                onClick={() => onSelectConversation(c)}
                className={`conversation min-w-0 ${activeConversationId === c.conversation_id && !activeThreadId ? 'active' : ''}`}
              >
                <span className="relative flex flex-none">
                  <MorphIcon icon={c.waiting_reason === 'approval' ? AlertCircle : c.waiting_reason ? CircleHelp : c.paused_at ? Pause
                    : MessageSquare} size={13}
                    className={`flex-none ${c.waiting_reason ? 'text-[var(--decide)]' : c.paused_at ? 'text-[var(--amber)]'
                      : 'text-[var(--muted-foreground)]'}`} />
                  {/* Spec 140 §6 (AC-3): chấm xanh ở góc icon (không lấy chỗ của tên) khi có tin mới chưa xem. */}
                  {c.unread && (
                    <span aria-hidden="true" data-testid="conversation-unread"
                      className="absolute -right-1 -top-1 h-2 w-2 rounded-full border border-[var(--sidebar)] bg-[var(--blue)]" />
                  )}
                </span>
                <span className="flex min-w-0 flex-1 flex-col">
                  {/* Spec 140 §6 (AC-3): có tin mới của agent chưa xem → tên đậm. */}
                  <span className={`title ${c.unread ? 'unread' : ''}`}>{title}
                    {c.unread && <span className="sr-only">, {t('nav.status.unread')}</span>}
                  </span>
                  {/* Spec 140 §6 (AC-3): agent đang chờ chính người xem — nổi rõ hơn tạm dừng hay đang chạy. */}
                  {c.waiting_reason ? (
                    <span className="truncate text-xs font-medium text-[var(--decide)]" data-testid="conversation-needs-you">
                      {t(`nav.status.${c.waiting_reason}`)}
                    </span>
                  ) : c.paused_at ? (
                    // Spec 045 (02/10/2026): request tạm dừng không hết hạn — hiện rõ ngay trên mục hội thoại.
                    <span className="truncate text-xs font-medium text-[var(--amber)]" data-testid="conversation-paused">
                      {pausedSince(c.paused_at)}
                    </span>
                  ) : c.working ? (
                    <span className="flex items-center gap-1.5 truncate text-xs text-[var(--muted-foreground)]" data-testid="conversation-working">
                      <span aria-hidden="true" className="h-1.5 w-1.5 flex-none rounded-full bg-[var(--info)] animate-pulse motion-reduce:animate-none" />
                      {t('nav.status.working')}
                    </span>
                  ) : null}
                </span>
              </button>
              {hasThreads && (
                <button
                  type="button"
                  className="icon-button flex-none"
                  aria-expanded={open}
                  aria-label={t('threads.sidebarToggle', { count: c.thread_count })}
                  onClick={() => toggleThreads(c.conversation_id)}
                >
                  <MorphIcon icon={open ? ChevronDown : ChevronRight} size={12} />
                </button>
              )}
              {/* Chỉ hội thoại riêng (danh sách này không có phòng). Ẩn hẳn (không giữ chỗ, tên dài hơn) tới khi rê chuột hoặc
                  focus trong dòng; luôn hiện trên màn cảm ứng. */}
              {(onRenameConversation || onDeleteConversation) && (
              <span className="hidden flex-none items-center group-focus-within:flex group-hover:flex [@media(hover:none)]:flex">
              {onRenameConversation && (
                <button
                  type="button"
                  className="icon-button flex-none"
                  aria-label={t('nav.renameConversationLabel', { title })}
                  title={t('nav.renameConversation')}
                  onClick={() => startRename(c, c.title ? title : '')}
                >
                  <MorphIcon icon={Pencil} size={12} />
                </button>
              )}
              {onDeleteConversation && (
                <button
                  type="button"
                  className="icon-button flex-none"
                  aria-label={t('nav.deleteConversationLabel', { title })}
                  title={t('nav.deleteConversation')}
                  onClick={() => setConfirmDeleteId(c.conversation_id)}
                >
                  <MorphIcon icon={Trash2} size={12} />
                </button>
              )}
              </span>
              )}
            </div>
            {open && (
              <SidebarThreadList conversationId={c.conversation_id} viewer={currentPersona.id}
                activeThreadId={activeThreadId} onOpenThread={onOpenThread!} />
            )}
          </div>
        );
      })}
    </div>
  );

  return (
    <>
      {/* Lớp phủ tối phía sau drawer sidebar trên mobile; chỉ hiện < 768px (xem styles.css) */}
      {isMobileOpen && (
        <div className="mobile-drawer-backdrop" onClick={onCloseMobile} aria-hidden="true" />
      )}

      {/* Thu gọn (desktop): vẫn là đúng giao diện này, chỉ hẹp 64px và ẩn chữ (styles.css, `.sidebar-collapsed`) để icon, phòng và
          mascot đứng yên đúng chỗ khi đóng/mở; tên hiện bằng tooltip (`data-rail-tip`). */}
      <aside className={`sidebar ${isMobileOpen ? 'sidebar-mobile-open' : ''} ${collapsed ? 'sidebar-collapsed' : ''}`} {...tooltip.handlers}>
        {/* Brand Header */}
      {/* Không thụt lề ngang: chữ C của logo (34px) có tâm đúng cột icon menu (cách mép 32px) ở cả hai chế độ, nên không lệch khi
          thu gọn và đứng yên khi đóng/mở. Bản đầy đủ là lockup (C + cAI Workspace) cao 40px: chữ C trong đó cũng rộng ~34px. */}
      <div className="flex h-10 flex-none items-center gap-2.5 mb-3 text-[var(--foreground)]">
        {rail ? (
          // Thu gọn: logo giữ đúng chỗ; rê chuột thì logo đổi thành icon mở rộng, bấm để mở lại.
          <button type="button" onClick={onToggleSidebar} className="rail-logo" aria-label={t('common.showSidebar')}
            data-rail-tip={t('common.showSidebar')}>
            <CaiWorkspaceLogo variant="mark" height={34} title={null} />
            <span aria-hidden="true" className="rail-logo-expand"><MorphIcon icon={PanelLeftOpen} size={18} /></span>
          </button>
        ) : (
          <>
            <span className="flex min-w-0 flex-1 items-center">
              <CaiWorkspaceLogo height={40} className="flex-none" />
            </span>
            <button
              type="button"
              onClick={onToggleSidebar}
              aria-pressed={!collapsed}
              className="icon-button sidebar-collapse-toggle flex-none"
              aria-label={t('common.hideSidebar')}
            >
              <MorphIcon icon={PanelLeftClose} size={18} />
            </button>
          </>
        )}
      </div>

      {/* Primary Navigation & Agent Sections (Scrollable) */}
      {/* Phản hồi #17: vùng cuộn chừa đáy (pb) và thẻ người dùng không co (flex-none) để mục cuối dưới agent không bị thẻ
          người dùng che mất. */}
      <div className="flex-1 overflow-y-auto min-h-0 -mr-1 pr-1 pb-3 space-y-1 no-scrollbar">
        {/* Spec 140 §3: tìm kiếm và lệnh (Ctrl/⌘ K) ở đầu thanh bên, như Slack, Linear. */}
        {onOpenSearch && (
          <button type="button" onClick={onOpenSearch} className="nav-item mb-1" data-rail-tip={t('nav.search')}
            aria-keyshortcuts={isMacPlatform() ? 'Meta+K' : 'Control+K'}>
            <span><MorphIcon icon={Search} size={16} /></span>
            <span className="rail-label flex-1 text-left">{t('nav.search')}</span>
            {/* Màn hình cảm ứng (điện thoại, tablet) không có phím tắt: không hiện gợi ý. */}
            <kbd aria-hidden className="rail-label rounded border border-[var(--border)] px-1.5 text-[11px] font-sans text-[var(--muted-foreground)] [@media(pointer:coarse)]:hidden">
              {modKeyLabel()} K
            </kbd>
          </button>
        )}
        <nav className="space-y-0.5" aria-label={t('nav.mainNav')} aria-busy={navPending || undefined}>
          {/* Chưa biết quyền: mỗi mục của member một dòng giữ chỗ cùng khung `.nav-item`, để danh sách thật hiện ra không
              đẩy nhóm agent bên dưới (CLS, Spec 140 D16). */}
          {navPending ? navItems.map((item) => (
            <span key={item.id} aria-hidden="true" className="nav-item pointer-events-none">
              <span className="block h-4 w-28 rounded bg-[var(--sidebar-accent)] opacity-60" />
            </span>
          )) : navItems.map((item) => {
            const isActive = currentPage === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectPage(item.id)}
                // Tải trước chunk của màn (lazyPages.tsx) khi rê chuột/focus: bấm vào thường đã có sẵn.
                onPointerEnter={() => prefetchPage(item.id)}
                onFocus={() => prefetchPage(item.id)}
                aria-current={isActive ? 'page' : undefined}
                className={`nav-item ${isActive ? 'active' : ''}`}
                data-rail-tip={item.badge ? `${item.label} (${item.badge})` : item.label}
              >
                <span>{item.icon}</span>
                <span className="rail-label flex-1 text-left">{item.label}</span>
                {item.badge !== undefined && item.badge > 0 && (
                  // Số việc giao cho mình đang chờ nhận/chờ mình (App.tsx `pendingTaskCount`); Style 3 Mực tô cam (`decide-count`).
                  <span className="count decide-count bg-[var(--secondary)] text-[var(--muted-foreground)] font-medium text-xs px-1.5 py-0.5 rounded-full">
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {onOpenRoom && !showAdmin && <SidebarRooms rooms={rooms} activeConversationId={activeConversationId} onOpenRoom={onOpenRoom} forceOpen={rail} />}

        {/* Admin cũng có khối agent và hội thoại — chỉ agent mình chạy được (trợ lý quản trị, Spec 065). */}
        <section aria-label={t('nav.conversations')}>
          <div className="sidebar-section">
            <button
              type="button"
              className="sidebar-section-toggle"
              aria-expanded={isAgentsSectionOpen}
              onClick={() => setIsAgentsSectionOpen((v) => !v)}
            >
              <span>{t('nav.conversations')}</span>
            </button>
            {/* Không có nút "+" ở tiêu đề (bỏ 15/10/2026): mở cuộc trò chuyện mới bằng mục "Cuộc trò chuyện mới" dưới từng agent. */}
          </div>

          {/* Chưa có dòng agent nào: skeleton cao bằng dòng .nav-item (36px, cách 2px) giữ chỗ cho danh sách. Dòng agent đã
              hiện (danh bạ về trước) thì hội thoại nằm thu gọn trong từng dòng, skeleton sẽ không khớp gì. */}
          {isAgentsSectionOpen && conversationsLoading && (agentRows.length
            // Dòng agent đã hiện: chỉ báo cho trình đọc màn hình, không chèn dòng chữ phía trên (dòng agent bị đẩy xuống rồi
            // nhảy lên khi tải xong là dịch chuyển bố cục, Spec 140 D16).
            ? <div aria-busy="true"><span role="status" className="sr-only">{t('nav.loadingConversations')}</span></div>
            : <LoadingRegion loading label={t('nav.loadingConversations')}
              skeleton={<SkeletonList rows={4} className="space-y-0.5" rowClassName="flex min-h-9 items-center px-3 py-2" />} />)}
          {/* 403 khi chưa chạy được agent nào (tài khoản chưa được gắn role): lời nhắn chờ cấp quyền, không phải lỗi. Danh
              sách hội thoại đọc được nhưng không có agent nào chạy được và không có hội thoại nào: cùng lời nhắn, không để mục
              trống dưới tiêu đề. */}
          {isAgentsSectionOpen && !rail && conversationsError && (conversationsError.kind === 'forbidden' && shownAgents.length === 0
            ? <NoAccessNotice compact />
            : <ApiErrorBanner error={conversationsError} onRetry={onReloadConversations} />)}
          {isAgentsSectionOpen && !rail && !conversationsError && !conversationsLoading && noAgentAccess
            && shownAgents.length === 0 && otherConversations.length === 0 && <NoAccessNotice compact />}

          {isAgentsSectionOpen && (pinnedRows.length > 0 || draggingAgentId || draggingPinnedId) && (
            <div
              ref={pinZoneRef}
              role="group"
              aria-label={t('nav.pinnedAgents')}
              data-drop-active={dropActive || undefined}
              onDragOver={(event) => {
                if (!draggingAgentId && !draggingPinnedId) return;
                event.preventDefault();
                event.dataTransfer.dropEffect = 'move';
                setDropActive(true);
                setInsertIndex(insertIndexAt(event.clientX, event.clientY));
              }}
              onDragLeave={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget as Node | null)) { setDropActive(false); setInsertIndex(null); }
              }}
              onDrop={(event) => {
                event.preventDefault();
                const index = insertIndexAt(event.clientX, event.clientY);
                setDropActive(false);
                setInsertIndex(null);
                setSettling(true);
                if (draggingPinnedId) {
                  // Dời thẻ đã ghim: bỏ nó khỏi vị trí cũ rồi chèn vào khe (các thẻ sau nó dồn lên một ô).
                  droppedInPinZone.current = true;
                  const from = pinnedRows.findIndex((row) => row.id === draggingPinnedId);
                  const to = from >= 0 && from < index ? index - 1 : index;
                  if (from >= 0 && to !== from) void pinned.pinAt(draggingPinnedId, to);
                  return;
                }
                const id = draggingAgentId;
                setDraggingAgentId(null);
                if (id && !pinned.isPinned(id)) {
                  setLandedId(id);
                  window.setTimeout(() => setLandedId((current) => (current === id ? null : current)), 500);
                  void pinned.pinAt(id, index);
                }
              }}
              className={`rounded-lg ${rail ? 'p-0' : 'mb-1 mt-1 px-1.5 py-1.5'} transition-colors ${
                draggingAgentId || draggingPinnedId ? 'outline-dashed outline-2 -outline-offset-2 outline-[var(--border)]' : ''} ${
                dropActive ? 'bg-[var(--selected-soft)] outline-[var(--selected)]' : ''} ${
                draggingPinnedId && !dropActive ? 'outline-[var(--red)]' : ''}`}
            >
              {pinnedRows.length === 0 && (
                // Ô thả cao (~96px) để kéo lên không dễ trượt khỏi vùng thả.
                <p className="flex min-h-24 w-full flex-col items-center justify-center gap-1.5 px-2 text-center text-xs text-[var(--muted-foreground)]">
                  <MorphIcon icon={Pin} size={16} />
                  {t('nav.dropToPin')}
                </p>
              )}
              {/* Ít hơn 4 thẻ thì không xuống dòng: thẻ co lại cho vừa hàng (kể cả khi có khe chèn); từ 4 thẻ mới xuống hàng. */}
              {/* Thu gọn: các thẻ xếp dọc thành dòng 36px, mascot cỡ dòng cho vừa thanh 64px. */}
              <div className={`flex items-start justify-center ${rail ? 'flex-col items-center' : pinnedRows.length >= 4 ? 'flex-wrap' : 'flex-nowrap'}`}>
              {pinnedRows.map((row, position) => {
                const open = openPinnedId === row.id;
                const count = conversationsOf(row).length;
                const attention = agentAttention(conversationsOf(row));
                const tileLabel = [row.name, attention && attentionLabel(attention),
                  conversationsOf(row).some((item) => item.unread) && t('nav.status.agentUnread')].filter(Boolean).join(', ');
                const big = pinnedRows.length === 1 || row.id === leadId;
                // Khe chèn trước thẻ này; khe ngay trước/sau chính thẻ đang được dời thì bỏ (thả vào đó không đổi gì).
                const fromIndex = draggingPinnedId ? pinnedRows.findIndex((r) => r.id === draggingPinnedId) : -1;
                const gapOpen = insertIndex === position && !(fromIndex >= 0 && (position === fromIndex || position === fromIndex + 1));
                return (
                  <React.Fragment key={row.id}>
                    <div aria-hidden="true" className={`pin-gap ${settling ? 'is-settling' : ''}`} style={{ width: gapOpen ? PIN_TILE_WIDTH : 0 }} />
                    <div data-pin-tile className={`group relative ${landedId === row.id ? 'pin-landed' : ''}`}
                      style={{ width: rail ? '100%' : PIN_TILE_WIDTH, flex: '0 1 auto', minWidth: 0 }}>
                      <button
                        type="button"
                        aria-expanded={rail ? undefined : open}
                        aria-label={tileLabel}
                        data-rail-tip={attention ? `${row.name} · ${attentionLabel(attention)}` : row.name}
                        data-agent-id={row.id}
                        onClick={() => (rail ? openLatest(row) : setOpenPinnedId(open ? null : row.id))}
                        draggable={!rail}
                        onDragStart={(event) => {
                          event.dataTransfer.setData('text/plain', row.id);
                          event.dataTransfer.effectAllowed = 'move';
                          setMascotDragImage(event);
                          droppedInPinZone.current = false;
                          setSettling(false);
                          // Như kéo từ danh sách: không đổi DOM ngay trong dragstart (Chrome hủy thao tác kéo).
                          const id = row.id;
                          window.setTimeout(() => setDraggingPinnedId(id), 0);
                        }}
                        onDragEnd={() => {
                          const keep = droppedInPinZone.current;
                          droppedInPinZone.current = false;
                          setDraggingPinnedId(null);
                          setDropActive(false);
                          setInsertIndex(null);
                          if (keep) return;
                          if (open) setOpenPinnedId(null);
                          void pinned.togglePin(row.id);
                        }}
                        className={rail
                          // Thu gọn: thẻ ghim thành dòng 36px như dòng agent bên dưới (mascot cỡ dòng, không mã), tên ở tooltip.
                          ? 'relative mb-0.5 flex min-h-9 w-full items-center justify-center rounded-lg transition-colors hover:bg-[var(--secondary)]'
                          : `relative flex w-full flex-col items-center gap-0.5 rounded-lg px-1 pb-1.5 pt-2.5 transition-colors hover:bg-[var(--secondary)] ${
                            open ? 'bg-[var(--sidebar-accent)]' : ''}`}
                      >
                        {/* Khung cao bằng mascot lớn nhất, đáy thẳng hàng: chân các con đứng trên cùng một đường, tên bắt đầu cùng một dòng. */}
                        {rail ? (
                          row.color && (
                            <span className="relative flex-none">
                              <SidebarMascot color={row.color} lifted={draggingPinnedId === row.id} />
                              <AttentionDot attention={attention} />
                            </span>
                          )
                        ) : (
                          <span className="flex h-[49px] w-full items-end justify-center">
                            {row.color && (
                              <span className="relative flex-none">
                                <SidebarMascot color={row.color} size={big ? 'hero' : 'tile'} lifted={draggingPinnedId === row.id} />
                                <AttentionDot attention={attention} />
                              </span>
                            )}
                          </span>
                        )}
                        {/* Chỉ hiện mã (A01…); tên đầy đủ nằm ở `aria-label`. Agent không có mã thì hiện tên (tối đa 2 dòng). */}
                        {!rail && (() => {
                          const [, code] = /^([A-Z]\d+)\s+(.+)$/.exec(row.name) ?? [];
                          return code ? (
                            <span className="text-[10px] font-semibold leading-none tracking-wide text-[var(--muted-foreground)]">{code}</span>
                          ) : (
                            <span className={`line-clamp-2 w-full text-center font-medium leading-tight text-[var(--foreground)] ${big ? 'text-sm' : 'text-xs'}`}>
                              {row.name}
                            </span>
                          );
                        })()}
                      </button>
                      {count > 0 && !rail && (
                        <span className="pointer-events-none absolute right-1 top-1 rounded-full bg-[var(--secondary)] px-1 text-xs leading-4 text-[var(--muted-foreground)]">
                          {count}
                        </span>
                      )}
                      {!rail && <button
                        type="button"
                        aria-pressed="true"
                        aria-label={t('nav.unpinAgent', { name: row.name })}
                        onClick={() => { if (open) setOpenPinnedId(null); void pinned.togglePin(row.id); }}
                        className="absolute left-1 top-1 flex h-5 w-5 items-center justify-center rounded-md bg-[var(--background)] text-[var(--foreground)] opacity-0 shadow-sm transition hover:bg-[var(--secondary)] focus-visible:opacity-100 group-hover:opacity-100"
                      >
                        <MorphIcon icon={PinOff} size={11} />
                      </button>}
                    </div>
                  </React.Fragment>
                );
              })}
              {pinnedRows.length > 0 && (
                <div aria-hidden="true" className={`pin-gap ${settling ? 'is-settling' : ''}`}
                  style={{ width: insertIndex === pinnedRows.length && !(draggingPinnedId && pinnedRows[pinnedRows.length - 1]?.id === draggingPinnedId) ? PIN_TILE_WIDTH : 0 }} />
              )}
              </div>
              {draggingPinnedId && (
                <p className={`w-full px-2 pb-1 text-center text-xs ${dropActive ? 'text-[var(--muted-foreground)]' : 'text-[var(--red)]'}`}>
                  {dropActive ? t('nav.dragOutToUnpin') : t('nav.releaseToUnpin')}
                </p>
              )}
            </div>
          )}
          {isAgentsSectionOpen && !rail && openPinned && renderThreads(openPinned, conversationsOf(openPinned))}
          {isAgentsSectionOpen && pinnedRows.length > 0 && listRows.length > 0 && (
            <div className={`border-t border-[var(--border)] ${rail ? 'mx-2 my-1.5' : 'mx-3 mb-1 mt-0.5'}`} aria-hidden="true" />
          )}

          {isAgentsSectionOpen && listRows.map((agent) => {
            const isOpen = expandedAgentIds.has(agent.id);
            const pinBlocked = pinned.isFull;
            const agentConversations = conversationsOf(agent);
            const attention = agentAttention(agentConversations);
            const unread = agentConversations.some((item) => item.unread);
            return (
              <div key={agent.id}>
                <div className="group relative">
                <button
                  type="button"
                  className="nav-item agent-toggle"
                  aria-expanded={rail ? undefined : isOpen}
                  data-rail-tip={attention ? `${agent.name} · ${attentionLabel(attention)}` : agent.name}
                  data-agent-id={agent.isAgent ? agent.id : undefined}
                  onClick={() => (rail ? openLatest(agent) : toggleAgent(agent.id))}
                  draggable={agent.isAgent && !pinBlocked && !rail}
                  onDragStart={(event) => {
                    event.dataTransfer.setData('text/plain', agent.id);
                    event.dataTransfer.effectAllowed = 'move';
                    setMascotDragImage(event);
                    // Hiện vùng thả sau dragstart: đổi DOM ngay trong dragstart thì Chrome hủy thao tác kéo
                    // (khi chưa có ghim, vùng thả chưa tồn tại và phải chèn vào).
                    const id = agent.id;
                    setSettling(false);
                    window.setTimeout(() => setDraggingAgentId(id), 0);
                  }}
                  onDragEnd={() => { setDraggingAgentId(null); setDropActive(false); setInsertIndex(null); }}
                >
                  <MorphIcon icon={isOpen ? ChevronDown : ChevronRight} size={12} className="rail-hide" />
                  <span className="mascot-status relative flex-none">
                    {agent.color ? (
                      <SidebarMascot color={agent.color} lifted={draggingAgentId === agent.id} />
                    ) : (
                      <span className="avatar tiny purple">{agent.name.slice(0, 1)}</span>
                    )}
                    <AttentionDot attention={attention} />
                  </span>
                  <span className={`rail-label min-w-0 flex-1 truncate text-left ${unread ? 'font-semibold text-[var(--foreground)]' : ''}`}>
                    {agent.name}
                    {attention && <span className="sr-only">, {attentionLabel(attention)}</span>}
                    {unread && <span className="sr-only">, {t('nav.status.agentUnread')}</span>}
                  </span>
                  {agentConversations.length > 0 && (
                    <span className="rail-hide agent-count text-xs text-[var(--muted-foreground)]">
                      <span aria-hidden="true">{agentConversations.length}</span>
                      <span className="sr-only">{t('nav.conversationCount', { count: agentConversations.length })}</span>
                    </span>
                  )}
                </button>
                {agent.isAgent && !rail && (
                  // Nút ghim hiện đè mép phải khi rê chuột (không lồng button trong button); nền trùng nền dòng khi hover.
                  <button
                    type="button"
                    aria-pressed="false"
                    aria-label={t('nav.pinAgent', { name: agent.name })}
                    disabled={pinBlocked}
                    onClick={() => void pinned.togglePin(agent.id)}
                    className="absolute right-1.5 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-md bg-[var(--secondary)] text-[var(--muted-foreground)] opacity-0 transition hover:text-[var(--foreground)] focus-visible:opacity-100 group-hover:opacity-100 disabled:cursor-not-allowed disabled:group-hover:opacity-40"
                  >
                    <MorphIcon icon={Pin} size={13} />
                  </button>
                )}
                {agent.isAgent && !rail && (
                  // Spec 140 §6 (AG-4): ẩn khỏi thanh bên (đang ghim thì bỏ ghim trước); hiện lại ở nhóm "Agent đã ẩn".
                  <button
                    type="button"
                    aria-label={t('nav.hideAgent', { name: agent.name })}
                    title={t('nav.hideAgentHint')}
                    onClick={() => void hideAgent(agent.id)}
                    className="absolute right-8 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-md bg-[var(--secondary)] text-[var(--muted-foreground)] opacity-0 transition hover:text-[var(--foreground)] focus-visible:opacity-100 group-hover:opacity-100"
                  >
                    <MorphIcon icon={EyeOff} size={13} />
                  </button>
                )}
                </div>
                {isOpen && !rail && renderThreads(agent, agentConversations)}
              </div>
            );
          })}
          {isAgentsSectionOpen && !rail && hiddenRows.length > 0 && (
            <div className="mt-1">
              <button type="button" className="nav-item text-xs text-[var(--muted-foreground)]" aria-expanded={hiddenOpen}
                onClick={() => setHiddenOpen((open) => !open)}>
                <MorphIcon icon={hiddenOpen ? ChevronDown : ChevronRight} size={12} />
                <span className="min-w-0 flex-1 truncate text-left">{t('nav.hiddenAgents', { count: hiddenRows.length })}</span>
                {hiddenRows.some((row) => agentAttention(conversationsOf(row))?.kind === 'needs') && (
                  <span aria-hidden="true" className="h-2 w-2 flex-none rounded-full bg-[var(--decide)]" />
                )}
              </button>
              {hiddenOpen && (
                <ul className="agent-threads" aria-label={t('nav.hiddenAgents', { count: hiddenRows.length })}>
                  {hiddenRows.map((row) => {
                    const attention = agentAttention(conversationsOf(row));
                    return (
                      <li key={row.id} className="flex items-center gap-2 py-1 pl-1 text-sm text-[var(--muted-foreground)]">
                        <span className="relative flex-none">
                          {row.color && <SidebarMascot color={row.color} />}
                          <AttentionDot attention={attention} />
                        </span>
                        <span className="min-w-0 flex-1 truncate">{row.name}
                          {attention && <span className="sr-only">, {attentionLabel(attention)}</span>}
                        </span>
                        <button type="button" className="btn ghost small flex-none gap-1"
                          aria-label={t('nav.showAgent', { name: row.name })} onClick={() => void hiddenAgents.show(row.id)}>
                          <MorphIcon icon={Eye} size={12} />{t('nav.showAgentShort')}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          )}
        </section>
      </div>

      {/* Team / Organization info */}
      {/* Tài khoản: bấm mở menu (Cài đặt, Đăng xuất) thay cho nút Đăng xuất đứng riêng. */}
      <div className={`flex-none border-t border-[var(--border)] bg-[var(--sidebar)] ${rail ? 'pt-2' : 'pt-3'}`}>
        <SidebarAccountMenu persona={currentPersona} rail={rail} onLogout={onLogout} orgs={orgs} onSwitchOrg={onSwitchOrg}
          onOpenSettings={showSettings ? () => onSelectPage('settings') : undefined}
          onOpenHelp={() => onSelectPage('help')} onSendFeedback={onSendFeedback} />
      </div>
        {!rail && resizeHandle}
        {tooltip.node}
      </aside>
    </>
  );
};

/** Memo: App render lại theo mọi event SSE/đổi state; Sidebar chỉ render lại khi prop của nó đổi. */
export const Sidebar = React.memo(SidebarView);
