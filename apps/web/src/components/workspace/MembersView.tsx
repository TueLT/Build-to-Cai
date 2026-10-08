import React, { useId, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError,
  deleteMemberGoogleIdentity,
  getCurrentTemplate,
  listMembers,
  setMemberGoogleIdentity,
  type MemberView,
  type TemplateSummaryView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import { LoadingRegion, SkeletonTable } from '../common/Loading';
import { Modal } from '../common/Modal';
import { TabPanel } from '../common/TabPanel';
import { inputClass } from './AgentFormParts';
import { ChartEditPanel, MemberFormDialog, MemberRemoveDialog, useMemberAdmin } from './MemberAdminParts';
import { HierarchyTree, type HierarchyNode } from './HierarchyTree';
import { RefName } from './identityDisplay';
import { TemplateCatalog } from './TemplateCatalog';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Lỗi sửa/gỡ liên kết ở dạng người dùng hiểu (409 trùng email, 403 thiếu quyền, 422 email sai); còn lại banner chung. */
function GoogleIdentityError({ error }: { error: ApiError }) {
  const { t } = useTranslation();
  const known = error.kind === 'conflict' ? 'conflict' : error.kind === 'forbidden' ? 'forbidden'
    : error.kind === 'validation' ? 'invalid' : null;
  if (!known) return <ApiErrorBanner error={error} />;
  return <p role="alert" className="mt-2 text-xs text-[var(--red)]">{t(`members.google.errors.${known}`)}</p>;
}

/** Ô "Tài khoản Google": email + trạng thái; người có `role.manage` thấy nút sửa/gỡ. */
function GoogleIdentityCell({ member, canManage, onEdit, onUnlink }: {
  member: MemberView; canManage: boolean; onEdit: () => void; onUnlink: () => void;
}) {
  const { t } = useTranslation();
  if (member.kind !== 'user') return <span className="text-[var(--muted-foreground)]">—</span>;
  const email = member.google_email ?? null;
  const action = 'text-xs text-[var(--muted-foreground)] underline decoration-[var(--border)] underline-offset-2 hover:text-[var(--foreground)]';
  return (
    <div className="space-y-1" onClick={(event) => event.stopPropagation()}>
      {email ? (
        <>
          <div className="break-all">{email}</div>
          <span className={`badge ${member.google_linked ? 'green' : 'amber'}`}>
            {t(member.google_linked ? 'members.google.linked' : 'members.google.neverSignedIn')}
          </span>
        </>
      ) : <span className="text-[var(--muted-foreground)]">—</span>}
      {canManage && (
        <div className="flex flex-wrap gap-x-3">
          <button type="button" className={action} onClick={onEdit}
            aria-label={t(email ? 'members.google.editLabel' : 'members.google.addLabel', { name: member.display_name })}>
            {t(email ? 'members.google.edit' : 'members.google.add')}
          </button>
          {email && (
            <button type="button" className={action} onClick={onUnlink}
              aria-label={t('members.google.unlinkLabel', { name: member.display_name })}>
              {t('members.google.unlink')}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function GoogleIdentityEditDialog({ devUser, member, onClose, onSaved }: {
  devUser: string; member: MemberView; onClose: () => void; onSaved: () => void;
}) {
  const { t } = useTranslation();
  const inputId = useId();
  const [email, setEmail] = useState(member.google_email ?? '');
  const [invalid, setInvalid] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const save = async () => {
    const value = email.trim();
    if (!EMAIL_PATTERN.test(value)) { setInvalid(true); return; }
    setInvalid(false);
    setBusy(true);
    setError(null);
    try {
      await setMemberGoogleIdentity(member.member_id, { email: value }, { devUser });
      onSaved();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="sm" title={t('members.google.editTitle', { name: member.display_name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('members.google.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void save()}>
            {t('members.google.save')}
          </button>
        </>
      )}>
      <form className="space-y-2 text-sm" onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <label htmlFor={inputId} className="block text-xs font-medium">{t('members.google.emailLabel')}</label>
        <input id={inputId} type="email" autoComplete="off" className={inputClass} value={email}
          aria-invalid={invalid || undefined} placeholder="name@example.test"
          onChange={(event) => { setEmail(event.target.value); setInvalid(false); }} />
        <p className="text-xs text-[var(--muted-foreground)]">{t('members.google.editHelp')}</p>
        {invalid && <p role="alert" className="text-xs text-[var(--red)]">{t('members.google.errors.invalid')}</p>}
      </form>
      {error && <GoogleIdentityError error={error} />}
    </Modal>
  );
}

function GoogleIdentityUnlinkDialog({ devUser, member, onClose, onDone }: {
  devUser: string; member: MemberView; onClose: () => void; onDone: () => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await deleteMemberGoogleIdentity(member.member_id, { devUser });
      onDone();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="sm" title={t('members.google.unlinkTitle', { name: member.display_name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('members.google.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void confirm()}>
            {t('members.google.confirmUnlink')}
          </button>
        </>
      )}>
      <p className="text-sm">{t('members.google.unlinkBody', { email: member.google_email ?? '—', name: member.display_name })}</p>
      {error && <GoogleIdentityError error={error} />}
    </Modal>
  );
}

type Tab = 'directory' | 'chart' | 'template';
type KindFilter = 'all' | MemberView['kind'];

interface MembersViewProps {
  devUser: string;
  selectedMemberId: string | null;
  onSelectMember: (memberId: string) => void;
}

/**
 * Nút sơ đồ tổ chức từ danh bạ thật: cha = `reports_to`; agent không báo cáo cho ai được gắn dưới
 * người giám sát (`supervisor_ref`) để cả đội nằm trên một cây.
 */
export function orgChartNodes(members: MemberView[], labels: { user: string; agent: string; unavailable: string }): HierarchyNode[] {
  return members.map((member) => ({
    id: member.member_id,
    name: member.display_name,
    subtitle: member.position || member.member_id,
    parent: member.reports_to ?? (member.kind === 'agent' ? member.supervisor_ref ?? null : null),
    kind: member.kind,
    footer: [member.kind === 'agent' ? labels.agent : labels.user, ...member.role_ids,
      ...(member.availability === 'unavailable' ? [labels.unavailable] : [])].join(' · '),
    muted: member.availability === 'unavailable',
  }));
}

function DirectoryTab({ devUser, onSelectMember, selectedMemberId }: MembersViewProps) {
  const { t } = useTranslation();
  const { members: all, reload: reloadDirectory } = useDirectory();
  const admin = useMemberAdmin(devUser);
  const canManageGoogle = admin.canManage;
  const [editing, setEditing] = useState<MemberView | null>(null);
  const [unlinking, setUnlinking] = useState<MemberView | null>(null);
  // Spec 061: thêm/sửa/gỡ thành viên. `memberForm` = null (đóng), 'create' hoặc người/agent đang sửa.
  const [memberForm, setMemberForm] = useState<MemberView | 'create' | null>(null);
  const [removing, setRemoving] = useState<MemberView | null>(null);
  const [kind, setKind] = useState<KindFilter>('all');
  const [role, setRole] = useState('all');
  // Lọc kind/role do API làm (GET /members?kind=&role=).
  const page = useApiResource(
    (signal) => listMembers({ devUser, signal, kind: kind === 'all' ? undefined : kind, role: role === 'all' ? undefined : role }),
    [devUser, kind, role], undefined, `members:${devUser}:${kind}:${role}`
  );
  const roles = useMemo(() => [...new Set([...all.values()].flatMap((member) => member.role_ids))].sort(), [all]);
  const kindOptions: DropdownOption<KindFilter>[] = [
    { value: 'all', label: t('common.all') },
    { value: 'user', label: t('common.user') },
    { value: 'agent', label: t('common.agent') },
  ];
  const roleOptions: DropdownOption<string>[] = [{ value: 'all', label: t('members.allRoles') },
    ...roles.map((item) => ({ value: item, label: item }))];
  const items = page.data?.items ?? [];
  const identityChanged = () => {
    setEditing(null);
    setUnlinking(null);
    page.reload();
    reloadDirectory();
  };
  const membersChanged = () => {
    setMemberForm(null);
    setRemoving(null);
    admin.reload();
    page.reload();
    reloadDirectory();
  };
  const th ='text-left font-semibold text-xs uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]';

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2.5">
        <Dropdown<KindFilter> options={kindOptions} value={kind} onChange={setKind} showCheckmark aria-label={t('members.kindFilter')} />
        <Dropdown<string> options={roleOptions} value={role} onChange={setRole} showCheckmark aria-label={t('members.roleFilter')} />
        {admin.canManage && (
          <button type="button" className="btn primary ml-auto" onClick={() => setMemberForm('create')}>
            {t('members.admin.add')}
          </button>
        )}
      </div>
      {page.error && <ApiErrorBanner error={page.error} onRetry={page.reload} />}
      {!page.error && (
        <LoadingRegion loading={page.loading} label={t('members.loading')}
          skeleton={<SkeletonTable columns={admin.canManage ? 8 : 7} />}>
        <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-xs border-collapse">
              <thead>
                <tr className="bg-[var(--sidebar)]">
                  <th className={`${th} pl-4`}>{t('members.columns.name')}</th>
                  <th className={th}>{t('members.columns.kind')}</th>
                  <th className={th}>{t('members.columns.position')}</th>
                  <th className={th}>{t('members.columns.roles')}</th>
                  <th className={th}>{t('members.columns.reportsTo')}</th>
                  <th className={th}>{t('members.columns.google')}</th>
                  <th className={`${th} ${admin.canManage ? '' : 'pr-4'}`}>{t('members.columns.availability')}</th>
                  {admin.canManage && <th className={`${th} pr-4`}>{t('members.admin.actions')}</th>}
                </tr>
              </thead>
              <tbody>
                {items.map((member) => (
                  <tr key={member.member_id} onClick={() => onSelectMember(member.member_id)}
                    aria-selected={selectedMemberId === member.member_id}
                    className={`border-b border-[var(--border)] last:border-b-0 hover:bg-[var(--secondary)]/60 cursor-pointer ${
                      selectedMemberId === member.member_id ? 'bg-[var(--secondary)]/60' : ''}`}>
                    <td className="py-2.5 pl-4 pr-3">
                      <button type="button" className="text-left font-semibold hover:text-[var(--blue)]"
                        onClick={(event) => { event.stopPropagation(); onSelectMember(member.member_id); }}>
                        {member.display_name}
                      </button>
                      <div className="font-mono text-xs text-[var(--muted-foreground)]">{member.member_id}</div>
                    </td>
                    <td className="py-2.5 px-3">
                      <span className={`badge ${member.kind === 'user' ? 'blue' : 'purple'}`}>{t(member.kind === 'user' ? 'common.user' : 'common.agent')}</span>
                    </td>
                    <td className="py-2.5 px-3">{member.position}</td>
                    <td className="py-2.5 px-3"><span className="flex flex-wrap gap-1">{member.role_ids.map((item) => <span key={item} className="badge mono">{item}</span>)}</span></td>
                    <td className="py-2.5 px-3 max-w-[180px]">{member.reports_to ? <RefName refId={member.reports_to} /> : t('common.none')}</td>
                    <td className="py-2.5 px-3 max-w-[220px]" data-testid="google-identity">
                      <GoogleIdentityCell member={member} canManage={canManageGoogle}
                        onEdit={() => setEditing(member)} onUnlink={() => setUnlinking(member)} />
                    </td>
                    <td className={`py-2.5 pl-3 ${admin.canManage ? '' : 'pr-4'}`}>
                      <span className={`badge ${member.availability === 'available' ? 'green' : ''}`}>
                        {t(member.availability === 'available' ? 'common.available' : 'common.unavailable')}
                      </span>
                    </td>
                    {admin.canManage && (
                      <td className="py-2.5 pl-3 pr-4" onClick={(event) => event.stopPropagation()}>
                        <div className="flex flex-wrap gap-x-3">
                          <button type="button" className="text-[11px] text-[var(--muted-foreground)] underline decoration-[var(--border)] underline-offset-2 hover:text-[var(--foreground)]"
                            aria-label={t('members.admin.editLabel', { name: member.display_name })} onClick={() => setMemberForm(member)}>
                            {t('members.admin.edit')}
                          </button>
                          {member.kind === 'user' && (
                            <button type="button" className="text-[11px] text-[var(--muted-foreground)] underline decoration-[var(--border)] underline-offset-2 hover:text-[var(--red)]"
                              aria-label={t('members.admin.removeLabel', { name: member.display_name })} onClick={() => setRemoving(member)}>
                              {t('members.admin.remove')}
                            </button>
                          )}
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {items.length === 0 && <p className="p-6 text-center text-xs text-[var(--muted-foreground)]">{t('members.empty')}</p>}
        </div>
        </LoadingRegion>
      )}
      {editing && (
        <GoogleIdentityEditDialog devUser={devUser} member={editing} onClose={() => setEditing(null)} onSaved={identityChanged} />
      )}
      {unlinking && (
        <GoogleIdentityUnlinkDialog devUser={devUser} member={unlinking} onClose={() => setUnlinking(null)} onDone={identityChanged} />
      )}
      {memberForm && (
        <MemberFormDialog devUser={devUser} admin={admin} members={all} member={memberForm === 'create' ? null : memberForm}
          onClose={() => setMemberForm(null)} onSaved={membersChanged} />
      )}
      {removing && <MemberRemoveDialog devUser={devUser} admin={admin} member={removing} onClose={() => setRemoving(null)} onDone={membersChanged} />}
    </div>
  );
}

function ChartTab({ devUser, selectedMemberId, onSelectMember }: MembersViewProps) {
  const { t } = useTranslation();
  const { members, membersError, reload } = useDirectory();
  const admin = useMemberAdmin(devUser);
  const nodes = useMemo(() => orgChartNodes([...members.values()], {
    user: t('common.user'), agent: t('common.agent'), unavailable: t('common.unavailable'),
  }), [members, t]);
  if (membersError) return <ApiErrorBanner error={membersError} onRetry={reload} />;
  if (!nodes.length) return <LoadingRegion loading label={t('members.loading')} />;
  return (
    <div className="space-y-2">
      <p className="text-xs text-[var(--muted-foreground)]">{t('members.chartNote')}</p>
      <HierarchyTree nodes={nodes} selectedId={selectedMemberId} onSelect={onSelectMember} ariaLabel={t('members.tabs.chart')} />
      {admin.canManage && (
        <ChartEditPanel devUser={devUser} admin={admin} members={members} memberId={selectedMemberId} onSaved={reload} />
      )}
    </div>
  );
}

function TemplateTab({ devUser, onSelectMember }: Pick<MembersViewProps, 'devUser' | 'onSelectMember'>) {
  const { t } = useTranslation();
  const template = useApiResource((signal) => getCurrentTemplate({ devUser, signal }), [devUser], undefined, `template:${devUser}`);
  if (template.loading) return <LoadingRegion loading label={t('members.template.loading')} />;
  if (template.error) return <ApiErrorBanner error={template.error} onRetry={template.reload} />;
  const view: TemplateSummaryView | null = template.data;
  if (!view) return null;
  return (
    <div className="space-y-8">
      <h2 className="text-xl font-semibold leading-tight">{view.name}</h2>
      <TemplateCatalog devUser={devUser} view={view} onSelectMember={onSelectMember} />
    </div>
  );
}

/** Trang Thành viên (Spec 011 §2.4): Danh bạ / Sơ đồ / Template, dữ liệu thật từ API. */
export const MembersView: React.FC<MembersViewProps> = (props) => {
  const { t } = useTranslation();
  const [tab, setTab] = useState<Tab>('directory');
  return (
    <section className="space-y-4" aria-label={t('members.title')}>
      <div className="tabs" role="tablist" aria-label={t('members.title')}>
        {(['directory', 'chart', 'template'] as const).map((item) => (
          <button key={item} type="button" role="tab" aria-selected={tab === item}
            className={`tab ${tab === item ? 'active' : ''}`} onClick={() => setTab(item)}>
            {t(`members.tabs.${item}`)}
          </button>
        ))}
      </div>
      <TabPanel active={tab === 'directory'}><DirectoryTab {...props} /></TabPanel>
      <TabPanel active={tab === 'chart'}>
        <ChartTab {...props} />
      </TabPanel>
      <TabPanel active={tab === 'template'}><TemplateTab devUser={props.devUser} onSelectMember={props.onSelectMember} /></TabPanel>
    </section>
  );
};
