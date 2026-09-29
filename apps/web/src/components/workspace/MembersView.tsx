import React, { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { getCurrentTemplate, listMembers, type MemberView, type TemplateSummaryView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import { TabPanel } from '../common/TabPanel';
import { HierarchyTree, type HierarchyNode } from './HierarchyTree';
import { RefName } from './identityDisplay';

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
  const { members: all } = useDirectory();
  const [kind, setKind] = useState<KindFilter>('all');
  const [role, setRole] = useState('all');
  // Lọc kind/role do API làm (GET /members?kind=&role=).
  const page = useApiResource(
    (signal) => listMembers({ devUser, signal, kind: kind === 'all' ? undefined : kind, role: role === 'all' ? undefined : role }),
    [devUser, kind, role]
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
  const th = 'text-left font-semibold text-[11px] uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]';

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2.5">
        <Dropdown<KindFilter> options={kindOptions} value={kind} onChange={setKind} showCheckmark aria-label={t('members.kindFilter')} />
        <Dropdown<string> options={roleOptions} value={role} onChange={setRole} showCheckmark aria-label={t('members.roleFilter')} />
      </div>
      {page.error && <ApiErrorBanner error={page.error} onRetry={page.reload} />}
      {page.loading && <ApiLoading label={t('members.loading')} />}
      {!page.loading && !page.error && (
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
                  <th className={`${th} pr-4`}>{t('members.columns.availability')}</th>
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
                      <div className="font-mono text-[10px] text-[var(--muted-foreground)]">{member.member_id}</div>
                    </td>
                    <td className="py-2.5 px-3">
                      <span className={`badge ${member.kind === 'user' ? 'blue' : 'purple'}`}>{t(member.kind === 'user' ? 'common.user' : 'common.agent')}</span>
                    </td>
                    <td className="py-2.5 px-3">{member.position}</td>
                    <td className="py-2.5 px-3"><span className="flex flex-wrap gap-1">{member.role_ids.map((item) => <span key={item} className="badge mono">{item}</span>)}</span></td>
                    <td className="py-2.5 px-3 max-w-[180px]">{member.reports_to ? <RefName refId={member.reports_to} /> : t('common.none')}</td>
                    <td className="py-2.5 pl-3 pr-4">
                      <span className={`badge ${member.availability === 'available' ? 'green' : ''}`}>
                        {t(member.availability === 'available' ? 'common.available' : 'common.unavailable')}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {items.length === 0 && <p className="p-6 text-center text-xs text-[var(--muted-foreground)]">{t('members.empty')}</p>}
        </div>
      )}
    </div>
  );
}

function ChartTab({ selectedMemberId, onSelectMember }: Omit<MembersViewProps, 'devUser'>) {
  const { t } = useTranslation();
  const { members, membersError, reload } = useDirectory();
  const nodes = useMemo(() => orgChartNodes([...members.values()], {
    user: t('common.user'), agent: t('common.agent'), unavailable: t('common.unavailable'),
  }), [members, t]);
  if (membersError) return <ApiErrorBanner error={membersError} onRetry={reload} />;
  if (!nodes.length) return <ApiLoading label={t('members.loading')} />;
  return (
    <div className="space-y-2">
      <p className="text-xs text-[var(--muted-foreground)]">{t('members.chartNote')}</p>
      <HierarchyTree nodes={nodes} selectedId={selectedMemberId} onSelect={onSelectMember} ariaLabel={t('members.tabs.chart')} />
    </div>
  );
}

function List<T>({ title, items, render }: { title: string; items: T[]; render: (item: T) => React.ReactNode }) {
  const { t } = useTranslation();
  return (
    <section className="space-y-2" aria-label={title}>
      <h3 className="text-sm font-semibold">{title}</h3>
      {items.length ? <ul className="space-y-2">{items.map(render)}</ul>
        : <p className="text-xs text-[var(--muted-foreground)]">{t('members.template.nothingVisible')}</p>}
    </section>
  );
}

function TemplateTab({ devUser, onSelectMember }: Pick<MembersViewProps, 'devUser' | 'onSelectMember'>) {
  const { t } = useTranslation();
  const template = useApiResource((signal) => getCurrentTemplate({ devUser, signal }), [devUser]);
  if (template.loading) return <ApiLoading label={t('members.template.loading')} />;
  if (template.error) return <ApiErrorBanner error={template.error} onRetry={template.reload} />;
  const view: TemplateSummaryView | null = template.data;
  if (!view) return null;
  const card = 'rounded-lg border border-[var(--border)] p-3 text-xs space-y-1';
  return (
    <div className="space-y-5">
      <div className="space-y-1">
        <h2 className="text-lg font-semibold">{view.name}</h2>
        <p className="text-sm text-[var(--muted-foreground)]">{view.description}</p>
        <p className="text-xs text-[var(--muted-foreground)]">
          <span className="mono">{view.template_id}</span> · {view.org_id} · {t('members.template.version')} {view.version} · {t('members.template.investigateGate')}: {t(view.investigate_gate ? 'members.template.on' : 'members.template.off')}
        </p>
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <List title={t('members.template.roles')} items={view.roles} render={(role) => (
          <li key={role.role_id} className={card}>
            <div className="flex items-center gap-2"><strong>{role.title}</strong><span className="badge mono">{role.role_id}</span></div>
            <p className="text-[var(--muted-foreground)]">{role.responsibilities}</p>
            {role.reports_to && <p>{t('inspector.reportsTo')}: <span className="mono">{role.reports_to}</span></p>}
          </li>
        )} />
        <List title={t('members.template.agents')} items={view.agents} render={(agent) => (
          <li key={agent.member_id} className={card}>
            <button type="button" className="font-semibold hover:text-[var(--blue)]" onClick={() => onSelectMember(agent.member_id)}>
              {agent.display_name}
            </button>
            <p className="text-[var(--muted-foreground)]">{agent.position}</p>
            <p>{t('members.template.supervisorRole')}: <span className="mono">{agent.supervisor_role}</span></p>
            {agent.delegate_ids.length > 0 && <p>{t('members.template.delegates')}: <span className="mono">{agent.delegate_ids.join(', ')}</span></p>}
          </li>
        )} />
        <List title={t('members.template.corpora')} items={view.corpora} render={(corpus) => (
          <li key={corpus.corpus_id} className={card}>
            <div className="flex flex-wrap items-center gap-2">
              <strong className="mono">{corpus.corpus_id}</strong>
              <span className="badge">{t(corpus.strategy === 'indexed' ? 'members.template.indexed' : 'members.template.fullContext')}</span>
              {corpus.requires_approval && <span className="badge amber">{t('members.template.requiresApproval')}</span>}
            </div>
            <p className="text-[var(--muted-foreground)]">{corpus.description}</p>
          </li>
        )} />
        <List title={t('members.template.tools')} items={view.tools ?? []} render={(tool) => (
          <li key={tool.tool_id} className={card}>
            <div className="flex flex-wrap items-center gap-2">
              <strong className="mono">{tool.tool_id}</strong>
              <span className="badge" title={t('members.template.riskTier')}>{t('members.template.riskTier')}: {tool.risk_tier}</span>
              <span className="badge">{tool.builtin ? t('members.template.builtin') : tool.connector}</span>
            </div>
            <p className="text-[var(--muted-foreground)]">{tool.description}</p>
            {tool.remote_tool && <p>{t('members.template.remoteTool')}: <span className="mono">{tool.remote_tool}</span></p>}
          </li>
        )} />
        <List title={t('members.template.effects')} items={view.effects} render={(effect) => (
          <li key={effect.effect_type} className={card}>
            <div className="flex flex-wrap items-center gap-2">
              <strong className="mono">{effect.effect_type}</strong>
              {effect.requires_approval && <span className="badge amber">{t('members.template.requiresApproval')}</span>}
            </div>
            <p className="text-[var(--muted-foreground)]">{effect.description}</p>
            {effect.kind === 'tool'
              ? <p>{t('members.template.effectTool')}: <span className="mono">{effect.tool_id}</span></p>
              : <p>{t('members.template.recipientRole')}: <span className="mono">{effect.recipient_role}</span></p>}
          </li>
        )} />
      </div>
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
        <ChartTab selectedMemberId={props.selectedMemberId} onSelectMember={props.onSelectMember} />
      </TabPanel>
      <TabPanel active={tab === 'template'}><TemplateTab devUser={props.devUser} onSelectMember={props.onSelectMember} /></TabPanel>
    </section>
  );
};
