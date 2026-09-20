import React, { useState, useMemo } from 'react';
import { TaskItem, Agent } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { Search, LayoutList, Columns, Filter, Plus } from 'lucide';

interface TasksViewProps {
  tasks: TaskItem[];
  agents: Agent[];
  onSelectTask: (task: TaskItem) => void;
  onOpenNewTask: () => void;
}

export const TasksView: React.FC<TasksViewProps> = ({
  tasks,
  agents,
  onSelectTask,
  onOpenNewTask,
}) => {
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [viewMode, setViewMode] = useState<'list' | 'board'>('list');

  const filteredTasks = useMemo(() => {
    return tasks.filter((t) => {
      const matchSearch =
        t.title.toLowerCase().includes(search.toLowerCase()) ||
        t.id.toLowerCase().includes(search.toLowerCase());
      const matchStatus = statusFilter === 'all' || t.status === statusFilter;
      return matchSearch && matchStatus;
    });
  }, [tasks, search, statusFilter]);

  const getAgentName = (agentId: string) => {
    return agents.find((a) => a.id === agentId)?.name || agentId;
  };

  const columns: { id: TaskItem['status']; label: string }[] = [
    { id: 'planned', label: 'Planned' },
    { id: 'progress', label: 'In Progress' },
    { id: 'review', label: 'In Review / Waiting' },
    { id: 'done', label: 'Done' },
  ];

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="page-head flex items-start justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Tasks & Delegations</h1>
          <p className="text-sm text-[var(--muted-foreground)] mt-1">
            Track and govern all asynchronous agent executions across the organization.
          </p>
        </div>
        <button
          type="button"
          onClick={onOpenNewTask}
          className="btn primary flex items-center gap-1.5"
        >
          <MorphIcon icon={Plus} size={16} />
          <span>New Task</span>
        </button>
      </div>

      {/* Toolbar */}
      <div className="toolbar flex items-center gap-3">
        <div className="search-field flex items-center">
          <MorphIcon icon={Search} size={16} className="mr-2" />
          <input
            type="text"
            placeholder="Search tasks…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>

        <div className="flex items-center gap-2">
          <MorphIcon icon={Filter} size={14} className="text-[var(--muted-foreground)]" />
          <select
            className="control"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="all">All statuses</option>
            <option value="progress">In Progress</option>
            <option value="review">Review</option>
            <option value="waiting">Waiting for input</option>
            <option value="done">Completed</option>
          </select>
        </div>

        <div className="segmented ml-auto">
          <button
            type="button"
            className={viewMode === 'list' ? 'active' : ''}
            onClick={() => setViewMode('list')}
            title="List view"
          >
            <MorphIcon icon={LayoutList} size={16} />
          </button>
          <button
            type="button"
            className={viewMode === 'board' ? 'active' : ''}
            onClick={() => setViewMode('board')}
            title="Kanban Board"
          >
            <MorphIcon icon={Columns} size={16} />
          </button>
        </div>
      </div>

      {/* Content */}
      {viewMode === 'list' ? (
        <div className="table-wrap border border-[var(--border)] rounded-lg overflow-hidden bg-[var(--background)]">
          <table>
            <thead>
              <tr className="bg-[var(--sidebar)]">
                <th className="pl-4">Task ID</th>
                <th>Title</th>
                <th>Assigned Agent</th>
                <th>Progress / Next Step</th>
                <th>Status</th>
                <th className="pr-4">Date</th>
              </tr>
            </thead>
            <tbody>
              {filteredTasks.map((t) => (
                <tr
                  key={t.id}
                  onClick={() => onSelectTask(t)}
                  className="hover:bg-[var(--secondary)] cursor-pointer transition-colors"
                >
                  <td className="pl-4 font-mono text-xs text-[var(--muted-foreground)]">{t.id}</td>
                  <td>
                    <span className="font-semibold text-xs text-[var(--foreground)] hover:text-[var(--blue)]">
                      {t.title}
                    </span>
                  </td>
                  <td>
                    <span className="badge blue">{getAgentName(t.agent)}</span>
                  </td>
                  <td className="text-xs text-[var(--muted-foreground)]">{t.step}</td>
                  <td>
                    <span className={`status ${t.status}`}>
                      <span className="dot" />
                      <span className="capitalize">{t.status}</span>
                    </span>
                  </td>
                  <td className="pr-4 text-xs text-[var(--muted-foreground)]">{t.date}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="kanban">
          {columns.map((col) => {
            const colTasks = filteredTasks.filter((t) =>
              col.id === 'review'
                ? t.status === 'review' || t.status === 'waiting'
                : t.status === col.id
            );
            return (
              <div key={col.id} className="kanban-column bg-[var(--sidebar)] p-3 rounded-xl border border-[var(--border)]">
                <div className="kanban-head mb-3">
                  <span>{col.label}</span>
                  <span className="count ml-auto">{colTasks.length}</span>
                </div>
                <div className="space-y-2.5">
                  {colTasks.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => onSelectTask(t)}
                      className="kanban-card hover:border-[var(--blue)] transition-all"
                    >
                      <div className="meta">
                        <span className="mono">{t.id}</span>
                        <span className="badge">{getAgentName(t.agent)}</span>
                      </div>
                      <strong className="text-xs text-left line-clamp-2">{t.title}</strong>
                      <div className="text-[11px] text-[var(--muted-foreground)] flex items-center justify-between mt-1">
                        <span>
                          {t.doneSteps}/{t.steps.length} steps
                        </span>
                        <span className={`status ${t.status}`}>
                          <span className="dot" />
                          <span className="capitalize">{t.status}</span>
                        </span>
                      </div>
                    </button>
                  ))}
                  {colTasks.length === 0 && (
                    <div className="empty-column">No tasks in this lane</div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
