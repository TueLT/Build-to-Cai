import React, { useState } from 'react';
import { usePresence } from '../../lib/motion';
import { useTranslation } from 'react-i18next';
import { ApiError } from '../../api/client';
import type { AgentOption } from '../../api/useDirectory';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { Dropdown } from '../common/Dropdown';
import { MorphIcon } from '../common/MorphIcon';
import { X, Send } from 'lucide';

interface NewTaskModalProps {
  isOpen: boolean;
  /** Agent đích từ GET /agents (không hardcode). */
  agents: AgentOption[];
  agentsError?: ApiError | null;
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
  agents,
  agentsError = null,
  onClose,
  targetAgentId,
  onChangeTargetAgent,
  sending,
  error,
  onSubmit,
}) => {
  const { t } = useTranslation();
  const [text, setText] = useState('');

  // Đóng: mờ đi một chút rồi mới gỡ (lib/motion.ts), không nhận tương tác trong lúc đó.
  const presence = usePresence(isOpen);
  if (!presence.mounted) return null;
  const closing = presence.closing;

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!text.trim() || sending) return;
    onSubmit(text.trim());
    setText('');
  };

  return (
    <div className={`fixed inset-0 z-50 flex items-center justify-center bg-[var(--backdrop)] p-4 ${
      closing ? 'animate-overlayOut pointer-events-none' : 'animate-overlayIn'}`} inert={closing || undefined}>
      <div
        role={closing ? undefined : 'dialog'}
        aria-modal={closing ? undefined : 'true'}
        aria-hidden={closing || undefined}
        aria-label={t('newTaskModal.title')}
        className={`bg-[var(--background)] border border-[var(--border)] rounded-2xl w-full max-w-lg shadow-2xl overflow-hidden ${closing ? 'animate-fadeOut' : 'animate-fadeIn'}`}
      >
        <div className="flex items-center justify-between p-4 border-b border-[var(--border)]">
          <h2 className="text-sm font-semibold text-[var(--foreground)]">{t('newTaskModal.title')}</h2>
          <button type="button" onClick={onClose} className="icon-button" aria-label={t('common.close')}>
            <MorphIcon icon={X} size={16} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4 text-xs">
          <div>
            <label className="block font-medium text-[var(--foreground)] mb-1" htmlFor="new-task-agent">
              {t('newTaskModal.targetAgent')}
            </label>
            <Dropdown
              id="new-task-agent"
              aria-label={t('newTaskModal.targetAgent')}
              options={agents.map((agent) => ({ value: agent.agent_id, label: agent.name, sublabel: agent.agent_id }))}
              value={targetAgentId}
              onChange={onChangeTargetAgent}
              width="full"
              showCheckmark
            />
            {agentsError && <div className="mt-2"><ApiErrorBanner error={agentsError} /></div>}
          </div>

          <div>
            <label className="block font-medium text-[var(--foreground)] mb-1" htmlFor="new-task-text">
              {t('newTaskModal.content')}
            </label>
            <textarea
              id="new-task-text"
              rows={4}
              required
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder={t('newTaskModal.placeholder')}
              className="w-full border border-[var(--input)] rounded-lg p-2 bg-[var(--background)] outline-none focus:border-[var(--ring)] resize-none"
            />
          </div>

          {error && <ApiErrorBanner error={error} />}

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-[var(--border)]">
            <button type="button" onClick={onClose} className="btn ghost text-xs">
              {t('newTaskModal.cancel')}
            </button>
            <button
              type="submit"
              disabled={sending || !text.trim() || !targetAgentId}
              className="btn primary text-xs flex items-center gap-1.5"
            >
              <MorphIcon icon={Send} size={14} />
              <span>{sending ? t('newTaskModal.sending') : t('newTaskModal.submit')}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
