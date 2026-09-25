import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, getAgentConfiguration, listAgents, saveAgentConfiguration,
  type AgentConfigurationView, type AgentSummary, type CreateConfigurationRevisionCommand } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Dropdown } from '../common/Dropdown';
import { MultiSelect } from '../common/MultiSelect';
import { Modal } from '../common/Modal';

const asError = (cause: unknown) => cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
const inputClass = 'w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-sm text-[var(--foreground)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--blue)]';
function command(view: AgentConfigurationView): CreateConfigurationRevisionCommand {
  return { expected_version: view.version, name: view.name, description: view.description,
    role: view.role, instructions: view.instructions, model_ref: view.model_ref,
    delegation_role: view.delegation_role, delegate_agent_ids: [...view.delegate_agent_ids],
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
  const groups: { role: 'coordinator' | 'specialist'; heading: string }[] = [
    { role: 'coordinator', heading: 'Coordinator' },
    { role: 'specialist', heading: 'Specialist' },
  ];
  return <section className="space-y-5" aria-label={t('agents.title')}>
    <h1 className="text-xl font-bold tracking-tight text-[var(--foreground)]">{t('agents.title')}</h1>
    {loading && <ApiLoading label="Đang tải agent…" />}
    {error && <ApiErrorBanner error={error} onRetry={() => setAttempt(v => v + 1)} />}
    {!loading && !error && !agents.length && <p>Chưa có agent được cấu hình trong môi trường này.</p>}
    {!error && agents.length > 0 && <div className="grid gap-6 lg:grid-cols-[240px_minmax(0,1fr)]">
      <aside className="space-y-4">
        <div>
          <label className="block text-sm" htmlFor="agent-search">Tìm agent</label>
          <input id="agent-search" className={inputClass} value={search} onChange={e => setSearch(e.target.value)} />
        </div>
        {groups.map(({ role, heading }) => {
          const items = agents.filter(a => a.delegation_role === role && `${a.name} ${a.role}`.toLowerCase().includes(search.toLowerCase()));
          if (!items.length) return null;
          return (
            <div key={role}>
              <h2 className="px-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">{heading}</h2>
              <nav aria-label={heading} className={`mt-1 space-y-1 ${role === 'specialist' ? 'ml-2 border-l border-[var(--border)] pl-3' : ''}`}>
                {items.map(a =>
                  <button key={a.agent_id} type="button" aria-current={selected === a.agent_id ? 'page' : undefined}
                    className={`w-full text-left rounded-lg p-3 text-sm ${selected === a.agent_id ? 'bg-[var(--blue-soft)] text-[var(--blue)]' : 'hover:bg-[var(--muted)]'}`}
                    onClick={() => goToAgent(a.agent_id)}><span className="block font-semibold">{a.name}</span>
                    <span className="block text-xs mt-1">v{a.applied_revision ?? 0}</span></button>)}
              </nav>
            </div>
          );
        })}
      </aside>
      {selected && <AgentEditor key={`${devUser}:${selected}`} agentId={selected} devUser={devUser}
        agents={agents} onDirtyChange={setDirty} onSaved={() => { setAttempt(v => v + 1); onSaved?.(); }} onTryAgent={onTryAgent} />}
    </div>}
    <Modal isOpen={pendingAgentId !== null} onClose={() => setPendingAgentId(null)} size="sm"
      title="Bỏ thay đổi chưa lưu?"
      footer={<>
        <button type="button" className="btn ghost" onClick={() => setPendingAgentId(null)}>Hủy</button>
        <button type="button" className="btn primary" onClick={confirmSwitchAgent}>Bỏ thay đổi, chuyển agent</button>
      </>}>
      Bạn có thay đổi chưa. Chuyển sang agent khác sẽ bỏ các thay đổi này.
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
  async function save(e: React.FormEvent) {
    e.preventDefault(); if (!draft || !view || submitting.current) return;
    submitting.current = true; setBusy(true); setError(null); setNotice('');
    try {
      const result = await saveAgentConfiguration(agentId, draft, { devUser });
      if (!live.current) return;
      const next = { ...view, ...result, applied_revision: result.revision, pending_revision: null };
      setView(next); setDraft(command(next)); setNotice(`Đã áp dụng v${result.revision}. Run mới sẽ dùng cấu hình này.`); onSaved();
    } catch (cause) { if (live.current) setError(asError(cause)); }
    finally { submitting.current = false; if (live.current) setBusy(false); }
  }
  const toggles = (field: 'skill_ids' | 'tool_ids', options: { id: string; name: string; description?: string }[], empty = 'Catalog chưa có mục nào.') =>
    options.length ? options.map(option => <label key={option.id} className="flex items-start gap-2 text-sm py-1">
      <input type="checkbox" className="mt-1" checked={draft![field].includes(option.id)} onChange={e => set(field,
        e.target.checked ? [...draft![field], option.id] : draft![field].filter(id => id !== option.id))} />
      <span className="min-w-0 break-words"><span className="block">{option.name}{option.name !== option.id && <span className="ml-1 font-mono text-xs text-[var(--muted-foreground)]">/{option.id}</span>}</span>
        {option.description && <span className="block text-xs text-[var(--muted-foreground)]">{option.description}</span>}</span></label>) : <p className="text-sm text-[var(--muted-foreground)]">{empty}</p>;
  // Tool chọn trong tool đã bind của Template (tool_options: mô tả, connector, risk tier; Spec 012 §7).
  const toolOptions = view ? view.tool_catalog.map(id => {
    const option = view.tool_options?.find(item => item.tool_id === id);
    if (!option) return { id, name: id };
    const kind = option.connector === 'mcp' ? ' · MCP' : '';
    return { id, name: id, description: `${t('members.template.riskTier')} ${option.risk_tier}${kind} — ${option.description}` };
  }) : [];
  // Skill chọn trong catalog của Template (skill_options: id, tên, khi nào dùng); thiếu options thì dùng id.
  const skillOptions = view ? (view.skill_options?.length
    ? view.skill_options.map(skill => ({ id: skill.skill_id, name: skill.name, description: skill.description }))
    : view.skill_catalog.map(id => ({ id, name: id }))) : [];
  return <div className="min-w-0 space-y-3">
    {loading && <ApiLoading label="Đang tải cấu hình…" />}
    {error && <ConfigurationError error={error} onRetry={() => setAttempt(v => v + 1)} />}
    {notice && <p role="status" className="text-sm">{notice}</p>}
    {!loading && draft && view && <form onSubmit={save} className="space-y-5" aria-label="Sửa cấu hình agent">
      <div className="flex items-center justify-between gap-3 flex-wrap"><h2 className="text-lg font-semibold">{view.name}</h2>
        <span className="badge">Đang áp dụng v{view.version}{dirty ? ' · Có thay đổi chưa lưu' : ''}</span></div>
      <fieldset disabled={busy} className="space-y-4">
        <div className="grid gap-4 md:grid-cols-2">
          <label className="text-sm space-y-1 block">Tên agent<input className={inputClass} required maxLength={200} value={draft.name} onChange={e => set('name', e.target.value)} /></label>
          <label className="text-sm space-y-1 block">Chuyên môn<input className={inputClass} required maxLength={1000} value={draft.role} onChange={e => set('role', e.target.value)} /></label>
        </div>
        <label className="text-sm space-y-1 block">Mô tả<textarea className={inputClass} rows={2} maxLength={4000} value={draft.description} onChange={e => set('description', e.target.value)} /></label>
        <label className="text-sm space-y-1 block">Instructions<textarea className={inputClass} rows={10} required maxLength={30000} value={draft.instructions} onChange={e => set('instructions', e.target.value)} /></label>
        <div className="grid gap-4 md:grid-cols-2">
          <div className="text-sm space-y-1">
            <span className="block">Model</span>
            <Dropdown width="full" aria-label="Model" value={draft.model_ref} onChange={v => set('model_ref', v)}
              options={view.model_catalog.map(id => ({ value: id, label: id, sublabel: view.model_labels?.[id] }))} />
          </div>
          <div className="text-sm space-y-1">
            <span className="block">Vai trò điều phối</span>
            <Dropdown width="full" aria-label="Vai trò điều phối" value={draft.delegation_role}
              onChange={v => set('delegation_role', v as 'coordinator' | 'specialist')}
              options={[{ value: 'coordinator', label: 'Coordinator' }, { value: 'specialist', label: 'Specialist' }]} />
          </div>
        </div>
        <fieldset className=""><legend className="font-semibold text-sm">Giao việc cho</legend>
          <MultiSelect width="full" aria-label="Giao việc cho" placeholder="Chưa giao việc cho ai" emptyLabel="Không còn agent nào khác để giao việc."
            values={draft.delegate_agent_ids}
            onChange={v => set('delegate_agent_ids', v)}
            options={agents.filter(a => a.agent_id !== agentId).map(a => ({ value: a.agent_id, label: a.name, sublabel: a.delegation_role }))} />
        </fieldset>
        <div className="grid gap-4 md:grid-cols-2">
          <fieldset aria-label="Tools"><legend className="font-semibold text-sm">Tools</legend>
            <p className="mb-2 text-xs text-[var(--muted-foreground)]">{t('agents.toolsHint')}</p>
            {toggles('tool_ids', toolOptions, t('agents.noTools'))}</fieldset>
          <fieldset aria-label={t('agents.skills')}><legend className="font-semibold text-sm">{t('agents.skills')}</legend>
            <p className="mb-2 text-xs text-[var(--muted-foreground)]">{t('agents.skillsHint')}</p>
            {toggles('skill_ids', skillOptions, t('agents.noSkills'))}</fieldset>
        </div>
      </fieldset>
      <div className="flex gap-2 flex-wrap border-t border-[var(--border)] pt-4">
        <button className="btn primary" type="submit" disabled={busy || !dirty || !draft.instructions.trim() || !draft.name.trim()}>{busy ? 'Đang lưu…' : 'Lưu và áp dụng'}</button>
        <button className="btn ghost" type="button" disabled={busy || !dirty} onClick={() => { setDraft(command(view)); setError(null); }}>Bỏ thay đổi</button>
        <button className="btn ghost" type="button" disabled={busy || dirty} onClick={() => onTryAgent(agentId)}>Mở chat thử</button>
      </div>
      {/* <p className="text-xs text-[var(--muted-foreground)]">Run đang chạy giữ version cũ. Chat thử mở hội thoại mới; quyền thực thi vẫn được kiểm tra.</p> */}
    </form>}
  </div>;
}
