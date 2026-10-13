import React, { useDeferredValue, useEffect, useId, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, ChevronDown, MessageSquare, Plus, Search, Users } from 'lucide';
import {
  asApiError,
  ApiError,
  deleteMemberGoogleIdentity,
  getAgentConfiguration,
  getAgentCreationOptions,
  getCurrentTemplate,
  getMember,
  listMembers,
  setMemberGoogleIdentity,
  type AgentCreationOptions,
  type MemberView,
  type TaskView,
  type TemplateSummaryView,
} from '../../api/client';
import { taskStatusLabel, TASK_STATUS_TONE } from './apiLabels';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { compareAgentNames } from '../../lib/agentOrder';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { Disclosure } from '../common/Disclosure';
import { Dropdown } from '../common/Dropdown';
import { LoadingRegion, Skeleton, SkeletonList } from '../common/Loading';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { TabPanel } from '../common/TabPanel';
import { AgentConfigPanel } from './AgentConfigPanel';
import { AgentCreateForm } from './AgentCreateForm';
import { inputClass } from './AgentFormParts';
import { AgentMemoryPanel } from './AgentMemoryPanel';
import { ChartEditPanel, MemberFormDialog, MemberRemoveDialog, useMemberAdmin, type MemberAdmin } from './MemberAdminParts';
import { HierarchyTree, type HierarchyNode } from './HierarchyTree';
import { useRefDisplay } from './identityDisplay';
import { RowAvatar } from './MessageRow';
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
      setError(asApiError(cause));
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
      setError(asApiError(cause));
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
type ProfileTab = 'overview' | 'config' | 'memory';
/** Tab con hồ sơ agent cần mở; `seq` tăng mỗi lần yêu cầu để mở lại được cùng một tab. */
interface ProfileTabRequest { tab: ProfileTab; seq: number }

interface MembersViewProps {
  devUser: string;
  selectedMemberId: string | null;
  onSelectMember: (memberId: string) => void;
  /** Hồ sơ agent: mở hội thoại mới với agent. */
  onStartAgentConversation?: (agentId: string) => void;
  /** Mở hồ sơ agent ở tab Cấu hình (nút "Cấu hình agent" ở Inspector); `seq` đổi thì mở lại dù cùng agent. */
  configureRequest?: { agentId: string; seq: number } | null;
  /** Đã mở theo `configureRequest`: App bỏ yêu cầu để lần vào trang sau không mở lại tab Cấu hình. */
  onConfigureHandled?: () => void;
  /** Task App đã tải (GET /tasks); hồ sơ hiện việc đang giao cho member. */
  tasks?: TaskView[];
  /** Mở một task ở trang Công việc. */
  onOpenTask?: (task: TaskView) => void;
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

/** Khớp ô tìm: tên, mã, vị trí, role; không phân biệt hoa thường và dấu tiếng Việt. */
const fold = (value: string) => value.normalize('NFD').replace(/\p{M}/gu, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase();
function matchesQuery(member: MemberView, query: string): boolean {
  if (!query) return true;
  return fold([member.display_name, member.member_id, member.position, ...member.role_ids].join(' ')).includes(query);
}

/** Vị trí làm dòng phụ; trùng tên hiển thị (thường gặp ở Template mẫu) thì bỏ để không lặp chữ. */
const subtitleOf = (member: MemberView) => (member.position && member.position !== member.display_name ? member.position : null);

/** Một dòng danh bạ: avatar (người: chữ đầu tên; agent: mascot), tên, vị trí; người vắng và agent bị tắt bị làm mờ. */
function MemberRow({ member, selected, onSelect }: { member: MemberView; selected: boolean; onSelect: () => void }) {
  const { t } = useTranslation();
  const unavailable = member.availability === 'unavailable' || Boolean(member.disabled);
  return (
    <li>
      <button type="button" onClick={onSelect} aria-current={selected ? 'true' : undefined}
        className={`group flex w-full min-w-0 items-center gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors ${
          selected ? 'bg-[var(--blue-soft)]' : 'hover:bg-[var(--muted)]'}`}>
        <span className={unavailable ? 'opacity-50' : undefined}>
          <RowAvatar refId={member.member_id} agent={member.kind === 'agent'} size={32} />
        </span>
        <span className="min-w-0 flex-1">
          <span className={`block truncate text-[13px] font-semibold ${selected ? 'text-[var(--blue)]' : ''}`}>{member.display_name}</span>
          {subtitleOf(member)
            ? <span className="block truncate text-xs text-[var(--muted-foreground)]">{subtitleOf(member)}</span>
            : <span className="mono block truncate text-[11px] text-[var(--muted-foreground)]">{member.member_id}</span>}
        </span>
        {member.disabled ? <span className="badge amber flex-none">{t('agents.disabledBadge')}</span>
          : unavailable && <span className="flex-none text-[11px] text-[var(--muted-foreground)]">{t('members.unavailableHint')}</span>}
      </button>
    </li>
  );
}

function MemberGroup({ label, members, selectedId, onSelect }: {
  label: string; members: MemberView[]; selectedId: string | null; onSelect: (id: string) => void;
}) {
  const headingId = useId();
  if (!members.length) return null;
  return (
    <section aria-labelledby={headingId} className="space-y-0.5">
      <h3 id={headingId} className="px-2.5 pb-1 text-xs font-semibold text-[var(--muted-foreground)]">
        {label} <span className="font-normal tabular-nums">{members.length}</span>
      </h3>
      <ul className="space-y-0.5">
        {members.map((member) => (
          <MemberRow key={member.member_id} member={member} selected={selectedId === member.member_id}
            onSelect={() => onSelect(member.member_id)} />
        ))}
      </ul>
    </section>
  );
}

/** Nút tên một member (cấp trên, cấp dưới…): bấm để mở hồ sơ người đó ngay trong trang. */
function RefLink({ refId, onSelect }: { refId: string; onSelect: (id: string) => void }) {
  const display = useRefDisplay()(refId);
  return (
    <button type="button" onClick={() => onSelect(refId)} title={refId}
      className="inline-flex max-w-full items-center gap-1.5 rounded-md py-0.5 pr-1.5 text-left transition-colors hover:bg-[var(--muted)]">
      <RowAvatar refId={refId} agent={display.kind === 'agent'} size={22} />
      <span className="truncate">{display.label}</span>
    </button>
  );
}

function ProfileSection({ title, children }: { title: string; children: React.ReactNode }) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="space-y-3 border-t border-[var(--border)] pt-5">
      <h3 id={headingId} className="text-[13px] font-semibold">{title}</h3>
      {children}
    </section>
  );
}

const PROPERTY_LIST = 'grid grid-cols-[96px_minmax(0,1fr)] sm:grid-cols-[120px_minmax(0,1fr)] items-baseline gap-x-4 gap-y-3 text-[13px] [&_dt]:text-xs [&_dt]:text-[var(--muted-foreground)] [&_dd]:min-w-0';

/**
 * Cấu hình agent (model, tool, corpus…) chỉ đọc từ GET /members/{id}; chỉ trả khi người xem có `agent.read`. Có tab Cấu
 * hình (`compact`) thì chỉ còn corpus và effect — phần trình sửa không có; không có (vd. `production`) thì hiện đủ.
 */
function AgentConfigSection({ devUser, memberId, onSelect, compact = false }: {
  devUser: string; memberId: string; onSelect: (id: string) => void; compact?: boolean;
}) {
  const { t } = useTranslation();
  const resource = useApiResource(
    (signal) => getMember(memberId, { devUser, signal }), [memberId, devUser], undefined, `member:${devUser}:${memberId}`
  );
  const config = resource.data?.member_id === memberId ? resource.data.agent ?? null : null;
  const chips = (items: string[]) => items.length
    ? <span className="flex flex-wrap gap-1">{items.map((item) => <span key={item} className="badge mono">{item}</span>)}</span>
    : t('common.none');
  return (
    <ProfileSection title={t(compact ? 'members.profile.agentResources' : 'members.profile.agentConfig')}>
      {resource.error && <ApiErrorBanner error={resource.error} onRetry={resource.reload} />}
      <LoadingRegion loading={resource.loading && !resource.data} label={t('inspector.loading')}
        skeleton={<div className="space-y-2"><Skeleton className="h-3.5 w-1/2" /><Skeleton className="h-3.5 w-2/3" /></div>}>
        {config && compact ? (
          <dl className={PROPERTY_LIST}>
            <dt>{t('inspector.corpora')}</dt>
            <dd>{chips(config.corpora)}</dd>
            <dt>{t('inspector.effects')}</dt>
            <dd>{chips(config.effects)}</dd>
          </dl>
        ) : config ? (
          <dl className={PROPERTY_LIST}>
            <dt>{t('inspector.model')}</dt>
            <dd className="mono text-xs">{config.model_ref}</dd>
            <dt>{t('inspector.tools')}</dt>
            <dd>{chips(config.tools)}</dd>
            <dt>{t('inspector.corpora')}</dt>
            <dd>{chips(config.corpora)}</dd>
            <dt>{t('inspector.effects')}</dt>
            <dd>{chips(config.effects)}</dd>
            <dt>{t('inspector.delegates')}</dt>
            <dd className="flex flex-wrap gap-x-2">
              {config.delegate_ids.length ? config.delegate_ids.map((id) => <RefLink key={id} refId={id} onSelect={onSelect} />) : t('common.none')}
            </dd>
          </dl>
        ) : !resource.error && <p className="text-xs text-[var(--muted-foreground)]">{t('inspector.noConfig')}</p>}
        {!compact && config?.instructions && (
          <div className="mt-3">
            <Disclosure label={t('members.profile.instructions')}>
              <pre className="whitespace-pre-wrap break-words text-xs leading-5">{config.instructions}</pre>
            </Disclosure>
          </div>
        )}
      </LoadingRegion>
    </ProfileSection>
  );
}

/** Tài khoản Google của người: email + trạng thái; người có `role.manage` thêm/sửa/gỡ. */
function GoogleIdentitySection({ member, canManage, onEdit, onUnlink }: {
  member: MemberView; canManage: boolean; onEdit: () => void; onUnlink: () => void;
}) {
  const { t } = useTranslation();
  const email = member.google_email ?? null;
  return (
    <ProfileSection title={t('members.profile.signIn')}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2" data-testid="google-identity">
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-xs text-[var(--muted-foreground)]">{t('members.columns.google')}</p>
          {email ? (
            <p className="flex flex-wrap items-center gap-2 text-[13px]">
              <span className="break-all">{email}</span>
              <span className={`badge ${member.google_linked ? 'green' : 'amber'}`}>
                {t(member.google_linked ? 'members.google.linked' : 'members.google.neverSignedIn')}
              </span>
            </p>
          ) : <p className="text-[13px] text-[var(--muted-foreground)]">{t('members.profile.noGoogle')}</p>}
        </div>
        {canManage && (
          <div className="flex flex-none gap-2">
            <button type="button" className="btn small" onClick={onEdit}
              aria-label={t(email ? 'members.google.editLabel' : 'members.google.addLabel', { name: member.display_name })}>
              {t(email ? 'members.google.edit' : 'members.google.add')}
            </button>
            {email && (
              <button type="button" className="btn small ghost" onClick={onUnlink}
                aria-label={t('members.google.unlinkLabel', { name: member.display_name })}>
                {t('members.google.unlink')}
              </button>
            )}
          </div>
        )}
      </div>
    </ProfileSection>
  );
}

const TASK_PREVIEW = 5;

/** Việc đang giao cho member (danh sách task App đã tải); bấm một việc mở nó ở trang Công việc. */
function MemberTasksSection({ tasks, onOpenTask }: { tasks: TaskView[]; onOpenTask?: (task: TaskView) => void }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const shown = tasks.slice(0, TASK_PREVIEW);
  return (
    <ProfileSection title={t('members.profile.tasks', { count: tasks.length })}>
      {shown.length ? (
        <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]">
          {shown.map((task) => (
            <li key={task.task_id}>
              <button type="button" disabled={!onOpenTask} onClick={() => onOpenTask?.(task)} title={task.task_id}
                className="flex w-full items-start justify-between gap-3 px-3 py-2.5 text-left transition-colors hover:bg-[var(--muted)] disabled:cursor-default disabled:hover:bg-transparent">
                <span className="min-w-0 space-y-0.5">
                  <span className="block truncate text-[13px]">{task.objective}</span>
                  <span className="flex min-w-0 items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
                    <span className="truncate">{t('members.profile.requestedBy', { name: refDisplay(task.requester_ref).label })}</span>
                    <span aria-hidden="true">·</span>
                    <span className="mono flex-none text-[11px]">{task.task_id.slice(-8)}</span>
                  </span>
                </span>
                <span className={`status flex-none ${TASK_STATUS_TONE[task.status]}`}>
                  <span className="dot" /><span>{taskStatusLabel(task.status)}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : <p className="text-[13px] text-[var(--muted-foreground)]">{t('inspector.noTasks')}</p>}
      {tasks.length > shown.length && (
        <p className="text-xs text-[var(--muted-foreground)]">{t('members.profile.moreTasks', { count: tasks.length - shown.length })}</p>
      )}
    </ProfileSection>
  );
}

/** Đọc cấu hình agent được (`agent.read`, môi trường có config editor) thì có tab Cấu hình; 403/404 thì không. */
function useAgentConfigAvailable(devUser: string, agentId: string, isAgent: boolean): boolean {
  // Cùng key với trình sửa: mở tab Cấu hình thì form hiện ngay từ bản đệm.
  const config = useApiResource((signal) => isAgent ? getAgentConfiguration(agentId, { devUser, signal }) : Promise.resolve(null),
    [agentId, devUser, isAgent], undefined, isAgent ? `agent-config:${devUser}:${agentId}` : undefined);
  const denied = config.error !== null && (config.error.kind === 'forbidden' || config.error.kind === 'not_found');
  return isAgent && (config.data !== null || (config.error !== null && !denied));
}

/** Hồ sơ đầy đủ của một member ngay trong trang (thay cho Inspector ở trang này); agent có tab Tổng quan / Cấu hình / Memory. */
function MemberProfile({ devUser, member, members, admin, tasks, onOpenTask, onSelect, onBack, onEdit, onRemove, onEditGoogle,
  onUnlinkGoogle, onStartAgentConversation, tabRequest, onDirtyChange, onAgentSaved }: {
  devUser: string; member: MemberView; members: Map<string, MemberView>; admin: MemberAdmin;
  tasks: TaskView[]; onOpenTask?: (task: TaskView) => void;
  onSelect: (id: string) => void; onBack: () => void; onEdit: () => void; onRemove: () => void;
  onEditGoogle: () => void; onUnlinkGoogle: () => void;
  onStartAgentConversation?: (agentId: string) => void;
  tabRequest: ProfileTabRequest; onDirtyChange: (dirty: boolean) => void; onAgentSaved: () => void;
}) {
  const { t } = useTranslation();
  const { agents } = useDirectory();
  const ref = useRef<HTMLElement>(null);
  const [profileTab, setProfileTab] = useState<ProfileTab>(tabRequest.tab);
  useEffect(() => { setProfileTab(tabRequest.tab); }, [tabRequest]);
  const isAgent = member.kind === 'agent';
  const configAvailable = useAgentConfigAvailable(devUser, member.member_id, isAgent);
  // Tab Cấu hình chưa biết có hay không (đang đọc) hoặc không có: tạm hiện Tổng quan, giữ lựa chọn để mở khi có.
  const activeTab: ProfileTab = !isAgent ? 'overview' : profileTab === 'config' && !configAvailable ? 'overview' : profileTab;
  const profileTabs: ProfileTab[] = configAvailable ? ['overview', 'config', 'memory'] : ['overview', 'memory'];
  // Đổi hồ sơ khi đầu hồ sơ nằm ngoài khung nhìn (màn hẹp: hồ sơ thay chỗ danh sách; màn rộng: đã cuộn xuống
  // hồ sơ trước) thì đưa đầu hồ sơ vào khung nhìn.
  useEffect(() => {
    const top = ref.current?.getBoundingClientRect().top;
    if (top !== undefined && (top < 0 || window.matchMedia?.('(max-width: 1023px)').matches)) {
      ref.current?.scrollIntoView?.({ block: 'start' });
    }
  }, []);
  const available = member.availability === 'available' && !member.disabled;
  const all = [...members.values()];
  const directReports = all.filter((item) => item.reports_to === member.member_id);
  const supervised = isAgent ? [] : all.filter((item) => item.kind === 'agent' && item.supervisor_ref === member.member_id);
  const refList = (refs: MemberView[]) => refs.length
    ? <span className="flex flex-wrap gap-x-2 gap-y-1">{refs.map((item) => <RefLink key={item.member_id} refId={item.member_id} onSelect={onSelect} />)}</span>
    : t('common.none');

  return (
    <article ref={ref} aria-label={member.display_name} className="min-w-0 max-w-[760px] scroll-mt-6 space-y-5">
      <button type="button" onClick={onBack}
        className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--muted-foreground)] hover:text-[var(--foreground)] lg:hidden">
        <MorphIcon icon={ArrowLeft} size={14} />
        {t('members.profile.back')}
      </button>

      <header className="flex flex-wrap items-start gap-4">
        <span className={available ? undefined : 'opacity-50'}>
          <RowAvatar refId={member.member_id} agent={isAgent} size={52} />
        </span>
        <div className="min-w-0 flex-1 space-y-1.5">
          <h2 className="text-lg font-semibold leading-tight">{member.display_name}</h2>
          {subtitleOf(member) && <p className="text-[13px] text-[var(--muted-foreground)]">{subtitleOf(member)}</p>}
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className={`badge ${isAgent ? 'purple' : 'blue'}`}>{t(isAgent ? 'common.agent' : 'common.user')}</span>
            {member.disabled ? <span className="badge amber">{t('agents.disabledBadge')}</span> : (
              <span className={`status ${available ? 'done' : ''}`}>
                <span className="dot" />
                <span>{t(available ? 'common.available' : 'common.unavailable')}</span>
              </span>
            )}
            <span className="mono truncate text-[11px] text-[var(--muted-foreground)]">{member.member_id}</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {isAgent && onStartAgentConversation && (
            <button type="button" className="btn" onClick={() => onStartAgentConversation(member.member_id)}>
              <MorphIcon icon={MessageSquare} size={14} />
              {t('members.profile.chat')}
            </button>
          )}
          {admin.canManage && (
            <button type="button" className="btn" onClick={onEdit}
              aria-label={t('members.admin.editLabel', { name: member.display_name })}>
              {t('members.admin.edit')}
            </button>
          )}
          {admin.canManage && !isAgent && (
            <button type="button" className="btn ghost text-[var(--red)]" onClick={onRemove}
              aria-label={t('members.admin.removeLabel', { name: member.display_name })}>
              {t('members.admin.remove')}
            </button>
          )}
        </div>
      </header>

      {isAgent && (
        <div className="tabs" role="tablist" aria-label={t('members.profile.tabsLabel', { name: member.display_name })}>
          {profileTabs.map((item) => (
            <button key={item} type="button" role="tab" aria-selected={activeTab === item}
              className={`tab ${activeTab === item ? 'active' : ''}`} onClick={() => setProfileTab(item)}>
              {t(`members.profile.tabs.${item}`)}
            </button>
          ))}
        </div>
      )}

      <TabPanel active={activeTab === 'overview'} className="space-y-5">
      <ProfileSection title={t('members.profile.work')}>
        <dl className={PROPERTY_LIST}>
          <dt>{t('inspector.responsibilities')}</dt>
          <dd className="whitespace-pre-wrap leading-relaxed">{member.responsibilities || t('common.none')}</dd>
          {/* Agent không giữ role (quyền theo người yêu cầu ∩ agent); chỉ hiện dòng Role khi có. */}
          {(!isAgent || member.role_ids.length > 0) && (
            <>
              <dt>{t('members.columns.roles')}</dt>
              <dd>
                {member.role_ids.length
                  ? <span className="flex flex-wrap gap-1">{member.role_ids.map((role) => <span key={role} className="badge mono">{role}</span>)}</span>
                  : t('common.none')}
              </dd>
            </>
          )}
        </dl>
      </ProfileSection>

      <MemberTasksSection tasks={tasks.filter((task) => task.assignee_ref === member.member_id)} onOpenTask={onOpenTask} />

      <ProfileSection title={t('members.profile.organization')}>
        <dl className={PROPERTY_LIST}>
          <dt>{isAgent ? t('members.admin.parentAgent') : t('members.columns.reportsTo')}</dt>
          <dd>{member.reports_to ? <RefLink refId={member.reports_to} onSelect={onSelect} /> : t('common.none')}</dd>
          {isAgent && (
            <>
              <dt>{t('inspector.supervisor')}</dt>
              <dd>{member.supervisor_ref ? <RefLink refId={member.supervisor_ref} onSelect={onSelect} /> : t('common.none')}</dd>
            </>
          )}
          <dt>{t('members.profile.directReports')}</dt>
          <dd>{refList(directReports)}</dd>
          {!isAgent && (
            <>
              <dt>{t('members.profile.supervises')}</dt>
              <dd>{refList(supervised)}</dd>
            </>
          )}
        </dl>
      </ProfileSection>

      {isAgent
        ? <AgentConfigSection devUser={devUser} memberId={member.member_id} onSelect={onSelect} compact={configAvailable} />
        : <GoogleIdentitySection member={member} canManage={admin.canManage} onEdit={onEditGoogle} onUnlink={onUnlinkGoogle} />}
      </TabPanel>

      {/* Panel giữ nguyên khi đổi tab con (TabPanel chỉ ẩn), nên thay đổi chưa lưu ở Cấu hình không mất. */}
      {isAgent && configAvailable && (
        <TabPanel active={activeTab === 'config'}>
          <AgentConfigPanel agentId={member.member_id} devUser={devUser} agents={agents}
            onDirtyChange={onDirtyChange} onSaved={onAgentSaved} />
        </TabPanel>
      )}
      {isAgent && (
        <TabPanel active={activeTab === 'memory'}>
          <AgentMemoryPanel agentId={member.member_id} devUser={devUser} />
        </TabPanel>
      )}
    </article>
  );
}

function ProfileEmpty() {
  const { t } = useTranslation();
  return (
    <div className="flex min-h-[320px] flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-[var(--border)] p-8 text-center">
      <MorphIcon icon={Users} size={20} className="text-[var(--muted-foreground)]" />
      <p className="max-w-[34ch] text-[13px] leading-relaxed text-[var(--muted-foreground)]">{t('members.profile.empty')}</p>
    </div>
  );
}

interface DirectoryTabProps extends Omit<MembersViewProps, 'selectedMemberId' | 'onSelectMember' | 'configureRequest' | 'onConfigureHandled'> {
  selectedId: string | null;
  /** Chọn member (đã qua hỏi "Bỏ thay đổi?" ở MembersView khi trình sửa agent còn thay đổi chưa lưu). */
  onSelect: (id: string) => void;
  onClearSelection: () => void;
  /** Chạy `action` sau khi người dùng đồng ý bỏ thay đổi chưa lưu (không có thay đổi thì chạy ngay). */
  guard: (action: () => void) => void;
  /** Agent vừa tạo: chọn và mở tab Cấu hình. */
  onAgentCreated: (agentId: string) => void;
  tabRequest: ProfileTabRequest;
  onDirtyChange: (dirty: boolean) => void;
}

const byAgentName = (a: MemberView, b: MemberView) => compareAgentNames({ name: a.display_name }, { name: b.display_name });

/** Nút thêm ở đầu danh bạ: người (`role.manage`) và/hoặc agent (`agent.create`, Spec 014); có cả hai thì là menu. */
function AddButton({ canAddPerson, canCreateAgent, onAddPerson, onCreateAgent }: {
  canAddPerson: boolean; canCreateAgent: boolean; onAddPerson: () => void; onCreateAgent: () => void;
}) {
  const { t } = useTranslation();
  if (canAddPerson && canCreateAgent) {
    return (
      <Dropdown<'user' | 'agent'> align="right" aria-label={t('members.add')} className="flex-none"
        options={[{ value: 'user', label: t('members.addPerson') }, { value: 'agent', label: t('agents.create') }]}
        onChange={(value) => (value === 'user' ? onAddPerson() : onCreateAgent())}
        renderTrigger={({ isOpen, toggle }) => (
          <button type="button" className="btn primary" onClick={toggle} aria-haspopup="listbox" aria-expanded={isOpen}>
            <MorphIcon icon={Plus} size={14} />{t('members.add')}<MorphIcon icon={ChevronDown} size={14} />
          </button>
        )} />
    );
  }
  if (canAddPerson) {
    return <button type="button" className="btn primary flex-none" onClick={onAddPerson}>{t('members.admin.add')}</button>;
  }
  if (canCreateAgent) {
    return <button type="button" className="btn primary flex-none" onClick={onCreateAgent}><MorphIcon icon={Plus} size={14} />{t('agents.create')}</button>;
  }
  return null;
}

function DirectoryTab({ devUser, selectedId, onSelect, onClearSelection, onStartAgentConversation, tasks,
  onOpenTask, guard, onAgentCreated, tabRequest, onDirtyChange }: DirectoryTabProps) {
  const { t } = useTranslation();
  const { members: all, reload: reloadDirectory } = useDirectory();
  const admin = useMemberAdmin(devUser);
  // Spec 014: nút "Tạo agent" chỉ hiện khi API trả options (người dùng có agent.create; `production` → 403).
  const creation = useApiResource<AgentCreationOptions | null>(
    (signal) => getAgentCreationOptions({ devUser, signal }).catch(() => null),
    [devUser], undefined, `agents:creation-options:${devUser}`
  );
  const creationOptions = creation.data;
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState('');
  const [editing, setEditing] = useState<MemberView | null>(null);
  const [unlinking, setUnlinking] = useState<MemberView | null>(null);
  // Spec 061: thêm/sửa/gỡ thành viên. `memberForm` = null (đóng), 'create' hoặc người/agent đang sửa.
  const [memberForm, setMemberForm] = useState<MemberView | 'create' | null>(null);
  const [removing, setRemoving] = useState<MemberView | null>(null);
  const [kind, setKind] = useState<KindFilter>('all');
  const [search, setSearch] = useState('');
  // Lọc kind do API làm (GET /members?kind=); ô tìm (khớp cả role) lọc tiếp trên trang đã tải.
  const page = useApiResource(
    (signal) => listMembers({ devUser, signal, kind: kind === 'all' ? undefined : kind }),
    [devUser, kind], undefined, `members:${devUser}:${kind}:all`
  );
  const everyone = useMemo(() => [...all.values()], [all]);
  const counts = {
    all: everyone.length,
    user: everyone.filter((member) => member.kind === 'user').length,
    agent: everyone.filter((member) => member.kind === 'agent').length,
  };
  // Ô tìm kiếm cập nhật ngay; lọc + vẽ lại danh bạ chạy ở mức ưu tiên thấp, gõ nhanh không bị khựng.
  const deferredSearch = useDeferredValue(search);
  const query = fold(deferredSearch.trim());
  const items = (page.data?.items ?? []).filter((member) => matchesQuery(member, query));
  const people = items.filter((member) => member.kind === 'user');
  // Agent theo tên hiển thị (A01, A02, …) như thanh bên; API trả theo mã.
  const agents = items.filter((member) => member.kind === 'agent').sort(byAgentName);
  // Hồ sơ đọc từ trang đã lọc; người đang chọn bị lọc mất thì vẫn lấy từ danh bạ đầy đủ. Đang tạo agent thì form thay hồ sơ.
  const selected = !creating && selectedId
    ? items.find((member) => member.member_id === selectedId) ?? all.get(selectedId) ?? null : null;
  const showDetail = creating || selected !== null;
  const pick = (id: string) => { setNotice(''); setCreating(false); onSelect(id); };
  const agentChanged = () => { page.reload(); reloadDirectory(); };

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

  return (
    <div className="grid gap-6 lg:grid-cols-[320px_minmax(0,1fr)] lg:gap-8">
      {/* Màn rộng: cột danh sách dính trên cùng, phần danh sách cuộn riêng để hồ sơ dài không kéo danh sách đi. */}
      <aside aria-label={t('members.tabs.directory')}
        className={`flex min-w-0 flex-col gap-3 lg:sticky lg:top-0 lg:max-h-[calc(100vh-var(--topbar-height)-4rem)] lg:self-start ${
          showDetail ? 'max-lg:hidden' : ''}`}>
        <div className="flex items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <MorphIcon icon={Search} size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]" />
            <input type="search" className={`${inputClass} pl-8`} aria-label={t('members.search')}
              placeholder={t('members.searchPlaceholder')} value={search} onChange={(event) => setSearch(event.target.value)} />
          </div>
          <AddButton canAddPerson={admin.canManage} canCreateAgent={Boolean(creationOptions)}
            onAddPerson={() => setMemberForm('create')}
            onCreateAgent={() => guard(() => { setNotice(''); setCreating(true); })} />
        </div>
        <div role="radiogroup" aria-label={t('members.kindFilter')}
          className="flex h-[var(--control-height)] items-center gap-0.5 self-start rounded-[var(--radius-md)] border border-[var(--border)] p-0.5">
          {(['all', 'user', 'agent'] as const).map((item) => (
            <button key={item} type="button" role="radio" aria-checked={kind === item} onClick={() => setKind(item)}
              className={`h-full rounded-[calc(var(--radius-md)-2px)] px-2.5 text-xs font-medium transition-colors ${
                kind === item ? 'bg-[var(--secondary)] text-[var(--foreground)]' : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'}`}>
              {t(item === 'all' ? 'common.all' : item === 'user' ? 'common.user' : 'common.agent')}
              <span className="ml-1 tabular-nums text-[var(--muted-foreground)]">{counts[item]}</span>
            </button>
          ))}
        </div>

        {page.error && <ApiErrorBanner error={page.error} onRetry={page.reload} />}
        {!page.error && (
          <LoadingRegion loading={page.loading} label={t('members.loading')} className="-mx-1 px-1 lg:min-h-0 lg:flex-1 lg:overflow-y-auto"
            skeleton={<SkeletonList rows={6} lines={2} rowClassName="px-2.5 py-2" />}>
            {items.length ? (
              <div className="space-y-4">
                <MemberGroup label={t('common.user')} members={people} selectedId={creating ? null : selectedId} onSelect={pick} />
                <MemberGroup label={t('common.agent')} members={agents} selectedId={creating ? null : selectedId} onSelect={pick} />
              </div>
            ) : (
              <p className="px-2.5 py-6 text-center text-xs text-[var(--muted-foreground)]">
                {query ? t('members.noMatch', { query: deferredSearch.trim() }) : t('members.empty')}
              </p>
            )}
          </LoadingRegion>
        )}
      </aside>

      <div className={`min-w-0 space-y-3 ${showDetail ? '' : 'max-lg:hidden'}`}>
        {notice && <p role="status" className="text-xs">{notice}</p>}
        {creating && creationOptions ? (
          <div className="max-w-3xl">
            <AgentCreateForm devUser={devUser} draftKey={`agents:${devUser}`} options={creationOptions}
              onCancel={() => setCreating(false)}
              onCreated={(receipt) => {
                setCreating(false); creation.reload(); agentChanged();
                setNotice(t('agents.created', { id: receipt.agent_id, version: receipt.template_version }));
                onAgentCreated(receipt.agent_id);
              }} />
          </div>
        ) : selected ? (
          <MemberProfile key={selected.member_id} devUser={devUser} member={selected} members={all} admin={admin}
            tasks={tasks ?? []} onOpenTask={onOpenTask} onSelect={pick} onBack={onClearSelection}
            onEdit={() => setMemberForm(selected)} onRemove={() => setRemoving(selected)}
            onEditGoogle={() => setEditing(selected)} onUnlinkGoogle={() => setUnlinking(selected)}
            onStartAgentConversation={onStartAgentConversation} tabRequest={tabRequest}
            onDirtyChange={onDirtyChange} onAgentSaved={agentChanged} />
        ) : <ProfileEmpty />}
      </div>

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
      {removing && (
        <MemberRemoveDialog devUser={devUser} admin={admin} member={removing} onClose={() => setRemoving(null)}
          onDone={() => { onClearSelection(); membersChanged(); }} />
      )}
    </div>
  );
}

function ChartTab({ devUser, selectedId, onSelect, onViewProfile }: {
  devUser: string; selectedId: string | null; onSelect: (id: string) => void; onViewProfile: () => void;
}) {
  const { t } = useTranslation();
  const { members, membersError, reload } = useDirectory();
  const admin = useMemberAdmin(devUser);
  const nodes = useMemo(() => orgChartNodes([...members.values()], {
    user: t('common.user'), agent: t('common.agent'), unavailable: t('common.unavailable'),
  }), [members, t]);
  if (membersError) return <ApiErrorBanner error={membersError} onRetry={reload} />;
  if (!nodes.length) return <LoadingRegion loading label={t('members.loading')} />;
  const selected = selectedId ? members.get(selectedId) ?? null : null;
  return (
    <div className="space-y-3">
      <p className="text-xs text-[var(--muted-foreground)]">{t('members.chartNote')}</p>
      <HierarchyTree nodes={nodes} selectedId={selectedId} onSelect={onSelect} ariaLabel={t('members.tabs.chart')}
        renderAvatar={(node) => <RowAvatar refId={node.id} agent={node.kind === 'agent'} size={32} />} />
      {/* Một khung cho nút đang chọn: ai, mở hồ sơ, và (admin) đổi tuyến báo cáo. */}
      {selected ? (
        <section aria-label={t('members.chartSelected')} className="space-y-3 rounded-xl border border-[var(--border)] p-3">
          <div className="flex flex-wrap items-center gap-3">
            <RowAvatar refId={selected.member_id} agent={selected.kind === 'agent'} size={32} />
            <div className="min-w-0 flex-1">
              <p className="truncate text-[13px] font-semibold">{selected.display_name}</p>
              {subtitleOf(selected) && <p className="truncate text-xs text-[var(--muted-foreground)]">{subtitleOf(selected)}</p>}
            </div>
            <button type="button" className="btn small" onClick={onViewProfile}>{t('members.viewProfile')}</button>
          </div>
          {admin.canManage && (
            <ChartEditPanel devUser={devUser} admin={admin} members={members} memberId={selectedId} onSaved={reload} embedded />
          )}
        </section>
      ) : admin.canManage && <p className="text-xs text-[var(--muted-foreground)]">{t('members.admin.chartPick')}</p>}
    </div>
  );
}

function TemplateTab({ devUser, onSelectMember }: { devUser: string; onSelectMember: (id: string) => void }) {
  const { t } = useTranslation();
  const template = useApiResource((signal) => getCurrentTemplate({ devUser, signal }), [devUser], undefined, `template:${devUser}`);
  if (template.loading) return <LoadingRegion loading label={t('members.template.loading')} />;
  if (template.error) return <ApiErrorBanner error={template.error} onRetry={template.reload} />;
  const view: TemplateSummaryView | null = template.data;
  if (!view) return null;
  return (
    <div className="space-y-8">
      <div className="space-y-1">
        <h2 className="text-xl font-semibold leading-tight">{view.name}</h2>
        {view.description && <p className="max-w-[72ch] text-[13px] text-[var(--muted-foreground)]">{view.description}</p>}
      </div>
      <TemplateCatalog devUser={devUser} view={view} onSelectMember={onSelectMember} />
    </div>
  );
}

/**
 * Trang Thành viên (Spec 011 §2.4): Danh bạ (danh sách + hồ sơ trong trang) / Sơ đồ / Template, dữ liệu thật từ API.
 * Người và agent chung một trang: hồ sơ agent có tab Cấu hình (trình sửa, trước ở trang `/agents`) và Memory.
 * Trang này không mở Inspector: chọn member ở tab nào cũng mở hồ sơ ở Danh bạ; App vẫn được báo qua `onSelectMember`.
 */
export const MembersView: React.FC<MembersViewProps> = ({ devUser, selectedMemberId, onSelectMember, onStartAgentConversation,
  configureRequest, onConfigureHandled, tasks, onOpenTask }) => {
  const { t } = useTranslation();
  const [tab, setTab] = useState<Tab>('directory');
  const [selectedId, setSelectedId] = useState<string | null>(selectedMemberId);
  const [tabRequest, setTabRequest] = useState<ProfileTabRequest>(() => ({
    tab: configureRequest ? 'config' : 'overview', seq: 0 }));
  // Trình sửa agent còn thay đổi chưa lưu: đổi member (hồ sơ dựng lại) phải hỏi trước. Đổi tab không mất gì (TabPanel giữ).
  const [dirty, setDirty] = useState(false);
  const [pending, setPending] = useState<(() => void) | null>(null);
  const guard = (action: () => void) => { if (dirty) setPending(() => action); else action(); };
  const openTab = (next: ProfileTab) => setTabRequest((current) => ({ tab: next, seq: current.seq + 1 }));
  useEffect(() => { setSelectedId(selectedMemberId); }, [selectedMemberId]);
  useEffect(() => {
    if (!configureRequest) return;
    setSelectedId(configureRequest.agentId); setTab('directory'); openTab('config'); onConfigureHandled?.();
  }, [configureRequest]); // eslint-disable-line react-hooks/exhaustive-deps
  const choose = (id: string) => { setSelectedId(id); openTab('overview'); onSelectMember(id); };
  const select = (id: string) => { if (id !== selectedId) guard(() => choose(id)); };
  const openProfile = (id: string) => guard(() => { if (id !== selectedId) choose(id); setTab('directory'); });
  const confirmDiscard = () => { const action = pending; setPending(null); setDirty(false); action?.(); };
  return (
    <section className="space-y-5" aria-label={t('members.title')}>
      <div className="tabs" role="tablist" aria-label={t('members.title')}>
        {(['directory', 'chart', 'template'] as const).map((item) => (
          <button key={item} type="button" role="tab" aria-selected={tab === item}
            className={`tab ${tab === item ? 'active' : ''}`} onClick={() => setTab(item)}>
            {t(`members.tabs.${item}`)}
          </button>
        ))}
      </div>
      <TabPanel active={tab === 'directory'}>
        <DirectoryTab devUser={devUser} selectedId={selectedId} onSelect={select}
          onClearSelection={() => guard(() => setSelectedId(null))} guard={guard}
          onAgentCreated={(agentId) => { setSelectedId(agentId); openTab('config'); onSelectMember(agentId); }}
          tabRequest={tabRequest} onDirtyChange={setDirty}
          onStartAgentConversation={onStartAgentConversation} tasks={tasks} onOpenTask={onOpenTask} />
      </TabPanel>
      <TabPanel active={tab === 'chart'}>
        <ChartTab devUser={devUser} selectedId={selectedId} onSelect={select} onViewProfile={() => setTab('directory')} />
      </TabPanel>
      <TabPanel active={tab === 'template'}><TemplateTab devUser={devUser} onSelectMember={openProfile} /></TabPanel>
      <Modal isOpen={pending !== null} onClose={() => setPending(null)} size="sm" title={t('agents.discardTitle')}
        footer={<>
          <button type="button" className="btn ghost" onClick={() => setPending(null)}>{t('agents.cancel')}</button>
          <button type="button" className="btn primary" onClick={confirmDiscard}>{t('members.discardConfirm')}</button>
        </>}>
        {t('members.discardBody')}
      </Modal>
    </section>
  );
};
