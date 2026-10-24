import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { THEME_PREFERENCES, setThemePreference, useThemePreference } from '../../lib/theme';
import { browserTimeZone, clockTime, timeZoneOffsetLabel } from '../../lib/locale';
import { changeLanguage } from '../../i18n';
import { useApprovalMode } from '../../api/useApprovalMode';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';

/** Thẻ lựa chọn (radio) của mục Tùy chọn: viền và nền đổi khi được chọn. */
function optionClass(selected: boolean) {
  return `flex cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm transition-colors ${
    selected ? 'border-[var(--selected)] bg-[var(--selected-soft)]' : 'border-[var(--border)] hover:bg-[var(--secondary)]'}`;
}

/**
 * Mục "Tùy chọn" (Spec 140 §4, D7): ngôn ngữ, múi giờ (§8c) và giao diện sáng/tối, những thứ người mới tìm ở tài khoản
 * chứ không ở "Giao diện chat". Áp dụng ngay, không toast.
 */
export function PreferencesSettings() {
  return (
    <div className="max-w-2xl space-y-8">
      <LanguageSettings />
      <TimeZoneSettings />
      <ThemeSettings />
    </div>
  );
}

/** Ngôn ngữ giao diện (vi/en): đổi ngay trên trình duyệt này và lưu vào tài khoản (`locale`, Spec 140 D7) để máy khác
 * mở đúng ngôn ngữ và email/thông báo gửi đúng ngôn ngữ. */
const LANGUAGES = ['vi', 'en'] as const;
function LanguageSettings() {
  const { t, i18n } = useTranslation();
  const prefs = useApprovalMode();
  const current = i18n.language.startsWith('vi') ? 'vi' : 'en';
  const choose = (value: (typeof LANGUAGES)[number]) => {
    void changeLanguage(value);
    if (prefs.loaded && prefs.locale !== value) void prefs.setLocale(value);
  };
  return (
    <section className={sectionClass} aria-label={t('settings.language.title')}>
      <h3 className={sectionHeadingClass}>{t('settings.language.title')}</h3>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.language.intro')}</p>
      <div role="radiogroup" aria-label={t('settings.language.title')} className="space-y-2">
        {LANGUAGES.map((value) => (
          <label key={value} className={optionClass(current === value)}>
            <input type="radio" name="language" className="mt-0.5" value={value} checked={current === value}
              onChange={() => choose(value)} />
            <span className="block font-medium">{t(`settings.language.options.${value}.label`)}</span>
          </label>
        ))}
      </div>
    </section>
  );
}

/** Múi giờ IANA trình duyệt biết; trình duyệt cũ không có `supportedValuesOf` thì vài múi giờ hay dùng. */
function knownTimeZones(): string[] {
  const intl = Intl as typeof Intl & { supportedValuesOf?: (key: 'timeZone') => string[] };
  try {
    const zones = intl.supportedValuesOf?.('timeZone');
    if (zones?.length) return zones;
  } catch { /* trình duyệt cũ */ }
  return ['Asia/Ho_Chi_Minh', 'Asia/Bangkok', 'Asia/Singapore', 'Asia/Tokyo', 'Australia/Sydney', 'Europe/London',
    'Europe/Paris', 'America/New_York', 'America/Los_Angeles', 'UTC'];
}

/** Múi giờ của tài khoản (Spec 140 §8c, ST-3): lưu ở server (`timezone`), "Theo trình duyệt" = bỏ múi giờ riêng. Ngày giờ
 * trong app, giờ mặc định của lịch chạy mới và giờ agent hẹn theo múi giờ này. */
function TimeZoneSettings() {
  const { t } = useTranslation();
  const prefs = useApprovalMode();
  const browser = browserTimeZone() ?? 'UTC';
  const zones = useMemo(() => {
    const list = knownTimeZones();
    const all = prefs.timezone && !list.includes(prefs.timezone) ? [prefs.timezone, ...list] : list;
    const now = new Date();
    return all.map((zone) => ({ zone, label: `${zone.replace(/_/g, ' ')} (${timeZoneOffsetLabel(zone, now)})` }));
  }, [prefs.timezone]);
  const current = prefs.timezone ?? '';
  const effective = prefs.timezone ?? browser;
  return (
    <section className={sectionClass} aria-label={t('settings.timeZone.title')}>
      <h3 className={sectionHeadingClass}>{t('settings.timeZone.title')}</h3>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.timeZone.intro')}</p>
      <label className="block space-y-1 text-sm">
        <span className="font-medium">{t('settings.timeZone.label')}</span>
        <select className="control w-full" value={current} disabled={!prefs.loaded}
          onChange={(event) => { if (event.target.value !== current) void prefs.setTimezone(event.target.value); }}>
          <option value="">{t('settings.timeZone.browser', { zone: `${browser.replace(/_/g, ' ')}, ${timeZoneOffsetLabel(browser)}` })}</option>
          {zones.map(({ zone, label }) => <option key={zone} value={zone}>{label}</option>)}
        </select>
      </label>
      <p className="text-xs text-[var(--muted-foreground)]" data-testid="time-zone-now">
        {t('settings.timeZone.now', { time: clockTime(new Date()), offset: timeZoneOffsetLabel(effective) })}
      </p>
      {prefs.error && <p role="alert" className="text-xs text-[var(--red)]">{t('settings.timeZone.failed')}</p>}
    </section>
  );
}

/** Giao diện sáng/tối của riêng trình duyệt này (`lib/theme`): theo hệ thống, sáng hoặc tối. */
function ThemeSettings() {
  const { t } = useTranslation();
  const preference = useThemePreference();
  return (
    <section className={sectionClass} aria-label={t('settings.theme.title')}>
      <h3 className={sectionHeadingClass}>{t('settings.theme.title')}</h3>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.theme.intro')}</p>
      <div role="radiogroup" aria-label={t('settings.theme.title')} className="space-y-2">
        {THEME_PREFERENCES.map((value) => (
          <label key={value} className={optionClass(preference === value)}>
            <input type="radio" name="theme" className="mt-0.5" value={value} checked={preference === value}
              onChange={() => setThemePreference(value)} />
            <span>
              <span className="block font-medium">{t(`settings.theme.options.${value}.label`)}</span>
              <span className="block text-xs text-[var(--muted-foreground)]">{t(`settings.theme.options.${value}.description`)}</span>
            </span>
          </label>
        ))}
      </div>
    </section>
  );
}
