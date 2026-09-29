import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, createAgent, type AgentCreationOptions, type AgentLifecycleReceipt,
  type CreateAgentCommand } from '../../api/client';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { Dropdown } from '../common/Dropdown';
import { ChipField, inputClass, sectionClass, sectionHeadingClass, StickyActionBar, toolChipOption } from './AgentFormParts';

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
  const chips = (field: ListField, label: string, placeholder: string, options: { id: string; name: string; description?: string }[]) =>
    <ChipField label={label} placeholder={placeholder} empty={t('agents.none')}
      values={list(field)} onChange={v => set(field, v)} options={options} />;

  async function submit(e: React.FormEvent) {
    e.preventDefault(); if (busy) return;
    setBusy(true); setError(null);
    try {
      onCreated(await createAgent({ ...draft, reports_to: draft.reports_to || null }, { devUser }));
    } catch (cause) { setError(asError(cause)); }
    finally { setBusy(false); }
  }

  return <form onSubmit={submit} className="space-y-4" aria-label={t('agents.createTitle')}>
    <h2 className="text-xl font-semibold leading-tight">{t('agents.createTitle')}</h2>
    {error && <ApiErrorBanner error={error} />}
    <fieldset disabled={busy} className="space-y-8">
      <section className={sectionClass} aria-label={t('agents.sectionProfile')}>
        <h3 className={sectionHeadingClass}>{t('agents.sectionProfile')}</h3>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="text-sm space-y-1 block">{t('agents.memberId')}<input className={inputClass} required
            pattern="[a-z0-9][a-z0-9\-]{0,62}" placeholder={t('agents.memberIdPlaceholder')} title={t('agents.memberIdHint')}
            value={draft.member_id} onChange={e => set('member_id', e.target.value)} /></label>
          <label className="text-sm space-y-1 block">{t('agents.displayName')}<input className={inputClass} required maxLength={200}
            placeholder={t('agents.namePlaceholder')} value={draft.display_name} onChange={e => set('display_name', e.target.value)} /></label>
          <label className="text-sm space-y-1 block">{t('agents.position')}<input className={inputClass} required maxLength={1000}
            placeholder={t('agents.positionPlaceholder')} value={draft.position} onChange={e => set('position', e.target.value)} /></label>
          <div className="text-sm space-y-1">
            <span className="block">{t('agents.supervisorRole')}</span>
            <Dropdown width="full" aria-label={t('agents.supervisorRole')} value={draft.supervisor_role}
              onChange={v => set('supervisor_role', v)}
              options={options.supervisor_roles.map(role => ({ value: role, label: role }))} />
          </div>
        </div>
        <label className="text-sm space-y-1 block">{t('agents.responsibilities')}<textarea className={inputClass} rows={2}
          maxLength={4000} placeholder={t('agents.responsibilitiesPlaceholder')} value={draft.responsibilities ?? ''} onChange={e => set('responsibilities', e.target.value)} /></label>
      </section>
      <section className={sectionClass} aria-label={t('agents.sectionBehavior')}>
        <h3 className={sectionHeadingClass}>{t('agents.sectionBehavior')}</h3>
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
        <label className="text-sm space-y-1 block">{t('agents.instructions')}<textarea className={inputClass} rows={8} required
          maxLength={30000} placeholder={t('agents.instructionsPlaceholder')} value={draft.instructions} onChange={e => set('instructions', e.target.value)} /></label>
      </section>
      <section className={sectionClass} aria-label={t('agents.sectionCapabilities')}>
        <h3 className={sectionHeadingClass}>{t('agents.sectionCapabilities')}</h3>
        {chips('delegates', t('agents.delegates'), t('agents.noDelegates'), options.delegate_options.map(agent => ({
          id: agent.agent_id, name: agent.name, description: agent.description })))}
        <div className="grid gap-4 md:grid-cols-2">
          <ChipField label={t('agents.tools')} placeholder={t('agents.pickTools')} empty={t('agents.none')}
            values={list('tools')} onChange={v => set('tools', v)}
            options={options.tool_options.map(tool => toolChipOption(tool, t('members.template.riskTier')))} />
          {chips('skills', t('agents.skills'), t('agents.pickSkills'), options.skill_options.map(skill => ({
            id: skill.skill_id, name: skill.name, description: skill.description })))}
          {chips('corpora', t('agents.corpora'), t('agents.pickCorpora'), options.corpus_options.map(corpus => ({
            id: corpus.corpus_id, name: corpus.corpus_id, description: corpus.description })))}
          {chips('effects', t('agents.effects'), t('agents.pickEffects'), options.effect_options.map(effect => ({
            id: effect.effect_type, name: effect.effect_type, description: effect.description })))}
        </div>
      </section>
    </fieldset>
    <StickyActionBar>
      <button className="btn ghost ml-auto" type="button" disabled={busy} onClick={onCancel}>{t('agents.cancel')}</button>
      <button className="btn primary" type="submit" disabled={busy || !draft.supervisor_role}>
        {busy ? t('agents.creating') : t('agents.submitCreate')}</button>
    </StickyActionBar>
  </form>;
}
