import React, { useEffect, useState } from 'react';
import { ApiError, TaskView } from '../../api/client';
import { MultiAgentArchitectureDiagram } from './MultiAgentArchitectureDiagram';
import { AnalyticsChartWidget } from './AnalyticsChartWidget';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { ArrowRight, Send, MessageSquare, CheckCircle2, ChevronRight } from 'lucide';
import { TASK_STATUS_LABEL, TASK_STATUS_TONE } from './apiLabels';

// Widget số liệu là mock, chưa nối analytics thật: chỉ hiện khi câu hỏi có vẻ liên quan số liệu,
// tránh gây hiểu nhầm là biểu đồ luôn phản ánh nội dung đang hỏi.
const DATA_QUERY_KEYWORDS = [
  'số liệu', 'doanh số', 'doanh thu', 'chỉ số', 'thống kê', 'biểu đồ',
  'báo cáo', 'phân tích', 'kpi', 'metric', 'dashboard', 'revenue',
  'sales', 'analytics', 'report', 'chart',
];

function isDataQuery(text: string): boolean {
  const normalized = text.trim().toLowerCase();
  if (!normalized) return false;
  return DATA_QUERY_KEYWORDS.some((keyword) => normalized.includes(keyword));
}

// Xoay vòng khi không có task nào cần xử lý — mời giao việc mới thay vì để trạng thái trống tĩnh.
const EMPTY_TASKS_CTAS = [
  'Bạn muốn giao việc gì tiếp theo?',
  'Đội agent đang sẵn sàng nhận việc mới.',
  'Gõ một yêu cầu, để agent lo phần còn lại.',
  'Có báo cáo cần tổng hợp? Giao ngay cho agent.',
  'Nghĩ ra việc thú vị nào đó cho đội ngũ hôm nay?',
];
const EMPTY_TASKS_CTA_INTERVAL_MS = 7000;

function EmptyTasksCta() {
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    if (paused) return;
    const id = setInterval(
      () => setIndex((i) => (i + 1) % EMPTY_TASKS_CTAS.length),
      EMPTY_TASKS_CTA_INTERVAL_MS
    );
    return () => clearInterval(id);
  }, [paused]);

  return (
    <p
      key={index}
      tabIndex={0}
      role="status"
      aria-live="polite"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      style={{ fontFamily: '"Times New Roman", Times, serif' }}
      className="cta-fade-in text-xl sm:text-2xl text-[var(--muted-foreground)] whitespace-nowrap outline-none rounded"
    >
      "{EMPTY_TASKS_CTAS[index]}"
    </p>
  );
}

interface WorkspaceViewProps {
  /** Task thật từ GET /api/v1/tasks. */
  tasks: TaskView[];
  tasksLoading: boolean;
  tasksError: ApiError | null;
  onReloadTasks: () => void;
  selectedAgentId: string | null;
  theme?: 'light' | 'dark';
  sending: boolean;
  onSelectAgent: (id: string) => void;
  onSelectTask: (task: TaskView) => void;
  onViewAllTasks: () => void;
  onAssignWork: (prompt: string) => void;
}

export const WorkspaceView: React.FC<WorkspaceViewProps> = ({
  tasks,
  tasksLoading,
  tasksError,
  onReloadTasks,
  selectedAgentId,
  theme,
  sending,
  onSelectAgent,
  onSelectTask,
  onViewAllTasks,
  onAssignWork,
}) => {
  const [promptText, setPromptText] = useState('');

  // "Cần xử lý" theo contract: task chưa ai nhận (open) hoặc đang chờ người/quyền (waiting).
  const pendingTasks = tasks.filter((task) => task.status === 'open' || task.status === 'waiting');

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!promptText.trim() || sending) return;
    onAssignWork(promptText.trim());
    setPromptText('');
  };

  return (
    <div className="w-full h-full relative overflow-y-auto bg-[var(--background)] flex flex-col items-center justify-start p-3 sm:p-6 select-none space-y-6 pb-28">
      <div className="w-full max-w-5xl flex flex-col items-center space-y-2">
        <div className="w-full">
          <MultiAgentArchitectureDiagram
            onSelectAgent={onSelectAgent}
            selectedAgentId={selectedAgentId}
            theme={theme}
          />
        </div>
      </div>

      <div className="w-full max-w-5xl flex flex-col space-y-3">
        <div className="flex items-center justify-between px-1">
          <div className="flex items-center gap-2.5">
            <h2 className="text-sm font-bold tracking-tight text-[var(--foreground)] uppercase flex items-center gap-2">
              <span>Nhiệm vụ</span>
            </h2>
          </div>

          <button
            type="button"
            onClick={onViewAllTasks}
            className="text-xs font-medium text-blue-600 dark:text-blue-400 flex items-center gap-1 transition-colors"
          >
            <span>Xem tất cả</span>
            <MorphIcon icon={ArrowRight} size={13} />
          </button>
        </div>

        {tasksError && <ApiErrorBanner error={tasksError} onRetry={onReloadTasks} />}
        {tasksLoading && <ApiLoading label="Đang tải task từ API…" />}

        {!tasksLoading && !tasksError && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
            {pendingTasks.length > 0 ? (
              pendingTasks.map((task) => (
                <div
                  key={task.task_id}
                  className="rounded-xl border border-slate-200 dark:border-zinc-800 bg-[var(--card)] p-4 shadow-xs hover:shadow-md transition-all flex flex-col justify-between space-y-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className={`status ${TASK_STATUS_TONE[task.status]}`}>
                      <span className="dot" />
                      <span>{TASK_STATUS_LABEL[task.status]}</span>
                    </span>
                    <span className="text-[11px] text-[var(--muted-foreground)] mono">
                      v{task.version}
                    </span>
                  </div>

                  <div className="space-y-1.5">
                    <h3
                      onClick={() => onSelectTask(task)}
                      className="text-sm font-semibold text-[var(--foreground)] hover:text-blue-600 dark:hover:text-blue-400 cursor-pointer transition-colors leading-snug line-clamp-2"
                    >
                      {task.objective}
                    </h3>
                    <p className="text-[11px] text-[var(--muted-foreground)] mono">{task.task_id}</p>
                  </div>

                  <div className="pt-2.5 border-t border-slate-100 dark:border-zinc-800/80 flex items-center justify-between gap-2">
                    <span className="text-xs text-[var(--muted-foreground)] truncate">
                      Người nhận: <span className="mono">{task.assignee_ref}</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => onSelectTask(task)}
                      className="btn ghost !h-7 !px-2.5 text-xs inline-flex items-center gap-1"
                    >
                      <span>Chi tiết</span>
                      <MorphIcon icon={ChevronRight} size={13} />
                    </button>
                  </div>
                </div>
              ))
            ) : (
              <div className="col-span-full rounded-xl border border-slate-200 dark:border-zinc-800 bg-[var(--card)] p-6 text-center flex flex-col items-center justify-center space-y-1.5">
                <div className="w-10 h-10 rounded-full bg-emerald-100 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 flex items-center justify-center">
                  <MorphIcon icon={CheckCircle2} size={20} />
                </div>
                <strong className="text-sm font-semibold text-[var(--foreground)]">
                  Không có công việc cần xử lý.
                </strong>
                <EmptyTasksCta />
              </div>
            )}
          </div>
        )}
      </div>

      {/* Widget số liệu: giữ nguyên giao diện mockup, chưa có route analytics nên dữ liệu là mô phỏng. */}
      {isDataQuery(promptText) && (
        <div className="w-full max-w-5xl flex flex-col space-y-2">
          <div className="flex items-center gap-2 px-1">
            <h2 className="text-sm font-bold tracking-tight text-[var(--foreground)] uppercase">
              Biểu đồ số liệu
            </h2>
          </div>
          <AnalyticsChartWidget theme={theme} />
        </div>
      )}

      <div className="w-full max-w-5xl flex flex-col space-y-2.5 pt-1">
        <form
          onSubmit={handleSubmit}
          className="w-full rounded-[28px] border border-[var(--border)] bg-[var(--card)] shadow-xs p-2 pl-4 flex items-center gap-2 transition-colors focus-within:border-[var(--foreground)]/25"
        >
          <span className="flex h-8 w-8 flex-none items-center justify-center text-[var(--muted-foreground)]">
            <MorphIcon icon={MessageSquare} size={16} />
          </span>

          <input
            id="workspace-chat-prompt"
            value={promptText}
            onChange={(event) => setPromptText(event.target.value)}
            aria-label="Nội dung giao việc"
            placeholder="Nhập yêu cầu…"
            className="text-sm flex-1 bg-transparent border-none outline-none py-1.5 px-1 text-[var(--foreground)] placeholder:text-[var(--muted-foreground)]"
          />

          <button
            type="submit"
            disabled={!promptText.trim() || sending}
            className="flex h-9 flex-none items-center gap-1.5 rounded-full bg-[var(--foreground)] px-4 text-xs font-semibold text-[var(--background)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-30"
          >
            <span>{sending ? 'Đang gửi…' : 'Giao việc'}</span>
            <MorphIcon icon={Send} size={13} />
          </button>
        </form>
      </div>
    </div>
  );
};
