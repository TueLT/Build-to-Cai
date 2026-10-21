import React, { useId, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Upload } from 'lucide';
import {
  asApiError,
  downloadSpaceBundle,
  importSkillBundle,
  importTemplateBundle,
  previewSkillImport,
  previewTemplateImport,
  type ApiError,
  type SkillImportChoice,
  type SkillImportItem,
  type SkillImportPreview,
  type SkillImportReceipt,
  type SpaceView,
  type TemplateImportPreview,
  type TemplateImportReceipt,
} from '../../api/client';
import { formatBytes } from '../../lib/numbers';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { CodeView } from '../common/CodeView';
import { Disclosure } from '../common/Disclosure';
import { InlineAlert } from '../common/InlineAlert';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { MultiSelect, type MultiSelectOption } from '../common/MultiSelect';
import { SegmentedSwitch } from '../common/SegmentedSwitch';
import { toastApiError, toastSuccess } from '../common/Toaster';

/**
 * Hộp thoại xuất/nhập gói `cai-bundle` (ADR 030): nhập Template hoặc space (Spec 161), nhập kỹ năng (Spec 160), xuất space.
 * Nhập luôn hai bước: chọn file → server đọc và kiểm tra (xem trước, không ghi gì) → người dùng xem tóm tắt/khác biệt rồi
 * bấm Nhập; lệnh áp gửi lại đúng file kèm digest đã xem trước nên file đổi giữa chừng bị từ chối.
 */

const TEMPLATE_ID = /^[a-z0-9_][a-z0-9_-]{0,62}$/;
const SKILL_ID = /^[a-z0-9][a-z0-9-]{0,62}$/;
const CHIP = 'inline-flex items-center rounded-full border border-[var(--border)] px-2 py-0.5 text-xs';
const LABEL = 'text-xs font-medium text-[var(--muted-foreground)]';

/** Ô chọn file: bấm để mở hộp chọn, hoặc kéo thả; hiện tên + dung lượng khi đã chọn. */
function FilePicker({ file, accept, label, onPick, disabled }: {
  file: File | null; accept: string; label: string; onPick: (file: File) => void; disabled?: boolean;
}) {
  const { t } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const pick = (files: FileList | null) => { if (files?.[0]) onPick(files[0]); };
  return (
    <div
      onDragOver={(event) => { event.preventDefault(); if (!disabled) setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => { event.preventDefault(); setOver(false); if (!disabled) pick(event.dataTransfer.files); }}
      className={`flex flex-wrap items-center gap-3 rounded-[var(--radius-md)] border border-dashed px-4 py-3 ${
        over ? 'border-[var(--foreground)] bg-[var(--secondary)]' : 'border-[var(--border)]'}`}>
      <span aria-hidden="true" className="flex text-[var(--muted-foreground)]"><MorphIcon icon={Upload} size={18} /></span>
      <div className="min-w-0 flex-1 text-sm">
        {file ? <span className="font-medium [overflow-wrap:anywhere]">{t('admin.bundles.chosen', { name: file.name, size: formatBytes(file.size) })}</span>
          : <span>{label}</span>}
        <div className="text-xs text-[var(--muted-foreground)]">{t('admin.bundles.pickHint')}</div>
      </div>
      <button type="button" className="btn" disabled={disabled} onClick={() => input.current?.click()}>
        {file ? t('admin.bundles.change') : t('admin.bundles.import')}
      </button>
      <input ref={input} type="file" accept={accept} className="sr-only" tabIndex={-1} aria-label={label}
        onChange={(event) => { pick(event.target.files); event.target.value = ''; }} />
    </div>
  );
}

type Issue = { file: string; path: string; message: string };

/** Lỗi cùng file + cùng nội dung (vd 13 tool cùng thiếu một connector) gộp một dòng, kèm các vị trí. */
function groupIssues(issues: Issue[]): { file: string; paths: string[]; message: string }[] {
  const groups = new Map<string, { file: string; paths: string[]; message: string }>();
  for (const issue of issues) {
    const key = `${issue.file}\u0000${issue.message}`;
    const group = groups.get(key) ?? { file: issue.file, paths: [], message: issue.message };
    if (issue.path) group.paths.push(issue.path);
    groups.set(key, group);
  }
  return [...groups.values()];
}

function Issues({ title, issues }: { title: string; issues: Issue[] }) {
  const { t } = useTranslation();
  return (
    <div role="alert" className="space-y-1 rounded-[var(--radius-md)] border border-[color-mix(in_srgb,var(--red)_30%,transparent)] bg-[var(--red-soft)] px-3 py-2 text-xs">
      <div className="font-medium text-[var(--red)]">{title}</div>
      <ul className="space-y-1">
        {groupIssues(issues).slice(0, 30).map((issue, index) => (
          <li key={index} className="[overflow-wrap:anywhere]">
            {issue.message}
            <span className="mono block text-[var(--muted-foreground)]">
              {issue.file}{issue.paths.length ? ` · ${issue.paths.slice(0, 3).join(', ')}` : ''}
              {issue.paths.length > 3 ? ` ${t('admin.bundles.morePlaces', { count: issue.paths.length - 3 })}` : ''}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function SummaryRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1 sm:grid-cols-[8rem_1fr]">
      <div className={LABEL}>{label}</div>
      <div className="flex min-w-0 flex-wrap gap-1 text-xs">{children}</div>
    </div>
  );
}

function TemplatePreviewBody({ preview }: { preview: TemplateImportPreview }) {
  const { t } = useTranslation();
  const summary = preview.summary;
  const none = <span className="text-[var(--muted-foreground)]">{t('admin.bundles.summary.none')}</span>;
  return (
    <div className="space-y-3">
      {summary ? (
        <div className="space-y-2 rounded-[var(--radius-md)] border border-[var(--border)] px-3 py-3">
          <SummaryRow label={t('admin.bundles.summary.agents')}>
            {summary.agents.length ? summary.agents.map((agent) => (
              <span key={agent.agent_id} className={CHIP} title={agent.agent_id}>{agent.name}</span>)) : none}
          </SummaryRow>
          <SummaryRow label={t('admin.bundles.summary.skills')}>
            {summary.skills.length ? summary.skills.map((id) => <span key={id} className={`${CHIP} mono`}>{id}</span>) : none}
          </SummaryRow>
          <SummaryRow label={t('admin.bundles.summary.roles')}>
            {summary.roles.length ? summary.roles.map((id) => <span key={id} className={`${CHIP} mono`}>{id}</span>) : none}
          </SummaryRow>
          <SummaryRow label={t('admin.bundles.summary.slots')}>
            {summary.slots.length ? summary.slots.map((slot) => (
              <span key={slot.name} className={CHIP} title={slot.description || undefined}>
                <span className="mono">{slot.name}</span>
                {slot.required ? <span className="ms-1 text-[var(--muted-foreground)]">({t('admin.bundles.summary.required')})</span> : null}
              </span>)) : none}
          </SummaryRow>
          <SummaryRow label={t('admin.bundles.summary.connectors')}>
            {summary.connectors.length ? summary.connectors.map((item) => (
              <span key={item.server_ref} className={CHIP}>
                <span className="mono">{item.server_ref}</span>
                {!item.available ? <span className="ms-1 text-[var(--amber)]">· {t('admin.bundles.connectorMissing')}</span> : null}
              </span>)) : none}
          </SummaryRow>
          <SummaryRow label={t('admin.bundles.summary.other')}>
            <span>{t('admin.bundles.summary.counts', { corpora: summary.corpora, artifacts: summary.artifacts, triggers: summary.triggers })}</span>
          </SummaryRow>
        </div>
      ) : null}
      {summary?.has_scripts ? <InlineAlert severity="info">{t('admin.bundles.scripts')}</InlineAlert> : null}
      {preview.needs_connector_manage ? <InlineAlert severity="info">{t('admin.bundles.connectorManage')}</InlineAlert> : null}
      {preview.files.length ? (
        <div className="space-y-1">
          <div className={LABEL}>{t('admin.bundles.files', { count: preview.files.length })}</div>
          <ul className="space-y-1">
            {preview.files.map((item) => (
              <li key={item.path} className="text-xs">
                <Disclosure label={`${item.path} · ${t(`admin.bundles.changeKind.${item.change}`)}`}>
                  {item.diff ? <CodeView code={item.diff} language="diff" />
                    : <p className="text-[var(--muted-foreground)]">{t('admin.bundles.binary')}</p>}
                </Disclosure>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {preview.space ? (
        <div className="space-y-2 rounded-[var(--radius-md)] border border-[var(--border)] px-3 py-3">
          <div className="text-xs font-medium">{t('admin.bundles.space')}</div>
          <div className="text-xs">{t('admin.bundles.spaceName', { name: preview.space.name })}</div>
          {Object.keys(preview.space.slot_values).length ? (
            <SummaryRow label={t('admin.bundles.spaceSlots')}>
              {Object.entries(preview.space.slot_values).map(([name, value]) => (
                <span key={name} className={`${CHIP} mono`}>{name}: {value}</span>))}
            </SummaryRow>
          ) : null}
          {preview.space.members.length ? (
            <SummaryRow label={t('admin.bundles.spaceMembers')}>
              <ul className="w-full space-y-0.5">
                {preview.space.members.map((member) => (
                  <li key={member.principal_id} className={member.match === 'ok' ? '' : 'text-[var(--muted-foreground)]'}>
                    {member.display_name || member.principal_id}
                    {member.role_ids.length ? <span className="mono"> · {member.role_ids.join(', ')}</span> : null}
                    <span> · {t(`admin.bundles.match.${member.match}`)}</span>
                  </li>
                ))}
              </ul>
            </SummaryRow>
          ) : null}
          <p className="text-xs text-[var(--muted-foreground)]">{t('admin.bundles.spaceNext')}</p>
        </div>
      ) : null}
    </div>
  );
}

/** Bản xem trước nhập thành bản sao (id khác id gốc): id của bản sao, để lệnh áp gửi lại đúng id đó. */
export function planCopyId(preview: TemplateImportPreview): string | undefined {
  return preview.source_template_id && preview.template_id !== preview.source_template_id ? preview.template_id : undefined;
}

/** Áp được: không lỗi và là Template mới hoặc version mới (không "không đổi", không "org đang chạy"). */
export function planApplicable(preview: TemplateImportPreview): boolean {
  return preview.issues.length === 0 && (preview.mode === 'new' || preview.mode === 'new_version');
}

/**
 * Phần xem trước dùng chung của nhập gói Template/space (Spec 161) và thêm từ thư viện (Spec 162): tên + trạng thái
 * (mới, version mới, không đổi, org đang chạy, lỗi), lỗi kiểm tra, ô nhập thành bản sao, tóm tắt + khác biệt, ghi chú.
 * `onCheckCopy` xem trước lại với id bản sao; ô bản sao giữ trạng thái riêng nên đổi nguồn thì đổi `key`.
 */
export function TemplatePlanView({ preview, disabled, onCheckCopy, note, onNoteChange, copyLabel, issuesTitle }: {
  preview: TemplateImportPreview;
  disabled: boolean;
  onCheckCopy: (asTemplateId: string) => void;
  note: string;
  onNoteChange: (note: string) => void;
  /** Nhãn nút mở ô bản sao; mặc định "Nhập thành bản sao". */
  copyLabel?: string;
  /** Tiêu đề khung lỗi theo số lỗi; mặc định "Gói chưa nhập được". */
  issuesTitle?: (count: number) => string;
}) {
  const { t } = useTranslation();
  const copyInput = useId();
  const noteInput = useId();
  const [copyId, setCopyId] = useState('');
  const [copyOpen, setCopyOpen] = useState(false);
  const copyValid = TEMPLATE_ID.test(copyId);
  const appliedCopy = planCopyId(preview);
  const modeTone = preview.mode === 'invalid' ? 'text-[var(--red)]' : preview.mode === 'in_use' || preview.mode === 'unchanged'
    ? 'text-[var(--amber)]' : 'text-[var(--green)]';
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-2">
        <h3 className="text-base font-semibold">{preview.name}</h3>
        <span className="mono text-xs text-[var(--muted-foreground)]">{preview.template_id}</span>
        <span className={`text-xs font-medium ${modeTone}`}>{t(`admin.bundles.mode.${preview.mode}`, { version: preview.next_version ?? '' })}</span>
        {appliedCopy ? <span className="text-xs text-[var(--muted-foreground)]">{t('admin.bundles.fromTemplate', { id: preview.source_template_id })}</span> : null}
      </div>
      {preview.description ? <p className="text-xs text-[var(--muted-foreground)]">{preview.description}</p> : null}
      {preview.mode === 'in_use' ? <InlineAlert severity="warning" live="status">{t('admin.bundles.inUse', { id: preview.template_id })}</InlineAlert> : null}
      {preview.mode === 'unchanged' ? <InlineAlert severity="info" live="status">{t('admin.bundles.unchanged', { version: preview.current_version ?? '' })}</InlineAlert> : null}
      {preview.mode === 'new_version' ? <InlineAlert severity="info">{t('admin.bundles.newVersion', { current: preview.current_version ?? '', next: preview.next_version ?? '' })}</InlineAlert> : null}
      {preview.mode === 'new' && !preview.issues.length ? <InlineAlert severity="info">{t('admin.bundles.newTemplate')}</InlineAlert> : null}
      {preview.issues.length ? (
        <Issues title={issuesTitle?.(preview.issues.length) ?? t('admin.bundles.issues', { count: preview.issues.length })} issues={preview.issues} />
      ) : null}
      {preview.mode === 'in_use' || copyOpen || appliedCopy ? (
        <div className="flex flex-col gap-1 text-xs">
          <label htmlFor={copyInput}>{t('admin.bundles.copyId')}</label>
          <div className="flex flex-wrap gap-2">
            <input id={copyInput} className="control mono min-w-48 flex-1" value={copyId} maxLength={63}
              placeholder={`${preview.source_template_id ?? preview.template_id}-copy`} aria-describedby={`${copyInput}-hint`}
              aria-invalid={copyId !== '' && !copyValid} onChange={(event) => setCopyId(event.target.value.trim())} />
            <button type="button" className="btn" disabled={disabled || !copyValid}
              onClick={() => onCheckCopy(copyId)}>{t('admin.bundles.copyCheck')}</button>
          </div>
          <span id={`${copyInput}-hint`} className={copyId !== '' && !copyValid ? 'text-[var(--red)]' : 'text-[var(--muted-foreground)]'}>
            {t('admin.bundles.copyIdHint')}
          </span>
        </div>
      ) : (
        <button type="button" className="btn ghost !px-2 text-xs" onClick={() => setCopyOpen(true)}>{copyLabel ?? t('admin.bundles.copy')}</button>
      )}
      <TemplatePreviewBody preview={preview} />
      {planApplicable(preview) ? (
        <label className="flex flex-col gap-1 text-xs" htmlFor={noteInput}>
          {t('admin.bundles.note')}
          <input id={noteInput} className="control w-full" value={note} maxLength={500}
            placeholder={t('admin.bundles.notePlaceholder')} onChange={(event) => onNoteChange(event.target.value)} />
        </label>
      ) : null}
    </div>
  );
}

/**
 * Nhập Template hoặc space (Spec 161). `kind="space"` chỉ đổi tiêu đề; gói Template hay space đều nhập thành định nghĩa
 * tổ chức sở hữu. `onImported` nhận biên nhận (có `space` khi là gói space để mở sẵn form Mở space).
 */
export function TemplateImportDialog({ devUser, kind = 'template', onClose, onImported }: {
  devUser: string;
  kind?: 'template' | 'space';
  onClose: () => void;
  onImported: (receipt: TemplateImportReceipt) => void;
}) {
  const { t } = useTranslation();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<TemplateImportPreview | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState<'reading' | 'importing' | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const check = async (picked: File, asId?: string) => {
    setBusy('reading');
    setError(null);
    try {
      setPreview(await previewTemplateImport(picked, asId, { devUser }));
    } catch (cause) {
      setPreview(null);
      setError(asApiError(cause));
    } finally {
      setBusy(null);
    }
  };
  const pick = (picked: File) => {
    setFile(picked);
    setPreview(null);
    void check(picked);
  };
  const appliedCopy = preview ? planCopyId(preview) : undefined;
  const importable = preview !== null && planApplicable(preview);

  const submit = async () => {
    if (!file || !preview || !importable) return;
    setBusy('importing');
    setError(null);
    try {
      const receipt = await importTemplateBundle(file, {
        expected_bundle_digest: preview.bundle_digest,
        expected_version: preview.current_version ?? null,
        as_template_id: appliedCopy ?? null,
        note: note.trim() || null,
      }, { devUser });
      toastSuccess(t(receipt.space ? 'admin.bundles.importedSpace' : 'admin.bundles.imported', { name: receipt.name, version: receipt.version }));
      onImported(receipt);
    } catch (cause) {
      setError(asApiError(cause));
      toastApiError(cause);
      setBusy(null);
    }
  };

  return (
    <Modal isOpen onClose={() => { if (busy !== 'importing') onClose(); }} size="lg"
      title={kind === 'space' ? t('admin.bundles.titleSpace') : t('admin.bundles.titleTemplate')}
      footer={(
        <>
          <button type="button" className="btn" disabled={busy === 'importing'} onClick={onClose}>{t('admin.bundles.cancel')}</button>
          <button type="button" className="btn primary" disabled={!importable || busy !== null} onClick={() => void submit()}>
            {busy === 'importing' ? t('admin.bundles.submitting') : t('admin.bundles.submit', { version: preview?.next_version ?? 1 })}
          </button>
        </>
      )}>
      <div className="space-y-4 text-sm">
        <FilePicker file={file} accept=".zip,application/zip" label={t('admin.bundles.pick')} onPick={pick} disabled={busy !== null} />
        {busy === 'reading' ? <p role="status" className="text-xs text-[var(--muted-foreground)]">{t('admin.bundles.reading')}</p> : null}
        {error ? <ApiErrorBanner error={error} /> : null}
        {preview ? (
          <TemplatePlanView key={file?.name} preview={preview} disabled={!file || busy !== null}
            onCheckCopy={(asId) => file && void check(file, asId)} note={note} onNoteChange={setNote} />
        ) : null}
      </div>
    </Modal>
  );
}

type Choice = { include: boolean; action: 'add' | 'overwrite' | 'rename'; renameId: string; bind: string[] };

/** Tool kỹ năng cần mà Template đích chưa binding (lỗi `required_tools[i]` của validate): gợi ý sửa dễ hiểu hơn câu kỹ thuật. */
function missingTools(item: SkillImportItem): string[] {
  return item.issues.flatMap((issue) => {
    const index = /^required_tools\[(\d+)\]$/.exec(issue.path);
    const tool = index ? item.required_tools[Number(index[1])] : undefined;
    return tool ? [tool] : [];
  });
}

function defaultChoice(item: SkillImportItem): Choice {
  return { include: item.status === 'new', action: item.status === 'conflict' ? 'overwrite' : 'add', renameId: '', bind: [] };
}

/** Nhập kỹ năng (Spec 160) vào Template đang mở ở màn Template (`templateId` khi là Template tổ chức sở hữu mà không dùng). */
export function SkillImportDialog({ devUser, templateId, onClose, onImported }: {
  devUser: string;
  templateId?: string;
  onClose: () => void;
  onImported: (receipt: SkillImportReceipt) => void;
}) {
  const { t } = useTranslation();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<SkillImportPreview | null>(null);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState<'reading' | 'importing' | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const pick = async (picked: File) => {
    setFile(picked);
    setBusy('reading');
    setError(null);
    try {
      const view = await previewSkillImport(picked, templateId, { devUser });
      setPreview(view);
      setChoices(Object.fromEntries(view.skills.map((item) => [item.source_id, defaultChoice(item)])));
    } catch (cause) {
      setPreview(null);
      setError(asApiError(cause));
    } finally {
      setBusy(null);
    }
  };

  const existing = useMemo(() => new Set((preview?.skills ?? []).filter((item) => item.status !== 'new').map((item) => item.skill_id)), [preview]);
  const agentOptions: MultiSelectOption<string>[] = (preview?.agents ?? []).map((agent) => ({
    value: agent.agent_id, label: agent.name, sublabel: agent.disabled ? `${agent.agent_id} · ${t('admin.bundles.agentOff')}` : agent.agent_id,
  }));
  const selected = (preview?.skills ?? []).filter((item) => choices[item.source_id]?.include);
  const renameOk = (item: SkillImportItem) => {
    const choice = choices[item.source_id];
    return choice.action !== 'rename' || (SKILL_ID.test(choice.renameId) && !existing.has(choice.renameId) && choice.renameId !== item.skill_id);
  };
  const ready = preview !== null && selected.length > 0 && selected.every(renameOk);
  const update = (id: string, change: Partial<Choice>) => setChoices((current) => ({ ...current, [id]: { ...current[id], ...change } }));

  const submit = async () => {
    if (!file || !preview || !ready) return;
    setBusy('importing');
    setError(null);
    const skills: SkillImportChoice[] = selected.map((item) => {
      const choice = choices[item.source_id];
      const action = item.status === 'new' ? 'add' : choice.action;
      return { source_id: item.source_id, action, skill_id: action === 'rename' ? choice.renameId : null, bind_agents: choice.bind };
    });
    try {
      const receipt = await importSkillBundle(file, {
        expected_bundle_digest: preview.bundle_digest, expected_template_version: preview.template_version,
        template_id: templateId ?? null, note: note.trim() || null, skills,
      }, { devUser });
      toastSuccess(t('admin.bundles.importedSkills', { skills: receipt.skills.join(', '), version: receipt.template_version }));
      onImported(receipt);
    } catch (cause) {
      setError(asApiError(cause));
      toastApiError(cause);
      setBusy(null);
    }
  };

  return (
    <Modal isOpen onClose={() => { if (busy !== 'importing') onClose(); }} size="lg" title={t('admin.bundles.titleSkills')}
      footer={(
        <>
          <button type="button" className="btn" disabled={busy === 'importing'} onClick={onClose}>{t('admin.bundles.cancel')}</button>
          <button type="button" className="btn primary" disabled={!ready || busy !== null} onClick={() => void submit()}>
            {busy === 'importing' ? t('admin.bundles.submitting')
              : selected.length ? t('admin.bundles.submitSkills', { count: selected.length }) : t('admin.bundles.importSkills')}
          </button>
        </>
      )}>
      <div className="space-y-4 text-sm">
        <FilePicker file={file} accept=".zip,.md,application/zip,text/markdown" label={t('admin.bundles.pickSkill')}
          onPick={(picked) => void pick(picked)} disabled={busy !== null} />
        {busy === 'reading' ? <p role="status" className="text-xs text-[var(--muted-foreground)]">{t('admin.bundles.reading')}</p> : null}
        {error ? <ApiErrorBanner error={error} /> : null}
        {preview && busy !== 'reading' ? (
          <>
            <p className="text-xs text-[var(--muted-foreground)]">
              {t('admin.bundles.skillsInto', { name: preview.template_name, version: preview.template_version, next: preview.template_version + 1 })}
            </p>
            {preview.ignored_files.length ? (
              <InlineAlert severity="warning">{t('admin.bundles.ignored', { count: preview.ignored_files.length, files: preview.ignored_files.slice(0, 5).join(', ') })}</InlineAlert>
            ) : null}
            <ul className="space-y-3">
              {preview.skills.map((item) => {
                const choice = choices[item.source_id] ?? defaultChoice(item);
                const selectable = item.status === 'new' || item.status === 'conflict';
                const tone = item.status === 'invalid' ? 'text-[var(--red)]' : item.status === 'conflict' ? 'text-[var(--amber)]'
                  : item.status === 'new' ? 'text-[var(--green)]' : 'text-[var(--muted-foreground)]';
                return (
                  <li key={item.source_id} className="space-y-2 rounded-[var(--radius-md)] border border-[var(--border)] px-3 py-3">
                    <div className="flex flex-wrap items-start gap-2">
                      <label className="flex min-w-0 flex-1 items-start gap-2">
                        <input type="checkbox" className="mt-1" checked={choice.include && selectable} disabled={!selectable || busy !== null}
                          aria-label={t('admin.bundles.choose', { name: item.name })}
                          onChange={(event) => update(item.source_id, { include: event.target.checked })} />
                        <span className="min-w-0">
                          <span className="font-medium">{item.name}</span>{' '}
                          <span className="mono text-xs text-[var(--muted-foreground)]">{item.skill_id}</span>
                          <span className="block text-xs text-[var(--muted-foreground)]">{item.description}</span>
                        </span>
                      </label>
                      <span className={`text-xs font-medium ${tone}`}>{t(`admin.bundles.status.${item.status}`)}</span>
                    </div>
                    <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-[var(--muted-foreground)]">
                      {item.required_tools.length ? <span>{t('admin.bundles.needsTools', { tools: item.required_tools.join(', ') })}</span> : null}
                      {item.files.length ? <span title={item.files.map((f) => f.path).join('\n')}>{t('admin.bundles.fileCount', { count: item.files.length })}</span> : null}
                    </div>
                    {missingTools(item).length ? (
                      <InlineAlert severity="warning">{t('admin.bundles.missingTools', { tools: missingTools(item).join(', ') })}</InlineAlert>
                    ) : null}
                    {item.issues.length ? <Issues title={t('admin.bundles.skillIssues', { count: item.issues.length })} issues={item.issues} /> : null}
                    {item.has_scripts ? <InlineAlert severity="info">{t('admin.bundles.scripts')}</InlineAlert> : null}
                    {item.bound_agents.length && item.status === 'conflict' ? (
                      <p className="text-xs text-[var(--amber)]">{t('admin.bundles.boundAgents', { agents: item.bound_agents.join(', ') })}</p>
                    ) : null}
                    {choice.include && selectable ? (
                      <div className="flex flex-wrap items-end gap-3">
                        {item.status === 'conflict' ? (
                          <div className="flex flex-col gap-1 text-xs">
                            <span>{t('admin.bundles.conflictAction')}</span>
                            <SegmentedSwitch<'overwrite' | 'rename'> label={t('admin.bundles.conflictAction')} value={choice.action === 'rename' ? 'rename' : 'overwrite'}
                              options={[{ value: 'overwrite', label: t('admin.bundles.overwrite') }, { value: 'rename', label: t('admin.bundles.rename') }]}
                              onChange={(value) => update(item.source_id, { action: value })} />
                          </div>
                        ) : null}
                        {item.status === 'conflict' && choice.action === 'rename' ? (
                          <div className="flex min-w-44 flex-col gap-1 text-xs">
                            <label htmlFor={`cai-skill-rename-${item.source_id}`}>{t('admin.bundles.renameId')}</label>
                            <input id={`cai-skill-rename-${item.source_id}`} className="control mono" value={choice.renameId} maxLength={63}
                              placeholder={`${item.skill_id}-2`} aria-invalid={!renameOk(item)}
                              aria-describedby={`cai-skill-rename-hint-${item.source_id}`}
                              onChange={(event) => update(item.source_id, { renameId: event.target.value.trim() })} />
                            {choice.renameId && !renameOk(item) ? (
                              <span id={`cai-skill-rename-hint-${item.source_id}`} className="text-[var(--red)]">{t('admin.bundles.renameInvalid')}</span>
                            ) : null}
                          </div>
                        ) : null}
                        <div className="flex min-w-48 flex-col gap-1 text-xs">
                          <span>{t('admin.bundles.bind')}</span>
                          <MultiSelect<string> options={agentOptions} values={choice.bind} size="sm" placeholder={t('admin.bundles.bindNone')}
                            aria-label={t('admin.bundles.bind')} onChange={(values) => update(item.source_id, { bind: values })} />
                        </div>
                      </div>
                    ) : null}
                    {item.notes.length ? (
                      <Disclosure label={t('admin.bundles.notes')}>
                        <ul className="list-disc space-y-0.5 ps-5 text-xs text-[var(--muted-foreground)]">
                          {item.notes.map((text, index) => <li key={index}>{text}</li>)}
                        </ul>
                      </Disclosure>
                    ) : null}
                    {item.diff ? <Disclosure label={t('admin.bundles.diff')}><CodeView code={item.diff} language="diff" /></Disclosure> : null}
                  </li>
                );
              })}
            </ul>
            <label className="flex flex-col gap-1 text-xs" htmlFor="cai-skill-note">
              {t('admin.bundles.note')}
              <input id="cai-skill-note" className="control w-full" value={note} maxLength={500}
                placeholder={t('admin.bundles.notePlaceholder')} onChange={(event) => setNote(event.target.value)} />
            </label>
          </>
        ) : null}
      </div>
    </Modal>
  );
}

/** Xuất space (Spec 161 Quyết định 8): giá trị slot và người chỉ khi chọn; người không có email. */
export function SpaceExportDialog({ devUser, space, onClose }: { devUser: string; space: SpaceView; onClose: () => void }) {
  const { t } = useTranslation();
  const [slotValues, setSlotValues] = useState(false);
  const [people, setPeople] = useState(false);
  const [busy, setBusy] = useState(false);
  const download = async () => {
    setBusy(true);
    try {
      const file = await downloadSpaceBundle(space.org_id, { slotValues, people }, { devUser });
      toastSuccess(t('admin.bundles.exported', { file }));
      onClose();
    } catch (cause) {
      toastApiError(cause);
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={() => { if (!busy) onClose(); }} size="md" title={t('admin.bundles.titleExportSpace', { name: space.name })}
      footer={(
        <>
          <button type="button" className="btn" disabled={busy} onClick={onClose}>{t('admin.bundles.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void download()}>
            {busy ? t('admin.bundles.exporting') : t('admin.bundles.download')}
          </button>
        </>
      )}>
      <div className="space-y-3 text-sm">
        <p className="text-xs text-[var(--muted-foreground)]">{t('admin.bundles.spaceExportHint')}</p>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={slotValues} onChange={(event) => setSlotValues(event.target.checked)} />
          {t('admin.bundles.slotLabel')}
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={people} onChange={(event) => setPeople(event.target.checked)} />
          {t('admin.bundles.peopleLabel')}
        </label>
      </div>
    </Modal>
  );
}
