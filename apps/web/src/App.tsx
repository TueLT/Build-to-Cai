import { WorkspaceStreamContext, useWorkspaceStream } from './api/useWorkspaceStream';
import { useVisibleRevision } from './lib/pageVisibility';
import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { notifyRouteCommitted, withRouteTransition } from './lib/routeTransition';
import { toggleSidebarCollapsed } from './lib/sidebarCollapse';
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate, useParams, type NavigateOptions } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { NavPage, Persona, PersonaId } from './types/cai-workspace';
import {
  asApiError,
  ApiError,
  getAuthMe,
  getMemberships,
  logoutSession,
  setCurrentOrg,
  setSessionAuth,
  type OrgMembership,
  type AuthMeView,
  type AuthMethod,
  NotificationView,
  POLL_INTERVAL_MS,
  TaskView,
  getTask,
  createConversation,
  deleteConversation,
  renameConversation,
  getAgentConfiguration,
  listNotifications,
  getUnreadNotificationCount,
  markNotificationRead,
  markAllNotificationsRead as markAllNotificationsReadApi,
  listRooms,
  openRoom,
  shareMessage,
  type ConversationView as ConversationResource,
  type FileSearchHit,
  type MessageSearchHit,
  type RoomView,
} from './api/client';
import { roomConversation } from './components/workspace/RoomParts';
import { DEV_PERSONAS, sessionPersona } from './api/identities';
import { DirectoryContext, defaultTargetAgent, hasNoAgentAccess, readLastTargetAgent, useDirectoryResource } from './api/useDirectory';
import { PinnedAgentsContext, usePinnedAgentsState } from './api/usePinnedAgents';
import { HiddenAgentsContext, useHiddenAgentsState } from './api/useHiddenAgents';
import { useMarkConversationRead } from './api/useMarkConversationRead';
import { ApprovalModeContext, useApprovalModeState } from './api/useApprovalMode';
import { clearSession, loadSession, saveSession } from './auth/session';
import { pickOrg, saveOrg } from './auth/orgSelection';
import { LoginView } from './components/auth/LoginView';
import { SignupView } from './components/auth/SignupView';
import { clearApiResourceCache, readShared, useApiResource } from './api/useApiResource';
import { useTaskList } from './api/useTaskList';
import { holdUntilShown, prefetchConversation, useConversation } from './api/useConversation';
import { listConversations } from './api/client';
import { conversationSlug, takeBootAuth, takeBootMemberships } from './api/boot';
import { Sidebar } from './components/workspace/Sidebar';
import { ShellChrome } from './components/workspace/ShellChrome';
import { ScrollEdges } from './components/common/ScrollEdges';
import { attentionCount } from './components/workspace/intelligent/PlatformWidgets';
import { threadIdFromPath, threadPath } from './components/workspace/AgentThreads';
import type { TaskScope } from './components/workspace/TasksView';
import { ticketNumber, useAdminAccessState, useTicketAccessState } from './components/workspace/accessProbes';
import { ErrorBoundary, NoAccessPage, NotFoundPage, OfflineBanner } from './components/common/PageStates';
import { EntityChipsProvider } from './components/workspace/EntityChips';
import { OpenAgentProfileProvider } from './components/workspace/agentProfileLink';
import type { TicketDraft } from './components/workspace/TicketsView';
import { AdminAssistantContext, type AdminAssistant } from './components/workspace/adminAssistant';
import { AccountContext, type Account } from './components/settings/accountContext';
import { BrowserNotifier } from './components/workspace/BrowserNotifier';
import { WorkspaceDialogs, type WorkspaceDialogsHandle } from './components/workspace/WorkspaceDialogs';
import { NotificationLink } from './components/workspace/NotificationLink';
import { OutOfAppNotifications } from './components/workspace/OutOfAppNotifications';
import { forgetPushOnLogout } from './lib/webPush';
import { usePaletteItems } from './components/workspace/paletteItems';
import { useSettingsSections } from './components/settings/sections';
import { useGlobalHotkeys, type GoTarget } from './lib/hotkeys';
import { focusMessageWhenReady } from './lib/messageFocus';
import { setThemePreference, useResolvedTheme } from './lib/theme';
import { setUserTimeZone } from './lib/locale';
import { changeLanguage } from './i18n';
import {
  AdminOverviewPage, AdminTemplatePage, AdminView, AgentThreadView, ApprovalPanel, ConversationView, HelpView, InboxView,
  ActivityView, Inspector, IntelligentWorkspaceView, LibraryCatalogDetail, LibraryTemplateDetail, LibraryView, MembersView,
  InviteView, NewTaskModal, navPageFromPath, PageFallback, prefetchCommonPages, SettingsView, TasksView, TicketsView,
} from './lazyPages';
import { PanelResizeHandle, usePanelWidth } from './components/common/PanelResizeHandle';
import { TEMPLATE_CHANGE_REQUESTS_UI } from './lib/features';


// Phải khớp thời gian transition của .inspector trong styles.css (--transition-inspector).
const INSPECTOR_SLIDE_MS = 380;
/** Độ rộng mặc định (cũng là tối thiểu khi kéo) của sidebar trái — khớp `--sidebar-width` trong styles.css. */
const SIDEBAR_MIN_WIDTH = 264;
const NO_ROOMS: RoomView[] = [];
const NO_CONVERSATIONS: ConversationResource[] = [];

// Inspector hiển thị chi tiết member/task — không liên quan tới nội dung của các trang này.
// Trang Thành viên có hồ sơ ngay trong trang (Danh bạ: danh sách + hồ sơ), không cần Inspector.
const INSPECTOR_IRRELEVANT_PAGES: NavPage[] = ['conversation', 'members', 'overview', 'admin', 'template', 'library',
  'settings', 'tickets'];

/** Spec 065 §8: thông báo của yêu cầu sửa Template (Spec 058, UI đã tháo) ẩn theo cờ. */
function withoutTemplateChanges(items: NotificationView[] | undefined): NotificationView[] {
  return (items ?? []).filter((item) => TEMPLATE_CHANGE_REQUESTS_UI || !item.kind.startsWith('template_change.'));
}

// Notification trỏ tới conversation (target_ref = conversation_id).
// Spec 055: agent hỏi thành viên phòng (`room.question`), người được @ trong phòng (`room.mention`).
// Spec 063 §3: `agent.message` / `routine.failed` mở hội thoại của run.
// Spec 168 §1: agent trả lời xong (`request.finished`) / hỏi chính requester (`request.question`).
const CONVERSATION_KINDS = ['routine.alert', 'routine.failed', 'agent.message', 'access.requested', 'request.failed',
  'room.question', 'room.mention', 'request.finished', 'request.question'];
// Notification trỏ tới task (target_ref = task_id).
// Spec 085: `task.result` — kết quả việc giao qua effect mà agent không mở được lượt mới.
const TASK_KINDS = ['task.assigned', 'task.cancelled', 'task.result'];
// Spec 065 §9: notification trỏ tới ticket (target_ref = `T-n`) → mở trang Tickets ở ticket đó.
const TICKET_KINDS = ['ticket.created', 'ticket.updated'];

/** Mỗi tab có URL riêng để F5/deep link không rơi về workspace (điều hướng client, không đổi API). */
function pathForPage(page: NavPage): string {
  if (page === 'workspace') return WORKSPACE_PATH;
  if (page === 'conversation') return '/conversations/new';
  return `/${page}`;
}

/** Trang Quản trị; thông báo "có yêu cầu sửa Template" mở thẳng tab duyệt qua `state.adminTab`. "Sửa trong Template"
 * ở ma trận Policy theo actor mở trang Template ở agent đó (`state.focusAgent`). Link `cai:page/admin/<tab>` trong chữ
 * của agent (Spec 083) gửi kèm `nonce`: đang ở Quản trị vẫn chuyển sang tab đó (dựng lại view với tab mới).
 * "Mở space" ở thư viện (Spec 162) gửi `state.openSpace` để tab Spaces mở sẵn form với Template đó. */
function AdminRoute({ devUser }: { devUser: string }) {
  const state = useLocation().state as { adminTab?: string; openSpace?: { template_id: string; version: number }; nonce?: number } | null;
  const navigate = useNavigate();
  return <AdminView key={state?.nonce ?? 0} devUser={devUser} initialTab={state?.adminTab} openSpace={state?.openSpace}
    onOpenTemplate={(agentId) => navigate('/template', { state: { focusAgent: agentId, nonce: Date.now() } })} />;
}

/** Trang Template của admin (mục ở thanh bên); `state.focusAgent` / `state.focusSkill` (chip skill, Spec 082) mở thẳng mục đó;
 * `state.templateId` (thư viện, Spec 162) mở Template org giữ mà không chạy (null = Template org đang dùng). */
function TemplateRoute({ devUser }: { devUser: string }) {
  const state = useLocation().state as { focusAgent?: string; focusSkill?: string; templateId?: string | null; nonce?: number } | null;
  const focusId = state?.focusAgent ? `agent:${state.focusAgent}` : state?.focusSkill ? `skill:${state.focusSkill}` : null;
  const focus = useMemo(() => (focusId ? { id: focusId, nonce: state?.nonce ?? 0 } : null), [focusId, state?.nonce]);
  const hasTemplate = state !== null && state.templateId !== undefined;
  const open = useMemo(() => (hasTemplate ? { id: state?.templateId ?? null, nonce: state?.nonce ?? 0 } : null),
    [hasTemplate, state?.templateId, state?.nonce]);
  return <AdminTemplatePage devUser={devUser} focus={focus} openTemplate={open} />;
}

/** Thư viện Template (Spec 162): `/library`, `/library/catalog/:entryId`, `/library/templates/:templateId`. */
function LibraryCatalogRoute({ devUser }: { devUser: string }) {
  const { entryId = '' } = useParams();
  return <LibraryCatalogDetail key={entryId} devUser={devUser} entryId={entryId} />;
}

function LibraryTemplateRoute({ devUser }: { devUser: string }) {
  const { templateId = '' } = useParams();
  return <LibraryTemplateDetail key={templateId} devUser={devUser} templateId={templateId} />;
}

/** Trang Tickets (Spec 065 §7): `/tickets/:number` mở thẳng ticket đó (deep link từ thông báo). */
function TicketsRoute({ devUser }: { devUser: string }) {
  const { number } = useParams();
  const navigate = useNavigate();
  // Bản nháp ticket điền sẵn (vd "Gửi ticket xin quyền" từ khung soạn khi agent chờ quyền); dùng một lần rồi xóa khỏi state.
  const location = useLocation();
  const draft = (location.state as { ticketDraft?: TicketDraft } | null)?.ticketDraft ?? null;
  const selected = number && /^\d+$/.test(number) ? Number(number) : null;
  return <TicketsView devUser={devUser} selected={selected} draft={draft}
    onDraftUsed={() => navigate(location.pathname, { replace: true, state: null })}
    onSelect={(next) => navigate(next == null ? '/tickets' : `/tickets/${next}`)} />;
}

/** `/connections` cũ (và URL quay về của OAuth connector, CAI_GOOGLE_MCP_RETURN_URL) → mục Kết nối trong Cài đặt, giữ query
 * `?connector=…&oauth=…` để trang Kết nối báo kết quả đăng nhập và mở hộp thoại chọn tool. */
function ConnectionsRedirect() {
  const { search, hash } = useLocation();
  return <Navigate to={`/settings/connectors${search}${hash}`} replace />;
}

const LOGIN_PATH = '/login';
const DEMO_LOGIN_PATH = '/demo/:accessCode';
/** Tạo tổ chức cho tài khoản Google chưa thuộc org nào (Spec 098); không cần phiên, theo cookie `cai_signup`. */
const SIGNUP_PATH = '/signup';
/** Nhận lời mời vào tổ chức (Spec 114); công khai, token ở phần `#` của link. */
const INVITE_PATH = '/invite';
/** Trang chủ sau đăng nhập; `/` chỉ là điểm vào: chưa đăng nhập → /login, đã đăng nhập → đây. */
const WORKSPACE_PATH = '/workspace';
/** Đường dẫn người có quyền Quản trị được vào (`/template`, `/connections` tự chuyển hướng sang Quản trị, Cài đặt). */
const ADMIN_ALLOWED_PATHS = ['/overview', '/admin', '/template', '/library', '/tickets', '/settings', '/connections', '/conversations',
  '/help'];
const isAdminPath = (path: string) => ADMIN_ALLOWED_PATHS.some((prefix) => path.startsWith(prefix));

/** Đích sau đăng nhập từ `?next=`; chỉ nhận đường dẫn nội bộ (không "//", không quay lại /login). */
function safeNextPath(search: string): string {
  const next = new URLSearchParams(search).get('next');
  if (!next || !next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\') || next.startsWith(LOGIN_PATH)) return WORKSPACE_PATH;
  return next;
}

/** Chưa đăng nhập: chuyển sang /login, giữ URL đang mở trong `next` để đăng nhập xong quay lại. */
function RedirectToLogin({ keepNext }: { keepNext: boolean }) {
  const location = useLocation();
  const next = `${location.pathname}${location.search}${location.hash}`;
  // Mở `/` hoặc trang chủ thì về /login trơn: đăng nhập xong mặc định đã vào workspace.
  const query = keepNext && next !== '/' && next !== WORKSPACE_PATH ? `?${new URLSearchParams({ next })}` : '';
  return <Navigate to={`${LOGIN_PATH}${query}`} replace />;
}

function DemoLoginRoute({ onSuccess }: { onSuccess: (principalId: PersonaId) => void }) {
  const { accessCode } = useParams();
  return <LoginView onSuccess={onSuccess} demoAccessCode={accessCode} />;
}

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  );
}

function AppRoutes() {
  const location = useLocation();
  // Phiên người mẫu (dev identity, sessionStorage); null nghĩa là chưa chọn người mẫu.
  const [session, setSession] = useState<PersonaId | null>(() => loadSession());
  // Spec 057: phiên Google theo cookie httpOnly — chỉ biết qua `GET /auth/me`. Có phiên Google thì nó thắng người mẫu
  // (backend cũng vậy: cookie thắng X-Dev-User). Chưa hỏi xong thì chưa dựng route để không nháy sang người mẫu.
  const [google, setGoogle] = useState<AuthMeView | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  // Vừa đăng xuất thì về /login trơn, không giữ trang cũ làm `next` cho người đăng nhập sau.
  const [loggedOut, setLoggedOut] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    // Lúc tải trang `api/boot.ts` đã hỏi (không chờ lượt vẽ đầu).
    (takeBootAuth() ?? getAuthMe(controller.signal))
      .then((me) => {
        if (controller.signal.aborted) return;
        if (me.auth_method === 'google' && me.principal_id) {
          setSessionAuth('google');
          setGoogle(me);
        } else {
          setSessionAuth('dev');
        }
      })
      // 401/404 (chưa có phiên, backend cũ chưa có route) hay lỗi mạng: dùng luồng người mẫu như trước.
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setSessionAuth('dev');
        if (asApiError(cause).code === 'preview_access_required') {
          clearSession();
          setSession(null);
        }
      })
      .finally(() => { if (!controller.signal.aborted) setAuthChecked(true); });
    return () => controller.abort();
  }, []);

  // Đăng nhập người mẫu: lưu phiên và đặt devUser.
  const handleSelectUser = useCallback((principalId: PersonaId) => {
    if (google) return; // Phiên Google: không đổi người bằng bộ chọn (cookie thắng header ở backend).
    saveSession(principalId);
    setLoggedOut(false);
    setSession(principalId);
  }, [google]);

  const handleLogout = useCallback(async () => {
    // Spec 168 §4: máy dùng chung — thiết bị này thôi nhận push của người vừa đăng xuất (cần phiên còn hiệu lực).
    const leaving = google?.principal_id ?? session;
    if (leaving) {
      await Promise.race([forgetPushOnLogout({ devUser: leaving }),
        new Promise((resolve) => { setTimeout(resolve, 2000); })]);
    }
    if (google) {
      // Thu hồi phiên ở server rồi mới về /login; lỗi (mạng, phiên đã hết hạn) vẫn đăng xuất phía client.
      try { await logoutSession(); } catch { /* bỏ qua */ }
      setSessionAuth('dev');
      setGoogle(null);
    }
    clearSession();
    clearApiResourceCache();
    setLoggedOut(true);
    setSession(null);
    // Cố ý không đụng data-theme: màn đăng nhập giữ nguyên theme đang dùng.
  }, [google, session]);

  const handleLogoutClick = useCallback(() => { void handleLogout(); }, [handleLogout]);

  const principal = google?.principal_id ?? session;
  const routerNavigate = useNavigate();
  // Org nhớ trong phiên đã không còn (space bị tắt, bị bỏ khỏi space): trang đang mở thuộc org đó, về trang chủ của org gốc.
  const orgSelection = useOrgSelection(authChecked ? principal : null, () => { void routerNavigate(WORKSPACE_PATH, { replace: true }); });
  const switchOrg = useCallback((orgId: string) => {
    orgSelection.switchTo(orgId);
    // Trang đang mở (hội thoại, việc…) thuộc org cũ: về trang chủ của org mới.
    void routerNavigate(WORKSPACE_PATH);
  }, [orgSelection, routerNavigate]);

  if (!authChecked || !orgSelection.ready) return null;

  const authMethod: AuthMethod = google ? 'google' : 'dev';
  const persona = google ? sessionPersona(google) : principal ? DEV_PERSONAS[principal] : undefined;

  // Điều hướng suy từ state (không gọi navigate trong handler): React Router 7 chạy navigate trong
  // transition nên có thể commit lệch với setSession.
  return (
    <Routes>
      <Route
        path={LOGIN_PATH}
        element={principal === null
          ? <LoginView onSuccess={handleSelectUser} next={safeNextPath(location.search)} />
          : <Navigate to={safeNextPath(location.search)} replace />}
      />
      <Route path={DEMO_LOGIN_PATH} element={principal === null
        ? <DemoLoginRoute onSuccess={handleSelectUser} />
        : <Navigate to={WORKSPACE_PATH} replace />} />
      <Route path={SIGNUP_PATH} element={<SignupView />} />
      <Route path={INVITE_PATH} element={<React.Suspense fallback={null}><InviteView /></React.Suspense>} />
      <Route
        path="*"
        element={principal === null || !persona
          ? <RedirectToLogin keepNext={!loggedOut} />
          : (
            <WorkspaceApp
              // Đổi org dựng lại cả workspace: mọi dữ liệu (hội thoại, việc, agent, stream) thuộc org đang chọn.
              key={`${authMethod}:${principal}:${orgSelection.org ?? ''}`}
              devUser={principal}
              persona={persona}
              authMethod={authMethod}
              googleEmail={google?.google_email ?? null}
              onLogout={handleLogoutClick}
              orgs={orgSelection.orgs}
              onSwitchOrg={switchOrg}
            />
          )}
      />
    </Routes>
  );
}

/**
 * Org đang làm việc của người ở nhiều org (Spec 087 §7). Hỏi `GET /auth/memberships` trước khi dựng workspace để mọi
 * request đầu tiên đã mang `X-CAI-Org` đúng; org nhớ trong phiên tab (`auth/orgSelection`) chỉ dùng khi người đó còn là
 * thành viên, không thì về org gốc. Lỗi (backend cũ, mạng) → không chọn org, như trước Spec 087.
 */
function useOrgSelection(principal: string | null, onFallback?: () => void) {
  const fallback = useRef(onFallback);
  fallback.current = onFallback;
  const [state, setState] = useState<{ principal: string | null; ready: boolean; orgs: OrgMembership[]; org: string | null }>(
    { principal: null, ready: principal === null, orgs: [], org: null });

  useEffect(() => {
    setCurrentOrg(null);
    if (principal === null) {
      setState({ principal: null, ready: true, orgs: [], org: null });
      return undefined;
    }
    setState({ principal, ready: false, orgs: [], org: null });
    const controller = new AbortController();
    (takeBootMemberships(principal) ?? getMemberships(principal, controller.signal))
      .then((page) => {
        if (controller.signal.aborted) return;
        const items = page.items;
        const { org, root, saved } = pickOrg(principal, items);
        if (saved && org !== saved) {
          saveOrg(principal, null);
          fallback.current?.();
        }
        setCurrentOrg(org && org !== root ? org : null);
        // Mở thẳng một hội thoại (F5, deep link): đọc nội dung ngay khi biết org, các lần đọc khác lúc vào app chờ nó
        // (Spec 140 D16).
        const opened = conversationSlug(window.location.pathname);
        if (opened && opened !== 'new' && !(saved && org !== saved)) holdUntilShown(prefetchConversation(opened, principal));
        setState({ principal, ready: true, org, orgs: items.map((item) => ({ ...item, current: item.org_id === org })) });
      })
      .catch(() => {
        if (!controller.signal.aborted) setState({ principal, ready: true, orgs: [], org: null });
      });
    return () => controller.abort();
  }, [principal]);

  const switchTo = useCallback((orgId: string) => {
    setState((current) => {
      if (current.principal === null || !current.orgs.some((item) => item.org_id === orgId)) return current;
      const root = current.orgs[0]?.org_id ?? null;
      saveOrg(current.principal, orgId === root ? null : orgId);
      setCurrentOrg(orgId === root ? null : orgId);
      clearApiResourceCache();
      return { ...current, org: orgId, orgs: current.orgs.map((item) => ({ ...item, current: item.org_id === orgId })) };
    });
  }, []);

  // Chưa hỏi xong cho người hiện tại (vừa đăng nhập/đổi người) thì chưa sẵn sàng.
  const ready = state.ready && state.principal === principal;
  return useMemo(() => ({ ready, orgs: state.orgs, org: state.org, switchTo }), [ready, state.orgs, state.org, switchTo]);
}

function WorkspaceApp({
  devUser,
  persona,
  authMethod,
  googleEmail,
  onLogout,
  orgs,
  onSwitchOrg,
}: {
  /** Principal id của người đang dùng (người mẫu hoặc phiên Google); client chỉ gửi X-Dev-User với người mẫu. */
  devUser: PersonaId;
  persona: Persona;
  authMethod: AuthMethod;
  /** Email Google của phiên đăng nhập Google (null với người mẫu). */
  googleEmail: string | null;
  onLogout: () => void;
  orgs: OrgMembership[];
  onSwitchOrg: (orgId: string) => void;
}) {
  // --- Điều hướng và giao diện ---
  const { t, i18n } = useTranslation();
  const routerNavigate = useNavigate();
  const location = useLocation();
  // Điều hướng do người dùng bấm (mục nav, mở hội thoại/việc/thông báo): crossfade vùng nội dung (lib/routeTransition.ts).
  // Điều hướng nội bộ (đồng bộ URL ↔ hội thoại, `replace`) dùng `routerNavigate`, không có hiệu ứng.
  const navigate = useCallback((to: string, options?: NavigateOptions) => {
    withRouteTransition(() => { void routerNavigate(to, options); });
  }, [routerNavigate]);
  // Route mới đã commit (trước khi trình duyệt vẽ): view transition chụp ảnh "sau" ngay lúc này.
  useLayoutEffect(() => { notifyRouteCommitted(); }, [location.key]);
  const currentPage = navPageFromPath(location.pathname);
  const conversationIdParam = conversationSlug(location.pathname);
  // Spec 037: `/conversations/<id>/threads/<thread>` mở trao đổi giữa agent (chỉ xem) của hội thoại đó.
  const activeThreadId = threadIdFromPath(location.pathname);
  // URL hiện hành cho callback async: kết quả tải về sau khi URL đã đổi thì bỏ, không mở lại hội thoại cũ.
  const conversationIdParamRef = useRef(conversationIdParam);
  conversationIdParamRef.current = conversationIdParam;
  const [selectedMemberId, setSelectedMemberId] = useState<string | null>(null);
  const [selectedTask, setSelectedTask] = useState<TaskView | null>(null);
  // Agent chọn trên sơ đồ phân cấp (Workspace): hồ sơ theo cấu hình agent ở Inspector.
  const [selectedRegistryAgentId, setSelectedRegistryAgentId] = useState<string | null>(null);
  // "Cấu hình agent" (Inspector): mở hồ sơ agent ở tab Cấu hình trong trang Thành viên; `seq` để bấm lại cùng agent vẫn mở.
  const [configureRequest, setConfigureRequest] = useState<{ agentId: string; seq: number } | null>(null);
  const [isInspectorOpen, setIsInspectorOpen] = useState(false);
  // Drawer sidebar trên mobile (< 768px); không dùng ở desktop — xem `.sidebar-mobile-open` trong styles.css.
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);
  // Desktop: thu sidebar để nhường chỗ cho nội dung; chỉ là tiện ích của người xem, nhớ trong trình duyệt.
  // Desktop: thu/hiện cột sidebar (store riêng + hiệu ứng trượt, lib/sidebarCollapse.ts — không render lại App).
  const toggleSidebar = useCallback(() => {
    // < 768px: sidebar là drawer (mở/đóng); desktop: thu/hiện cột sidebar.
    if (window.matchMedia?.('(max-width: 767px)').matches) { setIsMobileSidebarOpen((value) => !value); return; }
    toggleSidebarCollapsed();
  }, []);
  const [isNewTaskModalOpen, setIsNewTaskModalOpen] = useState(false);
  // Hộp giao việc là chunk riêng: dựng từ lần mở đầu tiên, sau đó giữ để hiệu ứng đóng (usePresence) vẫn chạy.
  const [newTaskModalUsed, setNewTaskModalUsed] = useState(false);
  useEffect(() => { if (isNewTaskModalOpen) setNewTaskModalUsed(true); }, [isNewTaskModalOpen]);
  const [activeProposalId, setActiveProposalId] = useState<string | null>(null);
  // Inspector cần mount trước rồi mới thêm class "open" ở khung hình sau (để CSS transition
  // chạy từ trạng thái đóng), và giữ mount thêm INSPECTOR_SLIDE_MS sau khi đóng để animation
  // trượt ra kịp chạy hết thay vì panel biến mất tức thì.
  const isInspectorRelevantPage = !INSPECTOR_IRRELEVANT_PAGES.includes(currentPage);
  // Workspace Intelligent UI (bản thử): thư viện widget nằm ở Inspector khi không chọn task/member/agent.
  const [widgetLibraryOpen, setWidgetLibraryOpen] = useState(false);
  const showWidgetLibrary = widgetLibraryOpen && currentPage === 'workspace';
  const hasInspectorContent = Boolean(selectedTask || selectedMemberId || selectedRegistryAgentId || showWidgetLibrary);
  const wantInspectorOpen = isInspectorOpen && isInspectorRelevantPage && hasInspectorContent;
  const [isInspectorMounted, setIsInspectorMounted] = useState(wantInspectorOpen);
  const [isInspectorSlidIn, setIsInspectorSlidIn] = useState(false);
  // Trượt xong mới "dock" (wrap nhận độ rộng): nội dung co lại một lần thay vì ở mọi khung hình
  // của animation — xem chú thích .inspector-wrap trong styles.css.
  const [isInspectorDocked, setIsInspectorDocked] = useState(false);
  // Đang trượt ra: giữ panel hiện (tràn khỏi wrap) cho tới khi trượt xong, không bị cắt ngay khi bỏ "open".
  const [isInspectorClosing, setIsInspectorClosing] = useState(false);
  // Độ rộng kéo được: min là mặc định trong styles.css (--sidebar-width, --inspector-width).
  const sidebarWidth = usePanelWidth('cai.sidebar.width', SIDEBAR_MIN_WIDTH);
  const inspectorWidth = usePanelWidth('cai.inspector.width', 320);
  const rafRef = useRef<number>(0);
  const mainRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (wantInspectorOpen) {
      setIsInspectorClosing(false);
      setIsInspectorMounted(true);
      let dockTimer = 0;
      // Hai rAF lồng nhau: khung hình "đóng" phải được vẽ trước khi bật class "open".
      const raf1 = requestAnimationFrame(() => {
        const raf2 = requestAnimationFrame(() => {
          setIsInspectorSlidIn(true);
          dockTimer = window.setTimeout(() => setIsInspectorDocked(true), INSPECTOR_SLIDE_MS);
        });
        rafRef.current = raf2;
      });
      rafRef.current = raf1;
      return () => { cancelAnimationFrame(rafRef.current); window.clearTimeout(dockTimer); };
    }
    // Đóng: bỏ dock trước (nội dung giãn lại một lần), panel trượt ra đè lên nội dung.
    setIsInspectorDocked(false);
    setIsInspectorSlidIn(false);
    setIsInspectorClosing(true);
    const timer = setTimeout(() => { setIsInspectorMounted(false); setIsInspectorClosing(false); }, INSPECTOR_SLIDE_MS);
    return () => clearTimeout(timer);
  }, [wantInspectorOpen]);

  const currentPersona = persona;
  // Phiên Google: bộ chọn ở sidebar chỉ có chính mình (không đổi người được); người mẫu: cả danh sách như trước.
  const directory = useDirectoryResource(devUser);
  // Agent ghim (Spec 040): một trạng thái chung cho sidebar và màn hội thoại mới.
  const pinnedAgents = usePinnedAgentsState(devUser);
  const hiddenAgents = useHiddenAgentsState(devUser);
  // Chế độ duyệt (Spec 054): một trạng thái chung cho chip cạnh ô nhập và trang Cài đặt.
  const approvalMode = useApprovalModeState(devUser);
  // Spec 140 D7: ngôn ngữ đã lưu ở tài khoản thắng ngôn ngữ của trình duyệt này (máy mới mở đúng ngôn ngữ đã chọn).
  const accountLocale = approvalMode.locale;
  useEffect(() => {
    if (accountLocale && !i18n.language.startsWith(accountLocale)) void changeLanguage(accountLocale);
  }, [accountLocale, i18n]);
  // Spec 140 §8c (ST-3): múi giờ đã chọn ở tài khoản cho mọi ngày giờ của app. Đặt ngay khi vẽ (gán lặp lại vô hại) để
  // các màn con vẽ cùng lần đã theo múi giờ mới.
  setUserTimeZone(approvalMode.timezone);
  // Menu "/" trong chat: skill đang bind của agent đích (skill_options của cấu hình), chỉ gọi khi gõ "/".
  const loadAgentSkills = useCallback(
    (agentId: string, signal: AbortSignal) => getAgentConfiguration(agentId, { devUser, signal }).then((config) => {
      const options = config.skill_options ?? [];
      return config.skill_ids.map((id) => options.find((option) => option.skill_id === id)
        ?? { skill_id: id, name: id, description: '' });
    }),
    [devUser]
  );

  const stream = useWorkspaceStream(devUser);
  // Spec 140 D16: các màn hay dùng là chunk riêng; tải trước lúc trình duyệt rảnh sau lần vẽ đầu.
  useEffect(() => prefetchCommonPages(), []);
  // Tab trình duyệt ẩn: event SSE không làm đọc lại task/thông báo/hội thoại; hiện lại thì đọc bù một lần.
  const liveRevision = useVisibleRevision(stream.revision);
  // Mục "Quản trị" chỉ hiện khi API cho phép (Spec 013 §5): thử GET /admin/overview, 403 thì ẩn.
  // Người có quyền Quản trị chỉ dùng Quản trị, Tickets, Cài đặt và hội thoại với trợ lý quản trị: các trang còn lại chuyển về /admin
  // (khi đã biết chắc, không nháy lúc thăm dò).
  const adminAccess = useAdminAccessState(devUser);
  const canViewAdmin = adminAccess === 'yes';
  const ticketAccess = useTicketAccessState(devUser);
  const canUseTickets = ticketAccess === 'yes';
  // Mục "Cài đặt" hiện cho mọi member (Spec 032: phần "Tài khoản Google của bạn" ai cũng dùng được); từng mục
  // con tự probe quyền (403 thì ẩn): Model (Spec 033) và phần quản trị Kết nối (Spec 016 §5).

  // --- Dữ liệu thật ---
  // Task load theo trang: revision bump chỉ đọc lại trang đầu, "Tải thêm" mới kéo trang kế.
  const tasksResource = useTaskList(
    devUser, [liveRevision], stream.status === 'fallback' ? POLL_INTERVAL_MS : undefined
  );
  const tasks: TaskView[] = tasksResource.tasks;

  // Spec 096: "Cần bạn xử lý" đọc thông báo chưa đọc; chuông đọc lại lịch sử chỉ khi bảng đang mở (đóng thì event không
  // làm đọc lại), số trên chuông do server đếm. Mỗi lần đọc, server đánh dấu đọc thông báo mà việc đi kèm đã đóng.
  const [bellOpen, setBellOpen] = useState(false);
  const notificationPollMs = stream.status === 'fallback' ? POLL_INTERVAL_MS : undefined;
  const unreadNotificationsResource = useApiResource(
    (signal) => listNotifications({ devUser, signal, unread: true }),
    [devUser, liveRevision], notificationPollMs, `notifications:unread:${devUser}`
  );
  const notificationsResource = useApiResource(
    (signal) => listNotifications({ devUser, signal }),
    [devUser, bellOpen ? liveRevision : 'closed'], bellOpen ? notificationPollMs : undefined, `notifications:${devUser}`
  );
  const unreadCountResource = useApiResource(
    (signal) => getUnreadNotificationCount({ devUser, signal }),
    [devUser, liveRevision, bellOpen], notificationPollMs, `notifications:unread-count:${devUser}`
  );
  const { reload: reloadUnreadNotifications } = unreadNotificationsResource;
  const { reload: reloadNotificationHistory } = notificationsResource;
  const { reload: reloadUnreadCount } = unreadCountResource;
  const reloadNotifications = useCallback(() => {
    reloadUnreadNotifications(); reloadNotificationHistory(); reloadUnreadCount();
  }, [reloadUnreadNotifications, reloadNotificationHistory, reloadUnreadCount]);
  // Spec 065 §8 (sửa đổi 12/10/2026): UI yêu cầu sửa Template của Spec 058 đã tháo → thông báo của nó (chuông, mục "Việc"
  // của Workspace) cũng ẩn theo cùng cờ; dữ liệu/route giữ nguyên.
  const notifications: NotificationView[] = useMemo(() => withoutTemplateChanges(notificationsResource.data?.items),
    [notificationsResource.data]);
  const unreadNotifications: NotificationView[] = useMemo(
    () => withoutTemplateChanges(unreadNotificationsResource.data?.items), [unreadNotificationsResource.data]);

  const selectedTaskId = selectedTask?.task_id ?? null;
  const taskDetailResource = useApiResource<TaskView | null>(
    (signal) => (selectedTaskId ? getTask(selectedTaskId, { devUser, signal }) : Promise.resolve(null)),
    [selectedTaskId, devUser, liveRevision], undefined, `task:${devUser}:${selectedTaskId}`
  );

  const conversationsResource = useApiResource(
    signal => listConversations({ devUser, signal, first: true }), [devUser, liveRevision], undefined, `conversations:${devUser}`
  );
  // Spec 055: phòng mà người dùng là thành viên (theo role của Template hiện hành).
  const roomsResource = useApiResource(
    signal => listRooms({ devUser, signal }), [devUser], undefined, `rooms:${devUser}`
  );
  const rooms: RoomView[] = roomsResource.data?.items ?? NO_ROOMS;
  // Agent đích mặc định: agent gửi việc gần nhất → agent ghim đầu tiên → agent điều phối đỉnh tuyến báo cáo; tính lại khi
  // danh bạ/ghim tải xong.
  const defaultAgentId = defaultTargetAgent(directory.agents, directory.members,
    { lastUsed: readLastTargetAgent(devUser), pins: pinnedAgents.pins });
  const chat = useConversation(devUser, () => {
    tasksResource.reload(); reloadNotifications(); conversationsResource.reload();
  }, { revision: liveRevision, fallback: stream.status === 'fallback' }, defaultAgentId);
  const { conversation, targetAgentId, setTargetAgentId, history, outbox, requests, runs,
    sending, error: conversationError, polling, pollExhausted, startPolling, sendMessage } = chat;
  const currentRoom = conversation ? rooms.find((item) => item.conversation_id === conversation.conversation_id) : undefined;
  // URL là một hội thoại có sẵn mà hội thoại đó chưa mở xong (F5, deep link, mở từ thông báo).
  const openingConversation = !!conversationIdParam && conversationIdParam !== 'new'
    && conversation?.conversation_id !== conversationIdParam;

  // Đổi trang thì tự đóng Inspector và drawer sidebar mobile.
  const changePage = useCallback((page: NavPage) => {
    setIsInspectorOpen(false);
    setIsMobileSidebarOpen(false);
    navigate(pathForPage(page));
  }, [navigate]);

  // "Cấu hình agent" (Inspector): sang trang Thành viên, mở hồ sơ agent ở tab Cấu hình.
  const configureAgent = useCallback((agentId: string) => {
    setSelectedMemberId(agentId);
    setConfigureRequest((current) => ({ agentId, seq: (current?.seq ?? 0) + 1 }));
    changePage('members');
  }, [changePage]);

  // "Xem tất cả công việc": mở màn Nhiệm vụ ở tab "Tất cả được xem" (task mình giao nằm ngoài "Giao cho tôi").
  const openAllTasks = useCallback(() => {
    setIsInspectorOpen(false);
    setIsMobileSidebarOpen(false);
    navigate(pathForPage('tasks'), { state: { taskScope: 'all' satisfies TaskScope } });
  }, [navigate]);
  const openTickets = useCallback(() => {
    setIsInspectorOpen(false);
    setIsMobileSidebarOpen(false);
    navigate('/tickets');
  }, [navigate]);
  const requestedTaskScope = (location.state as { taskScope?: TaskScope } | null)?.taskScope;

  const goToConversation = useCallback((conversationId: string) => {
    setIsInspectorOpen(false);
    setIsMobileSidebarOpen(false);
    navigate(`/conversations/${conversationId}`);
  }, [navigate]);

  const openThread = useCallback((conversationId: string, threadId: string) => {
    setIsInspectorOpen(false);
    setIsMobileSidebarOpen(false);
    navigate(threadPath(conversationId, threadId));
  }, [navigate]);

  // Đóng drawer sidebar mobile bằng phím Escape.
  useEffect(() => {
    if (!isMobileSidebarOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setIsMobileSidebarOpen(false);
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [isMobileSidebarOpen]);

  // "Giao việc mới" và composer workspace: luôn mở chat mới cho lượt giao việc, gửi tới agent đã chọn
  // (không truyền thì dùng agent đích hiện hành).
  // Vào "new" từ nút trong app (đã dọn hội thoại đang mở): hội thoại có ngay sau đó là hội thoại mới. Điều hướng chạy trong
  // transition nên lúc effect thấy trang "new", "Giao việc" ở Trang chính có thể đã tạo xong hội thoại; không có cờ này thì
  // hội thoại vừa tạo bị coi là hội thoại cũ và URL kẹt ở /conversations/new (F5 mất hội thoại).
  const freshNewEntryRef = useRef(false);
  const handleAssignWork = useCallback(
    (prompt: string, agentId?: string) => {
      chat.openConversation(null);
      freshNewEntryRef.current = true;
      changePage('conversation');
      void sendMessage(prompt, { newConversation: true, targetAgentId: agentId });
    },
    [sendMessage, changePage, chat.openConversation]
  );

  const [notificationActionError, setNotificationActionError] = useState<ApiError | null>(null);

  const handleMarkNotificationRead = useCallback(
    async (notificationId: string) => {
      setNotificationActionError(null);
      try {
        // Idempotent theo contract: gọi lại giữ nguyên read_at lần đầu.
        await markNotificationRead(notificationId, { devUser });
      } catch (cause) {
        setNotificationActionError(asApiError(cause));
      } finally {
        reloadNotifications();
      }
    },
    [devUser, reloadNotifications]
  );

  const handleMarkAllNotificationsRead = useCallback(
    async () => {
      setNotificationActionError(null);
      try {
        // Spec 096 §2: một request cho mọi thông báo chưa đọc.
        await markAllNotificationsReadApi({ devUser });
      } catch (cause) {
        setNotificationActionError(asApiError(cause));
      } finally {
        reloadNotifications();
      }
    },
    [devUser, reloadNotifications]
  );

  // Chỉ tải + mở hội thoại theo id; điều hướng URL do goToConversation/effect đồng bộ bên dưới lo.
  const openConversationById = useCallback(async (id: string) => {
    setNotificationActionError(null);
    // Nội dung hội thoại đọc song song với danh sách (Spec 140 D16): lượt poll đầu sau khi mở dùng bản này.
    chat.prefetchConversation(id);
    try {
      // Cùng request với danh sách ở thanh bên khi cả hai đọc lúc vào app (F5, deep link): một lần đọc nặng thay vì hai,
      // và không đọc lại danh sách sau khi mở (Spec 140 D16, LCP của hội thoại).
      const page = await readShared(`conversations:${devUser}`, (signal) => listConversations({ devUser, signal, first: true }));
      if (conversationIdParamRef.current !== id) return; // URL đã sang hội thoại khác trong lúc tải
      let item = page.items.find(item => item.conversation_id === id);
      if (!item) {
        // Spec 055: hội thoại phòng không nằm trong danh sách hội thoại riêng.
        const room = (await listRooms({ devUser, first: true })).items.find((entry) => entry.conversation_id === id);
        if (conversationIdParamRef.current !== id) return;
        if (room) item = roomConversation(room, id);
      }
      if (!item) throw new ApiError(404, { message: t('conversation.notFound') });
      chat.openConversation(item);
    } catch (cause) { setNotificationActionError(asApiError(cause)); }
  }, [devUser, chat.openConversation, chat.prefetchConversation, t]);

  // URL là nguồn sự thật cho hội thoại đang mở: khớp :conversationId với F5/deep link, và đẩy id
  // thật lên URL sau khi sendMessage tạo conversation mới từ "/conversations/new".
  // Chỉ phản ứng khi URL đổi: React Router 7 điều hướng trong transition nên state (hội thoại mới chọn,
  // hội thoại rỗng) commit trước URL; nếu so state với URL cũ ở khung hình đó, effect sẽ mở lại hội thoại
  // cũ và nút "Hội thoại mới"/mục sidebar như không có tác dụng, còn view bị remount qua lại.
  const syncedParamRef = useRef<string | null>(null);
  // Hội thoại đang mở lúc vào "/conversations/new": chỉ hội thoại tạo sau đó mới được đẩy lên URL.
  const newEntryConversationRef = useRef<string | null>(null);
  useEffect(() => {
    if (currentPage !== 'conversation') { syncedParamRef.current = null; return; }
    const param = conversationIdParam || 'new';
    const entered = syncedParamRef.current !== param;
    syncedParamRef.current = param;
    if (param === 'new') {
      if (entered) {
        newEntryConversationRef.current = freshNewEntryRef.current ? null : conversation?.conversation_id ?? null;
        freshNewEntryRef.current = false;
      }
      if (conversation && conversation.conversation_id !== newEntryConversationRef.current) {
        routerNavigate(`/conversations/${conversation.conversation_id}`, { replace: true });
      }
      return;
    }
    freshNewEntryRef.current = false;
    if (entered && conversation?.conversation_id !== param) void openConversationById(param);
  }, [currentPage, conversationIdParam, conversation, routerNavigate, openConversationById]);

  const handleSelectTask = useCallback((task: TaskView) => {
    setSelectedTask(task);
    setIsInspectorOpen(true);
  }, []);

  const openTaskById = useCallback(async (taskId: string) => {
    setNotificationActionError(null);
    try {
      const target = tasks.find((task) => task.task_id === taskId) ?? await getTask(taskId, { devUser });
      changePage('tasks');
      handleSelectTask(target);
    } catch (cause) { setNotificationActionError(asApiError(cause)); }
  }, [tasks, devUser, changePage, handleSelectTask]);

  const handleOpenNotificationTarget = useCallback(
    (notification: NotificationView) => {
      if (!notification.read_at) void handleMarkNotificationRead(notification.notification_id);
      if (CONVERSATION_KINDS.includes(notification.kind)) {
        goToConversation(notification.target_ref);
      } else if (notification.kind.startsWith('org.usage.')) {
        // Spec 122 §4: admin nhận cảnh báo hạn mức chi tiêu → mở Cài đặt › Sử dụng.
        setIsInspectorOpen(false); setIsMobileSidebarOpen(false);
        navigate('/settings/usage');
      } else if (notification.kind === 'template_change.requested') {
        // Spec 058 §12: admin có yêu cầu sửa Template chờ duyệt → mở tab duyệt.
        setIsInspectorOpen(false); setIsMobileSidebarOpen(false);
        navigate(pathForPage('admin'), { state: { adminTab: 'changes' } });
      } else if (notification.kind.startsWith('approval')) {
        setActiveProposalId(notification.target_ref);
      } else if (TASK_KINDS.includes(notification.kind)) {
        void openTaskById(notification.target_ref);
      } else if (TICKET_KINDS.includes(notification.kind)) {
        const number = ticketNumber(notification.target_ref);
        setIsInspectorOpen(false); setIsMobileSidebarOpen(false);
        navigate(number == null ? '/tickets' : `/tickets/${number}`);
      } else if (notification.kind.startsWith('org.export_') || notification.kind.startsWith('org.deletion_')) {
        // Spec 113: bản xuất dữ liệu xong/lỗi (target_ref = export_id), lịch xóa tổ chức (target_ref = org gốc) → Cài đặt ›
        // Dữ liệu; người không có quyền mục này về trang Cài đặt đầu tiên của họ.
        setIsInspectorOpen(false); setIsMobileSidebarOpen(false);
        navigate('/settings/data');
      }
    },
    [goToConversation, openTaskById, handleMarkNotificationRead, navigate, changePage]
  );

  const handleSelectMember = useCallback((memberId: string) => {
    setSelectedMemberId(memberId);
    setSelectedRegistryAgentId(null);
    setSelectedTask(null);
    setIsInspectorOpen(true);
  }, []);

  const handleSelectRegistryAgent = useCallback((agentId: string) => {
    setSelectedRegistryAgentId(agentId);
    setSelectedMemberId(null);
    setSelectedTask(null);
    setIsInspectorOpen(true);
  }, []);

  const openConversation = useCallback((item: ConversationResource) => {
    chat.openConversation(item);
    goToConversation(item.conversation_id);
  }, [chat.openConversation, goToConversation]);

  // Spec 055: mở phòng — lần đầu tạo hội thoại của phòng ở server (`POST /rooms/{id}/open`), rồi mở như hội thoại.
  const openRoomConversation = useCallback(async (room: RoomView) => {
    setNotificationActionError(null);
    try {
      const opened = room.conversation_id ? room : await openRoom(room.room_id, { devUser });
      openConversation(roomConversation(opened, opened.conversation_id!));
      if (!room.conversation_id) roomsResource.reload();
    } catch (cause) { setNotificationActionError(asApiError(cause)); }
  }, [devUser, openConversation, roomsResource.reload]);

  const shareRoomMessage = useCallback(async (messageId: string) => {
    await shareMessage(messageId, { devUser });
    startPolling();
  }, [devUser, startPolling]);

  const startAgentConversation = useCallback(async (agentId: string) => {
    setNotificationActionError(null);
    try {
      const created = await createConversation(agentId, { devUser });
      openConversation(created);
      conversationsResource.reload();
    } catch (cause) { setNotificationActionError(asApiError(cause)); }
  }, [devUser, openConversation, conversationsResource.reload]);

  const refreshTasks = useCallback(() => {
    taskDetailResource.reload(); tasksResource.reload(); reloadNotifications();
  }, [taskDetailResource.reload, tasksResource.reload, reloadNotifications]);

  // Prop ổn định cho Sidebar/ShellChrome (React.memo): arrow inline tạo hàm mới mỗi render làm memo vô tác dụng.
  // Spec 140 §1: hội thoại mở sẵn cho routine chưa chạy lần nào (routine từ Template bắt đầu tắt) chưa phải hội thoại của
  // người xem: thanh bên, Trang chính, bảng lệnh không hiện, thẻ "Bắt đầu" không tính; "Mở" ở Hoạt động vẫn mở (đọc theo id).
  const conversationData = conversationsResource.data;
  const conversationItems = useMemo(() => {
    const items = conversationData?.items ?? NO_CONVERSATIONS;
    return items.some((item) => item.awaiting_routine) ? items.filter((item) => !item.awaiting_routine) : items;
  }, [conversationData]);
  // Spec 140 §6 (AC-3): đang xem hội thoại thì báo đã đọc tới tin cuối; danh sách còn ghi "chưa đọc" thì tải lại.
  const conversationItemsRef = useRef(conversationItems);
  conversationItemsRef.current = conversationItems;
  const { reload: reloadConversations } = conversationsResource;
  const unreadNotificationsRef = useRef(unreadNotifications);
  unreadNotificationsRef.current = unreadNotifications;
  const onConversationMarked = useCallback((conversationId: string) => {
    if (conversationItemsRef.current.some((item) => item.conversation_id === conversationId && item.unread)) {
      reloadConversations();
    }
    // Spec 168 §1: "agent đã trả lời bạn" tự đóng khi đã xem hội thoại; đọc lại để chuông bỏ thông báo đó ngay.
    if (unreadNotificationsRef.current.some((item) => item.kind === 'request.finished' && item.target_ref === conversationId)) {
      reloadNotifications();
    }
  }, [reloadConversations, reloadNotifications]);
  useMarkConversationRead({ devUser, conversationId: conversation?.conversation_id, history,
    active: currentPage === 'conversation', onMarked: onConversationMarked });
  const startNewConversation = useCallback((agentId?: string) => {
    chat.openConversation(null);
    freshNewEntryRef.current = true;
    if (agentId) setTargetAgentId(agentId);
    changePage('conversation');
  }, [chat.openConversation, setTargetAgentId, changePage]);
  // Xóa (mềm) hội thoại riêng: lỗi ném lại cho Sidebar hiện dưới dòng. Đang mở đúng hội thoại đó → về hội thoại mới với
  // cùng agent (đang ở trang hội thoại) hoặc chỉ bỏ chọn (trang khác), để không còn hiện nội dung đã xóa.
  const activeConversationId = conversation?.conversation_id ?? null;
  const removeConversation = useCallback(async (item: ConversationResource) => {
    await deleteConversation(item.conversation_id, { devUser });
    if (item.conversation_id === activeConversationId) {
      if (currentPage === 'conversation') startNewConversation(item.target_agent_id);
      else chat.openConversation(null);
    }
    conversationsResource.reload();
  }, [devUser, activeConversationId, currentPage, startNewConversation, chat.openConversation,
    conversationsResource.reload]);
  // Spec 140 D18: đổi tên hội thoại riêng; lỗi ném lại cho Sidebar (toast theo mã), luôn đọc lại danh sách.
  const renameConversationItem = useCallback(async (item: ConversationResource, title: string | null) => {
    try {
      await renameConversation(item.conversation_id, title, item.version, { devUser });
    } finally {
      conversationsResource.reload();
    }
  }, [devUser, conversationsResource.reload]);

  // --- Bảng lệnh và phím tắt (Spec 140 §3; north-star NV-1..NV-3, CV-16) ---
  // Trạng thái mở của bảng lệnh, phím tắt, góp ý nằm trong WorkspaceDialogs: mở/đóng không vẽ lại cả khung app (INP).
  const dialogs = useRef<WorkspaceDialogsHandle>(null);
  const openPalette = useCallback(() => { setIsMobileSidebarOpen(false); dialogs.current?.open('palette'); }, []);
  const showShortcuts = useCallback(() => dialogs.current?.open('shortcuts'), []);
  // Spec 140 §7: góp ý mở từ menu tài khoản, bảng lệnh và trang Trợ giúp.
  const openFeedback = useCallback(() => { setIsMobileSidebarOpen(false); dialogs.current?.open('feedback'); }, []);
  const currentOrgName = orgs.find((org) => org.current)?.name ?? orgs[0]?.name ?? '';
  const supportUser = `${currentPersona.full} (${devUser})`;
  const settingsSections = useSettingsSections(devUser).visible;
  const resolvedTheme = useResolvedTheme();
  const goToPath = useCallback((path: string) => {
    setIsInspectorOpen(false);
    setIsMobileSidebarOpen(false);
    navigate(path);
  }, [navigate]);
  const toggleLanguage = useCallback(() => {
    const next = i18n.language.startsWith('en') ? 'vi' : 'en';
    void changeLanguage(next);
    if (approvalMode.loaded && approvalMode.locale !== next) void approvalMode.setLocale(next);
  }, [i18n, approvalMode]);
  const toggleTheme = useCallback(() => setThemePreference(resolvedTheme === 'dark' ? 'light' : 'dark'), [resolvedTheme]);
  const openMemberFromPalette = useCallback((memberId: string) => {
    changePage('members');
    handleSelectMember(memberId);
  }, [changePage, handleSelectMember]);
  const openTaskFromPalette = useCallback((task: TaskView) => {
    changePage('tasks');
    handleSelectTask(task);
  }, [changePage, handleSelectTask]);
  const openRoomFromPalette = useCallback((room: RoomView) => { void openRoomConversation(room); }, [openRoomConversation]);
  const newConversationFromAnywhere = useCallback(() => { if (!canViewAdmin) startNewConversation(); },
    [canViewAdmin, startNewConversation]);
  const palette = usePaletteItems({
    canViewAdmin, canUseTickets, settingsSections, conversations: conversationItems, rooms: canViewAdmin ? NO_ROOMS : rooms,
    agents: directory.agents, members: directory.members, tasks, theme: resolvedTheme, go: goToPath,
    openConversation, openRoom: openRoomFromPalette, startConversation: startAgentConversation,
    newConversation: newConversationFromAnywhere, openMember: openMemberFromPalette, openTask: openTaskFromPalette,
    showShortcuts, sendFeedback: openFeedback, toggleLanguage, toggleTheme, signOut: onLogout,
  });
  const openMessageHit = useCallback((hit: MessageSearchHit) => {
    goToConversation(hit.conversation.conversation_id);
    focusMessageWhenReady(hit.message_id);
  }, [goToConversation]);
  const openFileHit = useCallback((hit: FileSearchHit) => goToConversation(hit.conversation.conversation_id),
    [goToConversation]);
  const GO_PATHS: Record<GoTarget, string> = { h: WORKSPACE_PATH, i: '/inbox', t: '/tasks', m: '/members', s: '/settings' };
  useGlobalHotkeys({
    onPalette: () => { setIsMobileSidebarOpen(false); dialogs.current?.toggle('palette'); },
    onShortcuts: showShortcuts,
    onFocusComposer: () => {
      // Ô nhập đang hiện của trang (hội thoại, Trang chính); trang không có ô nhập thì mở tìm kiếm.
      const composer = [...document.querySelectorAll<HTMLTextAreaElement>('textarea[data-composer]:not([disabled])')]
        .find((element) => element.offsetParent !== null);
      if (composer) composer.focus(); else openPalette();
    },
    onNewConversation: newConversationFromAnywhere,
    onGo: (target) => goToPath(GO_PATHS[target]),
  });
  // Trợ lý quản trị (Spec 065): agent bind `template_update` mà viewer chạy được; chỉ người có quyền Quản trị dùng nút "Hỏi trợ lý".
  const assistantAgent = canViewAdmin ? directory.agents.find((agent) => agent.administers_template && agent.can_execute !== false) : undefined;
  const adminAssistant = useMemo<AdminAssistant | null>(() => (assistantAgent ? {
    agentId: assistantAgent.agent_id,
    name: assistantAgent.name,
    ask: (prompt?: string) => { if (prompt) handleAssignWork(prompt, assistantAgent.agent_id); else startNewConversation(assistantAgent.agent_id); },
  } : null), [assistantAgent, handleAssignWork, startNewConversation]);
  const closeMobileSidebar = useCallback(() => setIsMobileSidebarOpen(false), []);
  const openRoomFromSidebar = useCallback((room: RoomView) => { void openRoomConversation(room); }, [openRoomConversation]);
  const widgetLibraryShowing = wantInspectorOpen && showWidgetLibrary && !selectedTask && !selectedMemberId && !selectedRegistryAgentId;
  const toggleWidgetLibrary = useCallback(() => {
    // Đóng: chỉ trượt panel ra; giữ chế độ thư viện để nội dung còn nguyên trong lúc trượt (và mở lại bằng nút panel).
    if (widgetLibraryShowing) { setIsInspectorOpen(false); return; }
    setSelectedTask(null);
    setSelectedMemberId(null);
    setSelectedRegistryAgentId(null);
    setWidgetLibraryOpen(true);
    setIsInspectorOpen(true);
  }, [widgetLibraryShowing]);
  const markAllNotificationsRead = useCallback(() => { void handleMarkAllNotificationsRead(); },
    [handleMarkAllNotificationsRead]);
  const sidebarResizeHandle = useMemo(
    () => <PanelResizeHandle side="left" panel={sidebarWidth} label={t('common.resizeSidebar')} />, [sidebarWidth, t]);
  // Bước 6 / Spec 011, 096: một chuông chung nổi góc phải khung nhìn trên desktop và mobile.
  const bellProps = {
    notifications,
    unreadCount: unreadCountResource.data?.unread ?? 0,
    onOpenChange: setBellOpen,
    notificationsLoading: notificationsResource.loading,
    // Chỉ lỗi đọc danh sách mới thay danh sách; lỗi thao tác (mở hội thoại/task, đánh dấu đã đọc) hiện ở vùng nội dung,
    // không được che thông báo của danh tính hiện tại.
    notificationsError: notificationsResource.error,
    onReloadNotifications: reloadNotificationHistory,
    onOpenNotificationTarget: handleOpenNotificationTarget,
    onMarkAllNotificationsRead: markAllNotificationsRead,
    // Admin không vào được trang Công việc (ADMIN_ALLOWED_PATHS) → footer mở Tickets; không có quyền ticket thì ẩn nút.
    onViewAllTasks: canViewAdmin ? (canUseTickets ? openTickets : undefined) : openAllTasks,
    viewAllLabel: canViewAdmin ? t('notifications.viewAllTickets') : undefined,
  };

  // Spec 140 §4: người đang dùng cho Hồ sơ (Cài đặt), bảng lệnh và menu Trợ giúp.
  const account = useMemo<Account>(() => ({ devUser, persona, authMethod, googleEmail, orgs, onLogout }),
    [devUser, persona, authMethod, googleEmail, orgs, onLogout]);

  const pendingTaskCount = tasks.filter(
    (task) => task.assignee_ref === devUser && (task.status === 'open' || task.status === 'waiting')
  ).length;
  // Spec 140 §6: số trên mục "Cần bạn xử lý" — duyệt, agent đang hỏi/chờ quyền, ticket mới (việc đang chờ có số ở Công việc).
  const inboxCount = useMemo(() => attentionCount(unreadNotifications,
    conversationItems.filter((item) => item.waiting_reason)), [unreadNotifications, conversationItems]);

  return (
    <AccountContext.Provider value={account}>
    <AdminAssistantContext.Provider value={adminAssistant}>
      <DirectoryContext.Provider value={directory}>
        <PinnedAgentsContext.Provider value={pinnedAgents}>
        <HiddenAgentsContext.Provider value={hiddenAgents}>
          <ApprovalModeContext.Provider value={approvalMode}>
            <WorkspaceStreamContext.Provider value={stream}>
              <EntityChipsProvider devUser={devUser} templateAccess={canViewAdmin}>
              {/* Chip agent trong chữ (Spec 082) ngoài màn hội thoại mở Inspector; màn hội thoại tự cấp khung phải. */}
              <OpenAgentProfileProvider onOpen={isInspectorRelevantPage ? handleSelectRegistryAgent : null}>
              <div
                className={`app-shell${sidebarWidth.resizing || inspectorWidth.resizing ? ' panel-resizing' : ''}`}
                style={{ '--sidebar-width': `${sidebarWidth.width}px` } as React.CSSProperties}
              >
                <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[100] focus:rounded-md focus:border focus:border-[var(--border)] focus:bg-[var(--background)] focus:px-3 focus:py-2 focus:text-sm focus:shadow-lg">{t('common.skipToContent')}</a>
                {stream.status === 'fallback' && <div role="status" className="fixed bottom-12 left-4 z-50 p-2 rounded border bg-[var(--background)] text-xs">{t('common.streamFallback')} <button type="button" className="underline" onClick={stream.retry}>{t('common.reconnect')}</button></div>}
                <OfflineBanner />
                {/* Spec 140 §5: thông báo hệ thống khi người dùng không ở trên tab (kênh trình duyệt bật và đã cho phép). */}
                <BrowserNotifier devUser={devUser} onOpen={handleOpenNotificationTarget} />
                {/* Spec 168: hiện diện, service worker và thiết bị nhận web push của trình duyệt này. */}
                <OutOfAppNotifications devUser={devUser} onOpenPath={navigate} />
                <WorkspaceDialogs ref={dialogs} devUser={devUser} palette={palette} onOpenMessage={openMessageHit}
                  onOpenFile={openFileHit} />
                {stream.status === 'denied' && <div role="alert" className="fixed bottom-12 left-4 z-50 p-2 rounded border bg-[var(--background)] text-xs">{t('common.streamDenied')} <button type="button" className="underline" onClick={stream.retry}>{t('common.retry')}</button></div>}
                <Sidebar
                  onToggleSidebar={toggleSidebar}
                  currentPage={currentPage}
                  onSelectPage={changePage}
                  currentPersona={currentPersona}
                  onLogout={onLogout}
                  orgs={orgs}
                  onSwitchOrg={onSwitchOrg}
                  pendingTaskCount={pendingTaskCount}
                  inboxCount={inboxCount}
                  agents={directory.agents}
                  noAgentAccess={hasNoAgentAccess(directory)}
                  agentsLoading={directory.agentsLoading && directory.agents.length === 0}
                  activeConversationId={conversation?.conversation_id ?? null}
                  conversations={conversationItems}
                  conversationsLoading={conversationsResource.loading}
                  conversationsError={conversationsResource.error}
                  onReloadConversations={conversationsResource.reload}
                  onNewConversation={startNewConversation}
                  onSelectConversation={openConversation}
                  onDeleteConversation={removeConversation}
                  onRenameConversation={renameConversationItem}
                  onOpenSearch={openPalette}
                  onSendFeedback={openFeedback}
                  isMobileOpen={isMobileSidebarOpen}
                  onCloseMobile={closeMobileSidebar}
                  showAdmin={canViewAdmin}
                  navPending={adminAccess === 'unknown'}
                  showSettings
                  showTickets={canUseTickets}
                  activeThreadId={activeThreadId}
                  onOpenThread={openThread}
                  // Admin (có `admin.view`) không dùng phòng chat: ẩn mục "Phòng" ở thanh bên.
                  rooms={canViewAdmin ? NO_ROOMS : rooms}
                  onOpenRoom={openRoomFromSidebar}
                  resizeHandle={sidebarResizeHandle}
                />

                <div className="app-body">
                  <div className="workspace-container">
                    <div className="main-column">
                      <main
                        ref={mainRef}
                        id="main"
                        tabIndex={-1}
                        // isolate: z-index trong nội dung trang (vd. nút bảng tiến độ z-30 của hội thoại) chỉ xếp lớp trong <main>,
                        // không đè lên viên nang/popover thông báo hay Inspector. Modal dùng portal ra body nên không bị nhốt.
                        // Đệm trên --chrome-top nằm trong vùng cuộn: nội dung trôi dưới viên nang kính khi cuộn.
                        className={`relative isolate flex-1 focus:outline-none ${currentPage === 'workspace'
                            ? 'overflow-hidden p-0 pt-[var(--chrome-top)] h-[100dvh]'
                            // Trang Template: cả trang không cuộn, menu mục và form tự cuộn trong khung (todo bố cục trang Template, A).
                            : currentPage === 'template'
                              ? 'overflow-hidden px-6 pb-4 md:px-8 pt-[var(--chrome-top)] h-[100dvh]'
                              : currentPage === 'conversation'
                                ? 'overflow-hidden px-6 pb-0 md:px-8 pt-[var(--chrome-top)]'
                                // Thành viên: từ lg khung cố định, danh sách và hồ sơ (cùng các tab Sơ đồ/Template) tự cuộn nên không còn
                                // thanh cuộn của trang chồng lên thanh của danh sách; dưới lg hai cột chồng nhau, khung vẫn cuộn như trước.
                                : currentPage === 'members'
                                  ? 'flex h-[100dvh] flex-col overflow-y-auto px-6 pb-0 md:px-8 pt-[var(--chrome-top)] [scrollbar-gutter:stable] lg:overflow-hidden'
                                  // Cao đúng khung nhìn để <main> thật sự là vùng cuộn: thiếu chiều cao thì overflow-y-auto
                                  // không cuộn (cả trang cuộn thay), `position: sticky` bên trong không dính.
                                  // Giữ chỗ thanh cuộn: nội dung tải xong dài ra thì không đẩy layout sang ngang.
                                  : `px-6 md:px-8 pt-[var(--chrome-top)] overflow-y-auto [scrollbar-gutter:stable] h-[100dvh] ${['admin', 'overview'].includes(currentPage) ? 'pb-4' : 'pb-6 md:pb-8'}`
                          }`}
                      >
                        {notificationActionError && currentPage !== 'conversation' && (
                          <div role="alert" className="mb-3 text-xs text-[var(--red)]">
                            {notificationActionError.message}
                          </div>
                        )}
                        {/* Màn tải muộn (lazyPages.tsx): lần đầu/F5 hiện khung chờ; chuyển trang trong app thì React giữ màn cũ tới khi
                chunk về (điều hướng chạy trong transition), không nháy khung chờ. */}
                        {/* Spec 140 §2: lỗi khi vẽ trang chỉ hỏng vùng nội dung (thử lại, về Trang chính); đổi URL thì tự thử lại. */}
                        <ErrorBoundary resetKey={location.pathname}>
                        <React.Suspense fallback={<PageFallback />}>
                          {/* Admin ở đường ngoài vỏ quản trị → Tổng quan. Kiểm cả URL thật: điều hướng chạy trong transition (trang tải
                muộn) thì `location` của lần vẽ còn là trang cũ, chuyển hướng theo nó đè lên trang vừa mở (quyền admin đọc xong
                lúc người dùng vừa bấm Cài đặt hay một thông báo). */}
                          {canViewAdmin && !isAdminPath(location.pathname) && !isAdminPath(window.location.pathname) ? (
                            <Navigate to={pathForPage('overview')} replace />
                          ) : (
                            <Routes>
                              <Route path="/" element={<Navigate to={WORKSPACE_PATH} replace />} />

                              <Route
                                path={WORKSPACE_PATH}
                                element={
                                  <IntelligentWorkspaceView
                                    devUser={devUser}
                                    userName={currentPersona.full}
                                    tasks={tasks}
                                    tasksLoading={tasksResource.loading}
                                    tasksError={tasksResource.error}
                                    onReloadTasks={tasksResource.reload}
                                    notifications={unreadNotifications}
                                    notificationsLoading={unreadNotificationsResource.loading}
                                    notificationsError={unreadNotificationsResource.error}
                                    onReloadNotifications={reloadUnreadNotifications}
                                    onOpenNotificationTarget={handleOpenNotificationTarget}
                                    onMarkNotificationRead={(id) => void handleMarkNotificationRead(id)}
                                    conversations={conversationItems}
                                    conversationsLoading={conversationsResource.loading}
                                    onOpenConversation={goToConversation}
                                    onSelectTask={handleSelectTask}
                                    onViewAllTasks={openAllTasks}
                                    targetAgentId={targetAgentId}
                                    onChangeTargetAgent={setTargetAgentId}
                                    onAssignWork={handleAssignWork}
                                    sending={sending}
                                    loadSkills={loadAgentSkills}
                                    selectedAgentId={selectedRegistryAgentId}
                                    onSelectAgent={handleSelectRegistryAgent}
                                    libraryOpen={widgetLibraryShowing}
                                    onToggleLibrary={toggleWidgetLibrary}
                                    onStartWithAgent={startNewConversation}
                                    onOpenProposal={setActiveProposalId}
                                  />
                                }
                              />

                              <Route
                                path="/conversations/:conversationId"
                                element={
                                  <ConversationView
                                    // Mở thẳng một hội thoại (F5, deep link): key theo id trên URL ngay lúc chờ, view dựng một lần rồi
                                    // hiện nội dung khi hội thoại về, không dựng view "hội thoại mới" rồi dựng lại (Spec 140 D16).
                                    key={conversation?.conversation_id ?? (openingConversation ? conversationIdParam : 'new')}
                                    replyPending={Boolean(chat.pendingWait)}
                                    conversation={conversation}
                                    targetAgentId={targetAgentId}
                                    history={history}
                                    outbox={outbox}
                                    requests={requests}
                                    runs={runs}
                                    sending={sending}
                                    error={conversationError ?? notificationActionError}
                                    polling={polling}
                                    pollExhausted={pollExhausted}
                                    onResumePolling={startPolling}
                                    onSendMessage={(text, mentions) => void sendMessage(text, mentions?.length ? { mentions } : undefined)}
                                    onOpenApproval={setActiveProposalId}
                                    onReply={(run, text, judgment) => void chat.replyToRun(run, text, judgment)}
                                    onChoiceReply={(run, answers) => chat.replyToRun(run, answers)}
                                    onCancelWaiting={(request) => void chat.cancelWaiting(request)}
                                    onPauseRequest={(request) => void chat.pause(request)}
                                    onCancelQueued={(request) => void chat.cancelQueued(request)}
                                    onResumeRequest={(request, text) => void chat.resume(request, text)}
                                    onSteerRun={(request, run, text, sourceMessageId) => void chat.steer(request, run, text, sourceMessageId)}
                                    onRedirectRun={(request, run, text) => void chat.steer(request, run, text, undefined,
                                      { fallbackToMessage: true })}
                                    onStopRun={(run) => void chat.stopRun(run)}
                                    onFollowUpTask={(thread, text) => void sendMessage(text, {
                                      targetAgentId: thread.to_agent_ref, followUpAssignmentId: thread.thread_id
                                    })}
                                    currentPersona={currentPersona}
                                    loadSkills={loadAgentSkills}
                                    agentOptions={directory.agents}
                                    tasks={tasks}
                                    onOpenTask={(task) => void openTaskById(task.task_id)}
                                    onOpenTaskId={(taskId) => void openTaskById(taskId)}
                                    attachments={chat.attachments}
                                    onAttachFiles={chat.attachFiles}
                                    onRemoveAttachment={chat.removeAttachment}
                                    onAttachExisting={chat.attachExisting}
                                    uploading={chat.uploading}
                                    threads={chat.threads}
                                    onOpenThread={openThread}
                                    onDecisionAccepted={chat.followDecision}
                                    room={currentRoom}
                                    onShareMessage={shareRoomMessage}
                                    onStartAgentConversation={(agentId) => void startAgentConversation(agentId)}
                                    onConfigureAgent={configureAgent}
                                    onOpenConversationById={goToConversation}
                                    opening={openingConversation}
                                    onOpenAccessSettings={canViewAdmin
                                      ? () => navigate(pathForPage('admin'), { state: { adminTab: 'roles' } }) : undefined}
                                    onRequestAccessTicket={canUseTickets
                                      ? (draft) => navigate('/tickets', { state: { ticketDraft: draft } }) : undefined}
                                  />
                                }
                              />

                              <Route
                                path="/conversations/:conversationId/threads/:threadId"
                                element={
                                  conversationIdParam && activeThreadId ? (
                                    <AgentThreadView
                                      key={`${conversationIdParam}:${activeThreadId}`}
                                      conversationId={conversationIdParam}
                                      threadId={activeThreadId}
                                      devUser={devUser}
                                      onOpenThread={openThread}
                                      onOpenConversation={goToConversation}
                                    />
                                  ) : <Navigate to="/conversations/new" replace />
                                }
                              />

                              <Route
                                path="/tasks"
                                element={
                                  <TasksView
                                    // Lần mở từ "Xem tất cả công việc" (có state) dựng lại view để áp tab yêu cầu, kể cả khi đang ở /tasks.
                                    key={requestedTaskScope ? location.key : 'tasks'}
                                    initialScope={requestedTaskScope}
                                    tasks={tasks}
                                    devUser={devUser}
                                    loading={tasksResource.loading}
                                    error={tasksResource.error}
                                    onReload={tasksResource.reload}
                                    hasMore={tasksResource.hasMore}
                                    loadingMore={tasksResource.loadingMore}
                                    onLoadMore={tasksResource.loadMore}
                                    onSelectTask={handleSelectTask}
                                    onOpenNewTask={() => setIsNewTaskModalOpen(true)}
                                    selectedTaskId={selectedTaskId}
                                  />
                                }
                              />

                              {/* Spec 166 (AC-1): việc của chính người dùng; `?agent=` lọc một agent. */}
                              <Route path="/activity" element={<ActivityView devUser={devUser} onOpenConversation={goToConversation} />} />

                              {/* Trang Agent đã gộp vào Thành viên (hồ sơ agent, tab Cấu hình); giữ URL cũ chuyển hướng sang đó. */}
                              <Route path="/agents" element={<Navigate to={pathForPage('members')} replace />} />

                              <Route
                                path="/members"
                                element={
                                  <MembersView devUser={devUser} selectedMemberId={selectedMemberId} onSelectMember={handleSelectMember}
                                    onStartAgentConversation={(agentId) => void startAgentConversation(agentId)}
                                    configureRequest={configureRequest} onConfigureHandled={() => setConfigureRequest(null)} />
                                }
                              />

                              <Route path="/admin" element={adminAccess === 'no' ? <NoAccessPage /> : <AdminRoute devUser={devUser} />} />

                              {/* Tổng quan và Template của admin là mục riêng ở thanh bên (yêu cầu Project Lead 13/10/2026). */}
                              <Route path="/overview" element={adminAccess === 'no' ? <NoAccessPage /> : <AdminOverviewPage devUser={devUser} />} />
                              <Route path="/template" element={adminAccess === 'no' ? <NoAccessPage /> : <TemplateRoute devUser={devUser} />} />
                              <Route path="/library" element={adminAccess === 'no' ? <NoAccessPage /> : <LibraryView devUser={devUser} />} />
                              <Route path="/library/catalog/:entryId" element={adminAccess === 'no' ? <NoAccessPage /> : <LibraryCatalogRoute devUser={devUser} />} />
                              <Route path="/library/templates/:templateId" element={adminAccess === 'no' ? <NoAccessPage /> : <LibraryTemplateRoute devUser={devUser} />} />

                              <Route path="/connections" element={<ConnectionsRedirect />} />

                              <Route path="/settings/*" element={
                                <SettingsView devUser={devUser} />
                              } />

                              <Route path="/tickets" element={ticketAccess === 'no' ? <NoAccessPage /> : <TicketsRoute devUser={devUser} />} />
                              <Route path="/tickets/:number" element={ticketAccess === 'no' ? <NoAccessPage /> : <TicketsRoute devUser={devUser} />} />

                              {/* Spec 168: link trong web push/email → đánh dấu đọc rồi mở như bấm trong chuông. */}
                              <Route path="/notifications/:notificationId" element={
                                <NotificationLink devUser={devUser} onOpen={handleOpenNotificationTarget}
                                  onDone={() => { void routerNavigate(WORKSPACE_PATH, { replace: true }); }} />
                              } />

                              <Route path="/inbox" element={
                                <InboxView devUser={devUser} unread={unreadNotifications} tasks={tasks}
                                  conversations={conversationItems}
                                  loading={unreadNotificationsResource.loading || conversationsResource.loading}
                                  error={unreadNotificationsResource.error} onReload={reloadUnreadNotifications}
                                  onOpenNotification={handleOpenNotificationTarget} onSelectTask={handleSelectTask}
                                  onOpenConversation={goToConversation} onOpenProposal={setActiveProposalId} />
                              } />

                              <Route path="/help" element={
                                <HelpView userLabel={supportUser} orgLabel={currentOrgName} onSendFeedback={openFeedback}
                                  onShowShortcuts={showShortcuts} />
                              } />

                              {/* Spec 140 §2: URL lạ hiện "Không tìm thấy trang", không chuyển thầm về Trang chính. */}
                              <Route path="*" element={<NotFoundPage />} />
                            </Routes>
                          )}
                        </React.Suspense>
                        </ErrorBoundary>
                      </main>
                      {/* Trang mà <main> không cuộn (Trang chính, Template, hội thoại) thì hook thấy không cuộn được, hai mép tắt;
                          vùng cuộn riêng trong các trang đó tự gắn mép. */}
                      <ScrollEdges scrollRef={mainRef} topHeight="var(--chrome-top)" bottomHeight="32px" />
                      {/* Sau <main> để Tab đi nội dung trước; viên nang nổi nên thứ tự DOM không ảnh hưởng vị trí. */}
                      <ShellChrome onToggleSidebar={toggleSidebar} onOpenSearch={openPalette} {...bellProps} />
                    </div>

                    {wantInspectorOpen && (
                      <div
                        className="mobile-drawer-backdrop"
                        onClick={() => setIsInspectorOpen(false)}
                        aria-hidden="true"
                      />
                    )}

                    {isInspectorMounted && (
                      <div
                        className={`inspector-wrap${isInspectorSlidIn ? ' open' : ''}${isInspectorDocked ? ' docked' : ''}${isInspectorClosing ? ' closing' : ''}`}
                        style={{ '--inspector-width': `${inspectorWidth.width}px` } as React.CSSProperties}
                      >
                        {isInspectorDocked && (
                          <PanelResizeHandle side="right" panel={inspectorWidth} label={t('common.resizeInspector')} />
                        )}
                        <React.Suspense fallback={null}>
                        <Inspector
                          devUser={devUser}
                          onOpenConversation={goToConversation}
                          onStartAgentConversation={(agentId) => void startAgentConversation(agentId)}
                          onConfigureAgent={configureAgent}
                          selectedMemberId={selectedMemberId}
                          selectedTask={selectedTask}
                          taskDetail={taskDetailResource.data}
                          taskDetailLoading={taskDetailResource.loading}
                          taskDetailError={taskDetailResource.error}
                          onReloadTaskDetail={taskDetailResource.reload}
                          onTaskChanged={refreshTasks}
                          onClose={() => setIsInspectorOpen(false)}
                          onSelectMember={handleSelectMember}
                          onSelectTask={handleSelectTask}
                          allTasks={tasks}
                          registryAgentId={selectedRegistryAgentId}
                          onSelectRegistryAgent={handleSelectRegistryAgent}
                          widgetLibrary={showWidgetLibrary}
                        />
                        </React.Suspense>
                      </div>
                    )}
                  </div>
                </div>

                {(isNewTaskModalOpen || newTaskModalUsed) && (
                <React.Suspense fallback={null}>
                <NewTaskModal
                  isOpen={isNewTaskModalOpen}
                  agents={directory.agents}
                  agentsError={directory.agentsError}
                  onClose={() => setIsNewTaskModalOpen(false)}
                  targetAgentId={targetAgentId}
                  onChangeTargetAgent={setTargetAgentId}
                  sending={sending}
                  error={conversationError}
                  onSubmit={(text) => {
                    setIsNewTaskModalOpen(false);
                    handleAssignWork(text);
                  }}
                />
                </React.Suspense>
                )}

                {activeProposalId && (
                  <React.Suspense fallback={null}>
                  <ApprovalPanel
                    key={activeProposalId}
                    proposalId={activeProposalId}
                    onAccepted={chat.followDecision}
                    devUser={devUser}
                    onClose={() => {
                      setActiveProposalId(null);
                      tasksResource.reload();
                      reloadNotifications();
                    }}
                  />
                  </React.Suspense>
                )}
              </div>
              </OpenAgentProfileProvider>
              </EntityChipsProvider>
            </WorkspaceStreamContext.Provider>
          </ApprovalModeContext.Provider>
        </HiddenAgentsContext.Provider>
        </PinnedAgentsContext.Provider>
      </DirectoryContext.Provider>
    </AdminAssistantContext.Provider>
    </AccountContext.Provider>
  );
}
