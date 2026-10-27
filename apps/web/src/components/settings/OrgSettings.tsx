import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  asApiError, getOrgSettings, updateOrgSettings, type OrgSettingField, type OrgSettingsView, type UpdateOrgSettingsCommand,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { knownTimeZones, timeZoneOffsetLabel, uiLocale } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { toast, toastApiError, toastSuccess } from '../common/Toaster';
import { fieldClass, sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';

type Values = Pick<OrgSettingsView, OrgSettingField>;
/** Bản nháp: null = theo mặc định của nền tảng (lưu thì gửi `null`). */
type Draft = { [K in OrgSettingField]: Values[K] | null };

const FIELDS: readonly OrgSettingField[] = ['timezone', 'workday_start', 'workday_end', 'workdays', 'approval_ttl_hours'];
const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7] as const;
const TTL_MAX = 168;
const CLOCK = /^([01][0-9]|2[0-3]):[0-5][0-9]$/;

function draftOf(view: OrgSettingsView): Draft {
  const draft = {} as Record<OrgSettingField, unknown>;
  for (const field of FIELDS) draft[field] = view.using_defaults.includes(field) ? null : view[field];
  return draft as Draft;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Tên thứ theo ngôn ngữ giao diện; 5/10/2026 là thứ Hai (ISO 1). */
function weekdayName(day: number, language: string): string {
  return new Intl.DateTimeFormat(uiLocale(language), { weekday: 'long', timeZone: 'UTC' })
    .format(new Date(Date.UTC(2026, 9, 4 + day)));
}

/**
 * Mục "Tổ chức" (Spec 177 §3): múi giờ, giờ làm việc, ngày làm việc và hạn duyệt của tổ chức, thay biến môi trường
 * `CAI_MEETING_*`/`CAI_APPROVAL_TTL_HOURS`. Chỉ admin của org gốc thấy mục; space dùng giá trị của org gốc. Mỗi trường
 * hiện mặc định của nền tảng và nút về mặc định; lưu chỉ gửi trường đã đổi, kèm version (sửa ở nơi khác → tải lại).
 */
export function OrgSettings({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const settings = useApiResource((signal) => getOrgSettings({ devUser, signal }), [devUser], undefined,
    `settings:organization:${devUser}`);
  if (!settings.data) {
    return settings.error ? <ApiErrorBanner error={settings.error} onRetry={settings.reload} />
      : <LoadingRegion loading label={t('settings.loading')} />;
  }
  return <OrgSettingsForm key={settings.data.version} devUser={devUser} view={settings.data} onReload={settings.reload} />;
}

function OrgSettingsForm({ devUser, view, onReload }: { devUser: string; view: OrgSettingsView; onReload: () => void }) {
  const { t, i18n } = useTranslation();
  const initial = useMemo(() => draftOf(view), [view]);
  const [draft, setDraft] = useState<Draft>(initial);
  const [ttlText, setTtlText] = useState(initial.approval_ttl_hours === null ? '' : String(initial.approval_ttl_hours));
  const [saving, setSaving] = useState(false);
  const [serverError, setServerError] = useState<{ field: OrgSettingField; message: string } | null>(null);
  const defaults = view.defaults;
  const value = <K extends OrgSettingField>(field: K): Values[K] => (draft[field] ?? defaults[field]) as Values[K];
  const set = <K extends OrgSettingField>(field: K, next: Values[K] | null) => {
    setServerError(null);
    setDraft((current) => ({ ...current, [field]: next }));
  };

  const zones = useMemo(() => {
    const list = knownTimeZones();
    const current = value('timezone');
    const all = list.includes(current) ? list : [current, ...list];
    const now = new Date();
    return all.map((zone) => ({ zone, label: `${zone.replace(/_/g, ' ')} (${timeZoneOffsetLabel(zone, now)})` }));
  }, [draft.timezone, defaults.timezone]);

  const ttl = ttlText.trim() === '' ? null : Number(ttlText);
  const errors: Partial<Record<OrgSettingField, string>> = {};
  if (!CLOCK.test(value('workday_start'))) errors.workday_start = t('settings.organization.errors.clock');
  if (!CLOCK.test(value('workday_end'))) errors.workday_end = t('settings.organization.errors.clock');
  else if (!errors.workday_start && value('workday_start') >= value('workday_end')) {
    errors.workday_end = t('settings.organization.errors.order');
  }
  if (value('workdays').length === 0) errors.workdays = t('settings.organization.errors.workdays');
  if (ttl !== null && !(Number.isInteger(ttl) && ttl >= 1 && ttl <= TTL_MAX)) {
    errors.approval_ttl_hours = t('settings.organization.errors.ttl', { max: TTL_MAX });
  }
  if (serverError) errors[serverError.field] = serverError.message;
  const current: Draft = { ...draft, approval_ttl_hours: ttl !== null && Number.isFinite(ttl) ? ttl : null };
  const changed = FIELDS.filter((field) => !same(current[field], initial[field]));
  const valid = Object.keys(errors).length === 0;

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!valid || changed.length === 0) return;
    setSaving(true);
    const body: UpdateOrgSettingsCommand = { expected_version: view.version };
    for (const field of changed) Object.assign(body, { [field]: current[field] });
    try {
      await updateOrgSettings(body, { devUser });
      toastSuccess(t('settings.organization.saved'));
      onReload();
    } catch (cause) {
      const error = asApiError(cause);
      if (error.status === 409) {
        toast(t('settings.organization.conflict'), { severity: 'error' });
        onReload();
      } else if (error.code === 'invalid_org_setting') {
        const field = FIELDS.find((name) => error.message.startsWith(`${name}:`)) ?? 'timezone';
        setServerError({ field, message: error.message.slice(field.length + 1).trim() || error.message });
      } else {
        toastApiError(error);
      }
    } finally {
      setSaving(false);
    }
  };

  const defaultLine = (field: OrgSettingField, shown: string) => (
    <span className="flex flex-wrap items-center gap-2 font-normal text-[var(--muted-foreground)]">
      <span>{t('settings.organization.default', { value: shown })}</span>
      {(field === 'approval_ttl_hours' ? ttl !== null : draft[field] !== null) && (
        <button type="button" className="btn ghost text-xs" onClick={() => {
          if (field === 'approval_ttl_hours') setTtlText('');
          set(field, null);
        }}>{t('settings.organization.useDefault')}</button>
      )}
    </span>
  );
  const errorLine = (field: OrgSettingField) => errors[field] && (
    <span id={`org-${field}-error`} role="alert" className="block font-normal text-[var(--red,inherit)]">{errors[field]}</span>
  );
  const days = (list: readonly number[]) => list.map((day) => weekdayName(day, i18n.language)).join(', ');

  return (
    <form className="max-w-2xl space-y-8" onSubmit={save} noValidate>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.organization.intro')}</p>

      <section className={sectionClass} aria-label={t('settings.organization.timezone.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.organization.timezone.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.organization.timezone.intro')}</p>
        <div className={fieldClass}>
          <label className="block" htmlFor="org-timezone">{t('settings.organization.timezone.label')}</label>
          <select id="org-timezone" className="control w-full" value={value('timezone')} aria-invalid={Boolean(errors.timezone)}
            aria-describedby={errors.timezone ? 'org-timezone-error' : undefined}
            onChange={(event) => set('timezone', event.target.value)}>
            {zones.map(({ zone, label }) => <option key={zone} value={zone}>{label}</option>)}
          </select>
          {defaultLine('timezone', defaults.timezone.replace(/_/g, ' '))}
          {errorLine('timezone')}
        </div>
      </section>

      <section className={sectionClass} aria-label={t('settings.organization.workday.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.organization.workday.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.organization.workday.intro')}</p>
        <div className="grid gap-4 sm:grid-cols-2">
          {(['workday_start', 'workday_end'] as const).map((field) => (
            <div key={field} className={fieldClass}>
              <label className="block" htmlFor={`org-${field}`}>
                {t(`settings.organization.workday.${field === 'workday_start' ? 'start' : 'end'}`)}
              </label>
              <input id={`org-${field}`} className="control w-full" type="time" step={60} value={value(field)}
                aria-invalid={Boolean(errors[field])} aria-describedby={errors[field] ? `org-${field}-error` : undefined}
                onChange={(event) => set(field, event.target.value)} />
              {defaultLine(field, defaults[field])}
              {errorLine(field)}
            </div>
          ))}
        </div>
        <fieldset className={fieldClass} aria-describedby={errors.workdays ? 'org-workdays-error' : undefined}>
          <legend className="mb-1 block">{t('settings.organization.workday.days')}</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-2">
            {WEEKDAYS.map((day) => {
              const checked = value('workdays').includes(day);
              return (
                <label key={day} className="flex items-center gap-1.5 text-sm font-normal">
                  <input type="checkbox" checked={checked} onChange={() => {
                    const next = checked ? value('workdays').filter((item) => item !== day)
                      : [...value('workdays'), day].sort((a, b) => a - b);
                    set('workdays', next);
                  }} />
                  {weekdayName(day, i18n.language)}
                </label>
              );
            })}
          </div>
          {defaultLine('workdays', days(defaults.workdays))}
          {errorLine('workdays')}
        </fieldset>
      </section>

      <section className={sectionClass} aria-label={t('settings.organization.approval.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.organization.approval.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.organization.approval.intro')}</p>
        <div className={fieldClass}>
          <label className="block" htmlFor="org-approval_ttl_hours">{t('settings.organization.approval.label')}</label>
          <input id="org-approval_ttl_hours" className="control w-full sm:w-40" type="number" inputMode="numeric" min={1} max={TTL_MAX} step={1}
            placeholder={String(defaults.approval_ttl_hours)} value={ttlText}
            aria-invalid={Boolean(errors.approval_ttl_hours)}
            aria-describedby={errors.approval_ttl_hours ? 'org-approval_ttl_hours-error' : undefined}
            onChange={(event) => { setServerError(null); setTtlText(event.target.value); }} />
          {defaultLine('approval_ttl_hours', t('settings.organization.approval.hours', { count: defaults.approval_ttl_hours }))}
          {errorLine('approval_ttl_hours')}
        </div>
      </section>

      <div className="flex items-center gap-3">
        <button type="submit" className="btn primary" disabled={saving || !valid || changed.length === 0}>
          {saving ? t('settings.organization.saving') : t('settings.organization.save')}
        </button>
      </div>
    </form>
  );
}
