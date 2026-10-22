import React, { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Copy, Link2, Mail, UserPlus } from 'lucide';
import {
  asApiError, createInvite, describeApiError, listInvites, revokeInvite, type InviteCreated, type InvitePage,
  type InviteView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { formatDateTime } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, SkeletonTable } from '../common/Loading';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { toastApiError, toastSuccess } from '../common/Toaster';

/**
 * Tab "Lời mời" của trang Quản trị (Spec 114, AD-2), cho admin org gốc (`role.manage`; mời vào space cần thêm
 * `space.manage`): form mời (email hoặc link, role ở tổ chức, space và role trong space), link hiện một lần sau khi tạo để
 * sao chép, lời mời đang chờ với nút thu hồi, lời mời đã nhận/thu hồi trong 30 ngày. Ở trang Quản trị chứ không ở màn
 * Thành viên vì người chỉ có quyền quản trị (`admin.view`) không vào được màn Thành viên.
 */

const CARD = 'rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function useInvites(devUser: string) {
  return useApiResource<InvitePage>((signal) => listInvites({ devUser, signal }), [devUser], undefined, `invites:${devUser}`);
}

const inviteLink = (path: string) => `${window.location.origin}${path}`;

function RoleChecks({ legend, roles, selected, onToggle, disabledIds = [] }: {
  legend: string; roles: { role_id: string; title: string }[]; selected: string[];
  onToggle: (roleId: string) => void; disabledIds?: string[];
}) {
  if (!roles.length) return null;
  return (
    <fieldset className="space-y-1">
      <legend className="mb-1 text-xs font-medium">{legend}</legend>
      {roles.map((role) => (
        <label key={role.role_id} className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={selected.includes(role.role_id)} disabled={disabledIds.includes(role.role_id)}
            onChange={() => onToggle(role.role_id)} />
          {role.title}
        </label>
      ))}
    </fieldset>
  );
}

const toggled = (list: string[], value: string) => (list.includes(value) ? list.filter((item) => item !== value) : [...list, value]);

function InviteDialog({ devUser, page, onClose, onCreated }: {
  devUser: string; page: InvitePage; onClose: () => void; onCreated: () => void;
}) {
  const { t } = useTranslation();
  const emailId = useId();
  const spaceId = useId();
  const [kind, setKind] = useState<'email' | 'link'>('email');
  const [email, setEmail] = useState('');
  const [spaceOrg, setSpaceOrg] = useState(page.options.spaces.length === 1 ? page.options.spaces[0].org_id : '');
  const [roles, setRoles] = useState<string[]>([]);
  const [spaceRoles, setSpaceRoles] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState<InviteCreated | null>(null);
  const space = page.options.spaces.find((item) => item.org_id === spaceOrg) ?? null;
  // Spec 087 Q2: role quản lý space không đi cùng việc vào space.
  const managerRoles = page.options.roles.filter((role) => role.manages_spaces).map((role) => role.role_id);

  const submit = async () => {
    const address = email.trim();
    if (kind === 'email' && !EMAIL_PATTERN.test(address)) { setError(t('members.invite.errors.email')); return; }
    if (space && !spaceRoles.length) { setError(t('members.invite.errors.spaceRole')); return; }
    if (!space && !roles.length) { setError(t('members.invite.errors.role')); return; }
    setBusy(true);
    setError(null);
    try {
      const result = await createInvite({
        ...(kind === 'email' ? { email: address } : {}),
        role_ids: space ? roles.filter((role) => !managerRoles.includes(role)) : roles,
        ...(space ? { space_org_id: space.org_id, space_role_ids: spaceRoles } : {}),
      }, { devUser });
      setCreated(result);
      onCreated();
    } catch (cause) {
      const failure = asApiError(cause);
      const known: Record<string, string> = {
        google_email_taken: 'members.invite.errors.taken',
        invite_limit_reached: 'members.invite.errors.limit',
        invite_email_unconfigured: 'members.invite.errors.unconfigured',
      };
      setError(failure.code && known[failure.code] ? t(known[failure.code]) : describeApiError(failure));
    } finally {
      setBusy(false);
    }
  };

  if (created) {
    const link = created.accept_path ? inviteLink(created.accept_path) : null;
    return (
      <Modal isOpen onClose={onClose} size="sm" title={t('members.invite.createdTitle')}
        footer={<button type="button" className="btn primary" onClick={onClose}>{t('members.invite.done')}</button>}>
        <div className="space-y-3 text-sm" data-testid="invite-created">
          <p>{created.invite.email ? t('members.invite.sentTo', { email: created.invite.email }) : t('members.invite.linkReady')}</p>
          {link && (
            <div className="flex items-center gap-2">
              <input readOnly className="control min-w-0 flex-1" value={link} aria-label={t('members.invite.linkLabel')}
                onFocus={(event) => event.currentTarget.select()} />
              <button type="button" className="btn" onClick={() => {
                void navigator.clipboard?.writeText(link).then(() => toastSuccess(t('members.invite.copied')));
              }}>
                <MorphIcon icon={Copy} size={14} />{t('members.invite.copy')}
              </button>
            </div>
          )}
          <p className="text-xs text-[var(--muted-foreground)]">
            {t('members.invite.linkHelp', { when: formatDateTime(created.invite.expires_at) })}
          </p>
        </div>
      </Modal>
    );
  }

  return (
    <Modal isOpen onClose={onClose} size="sm" title={t('members.invite.title')}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('members.invite.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void submit()}>
            {busy ? t('members.invite.creating') : kind === 'email' ? t('members.invite.send') : t('members.invite.createLink')}
          </button>
        </>
      )}>
      <form className="space-y-4 text-sm" aria-label={t('members.invite.title')}
        onSubmit={(event) => { event.preventDefault(); void submit(); }}>
        <div role="radiogroup" aria-label={t('members.invite.how')} className="flex gap-4">
          {(['email', 'link'] as const).map((value) => (
            <label key={value} className="flex items-center gap-2">
              <input type="radio" name="invite-kind" checked={kind === value} onChange={() => { setKind(value); setError(null); }} />
              <MorphIcon icon={value === 'email' ? Mail : Link2} size={14} />
              {t(value === 'email' ? 'members.invite.byEmail' : 'members.invite.byLink')}
            </label>
          ))}
        </div>
        {kind === 'email' ? (
          <div className="space-y-1">
            <label htmlFor={emailId} className="block text-xs font-medium">{t('members.invite.email')}</label>
            <input id={emailId} type="email" autoComplete="off" className="control w-full" value={email}
              placeholder="name@example.com" onChange={(event) => { setEmail(event.target.value); setError(null); }} />
            <p className="text-xs text-[var(--muted-foreground)]">{t('members.invite.emailHelp')}</p>
          </div>
        ) : (
          <p className="text-xs text-[var(--muted-foreground)]">{t('members.invite.linkIntro')}</p>
        )}
        {page.options.spaces.length > 0 && (
          <div className="space-y-1">
            <label htmlFor={spaceId} className="block text-xs font-medium">{t('members.invite.space')}</label>
            <select id={spaceId} className="control w-full" value={spaceOrg}
              onChange={(event) => { setSpaceOrg(event.target.value); setSpaceRoles([]); setError(null); }}>
              <option value="">{t('members.invite.noSpace')}</option>
              {page.options.spaces.map((item) => <option key={item.org_id} value={item.org_id}>{item.name}</option>)}
            </select>
          </div>
        )}
        {space && (
          <RoleChecks legend={t('members.invite.spaceRoles', { space: space.name })} roles={space.roles}
            selected={spaceRoles} onToggle={(role) => { setSpaceRoles(toggled(spaceRoles, role)); setError(null); }} />
        )}
        <RoleChecks legend={t(space ? 'members.invite.orgRolesOptional' : 'members.invite.orgRoles')}
          roles={page.options.roles} selected={roles} disabledIds={space ? managerRoles : []}
          onToggle={(role) => { setRoles(toggled(roles, role)); setError(null); }} />
        {error && <p role="alert" className="text-xs text-[var(--red)]">{error}</p>}
      </form>
    </Modal>
  );
}

function InviteRow({ devUser, invite, onChanged }: { devUser: string; invite: InviteView; onChanged: () => void }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const label = invite.email ?? t('members.invite.linkInvite');
  const revoke = async () => {
    setBusy(true);
    try {
      await revokeInvite(invite.invite_id, { devUser });
      toastSuccess(t('members.invite.revoked'));
      onChanged();
    } catch (cause) {
      toastApiError(cause);
      onChanged();
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="flex items-center gap-2 px-2.5 py-1.5 text-xs" data-testid="invite-row">
      <MorphIcon icon={invite.email ? Mail : Link2} size={14} className="flex-none text-[var(--muted-foreground)]" />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{label}</span>
        <span className="block truncate text-[var(--muted-foreground)]">
          {[invite.space_name, invite.status === 'expired' ? t('members.invite.expired')
            : t('members.invite.expiresAt', { when: formatDateTime(invite.expires_at) })].filter(Boolean).join(' · ')}
        </span>
      </span>
      <button type="button" className="btn flex-none" disabled={busy} onClick={() => void revoke()}
        aria-label={t('members.invite.revokeLabel', { name: label })}>
        {t(invite.status === 'expired' ? 'members.invite.remove' : 'members.invite.revoke')}
      </button>
    </li>
  );
}

function PendingInvites({ devUser, page, onChanged }: { devUser: string; page: InvitePage; onChanged: () => void }) {
  const { t } = useTranslation();
  const open = page.items.filter((invite) => invite.status === 'pending' || invite.status === 'expired');
  if (!open.length) return <p className="text-sm text-[var(--muted-foreground)]">{t('members.invite.empty')}</p>;
  return (
    <section aria-label={t('members.invite.pending')} className="rounded-[var(--radius-md)] border border-[var(--border)]">
      <p className="px-2.5 pt-2 text-xs font-medium text-[var(--muted-foreground)]">
        {t('members.invite.pendingCount', { count: open.length })}
      </p>
      <ul className="divide-y divide-[var(--border)]">
        {open.map((invite) => <InviteRow key={invite.invite_id} devUser={devUser} invite={invite} onChanged={onChanged} />)}
      </ul>
    </section>
  );
}

/** Lời mời đã nhận (ai nhận, lúc nào) hoặc đã thu hồi trong 30 ngày. */
function RecentInvites({ page }: { page: InvitePage }) {
  const { t } = useTranslation();
  const done = page.items.filter((invite) => invite.status === 'accepted' || invite.status === 'revoked');
  if (!done.length) return null;
  return (
    <section aria-label={t('members.invite.recent')} className="rounded-[var(--radius-md)] border border-[var(--border)]">
      <p className="px-2.5 pt-2 text-xs font-medium text-[var(--muted-foreground)]">{t('members.invite.recent')}</p>
      <ul className="divide-y divide-[var(--border)]">
        {done.map((invite) => (
          <li key={invite.invite_id} className="flex items-center gap-2 px-2.5 py-1.5 text-xs" data-testid="invite-recent">
            <MorphIcon icon={invite.email ? Mail : Link2} size={14} className="flex-none text-[var(--muted-foreground)]" />
            <span className="min-w-0 flex-1 truncate">
              {invite.status === 'accepted'
                ? t('members.invite.acceptedBy', {
                  name: invite.accepted_member_name ?? invite.accepted_member_id ?? '',
                  when: formatDateTime(invite.accepted_at ?? invite.created_at),
                })
                : t('members.invite.revokedRow', { name: invite.email ?? t('members.invite.linkInvite') })}
              {invite.space_name ? ` · ${invite.space_name}` : ''}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function InvitesTab({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const invites = useInvites(devUser);
  const [inviting, setInviting] = useState(false);
  const title = t('admin.tabs.invites');
  if (invites.error?.kind === 'forbidden' || invites.error?.code === 'template_managed_by_parent') {
    // Thiếu `role.manage`, hoặc đang ở trong một space (người thuộc org gốc): ghi rõ thay cho băng lỗi đỏ.
    return (
      <section className={CARD} aria-label={title}>
        <p className="px-4 py-3 text-sm text-[var(--muted-foreground)]">
          {t(invites.error.kind === 'forbidden' ? 'members.invite.noPermission' : 'members.invite.nested')}
        </p>
      </section>
    );
  }
  if (invites.error) return <ApiErrorBanner error={invites.error} onRetry={invites.reload} />;
  if (!invites.data) return <LoadingRegion loading label={t('admin.loading')} skeleton={<SkeletonTable columns={3} />} />;
  const page = invites.data;
  return (
    <section className={CARD} aria-label={title}>
      <header className="flex flex-wrap items-center gap-3 px-4 py-3">
        <h2 className="mr-auto text-sm font-semibold">{title}</h2>
        <button type="button" className="btn primary" onClick={() => setInviting(true)}>
          <MorphIcon icon={UserPlus} size={14} />{t('members.invite.open')}
        </button>
      </header>
      <p className="px-4 pb-3 text-xs text-[var(--muted-foreground)]">{t('members.invite.hint')}</p>
      <div className="space-y-3 px-4 pb-4">
        <PendingInvites devUser={devUser} page={page} onChanged={invites.reload} />
        <RecentInvites page={page} />
      </div>
      {inviting && <InviteDialog devUser={devUser} page={page} onClose={() => setInviting(false)} onCreated={invites.reload} />}
    </section>
  );
}
