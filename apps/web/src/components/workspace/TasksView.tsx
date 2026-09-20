import React, { useMemo, useState } from 'react';
import { ApiError, TaskStatus, TaskView } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { Search, LayoutList, Columns, Filter, Plus, RefreshCw } from 'lucide';
import { TASK_STATUS_LABEL, TASK_STATUS_TONE } from './apiLabels';

interface TasksViewProps {
  /** Dữ liệu thật từ GET /api/v1/tasks (đã lọc theo quyền của X-Dev-User hiện tại). */
  tasks: TaskView[];
  loading: boolean;
  error: ApiError | null;
  onReload: () => void;
  onSelectTask: (task: TaskView) => void;
  onOpenNewTask: () => void;
}

const BOARD_COLUMNS: { id: TaskStatus; label: string }[] = [
  { id: 'open', label: TASK_STATUS_LABEL.open },
  { id: 'in_progress', label: TASK_STATUS_LABEL.in_progress },
  { id: 'waiting', label: TASK_STATUS_LABEL.waiting },
  { id: 'completed', label: TASK_STATUS_LABEL.completed },
  { id: 'failed', label: TASK_STATUS_LABEL.failed },
];

export const TasksView: React.FC<TasksViewProps> = ({
  tasks,
  loading,
  error,
  onReload,
  onSelectTask,
  onOpenNewTask,
}) => {
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | TaskStatus>('all');
  const [viewMode, setViewMode] = useState<'list' | 'board'>('list');

  const filteredTasks = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return tasks.filter((task) => {
      const matchSearch =
        !needle ||
        task.objective.toLowerCase().includes(needle) ||
        task.task_id.toLowerCase().includes(needle);
      const matchStatus = statusFilter === 'all' || task.status === statusFilter;
      return matchSearch && matchStatus;
    });
  }, [tasks, search, statusFilter]);

  return (
    <div className="space-y-4">
      <div className="page-head flex items-start justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Nhiệm vụ / Công việc</h1>
          <p className="text-sm text-[var(--muted-foreground)] mt-1">
            Dữ liệu thật từ <span className="mono">GET /api/v1/tasks</span>; danh sách chỉ gồm task mà
            danh tính hiện tại được phép đọc.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={onReload} className="btn ghost flex items-center gap-1.5">
            <MorphIcon icon={RefreshCw} size={15} />
            <span>Tải lại</span>
          </button>
          <button
            type="button"
            onClick={onOpenNewTask}
            className="btn primary flex items-center gap-1.5"
          >
            <MorphIcon icon={Plus} size={16} />
            <span>Giao việc mới</span>
          </button>
        </div>
      </div>

      <div className="toolbar flex items-center gap-3">
        <div className="search-field flex items-center">
          <MorphIcon icon={Search} size={16} className="mr-2" />
          <input
            type="text"
            placeholder="Tìm theo mã task hoặc mục tiêu…"
            aria-label="Tìm task"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>

        <div className="flex items-center gap-2">
          <MorphIcon icon={Filter} size={14} className="text-[var(--muted-foreground)]" />
          <select
            className="control"
            aria-label="Lọc theo trạng thái"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value as 'all' | TaskStatus)}
          >
            <option value="all">Tất cả trạng thái</option>
            {(Object.keys(TASK_STATUS_LABEL) as TaskStatus[]).map((status) => (
              <option key={status} value={status}>
                {TASK_STATUS_LABEL[status]}
              </option>
            ))}
          </select>
        </div>

        <div className="segmented ml-auto">
          <button
            type="button"
            className={viewMode === 'list' ? 'active' : ''}
            onClick={() => setViewMode('list')}
            title="Danh sách"
          >
            <MorphIcon icon={LayoutList} size={16} />
          </button>
          <button
            type="button"
            className={viewMode === 'board' ? 'active' : ''}
            onClick={() => setViewMode('board')}
            title="Bảng Kanban"
          >
            <MorphIcon icon={Columns} size={16} />
          </button>
        </div>
      </div>

      {error && <ApiErrorBanner error={error} onRetry={onReload} />}
      {loading && <ApiLoading label="Đang tải danh sách task…" />}

      {!loading && !error && viewMode === 'list' && (
        <div className="table-wrap border border-[var(--border)] rounded-lg overflow-hidden bg-[var(--background)]">
          <table>
            <thead>
              <tr className="bg-[var(--sidebar)]">
                <th className="pl-4">Mã task</th>
                <th>Mục tiêu</th>
                <th>Người giao</th>
                <th>Người nhận</th>
                <th>Trạng thái</th>
                <th className="pr-4">Version</th>
              </tr>
            </thead>
            <tbody>
              {filteredTasks.map((task) => (
                <tr
                  key={task.task_id}
                  onClick={() => onSelectTask(task)}
                  className="hover:bg-[var(--secondary)] cursor-pointer transition-colors"
                >
                  <td className="pl-4 font-mono text-xs text-[var(--muted-foreground)]">
                    {task.task_id}
                  </td>
                  <td>
                    <span className="font-semibold text-xs text-[var(--foreground)] hover:text-[var(--blue)]">
                      {task.objective}
                    </span>
                  </td>
                  <td className="text-xs text-[var(--muted-foreground)] mono">{task.requester_ref}</td>
                  <td>
                    <span className="badge blue">{task.assignee_ref}</span>
                  </td>
                  <td>
                    <span className={`status ${TASK_STATUS_TONE[task.status]}`}>
                      <span className="dot" />
                      <span>{TASK_STATUS_LABEL[task.status]}</span>
                    </span>
                  </td>
                  <td className="pr-4 text-xs text-[var(--muted-foreground)] mono">v{task.version}</td>
                </tr>
              ))}
              {filteredTasks.length === 0 && (
                <tr>
                  <td colSpan={6} className="p-6 text-center text-xs text-[var(--muted-foreground)]">
                    Không có task nào khớp bộ lọc cho danh tính hiện tại.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {!loading && !error && viewMode === 'board' && (
        <div className="kanban">
          {BOARD_COLUMNS.map((column) => {
            const columnTasks = filteredTasks.filter((task) =>
              column.id === 'failed'
                ? task.status === 'failed' || task.status === 'cancelled'
                : task.status === column.id
            );
            return (
              <div
                key={column.id}
                className="kanban-column bg-[var(--sidebar)] p-3 rounded-xl border border-[var(--border)]"
              >
                <div className="kanban-head mb-3">
                  <span>{column.label}</span>
                  <span className="count ml-auto">{columnTasks.length}</span>
                </div>
                <div className="space-y-2.5">
                  {columnTasks.map((task) => (
                    <button
                      key={task.task_id}
                      type="button"
                      onClick={() => onSelectTask(task)}
                      className="kanban-card hover:border-[var(--blue)] transition-all"
                    >
                      <div className="meta">
                        <span className="mono">{task.task_id}</span>
                        <span className="badge">{task.assignee_ref}</span>
                      </div>
                      <strong className="text-xs text-left line-clamp-2">{task.objective}</strong>
                      <div className="text-[11px] text-[var(--muted-foreground)] flex items-center justify-between mt-1">
                        <span className="mono">v{task.version}</span>
                        <span className={`status ${TASK_STATUS_TONE[task.status]}`}>
                          <span className="dot" />
                          <span>{TASK_STATUS_LABEL[task.status]}</span>
                        </span>
                      </div>
                    </button>
                  ))}
                  {columnTasks.length === 0 && <div className="empty-column">Không có task</div>}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
