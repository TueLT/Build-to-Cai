import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  asApiError, createApprovalRule, deleteApprovalRule, getApprovalRules, setApprovalAppLevel, updateApprovalRule,
  updateApprovalSettings, type ApiError, type ApprovalAppLevel, type ApprovalAppView, type ApprovalRuleBehavior,
  type ApprovalRuleView, type ApprovalRulesView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { toastApiError, toastSuccess } from '../common/Toaster';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';

type Scope = 'own' | 'org';
const BEHAVIORS: ApprovalRuleBehavior[] = ['ask_first', 'allow_auto'];
const LEVELS: ApprovalAppLevel[] = ['ask', 'default', 'allow_all'];

/**
 * Quy tắc duyệt (Spec 167, AV-3, AP-6, AD-6) dưới "Chế độ duyệt": quy tắc của mình (Hỏi trước / Tự cho phép), mức theo
 * ứng dụng, và — với người quản trị — quy tắc của tổ chức và công tắc "Thành viên được thêm quy tắc Tự cho phép". Quy tắc
 * chỉ áp ở chế độ Tự động; đăng bài, chi tiền, nhắn khách hàng, xóa và đổi quyền luôn cần người duyệt (server kiểm).
 */
export function ApprovalRulesSettings({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const rules = useApiResource((signal) => getApprovalRules({ devUser, signal }), [devUser], undefined,
    `settings:approval-rules:${devUser}`);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const data = rules.data;
  if (!data) {
    return rules.error ? <ApiErrorBanner error={rules.error} onRetry={rules.reload} />
      : <LoadingRegion loading label={t('settings.loading')} />;
  }

  const run = async (action: () => Promise<unknown>, saved?: string) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      if (saved) toastSuccess(saved);
      rules.reload();
    } catch (cause) {
      const failure = asApiError(cause);
      setError(failure);
      toastApiError(failure);
      if (failure.kind === 'conflict') rules.reload();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-2xl space-y-8">
      <section className={sectionClass} aria-label={t('settings.approvalRules.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.approvalRules.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.approvalRules.intro')}</p>
        {error && <ApiErrorBanner error={error} />}
        {data.org_rules.length > 0 && (
          <div className="space-y-2">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              {t('settings.approvalRules.orgRules')}
            </h4>
            <RuleList rules={data.org_rules} readOnly={!data.can_manage_org} busy={busy}
              onSave={(rule, behavior, text) => run(() => updateApprovalRule(rule.rule_id,
                { behavior, text, expected_version: rule.version }, { devUser }), t('settings.approvalRules.saved'))}
              onDelete={(rule) => run(() => deleteApprovalRule(rule.rule_id, { devUser }), t('settings.approvalRules.deleted'))} />
          </div>
        )}
        <div className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            {t('settings.approvalRules.myRules')}
          </h4>
          {data.rules.length === 0 ? (
            <p className="text-xs text-[var(--muted-foreground)]">{t('settings.approvalRules.empty')}</p>
          ) : (
            <RuleList rules={data.rules} busy={busy} canAllow={data.members_can_allow}
              onSave={(rule, behavior, text) => run(() => updateApprovalRule(rule.rule_id,
                { behavior, text, expected_version: rule.version }, { devUser }), t('settings.approvalRules.saved'))}
              onDelete={(rule) => run(() => deleteApprovalRule(rule.rule_id, { devUser }), t('settings.approvalRules.deleted'))} />
          )}
          {!data.members_can_allow && (
            <p role="note" className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-3 text-xs">
              {t('settings.approvalRules.membersCannotAllow')}
            </p>
          )}
          <AddRule scope="own" busy={busy} canAllow={data.members_can_allow || data.can_manage_org}
            atLimit={data.rules.length >= data.max_rules}
            onAdd={(body) => run(() => createApprovalRule({ ...body, scope: 'own' }, { devUser }), t('settings.approvalRules.added'))} />
        </div>
      </section>

      {data.apps.length > 0 && (
        <AppLevels apps={data.apps} scope="own" busy={busy}
          onLevel={(app, level) => run(() => setApprovalAppLevel(app.connector_id, { scope: 'own', level }, { devUser }),
            t('settings.approvalRules.saved'))} />
      )}

      {data.can_manage_org && <OrgSection data={data} busy={busy} devUser={devUser} run={run} />}
    </div>
  );
}

function OrgSection({ data, busy, devUser, run }: {
  data: ApprovalRulesView; busy: boolean; devUser: string;
  run: (action: () => Promise<unknown>, saved?: string) => Promise<void>;
}) {
  const { t } = useTranslation();
  const labelId = useId();
  const helpId = useId();
  return (
    <section className={sectionClass} aria-label={t('settings.approvalRules.org.title')}>
      <h3 className={sectionHeadingClass}>{t('settings.approvalRules.org.title')}</h3>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.approvalRules.org.intro')}</p>
      <div className="flex items-center justify-between gap-4 rounded-lg border border-[var(--border)] px-4 py-3">
        <div className="min-w-0 space-y-0.5">
          <p id={labelId} className="text-sm font-medium">{t('settings.approvalRules.org.membersCanAllow')}</p>
          <p id={helpId} className="text-xs text-[var(--muted-foreground)]">{t('settings.approvalRules.org.membersCanAllowHelp')}</p>
        </div>
        <button type="button" role="switch" className="toggle-switch flex-none" aria-labelledby={labelId}
          aria-describedby={helpId} aria-checked={data.members_can_allow} disabled={busy}
          onClick={() => void run(() => updateApprovalSettings({
            members_can_allow: !data.members_can_allow, expected_version: data.settings_version }, { devUser }),
          t('settings.approvalRules.saved'))} />
      </div>
      <AddRule scope="org" busy={busy} canAllow
        onAdd={(body) => run(() => createApprovalRule({ ...body, scope: 'org' }, { devUser }), t('settings.approvalRules.added'))} />
      {data.apps.length > 0 && (
        <AppLevels apps={data.apps} scope="org" busy={busy}
          onLevel={(app, level) => run(() => setApprovalAppLevel(app.connector_id, { scope: 'org', level }, { devUser }),
            t('settings.approvalRules.saved'))} />
      )}
    </section>
  );
}

function RuleList({ rules, readOnly = false, busy, canAllow = true, onSave, onDelete }: {
  rules: ApprovalRuleView[]; readOnly?: boolean; busy: boolean; canAllow?: boolean;
  onSave: (rule: ApprovalRuleView, behavior: ApprovalRuleBehavior, text: string) => Promise<void>;
  onDelete: (rule: ApprovalRuleView) => Promise<void>;
}) {
  return (
    <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]">
      {rules.map((rule) => (
        <RuleRow key={rule.rule_id} rule={rule} readOnly={readOnly} busy={busy} canAllow={canAllow}
          onSave={(behavior, text) => onSave(rule, behavior, text)} onDelete={() => onDelete(rule)} />
      ))}
    </ul>
  );
}

function RuleRow({ rule, readOnly, busy, canAllow, onSave, onDelete }: {
  rule: ApprovalRuleView; readOnly: boolean; busy: boolean; canAllow: boolean;
  onSave: (behavior: ApprovalRuleBehavior, text: string) => Promise<void>; onDelete: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const scope = useScopeLabel(rule);
  const [editing, setEditing] = useState(false);
  const [behavior, setBehavior] = useState(rule.behavior);
  const [text, setText] = useState(rule.text);
  const fieldId = useId();
  if (editing) {
    return (
      <li className="space-y-2 px-4 py-3">
        <BehaviorPicker value={behavior} onChange={setBehavior} canAllow={canAllow || rule.behavior === 'allow_auto'}
          name={`behavior-${rule.rule_id}`} />
        <label htmlFor={fieldId} className="sr-only">{t('settings.approvalRules.text')}</label>
        <textarea id={fieldId} rows={2} maxLength={300} value={text} onChange={(event) => setText(event.target.value)}
          className="control w-full resize-none text-sm" />
        <div className="flex justify-end gap-2">
          <button type="button" className="btn ghost text-xs" onClick={() => setEditing(false)}>{t('settings.approvalRules.cancel')}</button>
          <button type="button" className="btn text-xs" disabled={busy || !text.trim()}
            onClick={() => void onSave(behavior, text.trim()).then(() => setEditing(false))}>{t('settings.approvalRules.save')}</button>
        </div>
      </li>
    );
  }
  return (
    <li className="flex items-start justify-between gap-3 px-4 py-3">
      <div className="min-w-0 space-y-1">
        <p className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className={`badge ${rule.behavior === 'ask_first' ? 'decide' : 'green'}`}>
            {t(`settings.approvalRules.behaviors.${rule.behavior}.label`)}
          </span>
          {scope && <span className="text-[var(--muted-foreground)]">{scope}</span>}
          {!rule.applies && <span className="badge">{t('settings.approvalRules.notApplied')}</span>}
        </p>
        <p className="text-sm break-words">{rule.text}</p>
      </div>
      {!readOnly && rule.origin !== 'app_level' && (
        <div className="flex flex-none gap-1">
          <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => setEditing(true)}
            aria-label={t('settings.approvalRules.editRule', { text: rule.text })}>{t('settings.approvalRules.edit')}</button>
          <button type="button" className="btn ghost text-xs" disabled={busy} onClick={() => void onDelete()}
            aria-label={t('settings.approvalRules.deleteRule', { text: rule.text })}>{t('settings.approvalRules.delete')}</button>
        </div>
      )}
    </li>
  );
}

/** Phạm vi của quy tắc theo lời: agent, hành động, ứng dụng; không phạm vi → null (quy tắc chỉ có câu chữ). */
function useScopeLabel(rule: ApprovalRuleView): string | null {
  const { t } = useTranslation();
  const { agents } = useDirectory();
  const parts: string[] = [];
  if (rule.agent_id) parts.push(agents.find((agent) => agent.agent_id === rule.agent_id)?.name ?? rule.agent_id);
  if (rule.action) parts.push(rule.action);
  if (rule.connector_id) parts.push(rule.connector_id);
  return parts.length ? t('settings.approvalRules.scope', { scope: parts.join(' · ') }) : null;
}

function BehaviorPicker({ value, onChange, canAllow, name }: {
  value: ApprovalRuleBehavior; onChange: (value: ApprovalRuleBehavior) => void; canAllow: boolean; name: string;
}) {
  const { t } = useTranslation();
  return (
    <div role="radiogroup" aria-label={t('settings.approvalRules.behavior')} className="grid gap-2 sm:grid-cols-2">
      {BEHAVIORS.map((item) => (
        <label key={item} className={`flex items-start gap-2 rounded-lg border p-2.5 text-xs ${value === item
          ? 'border-[var(--selected)] bg-[var(--selected-soft)]' : 'border-[var(--border)]'}`}>
          <input type="radio" name={name} className="mt-0.5" checked={value === item}
            disabled={item === 'allow_auto' && !canAllow} onChange={() => onChange(item)} />
          <span>
            <span className="block font-medium">{t(`settings.approvalRules.behaviors.${item}.label`)}</span>
            <span className="block text-[var(--muted-foreground)]">{t(`settings.approvalRules.behaviors.${item}.description`)}</span>
          </span>
        </label>
      ))}
    </div>
  );
}

function AddRule({ scope, busy, canAllow, atLimit = false, onAdd }: {
  scope: Scope; busy: boolean; canAllow: boolean; atLimit?: boolean;
  onAdd: (body: { behavior: ApprovalRuleBehavior; text: string; agent_id?: string | null }) => Promise<void>;
}) {
  const { t } = useTranslation();
  const { agents } = useDirectory();
  const [behavior, setBehavior] = useState<ApprovalRuleBehavior>('ask_first');
  const [text, setText] = useState('');
  const [agentId, setAgentId] = useState('');
  const textId = useId();
  const agentFieldId = useId();
  const submit = async () => {
    await onAdd({ behavior, text: text.trim(), agent_id: agentId || null });
    setText('');
  };
  return (
    <form className="space-y-2 rounded-lg border border-dashed border-[var(--border)] p-3"
      aria-label={t(`settings.approvalRules.add.${scope}`)}
      onSubmit={(event) => { event.preventDefault(); if (text.trim()) void submit(); }}>
      <p className="text-xs font-semibold">{t(`settings.approvalRules.add.${scope}`)}</p>
      <BehaviorPicker value={behavior} onChange={setBehavior} canAllow={canAllow} name={`new-behavior-${scope}`} />
      <label htmlFor={textId} className="block text-xs font-medium">{t('settings.approvalRules.text')}</label>
      <textarea id={textId} rows={2} maxLength={300} value={text} onChange={(event) => setText(event.target.value)}
        placeholder={t(`settings.approvalRules.placeholder.${behavior}`)} className="control w-full resize-none text-sm" />
      {agents.length > 0 && (
        <div>
          <label htmlFor={agentFieldId} className="block text-xs font-medium">{t('settings.approvalRules.agent')}</label>
          <select id={agentFieldId} className="control mt-1 w-full text-sm" value={agentId}
            onChange={(event) => setAgentId(event.target.value)}>
            <option value="">{t('settings.approvalRules.anyAgent')}</option>
            {agents.map((agent) => <option key={agent.agent_id} value={agent.agent_id}>{agent.name}</option>)}
          </select>
        </div>
      )}
      {atLimit && <p className="text-xs text-[var(--amber)]">{t('settings.approvalRules.limit')}</p>}
      <div className="flex justify-end">
        <button type="submit" className="btn text-xs" disabled={busy || atLimit || !text.trim()}>
          {t('settings.approvalRules.addButton')}
        </button>
      </div>
    </form>
  );
}

function AppLevels({ apps, scope, busy, onLevel }: {
  apps: ApprovalAppView[]; scope: Scope; busy: boolean;
  onLevel: (app: ApprovalAppView, level: ApprovalAppLevel) => Promise<void>;
}) {
  const { t } = useTranslation();
  const baseId = useId();
  return (
    <section className={sectionClass} aria-label={t(`settings.approvalRules.apps.title.${scope}`)}>
      <h3 className={sectionHeadingClass}>{t(`settings.approvalRules.apps.title.${scope}`)}</h3>
      <p className="text-xs text-[var(--muted-foreground)]">{t('settings.approvalRules.apps.intro')}</p>
      <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]">
        {apps.map((app, index) => {
          const level = scope === 'org' ? app.org_level : app.level;
          const id = `${baseId}-${index}`;
          return (
            <li key={app.connector_id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div className="min-w-0">
                <label htmlFor={id} className="text-sm font-medium">{app.name}</label>
                {app.human_only && (
                  <p className="text-xs text-[var(--muted-foreground)]">{t('settings.approvalRules.apps.humanOnly')}</p>
                )}
                {scope === 'own' && app.org_level !== 'default' && (
                  <p className="text-xs text-[var(--muted-foreground)]">
                    {t('settings.approvalRules.apps.orgLevel', { level: t(`settings.approvalRules.apps.levels.${app.org_level}`) })}
                  </p>
                )}
              </div>
              <select id={id} className="control text-sm" value={level} disabled={busy}
                onChange={(event) => void onLevel(app, event.target.value as ApprovalAppLevel)}>
                {LEVELS.map((item) => (
                  <option key={item} value={item} disabled={item === 'allow_all' && app.human_only}>
                    {t(`settings.approvalRules.apps.levels.${item}`)}
                  </option>
                ))}
              </select>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
