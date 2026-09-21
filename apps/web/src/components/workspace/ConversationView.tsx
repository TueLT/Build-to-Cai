import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Persona } from '../../types/cai-workspace';
import type {
  ApiError,
  Message,
  ConversationView as ConversationResource,
  RequestView,
  RunView,
} from '../../api/client';
import { MessageSources } from './MessageSources';
import { TARGET_AGENTS } from '../../api/identities';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { Send, Sparkles, ShieldCheck } from 'lucide';
import {
  RUN_STATUS_LABEL,
  RUN_STATUS_TONE,
  WAIT_REASON_LABEL,
  requestStatusLabel,
} from './apiLabels';

/** Tin nhắn người dùng đã gửi trong phiên hiện tại (local echo của POST /messages). */
export interface SentMessage {
  localId: string;
  text: string;
  sentAt: string;
  requestId?: string;
  messageId?: string;
  error?: ApiError | null;
}

interface ConversationViewProps {
  conversation: ConversationResource | null;
  targetAgentId: string;
  onChangeTargetAgent: (agentId: string) => void;
  history: Message[];
  outbox: SentMessage[];
  requests: RequestView[];
  runs: Record<string, RunView>;
  sending: boolean;
  replyPending: boolean;
  error: ApiError | null;
  polling: boolean;
  pollExhausted: boolean;
  onResumePolling: () => void;
  onSendMessage: (text: string) => void;
  onOpenApproval: (proposalId: string) => void;
  onReply: (run: RunView, text: string) => void;
  currentPersona: Persona;
}

export const ConversationView: React.FC<ConversationViewProps> = ({
  conversation,
  targetAgentId,
  onChangeTargetAgent,
  history,
  outbox,
  requests,
  runs,
  sending,
  replyPending,
  error,
  polling,
  pollExhausted,
  onResumePolling,
  onSendMessage,
  onOpenApproval,
  onReply,
  currentPersona,
}) => {
  const { t } = useTranslation();
  const [inputValue, setInputValue] = useState('');
  const feedEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [history, outbox, requests, runs]);

  const inputWait = Object.values(runs).find(run => run.status === "waiting_human" && ["input", "access"].includes(run.wait_reason ?? ""));

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!inputValue.trim() || sending || replyPending) return;
    if (inputWait) onReply(inputWait, inputValue.trim());
    else onSendMessage(inputValue.trim());
    setInputValue('');
  };

  return (
    <div className="flex flex-col h-[calc(100vh-var(--topbar-height)-2rem)] max-w-5xl mx-auto rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-xs overflow-hidden">
      <div className="px-5 py-3.5 border-b border-[var(--border)] bg-[var(--sidebar)] flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-9 h-9 rounded-lg bg-[var(--blue-soft)] text-[var(--blue)] flex items-center justify-center font-bold text-sm flex-none">
            <MorphIcon icon={Sparkles} size={18} />
          </div>
          <div className="min-w-0">
            <h2 className="text-sm font-semibold text-[var(--foreground)] tracking-tight truncate">
              {conversation ? 'Hội thoại thật với đội tác tử' : 'Chưa có hội thoại'}
            </h2>
            <p className="text-[11px] text-[var(--muted-foreground)] truncate mono">
              {conversation
                ? `${conversation.conversation_id} · v${conversation.version}`
                : 'Gửi tin nhắn đầu tiên sẽ tạo hội thoại bằng POST /api/v1/conversations'}
            </p>
          </div>
        </div>

        <label className="flex items-center gap-2 text-[11px] text-[var(--muted-foreground)] flex-none">
          <span>Agent đích</span>
          <select
            className="control"
            aria-label="Chọn agent đích"
            disabled={Boolean(conversation) || sending}
            value={targetAgentId}
            onChange={(event) => onChangeTargetAgent(event.target.value)}
          >
            {TARGET_AGENTS.map((agent) => (
              <option key={agent.id} value={agent.id}>
                {agent.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="flex-1 p-4 md:p-6 overflow-y-auto space-y-4 bg-[var(--background)]">
        {history.length === 0 && outbox.length === 0 && !polling && !error &&
          <p className="text-sm text-[var(--muted-foreground)]">Gửi tin nhắn để bắt đầu hội thoại.</p>}
        {history.map(message => (
          <article key={message.message_id} className="space-y-1" aria-label={`Tin nhắn từ ${message.author_ref}`}>
            <div className="text-xs text-[var(--muted-foreground)]">
              {message.author_ref === currentPersona.id ? currentPersona.full : message.author_ref}
              {' · '}{new Date(message.created_at).toLocaleString('vi-VN')}
            </div>
            <p className="p-3 rounded-lg bg-[var(--card)] text-sm whitespace-pre-wrap break-words">{message.text ?? 'Nội dung đính kèm'}</p>
            <MessageSources sources={message.source_refs} devUser={currentPersona.id} />
          </article>
        ))}

        {error && <ApiErrorBanner error={error} onRetry={onResumePolling} />}

        {outbox.map((message) => (
          <div key={message.localId} className="flex items-start gap-3 flex-row-reverse">
            <div className="w-8 h-8 rounded-full flex items-center justify-center flex-none text-xs font-semibold bg-[var(--blue)] text-white">
              {currentPersona.initials}
            </div>
            <div className="max-w-[85%]">
              <div className="flex items-center gap-2 mb-1 justify-end">
                <span className="text-xs font-medium text-[var(--foreground)]">
                  {currentPersona.full}
                </span>
                <span className="text-[10px] text-[var(--muted-foreground)]">{message.sentAt}</span>
              </div>
              <div className="p-3.5 rounded-2xl text-xs sm:text-sm leading-relaxed bg-[var(--blue)] text-white rounded-tr-xs shadow-xs">
                <p className="whitespace-pre-line">{message.text}</p>
              </div>
              {message.requestId && (
                <p className="text-[10px] text-[var(--muted-foreground)] mt-1 text-right mono">
                  request {message.requestId}
                </p>
              )}
              {message.error && (
                <div className="mt-1">
                  <ApiErrorBanner error={message.error} />
                </div>
              )}
            </div>
          </div>
        ))}

        {requests.length > 0 && (
          <div className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
              Hàng đợi request và run (dữ liệu thật)
            </h3>
            {requests.map((request) => {
              const run = request.run_id ? runs[request.run_id] : undefined;
              return (
                <div
                  key={request.request_id}
                  className="p-3 rounded-lg border border-[var(--border)] bg-[var(--card)] text-xs space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="mono text-[11px] text-[var(--muted-foreground)]">
                      {request.request_id} · #{request.enqueue_sequence}
                    </span>
                    <span className="badge">{requestStatusLabel(request.status)}</span>
                  </div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-[var(--muted-foreground)]">Agent đích:</span>
                    <span className="mono">{request.target_agent_id}</span>
                  </div>
                  {run ? (
                    <RunTree run={run} runs={runs} onOpenApproval={onOpenApproval} />
                  ) : (
                    <p className="text-[var(--muted-foreground)]">
                      Chưa có run: request mới chỉ nằm trong hàng đợi.
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {polling && <ApiLoading label="Đang đọc lại trạng thái request/run…" />}
        {pollExhausted && (
          <div role="alert" className="text-[11px] text-[var(--amber)] flex items-center gap-2">
            <span>
              Đã dừng theo dõi vì chưa có trạng thái cuối sau nhiều lần đọc. Có thể worker chưa chạy.
            </span>
            <button type="button" className="btn ghost text-xs" onClick={onResumePolling}>
              Tiếp tục theo dõi
            </button>
          </div>
        )}

        <div ref={feedEndRef} />
      </div>

      {inputWait && <p role="status" className="px-4 py-2 text-sm bg-[var(--amber-soft)] text-[var(--foreground)]">
        {replyPending ? "Đã nhận câu trả lời. Đang chờ agent tiếp tục…" : inputWait.wait_reason === "access" ? "Agent đang thiếu quyền. Sau khi quyền được xử lý, trả lời để kiểm tra lại; câu trả lời không tự cấp quyền." : "Agent đang cần thêm thông tin. Câu trả lời bên dưới sẽ tiếp tục công việc đang chờ."}
      </p>}
      <form
        onSubmit={handleSubmit}
        className="p-3 bg-[var(--sidebar)] border-t border-[var(--border)] flex items-center gap-2"
      >
        <div className="flex-1 relative flex items-center">
          <input
            type="text"
            value={inputValue}
            onChange={(event) => setInputValue(event.target.value)}
            aria-label={t('conversation.placeholder', 'Nhập yêu cầu gửi cho đội tác tử…')}
            placeholder={t('conversation.placeholder', 'Nhập yêu cầu gửi cho đội tác tử…')}
            className="w-full pl-3.5 pr-10 py-2.5 text-xs sm:text-sm bg-[var(--background)] border border-[var(--border)] rounded-lg text-[var(--foreground)] placeholder-[var(--muted-foreground)] focus:outline-none focus:ring-1 focus:ring-[var(--blue)] focus:border-[var(--blue)] transition-colors"
          />
        </div>
        <button
          type="submit"
          disabled={!inputValue.trim() || sending || replyPending}
          className="px-4 py-2.5 bg-[var(--blue)] text-white text-xs font-semibold rounded-lg hover:opacity-90 disabled:opacity-40 disabled:cursor-not-allowed transition-all flex items-center gap-1.5 flex-none shadow-xs"
        >
          <span>{sending ? 'Đang gửi…' : inputWait ? 'Trả lời agent' : t('conversation.send', 'Gửi')}</span>
          <MorphIcon icon={Send} size={14} />
        </button>
      </form>
    </div>
  );
};

function RunTree({ run, runs, onOpenApproval, ancestors = [] }: {
  run: RunView; runs: Record<string, RunView>; onOpenApproval: (id: string) => void; ancestors?: string[];
}) {
  if (ancestors.includes(run.run_id)) return null;
  return <div className="space-y-2" aria-label={`Tiến độ ${run.agent_ref}`}>
    <div className="flex items-center gap-2 flex-wrap">
      <span className="font-medium break-all">{run.agent_ref}</span>
      <span className={`status ${RUN_STATUS_TONE[run.status]}`}><span className="dot" />{RUN_STATUS_LABEL[run.status]}</span>
      {run.config_version && <span className="text-xs break-all" title={run.config_version}>Config {run.agent_config_revision != null ? `v${run.agent_config_revision} · ` : ''}{run.config_version.slice(0, 12)}</span>}
      {run.wait_reason && <span>({WAIT_REASON_LABEL[run.wait_reason]})</span>}
      {run.status === 'waiting_human' && run.wait_reason === 'approval' && run.proposal_id &&
        <button type="button" onClick={() => onOpenApproval(run.proposal_id!)} className="btn primary !h-7 !px-3 text-xs inline-flex items-center gap-1.5">
          <MorphIcon icon={ShieldCheck} size={13} /> Mở phiếu duyệt
        </button>}
    </div>
    {run.child_refs.map(id => runs[id] && <div key={id} className="pl-3 border-l border-[var(--border)]">
      <RunTree run={runs[id]} runs={runs} onOpenApproval={onOpenApproval} ancestors={[...ancestors, run.run_id]} />
    </div>)}
  </div>;
}
