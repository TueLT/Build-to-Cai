import React, { useState } from 'react';
import { ApiError, TaskView } from '../../api/client';
import { MultiAgentArchitectureDiagram } from './MultiAgentArchitectureDiagram';
import { AnalyticsChartWidget } from './AnalyticsChartWidget';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MockDataBadge, MockDataNotice } from '../common/MockDataBadge';
import { MorphIcon } from '../common/MorphIcon';
import { Sparkles, ArrowRight, Send, MessageSquare, CheckCircle2, ChevronRight } from 'lucide';
import { TASK_STATUS_LABEL, TASK_STATUS_TONE } from './apiLabels';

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
        <MockDataNotice className="w-full">
          Sơ đồ đội tác tử, mascot và cấp bậc bên dưới là <strong>dữ liệu mô phỏng</strong>:{' '}
          <span className="mono">GET /api/v1/agents</span> còn trả 501 nên chưa có danh sách tác tử thật.
        </MockDataNotice>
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
            <span className="relative flex h-2.5 w-2.5">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75" />
              <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-amber-500" />
            </span>
            <h2 className="text-sm font-bold tracking-tight text-[var(--foreground)] uppercase flex items-center gap-2">
              <span>Việc cần xử lý</span>
              <span className="text-xs normal-case font-medium px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60">
                {pendingTasks.length} task
              </span>
            </h2>
          </div>

          <button
            type="button"
            onClick={onViewAllTasks}
            className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline flex items-center gap-1 transition-colors"
          >
            <span>Xem tất cả công việc</span>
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
                  Không có task nào đang chờ
                </strong>
                <p className="text-xs text-[var(--muted-foreground)]">
                  API không trả task nào ở trạng thái chờ cho danh tính hiện tại.
                </p>
              </div>
            )}
          </div>
        )}

        <p className="text-[11px] text-[var(--muted-foreground)]">
          Phiếu duyệt gắn với proposal của run, không gắn trực tiếp vào task: mở từ hội thoại khi run
          dừng ở trạng thái chờ duyệt.
        </p>
      </div>

      {/* Widget số liệu: giữ nguyên giao diện mockup, chưa có route analytics nên dữ liệu là mô phỏng. */}
      <div className="w-full max-w-5xl flex flex-col space-y-2">
        <div className="flex items-center gap-2 px-1">
          <h2 className="text-sm font-bold tracking-tight text-[var(--foreground)] uppercase">
            Biểu đồ số liệu
          </h2>
          <MockDataBadge reason="Chưa có route analytics trong contracts/openapi.json." />
        </div>
        <AnalyticsChartWidget theme={theme} />
      </div>

      <div className="w-full max-w-5xl flex flex-col space-y-2.5 pt-1">
        <div className="flex items-center gap-2 overflow-x-auto pb-1 text-xs no-scrollbar">
          <span className="text-[11px] font-semibold text-[var(--muted-foreground)] uppercase flex items-center gap-1 flex-none">
            <MorphIcon icon={Sparkles} size={13} className="text-blue-500" />
            Gợi ý:
          </span>
          {[
            'Số tài xế không hoạt động tuần này thế nào?',
            'Tổng hợp bằng chứng cho biến động tuần qua',
          ].map((suggestion) => (
            <button
              key={suggestion}
              type="button"
              onClick={() => onAssignWork(suggestion)}
              disabled={sending}
              className="px-3 py-1 rounded-full text-xs font-medium bg-slate-100 hover:bg-blue-50 hover:text-blue-600 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-[var(--foreground)] border border-slate-200/80 dark:border-zinc-700/80 transition-all flex-none disabled:opacity-40"
            >
              {suggestion}
            </button>
          ))}
        </div>

        <form
          onSubmit={handleSubmit}
          className="w-full rounded-2xl border border-slate-200 dark:border-zinc-800 bg-[var(--card)] shadow-md p-2 sm:p-2.5 flex items-center gap-2 focus-within:ring-2 focus-within:ring-blue-500/40 transition-all"
        >
          <div className="w-8 h-8 rounded-xl bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400 flex items-center justify-center flex-none">
            <MorphIcon icon={MessageSquare} size={16} />
          </div>

          <input
            id="workspace-chat-prompt"
            value={promptText}
            onChange={(event) => setPromptText(event.target.value)}
            aria-label="Nội dung giao việc"
            placeholder="Nhập yêu cầu để gửi cho đội tác tử (tạo hội thoại thật và gửi message)…"
            className="text-sm flex-1 bg-transparent border-none outline-none py-1.5 px-2 text-[var(--foreground)] placeholder:text-[var(--muted-foreground)]"
          />

          <button
            type="submit"
            disabled={!promptText.trim() || sending}
            className="btn primary !rounded-xl !h-9 !px-4 text-xs flex items-center gap-1.5 flex-none font-semibold transition-all disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <span>{sending ? 'Đang gửi…' : 'Giao việc / Gửi lệnh'}</span>
            <MorphIcon icon={Send} size={13} />
          </button>
        </form>
      </div>
    </div>
  );
};
