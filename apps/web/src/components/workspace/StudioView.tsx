import React from 'react';
import { Agent, TaskItem } from '../../types/cai-workspace';
import { HierarchyTree } from './HierarchyTree';
import { MorphIcon } from '../common/MorphIcon';
import { Cpu, Info, Sliders, Shield } from 'lucide';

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
  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="page-head flex items-start justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Agent Studio</h1>
          <p className="text-sm text-[var(--muted-foreground)] mt-1">
            Visual topology and orchestration canvas for multi-agent delegation pipelines.
          </p>
        </div>
      </div>

      {/* Info notice */}
      <div className="flex items-center gap-2 p-3 bg-[var(--blue-soft)] text-[var(--blue)] rounded-lg text-xs">
        <MorphIcon icon={Info} size={16} className="flex-none" />
        <span>
          Select any agent on the canvas to inspect its parameters, routing logic, tools, and execution boundaries in the right-hand panel.
        </span>
      </div>

      {/* Canvas */}
      <div className="studio-canvas">
        <HierarchyTree
          agents={agents}
          tasks={tasks}
          selectedAgentId={selectedAgentId}
          onSelectAgent={onSelectAgent}
        />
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
