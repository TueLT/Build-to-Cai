import React, { useState } from 'react';
import { Agent } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { X, Send } from 'lucide';

interface NewTaskModalProps {
  isOpen: boolean;
  onClose: () => void;
  agents: Agent[];
  onCreateTask: (title: string, agentId: string, summary: string) => void;
}

export const NewTaskModal: React.FC<NewTaskModalProps> = ({
  isOpen,
  onClose,
  agents,
  onCreateTask,
}) => {
  const [title, setTitle] = useState('');
  const [agentId, setAgentId] = useState('nova');
  const [summary, setSummary] = useState('');

  if (!isOpen) return null;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    onCreateTask(title, agentId, summary);
    setTitle('');
    setSummary('');
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
      <div className="bg-[var(--background)] border border-[var(--border)] rounded-2xl w-full max-w-lg shadow-2xl overflow-hidden animate-fadeIn">
        <div className="flex items-center justify-between p-4 border-b border-[var(--border)]">
          <h2 className="text-sm font-semibold text-[var(--foreground)]">Create Executive Task</h2>
          <button type="button" onClick={onClose} className="icon-button" aria-label="Close">
            <MorphIcon icon={X} size={16} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4 text-xs">
          <div>
            <label className="block font-medium text-[var(--foreground)] mb-1">Task Title</label>
            <input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Audit vendor contract terms & service SLAs"
              className="w-full border border-[var(--input)] rounded-lg p-2 bg-[var(--background)] outline-none focus:border-[var(--ring)]"
            />
          </div>

          <div>
            <label className="block font-medium text-[var(--foreground)] mb-1">Target Agent</label>
            <select
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              className="w-full border border-[var(--input)] rounded-lg p-2 bg-[var(--background)] outline-none focus:border-[var(--ring)]"
            >
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} — {a.role}
                </option>
              ))}
            </select>
            <p className="text-[11px] text-[var(--muted-foreground)] mt-1">
              Recommended: Assign to <strong>Nova</strong> for multi-agent coordination.
            </p>
          </div>

          <div>
            <label className="block font-medium text-[var(--foreground)] mb-1">Objective / Context</label>
            <textarea
              rows={3}
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              placeholder="Provide context, constraints, and required deliverables..."
              className="w-full border border-[var(--input)] rounded-lg p-2 bg-[var(--background)] outline-none focus:border-[var(--ring)] resize-none"
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-[var(--border)]">
            <button type="button" onClick={onClose} className="btn ghost text-xs">
              Cancel
            </button>
            <button type="submit" className="btn primary text-xs flex items-center gap-1.5">
              <MorphIcon icon={Send} size={14} />
              <span>Dispatch Task</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
