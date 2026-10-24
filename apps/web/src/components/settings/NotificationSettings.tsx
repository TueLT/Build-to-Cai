import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useApprovalMode } from '../../api/useApprovalMode';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { useMutedAgents } from '../../api/useMutedAgents';
import {
  ApiError, listPushDevices, type NotificationCategory, type NotificationOptionalChannel, type NotificationPreferences,
} from '../../api/client';
import {
  requestBrowserNotificationPermission, useBrowserNotificationPermission,
} from '../../lib/browserNotifications';
import { formatDateTime, formatRelativeTime } from '../../lib/locale';
import {
  enablePushOnThisDevice, PUSH_DEVICES_CHANGED, pushSupport, removePushDevice, thisDeviceSubscriptionId,
} from '../../lib/webPush';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';
import { RefName } from '../workspace/identityDisplay';
import { usePushConfig } from '../workspace/OutOfAppNotifications';
import { useAccount } from './accountContext';

const CATEGORIES: NotificationCategory[] = ['approvals', 'questions', 'task_results', 'mentions', 'tickets', 'routines'];
const OPTIONAL: NotificationOptionalChannel[] = ['email', 'browser'];

/**
 * Mục "Thông báo" (Spec 140 §5, D8–D9): bật/tắt kênh email và trình duyệt, rồi từng nhóm cho mỗi kênh. Trong app luôn
 * bật. Lưu ở server theo tài khoản (cùng bản ghi preference với chế độ duyệt); quyền thông báo của trình duyệt thì theo
 * từng trình duyệt, nên chỉ xin khi người dùng bật kênh trình duyệt, và nói cách mở lại khi đã bị chặn.
 *
 * Spec 168: kênh trình duyệt bật thì thiết bị này đăng ký web push (thông báo tới cả khi đã đóng tab); danh sách thiết bị
 * nhận push và agent đã tắt thông báo ngoài app nằm dưới các kênh.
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
    // Thiết bị này đăng ký web push ở `OutOfAppNotifications` khi kênh bật (Spec 168 §4).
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

      {account && current.channels.browser && <PushDevices devUser={account.devUser} />}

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

      {account && <MutedAgentsSection devUser={account.devUser} />}
    </div>
  );
}

/**
 * Thiết bị nhận web push (Spec 168 §4): thiết bị nào của tài khoản nhận thông báo khi đã đóng tab, thiết bị này đã nhận
 * chưa, gỡ một thiết bị. Server chưa bật web push (không có khóa VAPID) thì không hiện gì: kênh trình duyệt vẫn hiện
 * thông báo khi tab còn mở.
 */
function PushDevices({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const config = usePushConfig(devUser);
  const [revision, setRevision] = useState(0);
  const devices = useApiResource((signal) => listPushDevices({ devUser, signal }), [devUser, revision], undefined,
    `push-devices:${devUser}`);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const reload = () => setRevision((value) => value + 1);
    window.addEventListener(PUSH_DEVICES_CHANGED, reload);
    return () => window.removeEventListener(PUSH_DEVICES_CHANGED, reload);
  }, []);
  if (!config.data?.enabled || !config.data.public_key) return null;
  const publicKey = config.data.public_key;
  const support = pushSupport();
  const mine = thisDeviceSubscriptionId(devUser);
  const items = devices.data?.items ?? [];
  const hereListed = Boolean(mine && items.some((item) => item.subscription_id === mine));

  const run = async (key: string, work: () => Promise<unknown>) => {
    setBusy(key); setError(null); setFailed(false);
    try {
      await work();
    } catch (cause) {
      if (cause instanceof ApiError) setError(cause); else setFailed(true);
    } finally {
      setBusy(null);
    }
  };
  const enableHere = () => run('here', async () => {
    const permission = await requestBrowserNotificationPermission();
    if (permission === 'granted') await enablePushOnThisDevice(publicKey, { devUser });
  });

  return (
    <section className={sectionClass} aria-label={t('settings.notifications.devices.title')}>
      <h3 className={sectionHeadingClass}>{t('settings.notifications.devices.title')}</h3>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.notifications.devices.intro')}</p>
      {support === 'ios_home_screen' && (
        <p role="status" className="rounded-md bg-[var(--amber-soft)] px-3 py-2 text-xs">{t('settings.notifications.devices.iosHint')}</p>
      )}
      {support === 'unsupported' && (
        <p role="status" className="text-xs text-[var(--muted-foreground)]">{t('settings.notifications.devices.unsupported')}</p>
      )}
      <LoadingRegion loading={devices.loading} label={t('settings.loading')}>
        {items.length ? (
          <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]"
            aria-label={t('settings.notifications.devices.listLabel')}>
            {items.map((item) => {
              const label = item.label || t('settings.notifications.devices.unnamed');
              return (
                <li key={item.subscription_id} className="flex items-center justify-between gap-3 px-4 py-3">
                  <div className="min-w-0 space-y-0.5">
                    <p className="text-sm font-medium">
                      {label}
                      {item.subscription_id === mine && (
                        <span className="ml-2 text-xs font-normal text-[var(--muted-foreground)]">
                          {t('settings.notifications.devices.thisDevice')}
                        </span>
                      )}
                    </p>
                    <p className="text-xs text-[var(--muted-foreground)]">
                      {item.last_sent_at
                        ? <span title={formatDateTime(item.last_sent_at)}>{t('settings.notifications.devices.lastSent', { when: formatRelativeTime(item.last_sent_at) })}</span>
                        : <span title={formatDateTime(item.created_at)}>{t('settings.notifications.devices.added', { when: formatRelativeTime(item.created_at) })}</span>}
                    </p>
                    {item.last_error && (
                      <p className="text-xs text-[var(--red)]">{t('settings.notifications.devices.lastError')}</p>
                    )}
                  </div>
                  <button type="button" className="btn ghost flex-none text-xs" disabled={busy !== null}
                    aria-label={t('settings.notifications.devices.removeLabel', { device: label })}
                    onClick={() => void run(item.subscription_id, () => removePushDevice(item.subscription_id, { devUser }))}>
                    {t('settings.notifications.devices.remove')}
                  </button>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-xs text-[var(--muted-foreground)]">{t('settings.notifications.devices.empty')}</p>
        )}
      </LoadingRegion>
      {support === 'supported' && !hereListed && (
        <button type="button" className="btn text-xs" disabled={busy !== null} onClick={() => void enableHere()}>
          {busy === 'here' ? t('settings.notifications.devices.enabling') : t('settings.notifications.devices.enableHere')}
        </button>
      )}
      {failed && <p role="alert" className="text-xs text-[var(--red)]">{t('settings.notifications.devices.failed')}</p>}
      {(error ?? devices.error) && <ApiErrorBanner error={(error ?? devices.error)!} onRetry={devices.reload} />}
    </section>
  );
}

/** Agent đã tắt thông báo ngoài app (Spec 168 §6): tắt trong hồ sơ agent, bật lại ở đây hoặc ở hồ sơ. */
function MutedAgentsSection({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const muted = useMutedAgents(devUser);
  const directory = useDirectory();
  return (
    <section className={sectionClass} aria-label={t('settings.notifications.muted.title')}>
      <h3 className={sectionHeadingClass}>{t('settings.notifications.muted.title')}</h3>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.notifications.muted.intro')}</p>
      <LoadingRegion loading={muted.loading} label={t('settings.loading')}>
        {muted.muted.length ? (
          <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]">
            {muted.muted.map((agentId) => (
              <li key={agentId} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
                <RefName refId={agentId} />
                <button type="button" className="btn ghost flex-none text-xs"
                  aria-label={t('settings.notifications.muted.unmuteLabel', {
                    name: directory.members.get(agentId)?.display_name ?? agentId })}
                  onClick={() => void muted.setMuted(agentId, false)}>
                  {t('settings.notifications.muted.unmute')}
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-[var(--muted-foreground)]">{t('settings.notifications.muted.empty')}</p>
        )}
      </LoadingRegion>
      {(muted.error ?? muted.loadError) && <ApiErrorBanner error={(muted.error ?? muted.loadError)!} />}
    </section>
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
