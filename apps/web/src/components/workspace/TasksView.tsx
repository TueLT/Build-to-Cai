import React, { useDeferredValue, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, TaskStatus, TaskView } from '../../api/client';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, Skeleton, SkeletonTable } from '../common/Loading';
import { Dropdown, DropdownOption } from '../common/Dropdown';
import { MorphIcon } from '../common/MorphIcon';
import { Search, Plus, Inbox, Bot, User, LayoutList, Columns } from 'lucide';
import {
  TASK_STATUSES,
  STATUS_TONE_BADGE_CLASS,
  STATUS_TONE_COLOR_VAR,
  taskStatusLabel,
  TASK_STATUS_TONE,
} from './apiLabels';
import { RefName } from './identityDisplay';

export type TaskScope = 'mine' | 'requested' | 'all';
type KindFilter = 'all' | TaskView['assignee_kind'];
type ViewMode = 'list' | 'board';

const BOARD_COLUMNS: { id: TaskStatus }[] = [
  { id: 'open' }, { id: 'in_progress' }, { id: 'waiting' }, { id: 'completed' }, { id: 'failed' },
];

interface TasksViewProps {
  /** Dữ liệu thật từ GET /api/v1/tasks (đã lọc theo quyền của X-Dev-User hiện tại). */
  tasks: TaskView[];
  devUser: string;
  loading: boolean;
  error: ApiError | null;
  onReload: () => void;
  /** Còn trang kế (next_cursor); hiện nút "Tải thêm" để không kéo cả bảng mỗi lần refresh. */
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
  onSelectTask: (task: TaskView) => void;
  onOpenNewTask: () => void;
  selectedTaskId?: string | null;
  /** Tab mở ban đầu; mặc định "Giao cho tôi". "Xem tất cả công việc" mở "Tất cả được xem". */
  initialScope?: TaskScope;
}

/** Lọc phía FE trên danh sách API đã lọc quyền: API chưa có tham số lọc cho /tasks. */
export function filterTasks(tasks: TaskView[], devUser: string, scope: TaskScope, kind: KindFilter,
  status: 'all' | TaskStatus, search: string): TaskView[] {
  const needle = search.trim().toLowerCase();
  return tasks.filter((task) =>
    (scope === 'all' || (scope === 'mine' ? task.assignee_ref === devUser : task.requester_ref === devUser)) &&
    (kind === 'all' || task.assignee_kind === kind) &&
    (status === 'all' || task.status === status) &&
    (!needle || task.objective.toLowerCase().includes(needle) || task.task_id.toLowerCase().includes(needle))
  );
}

/** Mã task đầy đủ dài (task_ + 32 hex); rút gọn còn prefix + 3 ký tự đầu để hiển thị, giữ đầy đủ qua title. */
export function shortTaskId(taskId: string): string {
  const match = /^([a-z]+_)([0-9a-f]{4,})$/i.exec(taskId);
  return match ? `${match[1]}${match[2].slice(0, 3)}...` : taskId;
}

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

/** Nhãn "Người"/"Agent" của người nhận (assignee_kind). */
export function AssigneeKindBadge({ kind }: { kind: TaskView['assignee_kind'] }) {
  const { t } = useTranslation();
  return (
    <span className={`badge ${kind === 'user' ? 'blue' : 'purple'} inline-flex flex-none items-center gap-1`}>
      <MorphIcon icon={kind === 'user' ? User : Bot} size={11} />
      {t(kind === 'user' ? 'common.user' : 'common.agent')}
    </span>
  );
}

export const TasksView: React.FC<TasksViewProps> = ({
  tasks,
  devUser,
  loading,
  error,
  onReload,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
  onSelectTask,
  onOpenNewTask,
  selectedTaskId = null,
  initialScope = 'mine',
}) => {
  const { t } = useTranslation();
  const [search, setSearch] = useState('');
  // Ô tìm kiếm cập nhật ngay; lọc + vẽ lại danh sách chạy ở mức ưu tiên thấp, gõ nhanh không bị khựng.
  const deferredSearch = useDeferredValue(search);
  const [scope, setScope] = useState<TaskScope>(initialScope);
  const [kind, setKind] = useState<KindFilter>('all');
  const [statusFilter, setStatusFilter] = useState<'all' | TaskStatus>('all');
  const [viewMode, setViewMode] = useState<ViewMode>('list');

  const statusOptions: DropdownOption<'all' | TaskStatus>[] = [
    { value: 'all', label: t('tasks.allStatuses') },
    ...TASK_STATUSES.map((status) => ({ value: status, label: taskStatusLabel(status) })),
  ];
  const kindOptions: DropdownOption<KindFilter>[] = [
    { value: 'all', label: t('common.all') },
    { value: 'user', label: t('common.user') },
    { value: 'agent', label: t('common.agent') },
  ];

  const filteredTasks = useMemo(
    () => filterTasks(tasks, devUser, scope, kind, statusFilter, deferredSearch),
    [tasks, devUser, scope, kind, statusFilter, deferredSearch]
  );

  const scopes: TaskScope[] = ['mine', 'requested', 'all'];
  const th = 'text-left font-semibold text-xs uppercase tracking-wider text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]';

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-end gap-3">
        <button type="button" onClick={onOpenNewTask} className="btn primary flex-none">
          <MorphIcon icon={Plus} size={16} />
          <span>{t('tasks.newTask')}</span>
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <div role="radiogroup" aria-label={t('tasks.scopeLabel')}
          className="flex items-center h-[var(--control-height)] rounded-[var(--radius-md)] border border-[var(--border)] p-0.5 gap-0.5">
          {scopes.map((item) => (
            <button
              key={item}
              type="button"
              role="radio"
              aria-checked={scope === item}
              onClick={() => setScope(item)}
              className={`h-full px-2.5 rounded-[calc(var(--radius-md)-2px)] text-xs font-medium transition-colors ${
                scope === item ? 'bg-[var(--secondary)] text-[var(--foreground)]' : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
              }`}
            >
              {t(`tasks.scope.${item}`)}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2 h-[var(--control-height)] px-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] flex-1 min-w-[200px] max-w-sm focus-within:ring-1 focus-within:ring-[var(--ring)] focus-within:border-[var(--ring)] transition-colors">
          <MorphIcon icon={Search} size={14} className="text-[var(--muted-foreground)] flex-none" />
          <input
            type="text"
            placeholder={t('tasks.search')}
            aria-label={t('tasks.searchLabel')}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            className="flex-1 min-w-0 bg-transparent border-none outline-none text-xs text-[var(--foreground)] placeholder:text-[var(--muted-foreground)]"
          />
        </div>

        <Dropdown<KindFilter> options={kindOptions} value={kind} onChange={setKind} showCheckmark
          aria-label={t('tasks.kindFilter')} className="flex-none" />
        <Dropdown<'all' | TaskStatus> options={statusOptions} value={statusFilter} onChange={setStatusFilter} showCheckmark
          aria-label={t('tasks.statusFilter')} className="flex-none" />

        <div role="radiogroup" aria-label={t('tasks.viewMode.label')}
          className="ml-auto flex items-center h-[var(--control-height)] rounded-[var(--radius-md)] border border-[var(--border)] p-0.5 gap-0.5 flex-none">
          <button
            type="button"
            role="radio"
            onClick={() => setViewMode('list')}
            title={t('tasks.viewMode.list')}
            aria-checked={viewMode === 'list'}
            className={`inline-flex items-center justify-center h-full w-8 rounded-[calc(var(--radius-md)-2px)] transition-colors ${
              viewMode === 'list' ? 'bg-[var(--secondary)] text-[var(--foreground)]' : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
            }`}
          >
            <MorphIcon icon={LayoutList} size={15} />
          </button>
          <button
            type="button"
            role="radio"
            onClick={() => setViewMode('board')}
            title={t('tasks.viewMode.board')}
            aria-checked={viewMode === 'board'}
            className={`inline-flex items-center justify-center h-full w-8 rounded-[calc(var(--radius-md)-2px)] transition-colors ${
              viewMode === 'board' ? 'bg-[var(--secondary)] text-[var(--foreground)]' : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
            }`}
          >
            <MorphIcon icon={Columns} size={15} />
          </button>
        </div>
      </div>

      {error && <ApiErrorBanner error={error} onRetry={onReload} />}

      {!error && <LoadingRegion loading={loading} label={t('tasks.loading')}
        skeleton={viewMode === 'list' ? <SkeletonTable columns={5} /> : <BoardSkeleton />}>
      {viewMode === 'list' && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-xs border-collapse">
              <thead>
                <tr className="bg-[var(--sidebar)]">
                  <th className={`${th} pl-4`}>{t('tasks.columns.objective')}</th>
                  <th className={th}>{t('tasks.columns.requester')}</th>
                  <th className={th}>{t('tasks.columns.assignee')}</th>
                  <th className={th}>{t('tasks.columns.kind')}</th>
                  <th className={`${th} pr-4`}>{t('tasks.columns.status')}</th>
                </tr>
              </thead>
              <tbody>
                {filteredTasks.map((task) => {
                  const tone = TASK_STATUS_TONE[task.status];
                  return (
                    <tr
                      key={task.task_id}
                      onClick={() => onSelectTask(task)}
                      aria-selected={selectedTaskId === task.task_id}
                      className={`border-b border-[var(--border)] last:border-b-0 hover:bg-[var(--secondary)]/60 cursor-pointer transition-colors ${
                        selectedTaskId === task.task_id ? 'bg-[var(--secondary)]/60' : ''}`}
                    >
                      <td className="py-2.5 pl-4 pr-3 max-w-xs">
                        {/* Mã task (task_ + hex) không hiện cho người dùng; rê chuột vào mục tiêu để xem khi cần tra log. */}
                        <button type="button" title={task.task_id} className="font-semibold text-xs text-left text-[var(--foreground)] hover:text-[var(--blue)] line-clamp-1"
                          onClick={(event) => { event.stopPropagation(); onSelectTask(task); }}>
                          {task.objective}
                        </button>
                      </td>
                      <td className="py-2.5 px-3 text-xs text-[var(--muted-foreground)] max-w-[180px]"><RefName refId={task.requester_ref} /></td>
                      <td className="py-2.5 px-3 text-xs text-[var(--foreground)] max-w-[180px]"><RefName refId={task.assignee_ref} /></td>
                      <td className="py-2.5 px-3"><AssigneeKindBadge kind={task.assignee_kind} /></td>
                      <td className="py-2.5 pl-3 pr-4">
                        <span className={`badge ${STATUS_TONE_BADGE_CLASS[tone]}`}>{taskStatusLabel(task.status)}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {filteredTasks.length === 0 && <EmptyState label={t('tasks.empty')} />}
        </div>
      )}

      {viewMode === 'board' && (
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
                className="flex-none w-[260px] flex flex-col max-h-[calc(100vh-320px)] min-h-[220px]"
              >
                <div className="px-1 pb-3 flex-none">
                  <span className="text-xs font-bold text-[var(--foreground)] uppercase tracking-wide">{taskStatusLabel(column.id)}</span>
                </div>

                <div className="flex-1 overflow-y-auto space-y-2.5 px-0.5">
                  {columnTasks.map((task) => (
                    <button
                      key={task.task_id}
                      type="button"
                      onClick={() => onSelectTask(task)}
                      title={task.objective}
                      className="w-full text-left rounded-lg bg-[var(--card)] p-3 space-y-3 shadow-sm hover:shadow-md transition-shadow"
                    >
                      <RefName refId={task.assignee_ref} className="text-xs font-medium text-[var(--foreground)]" />
                      <div className="flex items-center justify-between">
                        <span className="h-3 w-3 rounded-sm flex-none" style={{ background: STATUS_TONE_COLOR_VAR[tone] }} />
                        <span className="font-mono text-xs text-[var(--muted-foreground)]">{shortTaskId(task.task_id)}</span>
                      </div>
                    </button>
                  ))}
                  {columnTasks.length === 0 && (
                    <p className="text-xs text-[var(--muted-foreground)] text-center py-4">{t('tasks.boardEmpty')}</p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
      </LoadingRegion>}

      {hasMore && !loading && !error && (
        <div className="flex justify-center">
          <button type="button" onClick={onLoadMore} disabled={loadingMore} className="btn ghost">
            {loadingMore ? t('tasks.loadingMore') : t('tasks.loadMore')}
          </button>
        </div>
      )}
    </div>
  );
};

/** Skeleton của chế độ bảng: cùng số cột, độ rộng và khoảng cách với cột thật. */
function BoardSkeleton() {
  return (
    <div aria-hidden="true" className="flex gap-3 overflow-x-hidden pb-2">
      {BOARD_COLUMNS.map((column) => (
        <div key={column.id} className="flex-none w-[260px] min-h-[220px]">
          <div className="px-1 pb-3"><Skeleton className="h-3 w-20" /></div>
          <div className="space-y-2.5 px-0.5">
            {[0, 1].map((card) => (
              <div key={card} className="rounded-lg bg-[var(--card)] p-3 space-y-3 shadow-sm">
                <Skeleton className="h-3 w-3/4" />
                <div className="flex items-center justify-between"><Skeleton className="h-3 w-3" /><Skeleton className="h-3 w-16" /></div>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
