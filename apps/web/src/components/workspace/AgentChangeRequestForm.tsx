import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useApiResource } from '../../api/useApiResource';
import { ApiError, createTemplateChange, getAgentConfiguration, type AgentConfigurationView, type AgentSummary,
  type CreateConfigurationRevisionCommand } from '../../api/client';
import { fieldClass, inputClass, ModelSelect, sectionClass, sectionHeadingClass } from './AgentFormParts';
import { agentCommand } from './agentCommand';
import { ReasoningEffortField, RunLimitsSection } from './AgentTuningFields';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Dropdown } from '../common/Dropdown';

/**
 * Form gửi yêu cầu sửa cấu hình agent cho admin duyệt (Spec 058 §11). Người gửi chọn agent rồi chỉnh model, mức suy nghĩ
 * và trần một lần chạy; các trường còn lại (tên, instructions, tool…) giữ nguyên như hiện hành. Chỉ gửi, không ghi trực tiếp.
 */
export function AgentChangeRequestForm({ devUser, agents, onCancel, onSubmitted, onEditDirectly }: {
  devUser: string;
  agents: AgentSummary[];
  onCancel: () => void;
  onSubmitted: () => void;
  /** Người gửi tự sửa trực tiếp được agent đã chọn: chuyển sang trình sửa. */
  onEditDirectly: (agentId: string) => void;
}) {
  const { t } = useTranslation();
  const [agentId, setAgentId] = useState<string | null>(null);
  return <section className="space-y-4" aria-label={t('agents.requestForm')}>
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-xl font-semibold leading-tight">{t('agents.requestTitle')}</h2>
      <button type="button" className="btn ghost small" onClick={onCancel}>{t('agents.cancel')}</button>
    </div>
    <p className="text-xs text-[var(--muted-foreground)]">{t('agents.requestIntro')}</p>
    <div className={`${fieldClass} max-w-md`}>
      <span className="block">{t('agents.requestAgent')}</span>
      <Dropdown width="full" aria-label={t('agents.requestAgent')} placeholder={t('agents.requestPickAgent')} value={agentId ?? undefined}
        onChange={setAgentId} options={agents.map(agent => ({ value: agent.agent_id, label: agent.name, sublabel: agent.role }))} />
    </div>
    {agentId && <RequestFields key={`${devUser}:${agentId}`} agentId={agentId} devUser={devUser}
      onSubmitted={onSubmitted} onEditDirectly={onEditDirectly} />}
  </section>;
}

const asError = (cause: unknown) => cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });

function RequestFields({ agentId, devUser, onSubmitted, onEditDirectly }: {
  agentId: string; devUser: string; onSubmitted: () => void; onEditDirectly: (agentId: string) => void;
}) {
  const { t } = useTranslation();
  const config = useApiResource((signal) => getAgentConfiguration(agentId, { devUser, signal }), [agentId, devUser]);
  const [draft, setDraft] = useState<CreateConfigurationRevisionCommand | null>(null);
  const [summary, setSummary] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const submitting = useRef(false);
  const view: AgentConfigurationView | null = config.data;
  // Dựng bản nháp từ cấu hình hiện hành ngay khi đọc xong (một lần cho mỗi agent).
  const current = draft ?? (view ? agentCommand(view) : null);
  const dirty = Boolean(view && current && JSON.stringify(current) !== JSON.stringify(agentCommand(view)));
  const set = <K extends keyof CreateConfigurationRevisionCommand>(key: K, value: CreateConfigurationRevisionCommand[K]) =>
    setDraft(old => ({ ...(old ?? (view ? agentCommand(view) : {} as CreateConfigurationRevisionCommand)), [key]: value }));

  if (config.loading && !view) return <ApiLoading label={t('agents.loadingConfig')} />;
  if (config.error) {
    if (config.error.kind === 'forbidden' && config.error.code !== 'demo_configuration_only') {
      return <p role="alert" className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-3 text-xs">{t('agents.requestNoRead')}</p>;
    }
    return <ApiErrorBanner error={config.error} onRetry={config.reload} />;
  }
  if (!view || !current) return null;
  if (view.can_configure) {
    return <div className="space-y-2 rounded-lg border border-[var(--border)] p-3 text-xs">
      <p>{t('agents.requestDirect')}</p>
      <button type="button" className="btn small" onClick={() => onEditDirectly(agentId)}>{t('agents.requestOpenEditor')}</button>
    </div>;
  }
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!current || submitting.current) return;
    submitting.current = true; setBusy(true); setError(null);
    try {
      await createTemplateChange({ operation: 'agent.configure', target: agentId, summary: summary.trim(), body: current }, { devUser });
      onSubmitted();
    } catch (cause) { setError(asError(cause)); }
    finally { submitting.current = false; setBusy(false); }
  }
  return <form onSubmit={submit} className="space-y-6" aria-label={t('agents.requestForm')}>
    {error && <ApiErrorBanner error={error} onRetry={() => setError(null)} />}
    <fieldset disabled={busy} className="space-y-6">
      <section className={sectionClass} aria-label={t('agents.sectionBehavior')}>
        <h3 className={sectionHeadingClass}>{t('agents.sectionBehavior')}</h3>
        <div className="grid gap-6 md:grid-cols-2">
          <div className={fieldClass}>
            <span className="block">{t('agents.model')}</span>
            <ModelSelect catalog={view.model_catalog} labels={view.model_labels} value={current.model_ref}
              onChange={value => set('model_ref', value)} />
          </div>
          <ReasoningEffortField effort={current.reasoning_effort ?? null} modelDefault={view.model_reasoning_efforts?.[current.model_ref]}
            onChange={value => set('reasoning_effort', value)} />
        </div>
      </section>
      {view.budget_ceilings && <RunLimitsSection budget={current.budget} ceilings={view.budget_ceilings}
        onChange={value => set('budget', value)} />}
      <label className={fieldClass}>{t('agents.requestReason')}
        <textarea className={inputClass} rows={3} maxLength={2000} placeholder={t('agents.requestReasonPlaceholder')}
          value={summary} onChange={event => setSummary(event.target.value)} />
      </label>
    </fieldset>
    <div className="flex justify-end gap-2">
      <button type="button" className="btn ghost" disabled={busy || !dirty} onClick={() => setDraft(null)}>{t('agents.discard')}</button>
      <button type="submit" className="btn primary" disabled={busy || !dirty}>
        {busy ? t('agents.submitting') : t('agents.submitRequest')}
      </button>
    </div>
  </form>;
}
