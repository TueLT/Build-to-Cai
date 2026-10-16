/**
 * Chip trong chữ của agent (Spec 082) và link `cai:` trong app (Spec 083).
 *
 * - `EntityChipsProvider` (cấp App): từ điển agent (id, tên hiển thị, mã ngắn như "A02") từ danh bạ, skill (id) khi viewer
 *   mở được trang Template, và `T-n` khi viewer dùng được Tickets. Agent mở hồ sơ qua `useOpenAgentProfile` (khung phải ở
 *   màn hội thoại, Inspector ở trang khác); skill mở trang Template ở đúng skill; ticket mở trang ticket.
 * - `EntityChipsScope` (màn hội thoại): thêm token riêng của hội thoại (`#n` việc của viewer, agent/skill đang đề xuất).
 *   Token của cấp ngoài đứng trước nên agent thật thắng bản đề xuất cùng id.
 *
 * Chip chỉ hiện tên vốn đã thấy được (danh bạ, thẻ duyệt viewer đang xem); trang đích vẫn tự kiểm quyền.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { ArrowUpRight, Hash, MessageSquare, Sparkles, Ticket, X } from 'lucide';
import { getApproval, getTemplateConfig, type ApprovalView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { EntityChipsContext, useEntityChips, type EntityChips } from '../common/entityChipsContext';
import type { EntityToken } from '../common/entityTokens';
import { MorphIcon, type LucideOrMorphIcon } from '../common/MorphIcon';
import { caiRoute, parseCaiLink, type CaiTarget } from '../../lib/caiLinks';
import { MASCOT_COLORS } from '../../lib/caiMascotSprite';
import { agentMascotColor } from './MultiAgentArchitectureDiagram';
import { useRefDescription, useRefDisplay } from './identityDisplay';
import { useOpenAgentProfile } from './agentProfileLink';
import { useTicketAccess } from './accessProbes';
import { proposedEntities, type ProposedEntity } from './proposedEntities';

interface SkillInfo {
  skill_id: string;
  name: string;
  description: string;
}

/** Mã ngắn ở đầu tên agent ("A02 Tình trạng xe" → "A02"): agent hay được gọi bằng mã này trong câu. */
const SHORT_CODE = /^[A-Z]{1,3}\d{1,4}$/;

function agentTokens(id: string, name: string): EntityToken[] {
  const ref = `agent:${id}`;
  const short = name.trim().split(/\s+/)[0] ?? '';
  return [id, name.trim(), SHORT_CODE.test(short) ? short : ''].filter(Boolean).map((token) => ({ token, ref }));
}

/** Nhãn nhỏ có icon; có `onClick` thì là nút. */
function Chip({ icon, text, title, entity, proposed, onClick }: {
  icon: LucideOrMorphIcon; text: React.ReactNode; title?: string; entity: string; proposed?: boolean; onClick?: () => void;
}) {
  const className = `entity-chip${proposed ? ' proposed' : ''}`;
  const content = <><MorphIcon icon={icon} size={12} />{text}</>;
  return onClick ? (
    <button type="button" className={className} title={title} data-testid="entity-chip" data-entity={entity} onClick={onClick}>
      {content}
    </button>
  ) : <span className={className} title={title} data-testid="entity-chip" data-entity={entity}>{content}</span>;
}

/** Agent: kiểu @nhắc (chữ màu mascot), không "@"; chữ là id thì hiện tên hiển thị. */
export function AgentChip({ id, text, proposed, title, onClick }: {
  id: string; text: string; proposed?: boolean; title?: string; onClick?: () => void;
}) {
  const refDisplay = useRefDisplay();
  const describe = useRefDescription();
  const openProfile = useOpenAgentProfile();
  const mascot = MASCOT_COLORS[agentMascotColor(id)];
  const style = { '--mention': mascot.T, '--mention-dark': mascot.A } as React.CSSProperties;
  const label = text === id && !proposed ? refDisplay(id).label : text;
  const open = onClick ?? (openProfile ? () => openProfile(id) : undefined);
  const props = {
    className: `mention mention-agent entity-agent${proposed ? ' proposed' : ''}`, style,
    title: title ?? (describe(id) || refDisplay(id).label), 'data-testid': 'entity-chip', 'data-entity': `agent:${id}`,
  };
  return open ? <button type="button" {...props} onClick={open}>{label}</button> : <span {...props}>{label}</span>;
}

function SkillChip({ id, text, description }: { id: string; text: string; description?: string }) {
  const navigate = useNavigate();
  return (
    <Chip icon={Sparkles} text={text} title={description || id} entity={`skill:${id}`}
      onClick={() => navigate('/template', { state: { focusSkill: id, nonce: Date.now() } })} />
  );
}

function TicketChip({ number, text }: { number: number; text: string }) {
  const navigate = useNavigate();
  return <Chip icon={Ticket} text={text} entity={`ticket:${number}`} onClick={() => navigate(`/tickets/${number}`)} />;
}

const LINK_ICONS: Record<CaiTarget['kind'], LucideOrMorphIcon> = { ticket: Ticket, conversation: MessageSquare, page: ArrowUpRight };

/** Link `cai:` hợp lệ → chip điều hướng trong app (không mở tab mới); không hợp lệ → nhãn thường. */
function CaiLinkChip({ href, label }: { href: string; label: React.ReactNode }) {
  const navigate = useNavigate();
  const target = parseCaiLink(href);
  if (!target) return <>{label}</>;
  const route = caiRoute(target);
  return (
    <Chip icon={LINK_ICONS[target.kind]} text={label} entity={href.trim()}
      onClick={() => navigate(route.path, route.state ? { state: route.state } : undefined)} />
  );
}

/** Việc `#n` của viewer trong hội thoại. */
export function TaskChip({ number, text, onClick }: { number: number; text: string; onClick?: () => void }) {
  return <Chip icon={Hash} text={text.replace(/^#/, '')} entity={`task:${number}`} onClick={onClick} />;
}

/** Agent/skill chỉ có trong đề xuất Template đang chờ: viền đứt, tooltip "Đề xuất, chưa tạo". */
export function ProposedChip({ entity, text, onClick }: { entity: ProposedEntity; text: string; onClick: () => void }) {
  const { t } = useTranslation();
  const title = t('entityChips.proposedTitle', { name: entity.name || entity.id });
  return entity.section === 'agents'
    ? <AgentChip id={entity.id} text={text === entity.id && entity.name ? entity.name : text} proposed title={title} onClick={onClick} />
    : <Chip icon={Sparkles} text={text} title={title} entity={`skill:${entity.id}`} proposed onClick={onClick} />;
}

export function EntityChipsProvider({ devUser, templateAccess, children }: {
  devUser: string;
  /** Viewer vào được trang Template (Quản trị): mới tải danh sách skill để làm chip skill. */
  templateAccess: boolean;
  children: React.ReactNode;
}) {
  const { agents, members } = useDirectory();
  const tickets = useTicketAccess(devUser);
  // Trang Template cần `role.manage` và môi trường có config editor: không tải được (403…) thì không có chip skill.
  const skillsResource = useApiResource<SkillInfo[]>(
    (signal) => (templateAccess
      ? getTemplateConfig({ devUser, signal }).then((config) => config.content.skills.map((skill) => ({
        skill_id: String(skill.skill_id ?? ''), name: String(skill.name ?? ''), description: String(skill.description ?? ''),
      })).filter((skill) => skill.skill_id)).catch(() => [])
      : Promise.resolve([])),
    [devUser, templateAccess], undefined, templateAccess ? `entity-chips:skills:${devUser}` : undefined,
  );
  const skills = skillsResource.data;
  const skillById = React.useMemo(() => new Map((skills ?? []).map((skill) => [skill.skill_id, skill])), [skills]);
  const tokens = React.useMemo(() => {
    const list: EntityToken[] = agents.flatMap((agent) => agentTokens(agent.agent_id, agent.name));
    members.forEach((member, id) => { if (member.kind === 'agent') list.push(...agentTokens(id, member.display_name)); });
    skillById.forEach((_, id) => list.push({ token: id, ref: `skill:${id}` }));
    return list;
  }, [agents, members, skillById]);
  const render = React.useCallback((ref: string, text: string): React.ReactNode => {
    const at = ref.indexOf(':');
    const kind = ref.slice(0, at);
    const id = ref.slice(at + 1);
    if (kind === 'agent') return <AgentChip id={id} text={text} />;
    if (kind === 'skill') return <SkillChip id={id} text={text} description={skillById.get(id)?.description} />;
    if (kind === 'ticket') return <TicketChip number={Number(id)} text={text} />;
    return text;
  }, [skillById]);
  const value = React.useMemo<EntityChips>(() => ({ tokens, tickets, render, renderLink: renderCaiLink }),
    [tokens, tickets, render]);
  return <EntityChipsContext.Provider value={value}>{children}</EntityChipsContext.Provider>;
}

function renderCaiLink(href: string, label: React.ReactNode): React.ReactNode {
  return <CaiLinkChip href={href} label={label} />;
}

/** Token riêng của một phạm vi (màn hội thoại). `render` trả undefined cho ref không thuộc phạm vi → cấp ngoài vẽ. */
export function EntityChipsScope({ tokens, render, children }: {
  tokens: readonly EntityToken[];
  render: (ref: string, text: string) => React.ReactNode | undefined;
  children: React.ReactNode;
}) {
  const parent = useEntityChips();
  const value = React.useMemo<EntityChips>(() => ({
    tokens: parent ? [...parent.tokens, ...tokens] : tokens,
    tickets: parent?.tickets ?? false,
    render: (ref, text) => render(ref, text) ?? (parent ? parent.render(ref, text) : text),
    renderLink: parent?.renderLink ?? ((_href, label) => label),
  }), [parent, tokens, render]);
  return <EntityChipsContext.Provider value={value}>{children}</EntityChipsContext.Provider>;
}

/** Skill ở hồ sơ agent: chip mở trang Template khi viewer có chip skill, không thì nhãn như cũ. */
export function SkillName({ id }: { id: string }) {
  const chips = useEntityChips();
  const known = chips?.tokens.some((token) => token.ref === `skill:${id}`);
  return known ? <>{chips!.render(`skill:${id}`, id)}</> : <span className="badge">{id}</span>;
}

/** Khung phải: agent mới trong một đề xuất Template chưa duyệt (YAML đề xuất + nút mở thẻ duyệt). */
export function ProposedEntityPanel({ entity, onClose, onOpenApproval }: {
  entity: ProposedEntity; onClose: () => void; onOpenApproval: (proposalId: string) => void;
}) {
  const { t } = useTranslation();
  const name = entity.name || entity.id;
  return (
    <aside aria-label={t('entityChips.proposedRegion', { name })} data-testid="proposed-entity-panel"
      className="flex h-full min-h-0 w-full flex-col">
      <header className="flex items-center gap-2 border-b border-[var(--border)] px-4 py-2.5">
        <h2 className="min-w-0 flex-1 truncate text-[length:var(--chat-title)] font-bold text-[var(--foreground)]">{name}</h2>
        <span className="badge">{t('entityChips.proposedBadge')}</span>
        <button type="button" onClick={onClose} aria-label={t('conversation.sidePanel.close')} title={t('conversation.sidePanel.close')}
          className="grid h-7 w-7 flex-none place-items-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
          <MorphIcon icon={X} size={15} />
        </button>
      </header>
      <div className="no-scrollbar min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-3 text-sm">
        <p className="text-[var(--muted-foreground)]">{t('entityChips.proposedIntro')}</p>
        <pre className="mono overflow-x-auto whitespace-pre-wrap rounded-xl bg-[var(--secondary)] px-3.5 py-2.5 text-xs">{entity.yaml}</pre>
        <button type="button" className="btn !h-8 !px-3 text-xs" onClick={() => onOpenApproval(entity.proposalId)}>
          {t('entityChips.openApproval')}
        </button>
      </div>
    </aside>
  );
}

/** Một thẻ duyệt `template_update` trong hội thoại; `key` đổi khi thẻ được quyết định để đọc lại trạng thái. */
export interface ProposalRef {
  proposalId: string;
  key: string;
}

export interface LoadedProposal {
  status: ApprovalView['status'] | 'unknown';
  entities: ProposedEntity[];
}

/** Đọc các thẻ duyệt (mỗi `key` một lần) để lấy agent/skill mới trong đề xuất; lỗi (hết quyền, đã xóa) → không có gì. */
export function useProposedEntities(refs: readonly ProposalRef[], devUser: string): LoadedProposal[] {
  const [loaded, setLoaded] = React.useState<ReadonlyMap<string, LoadedProposal>>(new Map());
  const requested = React.useRef(new Set<string>());
  const mounted = React.useRef(true);
  React.useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const wanted = refs.map((ref) => ref.key).join('|');
  React.useEffect(() => {
    for (const ref of refs) {
      const key = `${devUser}|${ref.key}`;
      if (requested.current.has(key)) continue;
      requested.current.add(key);
      getApproval(ref.proposalId, { devUser })
        .then((view): LoadedProposal => ({ status: view.status, entities: proposedEntities(view.proposal_id, view.template_update) }))
        .catch((): LoadedProposal => ({ status: 'unknown', entities: [] }))
        .then((result) => { if (mounted.current) setLoaded((current) => new Map(current).set(key, result)); });
    }
  }, [wanted, devUser]);
  return React.useMemo(() => refs.flatMap((ref) => loaded.get(`${devUser}|${ref.key}`) ?? []), [wanted, devUser, loaded]);
}
