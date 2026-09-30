import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Plus, Search } from 'lucide';
import { ApiError, getAgentConfiguration, getAgentCreationOptions, listAgents, saveAgentConfiguration, setAgentStatus,
  type AgentConfigurationView, type AgentCreationOptions, type AgentSummary,
  type CreateConfigurationRevisionCommand } from '../../api/client';
import { AgentCreateForm } from './AgentCreateForm';
import { ChipField, inputClass, sectionClass, sectionHeadingClass, StickyActionBar, toolChipOption } from './AgentFormParts';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Dropdown } from '../common/Dropdown';
import { MorphIcon } from '../common/MorphIcon';
import { Modal } from '../common/Modal';

const asError = (cause: unknown) => cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
function command(view: AgentConfigurationView): CreateConfigurationRevisionCommand {
  return { expected_version: view.version, name: view.name, description: view.description,
    role: view.role, instructions: view.instructions, model_ref: view.model_ref,
    delegate_agent_ids: [...view.delegate_agent_ids],
    skill_ids: [...view.skill_ids], tool_ids: [...view.tool_ids] };
}

/** Lỗi đọc cấu hình: 403 thường (thiếu agent.read) và `demo_configuration_only` nói rõ lý do. */
function ConfigurationError({ error, onRetry }: { error: ApiError; onRetry: () => void }) {
  const { t } = useTranslation();
  if (error.kind === 'forbidden' && error.code !== 'demo_configuration_only') {
    return <p role="alert" className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-3 text-sm">{t('agents.forbidden')}</p>;
  }
  return <ApiErrorBanner error={error} onRetry={onRetry} />;
}

export function AgentsView({ devUser, onTryAgent, initialAgentId = null, onSaved }: {
  devUser: string;
  onTryAgent: (id: string) => void;
  /** Agent được chọn sẵn (mở từ Inspector). */
  initialAgentId?: string | null;
  /** Sau khi lưu: cho phần còn lại của workspace đọc lại tên/danh sách agent. */
  onSaved?: () => void;
}) {
  const { t } = useTranslation();
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(initialAgentId);
  useEffect(() => { if (initialAgentId) setSelected(initialAgentId); }, [initialAgentId]);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const [search, setSearch] = useState('');
  const [dirty, setDirty] = useState(false);
  const [pendingAgentId, setPendingAgentId] = useState<string | null>(null);
  // Spec 014: nút "Tạo agent" chỉ hiện khi API trả options (người dùng có agent.create).
  const [creationOptions, setCreationOptions] = useState<AgentCreationOptions | null>(null);
  const [creating, setCreating] = useState(false);
  const [listNotice, setListNotice] = useState('');
  useEffect(() => {
    const controller = new AbortController(); let active = true;
    setCreationOptions(null);
    void getAgentCreationOptions({ devUser, signal: controller.signal })
      .then(options => { if (active) setCreationOptions(options); })
      .catch(() => { if (active) setCreationOptions(null); });
    return () => { active = false; controller.abort(); };
  }, [devUser, attempt]);
  useEffect(() => {
    const controller = new AbortController(); let active = true;
    setLoading(true); setError(null);
    void (async () => {
      const items: AgentSummary[] = []; let cursor: string | undefined;
      do { const page = await listAgents({ devUser, signal: controller.signal }, cursor);
        items.push(...page.items); cursor = page.next_cursor ?? undefined;
      } while (cursor);
      if (active) { setAgents(items); setSelected(value => items.some(a => a.agent_id === value) ? value : items[0]?.agent_id ?? null); }
    })().catch(cause => { if (active) { setError(asError(cause)); setAgents([]); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; controller.abort(); };
  }, [devUser, attempt]);
  const goToAgent = (agentId: string) => {
    if (agentId === selected) return;
    if (!dirty) { setSelected(agentId); return; }
    setPendingAgentId(agentId);
  };
  const confirmSwitchAgent = () => {
    if (pendingAgentId) setSelected(pendingAgentId);
    setPendingAgentId(null);
  };
  const showList = !error && !creating && agents.length > 0;
  const createButton = creationOptions && !creating && <button type="button" className={`btn primary ${showList ? 'small' : ''}`}
    onClick={() => { setCreating(true); setListNotice(''); }}><MorphIcon icon={Plus} size={14} />{t('agents.create')}</button>;
  const query = search.trim().toLowerCase();
  const visibleAgents = agents.filter(a => `${a.name} ${a.role}`.toLowerCase().includes(query));
  return <section className="space-y-5" aria-label={t('agents.title')}>
    {/* Có danh sách thì nút Tạo nằm ở đầu cột trái; không có (rỗng/lỗi) thì hiện riêng một hàng. */}
    {!showList && createButton && <div className="flex justify-end">{createButton}</div>}
    {listNotice && <p role="status" className="text-sm">{listNotice}</p>}
    {creating && creationOptions && <AgentCreateForm devUser={devUser} options={creationOptions}
      onCancel={() => setCreating(false)}
      onCreated={receipt => {
        setCreating(false); setSelected(receipt.agent_id); setAttempt(v => v + 1); onSaved?.();
        setListNotice(t('agents.created', { id: receipt.agent_id, version: receipt.template_version }));
      }} />}
    {loading && <ApiLoading label={t('agents.loading')} />}
    {error && <ApiErrorBanner error={error} onRetry={() => setAttempt(v => v + 1)} />}
    {!loading && !error && !agents.length && <p>{t('agents.empty')}</p>}
    {showList && <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]">
      <aside className="min-w-0 space-y-3">
        <div className="flex min-h-7 items-center justify-between gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            {t('agents.listHeading')} <span className="font-normal">({agents.length})</span>
          </h2>
          {createButton}
        </div>
        <div className="relative">
          <MorphIcon icon={Search} size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]" />
          <input id="agent-search" type="search" className={`${inputClass} pl-8`} aria-label={t('agents.search')}
            placeholder={t('agents.searchPlaceholder')} value={search} onChange={e => setSearch(e.target.value)} />
        </div>
        {visibleAgents.length ? <nav aria-label={t('agents.listHeading')} className="space-y-1">
          {visibleAgents.map(a =>
            <button key={a.agent_id} type="button" aria-current={selected === a.agent_id ? 'page' : undefined}
              className={`w-full min-w-0 rounded-lg px-3 py-2 text-left text-sm transition-colors ${selected === a.agent_id ? 'bg-[var(--blue-soft)] text-[var(--blue)]' : 'hover:bg-[var(--muted)]'}`}
              onClick={() => goToAgent(a.agent_id)}>
              <span className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate font-semibold">{a.name}</span>
                {a.disabled && <span className="badge amber">{t('agents.disabledBadge')}</span>}
              </span>
            </button>)}
        </nav> : <p className="px-1 text-xs text-[var(--muted-foreground)]">{t('agents.noMatch')}</p>}
      </aside>
      {selected && <AgentEditor key={`${devUser}:${selected}`} agentId={selected} devUser={devUser}
        agents={agents} onDirtyChange={setDirty} onSaved={() => { setAttempt(v => v + 1); onSaved?.(); }} onTryAgent={onTryAgent} />}
    </div>}
    <Modal isOpen={pendingAgentId !== null} onClose={() => setPendingAgentId(null)} size="sm"
      title={t('agents.discardTitle')}
      footer={<>
        <button type="button" className="btn ghost" onClick={() => setPendingAgentId(null)}>{t('agents.cancel')}</button>
        <button type="button" className="btn primary" onClick={confirmSwitchAgent}>{t('agents.discardConfirm')}</button>
      </>}>
      {t('agents.discardBody')}
    </Modal>
  </section>;
}

function AgentEditor({ agentId, devUser, agents, onSaved, onTryAgent, onDirtyChange }: {
  agentId: string; devUser: string; agents: AgentSummary[]; onDirtyChange: (dirty: boolean) => void; onSaved: () => void; onTryAgent: (id: string) => void;
}) {
  const { t } = useTranslation();
  const [view, setView] = useState<AgentConfigurationView | null>(null);
  const [draft, setDraft] = useState<CreateConfigurationRevisionCommand | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState('');
  const [attempt, setAttempt] = useState(0);
  const live = useRef(true); const submitting = useRef(false);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  useEffect(() => {
    const controller = new AbortController(); let active = true;
    setLoading(true); setError(null);
    void getAgentConfiguration(agentId, { devUser, signal: controller.signal }).then(next => {
      if (active) { setView(next); setDraft(command(next)); }
    }).catch(cause => { if (active) setError(asError(cause)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; controller.abort(); };
  }, [agentId, devUser, attempt]);
  const dirty = Boolean(draft && view && JSON.stringify(draft) !== JSON.stringify(command(view)));
  useEffect(() => { onDirtyChange(dirty); return () => onDirtyChange(false); }, [dirty, onDirtyChange]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  const set = <K extends keyof CreateConfigurationRevisionCommand>(key: K, value: CreateConfigurationRevisionCommand[K]) => {
    setDraft(old => old ? { ...old, [key]: value } : old); setNotice('');
  };
  async function toggleStatus() {
    if (!view || view.template_version == null || submitting.current) return;
    submitting.current = true; setBusy(true); setError(null); setNotice('');
    try {
      const result = await setAgentStatus(agentId, { expected_template_version: view.template_version,
        disabled: !view.disabled }, { devUser });
      if (!live.current) return;
      setNotice(t('agents.statusChanged', { action: result.disabled ? t('agents.actionDisabled') : t('agents.actionEnabled'),
        version: result.template_version }));
      setAttempt(v => v + 1); onSaved();
    } catch (cause) { if (live.current) setError(asError(cause)); }
    finally { submitting.current = false; if (live.current) setBusy(false); }
  }
  async function save(e: React.FormEvent) {
    e.preventDefault(); if (!draft || !view || submitting.current) return;
    submitting.current = true; setBusy(true); setError(null); setNotice('');
    try {
      const result = await saveAgentConfiguration(agentId, draft, { devUser });
      if (!live.current) return;
      const next = { ...view, ...result, applied_revision: result.revision, pending_revision: null };
      setView(next); setDraft(command(next)); setNotice(t('agents.applied', { revision: result.revision })); onSaved();
      // Template có version mới: đọc lại để tắt/bật dùng đúng version hiện hành.
      setAttempt(v => v + 1);
    } catch (cause) { if (live.current) setError(asError(cause)); }
    finally { submitting.current = false; if (live.current) setBusy(false); }
  }
  // Tool/skill chọn bằng dropdown nhiều lựa chọn; mục đã chọn hiện thành chip bên dưới để luôn thấy và bỏ nhanh.
  // Id đã gán nhưng không còn trong catalog vẫn hiện chip (theo id) để người sửa thấy và bỏ được.
  // Tool chọn trong tool đã bind của Template (tool_options: mô tả, connector, risk tier; Spec 012 §7).
  const toolOptions = view ? view.tool_catalog.map(id => {
    const option = view.tool_options?.find(item => item.tool_id === id);
    return option ? toolChipOption(option, t('members.template.riskTier')) : { id, name: id };
  }) : [];
  // Skill chọn trong catalog của Template (skill_options: id, tên, khi nào dùng); thiếu options thì dùng id.
  const skillOptions = view ? (view.skill_options?.length
    ? view.skill_options.map(skill => ({ id: skill.skill_id, name: skill.name, description: skill.description }))
    : view.skill_catalog.map(id => ({ id, name: id }))) : [];
  return <div className="min-w-0 space-y-3">
    {loading && <ApiLoading label={t('agents.loadingConfig')} />}
    {error && <ConfigurationError error={error} onRetry={() => setAttempt(v => v + 1)} />}
    {notice && <p role="status" className="text-sm">{notice}</p>}
    {!loading && draft && view && <form onSubmit={save} className="space-y-4" aria-label={t('agents.editForm')}>
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="truncate text-xl font-semibold leading-tight">{view.name}</h2>
          {view.disabled && <span className="badge amber">{t('agents.disabledBadge')}</span>}
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn" type="button" disabled={busy || dirty || view.disabled} onClick={() => onTryAgent(agentId)}>{t('agents.tryChat')}</button>
          <button className="btn" type="button" disabled={busy || dirty || view.template_version == null}
            onClick={() => void toggleStatus()}>{view.disabled ? t('agents.enable') : t('agents.disable')}</button>
        </div>
      </div>
      {view.disabled && <p className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-3 text-sm">{t('agents.disabledNotice')}</p>}
      <fieldset disabled={busy} className="space-y-8">
        <section className={sectionClass} aria-label={t('agents.sectionProfile')}>
          <h3 className={sectionHeadingClass}>{t('agents.sectionProfile')}</h3>
          <div className="grid gap-4 md:grid-cols-2">
            <label className="text-sm space-y-1 block">{t('agents.displayName')}<input className={inputClass} required maxLength={200} placeholder={t('agents.namePlaceholder')} value={draft.name} onChange={e => set('name', e.target.value)} /></label>
            <label className="text-sm space-y-1 block">{t('agents.position')}<input className={inputClass} required maxLength={1000} placeholder={t('agents.positionPlaceholder')} value={draft.role} onChange={e => set('role', e.target.value)} /></label>
          </div>
          <label className="text-sm space-y-1 block">{t('agents.description')}<textarea className={inputClass} rows={2} maxLength={4000} placeholder={t('agents.descriptionPlaceholder')} value={draft.description} onChange={e => set('description', e.target.value)} /></label>
        </section>
        <section className={sectionClass} aria-label={t('agents.sectionBehavior')}>
          <h3 className={sectionHeadingClass}>{t('agents.sectionBehavior')}</h3>
          <div className="grid gap-4 md:grid-cols-2">
            <div className="text-sm space-y-1">
              <span className="block">{t('agents.model')}</span>
              <Dropdown width="full" aria-label={t('agents.model')} value={draft.model_ref} onChange={v => set('model_ref', v)}
                options={view.model_catalog.map(id => ({ value: id, label: id, sublabel: view.model_labels?.[id] }))} />
            </div>
          </div>
          <label className="text-sm space-y-1 block">{t('agents.instructions')}<textarea className={inputClass} rows={10} required maxLength={30000} placeholder={t('agents.instructionsPlaceholder')} value={draft.instructions} onChange={e => set('instructions', e.target.value)} /></label>
        </section>
        <section className={sectionClass} aria-label={t('agents.sectionCapabilities')}>
          <h3 className={sectionHeadingClass}>{t('agents.sectionCapabilities')}</h3>
          <ChipField label={t('agents.delegates')} placeholder={t('agents.noDelegates')} empty={t('agents.noOtherAgents')}
            values={draft.delegate_agent_ids} onChange={v => set('delegate_agent_ids', v)}
            options={agents.filter(a => a.agent_id !== agentId).map(a => ({ id: a.agent_id, name: a.name, description: a.role }))} />
          <div className="grid gap-4 md:grid-cols-2">
            <ChipField label={t('agents.tools')} placeholder={t('agents.pickTools')} empty={t('agents.noTools')}
              values={draft.tool_ids} onChange={v => set('tool_ids', v)} options={toolOptions} />
            <ChipField label={t('agents.skills')} placeholder={t('agents.pickSkills')} empty={t('agents.noSkills')}
              values={draft.skill_ids} onChange={v => set('skill_ids', v)} options={skillOptions} />
          </div>
        </section>
      </fieldset>
      <StickyActionBar highlight={dirty}>
        <span className="mr-auto flex items-center gap-2 text-xs text-[var(--muted-foreground)]">
          <span aria-hidden="true" className={`h-2 w-2 rounded-full ${dirty ? 'bg-[var(--amber)]' : 'bg-[var(--green)]'}`} />
          {dirty ? t('agents.unsaved') : t('agents.upToDate')}
        </span>
        <button className="btn ghost" type="button" disabled={busy || !dirty} onClick={() => { setDraft(command(view)); setError(null); }}>{t('agents.discard')}</button>
        <button className="btn primary" type="submit" disabled={busy || !dirty || !draft.instructions.trim() || !draft.name.trim()}>{busy ? t('agents.saving') : t('agents.save')}</button>
      </StickyActionBar>
    </form>}
  </div>;
}
