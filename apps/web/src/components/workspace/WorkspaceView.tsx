import React, { useState } from 'react';
import { Agent, TaskItem, Persona } from '../../types/cai-workspace';
import { MultiAgentArchitectureDiagram } from './MultiAgentArchitectureDiagram';
import { PixelMascotAvatar } from './PixelMascotSvgNode';
import { MorphIcon } from '../common/MorphIcon';
import {
  Sparkles,
  ArrowRight,
  ShieldCheck,
  HelpCircle,
  CheckCircle2,
  Send,
  MessageSquare,
  Clock,
  ChevronRight,
} from 'lucide';

interface WorkspaceViewProps {
  currentPersona: Persona;
  agents: Agent[];
  tasks: TaskItem[];
  selectedAgentId: string | null;
  theme?: 'light' | 'dark';
  onSelectAgent: (id: string) => void;
  onSelectTask: (task: TaskItem) => void;
  onApproveTask?: (taskId: string) => void;
  onResolveTask?: (taskId: string) => void;
  onViewAllTasks: () => void;
  onOpenStudio?: () => void;
  onOpenNewTask?: () => void;
  onAssignWork: (prompt: string) => void;
}

export const WorkspaceView: React.FC<WorkspaceViewProps> = ({
  agents,
  tasks,
  selectedAgentId,
  theme,
  onSelectAgent,
  onSelectTask,
  onApproveTask,
  onViewAllTasks,
  onAssignWork,
}) => {
  const [promptText, setPromptText] = useState('');

  // Lọc các công việc cần phê duyệt hoặc cần chỉ đạo từ người dùng
  const pendingTasks = tasks.filter((t) => t.approval || t.status === 'review' || t.input);

  const getAgent = (agentId: string) => {
    return agents.find((a) => a.id === agentId || a.alias === agentId);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!promptText.trim()) return;
    onAssignWork(promptText);
    setPromptText('');
  };

  const handleSuggestionClick = (suggestion: string) => {
    setPromptText(suggestion);
    onAssignWork(suggestion);
  };

  return (
    <div className="w-full h-full relative overflow-y-auto bg-[var(--background)] flex flex-col items-center justify-start p-3 sm:p-6 select-none space-y-6 pb-28">
      {/* 1. Phần Sơ đồ kiến trúc 3 tầng Mascot (1-3-6) */}
      <div className="w-full max-w-5xl flex flex-col items-center">
        <div className="w-full">
          <MultiAgentArchitectureDiagram
            onSelectAgent={onSelectAgent}
            selectedAgentId={selectedAgentId}
            theme={theme}
          />
        </div>
      </div>

      {/* 2. Phần Các việc cần Approve bên Task/Work */}
      <div className="w-full max-w-5xl flex flex-col space-y-3">
        <div className="flex items-center justify-between px-1">
          <div className="flex items-center gap-2.5">
            <span className="relative flex h-2.5 w-2.5">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75" />
              <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-amber-500" />
            </span>
            <h2 className="text-sm font-bold tracking-tight text-[var(--foreground)] uppercase flex items-center gap-2">
              <span>Việc cần phê duyệt & xử lý</span>
              <span className="text-xs normal-case font-medium px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60">
                {pendingTasks.length} nhiệm vụ chờ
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

        {/* Danh sách các thẻ công việc cần duyệt */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          {pendingTasks.length > 0 ? (
            pendingTasks.map((task) => {
              const assignedAgent = getAgent(task.agent);

              return (
                <div
                  key={task.id}
                  className="rounded-xl border border-slate-200 dark:border-zinc-800 bg-[var(--card)] p-4 shadow-xs hover:shadow-md transition-all flex flex-col justify-between space-y-3 relative group"
                >
                  {/* Card Header: Huy hiệu loại việc & Thời gian */}
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={`text-[11px] font-semibold px-2.5 py-1 rounded-full inline-flex items-center gap-1.5 ${
                        task.approval
                          ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300 border border-amber-200 dark:border-amber-800/50'
                          : 'bg-blue-100 text-blue-800 dark:bg-blue-950/50 dark:text-blue-300 border border-blue-200 dark:border-blue-800/50'
                      }`}
                    >
                      <MorphIcon
                        icon={task.approval ? ShieldCheck : HelpCircle}
                        size={13}
                      />
                      <span>{task.approval ? 'Chờ duyệt xuất bản' : 'Cần chỉ đạo quyết định'}</span>
                    </span>

                    <span className="text-[11px] text-[var(--muted-foreground)] flex items-center gap-1">
                      <MorphIcon icon={Clock} size={12} />
                      <span>{task.date}</span>
                    </span>
                  </div>

                  {/* Card Body: Tiêu đề, Tác tử phụ trách & Mô tả */}
                  <div className="space-y-1.5">
                    <h3
                      onClick={() => onSelectTask(task)}
                      className="text-sm font-semibold text-[var(--foreground)] hover:text-blue-600 dark:hover:text-blue-400 cursor-pointer transition-colors leading-snug line-clamp-1"
                    >
                      [{task.id}] {task.title}
                    </h3>
                    <p className="text-xs text-[var(--muted-foreground)] line-clamp-2 leading-relaxed">
                      {task.summary}
                    </p>
                  </div>

                  {/* Card Footer: Tác tử xử lý & Các nút hành động */}
                  <div className="pt-2.5 border-t border-slate-100 dark:border-zinc-800/80 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      {assignedAgent?.scheme ? (
                        <PixelMascotAvatar
                          frame={assignedAgent.frame || 'idle'}
                          scheme={assignedAgent.scheme}
                          size={24}
                          className="flex-none"
                        />
                      ) : (
                        <div className="w-6 h-6 rounded-md bg-blue-100 dark:bg-blue-950 text-blue-600 dark:text-blue-400 flex items-center justify-center font-bold text-[10px] flex-none">
                          {(assignedAgent?.name || task.agent).slice(0, 2).toUpperCase()}
                        </div>
                      )}
                      <span className="text-xs font-medium text-[var(--foreground)] truncate">
                        {assignedAgent?.name || task.agent}
                      </span>
                    </div>

                    <div className="flex items-center gap-1.5 flex-none">
                      <button
                        type="button"
                        onClick={() => onSelectTask(task)}
                        className="btn ghost !h-7 !px-2.5 text-xs text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
                      >
                        <span>Chi tiết</span>
                      </button>

                      {task.approval && onApproveTask && (
                        <button
                          type="button"
                          onClick={() => onApproveTask(task.id)}
                          className="btn primary !h-7 !px-3 text-xs bg-emerald-600 hover:bg-emerald-700 text-white border-transparent font-medium shadow-xs inline-flex items-center gap-1"
                        >
                          <MorphIcon icon={CheckCircle2} size={13} />
                          <span>Duyệt</span>
                        </button>
                      )}

                      {task.input && (
                        <button
                          type="button"
                          onClick={() => onSelectTask(task)}
                          className="btn primary !h-7 !px-3 text-xs inline-flex items-center gap-1"
                        >
                          <span>Chỉ đạo</span>
                          <MorphIcon icon={ChevronRight} size={13} />
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })
          ) : (
            <div className="col-span-full rounded-xl border border-slate-200 dark:border-zinc-800 bg-[var(--card)] p-6 text-center flex flex-col items-center justify-center space-y-1.5">
              <div className="w-10 h-10 rounded-full bg-emerald-100 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 flex items-center justify-center">
                <MorphIcon icon={CheckCircle2} size={20} />
              </div>
              <strong className="text-sm font-semibold text-[var(--foreground)]">
                Tất cả công việc đã được xử lý xong!
              </strong>
              <p className="text-xs text-[var(--muted-foreground)]">
                Không có yêu cầu phê duyệt hoặc chỉ đạo nào đang chờ xử lý lúc này.
              </p>
            </div>
          )}
        </div>
      </div>

      {/* 3. Phần Chat để gọi AI ở dưới */}
      <div className="w-full max-w-5xl flex flex-col space-y-2.5 pt-1">
        {/* Thanh gợi ý prompt nhanh */}
        <div className="flex items-center gap-2 overflow-x-auto pb-1 text-xs no-scrollbar">
          <span className="text-[11px] font-semibold text-[var(--muted-foreground)] uppercase flex items-center gap-1 flex-none">
            <MorphIcon icon={Sparkles} size={13} className="text-blue-500" />
            Gợi ý gọi AI:
          </span>
          {[
            'Phân tích tăng trưởng doanh số & người dùng',
            'So sánh tính năng & chi phí các giải pháp',
            'Phát lệnh truyền thư điều phối tuần mới',
          ].map((suggestion, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => handleSuggestionClick(suggestion)}
              className="px-3 py-1 rounded-full text-xs font-medium bg-slate-100 hover:bg-blue-50 hover:text-blue-600 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-[var(--foreground)] border border-slate-200/80 dark:border-zinc-700/80 transition-all flex-none"
            >
              {suggestion}
            </button>
          ))}
        </div>

        {/* Khung chat và gõ lệnh gọi AI */}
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
            onChange={(e) => setPromptText(e.target.value)}
            placeholder="Nhập yêu cầu để trò chuyện hoặc gọi đội ngũ tác tử AI thực thi..."
            className="text-sm flex-1 bg-transparent border-none outline-none py-1.5 px-2 text-[var(--foreground)] placeholder:text-[var(--muted-foreground)]"
          />

          <button
            type="submit"
            disabled={!promptText.trim()}
            className="btn primary !rounded-xl !h-9 !px-4 text-xs flex items-center gap-1.5 flex-none font-semibold transition-all disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <span>Giao việc / Gửi lệnh</span>
            <MorphIcon icon={Send} size={13} />
          </button>
        </form>
      </div>
    </div>
  );
};
