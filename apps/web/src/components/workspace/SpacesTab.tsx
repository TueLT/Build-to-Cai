import React, { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  asApiError,
  getSpaces,
  openSpace,
  putSpaceMembers,
  refreshSpaceCorpora,
  updateSpace,
  type ApiError,
  type BundleSpacePrefill,
  type SpaceCorpusView,
  type SpaceMemberInput,
  type SpaceTemplateOption,
  type SpaceView,
  type SpacesView,
  type TemplateImportReceipt,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { formatDateTime } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import { LoadingRegion, SkeletonTable } from '../common/Loading';
import { Modal } from '../common/Modal';
import { toastApiError, toastSuccess, toastWarning } from '../common/Toaster';
import { SpaceExportDialog, TemplateImportDialog } from './BundleDialogs';
import { useTemplateVersionUpdates } from './templateVersionSync';

const CARD = 'rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden';
const TH = 'text-left font-medium text-xs whitespace-nowrap text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]';
const TD = 'py-2.5 px-3 align-middle';

/** Giá trị điền sẵn form Mở space từ gói space vừa nhập (Spec 161 Quyết định 9). */
type Prefill = BundleSpacePrefill & { template_id: string; version: number };

type Form =
  | { kind: 'open'; prefill?: Prefill }
  | { kind: 'members'; space: SpaceView };

type Translate = ReturnType<typeof useTranslation>['t'];

/** Gợi ý sửa của một mã lỗi nạp corpus (Spec 093): câu theo ngôn ngữ đang dùng, mã lạ thì dùng câu của server. */
export function corpusHint(t: Translate, code: string | null | undefined, fallback?: string | null): string | null {
  const text = code ? t(`admin.corpusHints.${code}`, { defaultValue: '' }) : '';
  return text || fallback || null;
}

/** Ô "Tài liệu" (Spec 093 §1): số corpus Drive sẵn sàng, "Đang nạp…" khi chưa thử, hoặc số chưa nạp kèm gợi ý sửa. */
function DocumentsCell({ space }: { space: SpaceView }) {
  const { t } = useTranslation();
  const corpora: SpaceCorpusView[] = space.corpora ?? [];
  if (corpora.length === 0) return <span className="text-[var(--muted-foreground)]">—</span>;
  const pending = corpora.filter((item) => item.status !== 'ready');
  const ready = corpora.length - pending.length;
  const label = t('admin.spaces.docsLabel', { name: space.name, ready, total: corpora.length });
  if (pending.length === 0) {
    return <span className="text-[var(--green)]" aria-label={label}>{t('admin.spaces.docsReady', { ready, total: corpora.length })}</span>;
  }
  if (pending.every((item) => !item.attempted)) {
    return <span className="text-[var(--muted-foreground)]" aria-label={label}>{t('admin.spaces.docsLoading')}</span>;
  }
  // Lỗi gần nhất (theo lần thử) quyết định gợi ý.
  const latest = pending.filter((item) => item.last_error)
    .sort((a, b) => String(b.last_error?.at ?? '').localeCompare(String(a.last_error?.at ?? '')))[0]?.last_error;
  const hint = corpusHint(t, latest?.code, latest?.hint);
  return (
    <div aria-label={label} className="min-w-44 max-w-64">
      <div className="whitespace-nowrap text-[var(--amber)]">
        {t('admin.spaces.docsReady', { ready, total: corpora.length })} · {t('admin.spaces.docsPending', { count: pending.length })}
      </div>
      {hint && <div className="whitespace-normal text-xs text-[var(--muted-foreground)]">{hint}</div>}
    </div>
  );
}

/**
 * Tab Spaces (Spec 087 §6): admin org gốc mở org con (space) từ một version Template của org, điền slot, chọn người của
 * org và role của họ trong space; nâng version, đổi người, tắt/bật space. Chỉ có cấu hình và số đếm: admin không là thành
 * viên của space nên không đọc được nội dung trong đó. Người quản lý space không thêm được vào space (Q2).
 */
export function SpacesTab({ devUser, openFor }: {
  devUser: string;
  /** Mở sẵn form Mở space với Template + version này (nút "Mở space" ở thư viện, Spec 162), khi danh sách đã có nó. */
  openFor?: { template_id: string; version: number };
}) {
  const { t } = useTranslation();
  const data = useApiResource((signal) => getSpaces({ devUser, signal }), [devUser], undefined, `admin:spaces:${devUser}`);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  // Nhập/xuất space (Spec 161): hộp thoại nhập, space đang xuất, và gói vừa nhập chờ danh sách Template có nó để mở form.
  const [importing, setImporting] = useState(false);
  const [exporting, setExporting] = useState<SpaceView | null>(null);
  const [pending, setPending] = useState<Prefill | null>(
    () => (openFor ? { ...openFor, name: '', slot_values: {}, members: [] } : null));
  // Tab Role & quyền / Template vừa lưu version mới (vd vừa thêm `space.manage`, hoặc định nghĩa mới để nâng space): đọc lại.
  useTemplateVersionUpdates('spaces', () => data.reload());
  useEffect(() => {
    const option = pending && data.data?.templates.find((item) => item.template_id === pending.template_id);
    if (!pending || !option?.versions.includes(pending.version)) return;
    setPending(null);
    setForm({ kind: 'open', prefill: pending });
  }, [pending, data.data]);

  const imported = (receipt: TemplateImportReceipt) => {
    setImporting(false);
    if (receipt.space) setPending({ ...receipt.space, template_id: receipt.template_id, version: receipt.version });
    data.reload();
  };

  const patch = async (space: SpaceView, body: Parameters<typeof updateSpace>[1], done: string) => {
    setBusy(space.org_id);
    try {
      await updateSpace(space.org_id, body, { devUser });
      toastSuccess(done);
      data.reload();
    } catch (cause) {
      toastApiError(cause);
    } finally {
      setBusy(null);
    }
  };

  const refreshCorpora = async (space: SpaceView) => {
    setBusy(space.org_id);
    try {
      const { items } = await refreshSpaceCorpora(space.org_id, { devUser });
      const failed = items.filter((item) => !item.ok);
      if (items.length === 0) toastSuccess(t('admin.spaces.corporaNone'));
      else if (failed.length === 0) toastSuccess(t('admin.spaces.corporaRefreshed', { ok: items.length, total: items.length, name: space.name }));
      else toastWarning(t('admin.spaces.corporaFailed', {
        failed: failed.length, total: items.length, name: space.name,
        codes: [...new Set(failed.map((item) => item.error_code ?? 'error'))].join(', '),
      }));
      data.reload();
    } catch (cause) {
      toastApiError(cause);
    } finally {
      setBusy(null);
    }
  };

  if (data.error?.kind === 'forbidden') {
    // Thiếu `space.manage`, hoặc đang ở trong một space (space không mở space): ghi rõ thay cho băng lỗi đỏ.
    const nested = data.error.message.includes('space_requires_root_org');
    return (
      <section className={CARD} aria-label={t('admin.spaces.title')}>
        <p className="px-4 py-3 text-sm text-[var(--muted-foreground)]">{t(nested ? 'admin.spaces.nested' : 'admin.spaces.noPermission')}</p>
      </section>
    );
  }
  if (data.error) return <ApiErrorBanner error={data.error} onRetry={data.reload} />;
  if (!data.data) return <LoadingRegion loading label={t('admin.loading')} skeleton={<SkeletonTable columns={7} />} />;
  const view = data.data;
  const templateName = (id: string) => view.templates.find((item) => item.template_id === id)?.name ?? id;
  return (
    <section className={CARD} aria-label={t('admin.spaces.title')}>
      <header className="flex flex-wrap items-center gap-3 px-4 py-3">
        <h2 className="mr-auto text-sm font-semibold">{t('admin.spaces.title')}</h2>
        <button type="button" className="btn" onClick={() => setImporting(true)}>{t('admin.bundles.importSpace')}</button>
        <button type="button" className="btn primary" disabled={view.templates.length === 0}
          onClick={() => setForm({ kind: 'open' })}>{t('admin.spaces.open')}</button>
      </header>
      <p className="px-4 pb-3 text-xs text-[var(--muted-foreground)]">{t('admin.spaces.hint')}</p>
      {view.items.length === 0 ? (
        <p className="px-4 pb-4 text-sm text-[var(--muted-foreground)]">{t('admin.spaces.empty')}</p>
      ) : (
        <div className="table-scroll overflow-x-auto" tabIndex={0}>
          <table className="w-full text-sm">
            <thead>
              <tr>
                {['name', 'template', 'members', 'documents', 'activity', 'status', 'actions'].map((key) => (
                  <th key={key} className={TH}>{t(`admin.spaces.columns.${key}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {view.items.map((space) => (
                <tr key={space.org_id} className="border-b border-[var(--border)] last:border-b-0">
                  <td className={TD}>
                    <div className="font-medium">{space.name}</div>
                    <div className="mono whitespace-nowrap text-xs text-[var(--muted-foreground)]">{space.org_id}</div>
                  </td>
                  <td className={TD}>
                    <div>{templateName(space.template_id)} <span className="text-[var(--muted-foreground)]">v{space.version}</span></div>
                    {Object.keys(space.slot_values).length > 0 && (
                      <div className="text-xs text-[var(--muted-foreground)]">
                        {Object.entries(space.slot_values).map(([name, value]) => `${name}: ${value}`).join(' · ')}
                      </div>
                    )}
                    {space.version < space.latest_version && (
                      <button type="button" className="btn ghost mt-1 !px-2 !py-0.5 text-xs" disabled={busy === space.org_id}
                        onClick={() => void patch(space, { version: space.latest_version, expected_template_version: space.template_version ?? 1 },
                          t('admin.spaces.upgraded', { version: space.latest_version }))}>
                        {t('admin.spaces.upgrade', { version: space.latest_version })}
                      </button>
                    )}
                  </td>
                  <td className={`${TD} min-w-[10rem]`}>
                    {space.members.length === 0 ? '—' : space.members.map((member) => member.display_name).join(', ')}
                    {space.disabled_agents.length > 0 && (
                      <div className="text-xs text-[var(--amber)]">{t('admin.spaces.disabledAgents', { count: space.disabled_agents.length })}</div>
                    )}
                  </td>
                  <td className={`${TD} text-xs`}>
                    <DocumentsCell space={space} />
                  </td>
                  <td className={`${TD} whitespace-nowrap text-xs text-[var(--muted-foreground)]`}>
                    <div>{t('admin.spaces.counts', { requests: space.request_count, runs: space.run_count })}</div>
                    <div>{space.last_activity_at ? formatDateTime(space.last_activity_at) : t('admin.spaces.noActivity')}</div>
                  </td>
                  <td className={`${TD} whitespace-nowrap`}>
                    <span className={space.status === 'active' ? 'text-[var(--green)]' : 'text-[var(--muted-foreground)]'}>
                      {t(`admin.spaces.status.${space.status}`)}
                    </span>
                  </td>
                  {/* Bốn nút xuống hai hàng thay vì một hàng dài: cột Người không bị ép còn một chữ mỗi dòng ở 1280 px. */}
                  <td className={TD}>
                    <div className="flex min-w-[8rem] max-w-[13rem] flex-wrap gap-x-1 whitespace-nowrap">
                      <button type="button" className="btn ghost !px-2 !py-1 text-xs" disabled={busy === space.org_id}
                        onClick={() => setForm({ kind: 'members', space })}>{t('admin.spaces.editMembers')}</button>
                      <button type="button" className="btn ghost !px-2 !py-1 text-xs" disabled={busy === space.org_id}
                        onClick={() => setExporting(space)}>{t('admin.bundles.export')}</button>
                      <button type="button" className="btn ghost !px-2 !py-1 text-xs" disabled={busy === space.org_id || space.status !== 'active'}
                        onClick={() => void refreshCorpora(space)}>{t('admin.spaces.refreshCorpora')}</button>
                      <button type="button" className="btn ghost !px-2 !py-1 text-xs" disabled={busy === space.org_id}
                        onClick={() => void patch(space, {
                          status: space.status === 'active' ? 'disabled' : 'active',
                          expected_template_version: space.template_version ?? 1,
                        }, t(space.status === 'active' ? 'admin.spaces.disabled' : 'admin.spaces.enabled'))}>
                        {t(space.status === 'active' ? 'admin.spaces.disable' : 'admin.spaces.enable')}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {form && (
        <SpaceForm devUser={devUser} view={view} form={form} onClose={() => setForm(null)}
          onSaved={(message) => { setForm(null); toastSuccess(message); data.reload(); }} />
      )}
      {importing && <TemplateImportDialog devUser={devUser} kind="space" onClose={() => setImporting(false)} onImported={imported} />}
      {exporting && <SpaceExportDialog devUser={devUser} space={exporting} onClose={() => setExporting(null)} />}
    </section>
  );
}

function SpaceForm({ devUser, view, form, onClose, onSaved }: {
  devUser: string;
  view: SpacesView;
  form: Form;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const { t } = useTranslation();
  const space = form.kind === 'members' ? form.space : null;
  const prefill = form.kind === 'open' ? form.prefill : undefined;
  const [name, setName] = useState(prefill?.name ?? '');
  const [templateId, setTemplateId] = useState(prefill?.template_id ?? space?.template_id ?? view.templates[0]?.template_id ?? '');
  const template: SpaceTemplateOption | undefined = view.templates.find((item) => item.template_id === templateId);
  const [version, setVersion] = useState<number | null>(prefill?.version ?? null);
  const [slots, setSlots] = useState<Record<string, string>>(prefill?.slot_values ?? {});
  // Người từ gói: chỉ người có trong tổ chức (match ok, không bị chặn), role chỉ giữ những role Template này có.
  const [members, setMembers] = useState<Record<string, string[]>>(() => {
    if (prefill) {
      const roleIds = new Set((template?.roles ?? []).map((role) => role.role_id));
      const allowed = new Set(view.people.filter((person) => !person.blocked).map((person) => person.principal_id));
      return Object.fromEntries(prefill.members.filter((member) => member.match === 'ok' && allowed.has(member.principal_id))
        .map((member) => [member.principal_id, member.role_ids.filter((role) => roleIds.has(role))]));
    }
    return Object.fromEntries((space?.members ?? []).map((member) => [member.principal_id, member.role_ids]));
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const roles = template?.roles ?? [];
  const missingSlots = form.kind === 'open'
    ? (template?.slots ?? []).filter((slot) => slot.required && !slots[slot.name]?.trim()).map((slot) => slot.name) : [];
  const valid = form.kind === 'members' || (name.trim() !== '' && template !== undefined && missingSlots.length === 0);
  const memberInput: SpaceMemberInput[] = useMemo(() => Object.entries(members)
    .map(([member_id, role_ids]) => ({ member_id, role_ids })), [members]);

  const toggleMember = (id: string) => setMembers((current) => {
    const next = { ...current };
    if (id in next) delete next[id];
    else next[id] = [];
    return next;
  });
  const toggleRole = (id: string, role: string) => setMembers((current) => {
    const held = current[id] ?? [];
    return { ...current, [id]: held.includes(role) ? held.filter((item) => item !== role) : [...held, role] };
  });

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      if (form.kind === 'open') {
        const values = Object.fromEntries(Object.entries(slots).map(([key, value]) => [key, value.trim()]).filter(([, value]) => value));
        const receipt = await openSpace({
          name: name.trim(), template_id: templateId, version: version ?? undefined, slot_values: values, members: memberInput,
        }, { devUser });
        onSaved(receipt.disabled_agents.length
          ? t('admin.spaces.openedWithOff', { name: name.trim(), count: receipt.disabled_agents.length })
          : t('admin.spaces.opened', { name: name.trim() }));
      } else if (space) {
        await putSpaceMembers(space.org_id, memberInput, space.template_version ?? 1, { devUser });
        onSaved(t('admin.spaces.membersSaved', { name: space.name }));
      }
    } catch (cause) {
      setError(asApiError(cause));
      setBusy(false);
    }
  };

  // Id dưới tên: Template nhập thành bản sao có thể trùng tên với bản gốc.
  const templateOptions: DropdownOption<string>[] = view.templates.map((item) => ({
    value: item.template_id, label: item.name, sublabel: item.template_id, triggerLabel: item.name,
  }));
  const versionOptions: DropdownOption<string>[] = (template?.versions ?? []).map((item) => ({
    value: String(item), label: item === template?.latest_version ? t('admin.spaces.latest', { version: item }) : `v${item}`,
  }));
  const input = 'control w-full';
  return (
    <Modal isOpen onClose={onClose} size="lg"
      title={form.kind === 'open' ? t('admin.spaces.formOpen') : t('admin.spaces.formMembers', { name: space?.name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('admin.spaces.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy || !valid} onClick={() => void save()}>
            {busy ? t('admin.spaces.saving') : form.kind === 'open' ? t('admin.spaces.submitOpen') : t('admin.spaces.save')}
          </button>
        </>
      )}>
      <div className="space-y-4 text-sm">
        {error && <ApiErrorBanner error={error} />}
        {form.kind === 'open' && (
          <>
            <label className="flex flex-col gap-1 text-xs" htmlFor="cai-space-name">
              {t('admin.spaces.name')}
              <input id="cai-space-name" className={input} value={name} maxLength={120} placeholder={t('admin.spaces.namePlaceholder')}
                onChange={(event) => setName(event.target.value)} />
            </label>
            <div className="grid gap-3 md:grid-cols-2">
              <div className="flex flex-col gap-1 text-xs">
                {t('admin.spaces.template')}
                <Dropdown<string> options={templateOptions} value={templateId} aria-label={t('admin.spaces.template')}
                  onChange={(value) => { setTemplateId(value); setVersion(null); setMembers({}); setSlots({}); }} />
              </div>
              <div className="flex flex-col gap-1 text-xs">
                {t('admin.spaces.version')}
                <Dropdown<string> options={versionOptions} value={String(version ?? template?.latest_version ?? '')}
                  aria-label={t('admin.spaces.version')} onChange={(value) => setVersion(Number(value))} />
              </div>
            </div>
            {(template?.slots ?? []).length > 0 && (
              <fieldset className="space-y-2">
                <legend className="text-xs font-medium">{t('admin.spaces.slots')}</legend>
                {template?.slots.map((slot) => (
                  <label key={slot.name} className="flex flex-col gap-1 text-xs" htmlFor={`cai-space-slot-${slot.name}`}>
                    <span>
                      <span className="mono">{slot.name}</span>
                      {slot.required ? <span className="text-[var(--red)]"> *</span> : null}
                      <span className="text-[var(--muted-foreground)]"> · {t(`admin.spaces.slotType.${slot.type}`)}</span>
                    </span>
                    <input id={`cai-space-slot-${slot.name}`} className={`${input} mono`} value={slots[slot.name] ?? ''}
                      placeholder={slot.description || undefined}
                      onChange={(event) => setSlots((current) => ({ ...current, [slot.name]: event.target.value }))} />
                  </label>
                ))}
              </fieldset>
            )}
          </>
        )}
        <fieldset className="space-y-2">
          <legend className="text-xs font-medium">{t('admin.spaces.people')}</legend>
          <p className="text-xs text-[var(--muted-foreground)]">{t('admin.spaces.peopleHint')}</p>
          <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]">
            {view.people.map((person) => {
              const chosen = person.principal_id in members;
              return (
                <li key={person.principal_id} className="flex flex-wrap items-center gap-2 px-3 py-2">
                  <label className={`flex min-w-44 items-center gap-2 ${person.blocked ? 'text-[var(--muted-foreground)]' : ''}`}>
                    <input type="checkbox" checked={chosen} disabled={person.blocked}
                      onChange={() => toggleMember(person.principal_id)} />
                    <span>{person.display_name}</span>
                  </label>
                  {person.blocked ? (
                    <span className="text-xs text-[var(--muted-foreground)]">{t('admin.spaces.blocked')}</span>
                  ) : chosen ? (
                    <span className="flex flex-wrap gap-1" role="group" aria-label={t('admin.spaces.rolesOf', { name: person.display_name })}>
                      {roles.map((role) => {
                        const held = members[person.principal_id]?.includes(role.role_id) ?? false;
                        return (
                          <button key={role.role_id} type="button" aria-pressed={held}
                            className={`rounded-full border px-2 py-0.5 text-xs ${held
                              ? 'border-[var(--foreground)] bg-[var(--foreground)] text-[var(--background)]'
                              : 'border-[var(--border)] text-[var(--muted-foreground)] hover:border-[var(--foreground)]'}`}
                            onClick={() => toggleRole(person.principal_id, role.role_id)}>
                            {role.title}
                          </button>
                        );
                      })}
                    </span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </fieldset>
      </div>
    </Modal>
  );
}
