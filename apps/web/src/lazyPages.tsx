import { lazy } from 'react';
import { useTranslation } from 'react-i18next';
import type { NavPage } from './types/cai-workspace';
import { Skeleton, SkeletonList } from './components/common/Loading';

/**
 * Các màn ít dùng hơn tải muộn (chunk riêng) để bundle đầu nhỏ lại: trước đây mọi màn nằm trong một file JS ~1,6 MB.
 * Workspace, hội thoại và Nhiệm vụ vẫn nằm trong bundle đầu (màn vào đầu tiên / dùng nhiều nhất, Inspector dùng TasksView).
 * Rê chuột hoặc focus vào mục điều hướng thì tải trước (`prefetchPage`), nên bấm vào thường đã có sẵn.
 */
const loaders = {
  members: () => import('./components/workspace/MembersView'),
  admin: () => import('./components/workspace/AdminView'),
  settings: () => import('./components/settings/SettingsPage'),
  tickets: () => import('./components/workspace/TicketsView'),
  thread: () => import('./components/workspace/AgentThreadView'),
  library: () => import('./components/workspace/library'),
  help: () => import('./components/workspace/HelpView'),
};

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

const PREFETCH: Partial<Record<NavPage, () => Promise<unknown>>> = {
  members: loaders.members, admin: loaders.admin, overview: loaders.admin, template: loaders.admin,
  settings: loaders.settings, tickets: loaders.tickets, library: loaders.library, help: loaders.help,
};

/** Tải trước chunk của một mục điều hướng (lỗi mạng bỏ qua: lúc bấm sẽ tải lại qua `React.lazy`). */
export function prefetchPage(page: NavPage): void {
  PREFETCH[page]?.().catch(() => {});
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
