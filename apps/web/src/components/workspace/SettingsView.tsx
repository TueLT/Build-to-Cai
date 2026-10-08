import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatDateTime } from '../../lib/locale';
import { Navigate, NavLink, Route, Routes } from 'react-router-dom';
import { Cpu, ListChecks, MessageSquare, Plug } from 'lucide';
import {
  ApiError,
  getModelSettings,
  listModelSettingsRevisions,
  updateModelSettings,
  type ModelSettingsRevisionView,
  type ModelSettingsView,
  type ApprovalMode,
  type ReasoningSummaryMode,
} from '../../api/client';
import { THEME_PREFERENCES, setThemePreference, useThemePreference } from '../../lib/theme';
import { useApprovalMode } from '../../api/useApprovalMode';
import { CHAT_LAYOUTS, setChatLayout, useChatLayout, type ChatLayout } from '../../lib/chatLayout';
import { useApiResource, type ApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { Dropdown } from '../common/Dropdown';
import { MorphIcon } from '../common/MorphIcon';
import { ConnectionsView } from './ConnectionsView';
import { fieldClass, inputClass, sectionClass, sectionHeadingClass } from './AgentFormParts';

/**
 * Trang "Cài đặt": menu con bên trái, mỗi mục một route.
 * - Model (`/settings`, Spec 033): thiết lập model của org — trần token mỗi lượt, model áp cho mọi agent, budget lượt
 *   model của một run và cả cây run, budget token một run/cả cây và thời gian chạy của cây (Spec 036), chế độ tóm tắt
 *   suy nghĩ — kèm lịch sử để dùng lại bản cũ. Hiện khi
 *   `GET /settings/model` trả 200 (`agent.configure` trên mọi agent).
 * - Kết nối (`/settings/connectors`, Spec 016/018): danh mục connector của deployment. Hiện khi `GET /connectors` trả
 *   200 (`connector.manage`).
 * - Chế độ duyệt (`/settings/approval`, Spec 054 §1): chế độ của chính người dùng (`/me/preferences`), luôn hiện. Công tắc
 *   tắt `auto` cho cả org nằm ở mục Model (thiết lập org của Spec 033).
 * Menu chỉ ẩn/hiện theo các probe đó; mọi quyền và giới hạn vẫn kiểm ở server (mở thẳng URL thiếu quyền thì báo lỗi).
 */

/** Giá trị Dropdown cho "không ghi đè"; không trùng model_ref/chế độ vì các giá trị đó không rỗng. */
const DEFAULT = '';
const REASONING_MODES: ReasoningSummaryMode[] = ['off', 'auto', 'detailed'];

type NumberField = 'max_output_tokens' | 'max_model_steps' | 'tree_max_model_steps' | 'max_tokens' | 'tree_max_tokens'
  | 'tree_max_seconds';
const NUMBER_FIELDS: NumberField[] = [
  'max_output_tokens', 'max_model_steps', 'tree_max_model_steps', 'max_tokens', 'tree_max_tokens', 'tree_max_seconds',
];
const CEILING: Record<NumberField, `${NumberField}_ceiling`> = {
  max_output_tokens: 'max_output_tokens_ceiling',
  max_model_steps: 'max_model_steps_ceiling',
  tree_max_model_steps: 'tree_max_model_steps_ceiling',
  max_tokens: 'max_tokens_ceiling',
  tree_max_tokens: 'tree_max_tokens_ceiling',
  tree_max_seconds: 'tree_max_seconds_ceiling',
};

// Spec 055 §7: ngưỡng tóm tắt hội thoại (% cửa sổ context của model), mặc định 50 / 75.
type CompactionField = 'compaction_soft_pct' | 'compaction_hard_pct';
const COMPACTION_DEFAULTS: Record<CompactionField, number> = { compaction_soft_pct: 50, compaction_hard_pct: 75 };

type Draft = Record<NumberField | CompactionField | 'model_ref' | 'reasoning_summary', string>
  & { auto_mode_disabled: boolean };

function draftOf(values: ModelSettingsRevisionView): Draft {
  return {
    max_output_tokens: values.max_output_tokens?.toString() ?? '',
    max_model_steps: values.max_model_steps?.toString() ?? '',
    tree_max_model_steps: values.tree_max_model_steps?.toString() ?? '',
    // Spec 036: budget token một run / cả cây và thời gian chạy của cây (giây).
    max_tokens: values.max_tokens?.toString() ?? '',
    tree_max_tokens: values.tree_max_tokens?.toString() ?? '',
    tree_max_seconds: values.tree_max_seconds?.toString() ?? '',
    model_ref: values.model_ref ?? DEFAULT,
    reasoning_summary: values.reasoning_summary ?? DEFAULT,
    auto_mode_disabled: values.auto_mode_disabled ?? false,
    compaction_soft_pct: String(values.compaction_soft_pct ?? COMPACTION_DEFAULTS.compaction_soft_pct),
    compaction_hard_pct: String(values.compaction_hard_pct ?? COMPACTION_DEFAULTS.compaction_hard_pct),
  };
}

function parseCount(text: string): number | null {
  const trimmed = text.trim();
  return trimmed === '' ? null : Number(trimmed);
}

/** Mục "Cài đặt" chỉ hiện khi API cho phép: thử GET /settings/model, 403 thì ẩn. `null` = probe chưa trả về. */
export function useModelSettingsAccess(devUser: string): boolean | null {
  const probe = useApiResource((signal) => getModelSettings({ devUser, signal }).then(() => true), [devUser]);
  if (probe.data === true) return true;
  return probe.loading ? null : false;
}

export function SettingsView({ devUser }: { devUser: string }) {
  const canEditModel = useModelSettingsAccess(devUser);
  const { t } = useTranslation();
  // Mục Kết nối luôn hiện (Spec 032: phần "Tài khoản của bạn" dành cho mọi member; phần quản trị trong trang
  // tự ẩn khi GET /connectors trả 403). Mục Model chỉ hiện khi có quyền xem cấu hình model.
  const sections = [
    ...(canEditModel === true ? [{ to: '/settings', end: true, label: t('settings.nav.model'), icon: Cpu }] : []),
    { to: '/settings/connectors', end: false, label: t('settings.nav.connectors'), icon: Plug },
    { to: '/settings/approval', end: false, label: t('settings.nav.approval'), icon: ListChecks },
    { to: '/settings/appearance', end: false, label: t('settings.nav.appearance'), icon: MessageSquare },
  ];
  return (
    <div className="flex flex-col gap-6 md:flex-row md:items-start">
      <nav aria-label={t('settings.navLabel')} className="flex gap-1 overflow-x-auto md:w-48 md:flex-none md:flex-col">
        {sections.map((section) => (
          <NavLink key={section.to} to={section.to} end={section.end}
            className={({ isActive }) => `nav-item whitespace-nowrap ${isActive ? 'active' : ''}`}>
            <MorphIcon icon={section.icon} size={16} />
            <span className="flex-1 text-left">{section.label}</span>
          </NavLink>
        ))}
      </nav>
      <div className="min-w-0 flex-1">
        <Routes>
          {/* Có quyền Model thì vào thẳng mục đó; không thì vào Kết nối (luôn xem được phần của mình). Chờ probe
              trả về rồi mới chọn — chuyển hướng lúc đang probe sẽ đẩy cả người có quyền Model sang Kết nối. */}
          <Route index element={canEditModel === null ? <LoadingRegion loading label={t('settings.loading')} />
            : canEditModel ? <ModelSettingsPanel devUser={devUser} /> : <Navigate to="/settings/connectors" replace />} />
          <Route path="connectors" element={<ConnectionsView devUser={devUser} />} />
          <Route path="approval" element={<ApprovalModeSettings />} />
          <Route path="appearance" element={<ChatAppearanceSettings />} />
          <Route path="*" element={<Navigate to="/settings" replace />} />
        </Routes>
      </div>
    </div>
  );
}

export function ModelSettingsPanel({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const settings = useApiResource((signal) => getModelSettings({ devUser, signal }), [devUser], undefined, `settings:model:${devUser}`);
  const history = useApiResource(
    (signal) => listModelSettingsRevisions({ devUser, signal }), [devUser], undefined, `settings:model-history:${devUser}`
  );
  // Có bản đệm (quay lại trang) thì dựng form ngay, không qua một khung hình "đang tải".
  const [draft, setDraft] = useState<Draft | null>(() => (settings.data ? draftOf(settings.data) : null));
  const [notice, setNotice] = useState<Notice | null>(null);
  const appliedRef = useRef(settings.data ? JSON.stringify(settings.data) : null);

  // Tải (lại) bản của server → form theo bản mới. Bản đọc ngầm giống hệt bản đang có (mở lại trang
  // từ bản đệm) thì giữ nguyên form, không xóa thứ người dùng vừa gõ.
  useEffect(() => {
    if (!settings.data) return;
    const serialized = JSON.stringify(settings.data);
    if (serialized === appliedRef.current) return;
    appliedRef.current = serialized;
    setDraft(draftOf(settings.data));
  }, [settings.data]);

  if (settings.error) return <ApiErrorBanner error={settings.error} onRetry={settings.reload} />;
  // Chỉ chờ lần tải đầu; tải lại sau khi lưu giữ form (và thông báo) trên màn hình.
  if (!settings.data || !draft) return <LoadingRegion loading label={t('settings.loading')} />;

  const reload = () => {
    settings.reload();
    history.reload();
  };
  const reuse = (revision: ModelSettingsRevisionView) => {
    setDraft(draftOf(revision));
    setNotice({ tone: 'ok', text: t('settings.history.reused', { version: revision.version }) });
  };

  return (
    <div className="max-w-2xl space-y-8">
      <ModelSettingsForm devUser={devUser} view={settings.data} draft={draft} onDraft={setDraft}
        notice={notice} onNotice={setNotice} onReload={reload} />
      <SettingsHistory view={settings.data} history={history} onReuse={reuse} />
    </div>
  );
}

type Notice = { tone: 'ok' | 'warn'; text: string };

function ModelSettingsForm({ devUser, view, draft, onDraft, notice, onNotice, onReload }: {
  devUser: string; view: ModelSettingsView; draft: Draft; onDraft: (draft: Draft) => void;
  notice: Notice | null; onNotice: (notice: Notice | null) => void; onReload: () => void;
}) {
  const { t } = useTranslation();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const parsed = Object.fromEntries(NUMBER_FIELDS.map((field) => [field, parseCount(draft[field])])) as Record<NumberField, number | null>;
  const fieldValid = (field: NumberField) => {
    const value = parsed[field];
    return value === null || (Number.isInteger(value) && value >= 1 && value <= view[CEILING[field]]);
  };
  // Budget cây hiệu lực không nhỏ hơn budget một run hiệu lực (server kiểm lại).
  const perRun = parsed.max_model_steps ?? view.max_model_steps_ceiling;
  const perTree = parsed.tree_max_model_steps ?? view.tree_max_model_steps_ceiling;
  const budgetsValid = !fieldValid('max_model_steps') || !fieldValid('tree_max_model_steps') || perTree >= perRun;
  // Spec 036: cùng luật cho token.
  const tokensPerRun = parsed.max_tokens ?? view.max_tokens_ceiling;
  const tokensPerTree = parsed.tree_max_tokens ?? view.tree_max_tokens_ceiling;
  const tokensValid = !fieldValid('max_tokens') || !fieldValid('tree_max_tokens') || tokensPerTree >= tokensPerRun;
  // Spec 055 §7: 0 < ngưỡng mềm < ngưỡng cứng ≤ 100 (server kiểm lại).
  const softPct = parseCount(draft.compaction_soft_pct) ?? COMPACTION_DEFAULTS.compaction_soft_pct;
  const hardPct = parseCount(draft.compaction_hard_pct) ?? COMPACTION_DEFAULTS.compaction_hard_pct;
  const compactionValid = Number.isInteger(softPct) && Number.isInteger(hardPct) && softPct > 0 && softPct < hardPct
    && hardPct <= 100;
  const valid = NUMBER_FIELDS.every(fieldValid) && budgetsValid && tokensValid && compactionValid;
  const dirty = JSON.stringify(draft) !== JSON.stringify(draftOf(view));
  const set = (key: Exclude<keyof Draft, 'auto_mode_disabled'>, value: string) => onDraft({ ...draft, [key]: value });

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!valid || !dirty) return;
    setSaving(true);
    setError(null);
    onNotice(null);
    try {
      const saved = await updateModelSettings({
        expected_version: view.version,
        max_output_tokens: parsed.max_output_tokens,
        max_model_steps: parsed.max_model_steps,
        tree_max_model_steps: parsed.tree_max_model_steps,
        max_tokens: parsed.max_tokens,
        tree_max_tokens: parsed.tree_max_tokens,
        tree_max_seconds: parsed.tree_max_seconds,
        model_ref: draft.model_ref === DEFAULT ? null : draft.model_ref,
        reasoning_summary: draft.reasoning_summary === DEFAULT ? null : draft.reasoning_summary as ReasoningSummaryMode,
        auto_mode_disabled: draft.auto_mode_disabled,
        compaction_soft_pct: softPct,
        compaction_hard_pct: hardPct,
      }, { devUser });
      onNotice({ tone: 'ok', text: t('settings.saved', { version: saved.version }) });
      onReload();
    } catch (cause) {
      const apiError = cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
      if (apiError.status === 409) {
        onNotice({ tone: 'warn', text: t('settings.conflict') });
        onReload();
      } else {
        setError(apiError);
      }
    } finally {
      setSaving(false);
    }
  };

  const numberInput = (field: NumberField, extraInvalid?: string) => {
    const ceiling = view[CEILING[field]];
    const ok = fieldValid(field);
    // Chỉ hiện dòng báo lỗi khi nhập sai; không có dòng hướng dẫn.
    const message = !ok ? t('settings.countInvalid', { ceiling }) : extraInvalid;
    const errorId = `settings-${field}-error`;
    return (
      <label className={fieldClass}>
        <span className="block">{t(`settings.fields.${field}`)}</span>
        <input className={inputClass} type="number" inputMode="numeric" min={1} max={ceiling} step={1}
          placeholder={String(ceiling)} value={draft[field]} aria-invalid={Boolean(message)}
          aria-describedby={message ? errorId : undefined} onChange={(e) => set(field, e.target.value)} />
        {message && <span id={errorId} className="block font-normal text-[var(--red,inherit)]">{message}</span>}
      </label>
    );
  };

  const modelOptions = [
    { value: DEFAULT, label: t('settings.modelPerAgent') },
    // Chọn một model = ghi đè model riêng của mọi agent; nhãn nói rõ để không nhầm với model của một agent.
    ...view.model_catalog.map((id) => ({ value: id, label: t('settings.modelForAll', { model: id }), sublabel: view.model_labels?.[id] })),
  ];
  const reasoningOptions = [
    { value: DEFAULT, label: t('settings.reasoning.default', { mode: t(`settings.reasoning.modes.${view.default_reasoning_summary}`) }) },
    ...REASONING_MODES.map((mode) => ({
      value: mode, label: t(`settings.reasoning.modes.${mode}`),
      // Env tắt tóm tắt suy nghĩ thì org chỉ đặt được "Tắt" (server từ chối giá trị khác).
      disabled: !view.reasoning_summary_available && mode !== 'off',
    })),
  ];

  return (
    <form className="space-y-6" onSubmit={save} noValidate>
      {/* <p className="text-sm text-[var(--muted-foreground)]">{t('settings.intro')}</p> */}
      {notice && (
        <div role="status" className={`text-xs ${notice.tone === 'ok' ? 'text-[var(--green,inherit)]' : 'text-[var(--amber,inherit)]'}`}>
          {notice.text}
        </div>
      )}
      {error && <ApiErrorBanner error={error} />}

      <section className={sectionClass} aria-label={t('settings.sections.model')}>
        <h3 className={sectionHeadingClass}>{t('settings.sections.model')}</h3>
        <div className={fieldClass}>
          <span className="block">{t('settings.model')}</span>
          <Dropdown width="full" aria-label={t('settings.model')} value={draft.model_ref} onChange={(v) => set('model_ref', v)}
            options={modelOptions} />
        </div>
        {numberInput('max_output_tokens')}
      </section>

      <section className={sectionClass} aria-label={t('settings.sections.budget')}>
        <h3 className={sectionHeadingClass}>{t('settings.sections.budget')}</h3>
        <div className="grid gap-4 md:grid-cols-2">
          {numberInput('max_model_steps')}
          {numberInput('tree_max_model_steps', budgetsValid ? undefined : t('settings.treeTooSmall'))}
          {numberInput('max_tokens')}
          {numberInput('tree_max_tokens', tokensValid ? undefined : t('settings.treeTokensTooSmall'))}
          {numberInput('tree_max_seconds')}
        </div>
      </section>

      <section className={sectionClass} aria-label={t('settings.sections.reasoning')}>
        <h3 className={sectionHeadingClass}>{t('settings.sections.reasoning')}</h3>
        <div className={fieldClass}>
          <span className="block">{t('settings.reasoning.label')}</span>
          <Dropdown width="full" aria-label={t('settings.reasoning.label')} value={draft.reasoning_summary}
            onChange={(v) => set('reasoning_summary', v)} options={reasoningOptions} />
        </div>
      </section>

      <section className={sectionClass} aria-label={t('settings.compaction.section')}>
        <h3 className={sectionHeadingClass}>{t('settings.compaction.section')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.compaction.hint')}</p>
        <div className="grid gap-4 md:grid-cols-2">
          {(['compaction_soft_pct', 'compaction_hard_pct'] as const).map((field) => (
            <label key={field} className={fieldClass}>
              <span className="block">{t(`settings.compaction.${field}`)}</span>
              <input className={inputClass} type="number" inputMode="numeric" min={1} max={100} step={1}
                placeholder={String(COMPACTION_DEFAULTS[field])} value={draft[field]} aria-invalid={!compactionValid}
                aria-describedby={compactionValid ? undefined : 'settings-compaction-error'}
                onChange={(e) => set(field, e.target.value)} />
            </label>
          ))}
        </div>
        {!compactionValid && (
          <span id="settings-compaction-error" className="block text-xs text-[var(--red,inherit)]">
            {t('settings.compaction.invalid')}
          </span>
        )}
      </section>

      <section className={sectionClass} aria-label={t('settings.autoMode.section')}>
        <h3 className={sectionHeadingClass}>{t('settings.autoMode.section')}</h3>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-0.5" checked={!draft.auto_mode_disabled}
            onChange={(e) => onDraft({ ...draft, auto_mode_disabled: !e.target.checked })} />
          <span>
            <span className="block font-medium">{t('settings.autoMode.label')}</span>
            <span className="block text-xs text-[var(--muted-foreground)]">{t('settings.autoMode.hint')}</span>
          </span>
        </label>
      </section>

      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" className="btn primary" disabled={saving || !dirty || !valid}>
          {saving ? t('settings.saving') : t('settings.save')}
        </button>
      </div>
      {view.updated_by && view.updated_at && (
        <p className="text-xs text-[var(--muted-foreground)]">
          {t('settings.lastUpdated', { user: view.updated_by, time: formatDateTime(view.updated_at) })}
        </p>
      )}
    </form>
  );
}

function SettingsHistory({ view, history, onReuse }: {
  view: ModelSettingsView;
  history: ApiResource<{ items: ModelSettingsRevisionView[] }>;
  onReuse: (revision: ModelSettingsRevisionView) => void;
}) {
  const { t } = useTranslation();
  const orDefault = (value: React.ReactNode | null | undefined) => value ?? t('settings.history.default');
  const summary = (item: ModelSettingsRevisionView) => [
    `${t('settings.history.model')}: ${orDefault(item.model_ref)}`,
    `${t('settings.history.tokens')}: ${orDefault(item.max_output_tokens)}`,
    `${t('settings.history.steps')}: ${orDefault(item.max_model_steps)}`,
    `${t('settings.history.tree')}: ${orDefault(item.tree_max_model_steps)}`,
    `${t('settings.history.runTokens')}: ${orDefault(item.max_tokens)}`,
    `${t('settings.history.treeTokens')}: ${orDefault(item.tree_max_tokens)}`,
    `${t('settings.history.treeSeconds')}: ${orDefault(item.tree_max_seconds)}`,
    `${t('settings.history.reasoning')}: ${item.reasoning_summary ? t(`settings.reasoning.modes.${item.reasoning_summary}`) : t('settings.history.default')}`,
    `${t('settings.history.autoMode')}: ${item.auto_mode_disabled ? t('settings.reasoning.modes.off') : t('settings.history.default')}`,
    `${t('settings.history.compaction')}: ${item.compaction_soft_pct ?? COMPACTION_DEFAULTS.compaction_soft_pct}% / ${item.compaction_hard_pct ?? COMPACTION_DEFAULTS.compaction_hard_pct}%`,
  ].join(' · ');

  return (
    <section className={sectionClass} aria-label={t('settings.history.title')}>
      <h3 className={sectionHeadingClass}>{t('settings.history.title')}</h3>
      {history.error && <ApiErrorBanner error={history.error} onRetry={history.reload} />}
      {!history.error && !history.data && <LoadingRegion loading label={t('settings.history.loading')} />}
      {history.data && history.data.items.length === 0 && (
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.history.empty')}</p>
      )}
      {history.data && history.data.items.length > 0 && (
        <ol className="space-y-2">
          {history.data.items.map((item) => {
            const current = item.version === view.version;
            return (
              <li key={item.version} className="flex flex-wrap items-start gap-3 rounded-lg border border-[var(--border)] p-3 text-xs">
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="font-medium">
                    {t('settings.history.version', { version: item.version })}
                    {current && <span className="ml-2 text-xs text-[var(--green,inherit)]">{t('settings.history.current')}</span>}
                  </p>
                  <p className="text-xs text-[var(--muted-foreground)] break-words">{summary(item)}</p>
                  {item.updated_by && item.updated_at && (
                    <p className="text-xs text-[var(--muted-foreground)]">
                      {t('settings.lastUpdated', { user: item.updated_by, time: formatDateTime(item.updated_at) })}
                    </p>
                  )}
                </div>
                {!current && (
                  <button type="button" className="btn small"
                    aria-label={t('settings.history.reuseLabel', { version: item.version })}
                    onClick={() => onReuse(item)}>
                    {t('settings.history.reuse')}
                  </button>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

const APPROVAL_MODES: ApprovalMode[] = ['auto', 'plan_first'];

/** Hình xem trước một kiểu bố cục: hai tin mẫu (người khác, mình) trong khung mô phỏng màn chat; "sát trái" thì khối tin bám
    mép trái, hai kiểu còn lại là cột hẹp nằm giữa khung. */
function LayoutPreview({ layout }: { layout: ChatLayout }) {
  const { t } = useTranslation();
  const mine = layout === 'split';
  const bubble = 'w-fit max-w-full text-xs';
  return (
    <div aria-hidden="true" data-testid={`layout-preview-${layout}`} className="rounded-lg bg-[var(--background)] p-3">
    <div className={`space-y-2 ${layout === 'wide' ? '' : 'mx-auto max-w-[75%]'}`}>
      <div className="flex items-start gap-2">
        <span className="person-avatar flex h-7 w-7 flex-none items-center justify-center rounded-md text-xs font-semibold"
          style={{ '--person-hue': '150' } as React.CSSProperties}>X</span>
        <div className="min-w-0">
          <div className="text-xs font-medium text-[var(--muted-foreground)]">{t('settings.appearance.preview.other')}</div>
          <div className={bubble}>{t('settings.appearance.preview.hello')}</div>
        </div>
      </div>
      {mine ? (
        <div className="flex flex-col items-end">
          <div className={bubble}>{t('settings.appearance.preview.reply')}</div>
        </div>
      ) : (
        <div className="flex items-start gap-2">
          <span className="person-avatar flex h-7 w-7 flex-none items-center justify-center rounded-md text-xs font-semibold"
            style={{ '--person-hue': '260' } as React.CSSProperties}>B</span>
          <div className="min-w-0">
            <div className="text-xs font-medium text-[var(--muted-foreground)]">{t('settings.appearance.preview.me')}</div>
            <div className={bubble}>{t('settings.appearance.preview.reply')}</div>
          </div>
        </div>
      )}
    </div>
    </div>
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
          <label key={value} className={`flex cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm transition-colors ${
            preference === value ? 'border-[var(--blue)] bg-[var(--blue-soft)]/40' : 'border-[var(--border)] hover:bg-[var(--secondary)]'}`}>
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

/** Kiểu bố cục hội thoại của riêng trình duyệt này (`lib/chatLayout`): Slack cột giữa, Slack sát trái hoặc hai phía (Messenger). */
export function ChatAppearanceSettings() {
  const { t } = useTranslation();
  const layout = useChatLayout();
  const [savedNotice, setSavedNotice] = useState(false);
  return (
    <div className="max-w-2xl space-y-8">
    <ThemeSettings />
    <section className={sectionClass} aria-label={t('settings.appearance.title')}>
      <h3 className={sectionHeadingClass}>{t('settings.appearance.title')}</h3>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.appearance.intro')}</p>
      <div role="radiogroup" aria-label={t('settings.appearance.title')} className="space-y-2">
        {CHAT_LAYOUTS.map((value) => (
          <label key={value} className={`block cursor-pointer space-y-3 rounded-lg border p-3 text-sm transition-colors ${
            layout === value ? 'border-[var(--blue)] bg-[var(--blue-soft)]/40' : 'border-[var(--border)] hover:bg-[var(--secondary)]'}`}>
            <span className="flex items-start gap-2">
              <input type="radio" name="chat-layout" className="mt-0.5" value={value} checked={layout === value}
                onChange={() => { setChatLayout(value); setSavedNotice(true); }} />
              <span>
                <span className="block font-medium">{t(`settings.appearance.layouts.${value}.label`)}</span>
                <span className="block text-xs text-[var(--muted-foreground)]">{t(`settings.appearance.layouts.${value}.description`)}</span>
              </span>
            </span>
            <LayoutPreview layout={value} />
          </label>
        ))}
      </div>
      <p role="status" className="text-xs text-[var(--muted-foreground)]">{savedNotice ? t('settings.appearance.saved') : ''}</p>
    </section>
    </div>
  );
}

/** Chế độ duyệt của chính người dùng (Spec 054 §1): cùng trạng thái với chip cạnh ô nhập (`ApprovalModeContext`). */
export function ApprovalModeSettings() {
  const { t } = useTranslation();
  const approval = useApprovalMode();
  const [savedNotice, setSavedNotice] = useState(false);
  const choose = async (mode: ApprovalMode) => {
    setSavedNotice(false);
    await approval.setMode(mode);
    setSavedNotice(true);
  };
  return (
    <section className={`${sectionClass} max-w-2xl`} aria-label={t('settings.approval.title')}>
      <h3 className={sectionHeadingClass}>{t('settings.approval.title')}</h3>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.approval.intro')}</p>
      {approval.orgDisabled && (
        <p role="note" className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-3 text-xs">
          {t('settings.approval.orgDisabled')}
        </p>
      )}
      {approval.error && <ApiErrorBanner error={approval.error} />}
      <div role="radiogroup" aria-label={t('settings.approval.title')} className="space-y-2">
        {APPROVAL_MODES.map((mode) => (
          <label key={mode} className="flex cursor-pointer items-start gap-2 rounded-lg border border-[var(--border)] p-3 text-sm">
            <input type="radio" name="approval-mode" className="mt-0.5" value={mode} checked={approval.mode === mode}
              disabled={approval.orgDisabled || approval.saving} onChange={() => void choose(mode)} />
            <span>
              <span className="block font-medium">{t(`settings.approval.modes.${mode}.label`)}</span>
              <span className="block text-xs text-[var(--muted-foreground)]">{t(`settings.approval.modes.${mode}.description`)}</span>
            </span>
          </label>
        ))}
      </div>
      <p role="status" className="text-xs text-[var(--muted-foreground)]">
        {approval.saving ? t('settings.approval.saving') : savedNotice && !approval.error ? t('settings.approval.saved') : ''}
      </p>
    </section>
  );
}
