import React, { useState } from 'react';
import { Agent, TaskItem, Persona } from '../../types/cai-workspace';
import { HierarchyTree } from './HierarchyTree';
import { NeedsAttention } from './NeedsAttention';
import { MorphIcon } from '../common/MorphIcon';
import { ArrowRight, Sparkles } from 'lucide';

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
  onOpenNewTask: _onOpenNewTask,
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
      <div className="page-head">
        <h1 className="text-xl font-bold tracking-tight">
          Welcome back, {currentPersona.name}.
        </h1>
      </div>

      {/* Agent Team Hierarchy Board */}
      <HierarchyTree
        agents={agents}
        tasks={tasks}
        selectedAgentId={selectedAgentId}
        onSelectAgent={onSelectAgent}
        onOpenStudio={onOpenStudio}
      />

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
