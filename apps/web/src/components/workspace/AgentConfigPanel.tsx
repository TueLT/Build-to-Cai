import { sameJson } from '../../api/sameData';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useApiResource } from '../../api/useApiResource';
import {
  asApiError, ApiError, getAgentConfiguration, saveAgentConfiguration, setAgentStatus,
  type AgentConfigurationView, type CreateConfigurationRevisionCommand } from '../../api/client';
import { agentCommand } from './agentCommand';
import { ReasoningEffortField, RunLimitsSection } from './AgentTuningFields';
import { ChipField, fieldClass, ModelSelect, sectionClass, sectionHeadingClass, SharedInstructions, StickyActionBar, toolChipOption, AutoGrowTextarea, InstructionsField } from './AgentFormParts';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { InlineAlert } from '../common/InlineAlert';
import { toastApiError, toastSuccess } from '../common/Toaster';
import { LoadingRegion } from '../common/Loading';


/** Lỗi đọc cấu hình: 403 (thiếu agent.read) báo thiếu quyền trong trang, lỗi khác hiện banner có thử lại. */
function ConfigurationError({ error, onRetry, saving = false }: { error: ApiError; onRetry: () => void; saving?: boolean }) {
  const { t } = useTranslation();
  if (error.kind === 'forbidden') {
    return <InlineAlert severity="warning" live="alert">{t(saving ? 'agents.saveForbidden' : 'agents.forbidden')}</InlineAlert>;
  }
  return <ApiErrorBanner error={error} onRetry={onRetry} />;
}

/** Agent khác của org cho ô "Giao việc cho" (danh bạ dùng chung). */
export interface DelegateCandidate { agent_id: string; name: string; description?: string }

/**
 * Trình sửa cấu hình một agent (tab Cấu hình trong hồ sơ agent ở trang Thành viên): tên, vị trí, model, instructions,
 * giới hạn run, agent được giao việc, tool, skill, phạm vi connector và tắt/bật. Lưu trực tiếp (không qua draft/approval),
 * vẫn có validation, version và audit ở API; thiếu `agent.configure` thì chỉ xem.
 */
export function AgentConfigPanel({ agentId, devUser, agents, onSaved, onDirtyChange }: {
  agentId: string; devUser: string; agents: DelegateCandidate[];
  /** Có thay đổi chưa lưu hay không: trang chứa hỏi lại trước khi đổi sang member khác. */
  onDirtyChange: (dirty: boolean) => void;
  /** Sau khi lưu hoặc tắt/bật: cho danh bạ đọc lại tên, vị trí và trạng thái agent. */
  onSaved: () => void;
}) {
  const { t } = useTranslation();
  // Cùng key với hồ sơ agent ở Inspector: quay lại trang hay đổi qua lại agent thì form hiện ngay từ bản đệm.
  const config = useApiResource(
    (signal) => getAgentConfiguration(agentId, { devUser, signal }), [agentId, devUser], undefined, `agent-config:${devUser}:${agentId}`
  );
  const [view, setView] = useState<AgentConfigurationView | null>(config.data);
  const [draft, setDraft] = useState<CreateConfigurationRevisionCommand | null>(() => config.data ? agentCommand(config.data) : null);
  const [actionError, setError] = useState<ApiError | null>(null);
  const error = actionError ?? config.error;
  const [busy, setBusy] = useState(false);
  // Đọc lại sau khi lưu/tắt-bật: form vẫn hiện nhưng khóa tới khi có bản mới (đúng version để thao tác tiếp).
  const [syncing, setSyncing] = useState(false);
  const locked = busy || syncing;
  const appliedRef = useRef(config.data ? JSON.stringify(config.data) : null);
  const live = useRef(true); const submitting = useRef(false);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  useEffect(() => {
    if (config.error) setSyncing(false);
    if (!config.data) return;
    setSyncing(false);
    // Bản đọc ngầm giống bản đang có thì giữ form, không xóa thứ người dùng vừa gõ.
    const serialized = JSON.stringify(config.data);
    if (serialized === appliedRef.current) return;
    appliedRef.current = serialized;
    setView(config.data); setDraft(agentCommand(config.data));
  }, [config.data, config.error]);
  const refetch = () => { setSyncing(true); config.reload(); };
  // So một lần mỗi khi draft/view đổi (trước đây stringify cả hai mỗi lần render).
  const dirty = useMemo(() => Boolean(draft && view && !sameJson(draft, agentCommand(view))), [draft, view]);
  useEffect(() => { onDirtyChange(dirty); return () => onDirtyChange(false); }, [dirty, onDirtyChange]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  const set = <K extends keyof CreateConfigurationRevisionCommand>(key: K, value: CreateConfigurationRevisionCommand[K]) => {
    setDraft(old => old ? { ...old, [key]: value } : old);
  };
  // Spec 065 §8: người không có `agent.configure` thấy trình sửa ở chế độ chỉ đọc (báo vấn đề bằng ticket).
  const readOnly = Boolean(view && view.can_configure === false);
  // Thiếu quyền là trạng thái (giữ cảnh báo trong trang); lỗi thao tác khác là kết quả → toast đỏ.
  const reportFailure = (cause: unknown) => {
    const failure = asApiError(cause);
    if (failure.kind === 'forbidden') setError(failure);
    else toastApiError(failure);
  };
  async function toggleStatus() {
    if (!view || view.template_version == null || submitting.current) return;
    submitting.current = true; setBusy(true); setError(null);
    try {
      const result = await setAgentStatus(agentId, { expected_template_version: view.template_version,
        disabled: !view.disabled }, { devUser });
      if (!live.current) return;
      toastSuccess(t('agents.statusChanged', { action: result.disabled ? t('agents.actionDisabled') : t('agents.actionEnabled'),
        version: result.template_version }));
      refetch(); onSaved();
    } catch (cause) { if (live.current) reportFailure(cause); }
    finally { submitting.current = false; if (live.current) setBusy(false); }
  }
  async function save(e: React.FormEvent) {
    e.preventDefault(); if (!draft || !view || submitting.current) return;
    submitting.current = true; setBusy(true); setError(null);
    try {
      const result = await saveAgentConfiguration(agentId, draft, { devUser });
      if (!live.current) return;
      const next = { ...view, ...result, applied_revision: result.revision, pending_revision: null };
      setView(next); setDraft(agentCommand(next)); toastSuccess(t('agents.applied', { revision: result.revision })); onSaved();
      // Template có version mới: đọc lại để tắt/bật dùng đúng version hiện hành.
      refetch();
    } catch (cause) { if (live.current) reportFailure(cause); }
    finally { submitting.current = false; if (live.current) setBusy(false); }
  }
  // Tool/skill chọn bằng dropdown nhiều lựa chọn; mục đã chọn hiện thành chip bên dưới để luôn thấy và bỏ nhanh.
  // Id đã gán nhưng không còn trong catalog vẫn hiện chip (theo id) để người sửa thấy và bỏ được.
  // Tool chọn trong tool đã bind của Template (tool_options: mô tả, connector; Spec 012 §7).
  const toolOptions = view ? view.tool_catalog.map(id => {
    const option = view.tool_options?.find(item => item.tool_id === id);
    return option ? toolChipOption(option) : { id, name: id };
  }) : [];
  // Skill chọn trong catalog của Template (skill_options: id, tên, khi nào dùng); thiếu options thì dùng id.
  const skillOptions = view ? (view.skill_options?.length
    ? view.skill_options.map(skill => ({ id: skill.skill_id, name: skill.name, description: skill.description }))
    : view.skill_catalog.map(id => ({ id, name: id }))) : [];
  const submitDisabled = !draft || locked || !dirty || !draft.instructions.trim() || !draft.name.trim();
  const barStatus = dirty ? t('agents.unsaved') : t('agents.upToDate');
  return <div className="min-w-0 space-y-3">
    {config.loading && !view && <LoadingRegion loading label={t('agents.loadingConfig')} />}
    {error && <ConfigurationError error={error} saving={actionError !== null} onRetry={() => { setError(null); config.reload(); }} />}
    {draft && view && <form id={`agent-config-form-${agentId}`} onSubmit={save} className="space-y-4" aria-label={t('agents.editForm')}>
      {!readOnly && <div className="flex items-center justify-end gap-2 flex-wrap">
        <button className="btn" type="button" disabled={locked || dirty || view.template_version == null}
          onClick={() => void toggleStatus()}>
          {view.disabled ? t('agents.enable') : t('agents.disable')}</button>
      </div>}
      {view.disabled && <p className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-3 text-xs">{t('agents.disabledNotice')}</p>}
      <fieldset disabled={locked || readOnly} className="space-y-8">
        <section className={sectionClass} aria-label={t('agents.sectionProfile')}>
          <h3 className={sectionHeadingClass}>{t('agents.sectionProfile')}</h3>
          <div className="grid gap-4 md:grid-cols-2">
            <label className={fieldClass}>{t('agents.displayName')}<input className="control w-full" required maxLength={200} placeholder={t('agents.namePlaceholder')} value={draft.name} onChange={e => set('name', e.target.value)} /></label>
            <label className={fieldClass}>{t('agents.position')}<input className="control w-full" required maxLength={1000} placeholder={t('agents.positionPlaceholder')} value={draft.role} onChange={e => set('role', e.target.value)} /></label>
          </div>
          <label className={fieldClass}>{t('agents.description')}<AutoGrowTextarea className="control w-full" rows={2} maxLength={4000} placeholder={t('agents.descriptionPlaceholder')} value={draft.description} onChange={e => set('description', e.target.value)} /></label>
        </section>
        <section className={sectionClass} aria-label={t('agents.sectionBehavior')}>
          <h3 className={sectionHeadingClass}>{t('agents.sectionBehavior')}</h3>
          <div className="grid gap-4 md:grid-cols-2">
            <div className={fieldClass}>
              <span className="block">{t('agents.model')}</span>
              <ModelSelect catalog={view.model_catalog} labels={view.model_labels} unavailable={view.model_unavailable} value={draft.model_ref}
                onChange={v => set('model_ref', v)} />
            </div>
            <ReasoningEffortField effort={draft.reasoning_effort ?? null} modelDefault={view.model_reasoning_efforts?.[draft.model_ref]}
              onChange={v => set('reasoning_effort', v)} />
          </div>
          <SharedInstructions text={view.shared_instructions} />
          <InstructionsField label={t('agents.instructions')} className="control w-full" rows={10} required maxLength={30000} placeholder={t('agents.instructionsPlaceholder')} value={draft.instructions} onChange={e => set('instructions', e.target.value)} />
        </section>
        {view.budget_ceilings && <RunLimitsSection budget={draft.budget} ceilings={view.budget_ceilings}
          onChange={v => set('budget', v)} />}
        <section className={sectionClass} aria-label={t('agents.sectionCapabilities')}>
          <h3 className={sectionHeadingClass}>{t('agents.sectionCapabilities')}</h3>
          <ChipField label={t('agents.delegates')} placeholder={t('agents.noDelegates')} empty={t('agents.noOtherAgents')}
            values={draft.delegate_agent_ids} onChange={v => set('delegate_agent_ids', v)}
            options={agents.filter(a => a.agent_id !== agentId).map(a => ({ id: a.agent_id, name: a.name, description: a.description }))} />
          <div className="grid gap-4 md:grid-cols-2">
            <ChipField label={t('agents.tools')} placeholder={t('agents.pickTools')} empty={t('agents.noTools')}
              values={draft.tool_ids} onChange={v => set('tool_ids', v)} options={toolOptions} />
            <ChipField label={t('agents.skills')} placeholder={t('agents.pickSkills')} empty={t('agents.noSkills')}
              values={draft.skill_ids} onChange={v => set('skill_ids', v)} options={skillOptions} />
          </div>
        </section>
        {(view.scope_options ?? []).length > 0 && <section className={sectionClass} aria-label={t('agents.scopes')}>
          <h3 className={sectionHeadingClass}>{t('agents.scopes')}</h3>
          {(view.scope_options ?? []).map(option => {
            // Spec 047: không có mục riêng thì agent dùng phạm vi mặc định của Template; sửa chip là tạo mục riêng từ
            // mặc định, "Dùng mặc định" bỏ mục riêng (body lưu không có connector này).
            const own = draft.connector_scopes?.[option.connector_id];
            const usingDefault = !own && !!option.default;
            const scope = own ?? option.default ?? { read: [], write: [] };
            const kind = option.kind ?? '—';
            const update = (key: 'read' | 'write', values: string[]) => set('connector_scopes', {
              ...(draft.connector_scopes ?? {}), [option.connector_id]: { read: [...(scope.read ?? [])],
                write: [...(scope.write ?? [])], [key]: values } });
            const useDefault = () => {
              const { [option.connector_id]: _dropped, ...rest } = draft.connector_scopes ?? {};
              set('connector_scopes', rest);
            };
            const refs = (items: string[]) => items.map(ref => ({ id: ref, name: ref }));
            return <div key={option.connector_id} className="space-y-2">
              <div className="text-sm font-medium">{t('agents.scopeConnector', { connector: option.connector_id })}</div>
              {/* Spec 163 §2: Template cho agent không giới hạn thư mục; chọn thư mục ở đây là đổi sang phạm vi có giới hạn. */}
              {own?.unrestricted && <div className="text-xs text-[var(--muted-foreground)]">
                {t('agents.scopeUnrestricted')}{!readOnly && ` ${t('agents.scopeUnrestrictedEdit')}`}
              </div>}
              {option.default && <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
                <span>{t(usingDefault ? 'agents.scopeUsesDefault' : 'agents.scopeOwn')}
                  {usingDefault && !readOnly && ` ${t('agents.scopeUsesDefaultEdit')}`}</span>
                {!usingDefault && !readOnly && <button className="btn" type="button" onClick={useDefault}
                  aria-label={t('agents.scopeUseDefaultLabel', { connector: option.connector_id })}>
                  {t('agents.scopeUseDefault')}
                </button>}
              </div>}
              <div className="grid gap-4 md:grid-cols-2">
                <ChipField label={t('agents.scopeRead', { kind })} placeholder={t('agents.pickScope')}
                  empty={t('agents.noScopeOptions')} values={scope.read ?? []} onChange={v => update('read', v)}
                  options={refs(option.read_refs ?? [])} />
                <ChipField label={t('agents.scopeWrite', { kind })} placeholder={t('agents.pickScope')}
                  empty={t('agents.noScopeOptions')} values={scope.write ?? []} onChange={v => update('write', v)}
                  options={refs(option.write_refs ?? [])} />
              </div>
            </div>;
          })}
        </section>}
      </fieldset>
    </form>}
    {draft && view && !readOnly && <StickyActionBar highlight={dirty}>
      <span className="mr-auto flex items-center gap-2 text-xs text-[var(--muted-foreground)]">
        <span aria-hidden="true" className={`h-2 w-2 rounded-full ${dirty ? 'bg-[var(--amber)]' : 'bg-[var(--green)]'}`} />
        {barStatus}
      </span>
      <button className="btn ghost" type="button" disabled={locked || !dirty} onClick={() => { setDraft(agentCommand(view)); setError(null); }}>{t('agents.discard')}</button>
      <button className="btn primary" form={`agent-config-form-${agentId}`} type="submit" disabled={submitDisabled}>
        {busy ? t('agents.saving') : t('agents.save')}
      </button>
    </StickyActionBar>}
  </div>;
}
