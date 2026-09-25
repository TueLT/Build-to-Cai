import React, { useEffect, useRef, useState } from 'react';
import { Agent } from '../../types/cai-workspace';
import { ApiError, TaskView } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { X, HelpCircle, Plug, Settings, MessageSquare } from 'lucide';
import { PixelMascotAvatar } from './PixelMascotSvgNode';
import { TASK_STATUS_LABEL, TASK_STATUS_TONE } from './apiLabels';
import { getRefDisplay, RefAvatar } from './identityDisplay';
import { getTagDefinition } from '../../data/tagGlossary';
import { RoutinePanel } from './RoutinePanel';
import { TaskEvidenceSection } from './TaskDetailPanel';
import { RegistryAgentProfile } from './RegistryAgentProfile';

/** Nhãn trạng thái agent — chỉ 4 giá trị AgentStatus hỗ trợ (khác bộ status của task thật). */
const AGENT_STATUS_LABEL: Record<Agent['status'], string> = {
  running: 'Đang xử lý',
  idle: 'Sẵn sàng',
  waiting: 'Cần phản hồi',
  review: 'Cần duyệt',
};

interface InspectorProps {
  devUser?: string;
  onOpenConversation?: (id: string) => void;
  /** Mở hội thoại chung của team (composer) từ nút "Mở hội thoại" ở panel agent — chưa có luồng
   * hội thoại 1-1 riêng theo agent, nên tái dùng đúng lối vào "Giao việc mới" hiện có. */
  onStartAgentConversation?: () => void;
  /** Điều hướng sang trang "Cấu hình agent" — panel chỉ đọc này không tự chọn sẵn agent ở đó vì
   * id agent mô phỏng ở đây chưa map với agent_id thật của API cấu hình. */
  onConfigureAgent?: () => void;
  /** Agent vẫn là dữ liệu mô phỏng: GET /api/v1/agents còn trả 501. */
  selectedAgent: Agent | null;
  /** Task từ danh sách thật (GET /api/v1/tasks). */
  selectedTask: TaskView | null;
  /** Chi tiết đọc lại bằng GET /api/v1/tasks/{task_id}. */
  taskDetail: TaskView | null;
  taskDetailLoading: boolean;
  taskDetailError: ApiError | null;
  onReloadTaskDetail: () => void;
  onClose: () => void;
  onSelectAgent: (id: string) => void;
  onSelectTask: (task: TaskView) => void;
  allAgents: Agent[];
  allTasks: TaskView[];
  /** agent_id thật (registry) đang chọn; có thì hiện hồ sơ agent thật thay cho agent mô phỏng. */
  registryAgentId?: string | null;
  onSelectRegistryAgent?: (id: string) => void;
  /** Mở hội thoại mới với agent thật (chỉ agent nhận việc trực tiếp). */
  onStartConversationWithAgent?: (agentId: string) => void;
}

export const Inspector: React.FC<InspectorProps> = ({
  devUser,
  onOpenConversation,
  onStartAgentConversation,
  onConfigureAgent,
  selectedAgent,
  selectedTask,
  taskDetail,
  taskDetailLoading,
  taskDetailError,
  onReloadTaskDetail,
  onClose,
  onSelectAgent,
  onSelectTask,
  allAgents,
  allTasks,
  registryAgentId,
  onSelectRegistryAgent,
  onStartConversationWithAgent,
}) => {
  const [activeTab, setActiveTab] = useState<'profile' | 'work' | 'routines'>('profile');
  const [showConceptGlossary, setShowConceptGlossary] = useState(false);
  const conceptGlossaryRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!showConceptGlossary) return;
    const handleClickOutside = (event: MouseEvent) => {
      if (conceptGlossaryRef.current && !conceptGlossaryRef.current.contains(event.target as Node)) {
        setShowConceptGlossary(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [showConceptGlossary]);

  if (registryAgentId && !selectedTask && devUser) {
    return (
      <RegistryAgentProfile
        key={registryAgentId}
        agentId={registryAgentId}
        devUser={devUser}
        tasks={allTasks}
        onClose={onClose}
        onSelectAgent={(id) => onSelectRegistryAgent?.(id)}
        onSelectTask={onSelectTask}
        onStartConversation={onStartConversationWithAgent}
        onConfigureAgent={onConfigureAgent}
        onOpenConversation={onOpenConversation}
      />
    );
  }

  if (!selectedAgent && !selectedTask) {
    return null;
  }

  if (selectedTask) {
    // Ưu tiên bản chi tiết vừa đọc lại; danh sách có thể đã cũ hơn một version.
    const task = taskDetail && taskDetail.task_id === selectedTask.task_id ? taskDetail : selectedTask;
    return (
      <aside className="inspector">
        {/* <div className="inspect-header flex items-center justify-between pb-3 border-b border-[var(--border)] mb-4">
          <div className="flex items-center gap-2">
            <span className="mono text-xs font-semibold text-[var(--muted-foreground)]">
              {task.task_id}
            </span>
            <span className={`status ${TASK_STATUS_TONE[task.status]}`}>
              <span className="dot" />
              <span>{TASK_STATUS_LABEL[task.status]}</span>
            </span>
          </div>
          <button type="button" onClick={onClose} className="icon-button" title="Đóng" aria-label="Đóng">
            <MorphIcon icon={X} size={16} />
          </button>
        </div> */}

        <div className="space-y-4">
          <h2 className="text-base font-semibold leading-snug">{task.objective}</h2>

          {taskDetailLoading && <ApiLoading label="Đang đọc chi tiết task…" />}
          {taskDetailError && <ApiErrorBanner error={taskDetailError} onRetry={onReloadTaskDetail} />}

          <dl className="grid grid-cols-[88px,1fr] gap-x-3 gap-y-2.5 text-xs items-center">
            <dt className="text-[var(--muted-foreground)]">Người giao</dt>
            <dd className="flex items-center gap-1.5 min-w-0">
              <RefAvatar refId={task.requester_ref} size="tiny" />
              <span className="truncate">{getRefDisplay(task.requester_ref).label}</span>
            </dd>

            <dt className="text-[var(--muted-foreground)]">Người nhận</dt>
            <dd className="flex items-center gap-1.5 min-w-0">
              <RefAvatar refId={task.assignee_ref} size="tiny" />
              <span className="truncate">{getRefDisplay(task.assignee_ref).label}</span>
            </dd>

            <dt className="text-[var(--muted-foreground)]">Version</dt>
            <dd className="mono">v{task.version}</dd>

            <dt className="text-[var(--muted-foreground)]">Hội thoại</dt>
            <dd className="min-w-0 truncate">
              {task.conversation_id ? (
                onOpenConversation ? (
                  <button
                    type="button"
                    className="mono inline-flex max-w-full items-center gap-1 truncate text-[var(--blue)] hover:underline"
                    onClick={() => onOpenConversation(task.conversation_id!)}
                    title="Mở hội thoại gốc của task này"
                  >
                    <MorphIcon icon={MessageSquare} size={12} className="flex-none" />
                    <span className="truncate">{task.conversation_id}</span>
                  </button>
                ) : (
                  <span className="mono truncate">{task.conversation_id}</span>
                )
              ) : '—'}
            </dd>

            <dt className="text-[var(--muted-foreground)]">Task nguồn</dt>
            <dd className="mono truncate">{task.source_task_id ?? '—'}</dd>

            <dt className="text-[var(--muted-foreground)]">Kết quả</dt>
            <dd className="mono break-all">{task.result_ref ?? '—'}</dd>
          </dl>

          {/* Vùng đọc output: bố cục kiểu ChatGPT (card riêng, chữ giãn dòng thoải mái) để khi
              Spec 004 §3 có route trả nội dung kết quả đầy đủ, chỉ cần đổ nội dung mới vào đây —
              không phải thiết kế lại. Hiện tại vẫn chỉ có result_ref thật (một chuỗi tham chiếu,
              không phải nội dung), nên hiển thị đúng như vậy, không dựng nội dung thay thế. */}
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--muted-foreground)] mb-1.5">
              Kết quả
            </div>
            {task.result_ref ? (
              <div className="rounded-xl border border-[var(--border)] bg-[var(--card)] px-3.5 py-3">
                <p className="mono text-xs leading-relaxed text-[var(--foreground)] whitespace-pre-wrap break-all">
                  {task.result_ref}
                </p>
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-[var(--border)] px-3.5 py-3">
                <p className="text-xs text-[var(--muted-foreground)] italic">
                  Task chưa có kết quả — có thể chưa hoàn tất; nội dung bàn giao (nếu có) hiển thị
                  ở phần bên dưới.
                </p>
              </div>
            )}
          </div>

          <p className="text-[11px] text-[var(--muted-foreground)] leading-relaxed border-t border-[var(--border)] pt-3">
            Contract TaskView chỉ có các field trên; tiến độ từng bước và lịch sử thao tác cần
            route khác nên chưa hiển thị — không dựng số liệu thay thế.
          </p>

          {/* Nội dung bàn giao đã duyệt + bằng chứng nguồn (GET /tasks/{id}/detail).
              BE thẩm định lại toàn bộ quyền mỗi lần đọc; thiếu một quyền là không hiển thị. */}
          {devUser && (
            <div className="border-t border-[var(--border)] pt-3">
              <TaskEvidenceSection taskId={task.task_id} devUser={devUser} />
            </div>
          )}
        </div>
      </aside>
    );
  }

  if (!selectedAgent) {
    return null;
  }

  const agentTasks = allTasks.filter((task) => task.assignee_ref === selectedAgent.id);
  const subagents = allAgents.filter((agent) => agent.parent === selectedAgent.id);
  const reportsToAgent = selectedAgent.parent
    ? allAgents.find((agent) => agent.id === selectedAgent.parent) ?? null
    : null;
  const currentTask = agentTasks.find((task) => task.status !== 'completed') ?? null;

  return (
    <aside className="inspector">
      <div className="inspect-header flex items-center justify-between border-b border-[var(--border)] mb-4">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
            Hồ sơ
          </span>
        </div>
        <button type="button" onClick={onClose} className="icon-button" title="Đóng" aria-label="Đóng">
          <MorphIcon icon={X} size={16} />
        </button>
      </div>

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
      </div>

      <div className="tabs mb-4">
        <button
          type="button"
          onClick={() => setActiveTab('profile')}
          className={`tab ${activeTab === 'profile' ? 'active' : ''}`}
        >
          Hồ sơ
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('work')}
          className={`tab ${activeTab === 'work' ? 'active' : ''}`}
        >
          Công việc ({agentTasks.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('routines')}
          className={`tab ${activeTab === 'routines' ? 'active' : ''}`}
        >
          Routine
        </button>
      </div>

      {activeTab === 'profile' && (
        <div className="space-y-4 text-xs">
          <p className="text-[var(--muted-foreground)] leading-relaxed">{selectedAgent.description}</p>

          <dl className="property-list">
            <dt>Trạng thái</dt>
            <dd>
              <span className={`status ${selectedAgent.status}`}>
                <span className="dot" />
                <span>{AGENT_STATUS_LABEL[selectedAgent.status]}</span>
              </span>
            </dd>

            <dt>Owner</dt>
            <dd className="font-medium text-[var(--foreground)]">{selectedAgent.owner}</dd>

            <dt>Báo cáo cho</dt>
            <dd>
              {reportsToAgent ? (
                <button
                  type="button"
                  onClick={() => onSelectAgent(reportsToAgent.id)}
                  className="text-[var(--muted-foreground)] hover:text-[var(--foreground)] py-0.5"
                >
                  {reportsToAgent.name}
                </button>
              ) : (
                'Workspace team'
              )}
            </dd>

            {selectedAgent.tags.length > 0 && (
              <>
                <dt>Tags</dt>
                <dd className="flex flex-wrap gap-1">
                  {selectedAgent.tags.map((tag) => (
                    <span key={tag} className="badge">
                      {tag}
                    </span>
                  ))}
                </dd>
              </>
            )}

            <dt>Scope</dt>
            <dd>
              <span className="badge">{selectedAgent.scope}</span>
            </dd>

            <dt>Skills</dt>
            <dd className="flex flex-wrap gap-1">
              {selectedAgent.skills.map((skill) => (
                <span key={skill} className="badge" title={getTagDefinition(skill)}>
                  {skill}
                </span>
              ))}
            </dd>
          </dl>

          <div className="border-t border-[var(--border)] pt-4">
            <h3 className="text-xs font-semibold text-[var(--muted-foreground)] mb-2">Việc đang làm</h3>
            {currentTask ? (
              <button
                type="button"
                onClick={() => onSelectTask(currentTask)}
                className="inspect-task text-left"
              >
                <span className="mono">{currentTask.task_id}</span>
                <strong className="text-xs">{currentTask.objective}</strong>
                <span className="text-xs text-[var(--muted-foreground)]">
                  {TASK_STATUS_LABEL[currentTask.status]}
                </span>
              </button>
            ) : (
              <p className="text-xs text-[var(--muted-foreground)]">Sẵn sàng nhận việc mới.</p>
            )}
          </div>

          <div className="border-t border-[var(--border)] pt-4">
            <h3 className="text-xs font-semibold text-[var(--muted-foreground)] mb-2">Tools khả dụng</h3>
            <div className="space-y-2">
              {selectedAgent.tools.map((tool) => (
                <div key={tool} className="flex items-center gap-2 text-xs" title={getTagDefinition(tool)}>
                  <MorphIcon icon={Plug} size={14} className="text-[var(--muted-foreground)]" />
                  <span>{tool}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="grid gap-2 pt-2">
            <button
              type="button"
              onClick={onStartAgentConversation}
              disabled={!onStartAgentConversation}
              className="btn w-full"
            >
              <MorphIcon icon={MessageSquare} size={14} />
              Mở hội thoại
            </button>
            <button
              type="button"
              onClick={onConfigureAgent}
              disabled={!onConfigureAgent}
              className="btn ghost w-full"
            >
              <MorphIcon icon={Settings} size={14} />
              Cấu hình agent
            </button>
          </div>
        </div>
      )}

      {activeTab === 'work' && (
        <div className="space-y-3">
          <h3 className="text-xs font-semibold text-[var(--muted-foreground)] uppercase tracking-wider">
            Task thật có assignee_ref trùng tác tử này
          </h3>
          {agentTasks.length > 0 ? (
            agentTasks.map((task) => (
              <button
                key={task.task_id}
                type="button"
                onClick={() => onSelectTask(task)}
                className="inspect-task text-left"
              >
                <div className="flex items-center justify-between">
                  <span className="mono">{task.task_id}</span>
                  <span className={`status ${TASK_STATUS_TONE[task.status]}`}>
                    <span className="dot" />
                    <span>{TASK_STATUS_LABEL[task.status]}</span>
                  </span>
                </div>
                <strong className="text-xs">{task.objective}</strong>
              </button>
            ))
          ) : (
            <p className="text-xs text-[var(--muted-foreground)]">
              Không có task thật nào gắn với định danh tác tử mô phỏng này.
            </p>
          )}

          {subagents.length > 0 && (
            <div className="pt-3 border-t border-[var(--border)]">
              <h3 className="text-xs font-semibold text-[var(--muted-foreground)] uppercase tracking-wider mb-2">
                Tác tử con ({subagents.length})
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

          <div className="pt-3 border-t border-[var(--border)]">
            <h3 className="text-xs font-semibold text-[var(--muted-foreground)] uppercase tracking-wider mb-2">
              Nguồn đã dùng
            </h3>
            <p className="text-xs text-[var(--muted-foreground)]">
              TaskView chưa có danh sách nguồn theo tác tử; xem bằng chứng nguồn của từng task ở
              phần "Kết quả" khi mở chi tiết task đó.
            </p>
          </div>
        </div>
      )}

      {activeTab === 'routines' && devUser && onOpenConversation && (
        <RoutinePanel devUser={devUser} onOpenConversation={onOpenConversation} />
      )}
    </aside>
  );
};
