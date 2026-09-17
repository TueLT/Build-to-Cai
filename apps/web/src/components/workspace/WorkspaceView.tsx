import React, { useState } from 'react';
import { Agent, TaskItem, Persona } from '../../types/cai-workspace';
import { HierarchyTree } from './HierarchyTree';
import { NeedsAttention } from './NeedsAttention';
import { MorphIcon } from '../common/MorphIcon';
import { ArrowRight, Plus, Sparkles } from 'lucide';

interface WorkspaceViewProps {
  currentPersona: Persona;
  agents: Agent[];
  tasks: TaskItem[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
  onSelectTask: (task: TaskItem) => void;
  onViewAllTasks: () => void;
  onOpenStudio: () => void;
  onOpenNewTask: () => void;
  onAssignWork: (prompt: string) => void;
}

export const WorkspaceView: React.FC<WorkspaceViewProps> = ({
  currentPersona,
  agents,
  tasks,
  selectedAgentId,
  onSelectAgent,
  onSelectTask,
  onViewAllTasks,
  onOpenStudio,
  onOpenNewTask,
  onAssignWork,
}) => {
  const [promptText, setPromptText] = useState('');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!promptText.trim()) return;
    onAssignWork(promptText);
    setPromptText('');
  };

  return (
    <div className="space-y-6">
      {/* Header Greeting */}
      <div className="page-head flex items-start justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">
            Welcome back, {currentPersona.name}.
          </h1>
          <p className="text-sm text-[var(--muted-foreground)] mt-1">
            Your enterprise multi-agent fleet, organized in one place.
          </p>
        </div>
        <div className="actions">
          <button
            type="button"
            onClick={onOpenNewTask}
            className="btn primary flex items-center gap-1.5 shadow-sm"
          >
            <MorphIcon icon={Plus} size={16} />
            <span>New Task</span>
          </button>
        </div>
      </div>

      {/* Agent Team Hierarchy */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-[var(--foreground)]">Your Agent Team</h2>
            <span className="badge">Core team template</span>
          </div>
          <span className="text-xs text-[var(--muted-foreground)]">Shared with your team</span>
        </div>
        <HierarchyTree
          agents={agents}
          tasks={tasks}
          selectedAgentId={selectedAgentId}
          onSelectAgent={onSelectAgent}
          onOpenStudio={onOpenStudio}
        />
      </div>

      {/* Needs Attention Section */}
      <NeedsAttention
        tasks={tasks}
        agents={agents}
        onSelectTask={onSelectTask}
        onViewAllTasks={onViewAllTasks}
      />

      {/* Workspace Quick Composer */}
      <section className="pt-2">
        <form onSubmit={handleSubmit} className="workspace-composer">
          <MorphIcon icon={Sparkles} size={20} className="text-[var(--blue)] ml-1 flex-none" />
          <label className="sr-only" htmlFor="workspace-prompt">
            Describe work for your team
          </label>
          <input
            id="workspace-prompt"
            value={promptText}
            onChange={(e) => setPromptText(e.target.value)}
            placeholder="What would you like your team to work on? (e.g. Compare vendors for cloud migration)"
            className="text-sm"
          />
          <button type="submit" className="btn primary px-4 py-1.5 flex items-center gap-1.5">
            <span>Assign work</span>
            <MorphIcon icon={ArrowRight} size={14} />
          </button>
        </form>
        <p className="composer-hint text-xs text-[var(--muted-foreground)] mt-2">
          Nova (Team Coordinator) will decompose your request and delegate to specialist agents.
        </p>
      </section>
    </div>
  );
};
