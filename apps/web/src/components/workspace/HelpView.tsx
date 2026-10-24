import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router-dom';
import { Activity, BookOpen, Copy, Download, ExternalLink, Keyboard, MessageSquareHeart } from 'lucide';
import { getAuthConfig, type AuthConfigView } from '../../api/client';
import { BUILD, browserSummary, supportInfo } from '../../lib/buildInfo';
import { installPlatform, promptInstall, useInstallState } from '../../lib/install';
import { MorphIcon } from '../common/MorphIcon';
import { toastSuccess, toastWarning } from '../common/Toaster';

/** Bài hướng dẫn ngắn trong app (vi/en ở `help.articles.*`); trung tâm trợ giúp ngoài thay khi deployment có. */
export const HELP_ARTICLES = ['gettingStarted', 'delegate', 'approvals', 'connect', 'notifications', 'shortcuts'] as const;

const CARD = 'rounded-xl border border-[var(--border)] bg-[var(--background)]';
const SECTION_HEADING = 'text-sm font-semibold';

/**
 * Trang Trợ giúp `/help` (Spec 140 §7, D13; check E6; north-star ER-2, ER-3, MO-2): bài hướng dẫn ngắn, cài cAI như ứng
 * dụng (§8d), gửi góp ý, link trang trạng thái hệ thống khi deployment cấu hình (`CAI_STATUS_PAGE_URL`), và thông tin phiên
 * bản chép được để gửi hỗ trợ.
 */
export function HelpView({ userLabel, orgLabel, onSendFeedback, onShowShortcuts }: {
  userLabel: string;
  orgLabel: string;
  onSendFeedback: () => void;
  onShowShortcuts: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { hash } = useLocation();
  const [config, setConfig] = useState<AuthConfigView | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    getAuthConfig(controller.signal).then(setConfig).catch(() => setConfig(null));
    return () => controller.abort();
  }, []);
  const opened = hash.replace('#', '');
  const copyInfo = async () => {
    const text = supportInfo({ user: userLabel, org: orgLabel, path: window.location.pathname, language: i18n.language });
    try {
      await navigator.clipboard.writeText(text);
      toastSuccess(t('help.version.copied'));
    } catch {
      toastWarning(t('help.version.copyFailed'));
    }
  };
  const external = (href: string, label: string, icon: typeof Activity) => (
    <a href={href} target="_blank" rel="noopener noreferrer"
      className="flex items-center gap-3 rounded-lg border border-[var(--border)] p-3 text-sm hover:bg-[var(--secondary)]">
      <MorphIcon icon={icon} size={16} className="flex-none text-[var(--muted-foreground)]" />
      <span className="min-w-0 flex-1 font-medium">{label}</span>
      <MorphIcon icon={ExternalLink} size={14} className="flex-none text-[var(--muted-foreground)]" />
      <span className="sr-only">{t('help.opensInNewTab')}</span>
    </a>
  );
  const rows: [string, string][] = [
    [t('help.version.web'), BUILD.sha],
    [t('help.version.built'), BUILD.time.slice(0, 16).replace('T', ' ')],
    [t('help.version.browser'), browserSummary()],
    [t('help.version.org'), orgLabel],
    [t('help.version.user'), userLabel],
  ];
  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <header className="space-y-1">
        <h1 className="text-lg font-semibold">{t('help.title')}</h1>
        <p className="text-sm text-[var(--muted-foreground)]">{t('help.intro')}</p>
      </header>

      <section aria-labelledby="help-articles" className="space-y-3">
        <h2 id="help-articles" className={SECTION_HEADING}>{t('help.articlesTitle')}</h2>
        <div className={`${CARD} divide-y divide-[var(--border)]`}>
          {HELP_ARTICLES.map((id) => (
            <details key={id} id={`help-${id}`} open={opened === `help-${id}`} className="group">
              <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm font-medium hover:bg-[var(--secondary)] focus:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-[var(--ring)]">
                <MorphIcon icon={BookOpen} size={15} className="flex-none text-[var(--muted-foreground)]" />
                <span className="flex-1">{t(`help.articles.${id}.title`)}</span>
                <span aria-hidden="true" className="text-[var(--muted-foreground)] transition-transform group-open:rotate-90">›</span>
              </summary>
              <div className="space-y-2 px-4 pb-4 pl-10 text-sm leading-relaxed text-[var(--muted-foreground)]">
                {t(`help.articles.${id}.body`).split('\n\n').map((paragraph) => <p key={paragraph}>{paragraph}</p>)}
                {id === 'shortcuts' && (
                  <button type="button" className="btn small" onClick={onShowShortcuts}>
                    <MorphIcon icon={Keyboard} size={14} />{t('help.showShortcuts')}
                  </button>
                )}
              </div>
            </details>
          ))}
        </div>
        {config?.help_center_url ? external(config.help_center_url, t('help.helpCenter'), BookOpen) : null}
      </section>

      <InstallSection />

      <section aria-labelledby="help-contact" className="space-y-3">
        <h2 id="help-contact" className={SECTION_HEADING}>{t('help.contactTitle')}</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <button type="button" onClick={onSendFeedback}
            className="flex items-center gap-3 rounded-lg border border-[var(--border)] p-3 text-left text-sm hover:bg-[var(--secondary)]">
            <MorphIcon icon={MessageSquareHeart} size={16} className="flex-none text-[var(--muted-foreground)]" />
            <span className="min-w-0 flex-1">
              <span className="block font-medium">{t('help.sendFeedback')}</span>
              <span className="block text-xs text-[var(--muted-foreground)]">{t('help.sendFeedbackHint')}</span>
            </span>
          </button>
          {config?.status_page_url ? external(config.status_page_url, t('help.statusPage'), Activity) : null}
        </div>
      </section>

      <section aria-labelledby="help-version" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="help-version" className={SECTION_HEADING}>{t('help.version.title')}</h2>
          <button type="button" className="btn small" onClick={() => void copyInfo()}>
            <MorphIcon icon={Copy} size={14} />{t('help.version.copy')}
          </button>
        </div>
        <dl className={`${CARD} divide-y divide-[var(--border)] text-sm`}>
          {rows.map(([label, value]) => (
            <div key={label} className="flex flex-wrap gap-x-4 gap-y-0.5 px-4 py-2.5">
              <dt className="w-32 flex-none text-[var(--muted-foreground)]">{label}</dt>
              <dd className="min-w-0 flex-1 break-words mono">{value}</dd>
            </div>
          ))}
        </dl>
      </section>
    </div>
  );
}

/** Cài cAI lên máy (Spec 140 §8d, MO-2): nút gọi hộp cài khi trình duyệt cho phép, không thì cách cài tay theo nền tảng
 * (nền tảng của máy này đứng đầu); đang chạy như ứng dụng thì chỉ báo vậy. */
function InstallSection() {
  const { t } = useTranslation();
  const { canPrompt, installed } = useInstallState();
  const platform = installPlatform();
  const ways = (['ios', 'android', 'desktop'] as const).slice().sort((a, b) => Number(b === platform) - Number(a === platform));
  const install = async () => {
    const outcome = await promptInstall();
    if (outcome === 'accepted') toastSuccess(t('help.install.done'));
  };
  return (
    <section aria-labelledby="help-install" className="space-y-3">
      <h2 id="help-install" className={SECTION_HEADING}>{t('help.install.title')}</h2>
      <div className={`${CARD} space-y-3 p-4 text-sm`}>
        {installed ? (
          <p data-testid="install-state">{t('help.install.installed')}</p>
        ) : (
          <>
            <p className="text-[var(--muted-foreground)]">{t('help.install.intro')}</p>
            {canPrompt && (
              <button type="button" className="btn primary small" onClick={() => void install()}>
                <MorphIcon icon={Download} size={14} />{t('help.install.button')}
              </button>
            )}
            <ul className="list-disc space-y-1 pl-5 text-[var(--muted-foreground)]">
              {ways.map((way) => <li key={way}>{t(`help.install.ways.${way}`)}</li>)}
            </ul>
          </>
        )}
      </div>
    </section>
  );
}
