import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import { useApprovalMode } from '../../api/useApprovalMode';
import type { NotificationCategory, NotificationOptionalChannel, NotificationPreferences } from '../../api/client';
import {
  requestBrowserNotificationPermission, useBrowserNotificationPermission,
} from '../../lib/browserNotifications';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';
import { useAccount } from './accountContext';

const CATEGORIES: NotificationCategory[] = ['approvals', 'questions', 'task_results', 'mentions', 'tickets', 'routines'];
const OPTIONAL: NotificationOptionalChannel[] = ['email', 'browser'];

/**
 * Mục "Thông báo" (Spec 140 §5, D8–D9): bật/tắt kênh email và trình duyệt, rồi từng nhóm cho mỗi kênh. Trong app luôn
 * bật. Lưu ở server theo tài khoản (cùng bản ghi preference với chế độ duyệt); quyền thông báo của trình duyệt thì theo
 * từng trình duyệt, nên chỉ xin khi người dùng bật kênh trình duyệt, và nói cách mở lại khi đã bị chặn.
 */
export function NotificationSettings() {
  const { t } = useTranslation();
  const prefs = useApprovalMode();
  const account = useAccount();
  const permission = useBrowserNotificationPermission();
  const current = prefs.notifications;
  if (!current) return <LoadingRegion loading label={t('settings.loading')} />;

  const save = (next: NotificationPreferences) => void prefs.setNotifications(next);
  const setChannel = (channel: NotificationOptionalChannel, on: boolean) =>
    save({ ...current, channels: { ...current.channels, [channel]: on } });
  const setCategory = (category: NotificationCategory, channel: NotificationOptionalChannel, on: boolean) =>
    save({ ...current, categories: { ...current.categories, [category]: { ...current.categories[category], [channel]: on } } });

  const turnBrowser = async () => {
    if (current.channels.browser) return setChannel('browser', false);
    const granted = permission === 'granted' ? permission : await requestBrowserNotificationPermission();
    if (granted === 'granted') setChannel('browser', true);
  };
  const email = account?.googleEmail;

  return (
    <div className="max-w-2xl space-y-8">
      <section className={sectionClass} aria-label={t('settings.notifications.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.notifications.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.notifications.intro')}</p>
        <div className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]">
          <ChannelRow label={t('settings.notifications.channels.in_app.label')}
            help={t('settings.notifications.channels.in_app.help')} checked disabled />
          <ChannelRow label={t('settings.notifications.channels.email.label')}
            help={email ? t('settings.notifications.channels.email.help', { email })
              : t('settings.notifications.channels.email.noEmail')}
            checked={current.channels.email} disabled={prefs.saving}
            onToggle={() => setChannel('email', !current.channels.email)} />
          <ChannelRow label={t('settings.notifications.channels.browser.label')}
            help={t('settings.notifications.channels.browser.help')}
            checked={current.channels.browser}
            disabled={prefs.saving || (permission === 'unsupported' && !current.channels.browser)}
            onToggle={() => void turnBrowser()}>
            <BrowserPermissionNote on={current.channels.browser} permission={permission} />
          </ChannelRow>
        </div>
        {prefs.error && <ApiErrorBanner error={prefs.error} />}
      </section>

      <section className={sectionClass} aria-label={t('settings.notifications.categoriesTitle')}>
        <h3 className={sectionHeadingClass}>{t('settings.notifications.categoriesTitle')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.notifications.categoriesIntro')}</p>
        <div className="overflow-hidden rounded-lg border border-[var(--border)]">
          <table className="w-full text-sm">
            <thead className="bg-[var(--secondary)] text-xs text-[var(--muted-foreground)]">
              <tr>
                <th scope="col" className="px-3 py-2 text-left font-medium">{t('settings.notifications.categoryColumn')}</th>
                {(['in_app', ...OPTIONAL] as const).map((channel) => (
                  <th key={channel} scope="col" className="w-16 px-1 py-2 text-center font-medium sm:w-24">
                    {t(`settings.notifications.channels.${channel}.short`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {CATEGORIES.map((category) => {
                const label = t(`settings.notifications.categories.${category}.label`);
                return (
                  <tr key={category}>
                    <th scope="row" className="px-3 py-2.5 text-left font-normal">
                      <span className="block font-medium">{label}</span>
                      <span className="block text-xs text-[var(--muted-foreground)]">
                        {t(`settings.notifications.categories.${category}.help`)}
                      </span>
                    </th>
                    <td className="px-1 text-center">
                      <input type="checkbox" checked disabled className="h-4 w-4 align-middle accent-[var(--selected)]"
                        aria-label={t('settings.notifications.toggle', {
                          channel: t('settings.notifications.channels.in_app.short'), category: label })} />
                    </td>
                    {OPTIONAL.map((channel) => (
                      <td key={channel} className="px-1 text-center">
                        <input type="checkbox" className="h-4 w-4 cursor-pointer align-middle accent-[var(--selected)] disabled:cursor-default"
                          checked={current.categories[category][channel]}
                          disabled={prefs.saving || !current.channels[channel]}
                          aria-label={t('settings.notifications.toggle', {
                            channel: t(`settings.notifications.channels.${channel}.short`), category: label })}
                          onChange={(event) => setCategory(category, channel, event.target.checked)} />
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function ChannelRow({ label, help, checked, disabled, onToggle, children }: {
  label: string; help: string; checked: boolean; disabled?: boolean; onToggle?: () => void; children?: React.ReactNode;
}) {
  const labelId = useId();
  const helpId = useId();
  return (
    <div className="space-y-2 px-4 py-3">
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0 space-y-0.5">
          <p id={labelId} className="text-sm font-medium">{label}</p>
          <p id={helpId} className="text-xs text-[var(--muted-foreground)]">{help}</p>
        </div>
        <button type="button" role="switch" className="toggle-switch flex-none" aria-labelledby={labelId}
          aria-describedby={helpId} aria-checked={checked} disabled={disabled} onClick={onToggle} />
      </div>
      {children}
    </div>
  );
}

/** Trạng thái quyền của trình duyệt này: chưa hỗ trợ, bị chặn (cách mở lại), hoặc kênh đã bật ở máy khác mà máy này
 * chưa cho phép (nút cho phép). */
function BrowserPermissionNote({ on, permission }: { on: boolean; permission: ReturnType<typeof useBrowserNotificationPermission> }) {
  const { t } = useTranslation();
  if (permission === 'granted') return null;
  if (permission === 'unsupported' || permission === 'denied') {
    return <p role="status" className="rounded-md bg-[var(--amber-soft)] px-3 py-2 text-xs text-[var(--foreground)]">{t(`settings.notifications.permission.${permission}`)}</p>;
  }
  if (!on) return null;
  return (
    <div role="status" className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
      <span>{t('settings.notifications.permission.default')}</span>
      <button type="button" className="btn text-xs" onClick={() => void requestBrowserNotificationPermission()}>
        {t('settings.notifications.permission.allow')}
      </button>
    </div>
  );
}
