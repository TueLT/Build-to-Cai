import React, { useState } from 'react';
import { ApiError } from '../../api/client';
import { TARGET_AGENTS } from '../../api/identities';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { X, Send } from 'lucide';

interface NewTaskModalProps {
  isOpen: boolean;
  onClose: () => void;
  targetAgentId: string;
  onChangeTargetAgent: (agentId: string) => void;
  sending: boolean;
  error: ApiError | null;
  /** Gửi yêu cầu thật: tạo conversation (nếu chưa có) rồi POST message. */
  onSubmit: (text: string) => void;
}

/**
 * Contract chưa có route tạo task trực tiếp (`POST /tasks` không tồn tại): task do backend/runtime
 * sinh ra từ yêu cầu trong hội thoại. Modal này vì vậy gửi yêu cầu vào hội thoại thay vì tạo task.
 */
export const NewTaskModal: React.FC<NewTaskModalProps> = ({
  isOpen,
  onClose,
  targetAgentId,
  onChangeTargetAgent,
  sending,
  error,
  onSubmit,
}) => {
  const [text, setText] = useState('');

  if (!isOpen) return null;

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!text.trim() || sending) return;
    onSubmit(text.trim());
    setText('');
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Giao việc mới"
        className="bg-[var(--background)] border border-[var(--border)] rounded-2xl w-full max-w-lg shadow-2xl overflow-hidden animate-fadeIn"
      >
        <div className="flex items-center justify-between p-4 border-b border-[var(--border)]">
          <h2 className="text-sm font-semibold text-[var(--foreground)]">Giao việc mới</h2>
          <button type="button" onClick={onClose} className="icon-button" aria-label="Đóng">
            <MorphIcon icon={X} size={16} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4 text-xs">
          <p className="text-[11px] text-[var(--muted-foreground)] leading-relaxed">
            Không có route tạo task trực tiếp. Yêu cầu sẽ được gửi vào hội thoại
            (<span className="mono">POST /api/v1/conversations/&#123;id&#125;/messages</span>); backend
            trả 202 và quyết định tạo task hay không.
          </p>

          <div>
            <label className="block font-medium text-[var(--foreground)] mb-1" htmlFor="new-task-agent">
              Agent đích
            </label>
            <select
              id="new-task-agent"
              value={targetAgentId}
              onChange={(event) => onChangeTargetAgent(event.target.value)}
              className="w-full border border-[var(--input)] rounded-lg p-2 bg-[var(--background)] outline-none focus:border-[var(--ring)]"
            >
              {TARGET_AGENTS.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block font-medium text-[var(--foreground)] mb-1" htmlFor="new-task-text">
              Nội dung yêu cầu
            </label>
            <textarea
              id="new-task-text"
              rows={4}
              required
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="Ví dụ: Số tài xế không hoạt động tuần này thế nào?"
              className="w-full border border-[var(--input)] rounded-lg p-2 bg-[var(--background)] outline-none focus:border-[var(--ring)] resize-none"
            />
          </div>

          {error && <ApiErrorBanner error={error} />}

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-[var(--border)]">
            <button type="button" onClick={onClose} className="btn ghost text-xs">
              Hủy
            </button>
            <button
              type="submit"
              disabled={sending || !text.trim()}
              className="btn primary text-xs flex items-center gap-1.5"
            >
              <MorphIcon icon={Send} size={14} />
              <span>{sending ? 'Đang gửi…' : 'Gửi yêu cầu'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
