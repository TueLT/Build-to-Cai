import { compareAgentNames } from '../../lib/agentOrder';
import { sameJson } from '../../api/sameData';
import { isPageHidden } from '../../lib/pageVisibility';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CircleCheck, Plus, Search, X } from 'lucide';
import { useApiResource } from '../../api/useApiResource';
import {
  asApiError, ApiError, createTemplateChange, getAgentConfiguration, getAgentCreationOptions, listAgents, listTemplateChanges, saveAgentConfiguration, setAgentStatus,
  type AgentConfigurationView, type AgentCreationOptions, type AgentSummary, type TemplateChangeList, type TemplateChangeView,
  type CreateConfigurationRevisionCommand } from '../../api/client';
import { MyChangeRequests, sentNotice } from './MyChangeRequests';
import { TEMPLATE_CHANGE_REQUESTS_UI } from '../../lib/features';
import { ChangesTable, type FieldChange } from './TemplateChangesTab';
import { AgentCreateForm } from './AgentCreateForm';
import { AgentMemoryPanel } from './AgentMemoryPanel';
import { agentCommand } from './agentCommand';
import { ReasoningEffortField, RunLimitsSection } from './AgentTuningFields';
import { ChipField, fieldClass, inputClass, ModelSelect, sectionClass, sectionHeadingClass, SharedInstructions, StickyActionBar, toolChipOption } from './AgentFormParts';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, Skeleton, SkeletonList } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { TabPanel } from '../common/TabPanel';
import { Modal } from '../common/Modal';


/** Lỗi đọc cấu hình: 403 thường (thiếu agent.read) và `demo_configuration_only` nói rõ lý do. */
function ConfigurationError({ error, onRetry, saving = false }: { error: ApiError; onRetry: () => void; saving?: boolean }) {
  const { t } = useTranslation();
  if (error.kind === 'forbidden' && error.code !== 'demo_configuration_only') {
    return <p role="alert" className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-3 text-xs">{t(saving ? 'agents.saveForbidden' : 'agents.forbidden')}</p>;
  }
  return <ApiErrorBanner error={error} onRetry={onRetry} />;
}

export function AgentsView({ devUser, initialAgentId = null, onSaved }: {
  devUser: string;
  /** Agent được chọn sẵn (mở từ Inspector). */
  initialAgentId?: string | null;
  /** Sau khi lưu: cho phần còn lại của workspace đọc lại tên/danh sách agent. */
  onSaved?: () => void;
}) {
  const { t } = useTranslation();
  // Có bản đệm (quay lại trang) thì hiện danh sách ngay và đọc lại ngầm, không nháy "đang tải".
  const listing = useApiResource(async (signal) => {
    const items: AgentSummary[] = []; let cursor: string | undefined;
    do { const page = await listAgents({ devUser, signal }, cursor);
      items.push(...page.items); cursor = page.next_cursor ?? undefined;
    } while (cursor);
    return items.sort(compareAgentNames);
  }, [devUser], undefined, `agents:list:${devUser}`);
  // Spec 014: nút "Tạo agent" chỉ hiện khi API trả options (người dùng có agent.create).
  const creation = useApiResource<AgentCreationOptions | null>(
    (signal) => getAgentCreationOptions({ devUser, signal }).catch(() => null),
    [devUser], undefined, `agents:creation-options:${devUser}`
  );
  // Tăng mỗi lần gửi yêu cầu để số và danh sách "Yêu cầu của tôi" đọc lại ngay.
  const [requestsVersion, setRequestsVersion] = useState(0);
  // Spec 058 §12: tab "Yêu cầu của tôi" hiện khi caller có `template.propose` (GET /template-changes báo `can_propose`),
  // kể cả khi chưa gửi yêu cầu nào; `mine` là số trên tab (panel tự đọc lại danh sách đầy đủ khi mở).
  // Spec 065 §8: UI 058 đã tháo (cờ tắt) → không đọc, không có tab "Yêu cầu của tôi".
  const proposals = useApiResource<{ canRequest: boolean; mine: number }>(
    (signal) => !TEMPLATE_CHANGE_REQUESTS_UI ? Promise.resolve({ canRequest: false, mine: 0 }) : listTemplateChanges({ devUser, signal })
      .then(list => ({ canRequest: list.can_propose, mine: list.items.filter(change => change.requester_id === devUser).length }))
      .catch(() => ({ canRequest: false, mine: 0 })),
    [devUser, requestsVersion], undefined, `template-changes:can-propose:${devUser}`
  );
  const canRequest = Boolean(proposals.data?.canRequest);
  const myRequestCount = canRequest ? proposals.data?.mine ?? 0 : 0;
  const agents = listing.data ?? [];
  const { error, loading } = listing;
  const creationOptions = creation.data;
  const reloadAll = () => { listing.reload(); creation.reload(); };
  const [selected, setSelected] = useState<string | null>(() => initialAgentId ?? listing.data?.[0]?.agent_id ?? null);
  useEffect(() => { if (initialAgentId) setSelected(initialAgentId); }, [initialAgentId]);
  useEffect(() => {
    const items = listing.data;
    if (items) setSelected(value => items.some(a => a.agent_id === value) ? value : items[0]?.agent_id ?? null);
  }, [listing.data]);
  const [search, setSearch] = useState('');
  const [dirty, setDirty] = useState(false);
  const [pendingAgentId, setPendingAgentId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [tab, setTab] = useState<'agents' | 'requests'>('agents');
  const [listNotice, setListNotice] = useState('');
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
  // Hai tab Agent / Yêu cầu của tôi; không được gửi yêu cầu hoặc đang tạo agent thì không có tab, chỉ còn phần Agent.
  const showTabs = canRequest && !creating;
  const activeTab = showTabs ? tab : 'agents';
  const query = search.trim().toLowerCase();
  const visibleAgents = agents.filter(a => `${a.name} ${a.role}`.toLowerCase().includes(query));
  return <section className="space-y-5" aria-label={t('agents.title')}>
    {/* Có danh sách thì nút Tạo nằm ở đầu cột trái; không có (rỗng/lỗi) thì hiện riêng một hàng. */}
    {!showList && createButton && <div className="flex justify-end">{createButton}</div>}
    {listNotice && <p role="status" className="text-xs">{listNotice}</p>}
    {showTabs && <div className="tabs" role="tablist" aria-label={t('agents.title')}>
      {(['agents', 'requests'] as const).map(item => <button key={item} type="button" role="tab" aria-selected={activeTab === item}
        className={`tab ${activeTab === item ? 'active' : ''}`} onClick={() => setTab(item)}>
        {item === 'agents' ? t('agents.listHeading') : t('myRequests.title')}
        {' '}<span className="font-normal">({item === 'agents' ? agents.length : myRequestCount})</span>
      </button>)}
    </div>}
    {showTabs && <TabPanel active={activeTab === 'requests'}><MyChangeRequests devUser={devUser} reloadKey={requestsVersion} /></TabPanel>}
    {creating && creationOptions && <AgentCreateForm devUser={devUser} draftKey={`agents:${devUser}`} options={creationOptions}
      onCancel={() => setCreating(false)}
      onCreated={receipt => {
        setCreating(false); setSelected(receipt.agent_id); reloadAll(); onSaved?.();
        setListNotice(t('agents.created', { id: receipt.agent_id, version: receipt.template_version }));
      }} />}
    <TabPanel active={activeTab === 'agents'}>
      {loading && <LoadingRegion loading label={t('agents.loading')}
        skeleton={<div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]"><div className="space-y-3">
          <div className="flex min-h-7 items-center"><Skeleton className="h-3 w-24" /></div>
          <Skeleton className="h-[34px] w-full rounded-lg" />
          <SkeletonList rows={5} />
        </div></div>} />}
      {error && <ApiErrorBanner error={error} onRetry={reloadAll} />}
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
                className={`w-full min-w-0 rounded-lg px-3 py-2 text-left text-[13px] transition-colors ${selected === a.agent_id ? 'bg-[var(--blue-soft)] text-[var(--blue)]' : 'hover:bg-[var(--muted)]'}`}
                onClick={() => goToAgent(a.agent_id)}>
                <span className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate font-semibold">{a.name}</span>
                  {a.disabled && <span className="badge amber">{t('agents.disabledBadge')}</span>}
                </span>
              </button>)}
          </nav> : <p className="px-1 text-xs text-[var(--muted-foreground)]">{t('agents.noMatch')}</p>}
        </aside>
        {selected && <AgentEditor key={`${devUser}:${selected}`} agentId={selected} devUser={devUser}
          agents={agents} onDirtyChange={setDirty} onSaved={() => { reloadAll(); onSaved?.(); }}
          requestsVersion={requestsVersion} onRequested={() => setRequestsVersion(v => v + 1)}
          onShowRequests={showTabs ? () => setTab('requests') : undefined} />}
      </div>}
    </TabPanel>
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

/** Dòng trạng thái khi agent còn yêu cầu đang chờ: nói rõ chờ ai, để người gửi biết vì sao nút gửi bị khóa. */
const REASON_KEYS = ['what', 'why', 'impact'] as const;
type ReasonKey = typeof REASON_KEYS[number];
const EMPTY_REASON: Record<ReasonKey, string> = { what: '', why: '', impact: '' };

function waitingText(t: (key: string, options?: Record<string, unknown>) => string, change: TemplateChangeView): string {
  const names = (change.approvers ?? []).map(approver => approver.display_name).join(', ');
  return change.status === 'approved' ? t('agents.requestApplying')
    : names ? t('agents.requestWaitingFor', { names }) : t('agents.requestWaiting');
}

/** Trường cấu hình agent đã đổi trong form (cùng dạng `changes` của API, Spec 058 §11) để người gửi xem lại trước khi gửi.
 * Tool/skill/agent được giao việc hiện theo tên; `budget` trải thành từng trần như phía API. */
function draftChanges(before: CreateConfigurationRevisionCommand, after: CreateConfigurationRevisionCommand,
  nameOf: Record<string, Map<string, string>>): FieldChange[] {
  const flat = (command: CreateConfigurationRevisionCommand): Record<string, unknown> => {
    const { expected_version: _version, budget, ...rest } = command;
    return { ...rest, 'budget.max_model_steps': budget?.max_model_steps ?? null, 'budget.max_tokens': budget?.max_tokens ?? null };
  };
  const a = flat(before); const b = flat(after);
  const named = (field: string, value: unknown) => Array.isArray(value) && nameOf[field]
    ? value.map(id => nameOf[field].get(String(id)) ?? String(id)) : value;
  return Object.keys(b).filter(field => !sameJson(a[field] ?? null, b[field] ?? null))
    .map(field => ({ field, before: named(field, a[field]), after: named(field, b[field]) }));
}

function AgentEditor({ agentId, devUser, agents, onSaved, onDirtyChange, onRequested, requestsVersion, onShowRequests }: {
  agentId: string; devUser: string; agents: AgentSummary[]; onDirtyChange: (dirty: boolean) => void; onSaved: () => void;
  /** Đã gửi một yêu cầu duyệt (thay cho lưu trực tiếp): danh sách "Yêu cầu của tôi" đọc lại. */
  onRequested: () => void;
  /** Tăng mỗi lần gửi yêu cầu: đọc lại danh sách để biết agent này còn yêu cầu đang chờ không. */
  requestsVersion: number;
  /** Mở tab "Yêu cầu của tôi" (không có khi trang không hiện tab đó). */
  onShowRequests?: () => void;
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
  const [notice, setNotice] = useState('');
  // Spec 058: người không lưu trực tiếp được thì bấm gửi (hoặc tắt/bật) mở hộp xác nhận: xem lại thay đổi, ghi lý do (bắt buộc).
  const [confirming, setConfirming] = useState<'configure' | 'status' | null>(null);
  // Lý do có hai cách nhập: 3 mục có hướng dẫn (mặc định) hoặc viết tự do cho người không rành. Cả hai ghép ra một chuỗi
  // `reason`; ở dạng 3 mục thì phải đủ cả ba, thiếu mục nào thì rỗng.
  const [reasonParts, setReasonParts] = useState<Record<ReasonKey, string>>(EMPTY_REASON);
  const [reasonFree, setReasonFree] = useState('');
  const [freeForm, setFreeForm] = useState(false);
  const partsText = (parts: Record<ReasonKey, string>) => REASON_KEYS.filter(key => parts[key].trim())
    .map(key => `${t(`agents.requestReasonGuide.${key}.label`)}: ${parts[key].trim()}`).join('\n');
  const resetReason = () => { setReasonParts(EMPTY_REASON); setReasonFree(''); setFreeForm(false); };
  // Đổi sang viết tự do: mang theo phần đã điền ở 3 mục để không mất công.
  const switchReasonForm = () => {
    if (!freeForm && !reasonFree.trim()) setReasonFree(partsText(reasonParts));
    setFreeForm(value => !value);
  };
  const reason = freeForm ? reasonFree.trim()
    : REASON_KEYS.every(key => reasonParts[key].trim()) ? partsText(reasonParts) : '';
  const [sent, setSent] = useState('');
  // "Quay lại sửa" rồi mở lại đúng loại yêu cầu thì giữ lý do đã gõ; đổi sang loại khác (sửa ↔ tắt/bật) thì bắt đầu trống.
  const reasonFor = useRef<'configure' | 'status' | null>(null);
  const openConfirm = (kind: 'configure' | 'status') => {
    if (reasonFor.current !== kind) resetReason();
    reasonFor.current = kind; setError(null); setConfirming(kind);
  };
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
    setDraft(old => old ? { ...old, [key]: value } : old); setNotice('');
  };
  // Spec 058: không có `agent.configure` mà có `template.propose` → lưu/tắt-bật thành yêu cầu gửi admin duyệt.
  // Spec 065 §8: UI 058 đã tháo — người không có `agent.configure` thấy trình sửa ở chế độ chỉ đọc (báo vấn đề bằng ticket).
  const propose = TEMPLATE_CHANGE_REQUESTS_UI && Boolean(view && !view.can_configure && view.can_propose);
  // Không lưu trực tiếp được cũng không được gửi yêu cầu (thiếu `agent.configure` và `template.propose`): chỉ xem.
  const readOnly = Boolean(view && view.can_configure === false && !propose);
  // Yêu cầu của chính mình còn mở cho agent này (Spec 058): chặn gửi thêm cho tới khi admin duyệt/từ chối, tránh yêu cầu chồng nhau
  // (cái sau thất bại `template_changed` khi cái trước được áp). Chỉ đọc khi người dùng gửi yêu cầu thay vì lưu trực tiếp.
  const requests = useApiResource<TemplateChangeList | null>(
    (signal) => propose ? listTemplateChanges({ devUser, signal }) : Promise.resolve(null),
    [devUser, agentId, propose, requestsVersion], undefined, `template-changes:mine:${devUser}`
  );
  const openRequest = (requests.data?.items ?? []).find(change => change.requester_id === devUser && change.target === agentId
    && (change.status === 'pending' || change.status === 'approved')
    && (change.operation === 'agent.configure' || change.operation === 'agent.set_status'));
  const { reload: reloadRequests } = requests;
  useEffect(() => {
    if (!openRequest) return undefined;
    // Tab trình duyệt ẩn: bỏ lượt đọc lại (không ai xem).
    const timer = window.setInterval(() => { if (!isPageHidden()) reloadRequests(); }, 10_000);
    return () => window.clearInterval(timer);
  }, [openRequest, reloadRequests]);
  // Yêu cầu vừa đóng (đã áp/từ chối): đọc lại cấu hình để form và version đúng với Template hiện hành.
  const hadOpenRequest = useRef(false);
  useEffect(() => {
    if (hadOpenRequest.current && !openRequest) { setSyncing(true); config.reload(); onSaved(); }
    hadOpenRequest.current = Boolean(openRequest);
  }, [openRequest]); // eslint-disable-line react-hooks/exhaustive-deps
  async function toggleStatus() {
    if (!view || view.template_version == null || submitting.current) return;
    submitting.current = true; setBusy(true); setError(null); setNotice('');
    try {
      const result = await setAgentStatus(agentId, { expected_template_version: view.template_version,
        disabled: !view.disabled }, { devUser });
      if (!live.current) return;
      setNotice(t('agents.statusChanged', { action: result.disabled ? t('agents.actionDisabled') : t('agents.actionEnabled'),
        version: result.template_version }));
      refetch(); onSaved();
    } catch (cause) { if (live.current) setError(asApiError(cause)); }
    finally { submitting.current = false; if (live.current) setBusy(false); }
  }
  /** Gửi yêu cầu đã xem lại trong hộp xác nhận (Spec 058): sửa cấu hình hoặc tắt/bật agent, kèm lý do. */
  async function sendRequest() {
    if (!draft || !view || !confirming || !reason.trim() || submitting.current) return;
    if (confirming === 'status' && view.template_version == null) return;
    submitting.current = true; setBusy(true); setError(null); setNotice(''); setSent('');
    try {
      const receipt = confirming === 'status'
        ? await createTemplateChange({ operation: 'agent.set_status', target: agentId, summary: reason.trim(),
          body: { expected_template_version: view.template_version, disabled: !view.disabled } }, { devUser })
        : await createTemplateChange({ operation: 'agent.configure', target: agentId, summary: reason.trim(), body: draft }, { devUser });
      onRequested();
      if (!live.current) return;
      // Thay đổi chỉ có hiệu lực khi admin duyệt: form về cấu hình hiện hành.
      if (confirming === 'configure') setDraft(agentCommand(view));
      const text = sentNotice(t, receipt);
      setConfirming(null); resetReason(); setNotice(text); setSent(text);
    } catch (cause) { if (live.current) setError(asApiError(cause)); }
    finally { submitting.current = false; if (live.current) setBusy(false); }
  }
  async function save(e: React.FormEvent) {
    e.preventDefault(); if (!draft || !view || submitting.current) return;
    if (propose) { openConfirm('configure'); return; }
    submitting.current = true; setBusy(true); setError(null); setNotice('');
    try {
      const result = await saveAgentConfiguration(agentId, draft, { devUser });
      if (!live.current) return;
      const next = { ...view, ...result, applied_revision: result.revision, pending_revision: null };
      setView(next); setDraft(agentCommand(next)); setNotice(t('agents.applied', { revision: result.revision })); onSaved();
      // Template có version mới: đọc lại để tắt/bật dùng đúng version hiện hành.
      refetch();
    } catch (cause) { if (live.current) setError(asApiError(cause)); }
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
  const changes = confirming === 'configure' && draft && view ? draftChanges(agentCommand(view), draft, {
    tool_ids: new Map(toolOptions.map(option => [option.id, option.name])),
    skill_ids: new Map(skillOptions.map(option => [option.id, option.name])),
    delegate_agent_ids: new Map(agents.map(agent => [agent.agent_id, agent.name])),
  }) : [];
  const statusLabel = (disabled: boolean) => disabled ? t('agents.statusDisabled') : t('agents.statusEnabled');
  // Nút gửi bị khóa thì nói vì sao (tooltip). Chưa sửa gì thì không cần nói: nút khóa là đủ rõ.
  const submitDisabled = !draft || locked || readOnly || Boolean(openRequest) || !dirty || !draft.instructions.trim() || !draft.name.trim();
  const submitHint = !propose || !submitDisabled || !draft ? undefined : openRequest ? waitingText(t, openRequest)
    : !dirty ? undefined : (!draft.instructions.trim() || !draft.name.trim()) ? t('agents.requiredMissing') : undefined;
  // Trạng thái ở thanh dưới; người gửi yêu cầu chưa sửa gì thì không hiện gì (null).
  const barStatus = notice ? <span className="font-medium text-[var(--foreground)]">{notice}</span>
    : openRequest ? <span className="font-medium text-[var(--foreground)]">{waitingText(t, openRequest)}</span>
    : readOnly ? t('agents.readOnly')
    : propose ? (dirty ? t('agents.unsent') : null)
    : (dirty ? t('agents.unsaved') : t('agents.upToDate'));
  // Cột sửa tối đa 768px để dòng chữ trong ô nhập và thông báo không kéo quá dài trên màn rộng.
  return <div className="min-w-0 max-w-3xl space-y-3">
    {config.loading && !view && <LoadingRegion loading label={t('agents.loadingConfig')} />}
    {error && !confirming && <ConfigurationError error={error} saving={actionError !== null} onRetry={() => { setError(null); config.reload(); }} />}
    {sent ? <div role="status" className="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--green)]/40 bg-[var(--green-soft)] p-3 text-xs">
      <MorphIcon icon={CircleCheck} size={16} className="shrink-0 text-[var(--green)]" />
      <span className="min-w-0 flex-1 font-medium">{sent}</span>
      {onShowRequests && <button type="button" className="btn small" onClick={onShowRequests}>{t('agents.viewRequests')}</button>}
      <button type="button" className="btn ghost small" aria-label={t('common.close')} onClick={() => setSent('')}><MorphIcon icon={X} size={14} /></button>
    </div> : notice && <p role="status" className="text-xs">{notice}</p>}
    {draft && view && <form id="agent-config-form" onSubmit={save} className="space-y-4" aria-label={t('agents.editForm')}>
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="truncate text-xl font-semibold leading-tight">{view.name}</h2>
          {view.disabled && <span className="badge amber">{t('agents.disabledBadge')}</span>}
        </div>
        <div className="flex flex-wrap gap-2">
          <span title={propose && openRequest ? waitingText(t, openRequest) : undefined}>
            <button className="btn" type="button" disabled={locked || readOnly || dirty || view.template_version == null || Boolean(openRequest)}
              onClick={() => { if (propose) openConfirm('status'); else void toggleStatus(); }}>
              {view.disabled ? t('agents.enable') : t('agents.disable')}</button>
          </span>
        </div>
      </div>
      {view.disabled && <p className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-3 text-xs">{t('agents.disabledNotice')}</p>}
      {readOnly && <p role="note" className="rounded-lg border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-3 text-xs">{t('agents.readOnlyNotice')}</p>}
      <fieldset disabled={locked || readOnly} className="space-y-8">
        <section className={sectionClass} aria-label={t('agents.sectionProfile')}>
          <h3 className={sectionHeadingClass}>{t('agents.sectionProfile')}</h3>
          <div className="grid gap-4 md:grid-cols-2">
            <label className={fieldClass}>{t('agents.displayName')}<input className={inputClass} required maxLength={200} placeholder={t('agents.namePlaceholder')} value={draft.name} onChange={e => set('name', e.target.value)} /></label>
            <label className={fieldClass}>{t('agents.position')}<input className={inputClass} required maxLength={1000} placeholder={t('agents.positionPlaceholder')} value={draft.role} onChange={e => set('role', e.target.value)} /></label>
          </div>
          <label className={fieldClass}>{t('agents.description')}<textarea className={inputClass} rows={2} maxLength={4000} placeholder={t('agents.descriptionPlaceholder')} value={draft.description} onChange={e => set('description', e.target.value)} /></label>
        </section>
        <section className={sectionClass} aria-label={t('agents.sectionBehavior')}>
          <h3 className={sectionHeadingClass}>{t('agents.sectionBehavior')}</h3>
          <div className="grid gap-4 md:grid-cols-2">
            <div className={fieldClass}>
              <span className="block">{t('agents.model')}</span>
              <ModelSelect catalog={view.model_catalog} labels={view.model_labels} value={draft.model_ref}
                onChange={v => set('model_ref', v)} />
            </div>
            <ReasoningEffortField effort={draft.reasoning_effort ?? null} modelDefault={view.model_reasoning_efforts?.[draft.model_ref]}
              onChange={v => set('reasoning_effort', v)} />
          </div>
          <SharedInstructions text={view.shared_instructions} />
          <label className={fieldClass}>{t('agents.instructions')}<textarea className={inputClass} rows={10} required maxLength={30000} placeholder={t('agents.instructionsPlaceholder')} value={draft.instructions} onChange={e => set('instructions', e.target.value)} /></label>
        </section>
        {view.budget_ceilings && <RunLimitsSection budget={draft.budget} ceilings={view.budget_ceilings}
          onChange={v => set('budget', v)} />}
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
        {(view.scope_options ?? []).length > 0 && <section className={sectionClass} aria-label={t('agents.scopes')}>
          <h3 className={sectionHeadingClass}>{t('agents.scopes')}</h3>
          {(view.scope_options ?? []).map(option => {
            const scope = draft.connector_scopes?.[option.connector_id] ?? { read: [], write: [] };
            const kind = option.kind ?? '—';
            const update = (key: 'read' | 'write', values: string[]) => set('connector_scopes', {
              ...(draft.connector_scopes ?? {}), [option.connector_id]: { ...scope, [key]: values } });
            const refs = (items: string[]) => items.map(ref => ({ id: ref, name: ref }));
            return <div key={option.connector_id} className="space-y-2">
              <div className="text-sm font-medium">{t('agents.scopeConnector', { connector: option.connector_id })}</div>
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
    {/* Memory bền của agent (F16): đặt trước thanh Lưu. Panel có <form> riêng nên phải nằm ngoài form cấu
      hình (cấm form lồng form); nút Lưu dưới cùng nối ngược về form qua thuộc tính `form`. Thiếu memory.read
      thì panel ẩn cả mục, không ảnh hưởng form. */}
    {view && <AgentMemoryPanel agentId={agentId} devUser={devUser} heading={t('agents.memory')} />}
    {draft && view && <StickyActionBar highlight={dirty}>
      <span className="mr-auto flex items-center gap-2 text-xs text-[var(--muted-foreground)]">
        {barStatus && <>
          <span aria-hidden="true" className={`h-2 w-2 rounded-full ${dirty ? 'bg-[var(--amber)]' : 'bg-[var(--green)]'}`} />
          {barStatus}
        </>}
      </span>
      <button className="btn ghost" type="button" disabled={locked || readOnly || !dirty} onClick={() => { setDraft(agentCommand(view)); setError(null); resetReason(); }}>{t('agents.discard')}</button>
      <span title={submitHint}>
        <button className="btn primary" form="agent-config-form" type="submit" disabled={submitDisabled}>
          {propose ? t('agents.submitRequest') : (busy ? t('agents.saving') : t('agents.save'))}
        </button>
      </span>
    </StickyActionBar>}
    {view && <Modal isOpen={confirming !== null} onClose={() => { if (!busy) { setConfirming(null); setError(null); } }} size="lg"
      title={confirming === 'status'
        ? t(view.disabled ? 'agents.confirmEnableTitle' : 'agents.confirmDisableTitle', { name: view.name })
        : t('agents.confirmTitle', { name: view.name })}
      footer={<>
        <button type="button" className="btn ghost" disabled={busy} onClick={() => { setConfirming(null); setError(null); }}>
          {confirming === 'status' ? t('agents.cancel') : t('agents.confirmBack')}</button>
        <button type="button" className="btn primary" disabled={busy || !reason.trim()} onClick={() => void sendRequest()}>
          {busy ? t('agents.submitting') : t('agents.confirmSend')}</button>
      </>}>
      <div className="space-y-3 text-xs">
        <p className="text-[var(--muted-foreground)]">{t('agents.confirmIntro')}</p>
        <ChangesTable rows={confirming === 'status'
          ? [{ field: 'status', before: statusLabel(Boolean(view.disabled)), after: statusLabel(!view.disabled) }] : changes} />
        <div className={fieldClass} role="group" aria-label={t('agents.requestReason')}>
          <span>{t('agents.requestReason')}</span>
          {/* Khung góp ý kiểu form đánh giá: mỗi mục một ô, nhãn đậm + gợi ý xám làm placeholder; phải điền đủ cả ba.
              Người không rành đổi sang viết tự do bằng nút bên dưới. */}
          <div className="space-y-3 rounded-lg bg-[var(--secondary)] p-3 focus-within:ring-2 focus-within:ring-[var(--ring)]">
            {freeForm ? (
              <div>
                <label htmlFor="agent-request-reason-free" className="sr-only">{t('agents.requestReason')}</label>
                <textarea id="agent-request-reason-free" rows={6} maxLength={2000} autoFocus
                  className="block w-full resize-none border-0 bg-transparent p-0 text-sm leading-snug outline-none placeholder:text-[var(--muted-foreground)]"
                  placeholder={t('agents.requestReasonFreeHint')}
                  value={reasonFree} onChange={e => setReasonFree(e.target.value)} />
              </div>
            ) : REASON_KEYS.map((key, index) => (
              <div key={key}>
                <label htmlFor={`agent-request-reason-${key}`} className="block text-sm font-medium text-[var(--foreground)]">
                  {t(`agents.requestReasonGuide.${key}.label`)}
                </label>
                <textarea id={`agent-request-reason-${key}`} rows={2} maxLength={700} autoFocus={index === 0}
                  className="mt-1 block w-full resize-none border-0 bg-transparent p-0 text-sm leading-snug outline-none placeholder:text-[var(--muted-foreground)]"
                  placeholder={t(`agents.requestReasonGuide.${key}.hint`)} value={reasonParts[key]}
                  onChange={e => setReasonParts(parts => ({ ...parts, [key]: e.target.value }))} />
              </div>
            ))}
            <p className="text-right text-sm text-[var(--muted-foreground)]">
              {t('agents.requestReasonCount', { count: reason.length })}
            </p>
          </div>
          <button type="button" className="self-start text-xs text-[var(--blue)] underline underline-offset-2" onClick={switchReasonForm}>
            {t(freeForm ? 'agents.requestReasonUseGuided' : 'agents.requestReasonUseFree')}
          </button>
        </div>
        {!reason.trim() && <p className="text-[var(--muted-foreground)]">{t(freeForm ? 'agents.requestReasonRequiredFree' : 'agents.requestReasonRequired')}</p>}
        {actionError && <ConfigurationError error={actionError} saving onRetry={() => setError(null)} />}
      </div>
    </Modal>}
  </div>;
}
