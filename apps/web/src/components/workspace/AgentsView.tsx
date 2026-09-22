import { useEffect, useRef, useState } from 'react';
import { ApiError, getAgentConfiguration, listAgents, saveAgentConfiguration,
  type AgentConfigurationView, type AgentSummary, type CreateConfigurationRevisionCommand } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';

const asError = (cause: unknown) => cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
const inputClass = 'w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-sm text-[var(--foreground)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--blue)]';
function command(view: AgentConfigurationView): CreateConfigurationRevisionCommand {
  return { expected_version: view.version, name: view.name, description: view.description,
    role: view.role, instructions: view.instructions, model_ref: view.model_ref,
    delegation_role: view.delegation_role, delegate_agent_ids: [...view.delegate_agent_ids],
    skill_ids: [...view.skill_ids], tool_ids: [...view.tool_ids] };
}

const DELEGATION_ROLE_HEADING: Record<string, string> = {
  coordinator: 'Coordinator · Điều phối',
  specialist: 'Specialist · Chuyên môn',
};

export function AgentsView({ devUser, onTryAgent }: { devUser: string; onTryAgent: (id: string) => void }) {
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const [search, setSearch] = useState('');
  const [dirty, setDirty] = useState(false);
  const [viewMode, setViewMode] = useState<'edit' | 'gallery'>('edit');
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
    if (agentId === selected || viewMode !== 'edit' || !dirty || window.confirm('Bỏ thay đổi chưa lưu để chuyển agent?')) {
      setSelected(agentId); setViewMode('edit');
    }
  };
  return <section className="space-y-5" aria-label="Cấu hình agent">
    <div className="page-head flex items-start justify-between gap-4 flex-wrap">
      <div>
        <h1 className="text-xl font-bold">Cấu hình agent</h1>
        <p className="mt-1 text-sm text-[var(--muted-foreground)]">Sửa agent có sẵn để thử các cấu hình. Lưu sẽ áp dụng cho run mới, không cần duyệt.</p>
      </div>
      {!loading && !error && agents.length > 0 && (
        <button type="button" className="btn ghost" onClick={() => setViewMode(v => v === 'gallery' ? 'edit' : 'gallery')}>
          {viewMode === 'gallery' ? 'Quay lại sửa cấu hình' : `Xem tất cả agent (${agents.length})`}
        </button>
      )}
    </div>
    {loading && <ApiLoading label="Đang tải agent…" />}
    {error && <ApiErrorBanner error={error} onRetry={() => setAttempt(v => v + 1)} />}
    {!loading && !error && !agents.length && <p>Chưa có agent được cấu hình trong môi trường này.</p>}
    {!error && agents.length > 0 && viewMode === 'gallery' && (
      <AgentsGallery agents={agents} search={search} onSearchChange={setSearch} onSelectAgent={goToAgent} />
    )}
    {!error && agents.length > 0 && viewMode === 'edit' && <div className="grid gap-6 lg:grid-cols-[220px_minmax(0,1fr)]">
      <aside className="space-y-2">
        <label className="block text-sm" htmlFor="agent-search">Tìm agent</label>
        <input id="agent-search" className={inputClass} value={search} onChange={e => setSearch(e.target.value)} />
        <nav aria-label="Danh sách agent" className="space-y-1">
          {agents.filter(a => `${a.name} ${a.role}`.toLowerCase().includes(search.toLowerCase())).map(a =>
            <button key={a.agent_id} type="button" aria-current={selected === a.agent_id ? 'page' : undefined}
              className={`w-full text-left rounded-lg p-3 text-sm ${selected === a.agent_id ? 'bg-[var(--blue-soft)] text-[var(--blue)]' : 'hover:bg-[var(--muted)]'}`}
              onClick={() => goToAgent(a.agent_id)}><span className="block font-semibold">{a.name}</span>
              <span className="block text-xs mt-1">{a.delegation_role} · v{a.applied_revision ?? 0}</span></button>)}
        </nav>
      </aside>
      {selected && <AgentEditor key={`${devUser}:${selected}`} agentId={selected} devUser={devUser}
        agents={agents} onDirtyChange={setDirty} onSaved={() => setAttempt(v => v + 1)} onTryAgent={onTryAgent} />}
    </div>}
  </section>;
}

/** Xem toàn bộ agent đã cấu hình trong môi trường này, nhóm theo vai trò điều phối — bấm vào một
    thẻ để mở sửa cấu hình. Dữ liệu thật từ GET /api/v1/agents/configurations (không phải mock). */
function AgentsGallery({ agents, search, onSearchChange, onSelectAgent }: {
  agents: AgentSummary[]; search: string; onSearchChange: (value: string) => void; onSelectAgent: (agentId: string) => void;
}) {
  const filtered = agents.filter(a => `${a.name} ${a.role}`.toLowerCase().includes(search.toLowerCase()));
  const groups = ['coordinator', 'specialist']
    .map(role => ({ role, agents: filtered.filter(a => a.delegation_role === role) }))
    .filter(group => group.agents.length > 0);
  return <div className="space-y-4">
    <div className="flex items-center gap-3 flex-wrap">
      <label className="sr-only" htmlFor="agent-gallery-search">Tìm agent</label>
      <input id="agent-gallery-search" className={`${inputClass} max-w-sm`} placeholder="Tìm theo tên hoặc role…"
        value={search} onChange={e => onSearchChange(e.target.value)} />
      <span className="text-sm font-medium text-[var(--blue)] bg-[var(--blue-soft)] rounded-full px-2.5 py-1">
        {filtered.length}/{agents.length} agent
      </span>
    </div>
    {filtered.length === 0 ? (
      <div className="p-8 rounded-xl border border-dashed border-[var(--border)] text-center text-sm text-[var(--muted-foreground)]">
        Không tìm thấy agent nào khớp với "{search}". Thử xoá bớt từ khoá tìm kiếm.
      </div>
    ) : groups.map(group => (
      <div key={group.role} className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
          {DELEGATION_ROLE_HEADING[group.role] ?? group.role}
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {group.agents.map(agent => (
            <div key={agent.agent_id} role="button" tabIndex={0}
              onClick={() => onSelectAgent(agent.agent_id)}
              onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelectAgent(agent.agent_id); } }}
              className="p-4 rounded-xl border border-[var(--border)] bg-[var(--background)] hover:border-[var(--blue)] transition-all cursor-pointer flex flex-col justify-between outline-none focus-visible:ring-2 focus-visible:ring-[var(--blue)] focus-visible:ring-offset-2"
            >
              <div>
                <div className="flex items-center justify-between mb-3">
                  <h3 className="text-base font-semibold text-[var(--foreground)]">{agent.name}</h3>
                  <span className="badge text-sm">v{agent.applied_revision ?? 0}{agent.pending_revision ? ` · chờ v${agent.pending_revision}` : ''}</span>
                </div>
                <p className="text-sm text-[var(--muted-foreground)] line-clamp-2 leading-relaxed">{agent.role}</p>
              </div>
              <div className="mt-4 pt-2 border-t border-[var(--border)]/60 flex items-center justify-between text-sm text-[var(--blue)] font-medium">
                <span>{agent.delegation_role}</span>
                <span>Sửa cấu hình →</span>
              </div>
            </div>
          ))}
        </div>
      </div>
    ))}
  </div>;
}

function AgentEditor({ agentId, devUser, agents, onSaved, onTryAgent, onDirtyChange }: {
  agentId: string; devUser: string; agents: AgentSummary[]; onDirtyChange: (dirty: boolean) => void; onSaved: () => void; onTryAgent: (id: string) => void;
}) {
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
  const toggles = (field: 'skill_ids' | 'tool_ids' | 'delegate_agent_ids', options: { id: string; name: string }[]) =>
    options.length ? options.map(option => <label key={option.id} className="flex items-start gap-2 text-sm py-1">
      <input type="checkbox" className="mt-1" checked={draft![field].includes(option.id)} onChange={e => set(field,
        e.target.checked ? [...draft![field], option.id] : draft![field].filter(id => id !== option.id))} />
      <span className="break-words">{option.name}</span></label>) : <p className="text-sm text-[var(--muted-foreground)]">Catalog chưa có mục nào.</p>;
  return <div className="min-w-0 space-y-3">
    {loading && <ApiLoading label="Đang tải cấu hình…" />}
    {error && <ApiErrorBanner error={error} onRetry={() => setAttempt(v => v + 1)} />}
    {notice && <p role="status" className="text-sm">{notice}</p>}
    {!loading && draft && view && <form onSubmit={save} className="space-y-5" aria-label="Sửa cấu hình agent">
      <div className="flex items-center justify-between gap-3 flex-wrap"><h2 className="text-lg font-semibold">{view.name}</h2>
        <span className="badge">Đang áp dụng v{view.version}{dirty ? ' · Có thay đổi chưa lưu' : ''}</span></div>
      <fieldset disabled={busy} className="space-y-4">
        <div className="grid gap-4 md:grid-cols-2">
          <label className="text-sm space-y-1 block">Tên agent<input className={inputClass} required maxLength={200} value={draft.name} onChange={e => set('name', e.target.value)} /></label>
          <label className="text-sm space-y-1 block">Role chuyên môn<input className={inputClass} required maxLength={1000} value={draft.role} onChange={e => set('role', e.target.value)} /></label>
        </div>
        <label className="text-sm space-y-1 block">Mô tả<textarea className={inputClass} rows={2} maxLength={4000} value={draft.description} onChange={e => set('description', e.target.value)} /></label>
        <label className="text-sm space-y-1 block">Instructions<textarea className={inputClass} rows={10} required maxLength={30000} value={draft.instructions} onChange={e => set('instructions', e.target.value)} /></label>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="text-sm space-y-1 block">Model<select className={inputClass} value={draft.model_ref} onChange={e => set('model_ref', e.target.value)}>
            {view.model_catalog.map(id => <option key={id} value={id}>{id}{view.model_labels?.[id] ? ` · ${view.model_labels[id]}` : ''}</option>)}</select></label>
          <label className="text-sm space-y-1 block">Vai trò điều phối<select className={inputClass} value={draft.delegation_role} onChange={e => set('delegation_role', e.target.value as 'coordinator' | 'specialist')}>
            <option value="coordinator">Coordinator</option><option value="specialist">Specialist</option></select></label>
        </div>
        <fieldset className="border-t border-[var(--border)] pt-3"><legend className="font-semibold text-sm">Giao việc cho</legend>
          <p className="text-xs text-[var(--muted-foreground)] mb-2">Specialist chỉ chuyển tới một coordinator. Quan hệ vòng lặp sẽ bị từ chối khi lưu.</p>
          {toggles('delegate_agent_ids', agents.filter(a => a.agent_id !== agentId).map(a => ({ id: a.agent_id, name: `${a.name} (${a.delegation_role})` })))}</fieldset>
        <div className="grid gap-4 md:grid-cols-2">
          <fieldset><legend className="font-semibold text-sm mb-2">Tools</legend>{toggles('tool_ids', view.tool_catalog.map(id => ({ id, name: id })))}
            <p className="mt-2 text-xs text-[var(--muted-foreground)]">Tool trực tiếp hiện dành cho specialist không có delegation. Chọn tool không cấp thêm quyền dữ liệu.</p></fieldset>
          <fieldset><legend className="font-semibold text-sm mb-2">Skills</legend>{toggles('skill_ids', view.skill_catalog.map(id => ({ id, name: id })))}</fieldset>
        </div>
      </fieldset>
      <div className="flex gap-2 flex-wrap border-t border-[var(--border)] pt-4">
        <button className="btn primary" type="submit" disabled={busy || !dirty || !draft.instructions.trim() || !draft.name.trim()}>{busy ? 'Đang lưu…' : 'Lưu và áp dụng'}</button>
        <button className="btn ghost" type="button" disabled={busy || !dirty} onClick={() => { setDraft(command(view)); setError(null); }}>Bỏ thay đổi</button>
        <button className="btn ghost" type="button" disabled={busy || dirty} onClick={() => onTryAgent(agentId)}>Mở chat thử</button>
      </div>
      <p className="text-xs text-[var(--muted-foreground)]">Run đang chạy giữ version cũ. Chat thử mở hội thoại mới; quyền thực thi vẫn được kiểm tra.</p>
    </form>}
  </div>;
}
