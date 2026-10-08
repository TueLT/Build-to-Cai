import React, { useId, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError, createAdminMember, deleteAdminMember, getAdminRoles, updateAdminMember, type MemberView, type RoleView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import { Modal } from '../common/Modal';
import { ChipPicker, fieldClass, inputClass } from './AgentFormParts';

/**
 * Quản trị thành viên từ `/members` (Spec 061 §3): thêm, sửa, gỡ người và chỉnh tuyến báo cáo / người giám sát. Mỗi lần
 * ghi tạo một Template version mới; chỉ người có `role.manage` (và `admin.view` để dò quyền) thấy các nút này.
 */

const SLUG = /^[a-z0-9][a-z0-9-]{0,62}$/;
const toApiError = (cause: unknown) => (cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));

export interface MemberAdmin {
  canManage: boolean;
  /** Template version đang hiện hành, gửi lên làm `expected_template_version`. */
  version: number;
  roles: RoleView[];
  reload: () => void;
}

/** Dò quyền sửa người bằng `GET /admin/roles` (`can_manage`); 403 hay lỗi khác = chỉ xem. Cũng cho version và role. */
export function useMemberAdmin(devUser: string): MemberAdmin {
  const probe = useApiResource((signal) => getAdminRoles({ devUser, signal }), [devUser], undefined, `member-admin:${devUser}`);
  return {
    canManage: probe.data?.can_manage === true, version: probe.data?.template_version ?? 0,
    roles: probe.data?.roles ?? [], reload: probe.reload,
  };
}

const people = (members: Iterable<MemberView>, kind: MemberView['kind'], except?: string) =>
  [...members].filter((member) => member.kind === kind && member.member_id !== except)
    .sort((a, b) => a.display_name.localeCompare(b.display_name));

interface Draft {
  memberId: string; displayName: string; position: string; responsibilities: string; roleIds: string[];
  reportsTo: string; availability: 'available' | 'unavailable'; supervisorId: string;
}

const draftOf = (member: MemberView | null): Draft => ({
  memberId: member?.member_id ?? '', displayName: member?.display_name ?? '', position: member?.position ?? '',
  responsibilities: member?.responsibilities ?? '', roleIds: member?.role_ids ?? [], reportsTo: member?.reports_to ?? '',
  availability: member?.availability === 'unavailable' ? 'unavailable' : 'available', supervisorId: member?.supervisor_ref ?? '',
});

function ErrorLine({ error }: { error: ApiError }) {
  return <div className="mt-2"><ApiErrorBanner error={error} /></div>;
}

/** Thêm người (`member` rỗng) hoặc sửa người/agent đã có. Agent chỉ có agent cha và người giám sát. */
export function MemberFormDialog({ devUser, admin, members, member, onClose, onSaved }: {
  devUser: string; admin: MemberAdmin; members: Map<string, MemberView>; member: MemberView | null; onClose: () => void; onSaved: () => void;
}) {
  const { t } = useTranslation();
  const idPrefix = useId();
  const creating = member === null;
  const isAgent = member?.kind === 'agent';
  const [draft, setDraft] = useState(() => draftOf(member));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const patch = (changes: Partial<Draft>) => setDraft((current) => ({ ...current, ...changes }));
  const reportOptions: DropdownOption<string>[] = [
    { value: '', label: t('members.admin.none') },
    ...people(members.values(), isAgent ? 'agent' : 'user', member?.member_id).map((item) => ({ value: item.member_id, label: item.display_name, sublabel: item.member_id })),
  ];
  const supervisorOptions: DropdownOption<string>[] = people(members.values(), 'user')
    .map((item) => ({ value: item.member_id, label: item.display_name, sublabel: item.member_id }));
  const roleOptions = admin.roles.map((role) => ({ id: role.role_id, name: role.title, description: role.role_id }));
  const idInvalid = creating && !SLUG.test(draft.memberId);
  const invalid = idInvalid || (!isAgent && draft.displayName.trim() === '') || (isAgent && !draft.supervisorId);

  const save = async () => {
    setBusy(true);
    setError(null);
    const expected = { expected_template_version: admin.version };
    try {
      if (creating) {
        await createAdminMember({
          member_id: draft.memberId, display_name: draft.displayName.trim(), role_ids: draft.roleIds,
          reports_to: draft.reportsTo || null, availability: draft.availability, position: draft.position.trim() || null,
          responsibilities: draft.responsibilities.trim() || null, ...expected,
        }, { devUser });
      } else if (isAgent) {
        await updateAdminMember(member.member_id, { reports_to: draft.reportsTo || null, supervisor_id: draft.supervisorId, ...expected }, { devUser });
      } else {
        await updateAdminMember(member.member_id, {
          display_name: draft.displayName.trim(), role_ids: draft.roleIds, reports_to: draft.reportsTo || null,
          availability: draft.availability, position: draft.position, responsibilities: draft.responsibilities, ...expected,
        }, { devUser });
      }
      onSaved();
    } catch (cause) {
      setError(toApiError(cause));
      setBusy(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} size="lg"
      title={creating ? t('members.admin.createTitle') : t('members.admin.editTitle', { name: member.display_name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('members.admin.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy || invalid} onClick={() => void save()}>
            {busy ? t('members.admin.saving') : t('members.admin.save')}
          </button>
        </>
      )}>
      <form className="grid gap-3 text-xs md:grid-cols-2" onSubmit={(event) => { event.preventDefault(); if (!invalid) void save(); }}>
        {creating && (
          <div className={fieldClass}>
            <label htmlFor={`${idPrefix}-id`}>{t('members.admin.memberId')}</label>
            <input id={`${idPrefix}-id`} className={`${inputClass} mono`} value={draft.memberId} autoComplete="off"
              aria-invalid={draft.memberId !== '' && idInvalid ? true : undefined}
              onChange={(event) => patch({ memberId: event.target.value.trim() })} />
            <p className="text-[11px] font-normal text-[var(--muted-foreground)]">{t('members.admin.memberIdHelp')}</p>
          </div>
        )}
        {!isAgent && (
          <>
            <div className={fieldClass}>
              <label htmlFor={`${idPrefix}-name`}>{t('members.admin.displayName')}</label>
              <input id={`${idPrefix}-name`} className={inputClass} value={draft.displayName}
                onChange={(event) => patch({ displayName: event.target.value })} />
            </div>
            <div className={fieldClass}>
              <label htmlFor={`${idPrefix}-position`}>{t('members.admin.position')}</label>
              <input id={`${idPrefix}-position`} className={inputClass} value={draft.position} placeholder={creating ? t('members.admin.positionDefault') : undefined}
                onChange={(event) => patch({ position: event.target.value })} />
            </div>
            <div className="md:col-span-2">
              <ChipPicker label={t('members.admin.roles')} placeholder={t('members.admin.pickRoles')} empty={t('members.admin.noRoles')}
                options={roleOptions} values={draft.roleIds} onChange={(roleIds) => patch({ roleIds })} />
            </div>
            <div className={`${fieldClass} md:col-span-2`}>
              <label htmlFor={`${idPrefix}-resp`}>{t('members.admin.responsibilities')}</label>
              <textarea id={`${idPrefix}-resp`} className={`${inputClass} resize-y`} rows={2} value={draft.responsibilities}
                placeholder={creating ? t('members.admin.responsibilitiesDefault') : undefined}
                onChange={(event) => patch({ responsibilities: event.target.value })} />
            </div>
          </>
        )}
        <div className={fieldClass}>
          <span className="block">{isAgent ? t('members.admin.parentAgent') : t('members.columns.reportsTo')}</span>
          <Dropdown<string> width="full" showCheckmark aria-label={isAgent ? t('members.admin.parentAgent') : t('members.columns.reportsTo')}
            options={reportOptions} value={draft.reportsTo} onChange={(reportsTo) => patch({ reportsTo })} />
        </div>
        {isAgent ? (
          <div className={fieldClass}>
            <span className="block">{t('members.admin.supervisor')}</span>
            <Dropdown<string> width="full" showCheckmark aria-label={t('members.admin.supervisor')} options={supervisorOptions}
              value={draft.supervisorId} onChange={(supervisorId) => patch({ supervisorId })} />
            <p className="text-[11px] font-normal text-[var(--muted-foreground)]">{t('members.admin.supervisorHelp')}</p>
          </div>
        ) : (
          <div className={fieldClass}>
            <span className="block">{t('members.columns.availability')}</span>
            <Dropdown<'available' | 'unavailable'> width="full" showCheckmark aria-label={t('members.columns.availability')}
              options={[{ value: 'available', label: t('common.available') }, { value: 'unavailable', label: t('common.unavailable') }]}
              value={draft.availability} onChange={(availability) => patch({ availability })} />
          </div>
        )}
      </form>
      {error && <ErrorLine error={error} />}
    </Modal>
  );
}

/** Gỡ người khỏi org: xác nhận rồi gọi API; server chặn khi còn giám sát agent, còn người báo cáo hay là người quản trị cuối. */
export function MemberRemoveDialog({ devUser, admin, member, onClose, onDone }: {
  devUser: string; admin: MemberAdmin; member: MemberView; onClose: () => void; onDone: () => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await deleteAdminMember(member.member_id, admin.version, { devUser });
      onDone();
    } catch (cause) {
      setError(toApiError(cause));
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="sm" title={t('members.admin.removeTitle', { name: member.display_name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('members.admin.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void confirm()}>
            {busy ? t('members.admin.saving') : t('members.admin.removeConfirm')}
          </button>
        </>
      )}>
      <p className="text-sm">{t('members.admin.removeBody', { name: member.display_name })}</p>
      {error && <ErrorLine error={error} />}
    </Modal>
  );
}

/**
 * Khung chỉnh sửa dưới sơ đồ tổ chức: chọn một nút thì đổi được "Báo cáo cho" (người: người khác; agent: agent cha) và
 * "Người giám sát" của agent. Mỗi lần lưu là một Template version mới.
 */
export function ChartEditPanel({ devUser, admin, members, memberId, onSaved, embedded = false }: {
  devUser: string; admin: MemberAdmin; members: Map<string, MemberView>; memberId: string | null; onSaved: () => void;
  /** Nằm trong khung của nút đang chọn (trang Thành viên): bỏ viền và tiêu đề riêng. */
  embedded?: boolean;
}) {
  const { t } = useTranslation();
  const member = memberId ? members.get(memberId) ?? null : null;
  const [savedVersion, setSavedVersion] = useState<number | null>(null);
  const [editing, setEditing] = useState<{ id: string; draft: Draft } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const draft = useMemo(() => (member && editing?.id === member.member_id ? editing.draft : member ? draftOf(member) : null),
    [member, editing]);
  if (!member || !draft) {
    return <p className="rounded-lg border border-dashed border-[var(--border)] p-3 text-xs text-[var(--muted-foreground)]">{t('members.admin.chartPick')}</p>;
  }
  const isAgent = member.kind === 'agent';
  const patch = (changes: Partial<Draft>) => { setSavedVersion(null); setEditing({ id: member.member_id, draft: { ...draft, ...changes } }); };
  const dirty = draft.reportsTo !== (member.reports_to ?? '') || (isAgent && draft.supervisorId !== (member.supervisor_ref ?? ''));
  const reportOptions: DropdownOption<string>[] = [
    { value: '', label: t('members.admin.none') },
    ...people(members.values(), isAgent ? 'agent' : 'user', member.member_id).map((item) => ({ value: item.member_id, label: item.display_name, sublabel: item.member_id })),
  ];
  const supervisorOptions: DropdownOption<string>[] = people(members.values(), 'user')
    .map((item) => ({ value: item.member_id, label: item.display_name, sublabel: item.member_id }));
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const receipt = await updateAdminMember(member.member_id, {
        reports_to: draft.reportsTo || null, ...(isAgent ? { supervisor_id: draft.supervisorId } : {}),
        expected_template_version: admin.version,
      }, { devUser });
      setSavedVersion(receipt.template_version);
      setEditing(null);
      admin.reload();
      onSaved();
    } catch (cause) {
      setError(toApiError(cause));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-label={t('members.admin.chartEditTitle', { name: member.display_name })}
      className={embedded ? 'space-y-3 border-t border-[var(--border)] pt-3' : 'space-y-3 rounded-xl border border-[var(--border)] p-3'}>
      {!embedded && <h3 className="text-sm font-semibold">{t('members.admin.chartEditTitle', { name: member.display_name })}</h3>}
      <div className="grid gap-3 text-xs md:grid-cols-2">
        <div className={fieldClass}>
          <span className="block">{isAgent ? t('members.admin.parentAgent') : t('members.columns.reportsTo')}</span>
          <Dropdown<string> width="full" showCheckmark aria-label={isAgent ? t('members.admin.parentAgent') : t('members.columns.reportsTo')}
            options={reportOptions} value={draft.reportsTo} onChange={(reportsTo) => patch({ reportsTo })} />
        </div>
        {isAgent && (
          <div className={fieldClass}>
            <span className="block">{t('members.admin.supervisor')}</span>
            <Dropdown<string> width="full" showCheckmark aria-label={t('members.admin.supervisor')} options={supervisorOptions}
              value={draft.supervisorId} onChange={(supervisorId) => patch({ supervisorId })} />
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="btn primary" disabled={!dirty || busy || (isAgent && !draft.supervisorId)} onClick={() => void save()}>
          {busy ? t('members.admin.saving') : t('members.admin.save')}
        </button>
        <button type="button" className="btn" disabled={!dirty || busy} onClick={() => setEditing(null)}>{t('members.admin.revert')}</button>
        {savedVersion !== null && <span role="status" className="text-xs text-[var(--muted-foreground)]">{t('members.admin.saved', { version: savedVersion })}</span>}
      </div>
      {error && <ApiErrorBanner error={error} />}
    </section>
  );
}
