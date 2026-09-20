import React, { useState } from 'react';

/**
 * AgentSidebarSection
 * ---------------------------------------------------------------
 * Tái tạo lại 2 khối trong sidebar của file mockup cai-workspace.html:
 *   1) "Group chats"            (dòng ~214 trong file gốc)
 *   2) "Agents & conversations" (dòng ~215 trong file gốc)
 */

export type ConversationKind = 'handoff' | 'direct' | 'lounge' | 'group';

export interface ConversationItem {
  id: string;
  title: string;
  kind: ConversationKind;
  agents: string[];
}

export interface AgentSidebarItem {
  id: string;
  name: string;
  color?: string;
  status: string;
}

const KIND_LABEL: Record<ConversationKind, string> = {
  handoff: 'Agents only · Read only',
  direct: 'Shared conversation',
  lounge: 'People + agents',
  group: 'Shared working group',
};

const STATUS_LABEL: Record<string, string> = {
  running: 'Working',
  idle: 'Available',
  review: 'Needs approval',
  waiting: 'Needs input',
  progress: 'In progress',
  done: 'Done',
  planned: 'Planned',
  blocked: 'Blocked',
};

function IconPlus() {
  return (
    <svg viewBox="0 0 24 24" className="asb-icon" aria-hidden="true">
      <path d="M12 5v14M5 12h14" />
    </svg>
  );
}

function IconChevron({ open }: { open: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className="asb-icon asb-icon-sm"
      style={{ transform: open ? 'rotate(90deg)' : 'none' }}
      aria-hidden="true"
    >
      <path d="m9 6 6 6-6 6" />
    </svg>
  );
}

function IconKind({ kind }: { kind: ConversationKind }) {
  if (kind === 'handoff') {
    return (
      <svg viewBox="0 0 24 24" className="asb-icon" aria-hidden="true">
        <rect x="5" y="10" width="14" height="11" rx="2" />
        <path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2" />
      </svg>
    );
  }
  if (kind === 'direct') {
    return (
      <svg viewBox="0 0 24 24" className="asb-icon" aria-hidden="true">
        <path d="M21 11a8 8 0 0 1-8 8H7l-4 3V5a2 2 0 0 1 2-2h8a8 8 0 0 1 8 8Z" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" className="asb-icon" aria-hidden="true">
      <circle cx="9" cy="7" r="3" />
      <path d="M3 21v-3a6 6 0 0 1 12 0v3M16 4a3 3 0 0 1 0 6m2 5a5 5 0 0 1 3 4v2" />
    </svg>
  );
}

function Avatar({ name, color }: { name: string; color?: string }) {
  return (
    <span className={`asb-avatar ${color || ''}`}>
      {(name || '?').slice(0, 1)}
    </span>
  );
}

function ConversationRow({
  conversation,
  active,
  onSelect,
}: {
  conversation: ConversationItem;
  active: boolean;
  onSelect?: (c: ConversationItem) => void;
}) {
  return (
    <button
      type="button"
      className={`asb-conversation${active ? ' active' : ''}`}
      onClick={() => onSelect?.(conversation)}
      aria-current={active ? 'page' : undefined}
    >
      <IconKind kind={conversation.kind} />
      <span className="asb-conversation-text">
        <span className="asb-conversation-title">{conversation.title}</span>
        <span className="asb-conversation-sub">
          {KIND_LABEL[conversation.kind] || ''}
        </span>
      </span>
    </button>
  );
}

export interface AgentSidebarSectionProps {
  agents?: AgentSidebarItem[];
  conversations?: ConversationItem[];
  activeConversationId?: string | null;
  defaultExpandedAgentIds?: string[];
  onSelectConversation?: (c: ConversationItem) => void;
  onCreateGroup?: () => void;
  onCreateAgent?: () => void;
  onNewAgentConversation?: (agentId: string) => void;
}

export default function AgentSidebarSection({
  agents = SAMPLE_AGENTS,
  conversations = SAMPLE_CONVERSATIONS,
  activeConversationId = null,
  defaultExpandedAgentIds = [],
  onSelectConversation,
  onCreateGroup,
  onCreateAgent,
  onNewAgentConversation,
}: AgentSidebarSectionProps) {
  const [isGroupChatsOpen, setIsGroupChatsOpen] = useState(true);
  const [isAgentsOpen, setIsAgentsOpen] = useState(true);

  const [expanded, setExpanded] = useState<Set<string>>(
    () => new Set(defaultExpandedAgentIds)
  );

  const toggleAgent = (agentId: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(agentId)) {
        next.delete(agentId);
      } else {
        next.add(agentId);
      }
      return next;
    });
  };

  const groupChats = conversations.filter((c) =>
    ['group', 'lounge'].includes(c.kind)
  );

  return (
    <nav className="asb-root">
      {/* ---------- Group chats ---------- */}
      <div className="asb-section-head">
        <button
          type="button"
          className="asb-head-toggle"
          onClick={() => setIsGroupChatsOpen((prev) => !prev)}
          aria-expanded={isGroupChatsOpen}
        >
          <IconChevron open={isGroupChatsOpen} />
          <span>Group chats</span>
          <span className="asb-badge">{groupChats.length}</span>
        </button>
        <button
          type="button"
          className="asb-icon-button"
          aria-label="Create group chat"
          title="Create group chat"
          onClick={onCreateGroup}
        >
          <IconPlus />
        </button>
      </div>

      {isGroupChatsOpen && (
        <div className="asb-list">
          {groupChats.map((c) => (
            <ConversationRow
              key={c.id}
              conversation={c}
              active={c.id === activeConversationId}
              onSelect={onSelectConversation}
            />
          ))}
          {groupChats.length === 0 && (
            <p className="asb-empty">No group chats yet.</p>
          )}
        </div>
      )}

      {/* ---------- Agents & conversations ---------- */}
      <div className="asb-section-head">
        <button
          type="button"
          className="asb-head-toggle"
          onClick={() => setIsAgentsOpen((prev) => !prev)}
          aria-expanded={isAgentsOpen}
        >
          <IconChevron open={isAgentsOpen} />
          <span>Agents &amp; conversations</span>
          <span className="asb-badge">{agents.length}</span>
        </button>
        <button
          type="button"
          className="asb-icon-button"
          aria-label="Create agent"
          title="Create agent"
          onClick={onCreateAgent}
        >
          <IconPlus />
        </button>
      </div>

      {isAgentsOpen && (
        <div className="asb-list">
          {agents.map((agent) => {
            const open = expanded.has(agent.id);
            const threads = conversations.filter(
              (c) =>
                c.agents.includes(agent.id) &&
                ['direct', 'handoff'].includes(c.kind)
            );
            return (
              <div key={agent.id} className="asb-agent-block">
                <button
                  type="button"
                  className="asb-agent-toggle"
                  aria-expanded={open}
                  aria-controls={`asb-threads-${agent.id}`}
                  onClick={() => toggleAgent(agent.id)}
                >
                  <IconChevron open={open} />
                  <Avatar name={agent.name} color={agent.color} />
                  <span className="asb-agent-name">{agent.name}</span>
                  <span
                    className={`asb-status asb-status-${agent.status}`}
                    aria-label={STATUS_LABEL[agent.status] || agent.status}
                  >
                    <span className="asb-dot" />
                  </span>
                </button>

                {open && (
                  <div id={`asb-threads-${agent.id}`} className="asb-agent-threads">
                    {threads.map((c) => (
                      <ConversationRow
                        key={c.id}
                        conversation={c}
                        active={c.id === activeConversationId}
                        onSelect={onSelectConversation}
                      />
                    ))}
                    <button
                      type="button"
                      className="asb-new-thread"
                      onClick={() => onNewAgentConversation?.(agent.id)}
                    >
                      <IconPlus />
                      New conversation
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <style>{CSS}</style>
    </nav>
  );
}

/* ------------------------------------------------------------------ */
/* Dữ liệu mẫu, lấy đúng nội dung/màu từ file cai-workspace.html gốc   */
/* ------------------------------------------------------------------ */

export const SAMPLE_AGENTS: AgentSidebarItem[] = [
  { id: 'nova', name: 'Nova', color: '', status: 'running' },
  { id: 'atlas', name: 'Atlas', color: 'blue', status: 'running' },
  { id: 'sage', name: 'Sage', color: 'green', status: 'waiting' },
  { id: 'quill', name: 'Quill', color: 'purple', status: 'review' },
];

export const SAMPLE_CONVERSATIONS: ConversationItem[] = [
  {
    id: 'working-group',
    title: 'Vendor working group',
    kind: 'group',
    agents: ['nova', 'atlas', 'sage'],
  },
  {
    id: 'lounge',
    title: 'Team lounge',
    kind: 'lounge',
    agents: ['nova', 'atlas', 'sage', 'quill'],
  },
  {
    id: 'atlas-comparison',
    title: 'Vendor comparison',
    kind: 'direct',
    agents: ['atlas'],
  },
  {
    id: 'atlas-digest',
    title: 'Research digest',
    kind: 'direct',
    agents: ['atlas'],
  },
  {
    id: 'quill-guide',
    title: 'Onboarding guide',
    kind: 'direct',
    agents: ['quill'],
  },
  {
    id: 'source-handoff',
    title: 'Source handoff',
    kind: 'handoff',
    agents: ['atlas'],
  },
];

/* ------------------------------------------------------------------ */
/* CSS — chuyển thể từ .sidebar-section / .conversation / .agent-*     */
/* ------------------------------------------------------------------ */
const CSS = `
.asb-root{
  --asb-border: var(--border, #e5e5e5);
  --asb-muted: var(--muted-foreground, #6b6b6b);
  --asb-fg: var(--foreground, #171717);
  --asb-accent: var(--secondary, #efefef);
  --asb-bg: var(--background, #ffffff);
  --asb-blue: var(--blue, #2f6feb); --asb-blue-soft: var(--blue-soft, #e8effe);
  --asb-green: var(--green, #1a8a4c); --asb-green-soft: var(--green-soft, #e6f6ec);
  --asb-purple: #7c4fd6; --asb-purple-soft: #efe8fc;
  --asb-amber: var(--amber, #b9770e); --asb-amber-soft: var(--amber-soft, #fbf0dc);
  font-size:14px;
  color:var(--asb-fg);
}
[data-theme="dark"] .asb-root{
  --asb-purple:#a78bfa; --asb-purple-soft:rgba(167, 139, 250, 0.15);
}
.asb-section-head{
  display:flex;align-items:center;justify-content:space-between;
  color:var(--asb-muted);font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:0.04em;
  padding:14px 6px 6px;
}
.asb-head-toggle{
  display:inline-flex;align-items:center;gap:6px;
  background:transparent;border:0;color:inherit;font:inherit;font-size:11px;font-weight:600;
  text-transform:uppercase;letter-spacing:0.04em;cursor:pointer;padding:2px 4px;border-radius:6px;
  transition:all 0.15s ease;
}
.asb-head-toggle:hover{background:var(--asb-accent);color:var(--asb-fg)}
.asb-badge{
  font-size:10px;padding:1px 5px;border-radius:9999px;
  background:var(--asb-accent);color:var(--asb-muted);font-weight:600;line-height:1.2;
}
.asb-list{display:flex;flex-direction:column;gap:1px}
.asb-empty{color:var(--asb-muted);font-size:12px;padding:4px 8px}

.asb-icon-button{
  display:inline-flex;align-items:center;justify-content:center;
  width:24px;height:24px;border-radius:6px;color:var(--asb-muted);border:0;background:transparent;cursor:pointer;
  transition:all 0.15s ease;
}
.asb-icon-button:hover{background:var(--asb-accent);color:var(--asb-fg)}

.asb-icon{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex:none}
.asb-icon-sm{width:12px;height:12px;flex:none}

.asb-conversation{
  display:flex;align-items:center;gap:8px;width:100%;text-align:left;
  padding:6px 8px;border-radius:8px;border:0;background:transparent;color:inherit;cursor:pointer;
  transition:background 0.15s ease;
}
.asb-conversation:hover,.asb-conversation.active{background:var(--asb-accent)}
.asb-conversation-text{display:flex;flex-direction:column;min-width:0;flex:1}
.asb-conversation-title{
  font-size:12px;font-weight:500;max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;line-height:1.3;
}
.asb-conversation-sub{font-size:10px;color:var(--asb-muted);line-height:1.2}

.asb-avatar{
  width:22px;height:22px;border-radius:6px;background:var(--asb-accent);color:var(--asb-muted);
  display:inline-flex;align-items:center;justify-content:center;flex:none;font-size:11px;font-weight:700;
}
.asb-avatar.blue{background:var(--asb-blue-soft);color:var(--asb-blue)}
.asb-avatar.green{background:var(--asb-green-soft);color:var(--asb-green)}
.asb-avatar.purple{background:var(--asb-purple-soft);color:var(--asb-purple)}
.asb-avatar.amber{background:var(--asb-amber-soft);color:var(--asb-amber)}

.asb-agent-block{margin-bottom:1px}
.asb-agent-toggle{
  display:flex;align-items:center;gap:7px;width:100%;min-height:32px;
  padding:4px 8px;border-radius:8px;border:0;background:transparent;color:inherit;cursor:pointer;
  transition:background 0.15s ease;
}
.asb-agent-toggle:hover{background:var(--asb-accent)}
.asb-agent-name{flex:1;text-align:left;font-size:12px;font-weight:500}

.asb-status{display:inline-flex;align-items:center;color:var(--asb-muted)}
.asb-dot{width:6px;height:6px;border-radius:50%;background:currentColor;display:inline-block}
.asb-status-running,.asb-status-progress{color:var(--asb-blue)}
.asb-status-review{color:var(--asb-purple)}
.asb-status-waiting{color:var(--asb-amber)}
.asb-status-done{color:var(--asb-green)}

.asb-agent-threads{
  margin:2px 0 6px 16px;border-left:1px solid var(--asb-border);padding-left:6px;
  display:flex;flex-direction:column;gap:1px;
}
.asb-agent-threads .asb-conversation{padding:5px 6px}
.asb-agent-threads .asb-conversation-title{font-size:11.5px;max-width:145px}
.asb-agent-threads .asb-conversation-sub{font-size:10px}

.asb-new-thread{
  display:inline-flex;align-items:center;gap:6px;font-size:11px;color:var(--asb-muted);
  border:0;background:transparent;padding:5px 6px;border-radius:6px;cursor:pointer;
  transition:all 0.15s ease;
}
.asb-new-thread:hover{background:var(--asb-accent);color:var(--asb-fg)}
.asb-new-thread .asb-icon{width:12px;height:12px}
`;
