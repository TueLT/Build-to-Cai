import React, { useState } from 'react';
import { Agent, TaskItem, SourceItem, Persona } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { X, CheckCircle2, Circle, Clock, ShieldCheck } from 'lucide';
import { PixelMascotAvatar } from './PixelMascotSvgNode';

interface InspectorProps {
  selectedAgent: Agent | null;
  selectedTask: TaskItem | null;
  onClose: () => void;
  onSelectAgent: (id: string) => void;
  onSelectTask: (task: TaskItem) => void;
  allAgents: Agent[];
  allTasks: TaskItem[];
  sources: Record<string, SourceItem>;
  currentPersona: Persona;
  onApproveTask?: (taskId: string) => void;
  onResolveTask?: (taskId: string) => void;
}

export const Inspector: React.FC<InspectorProps> = ({
  selectedAgent,
  selectedTask,
  onClose,
  onSelectAgent,
  onSelectTask,
  allAgents,
  allTasks,
  sources,
  onApproveTask,
  onResolveTask,
}) => {
  const [activeTab, setActiveTab] = useState<'profile' | 'work' | 'routines'>('profile');

  if (!selectedAgent && !selectedTask) {
    return null;
  }

  // If a task is selected, show Task Inspection
  if (selectedTask) {
    const assignedAgent = allAgents.find((a) => a.id === selectedTask.agent);
    return (
      <aside className="inspector">
        <div className="inspect-header flex items-center justify-between pb-3 border-b border-[var(--border)] mb-4">
          <div className="flex items-center gap-2">
            <span className="mono text-xs font-semibold text-[var(--muted-foreground)]">{selectedTask.id}</span>
            <span className={`status ${selectedTask.status}`}>
              <span className="dot" />
              <span className="capitalize">{selectedTask.status}</span>
            </span>
          </div>
          <button type="button" onClick={onClose} className="icon-button" title="Close" aria-label="Close">
            <MorphIcon icon={X} size={16} />
          </button>
        </div>

        <div className="space-y-4">
          <div>
            <h2 className="text-base font-semibold leading-snug">{selectedTask.title}</h2>
            <p className="text-xs text-[var(--muted-foreground)] mt-1">
              Assigned to{' '}
              <button
                type="button"
                onClick={() => assignedAgent && onSelectAgent(assignedAgent.id)}
                className="font-medium text-[var(--blue)] hover:underline"
              >
                {assignedAgent?.name} ({assignedAgent?.role})
              </button>
            </p>
          </div>

          <div className="text-xs leading-relaxed text-[var(--muted-foreground)] bg-[var(--sidebar)] p-3 rounded-lg border border-[var(--border)]">
            <strong className="block text-[var(--foreground)] mb-1 font-medium">Overview</strong>
            {selectedTask.summary}
          </div>

          {/* Action request banner if approval / input required */}
          {selectedTask.approval && (
            <div className="bg-[var(--amber-soft)] border border-[var(--amber)]/20 p-3 rounded-lg text-xs">
              <strong className="text-[var(--amber)] block mb-1 font-semibold flex items-center gap-1.5">
                <MorphIcon icon={ShieldCheck} size={16} />
                Executive Approval Required
              </strong>
              <p className="text-[var(--foreground)] mb-3">
                Agent {assignedAgent?.name} is requesting permission to update official documentation.
              </p>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => onApproveTask && onApproveTask(selectedTask.id)}
                  className="btn primary text-xs flex-1"
                >
                  Approve Request
                </button>
                <button
                  type="button"
                  onClick={() => onResolveTask && onResolveTask(selectedTask.id)}
                  className="btn ghost text-xs text-[var(--red)] hover:bg-rose-50 dark:hover:bg-rose-950/20"
                >
                  Reject
                </button>
              </div>
            </div>
          )}

          {selectedTask.input && (
            <div className="bg-[var(--blue-soft)] border border-[var(--blue)]/20 p-3 rounded-lg text-xs">
              <strong className="text-[var(--blue)] block mb-1 font-semibold">
                Strategic Guidance Needed
              </strong>
              <p className="text-[var(--foreground)] mb-2">
                Specify criteria weighting to unblock analysis.
              </p>
              <button
                type="button"
                onClick={() => onResolveTask && onResolveTask(selectedTask.id)}
                className="btn primary text-xs w-full"
              >
                Submit Guidance
              </button>
            </div>
          )}

          {/* Steps */}
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)] mb-2">
              Execution Steps ({selectedTask.doneSteps}/{selectedTask.steps.length})
            </h3>
            <ul className="space-y-1.5 text-xs">
              {selectedTask.steps.map((st, i) => {
                const isDone = i < selectedTask.doneSteps;
                return (
                  <li key={i} className="flex items-center gap-2 text-[var(--foreground)]">
                    {isDone ? (
                      <MorphIcon icon={CheckCircle2} size={14} className="text-[var(--green)] flex-none" />
                    ) : (
                      <MorphIcon icon={Circle} size={14} className="text-[var(--muted-foreground)] flex-none" />
                    )}
                    <span className={isDone ? 'line-through text-[var(--muted-foreground)]' : ''}>
                      {st}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>

          {/* Sources / Evidence */}
          {selectedTask.sources && selectedTask.sources.length > 0 && (
            <div className="border-t border-[var(--border)] pt-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)] mb-2">
                Verified Grounded Sources
              </h3>
              <div className="space-y-2">
                {selectedTask.sources.map((srcKey) => {
                  const src = sources[srcKey];
                  if (!src) return null;
                  return (
                    <div key={src.id} className="p-2.5 rounded-lg border border-[var(--border)] bg-[var(--sidebar)] text-xs">
                      <div className="flex items-center justify-between font-medium text-[var(--foreground)]">
                        <span>{src.name}</span>
                        <span className="badge">{src.system}</span>
                      </div>
                      <p className="text-[11px] text-[var(--muted-foreground)] mt-1 line-clamp-2">
                        "{src.excerpt}"
                      </p>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </aside>
    );
  }

  if (!selectedAgent) {
    return null;
  }

  // Otherwise, selectedAgent is present
  const agentTasks = allTasks.filter((t) => t.agent === selectedAgent.id);
  const subagents = allAgents.filter((a) => a.parent === selectedAgent.id);

  return (
    <aside className="inspector">
      <div className="inspect-header flex items-center justify-between pb-3 border-b border-[var(--border)] mb-4">
        <span className="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
          Agent Profile
        </span>
        <button type="button" onClick={onClose} className="icon-button" title="Close" aria-label="Close">
          <MorphIcon icon={X} size={16} />
        </button>
      </div>

      {/* Identity */}
      <div className="flex items-center gap-3 mb-3">
        {selectedAgent.scheme ? (
          <PixelMascotAvatar
            frame={selectedAgent.frame || 'idle'}
            scheme={selectedAgent.scheme}
            size={44}
            className="shadow-xs"
          />
        ) : (
          <div className="w-11 h-11 rounded-xl bg-[var(--blue-soft)] text-[var(--blue)] font-bold flex items-center justify-center text-sm shadow-xs">
            {selectedAgent.name.slice(0, 2).toUpperCase()}
          </div>
        )}
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold leading-tight truncate">{selectedAgent.name}</h2>
          <p className="text-xs text-[var(--muted-foreground)] truncate">{selectedAgent.role}</p>
        </div>
        <span className={`status ${selectedAgent.status} ml-auto flex-none`}>
          <span className="dot" />
          <span className="capitalize">{selectedAgent.status}</span>
        </span>
      </div>

      {/* Mascot Live Activity Card (Con mascot đang làm gì) */}
      <div className="p-3.5 rounded-xl bg-blue-50/80 dark:bg-blue-950/40 border border-blue-200/80 dark:border-blue-800/70 mb-4 shadow-2xs">
        <div className="flex items-center justify-between gap-2 mb-1.5">
          <div className="flex items-center gap-1.5">
            <span className="relative flex h-2 w-2">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-blue-400 opacity-75" />
              <span className="relative inline-flex rounded-full h-2 w-2 bg-blue-600" />
            </span>
            <span className="text-[11px] font-bold text-blue-700 dark:text-blue-300 uppercase tracking-wider">
              Mascot đang làm gì?
            </span>
          </div>
          <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-white dark:bg-zinc-800 text-blue-600 dark:text-blue-400 border border-blue-200 dark:border-blue-800 shadow-2xs shrink-0">
            {selectedAgent.currentActionBadge || (selectedAgent.status === 'running' ? 'Đang thực thi' : 'Chờ lệnh')}
          </span>
        </div>
        <p className="text-xs text-[var(--foreground)] leading-relaxed font-medium">
          {selectedAgent.currentAction || selectedAgent.description}
        </p>
        {selectedAgent.tier && (
          <div className="mt-2.5 pt-2 border-t border-blue-200/60 dark:border-blue-900/50 flex items-center justify-between text-[11px] text-[var(--muted-foreground)]">
            <span>Cấp bậc phân cấp:</span>
            <span className="font-semibold text-blue-700 dark:text-blue-300">{selectedAgent.tier}</span>
          </div>
        )}
      </div>

      {/* Tabs */}
      <div className="tabs mb-4">
        <button
          type="button"
          onClick={() => setActiveTab('profile')}
          className={`tab ${activeTab === 'profile' ? 'active' : ''}`}
        >
          Profile
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('work')}
          className={`tab ${activeTab === 'work' ? 'active' : ''}`}
        >
          Work ({agentTasks.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('routines')}
          className={`tab ${activeTab === 'routines' ? 'active' : ''}`}
        >
          Routines
        </button>
      </div>

      {/* Tab: Profile */}
      {activeTab === 'profile' && (
        <div className="space-y-4 text-xs">
          <p className="text-[var(--muted-foreground)] leading-relaxed">{selectedAgent.description}</p>

          <dl className="property-list">
            <dt>Owner</dt>
            <dd className="font-medium text-[var(--foreground)]">{selectedAgent.owner}</dd>

            <dt>Scope</dt>
            <dd><span className="badge">{selectedAgent.scope}</span></dd>

            <dt>Skills</dt>
            <dd className="flex flex-wrap gap-1">
              {selectedAgent.skills.map((sk) => (
                <span key={sk} className="badge">{sk}</span>
              ))}
            </dd>

            <dt>Tools</dt>
            <dd className="flex flex-wrap gap-1">
              {selectedAgent.tools.map((tl) => (
                <span key={tl} className="badge blue">{tl}</span>
              ))}
            </dd>
          </dl>
        </div>
      )}

      {/* Tab: Work */}
      {activeTab === 'work' && (
        <div className="space-y-3">
          <h3 className="text-xs font-semibold text-[var(--muted-foreground)] uppercase tracking-wider">
            Assigned Tasks
          </h3>
          {agentTasks.length > 0 ? (
            agentTasks.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => onSelectTask(t)}
                className="inspect-task text-left"
              >
                <div className="flex items-center justify-between">
                  <span className="mono">{t.id}</span>
                  <span className={`status ${t.status}`}>
                    <span className="dot" />
                    <span className="capitalize">{t.status}</span>
                  </span>
                </div>
                <strong className="text-xs">{t.title}</strong>
              </button>
            ))
          ) : (
            <p className="text-xs text-[var(--muted-foreground)]">No tasks assigned currently.</p>
          )}

          {subagents.length > 0 && (
            <div className="pt-3 border-t border-[var(--border)]">
              <h3 className="text-xs font-semibold text-[var(--muted-foreground)] uppercase tracking-wider mb-2">
                Subagents ({subagents.length})
              </h3>
              <div className="space-y-1.5">
                {subagents.map((sub) => (
                  <button
                    key={sub.id}
                    type="button"
                    onClick={() => onSelectAgent(sub.id)}
                    className="w-full flex items-center gap-2 p-2 rounded-lg border border-[var(--border)] hover:bg-[var(--secondary)] text-left"
                  >
                    <div className="w-6 h-6 rounded bg-[var(--blue-soft)] text-[var(--blue)] font-bold text-[10px] flex items-center justify-center">
                      {sub.name.slice(0, 2)}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="text-xs font-medium leading-tight">{sub.name}</div>
                      <div className="text-[10px] text-[var(--muted-foreground)] leading-tight">{sub.role}</div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Tab: Routines */}
      {activeTab === 'routines' && (
        <div className="space-y-3 text-xs">
          <p className="text-[var(--muted-foreground)]">Scheduled automations handled by {selectedAgent.name}.</p>
          {selectedAgent.routines.length > 0 ? (
            selectedAgent.routines.map((r, i) => (
              <div key={i} className="flex items-center justify-between p-2.5 rounded-lg border border-[var(--border)] bg-[var(--sidebar)]">
                <div>
                  <strong className="block font-medium">{r}</strong>
                  <span className="text-[11px] text-[var(--muted-foreground)] flex items-center gap-1 mt-0.5">
                    <MorphIcon icon={Clock} size={12} /> Scheduled Weekly · Asia/Ho_Chi_Minh
                  </span>
                </div>
                <span className="badge green">Active</span>
              </div>
            ))
          ) : (
            <p className="text-xs text-[var(--muted-foreground)]">No scheduled routines.</p>
          )}
        </div>
      )}
    </aside>
  );
};
