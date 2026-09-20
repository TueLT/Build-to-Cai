import React, { useState } from 'react';
import { Agent, TaskItem } from '../../types/cai-workspace';
import { HierarchyTree } from './HierarchyTree';
import { MultiAgentArchitectureDiagram } from './MultiAgentArchitectureDiagram';
import { MorphIcon } from '../common/MorphIcon';
import { Cpu, Info, Sliders, Shield, Network, Sparkles } from 'lucide';
import { MockDataNotice } from '../common/MockDataBadge';

interface StudioViewProps {
  agents: Agent[];
  tasks: TaskItem[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
}

export const StudioView: React.FC<StudioViewProps> = ({
  agents,
  tasks,
  selectedAgentId,
  onSelectAgent,
}) => {
  const [viewMode, setViewMode] = useState<'infographic' | 'tree'>('infographic');

  return (
    <div className="space-y-4">
      {/* Header with View Mode Switcher */}
      <div className="page-head flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Agent Studio</h1>
          <p className="text-sm text-[var(--muted-foreground)] mt-1">
            Visual topology and orchestration canvas for multi-agent delegation pipelines.
          </p>
        </div>

        {/* View Switcher */}
        <div className="flex items-center gap-1.5 p-1 bg-[var(--muted)]/50 border border-[var(--border)] rounded-xl self-stretch sm:self-auto">
          <button
            type="button"
            onClick={() => setViewMode('infographic')}
            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-medium transition-all ${
              viewMode === 'infographic'
                ? 'bg-[var(--card)] text-[var(--foreground)] shadow-sm font-semibold'
                : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
            }`}
          >
            <MorphIcon icon={Sparkles} size={14} className="text-cyan-500" />
            <span>Infographic Diagram</span>
          </button>
          <button
            type="button"
            onClick={() => setViewMode('tree')}
            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-medium transition-all ${
              viewMode === 'tree'
                ? 'bg-[var(--card)] text-[var(--foreground)] shadow-sm font-semibold'
                : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
            }`}
          >
            <MorphIcon icon={Network} size={14} />
            <span>Orchestration Nodes</span>
          </button>
        </div>
      </div>

      <MockDataNotice>
        Agent Studio đang chạy hoàn toàn trên <strong>dữ liệu mô phỏng</strong>: chưa có route cho
        danh sách tác tử, cấu hình (<span className="mono">/agents</span>) hay routine
        (<span className="mono">/routines</span>).
      </MockDataNotice>

      {/* Info notice */}
      <div className="flex items-center gap-2 p-3 bg-[var(--blue-soft)] text-[var(--blue)] rounded-lg text-xs">
        <MorphIcon icon={Info} size={16} className="flex-none" />
        <span>
          {viewMode === 'infographic'
            ? 'Interactive 3-tier (1-3-6) multi-agent architecture infographic. Click on any agent node to inspect telemetry and role assignment.'
            : 'Select any agent on the canvas to inspect its parameters, routing logic, tools, and execution boundaries in the right-hand panel.'}
        </span>
      </div>

      {/* Canvas View */}
      <div className="studio-canvas">
        {viewMode === 'infographic' ? (
          <MultiAgentArchitectureDiagram
            onSelectAgent={onSelectAgent}
          />
        ) : (
          <HierarchyTree
            agents={agents}
            tasks={tasks}
            selectedAgentId={selectedAgentId}
            onSelectAgent={onSelectAgent}
          />
        )}
      </div>

      {/* Topology summary cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2">
        <div className="p-4 rounded-xl border border-[var(--border)] bg-[var(--background)]">
          <div className="flex items-center gap-2 mb-2">
            <MorphIcon icon={Cpu} size={16} className="text-[var(--blue)]" />
            <strong className="text-xs font-semibold">Orchestration Model</strong>
          </div>
          <p className="text-xs text-[var(--muted-foreground)] leading-relaxed">
            Hierarchical multi-agent loop with LangGraph state checkpoints and deterministic router fallbacks.
          </p>
        </div>

        <div className="p-4 rounded-xl border border-[var(--border)] bg-[var(--background)]">
          <div className="flex items-center gap-2 mb-2">
            <MorphIcon icon={Shield} size={16} className="text-[var(--green)]" />
            <strong className="text-xs font-semibold">Human-in-the-Loop</strong>
          </div>
          <p className="text-xs text-[var(--muted-foreground)] leading-relaxed">
            Sensitive actions (publishing, external API calls) halt for explicit executive authorization.
          </p>
        </div>

        <div className="p-4 rounded-xl border border-[var(--border)] bg-[var(--background)]">
          <div className="flex items-center gap-2 mb-2">
            <MorphIcon icon={Sliders} size={16} className="text-[var(--amber)]" />
            <strong className="text-xs font-semibold">Context Compaction</strong>
          </div>
          <p className="text-xs text-[var(--muted-foreground)] leading-relaxed">
            Session history is distilled into structured lesson cards and persistent vector memories.
          </p>
        </div>
      </div>
    </div>
  );
};
