import { useEffect, useRef, useState } from 'react';
import { sameJson } from '../../api/sameData';
import { useTranslation } from 'react-i18next';
import {
  asApiError, ApiError, createAgent, type AgentCreationOptions, type AgentLifecycleReceipt,
  type CreateAgentCommand } from '../../api/client';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { toastApiError } from '../common/Toaster';
import { Dropdown } from '../common/Dropdown';
import { MascotColorPicker } from '../common/MascotColorPicker';
import { agentMascotColor } from '../../lib/agentMascotColor';
import { useDirectory } from '../../api/useDirectory';
import type { CaiMascotColor } from '../../lib/caiMascotSprite';
import { ChipField, fieldClass, ModelSelect, sectionClass, sectionHeadingClass, SharedInstructions, StickyActionBar, toolChipOption, AutoGrowTextarea, InstructionsField } from './AgentFormParts';
import { dateOptions } from '../../lib/locale';


type ListField = 'tools' | 'corpora' | 'skills' | 'delegates' | 'effects';

function emptyDraft(options: AgentCreationOptions): CreateAgentCommand {
  return {
    expected_template_version: options.template_version, member_id: '', display_name: '', position: '',
    responsibilities: '', instructions: '', model_ref: options.default_model_ref,
    supervisor_role: options.supervisor_roles[0] ?? '', tools: [], corpora: [], skills: [], delegates: [],
    effects: [], reports_to: null, mascot_color: null,
  };
}

const DRAFT_PREFIX = 'cai-agent-draft:';
const draftStorageKey = (draftKey: string) => `${DRAFT_PREFIX}${draftKey}`;

/** Bản nháp tạo agent lưu theo trình duyệt (localStorage); đọc/ghi lỗi (storage bị chặn) thì coi như không có nháp. */
function readDraft(draftKey: string): Partial<CreateAgentCommand> | null {
  try {
    const raw = window.localStorage.getItem(draftStorageKey(draftKey));
    const parsed = raw ? JSON.parse(raw) : null;
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch { return null; }
}
function writeDraft(draftKey: string, draft: CreateAgentCommand | null): void {
  try {
    if (draft) window.localStorage.setItem(draftStorageKey(draftKey), JSON.stringify(draft));
    else window.localStorage.removeItem(draftStorageKey(draftKey));
  } catch { /* storage bị chặn: chỉ không lưu được nháp */ }
}
export const hasAgentDraft = (draftKey: string): boolean => readDraft(draftKey) !== null;

/**
 * Form tạo agent (Spec 014 §2, §4). Mọi lựa chọn lấy từ `GET /agents/creation-options`: API chỉ trả thứ người
 * dùng đang có quyền gắn, nên form không cho chọn gì vượt quyền; server vẫn kiểm lại và validate Template.
 */
export function AgentCreateForm({ devUser, options, onCreated, onCancel, draftKey }: {
  devUser: string;
  /** Có khoá thì form tự lưu nháp (localStorage) và khôi phục lần mở sau; thiếu thì không lưu nháp. */
  draftKey?: string;
  options: AgentCreationOptions;
  onCreated: (receipt: AgentLifecycleReceipt) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  // Màu mascot các agent hiện có (đã chọn hoặc tự gán) → tên agent: màu đó bị khóa để hai agent không giống nhau.
  const { agents: existingAgents } = useDirectory();
  const takenColors = new Map<CaiMascotColor, string>(
    existingAgents.map((agent): [CaiMascotColor, string] => [agentMascotColor(agent.agent_id), agent.name]));
  const restored = useRef(draftKey ? readDraft(draftKey) : null);
  const [draft, setDraft] = useState<CreateAgentCommand>(() => ({
    ...emptyDraft(options), ...restored.current, expected_template_version: options.template_version,
  }));
  const [draftSavedAt, setDraftSavedAt] = useState<Date | null>(null);
  const saveDraft = () => {
    if (!draftKey) return;
    // Form còn trống thì không giữ nháp (tránh nút "có bản nháp" cho một nháp rỗng).
    const blank = sameJson({ ...draft, expected_template_version: 0 }, { ...emptyDraft(options), expected_template_version: 0 });
    writeDraft(draftKey, blank ? null : draft);
    setDraftSavedAt(blank ? null : new Date());
  };
  // Tự lưu nháp sau mỗi lần sửa (chờ ngừng gõ ~0,6s) để chuyển sang xem mục khác không mất công; lần dựng đầu không ghi đè.
  const firstRender = useRef(true);
  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return; }
    const timer = window.setTimeout(saveDraft, 600);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft]);
  const discardDraft = () => {
    if (draftKey) writeDraft(draftKey, null);
    restored.current = null;
    setDraftSavedAt(null);
    setDraft(emptyDraft(options));
  };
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
      const receipt = await createAgent({ ...draft, reports_to: draft.reports_to || null }, { devUser });
      if (draftKey) writeDraft(draftKey, null);
      onCreated(receipt);
    } catch (cause) { setError(asApiError(cause)); toastApiError(cause); } // toast đỏ + giữ banner: form còn phải sửa
    finally { setBusy(false); }
  }

  return <form onSubmit={submit} className="space-y-4" aria-label={t('agents.createTitle')}>
    <h2 className="text-xl font-semibold leading-tight">{t('agents.createTitle')}</h2>
    {restored.current && !draftSavedAt && <p className="rounded-lg border border-[var(--border)] bg-[var(--secondary)] p-3 text-xs">
      {t('agents.draftRestored')}</p>}
    {error && <ApiErrorBanner error={error} />}
    <fieldset disabled={busy} className="space-y-8">
      <section className={sectionClass} aria-label={t('agents.sectionProfile')}>
        <h3 className={sectionHeadingClass}>{t('agents.sectionProfile')}</h3>
        <div className="grid gap-4 md:grid-cols-2">
          <label className={fieldClass}>{t('agents.memberId')}<input className="control w-full" required
            pattern="[a-z0-9][a-z0-9\-]{0,62}" placeholder={t('agents.memberIdPlaceholder')} title={t('agents.memberIdHint')}
            value={draft.member_id} onChange={e => set('member_id', e.target.value)} /></label>
          <label className={fieldClass}>{t('agents.displayName')}<input className="control w-full" required maxLength={200}
            placeholder={t('agents.namePlaceholder')} value={draft.display_name} onChange={e => set('display_name', e.target.value)} /></label>
          <label className={fieldClass}>{t('agents.position')}<input className="control w-full" required maxLength={1000}
            placeholder={t('agents.positionPlaceholder')} value={draft.position} onChange={e => set('position', e.target.value)} /></label>
          <div className={fieldClass}>
            <span className="block">{t('agents.supervisorRole')}</span>
            <Dropdown width="full" aria-label={t('agents.supervisorRole')} value={draft.supervisor_role}
              onChange={v => set('supervisor_role', v)}
              options={options.supervisor_roles.map(role => ({ value: role, label: role }))} />
          </div>
        </div>
        <div className={fieldClass} role="group" aria-label={t('mascot.title')}>
          <span className="block">{t('mascot.title')}</span>
          <MascotColorPicker value={draft.mascot_color ?? null} onChange={color => set('mascot_color', color)}
            autoColor={agentMascotColor(draft.member_id || 'new-agent')} taken={takenColors} />
          <span className="block font-normal text-[var(--muted-foreground)]">{t('mascot.hint')}</span>
        </div>
        <label className={fieldClass}>{t('agents.responsibilities')}<AutoGrowTextarea className="control w-full" rows={2}
          maxLength={4000} placeholder={t('agents.responsibilitiesPlaceholder')} value={draft.responsibilities ?? ''} onChange={e => set('responsibilities', e.target.value)} /></label>
      </section>
      <section className={sectionClass} aria-label={t('agents.sectionBehavior')}>
        <h3 className={sectionHeadingClass}>{t('agents.sectionBehavior')}</h3>
        <div className="grid gap-4 md:grid-cols-2">
          <div className={fieldClass}>
            <span className="block">{t('agents.model')}</span>
            <ModelSelect catalog={options.model_catalog} labels={options.model_labels} unavailable={options.model_unavailable} value={draft.model_ref ?? options.default_model_ref}
              defaultRef={options.default_model_ref} onChange={v => set('model_ref', v)} />
          </div>
          <div className={fieldClass}>
            <span className="block">{t('agents.parent')}</span>
            <Dropdown width="full" aria-label={t('agents.parent')} value={draft.reports_to ?? ''}
              onChange={v => set('reports_to', v || null)}
              options={[{ value: '', label: t('agents.noParent') },
                ...options.parent_options.map(agent => ({ value: agent.agent_id, label: agent.name }))]} />
          </div>
        </div>
        <SharedInstructions text={options.shared_instructions} />
        <InstructionsField label={t('agents.instructions')} className="control w-full" rows={8} required
          maxLength={30000} placeholder={t('agents.instructionsPlaceholder')} value={draft.instructions} onChange={e => set('instructions', e.target.value)} />
      </section>
      <section className={sectionClass} aria-label={t('agents.sectionCapabilities')}>
        <h3 className={sectionHeadingClass}>{t('agents.sectionCapabilities')}</h3>
        {chips('delegates', t('agents.delegates'), t('agents.noDelegates'), options.delegate_options.map(agent => ({
          id: agent.agent_id, name: agent.name, description: agent.description })))}
        <div className="grid gap-4 md:grid-cols-2">
          <ChipField label={t('agents.tools')} placeholder={t('agents.pickTools')} empty={t('agents.none')}
            values={list('tools')} onChange={v => set('tools', v)}
            options={options.tool_options.map(tool => toolChipOption(tool))} />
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
      {draftKey && <span aria-live="polite" className="mr-auto text-xs text-[var(--muted-foreground)]">
        {draftSavedAt ? t('agents.draftSavedAt', { time: draftSavedAt.toLocaleTimeString(undefined, dateOptions({ hour: '2-digit', minute: '2-digit' })) })
          : t('agents.draftAuto')}</span>}
      {draftKey && <button className="btn ghost" type="button" disabled={busy} onClick={saveDraft}>{t('agents.draftSave')}</button>}
      {draftKey && <button className="btn ghost" type="button" disabled={busy} onClick={discardDraft}>{t('agents.draftDiscard')}</button>}
      <button className={`btn ghost ${draftKey ? '' : 'ml-auto'}`} type="button" disabled={busy} onClick={onCancel}>{t('agents.cancel')}</button>
      <button className="btn primary" type="submit" disabled={busy || !draft.supervisor_role}>
        {busy ? t('agents.creating') : t('agents.submitCreate')}</button>
    </StickyActionBar>
  </form>;
}
