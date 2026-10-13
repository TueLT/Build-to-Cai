import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { ArrowLeft, BookOpen, Bot, Check, FileSpreadsheet, Plug, Plus, Puzzle, Send, Users, Wrench, Zap } from 'lucide';
import type { IconNode } from 'lucide';
import { listConnectors, type ConnectorView, type TemplateSummaryView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { MorphIcon } from '../common/MorphIcon';
import { Modal } from '../common/Modal';
import { GoogleDriveLogo, GoogleLogo } from '../common/GoogleLogo';

type TemplateTool = NonNullable<TemplateSummaryView['tools']>[number];
type Tone = 'blue' | 'purple' | 'green' | 'amber' | 'neutral';

const TONE_CLASS: Record<Tone, string> = {
  blue: 'bg-[var(--blue-soft)] text-[var(--blue)]',
  purple: 'bg-[var(--purple-soft)] text-[var(--purple)]',
  green: 'bg-[var(--green-soft)] text-[var(--green)]',
  amber: 'bg-[var(--amber-soft)] text-[var(--amber)]',
  neutral: 'bg-[var(--muted)] text-[var(--foreground)]',
};

// Thẻ tool gộp theo loại connector (Built-in / MCP / file); pop-up MCP tách tiếp theo từng connector.
const TOOL_GROUP_ICON: Record<string, IconNode> = { builtin: Wrench, mcp: Plug, fixture_file: FileSpreadsheet };
const KNOWN_TOOL_GROUPS = ['builtin', 'mcp', 'fixture_file'];

interface CatalogItem {
  key: string;
  icon: IconNode;
  tone: Tone;
  title: string;
  /** Dòng phụ đầu pop-up (không hiện trên thẻ). */
  meta?: string;
  /** Mô tả: 2 dòng trên thẻ, đầy đủ trong pop-up. */
  description?: string;
  /** Tóm tắt chỉ hiện trên thẻ, thay cho mô tả (khi pop-up đã liệt kê chi tiết). */
  summary?: string;
  badges?: React.ReactNode;
  /** Phần thêm trong pop-up, dưới mô tả. */
  detail?: React.ReactNode;
  /** Độ rộng pop-up; mặc định `md`. */
  detailSize?: 'md' | 'full';
  /** Nút chính ở chân pop-up. */
  action?: { label: string; onClick: () => void };
}

function IconTile({ icon, tone, large = false }: { icon: IconNode; tone: Tone; large?: boolean }) {
  return <span className={`grid flex-none place-items-center rounded-lg ${large ? 'h-11 w-11' : 'h-10 w-10'} ${TONE_CLASS[tone]}`}>
    <MorphIcon icon={icon} size={large ? 22 : 20} />
  </span>;
}

/** Bảng nhãn–giá trị trong pop-up; bỏ qua dòng không có giá trị. */
function Properties({ rows }: { rows: [string, React.ReactNode][] }) {
  const shown = rows.filter(([, value]) => value !== null && value !== undefined && value !== '');
  if (!shown.length) return null;
  return <dl className="grid grid-cols-[120px_minmax(0,1fr)] gap-x-3 gap-y-2 border-t border-[var(--border)] pt-4">
    {shown.map(([label, value]) => <React.Fragment key={label}>
      <dt className="text-[var(--muted-foreground)]">{label}</dt>
      <dd className="min-w-0 break-words">{value}</dd>
    </React.Fragment>)}
  </dl>;
}

/** Danh sách tool: tên + mô tả, như mục "Tools" trong trang chi tiết extension. */
function ToolRows({ tools }: { tools: TemplateTool[] }) {
  return <ul className="divide-y divide-[var(--border)] border-y border-[var(--border)]">
    {tools.map(tool => <li key={tool.tool_id} className="space-y-0.5 py-2.5">
      <span className="mono block text-[13px] font-medium">{tool.tool_id}</span>
      <span className="block text-xs leading-5 text-[var(--muted-foreground)]">{tool.description}</span>
    </li>)}
  </ul>;
}

interface ConnectorEntry {
  id: string;
  name: string;
  description?: string;
  /** Không có: nhóm "Connector khác" (tool MCP không thuộc mục nào trong danh mục). */
  connector?: ConnectorView;
  tools: TemplateTool[];
  /** Connector có binding trong Template hiện hành. */
  connected: boolean;
}

// Danh mục connector không khai logo: nhận theo id hoặc tên — Google Drive dùng logo Drive, connector Google khác dùng
// logo "G"; connector PostgreSQL (nhận cả theo mô tả vì tên thường không nêu DB) dùng logo PostgreSQL; còn lại là chữ
// cái đầu của tên, màu cố định theo tên để các connector phân biệt được.
const LETTER_COLORS = ['text-[var(--blue)]', 'text-[var(--green)]', 'text-[var(--amber)]', 'text-[var(--purple)]', 'text-[var(--red)]'];
const matches = (pattern: RegExp, ...texts: (string | undefined)[]) => texts.some((text) => pattern.test(text ?? ''));

export function ConnectorTile({ id, name, description, large = false }: {
  id?: string; name: string; description?: string; large?: boolean;
}) {
  const box = `grid flex-none place-items-center rounded-xl border border-[var(--border)] bg-[var(--background)] ${large ? 'h-14 w-14' : 'h-12 w-12'}`;
  if (matches(/postgres/i, id, name, description)) {
    return <span className={box}><img src="/logo-postgresql.svg" alt="" width={large ? 30 : 26} height={large ? 30 : 26} /></span>;
  }
  if (matches(/drive/i, id, name)) return <span className={box}><GoogleDriveLogo size={large ? 30 : 26} /></span>;
  if (matches(/google/i, id, name)) return <span className={box}><GoogleLogo size={large ? 28 : 24} /></span>;
  const color = LETTER_COLORS[[...name].reduce((sum, char) => sum + char.charCodeAt(0), 0) % LETTER_COLORS.length];
  return <span className={`${box} font-semibold ${color} ${large ? 'text-xl' : 'text-lg'}`}>{name.trim().charAt(0).toUpperCase()}</span>;
}

/** Thẻ connector như modal Connectors của Claude: icon, tên; ✓ khi đã kết nối, ＋ khi chưa. Mô tả ở trang chi tiết. */
function ConnectorCard({ entry, onOpen }: { entry: ConnectorEntry; onOpen: () => void }) {
  const { t } = useTranslation();
  const cardClass = 'flex h-full w-full items-center gap-4 rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 text-left';
  const body = <>
    <ConnectorTile id={entry.id} name={entry.name} description={entry.description} />
    <span className="min-w-0 flex-1 truncate text-[15px] font-semibold">{entry.name}</span>
  </>;
  if (entry.connected) {
    return <button type="button" onClick={onOpen}
      className={`${cardClass} transition-[border-color,box-shadow] hover:border-[var(--ring)] hover:shadow-[0_2px_12px_rgb(0_0_0/0.06)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--blue)]`}>
      {body}
      <MorphIcon icon={Check} size={18} className="flex-none text-[var(--muted-foreground)]" />
      <span className="sr-only">{t('connections.enabled')}</span>
    </button>;
  }
  // Kết nối (OAuth, chọn tool bật cho org) diễn ra ở mục Kết nối của Cài đặt.
  const connectLabel = t('members.template.connectAtPage', { name: entry.name });
  return <div className={cardClass}>
    {body}
    <Link to="/settings/connectors" aria-label={connectLabel} title={connectLabel}
      className="grid h-9 w-9 flex-none place-items-center rounded-lg border border-[var(--border)] bg-[var(--background)] transition-colors hover:bg-[var(--muted)]">
      <MorphIcon icon={Plus} size={16} />
    </Link>
  </div>;
}

/** Chi tiết một connector trong pop-up: icon, tên, tài khoản, mô tả rồi các tool của Template thuộc connector đó. */
function ConnectorDetail({ entry, onBack }: { entry: ConnectorEntry; onBack: () => void }) {
  const { t } = useTranslation();
  const account = entry.connector?.account;
  const accountLine = account?.status === 'connected' && account.email
    ? t('connections.account.connectedAs', { email: account.email })
    : account ? t(`connections.account.status.${account.status}`) : undefined;
  const reachability = entry.connector?.reachability;
  return (
    <section className="space-y-5" aria-label={entry.name}>
      <button type="button" className="btn ghost small -ml-2" onClick={onBack}>
        <MorphIcon icon={ArrowLeft} size={14} />{t('members.template.allConnectors')}
      </button>
      <div className="flex items-center gap-4">
        <ConnectorTile id={entry.id} name={entry.name} description={entry.description} large />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-semibold leading-tight">{entry.name}</h3>
            {reachability && reachability !== 'reachable' && <span className="badge amber">{t(`connections.reachability.${reachability}`)}</span>}
          </div>
          {accountLine && <p className="mt-0.5 text-sm text-[var(--muted-foreground)]">{accountLine}</p>}
        </div>
      </div>
      {entry.description && <p className="leading-6 text-[var(--muted-foreground)]">{entry.description}</p>}
      <div className="space-y-2">
        <h4 className="text-sm font-semibold">{t('members.template.toolCount', { count: entry.tools.length })}</h4>
        {entry.tools.length ? <ToolRows tools={entry.tools} />
          : <p className="text-sm text-[var(--muted-foreground)]">{t('members.template.nothingVisible')}</p>}
      </div>
    </section>
  );
}

/**
 * Pop-up MCP như modal Connectors của Claude: tool gộp theo `connector_id` mà `/templates/current` trả (tên, mô tả
 * từ danh mục deployment), nên mọi người xem Template đều thấy. Người đọc được danh mục (GET /connectors, cần
 * connector.manage) thấy thêm tài khoản đã kết nối và thẻ ＋ cho connector chưa kết nối; không đọc được thì bỏ qua.
 */
function McpConnectors({ devUser, tools }: { devUser: string; tools: TemplateTool[] }) {
  const { t } = useTranslation();
  const directory = useApiResource((signal) => listConnectors({ devUser, signal }), [devUser]);
  const [openId, setOpenId] = useState<string | null>(null);
  const listed = directory.data?.items ?? [];
  const byConnector = new Map<string, TemplateTool[]>();
  for (const tool of tools) byConnector.set(tool.connector_id ?? '', [...(byConnector.get(tool.connector_id ?? '') ?? []), tool]);
  const bound: ConnectorEntry[] = [...byConnector].filter(([id]) => id).map(([id, items]) => {
    const connector = listed.find(item => item.connector_id === id);
    return { id, name: items[0].connector_name ?? connector?.name ?? id,
      description: items[0].connector_description ?? connector?.description, connector, tools: items, connected: true };
  }).sort((a, b) => a.name.localeCompare(b.name));
  const other = byConnector.get('');
  // Chưa có connector nào để gộp (tool MCP khai `server_ref: env:…`, không thuộc danh mục): chỉ liệt kê tool.
  if (!bound.length && !listed.length) return <ToolRows tools={tools} />;
  const entries: ConnectorEntry[] = [
    ...bound,
    ...(other ? [{ id: '', name: t('members.template.otherConnector'), tools: other, connected: true }] : []),
    ...listed.filter(item => !item.enabled && !byConnector.has(item.connector_id))
      .sort((a, b) => a.name.localeCompare(b.name))
      .map(connector => ({ id: connector.connector_id, name: connector.name, description: connector.description,
        connector, tools: [], connected: false })),
  ];
  const open = openId === null ? null : entries.find(entry => entry.id === openId);
  if (open) return <ConnectorDetail entry={open} onBack={() => setOpenId(null)} />;
  return <ul className="grid gap-3 sm:grid-cols-2">
    {entries.map(entry => <li key={entry.id || 'other'}><ConnectorCard entry={entry} onOpen={() => setOpenId(entry.id)} /></li>)}
  </ul>;
}

/** Một loại mục của Template dạng lưới thẻ như danh mục extension; bấm thẻ mở pop-up chi tiết. */
function CatalogSection({ title, items }: { title: string; items: CatalogItem[] }) {
  const { t } = useTranslation();
  const [openKey, setOpenKey] = useState<string | null>(null);
  const active = items.find(item => item.key === openKey) ?? null;
  const close = () => setOpenKey(null);
  return (
    <section className="space-y-3" aria-label={title}>
      <h3 className="text-base font-semibold">{title}</h3>
      {items.length ? <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {items.map(item => <li key={item.key}>
          <button type="button" aria-haspopup="dialog" onClick={() => setOpenKey(item.key)}
            className="flex h-full w-full flex-col gap-3 rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 text-left transition-[border-color,box-shadow] hover:border-[var(--ring)] hover:shadow-[0_2px_12px_rgb(0_0_0/0.06)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--blue)]">
            <span className="flex w-full items-center gap-3">
              <IconTile icon={item.icon} tone={item.tone} />
              <span className="min-w-0 flex-1 truncate text-sm font-semibold">{item.title}</span>
              {item.badges && <span className="flex flex-none flex-wrap justify-end gap-1 self-start">{item.badges}</span>}
            </span>
            {(item.summary ?? item.description) && <span className="line-clamp-2 text-[13px] leading-5 text-[var(--muted-foreground)]">
              {item.summary ?? item.description}</span>}
          </button>
        </li>)}
      </ul> : <p className="text-sm text-[var(--muted-foreground)]">{t('members.template.nothingVisible')}</p>}
      <Modal isOpen={active !== null} onClose={close} size={active?.detailSize ?? 'md'}
        title={active && <span className="flex items-center gap-3"><IconTile icon={active.icon} tone={active.tone} large /><span className="min-w-0">{active.title}</span></span>}
        footer={active?.action && <button type="button" className="btn primary"
          onClick={() => { close(); active.action?.onClick(); }}>{active.action.label}</button>}>
        {active && <div className="space-y-4 text-sm">
          {(active.meta || active.badges) && <div className="flex flex-wrap items-center gap-2 text-[var(--muted-foreground)]">
            {active.meta && <span>{active.meta}</span>}{active.badges}
          </div>}
          {active.description && <p className="leading-6">{active.description}</p>}
          {active.detail}
        </div>}
      </Modal>
    </section>
  );
}

/** Nội dung Template (agent, role, tool, corpus, effect) dạng danh mục thẻ giống trang Extensions của Claude. */
export function TemplateCatalog({ devUser, view, onSelectMember }: {
  devUser: string; view: TemplateSummaryView; onSelectMember: (id: string) => void;
}) {
  const { t } = useTranslation();
  // Hiển thị role/agent bằng tên; id chỉ còn là dự phòng khi không tìm thấy trong Template.
  const roleTitle = (id: string) => view.roles.find(role => role.role_id === id)?.title ?? id;
  const agentName = (id: string) => view.agents.find(agent => agent.member_id === id)?.display_name ?? id;
  const approval = <span className="badge amber">{t('members.template.requiresApproval')}</span>;
  const chips = (ids: string[] | undefined) => ids?.length
    ? <span className="flex flex-wrap gap-1">{ids.map(id => <span key={id} className="badge">{id}</span>)}</span> : null;

  const agents: CatalogItem[] = view.agents.map(agent => ({
    key: agent.member_id, icon: Bot, tone: 'purple', title: agent.display_name,
    meta: `${t('members.template.supervisorRole')}: ${roleTitle(agent.supervisor_role)}`,
    description: agent.position,
    // `details` chỉ có khi người xem có agent.read trên agent đó.
    detail: <Properties rows={[
      [t('inspector.delegates'), agent.delegate_ids.map(agentName).join(', ')],
      [t('inspector.model'), agent.details?.model_ref],
      [t('inspector.tools'), chips(agent.details?.tools)],
      [t('inspector.corpora'), chips(agent.details?.corpora)],
      [t('inspector.effects'), chips(agent.details?.effects)],
    ]} />,
    action: { label: t('members.template.openProfile'), onClick: () => onSelectMember(agent.member_id) },
  }));

  const roles: CatalogItem[] = view.roles.map(role => ({
    key: role.role_id, icon: Users, tone: 'green', title: role.title,
    meta: role.reports_to ? `${t('inspector.reportsTo')}: ${roleTitle(role.reports_to)}` : undefined,
    description: role.responsibilities,
  }));

  const toolsByGroup = new Map<string, TemplateTool[]>();
  for (const tool of view.tools ?? []) {
    const key = tool.builtin ? 'builtin' : tool.connector ?? 'builtin';
    toolsByGroup.set(key, [...(toolsByGroup.get(key) ?? []), tool]);
  }
  const tools: CatalogItem[] = [...toolsByGroup].map(([key, items]) => ({
    key, icon: TOOL_GROUP_ICON[key] ?? Puzzle, tone: 'blue',
    title: KNOWN_TOOL_GROUPS.includes(key) ? t(`members.template.toolGroup.${key}`) : key,
    summary: items.map(tool => tool.tool_id).join(', '),
    detail: key === 'mcp' ? <McpConnectors devUser={devUser} tools={items} /> : <ToolRows tools={items} />,
    detailSize: key === 'mcp' ? 'full' : 'md',
  }));

  const corpora: CatalogItem[] = view.corpora.map(corpus => ({
    key: corpus.corpus_id, icon: BookOpen, tone: 'amber', title: corpus.corpus_id,
    meta: t(corpus.strategy === 'indexed' ? 'members.template.indexed'
      : corpus.strategy === 'outline' ? 'members.template.outline' : 'members.template.fullContext'),
    description: corpus.description,
    badges: corpus.requires_approval ? approval : undefined,
  }));

  const effects: CatalogItem[] = view.effects.map(effect => ({
    key: effect.effect_type, icon: effect.kind === 'tool' ? Zap : Send, tone: 'neutral', title: effect.effect_type,
    meta: effect.kind === 'tool'
      ? `${t('members.template.effectTool')}: ${effect.tool_id}`
      : `${t('members.template.recipientRole')}: ${roleTitle(effect.recipient_role ?? '')}`,
    description: effect.description,
    badges: effect.requires_approval ? approval : undefined,
  }));

  return (
    <div className="space-y-8">
      <CatalogSection title={t('members.template.agents')} items={agents} />
      <CatalogSection title={t('members.template.roles')} items={roles} />
      <CatalogSection title={t('members.template.tools')} items={tools} />
      <CatalogSection title={t('members.template.corpora')} items={corpora} />
      <CatalogSection title={t('members.template.effects')} items={effects} />
    </div>
  );
}
