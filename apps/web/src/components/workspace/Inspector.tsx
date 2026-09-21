import React, { useEffect, useRef, useState } from 'react';
import { Agent } from '../../types/cai-workspace';
import { ApiError, TaskView } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MockDataBadge } from '../common/MockDataBadge';
import { MorphIcon } from '../common/MorphIcon';
import { X, Clock, HelpCircle } from 'lucide';
import { PixelMascotAvatar } from './PixelMascotSvgNode';
import { TASK_STATUS_LABEL, TASK_STATUS_TONE } from './apiLabels';
import { getRefDisplay, RefAvatar } from './identityDisplay';
import { getTagDefinition } from '../../data/tagGlossary';

interface InspectorProps {
  devUser?: string;
  onOpenConversation?: (id: string) => void;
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
}

export const Inspector: React.FC<InspectorProps> = ({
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

  if (!selectedAgent && !selectedTask) {
    return null;
  }

  if (selectedTask) {
    // Ưu tiên bản chi tiết vừa đọc lại; danh sách có thể đã cũ hơn một version.
    const task = taskDetail && taskDetail.task_id === selectedTask.task_id ? taskDetail : selectedTask;
    return (
      <aside className="inspector">
        <div className="inspect-header flex items-center justify-between pb-3 border-b border-[var(--border)] mb-4">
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
        </div>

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
            <dd className="mono truncate">{task.conversation_id ?? '—'}</dd>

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
                  Task chưa có kết quả — có thể chưa hoàn tất, hoặc route trả nội dung đầy đủ
                  (Spec 004 §3) chưa triển khai.
                </p>
              </div>
            )}
          </div>

          <p className="text-[11px] text-[var(--muted-foreground)] leading-relaxed border-t border-[var(--border)] pt-3">
            Contract TaskView chỉ có các field trên. Tiến độ từng bước, nguồn dẫn chứng và lịch sử
            thao tác cần route khác (Spec 004 §3) nên chưa hiển thị được — không dựng số liệu thay thế.
          </p>
        </div>
      </aside>
    );
  }

  if (!selectedAgent) {
    return null;
  }

  const agentTasks = allTasks.filter((task) => task.assignee_ref === selectedAgent.id);
  const subagents = allAgents.filter((agent) => agent.parent === selectedAgent.id);

  return (
    <aside className="inspector">
      <div className="inspect-header flex items-center justify-between pb-3 border-b border-[var(--border)] mb-4">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
            Hồ sơ tác tử
          </span>
          <MockDataBadge reason="GET /api/v1/agents chưa triển khai (501); hồ sơ tác tử là dữ liệu mô phỏng." />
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
        <span className={`status ${selectedAgent.status} ml-auto flex-none`}>
          <span className="dot" />
          <span className="capitalize">{selectedAgent.status}</span>
        </span>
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

          <div className="relative" ref={conceptGlossaryRef}>
            <button
              type="button"
              onClick={() => setShowConceptGlossary((v) => !v)}
              className="inline-flex items-center gap-1 text-[var(--blue)] font-medium"
              aria-expanded={showConceptGlossary}
            >
              <MorphIcon icon={HelpCircle} size={13} />
              Role, Skill, Tool khác nhau thế nào?
            </button>

            {showConceptGlossary && (
              <div
                role="note"
                className="absolute z-10 mt-2 w-full rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 shadow-lg space-y-1.5"
              >
                <p>
                  <strong className="text-[var(--foreground)]">Role</strong> — vai trò/trách nhiệm
                  chính của agent trong hệ thống (agent này phụ trách việc gì).
                </p>
                <p>
                  <strong className="text-[var(--foreground)]">Skill</strong> — năng lực nghiệp vụ
                  mà agent có thể thực hiện được.
                </p>
                <p>
                  <strong className="text-[var(--foreground)]">Tool</strong> — công cụ/hệ thống cụ
                  thể agent dùng để thực hiện các skill đó.
                </p>
              </div>
            )}
          </div>

          <dl className="property-list">
            <dt>Owner</dt>
            <dd className="font-medium text-[var(--foreground)]">{selectedAgent.owner}</dd>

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

            <dt>Tools</dt>
            <dd className="flex flex-wrap gap-1">
              {selectedAgent.tools.map((tool) => (
                <span key={tool} className="badge blue" title={getTagDefinition(tool)}>
                  {tool}
                </span>
              ))}
            </dd>
          </dl>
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
        </div>
      )}

      {activeTab === 'routines' && (
        <div className="space-y-3 text-xs">
          <MockDataBadge reason="GET /api/v1/routines chưa triển khai (501)." />
          <p className="text-[var(--muted-foreground)]">
            Lịch chạy tự động mô phỏng của {selectedAgent.name}.
          </p>
          {selectedAgent.routines.length > 0 ? (
            selectedAgent.routines.map((routine, index) => (
              <div
                key={index}
                className="flex items-center justify-between p-2.5 rounded-lg border border-[var(--border)] bg-[var(--sidebar)]"
              >
                <div>
                  <strong className="block font-medium">{routine}</strong>
                  <span className="text-[11px] text-[var(--muted-foreground)] flex items-center gap-1 mt-0.5">
                    <MorphIcon icon={Clock} size={12} /> Hằng tuần · Asia/Ho_Chi_Minh
                  </span>
                </div>
                <span className="badge green">Active</span>
              </div>
            ))
          ) : (
            <p className="text-xs text-[var(--muted-foreground)]">Không có routine.</p>
          )}
        </div>
      )}
    </aside>
  );
};
