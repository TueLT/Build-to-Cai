import React, { useMemo, useState } from 'react';
import { ApiError, TaskStatus, TaskView } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Dropdown, DropdownOption } from '../common/Dropdown';
import { MorphIcon } from '../common/MorphIcon';
import { Search, LayoutList, Columns, Plus, RefreshCw, Inbox } from 'lucide';
import {
  STATUS_TONE_BADGE_CLASS,
  STATUS_TONE_COLOR_VAR,
  TASK_STATUS_LABEL,
  TASK_STATUS_TONE,
} from './apiLabels';
import { getRefDisplay, RefAvatar } from './identityDisplay';

interface TasksViewProps {
  /** Dữ liệu thật từ GET /api/v1/tasks (đã lọc theo quyền của X-Dev-User hiện tại). */
  tasks: TaskView[];
  loading: boolean;
  error: ApiError | null;
  onReload: () => void;
  /** Còn trang kế (next_cursor); hiện nút "Tải thêm" để không kéo cả bảng mỗi lần refresh. */
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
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

const STATUS_FILTER_OPTIONS: DropdownOption<'all' | TaskStatus>[] = [
  { value: 'all', label: 'Tất cả trạng thái' },
  ...(Object.keys(TASK_STATUS_LABEL) as TaskStatus[]).map((status) => ({
    value: status,
    label: TASK_STATUS_LABEL[status],
  })),
];

function EmptyState({ label }: { label: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
      <div className="w-10 h-10 rounded-full bg-[var(--secondary)] text-[var(--muted-foreground)] flex items-center justify-center">
        <MorphIcon icon={Inbox} size={18} />
      </div>
      <p className="text-xs text-[var(--muted-foreground)]">{label}</p>
    </div>
  );
}

export const TasksView: React.FC<TasksViewProps> = ({
  tasks,
  loading,
  error,
  onReload,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
  onSelectTask,
  onOpenNewTask,
}) => {
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | TaskStatus>('all');
  const [assigneeFilter, setAssigneeFilter] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<'list' | 'board'>('list');

  const assignees = useMemo(
    () => Array.from(new Set(tasks.map((task) => task.assignee_ref))).sort(),
    [tasks]
  );

  const filteredTasks = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return tasks.filter((task) => {
      const matchSearch =
        !needle ||
        task.objective.toLowerCase().includes(needle) ||
        task.task_id.toLowerCase().includes(needle);
      const matchStatus = statusFilter === 'all' || task.status === statusFilter;
      const matchAssignee = !assigneeFilter || task.assignee_ref === assigneeFilter;
      return matchSearch && matchStatus && matchAssignee;
    });
  }, [tasks, search, statusFilter, assigneeFilter]);

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[var(--foreground)]">
            Nhiệm vụ / Công việc
          </h1>
        </div>
        <div className="flex items-center gap-2 flex-none">
          {/* <button type="button" onClick={onReload} className="btn ghost">
            <MorphIcon icon={RefreshCw} size={15} />
            <span>Tải lại</span>
          </button> */}
          <button type="button" onClick={onOpenNewTask} className="btn primary">
            <MorphIcon icon={Plus} size={16} />
            <span>Giao việc mới</span>
          </button>
        </div>
      </div>

      {/* Toolbar: search + filter trạng thái + chuyển view (kiểu issue navigator của Jira) */}
      <div className="flex flex-wrap items-center gap-2.5">
        <div className="flex items-center gap-2 h-[var(--control-height)] px-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] flex-1 min-w-[220px] max-w-sm focus-within:ring-1 focus-within:ring-[var(--ring)] focus-within:border-[var(--ring)] transition-colors">
          <MorphIcon icon={Search} size={14} className="text-[var(--muted-foreground)] flex-none" />
          <input
            type="text"
            placeholder="Tìm theo mã task hoặc mục tiêu…"
            aria-label="Tìm task"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            className="flex-1 min-w-0 bg-transparent border-none outline-none text-xs text-[var(--foreground)] placeholder:text-[var(--muted-foreground)]"
          />
        </div>

        <Dropdown<'all' | TaskStatus>
          options={STATUS_FILTER_OPTIONS}
          value={statusFilter}
          onChange={setStatusFilter}
          showCheckmark
          aria-label="Lọc theo trạng thái"
          className="flex-none"
        />

        <div className="ml-auto flex items-center h-[var(--control-height)] rounded-[var(--radius-md)] border border-[var(--border)] p-0.5 gap-0.5 flex-none">
          <button
            type="button"
            onClick={() => setViewMode('list')}
            title="Danh sách"
            aria-pressed={viewMode === 'list'}
            className={`inline-flex items-center justify-center h-full w-8 rounded-[calc(var(--radius-md)-2px)] transition-colors ${
              viewMode === 'list'
                ? 'bg-[var(--secondary)] text-[var(--foreground)]'
                : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
            }`}
          >
            <MorphIcon icon={LayoutList} size={15} />
          </button>
          <button
            type="button"
            onClick={() => setViewMode('board')}
            title="Bảng Kanban"
            aria-pressed={viewMode === 'board'}
            className={`inline-flex items-center justify-center h-full w-8 rounded-[calc(var(--radius-md)-2px)] transition-colors ${
              viewMode === 'board'
                ? 'bg-[var(--secondary)] text-[var(--foreground)]'
                : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
            }`}
          >
            <MorphIcon icon={Columns} size={15} />
          </button>
        </div>
      </div>

      {/* Filter nhanh theo người nhận: hàng avatar giống filter assignee của Jira. */}
      {assignees.length > 0 && (
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="text-[11px] text-[var(--muted-foreground)] mr-1">Người nhận:</span>
          <button
            type="button"
            onClick={() => setAssigneeFilter(null)}
            className={`text-[11px] font-medium px-2.5 py-1 rounded-full border transition-colors ${
              assigneeFilter === null
                ? 'border-[var(--blue)] bg-[var(--blue-soft)] text-[var(--blue)]'
                : 'border-[var(--border)] text-[var(--muted-foreground)] hover:bg-[var(--secondary)]'
            }`}
          >
            Tất cả
          </button>
          {assignees.map((ref) => {
            const { label } = getRefDisplay(ref);
            const active = assigneeFilter === ref;
            return (
              <button
                key={ref}
                type="button"
                onClick={() => setAssigneeFilter(active ? null : ref)}
                title={label}
                className={`flex items-center gap-1.5 pl-1 pr-2.5 py-1 rounded-full border transition-colors ${
                  active
                    ? 'border-[var(--blue)] bg-[var(--blue-soft)]'
                    : 'border-[var(--border)] hover:bg-[var(--secondary)]'
                }`}
              >
                <RefAvatar refId={ref} size="tiny" />
                <span
                  className={`text-[11px] font-medium max-w-[140px] truncate ${
                    active ? 'text-[var(--blue)]' : 'text-[var(--foreground)]'
                  }`}
                >
                  {label}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {error && <ApiErrorBanner error={error} onRetry={onReload} />}
      {loading && <ApiLoading label="Đang tải danh sách task…" />}

      {!loading && !error && viewMode === 'list' && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-xs border-collapse">
              <thead>
                <tr className="bg-[var(--sidebar)]">
                  <th className="text-left font-semibold text-[11px] uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 pl-4 pr-3 border-b border-[var(--border)]">
                    Mã task
                  </th>
                  <th className="text-left font-semibold text-[11px] uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]">
                    Mục tiêu
                  </th>
                  <th className="text-left font-semibold text-[11px] uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]">
                    Người giao
                  </th>
                  <th className="text-left font-semibold text-[11px] uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]">
                    Người nhận
                  </th>
                  <th className="text-left font-semibold text-[11px] uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]">
                    Trạng thái
                  </th>
                  <th className="text-right font-semibold text-[11px] uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 pl-3 pr-4 border-b border-[var(--border)]">
                    Version
                  </th>
                </tr>
              </thead>
              <tbody>
                {filteredTasks.map((task) => {
                  const tone = TASK_STATUS_TONE[task.status];
                  const requester = getRefDisplay(task.requester_ref);
                  const assignee = getRefDisplay(task.assignee_ref);
                  return (
                    <tr
                      key={task.task_id}
                      onClick={() => onSelectTask(task)}
                      style={{ borderLeft: `3px solid ${STATUS_TONE_COLOR_VAR[tone]}` }}
                      className="border-b border-[var(--border)] last:border-b-0 hover:bg-[var(--secondary)]/60 cursor-pointer transition-colors"
                    >
                      <td className="py-2.5 pl-3 pr-3 font-mono text-[11px] text-[var(--muted-foreground)] whitespace-nowrap">
                        {task.task_id}
                      </td>
                      <td className="py-2.5 px-3 max-w-xs">
                        <span className="font-semibold text-xs text-[var(--foreground)] hover:text-[var(--blue)] line-clamp-1">
                          {task.objective}
                        </span>
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <RefAvatar refId={task.requester_ref} size="tiny" />
                          <span className="text-[11px] text-[var(--muted-foreground)] truncate max-w-[140px]">
                            {requester.label}
                          </span>
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <RefAvatar refId={task.assignee_ref} size="tiny" />
                          <span className="text-[11px] text-[var(--foreground)] truncate max-w-[140px]">
                            {assignee.label}
                          </span>
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        <span className={`badge ${STATUS_TONE_BADGE_CLASS[tone]}`}>
                          {TASK_STATUS_LABEL[task.status]}
                        </span>
                      </td>
                      <td className="py-2.5 pl-3 pr-4 text-right font-mono text-[11px] text-[var(--muted-foreground)]">
                        v{task.version}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {filteredTasks.length === 0 && (
            <EmptyState label="Không có task nào khớp bộ lọc cho danh tính hiện tại." />
          )}
        </div>
      )}

      {!loading && !error && viewMode === 'board' && (
        <div className="flex gap-3 overflow-x-auto pb-2">
          {BOARD_COLUMNS.map((column) => {
            const columnTasks = filteredTasks.filter((task) =>
              column.id === 'failed'
                ? task.status === 'failed' || task.status === 'cancelled'
                : task.status === column.id
            );
            const tone = TASK_STATUS_TONE[column.id];
            return (
              <div
                key={column.id}
                className="flex-none w-72 flex flex-col rounded-xl border border-[var(--border)] bg-[var(--sidebar)] max-h-[calc(100vh-320px)] min-h-[220px]"
              >
                <div className="flex items-center gap-2 px-3 py-2.5 border-b border-[var(--border)] flex-none">
                  <span
                    className="w-2 h-2 rounded-full flex-none"
                    style={{ background: STATUS_TONE_COLOR_VAR[tone] }}
                  />
                  <span className="text-xs font-semibold text-[var(--foreground)] uppercase tracking-wide">
                    {column.label}
                  </span>
                  <span className="ml-auto text-[11px] font-medium text-[var(--muted-foreground)] bg-[var(--secondary)] rounded-full px-1.5 py-0.5 min-w-[20px] text-center">
                    {columnTasks.length}
                  </span>
                </div>

                <div className="flex-1 overflow-y-auto p-2.5 space-y-2">
                  {columnTasks.map((task) => (
                    <button
                      key={task.task_id}
                      type="button"
                      onClick={() => onSelectTask(task)}
                      style={{ borderLeftWidth: '3px', borderLeftColor: STATUS_TONE_COLOR_VAR[tone] }}
                      className="w-full text-left rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 space-y-2 hover:border-[var(--blue)] hover:shadow-sm transition-all"
                    >
                      <span className="block font-mono text-[10px] text-[var(--muted-foreground)]">
                        {task.task_id}
                      </span>
                      <strong className="block text-xs font-semibold text-[var(--foreground)] leading-snug line-clamp-2">
                        {task.objective}
                      </strong>
                      <div className="flex items-center justify-between pt-1">
                        <span className="font-mono text-[10px] text-[var(--muted-foreground)]">
                          v{task.version}
                        </span>
                        <RefAvatar refId={task.assignee_ref} size="tiny" />
                      </div>
                    </button>
                  ))}
                  {columnTasks.length === 0 && (
                    <p className="text-[11px] text-[var(--muted-foreground)] text-center py-4">
                      Không có task
                    </p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {hasMore && !loading && !error && (
        <div className="flex justify-center">
          <button type="button" onClick={onLoadMore} disabled={loadingMore} className="btn ghost">
            {loadingMore ? 'Đang tải thêm…' : 'Tải thêm task'}
          </button>
        </div>
      )}
    </div>
  );
};
