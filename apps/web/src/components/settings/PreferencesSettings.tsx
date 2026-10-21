import { useTranslation } from 'react-i18next';
import { THEME_PREFERENCES, setThemePreference, useThemePreference } from '../../lib/theme';
import { changeLanguage } from '../../i18n';
import { useApprovalMode } from '../../api/useApprovalMode';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';

/** Thẻ lựa chọn (radio) của mục Tùy chọn: viền và nền đổi khi được chọn. */
function optionClass(selected: boolean) {
  return `flex cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm transition-colors ${
    selected ? 'border-[var(--selected)] bg-[var(--selected-soft)]' : 'border-[var(--border)] hover:bg-[var(--secondary)]'}`;
}

/**
 * Mục "Tùy chọn" (Spec 140 §4, D7): ngôn ngữ và giao diện sáng/tối, hai thứ người mới tìm ở tài khoản chứ không ở "Giao
 * diện chat". Cả hai áp dụng ngay, không toast.
 */
export function PreferencesSettings() {
  return (
    <div className="max-w-2xl space-y-8">
      <LanguageSettings />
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
