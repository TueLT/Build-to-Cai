import React, { useState } from 'react';
import { Agent } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { Search, ChevronRight } from 'lucide';
import { MockDataNotice } from '../common/MockDataBadge';

interface AgentsViewProps {
  agents: Agent[];
  onSelectAgent: (id: string) => void;
}

export const AgentsView: React.FC<AgentsViewProps> = ({ agents, onSelectAgent }) => {
  const [search, setSearch] = useState('');

  const filteredAgents = agents.filter(
    (a) =>
      a.name.toLowerCase().includes(search.toLowerCase()) ||
      a.role.toLowerCase().includes(search.toLowerCase()) ||
      a.skills.some((s) => s.toLowerCase().includes(search.toLowerCase()))
  );

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="page-head flex items-start justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Agents & Fleet Templates</h1>
          <p className="text-sm text-[var(--muted-foreground)] mt-1">
            Configure roles, capabilities, and governance policies for each autonomous agent.
          </p>
        </div>
      </div>

      <MockDataNotice>
        Danh sách tác tử dưới đây là <strong>dữ liệu mô phỏng</strong>:{' '}
        <span className="mono">GET /api/v1/agents</span> và{' '}
        <span className="mono">/agents/&#123;id&#125;/configuration</span> còn trả 501 (Spec 007 chưa
        triển khai), nên chưa có hồ sơ tác tử thật để hiển thị.
      </MockDataNotice>

      {/* Search */}
      <div className="search-field flex items-center max-w-sm">
        <MorphIcon icon={Search} size={16} className="mr-2" />
        <input
          type="text"
          placeholder="Filter agents by name, role or skill…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>

      {/* Grid of Agent cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {filteredAgents.map((agent) => (
          <div
            key={agent.id}
            onClick={() => onSelectAgent(agent.id)}
            className="p-4 rounded-xl border border-[var(--border)] bg-[var(--background)] hover:border-[var(--blue)] transition-all cursor-pointer flex flex-col justify-between"
          >
            <div>
              <div className="flex items-center justify-between mb-3">
                <div className="flex items-center gap-2.5">
                  <div className="w-9 h-9 rounded-lg bg-[var(--blue-soft)] text-[var(--blue)] font-bold flex items-center justify-center text-sm">
                    {agent.name.slice(0, 2).toUpperCase()}
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold text-[var(--foreground)]">{agent.name}</h3>
                    <p className="text-xs text-[var(--muted-foreground)]">{agent.role}</p>
                  </div>
                </div>
                <span className={`status ${agent.status}`}>
                  <span className="dot" />
                  <span className="capitalize">{agent.status}</span>
                </span>
              </div>

              <p className="text-xs text-[var(--muted-foreground)] line-clamp-3 leading-relaxed mb-4">
                {agent.description}
              </p>

              <div className="space-y-2 text-xs border-t border-[var(--border)] pt-3">
                <div className="flex items-center justify-between">
                  <span className="text-[var(--muted-foreground)]">Scope:</span>
                  <span className="badge">{agent.scope}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[var(--muted-foreground)]">Routines:</span>
                  <span>{agent.routines.length} scheduled</span>
                </div>
                <div className="flex items-center gap-1.5 flex-wrap pt-1">
                  {agent.tools.map((tl) => (
                    <span key={tl} className="badge blue">{tl}</span>
                  ))}
                </div>
              </div>
            </div>

            <div className="mt-4 pt-2 border-t border-[var(--border)]/60 flex items-center justify-between text-xs text-[var(--blue)] font-medium">
              <span>View details & permissions</span>
              <MorphIcon icon={ChevronRight} size={14} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
