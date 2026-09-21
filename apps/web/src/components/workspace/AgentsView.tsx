import React, { useState } from 'react';
import { Agent } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { Search, ChevronRight } from 'lucide';
import { MockDataNotice } from '../common/MockDataBadge';
import { PixelMascotAvatar } from './PixelMascotSvgNode';
import { getTagDefinition } from '../../data/tagGlossary';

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
          <h1 className="text-3xl font-bold tracking-tight">Đội ngũ Agent</h1>
          <p className="text-base text-[var(--muted-foreground)] mt-1.5">
            Danh sách các "nhân viên ảo" đang làm việc trong hệ thống — mỗi agent đảm nhận một vai
            trò riêng (ví dụ: phân tích dữ liệu, gửi thông báo, kiểm tra chất lượng...). Bấm vào
            một agent để xem chi tiết công việc và quyền hạn.
          </p>
        </div>
      </div>

      {/* Search */}
      <div className="search-field flex items-center max-w-sm text-base">
        <MorphIcon icon={Search} size={18} className="mr-2" />
        <input
          type="text"
          className="text-base"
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
              <div className="flex items-center justify-end mb-2">
                <span className={`status ${agent.status} text-sm`}>
                  <span className="dot" />
                  <span className="capitalize">{agent.status}</span>
                </span>
              </div>

              <div className="flex flex-col items-center text-center mb-3">
                <PixelMascotAvatar frame={agent.frame} scheme={agent.scheme} size={64} className="mb-2" />
                <h3 className="text-base font-semibold text-[var(--foreground)]">{agent.name}</h3>
                <p className="text-sm text-[var(--muted-foreground)]">{agent.role}</p>
              </div>

              <p className="text-sm text-[var(--muted-foreground)] line-clamp-2 leading-relaxed mb-3">
                {agent.description}
              </p>

              <div className="space-y-2 text-sm border-t border-[var(--border)] pt-3">
                <div className="flex flex-col items-start gap-1.5">
                  <span className="badge text-sm">{agent.scope}</span>
                  <span className="text-[var(--muted-foreground)]">
                    {agent.routines.length} routine đang chạy
                  </span>
                </div>
                <div className="flex items-center gap-1.5 flex-wrap pt-1">
                  {agent.tools.slice(0, 3).map((tl) => (
                    <span key={tl} className="badge blue text-sm" title={getTagDefinition(tl)}>{tl}</span>
                  ))}
                  {agent.tools.length > 3 && (
                    <span className="badge text-sm">+{agent.tools.length - 3}</span>
                  )}
                </div>
              </div>
            </div>

            <div className="mt-4 pt-2 border-t border-[var(--border)]/60 flex items-center justify-between text-sm text-[var(--blue)] font-medium">
              <span>Xem chi tiết</span>
              <MorphIcon icon={ChevronRight} size={14} />
            </div>
          </div>
        ))}
      </div>

      <MockDataNotice>
        Danh sách agent bên trên là <strong>dữ liệu minh họa</strong>, chưa lấy từ hệ thống thật.
      </MockDataNotice>
    </div>
  );
};
