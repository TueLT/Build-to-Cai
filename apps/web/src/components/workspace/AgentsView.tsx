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

const TIER_HEADING: Record<string, string> = {
  '1': 'Tầng 1 · Điều phối',
  '2': 'Tầng 2 · Quản lý',
  '3': 'Tầng 3 · Nhân viên',
  other: 'Khác',
};

const AGENT_STATUS_LABEL: Record<string, string> = {
  running: 'Đang chạy',
  waiting: 'Đang chờ',
  review: 'Đang kiểm tra',
  idle: 'Rảnh',
};

const AGENT_STATUS_PILL_BG: Record<string, string> = {
  running: 'bg-[var(--blue-soft)]',
  waiting: 'bg-[var(--amber-soft)]',
  review: 'bg-[var(--purple-soft)]',
  idle: 'bg-[var(--muted)]',
};

function getTierGroupKey(agent: Agent): string {
  const match = agent.tier?.match(/Tầng (\d)/);
  return match ? match[1] : 'other';
}

export const AgentsView: React.FC<AgentsViewProps> = ({ agents, onSelectAgent }) => {
  const [search, setSearch] = useState('');

  const filteredAgents = agents.filter(
    (a) =>
      a.name.toLowerCase().includes(search.toLowerCase()) ||
      a.role.toLowerCase().includes(search.toLowerCase()) ||
      a.skills.some((s) => s.toLowerCase().includes(search.toLowerCase()))
  );

  const tierGroups = ['1', '2', '3', 'other']
    .map((key) => ({ key, agents: filteredAgents.filter((a) => getTierGroupKey(a) === key) }))
    .filter((group) => group.agents.length > 0);

  // Đại diện 3 tầng cho cụm mascot ở header — lấy agent thật đầu tiên của mỗi tầng, không bịa nhân vật.
  const tierRepresentatives = ['1', '2', '3']
    .map((key) => agents.find((a) => getTierGroupKey(a) === key))
    .filter((a): a is Agent => Boolean(a));

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="page-head flex items-start gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Đội ngũ Agent</h1>
          <p className="text-base text-[var(--muted-foreground)] mt-1.5 max-w-2xl">
            Danh sách các "nhân viên ảo" đang làm việc trong hệ thống, chia theo 3 tầng tổ chức —
            mỗi agent đảm nhận một vai trò riêng như{' '}
            <span className="badge blue">phân tích dữ liệu</span>{' '}
            <span className="badge purple">gửi thông báo</span>{' '}
            <span className="badge amber">kiểm tra chất lượng</span>. Bấm vào một agent để xem chi
            tiết công việc và quyền hạn.
          </p>
        </div>
      </div>

      {/* Search */}
      <div className="flex items-center gap-3 flex-wrap">
        <div className="search-field flex items-center max-w-sm text-base">
          <MorphIcon icon={Search} size={18} className="mr-2" />
          <input
            type="text"
            className="text-base"
            placeholder="Tìm theo tên, vai trò hoặc kỹ năng…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <span className="text-sm font-medium text-[var(--blue)] bg-[var(--blue-soft)] rounded-full px-2.5 py-1">
          {filteredAgents.length}/{agents.length} agent
        </span>
      </div>

      {/* Grid of Agent cards, nhóm theo tầng tổ chức */}
      {filteredAgents.length === 0 ? (
        <div className="p-8 rounded-xl border border-dashed border-[var(--border)] text-center text-sm text-[var(--muted-foreground)]">
          Không tìm thấy agent nào khớp với "{search}". Thử xoá bớt từ khoá tìm kiếm.
        </div>
      ) : (
        tierGroups.map((group) => (
          <div key={group.key} className="space-y-3">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
              {TIER_HEADING[group.key]}
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {group.agents.map((agent) => (
                <div
                  key={agent.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => onSelectAgent(agent.id)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onSelectAgent(agent.id);
                    }
                  }}
                  className="p-4 rounded-xl border border-[var(--border)] bg-[var(--background)] hover:border-[var(--blue)] transition-all cursor-pointer flex flex-col justify-between outline-none focus-visible:ring-2 focus-visible:ring-[var(--blue)] focus-visible:ring-offset-2"
                >
                  <div>
                    <div className="flex items-center justify-between mb-3">
                      <PixelMascotAvatar frame={agent.frame} scheme={agent.scheme} size={64} className="flex-none" />
                      <span
                        className={`status ${agent.status} text-sm px-2 py-1 rounded-full font-medium ${AGENT_STATUS_PILL_BG[agent.status] ?? ''}`}
                      >
                        <span className="dot" />
                        <span>{AGENT_STATUS_LABEL[agent.status] ?? agent.status}</span>
                      </span>
                    </div>

                    <div className="flex flex-col items-start text-left mb-3">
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
          </div>
        ))
      )}

      <MockDataNotice>
        Danh sách agent bên trên là <strong>dữ liệu minh họa</strong>, chưa lấy từ hệ thống thật.
      </MockDataNotice>
    </div>
  );
};
