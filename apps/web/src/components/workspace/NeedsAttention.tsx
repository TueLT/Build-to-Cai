import React from 'react';
import { TaskItem, Agent } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { ShieldAlert, HelpCircle, Check, ArrowRight } from 'lucide';

interface NeedsAttentionProps {
  tasks: TaskItem[];
  agents: Agent[];
  onSelectTask: (task: TaskItem) => void;
  onViewAllTasks: () => void;
}

export const NeedsAttention: React.FC<NeedsAttentionProps> = ({
  tasks,
  agents,
  onSelectTask,
  onViewAllTasks,
}) => {
  const pendingItems = tasks.filter((t) => t.approval || t.input);

  const getAgentName = (agentId: string) => {
    return agents.find((a) => a.id === agentId)?.name || agentId;
  };

  return (
    <section className="attention">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold text-[var(--foreground)]">Needs your attention</h2>
          <span className="badge amber">{pendingItems.length}</span>
        </div>
        <button
          type="button"
          onClick={onViewAllTasks}
          className="btn ghost text-xs flex items-center gap-1 text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
        >
          <span>View all work</span>
          <MorphIcon icon={ArrowRight} size={14} />
        </button>
      </div>

      <div className="space-y-0 border-t border-[var(--border)]">
        {pendingItems.length > 0 ? (
          pendingItems.map((task) => (
            <div key={task.id} className="attention-row">
              <div className="attention-symbol">
                <MorphIcon
                  icon={task.approval ? ShieldAlert : HelpCircle}
                  size={16}
                  className="text-[var(--amber)]"
                />
              </div>

              <div className="row-copy">
                <strong className="text-sm font-semibold text-[var(--foreground)] hover:text-[var(--blue)] cursor-pointer" onClick={() => onSelectTask(task)}>
                  {task.title}
                </strong>
                <p className="text-xs text-[var(--muted-foreground)] mt-0.5">
                  <span className="font-medium text-[var(--foreground)]">{getAgentName(task.agent)}</span>
                  {' · '}
                  {task.approval
                    ? 'Yêu cầu phê duyệt cập nhật tài liệu Confluence'
                    : 'Cần chỉ đạo tiêu chuẩn ưu tiên đánh giá'}
                </p>
              </div>

              <button
                type="button"
                onClick={() => onSelectTask(task)}
                className={`btn ${task.approval ? 'primary' : ''} text-xs`}
              >
                {task.approval ? 'Review request' : 'Give input'}
              </button>
            </div>
          ))
        ) : (
          <div className="attention-row">
            <div className="w-8 h-8 rounded-full bg-[var(--green-soft)] text-[var(--green)] flex items-center justify-center flex-none">
              <MorphIcon icon={Check} size={16} />
            </div>
            <div>
              <strong className="text-sm font-medium">All caught up</strong>
              <p className="text-xs text-[var(--muted-foreground)]">Không có yêu cầu phê duyệt nào đang chờ.</p>
            </div>
          </div>
        )}
      </div>
    </section>
  );
};
