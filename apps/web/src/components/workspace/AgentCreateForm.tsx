import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, createAgent, type AgentCreationOptions, type AgentLifecycleReceipt,
  type CreateAgentCommand } from '../../api/client';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { Dropdown } from '../common/Dropdown';

const inputClass = 'w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-sm text-[var(--foreground)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--blue)]';
const asError = (cause: unknown) => cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });

type ListField = 'tools' | 'corpora' | 'skills' | 'delegates' | 'effects';

function emptyDraft(options: AgentCreationOptions): CreateAgentCommand {
  return {
    expected_template_version: options.template_version, member_id: '', display_name: '', position: '',
    responsibilities: '', instructions: '', model_ref: options.default_model_ref,
    supervisor_role: options.supervisor_roles[0] ?? '', tools: [], corpora: [], skills: [], delegates: [],
    effects: [], reports_to: null,
  };
}

/**
 * Form tạo agent (Spec 014 §2, §4). Mọi lựa chọn lấy từ `GET /agents/creation-options`: API chỉ trả thứ người
 * dùng đang có quyền gắn, nên form không cho chọn gì vượt quyền; server vẫn kiểm lại và validate Template.
 */
export function AgentCreateForm({ devUser, options, onCreated, onCancel }: {
  devUser: string;
  options: AgentCreationOptions;
  onCreated: (receipt: AgentLifecycleReceipt) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<CreateAgentCommand>(() => emptyDraft(options));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const set = <K extends keyof CreateAgentCommand>(key: K, value: CreateAgentCommand[K]) =>
    setDraft(old => ({ ...old, [key]: value }));
  const list = (field: ListField): string[] => draft[field] ?? [];
  const toggle = (field: ListField, id: string, checked: boolean) =>
    set(field, checked ? [...list(field), id] : list(field).filter(item => item !== id));

  const choices = (field: ListField, legend: string, items: { id: string; name: string; description?: string }[]) =>
    <fieldset aria-label={legend} className="space-y-1">
      <legend className="font-semibold text-sm">{legend}</legend>
      {items.length ? items.map(item => <label key={item.id} className="flex items-start gap-2 text-sm py-0.5">
        <input type="checkbox" className="mt-1" checked={list(field).includes(item.id)}
          onChange={e => toggle(field, item.id, e.target.checked)} />
        <span className="min-w-0 break-words"><span className="block">{item.name}
          {item.name !== item.id && <span className="ml-1 font-mono text-xs text-[var(--muted-foreground)]">{item.id}</span>}</span>
          {item.description && <span className="block text-xs text-[var(--muted-foreground)]">{item.description}</span>}</span>
      </label>) : <p className="text-sm text-[var(--muted-foreground)]">{t('agents.none')}</p>}
    </fieldset>;

  async function submit(e: React.FormEvent) {
    e.preventDefault(); if (busy) return;
    setBusy(true); setError(null);
    try {
      onCreated(await createAgent({ ...draft, reports_to: draft.reports_to || null }, { devUser }));
    } catch (cause) { setError(asError(cause)); }
    finally { setBusy(false); }
  }

  return <form onSubmit={submit} className="space-y-4" aria-label={t('agents.createTitle')}>
    <h2 className="text-lg font-semibold">{t('agents.createTitle')}</h2>
    <p className="text-xs text-[var(--muted-foreground)]">{t('agents.createHint')}</p>
    {error && <ApiErrorBanner error={error} />}
    <fieldset disabled={busy} className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <label className="text-sm space-y-1 block">{t('agents.memberId')}<input className={inputClass} required
          pattern="[a-z0-9][a-z0-9\-]{0,62}" value={draft.member_id} onChange={e => set('member_id', e.target.value)} /></label>
        <label className="text-sm space-y-1 block">{t('agents.displayName')}<input className={inputClass} required maxLength={200}
          value={draft.display_name} onChange={e => set('display_name', e.target.value)} /></label>
        <label className="text-sm space-y-1 block">{t('agents.position')}<input className={inputClass} required maxLength={1000}
          value={draft.position} onChange={e => set('position', e.target.value)} /></label>
        <div className="text-sm space-y-1">
          <span className="block">{t('agents.supervisorRole')}</span>
          <Dropdown width="full" aria-label={t('agents.supervisorRole')} value={draft.supervisor_role}
            onChange={v => set('supervisor_role', v)}
            options={options.supervisor_roles.map(role => ({ value: role, label: role }))} />
        </div>
      </div>
      <label className="text-sm space-y-1 block">{t('agents.responsibilities')}<textarea className={inputClass} rows={2}
        maxLength={4000} value={draft.responsibilities ?? ''} onChange={e => set('responsibilities', e.target.value)} /></label>
      <label className="text-sm space-y-1 block">{t('agents.instructions')}<textarea className={inputClass} rows={6} required
        maxLength={30000} value={draft.instructions} onChange={e => set('instructions', e.target.value)} /></label>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="text-sm space-y-1">
          <span className="block">{t('agents.model')}</span>
          <Dropdown width="full" aria-label={t('agents.model')} value={draft.model_ref ?? options.default_model_ref}
            onChange={v => set('model_ref', v)}
            options={options.model_catalog.map(id => ({ value: id, label: id, sublabel: options.model_labels?.[id] }))} />
        </div>
        <div className="text-sm space-y-1">
          <span className="block">{t('agents.parent')}</span>
          <Dropdown width="full" aria-label={t('agents.parent')} value={draft.reports_to ?? ''}
            onChange={v => set('reports_to', v || null)}
            options={[{ value: '', label: t('agents.noParent') },
              ...options.parent_options.map(agent => ({ value: agent.agent_id, label: agent.name }))]} />
        </div>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {choices('tools', t('agents.tools'), options.tool_options.map(tool => ({ id: tool.tool_id, name: tool.tool_id,
          description: `${tool.risk_tier}${tool.connector === 'mcp' ? ' · MCP' : ''} — ${tool.description}` })))}
        {choices('corpora', t('agents.corpora'), options.corpus_options.map(corpus => ({ id: corpus.corpus_id,
          name: corpus.corpus_id, description: corpus.description })))}
        {choices('delegates', t('agents.delegates'), options.delegate_options.map(agent => ({ id: agent.agent_id,
          name: agent.name, description: agent.description })))}
        {choices('effects', t('agents.effects'), options.effect_options.map(effect => ({ id: effect.effect_type,
          name: effect.effect_type, description: effect.description })))}
        {choices('skills', t('agents.skills'), options.skill_options.map(skill => ({ id: skill.skill_id,
          name: skill.name, description: skill.description })))}
      </div>
    </fieldset>
    <div className="flex gap-2 flex-wrap border-t border-[var(--border)] pt-4">
      <button className="btn primary" type="submit" disabled={busy || !draft.supervisor_role}>
        {busy ? t('agents.creating') : t('agents.submitCreate')}</button>
      <button className="btn ghost" type="button" disabled={busy} onClick={onCancel}>{t('agents.cancel')}</button>
    </div>
  </form>;
}
