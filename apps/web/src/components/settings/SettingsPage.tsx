import { Suspense } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom';
import { ChevronLeft, ChevronRight } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { LoadingRegion } from '../common/Loading';
import { PHONE_QUERY, useMediaQuery } from '../../lib/useMediaQuery';
import { SETTINGS_GROUPS, useSettingsSections, type SettingsSection } from './sections';

/**
 * Trang "Cài đặt" (Spec 140 §4): trung tâm tài khoản chia hai nhóm Cá nhân / Tổ chức theo registry `sections.tsx`.
 * Desktop: menu mục bên trái, nội dung bên phải; `/settings` mở mục đầu tiên. Điện thoại: `/settings` là danh sách mục
 * (như Cài đặt của iOS), vào một mục thì có nút quay lại danh sách. Mục ẩn/hiện theo probe của từng mục; mọi quyền vẫn kiểm
 * ở server.
 */
export function SettingsView({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const phone = useMediaQuery(PHONE_QUERY);
  const { visible, pending } = useSettingsSections(devUser);
  const location = useLocation();
  const atIndex = /^\/settings\/?$/.test(location.pathname);
  const first = visible[0];

  const nav = (
    <nav aria-label={t('settings.navLabel')} className="space-y-5 md:w-52 md:flex-none">
      {SETTINGS_GROUPS.map((group) => {
        const items = visible.filter((section) => section.group === group);
        if (!items.length) return null;
        const headingId = `settings-group-${group}`;
        return (
          <div key={group} role="group" aria-labelledby={headingId} className="space-y-1">
            <h2 id={headingId} className="px-3 text-2xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              {t(`settings.groups.${group}`)}
            </h2>
            {items.map((section) => <SectionLink key={section.id} section={section} phone={phone} />)}
          </div>
        );
      })}
    </nav>
  );

  // Điện thoại ở trang đầu: chỉ danh sách mục.
  if (phone && atIndex) {
    return (
      <div className="space-y-4">
        <h1 className="text-lg font-semibold">{t('nav.settings')}</h1>
        {nav}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-6 md:flex-row md:items-start">
      {phone ? (
        <Link to="/settings" className="inline-flex items-center gap-1 self-start text-sm text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
          <MorphIcon icon={ChevronLeft} size={16} />
          {t('settings.backToList')}
        </Link>
      ) : nav}
      <div className="min-w-0 flex-1">
        {/* Trang của mục là chunk riêng (sections.tsx): lúc tải, menu mục vẫn đứng, chỉ phần nội dung chờ. */}
        <Suspense fallback={<LoadingRegion loading label={t('settings.loading')} />}>
          <Routes>
            <Route index element={first ? <Navigate to={`/settings/${first.path}`} replace />
              : <LoadingRegion loading label={t('settings.loading')} />} />
            {visible.map((section) => (
              <Route key={section.id} path={`${section.path}/*`} element={section.render({ devUser })} />
            ))}
            {/* Mục còn đang probe: giữ khung chờ, không chuyển hướng (người có quyền mở thẳng URL vẫn vào được). */}
            <Route path="*" element={pending ? <LoadingRegion loading label={t('settings.loading')} /> : <Navigate to="/settings" replace />} />
          </Routes>
        </Suspense>
      </div>
    </div>
  );
}

function SectionLink({ section, phone }: { section: SettingsSection; phone: boolean }) {
  const { t } = useTranslation();
  return (
    <NavLink to={`/settings/${section.path}`}
      className={({ isActive }) => `nav-item w-full whitespace-nowrap ${isActive && !phone ? 'active' : ''}`}>
      <MorphIcon icon={section.icon} size={16} />
      <span className="flex-1 text-left">{t(`settings.nav.${section.id}`)}</span>
      {phone && <MorphIcon icon={ChevronRight} size={16} className="text-[var(--muted-foreground)]" />}
    </NavLink>
  );
}
