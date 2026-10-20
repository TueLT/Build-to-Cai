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
import { previewText } from './displayText';
import { RefName } from './identityDisplay';

export type TaskScope = 'mine' | 'requested' | 'all';
type KindFilter = 'all' | TaskView['assignee_kind'];
type ViewMode = 'list' | 'board';

const BOARD_COLUMNS: { id: TaskStatus }[] = [
  { id: 'open' }, { id: 'in_progress' }, { id: 'waiting' }, { id: 'completed' }, { id: 'failed' },
];
/** Lưới của chế độ bảng (dùng chung cho skeleton): cột tối thiểu 200px, giãn đều khi còn chỗ. */
const BOARD_GRID = 'grid grid-cols-[repeat(5,minmax(200px,1fr))] gap-3';
const BOARD_LANE = 'min-w-0 min-h-[220px] rounded-xl border border-[var(--border)] bg-[var(--sidebar)]';
const BOARD_LANE_HEADER = 'flex items-center gap-2 px-3 py-2.5 border-b border-[var(--border)] flex-none';
const BOARD_CARD = 'rounded-lg border border-[var(--border)] bg-[var(--card)] p-3';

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
    <span className={`badge ${kind === 'user' ? 'info' : 'purple'} inline-flex flex-none items-center gap-1`}>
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
  const th = 'text-left font-semibold text-xs uppercase tracking-wider whitespace-nowrap text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]';

  return (
    <div className="space-y-4">
      {/* Một hàng công cụ: phạm vi + tìm kiếm, cụm lọc, cụm thao tác (chế độ xem + giao việc). Khi hẹp, mỗi cụm xuống dòng
          nguyên khối thay vì rơi lẻ từng nút. */}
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

        <div className="flex items-center gap-2 h-[var(--control-height)] px-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] flex-1 min-w-[200px] max-w-sm has-[:focus-visible]:ring-1 has-[:focus-visible]:ring-[var(--ring)] has-[:focus-visible]:border-[var(--ring)] transition-colors">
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

        <div className="flex items-center gap-2.5 flex-none">
          <Dropdown<KindFilter> options={kindOptions} value={kind} onChange={setKind} showCheckmark
            aria-label={t('tasks.kindFilter')} className="flex-none" />
          <Dropdown<'all' | TaskStatus> options={statusOptions} value={statusFilter} onChange={setStatusFilter} showCheckmark
            aria-label={t('tasks.statusFilter')} className="flex-none" />
        </div>

        <div className="ml-auto flex items-center gap-2.5 flex-none">
          <div role="radiogroup" aria-label={t('tasks.viewMode.label')}
            className="flex items-center h-[var(--control-height)] rounded-[var(--radius-md)] border border-[var(--border)] p-0.5 gap-0.5 flex-none">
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
          <button type="button" onClick={onOpenNewTask} className="btn primary flex-none">
            <MorphIcon icon={Plus} size={16} />
            <span>{t('tasks.newTask')}</span>
          </button>
        </div>
      </div>

      {error && <ApiErrorBanner error={error} onRetry={onReload} />}

      {!error && <LoadingRegion loading={loading} label={t('tasks.loading')}
        skeleton={viewMode === 'list' ? <SkeletonTable columns={5} /> : <BoardSkeleton />}>
      {viewMode === 'list' && (
        // tasks-list: container query trong styles.css. Khung hẹp (mobile, hoặc có Inspector mở) thì mỗi dòng thành thẻ,
        // không bắt cuộn ngang mới đọc được mục tiêu.
        <div className="tasks-list rounded-xl border border-[var(--border)] bg-[var(--background)] overflow-hidden">
          <div className="overflow-x-auto">
            {/* table-fixed + colgroup: cột phụ có độ rộng cố định, cột Mục tiêu nhận phần còn lại. Bảng auto layout
                co cột Mục tiêu trước (line-clamp) nên nó luôn hẹp nhất. */}
            <table className="tasks-table w-full table-fixed text-xs border-collapse">
              <colgroup>
                <col />
                <col className="w-[22%]" />
                <col className="w-[22%]" />
                <col className="w-[96px]" />
                <col className="w-[120px]" />
              </colgroup>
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
                  // Việc giao cho mình đang chờ nhận / chờ mình (cùng điều kiện số trên sidebar): Style 3 Mực tô cam
                  // (`needs-me-row`, `needs-me` trong styles.css); Style 1/2 không đổi.
                  const needsMe = task.assignee_ref === devUser && (task.status === 'open' || task.status === 'waiting');
                  return (
                    <tr
                      key={task.task_id}
                      onClick={() => onSelectTask(task)}
                      aria-selected={selectedTaskId === task.task_id}
                      className={`border-b border-[var(--border)] last:border-b-0 hover:bg-[var(--secondary)]/60 cursor-pointer transition-colors ${
                        selectedTaskId === task.task_id ? 'bg-[var(--secondary)]/60' : needsMe ? 'needs-me-row' : ''}`}
                    >
                      <td className="tasks-cell-objective py-2.5 pl-4 pr-3">
                        {/* Mã task (task_ + hex) không hiện cho người dùng; rê chuột vào mục tiêu để xem khi cần tra log. */}
                        <button type="button" title={task.task_id} className="font-semibold text-xs text-left text-[var(--foreground)] hover:underline line-clamp-1"
                          onClick={(event) => { event.stopPropagation(); onSelectTask(task); }}>
                          {previewText(task.objective)}
                        </button>
                      </td>
                      <td className="tasks-cell-requester py-2.5 px-3 text-xs text-[var(--muted-foreground)]">
                        <span className="tasks-cell-label">{t('tasks.columns.requester')}</span>
                        <RefName refId={task.requester_ref} />
                      </td>
                      <td className="tasks-cell-assignee py-2.5 px-3 text-xs text-[var(--foreground)]">
                        <span className="tasks-cell-label">{t('tasks.columns.assignee')}</span>
                        <RefName refId={task.assignee_ref} />
                      </td>
                      <td className="tasks-cell-kind py-2.5 px-3"><AssigneeKindBadge kind={task.assignee_kind} /></td>
                      <td className="tasks-cell-status py-2.5 pl-3 pr-4">
                        <span className={`badge ${STATUS_TONE_BADGE_CLASS[tone]} ${needsMe ? 'needs-me' : ''}`}>{taskStatusLabel(task.status)}</span>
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
        // Lưới 5 cột co giãn: vừa khung khi đủ rộng (≥ 5 × 200px), hẹp hơn thì mới cuộn ngang.
        <div className={`${BOARD_GRID} overflow-x-auto pb-2`}>
          {BOARD_COLUMNS.map((column) => {
            const columnTasks = filteredTasks.filter((task) =>
              column.id === 'failed'
                ? task.status === 'failed' || task.status === 'cancelled'
                : task.status === column.id
            );
            return (
              // Mỗi cột là một làn có nền + viền riêng: thẻ (--card) cùng màu nền trang, không có làn thì ranh giới
              // giữa các cột và giữa các thẻ không thấy được.
              <section
                key={column.id}
                aria-label={taskStatusLabel(column.id)}
                className={`${BOARD_LANE} flex flex-col max-h-[calc(100vh-320px)]`}
              >
                <header className={BOARD_LANE_HEADER}>
                  <span className="h-2 w-2 rounded-full flex-none" style={{ background: STATUS_TONE_COLOR_VAR[TASK_STATUS_TONE[column.id]] }} />
                  <span className="text-xs font-semibold text-[var(--foreground)] uppercase tracking-wide truncate">{taskStatusLabel(column.id)}</span>
                  <span className="ml-auto text-xs tabular-nums text-[var(--muted-foreground)]">{columnTasks.length}</span>
                </header>

                <div className="flex-1 overflow-y-auto space-y-2 p-2">
                  {columnTasks.map((task) => (
                    <button
                      key={task.task_id}
                      type="button"
                      onClick={() => onSelectTask(task)}
                      title={previewText(task.objective, Infinity)}
                      aria-pressed={selectedTaskId === task.task_id}
                      className={`${BOARD_CARD} w-full text-left space-y-2.5 hover:border-[var(--input)] hover:shadow-sm transition-[border-color,box-shadow] ${
                        selectedTaskId === task.task_id ? 'border-[var(--selected)] ring-1 ring-[var(--selected)]' : ''}`}
                    >
                      {/* Mục tiêu là thứ phân biệt các thẻ; mã task không hiện cho người dùng (giống bảng). */}
                      <p className="text-xs font-semibold text-[var(--foreground)] line-clamp-2">{previewText(task.objective)}</p>
                      <div className="flex items-center justify-between gap-2 min-w-0">
                        <RefName refId={task.assignee_ref} className="text-xs text-[var(--muted-foreground)]" />
                        {task.status === 'cancelled'
                          ? <span className={`badge ${STATUS_TONE_BADGE_CLASS[TASK_STATUS_TONE.cancelled]} flex-none`}>{taskStatusLabel('cancelled')}</span>
                          : <AssigneeKindBadge kind={task.assignee_kind} />}
                      </div>
                    </button>
                  ))}
                  {columnTasks.length === 0 && (
                    <p className="text-xs text-[var(--muted-foreground)] px-1 py-1">{t('tasks.boardEmpty')}</p>
                  )}
                </div>
              </section>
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
    <div aria-hidden="true" className={`${BOARD_GRID} overflow-x-hidden pb-2`}>
      {BOARD_COLUMNS.map((column) => (
        <div key={column.id} className={BOARD_LANE}>
          <div className={BOARD_LANE_HEADER}><Skeleton className="h-3 w-20" /></div>
          <div className="space-y-2 p-2">
            {[0, 1].map((card) => (
              <div key={card} className={`${BOARD_CARD} space-y-3`}>
                <Skeleton className="h-3 w-3/4" />
                <div className="flex items-center justify-between"><Skeleton className="h-3 w-24" /><Skeleton className="h-3 w-10" /></div>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
