import { lazy } from 'react';
import { useTranslation } from 'react-i18next';
import type { NavPage } from './types/cai-workspace';
import { Skeleton, SkeletonList } from './components/common/Loading';

/**
 * Mọi màn tải muộn (chunk riêng) để bundle đầu chỉ còn khung app (thanh bên, bảng lệnh, dữ liệu dùng chung): Spec 140 D16
 * đặt ngân sách JS ban đầu ≤ 300 KB gzip (E5). Trang chính, hội thoại, Công việc, Cần xử lý, Inspector, hộp duyệt và hộp
 * giao việc cũng là chunk riêng (21/10: bundle đầu ~480 KB gzip); sau lần vẽ đầu, lúc trình duyệt rảnh thì tải trước các
 * màn hay dùng (`prefetchCommonPages`). Rê chuột hoặc focus vào mục điều hướng thì tải trước (`prefetchPage`).
 */
const loaders = {
  workspace: () => import('./components/workspace/intelligent/IntelligentWorkspaceView'),
  conversation: () => import('./components/workspace/ConversationView'),
  tasks: () => import('./components/workspace/TasksView'),
  activity: () => import('./components/workspace/ActivityView'),
  inbox: () => import('./components/workspace/InboxView'),
  inspector: () => import('./components/workspace/Inspector'),
  approval: () => import('./components/workspace/ApprovalPanel'),
  newTask: () => import('./components/workspace/NewTaskModal'),
  members: () => import('./components/workspace/MembersView'),
  admin: () => import('./components/workspace/AdminView'),
  settings: () => import('./components/settings/SettingsPage'),
  tickets: () => import('./components/workspace/TicketsView'),
  thread: () => import('./components/workspace/AgentThreadView'),
  library: () => import('./components/workspace/library'),
  help: () => import('./components/workspace/HelpView'),
  invite: () => import('./components/auth/InviteView'),
};

export const IntelligentWorkspaceView = lazy(() => loaders.workspace()
  .then((module) => ({ default: module.IntelligentWorkspaceView })));
export const ConversationView = lazy(() => loaders.conversation().then((module) => ({ default: module.ConversationView })));
export const TasksView = lazy(() => loaders.tasks().then((module) => ({ default: module.TasksView })));
// Hoạt động (Spec 166).
export const ActivityView = lazy(() => loaders.activity().then((module) => ({ default: module.ActivityView })));
export const InboxView = lazy(() => loaders.inbox().then((module) => ({ default: module.InboxView })));
export const Inspector = lazy(() => loaders.inspector().then((module) => ({ default: module.Inspector })));
export const ApprovalPanel = lazy(() => loaders.approval().then((module) => ({ default: module.ApprovalPanel })));
export const NewTaskModal = lazy(() => loaders.newTask().then((module) => ({ default: module.NewTaskModal })));
export const MembersView = lazy(() => loaders.members().then((module) => ({ default: module.MembersView })));
export const AdminView = lazy(() => loaders.admin().then((module) => ({ default: module.AdminView })));
// Tổng quan và Template của admin: mục riêng ở thanh bên, cùng chunk với Quản trị.
export const AdminOverviewPage = lazy(() => loaders.admin().then((module) => ({ default: module.AdminOverviewPage })));
export const AdminTemplatePage = lazy(() => loaders.admin().then((module) => ({ default: module.AdminTemplatePage })));
export const SettingsView = lazy(() => loaders.settings().then((module) => ({ default: module.SettingsView })));
export const TicketsView = lazy(() => loaders.tickets().then((module) => ({ default: module.TicketsView })));
// Thư viện Template (Spec 162): danh mục + trang chi tiết.
export const LibraryView = lazy(() => loaders.library().then((module) => ({ default: module.LibraryView })));
export const LibraryCatalogDetail = lazy(() => loaders.library().then((module) => ({ default: module.LibraryCatalogDetail })));
export const LibraryTemplateDetail = lazy(() => loaders.library().then((module) => ({ default: module.LibraryTemplateDetail })));
// Trợ giúp (Spec 140 §7).
export const HelpView = lazy(() => loaders.help().then((module) => ({ default: module.HelpView })));
export const AgentThreadView = lazy(() => loaders.thread().then((module) => ({ default: module.AgentThreadView })));
// Trang nhận lời mời (Spec 114): ngoài khung app, người mở link thường chưa đăng nhập.
export const InviteView = lazy(() => loaders.invite().then((module) => ({ default: module.InviteView })));

const PREFETCH: Partial<Record<NavPage, () => Promise<unknown>>> = {
  workspace: loaders.workspace, conversation: loaders.conversation, tasks: loaders.tasks, activity: loaders.activity,
  inbox: loaders.inbox, members: loaders.members, admin: loaders.admin, overview: loaders.admin, template: loaders.admin,
  settings: loaders.settings, tickets: loaders.tickets, library: loaders.library, help: loaders.help,
};

/** Nạp sẵn mọi màn tải muộn. Cho test mức App: lần render đầu không phải chờ biên dịch module (máy chậm, nhất là Windows,
 * vượt 1 s mặc định của `findBy`). */
export function preloadAllPages(): Promise<unknown[]> {
  return Promise.all(Object.values(loaders).map((load) => load()));
}

/** Tải trước chunk của một mục điều hướng (lỗi mạng bỏ qua: lúc bấm sẽ tải lại qua `React.lazy`). */
export function prefetchPage(page: NavPage): void {
  PREFETCH[page]?.().catch(() => {});
}

/** Mục điều hướng của một URL (mỗi tab có URL riêng, F5/deep link không rơi về workspace). */
export function navPageFromPath(pathname: string): NavPage {
  if (pathname.startsWith('/conversations')) return 'conversation';
  if (pathname.startsWith('/tasks')) return 'tasks';
  if (pathname.startsWith('/activity')) return 'activity';
  // Trang Agent đã gộp vào Thành viên; `/agents` cũ chuyển hướng sang `/members`.
  if (pathname.startsWith('/members') || pathname.startsWith('/agents')) return 'members';
  if (pathname.startsWith('/overview')) return 'overview';
  if (pathname.startsWith('/admin')) return 'admin';
  if (pathname.startsWith('/template')) return 'template';
  if (pathname.startsWith('/library')) return 'library';
  // Trang Kết nối nằm trong Cài đặt; `/connections` (URL quay về của OAuth connector) chuyển sang `/settings/connectors`.
  if (pathname.startsWith('/settings') || pathname.startsWith('/connections')) return 'settings';
  if (pathname.startsWith('/tickets')) return 'tickets';
  if (pathname.startsWith('/help')) return 'help';
  if (pathname.startsWith('/inbox')) return 'inbox';
  return 'workspace';
}

/** Lúc khởi động: tải chunk của màn trong URL song song với lúc kiểm phiên, thay vì chờ phiên + membership xong mới tải
 *  (mở thẳng một hội thoại nhanh hơn ~0,2 s ở CPU chậm 4×). Màn đăng nhập/đăng ký không tải trước gì; trang lời mời chỉ
 *  tải chunk của nó. */
export function prefetchCurrentPage(pathname: string): void {
  if (pathname.startsWith('/login') || pathname.startsWith('/signup')) return;
  if (pathname.startsWith('/invite')) {
    loaders.invite().catch(() => {});
    return;
  }
  prefetchPage(navPageFromPath(pathname));
}

/** Sau lần vẽ đầu, lúc trình duyệt rảnh: tải trước các màn hay dùng, để mở hội thoại hay hộp duyệt không phải chờ chunk. */
export function prefetchCommonPages(): () => void {
  const run = () => {
    for (const load of [loaders.workspace, loaders.conversation, loaders.approval, loaders.inspector, loaders.tasks]) {
      load().catch(() => {});
    }
  };
  if (typeof window.requestIdleCallback === 'function') {
    const handle = window.requestIdleCallback(run, { timeout: 4000 });
    return () => window.cancelIdleCallback(handle);
  }
  const timer = window.setTimeout(run, 1500);
  return () => window.clearTimeout(timer);
}

/** Khung chờ trong lúc chunk của màn đang tải (lần đầu hoặc F5 vào thẳng màn đó): giữ dáng tiêu đề + danh sách. */
export function PageFallback() {
  const { t } = useTranslation();
  return (
    <div aria-busy="true" className="space-y-5" data-testid="page-fallback">
      <span role="status" className="sr-only">{t('common.loading')}</span>
      <Skeleton className="h-6 w-48" />
      <SkeletonList rows={6} lines={2} className="space-y-2" />
    </div>
  );
}
