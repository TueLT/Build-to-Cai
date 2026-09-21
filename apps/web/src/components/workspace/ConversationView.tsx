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
import { RUN_STATUS_LABEL, RUN_STATUS_TONE, WAIT_REASON_LABEL } from './apiLabels';
import { ShieldCheck } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import {
  BarChart3,
  FileText,
  Grid2X2,
  ListTodo,
  MessageSquare,
  Paperclip,
  Send,
  Users,
  Zap,
} from 'lucide';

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

const starterCards = [
  {
    title: 'Đặt câu hỏi',
    description: 'Nhận thông tin, giải thích và phân tích chuyên sâu',
    icon: FileText,
    prompt: 'Giải thích tình hình hiện tại và đề xuất các bước tiếp theo.',
  },
  {
    title: 'Lập kế hoạch',
    description: 'Phân rã nhiệm vụ và tạo kế hoạch hành động',
    icon: ListTodo,
    prompt: 'Lập kế hoạch hành động cho nhiệm vụ này với các bước rõ ràng.',
  },
  {
    title: 'Phân tích dữ liệu',
    description: 'Yêu cầu phân tích, tạo báo cáo và trực quan hóa',
    icon: BarChart3,
    prompt: 'Phân tích dữ liệu gần đây và tạo báo cáo tóm tắt các điểm quan trọng.',
  },
  {
    title: 'Sử dụng công cụ',
    description: 'Kết nối các công cụ để thực hiện tác vụ phức tạp',
    icon: Zap,
    prompt: 'Sử dụng các công cụ phù hợp để xử lý yêu cầu này.',
  },
] as const;

export const ConversationView: React.FC<ConversationViewProps> = ({
  conversation,
  targetAgentId,
  onChangeTargetAgent,
  history,
  outbox,
  requests,
  onOpenApproval,
  runs,
  sending,
  replyPending,
  error,
  polling,
  pollExhausted,
  onResumePolling,
  onSendMessage,
  onReply,
  currentPersona,
}) => {
  const { t } = useTranslation();
  const [inputValue, setInputValue] = useState('');
  const feedEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [history, outbox, runs]);

  const inputWait = Object.values(runs).find(
    run => run.status === 'waiting_human' && ['input', 'access'].includes(run.wait_reason ?? '')
  );

  const sendText = (text: string) => {
    const value = text.trim();
    if (!value || sending || replyPending) return;
    if (inputWait) onReply(inputWait, value);
    else onSendMessage(value);
    setInputValue('');
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    sendText(inputValue);
  };

  const isEmpty = history.length === 0 && outbox.length === 0 && !polling && !error;

  return (
    <div className="flex h-[calc(100vh-var(--topbar-height)-4rem)] max-w-6xl mx-auto flex-col overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-xs">
      <div className="flex items-center justify-between gap-4 border-b border-[var(--border)] bg-[var(--card)] px-6 py-4">
        <div className="min-w-0">
          <h2 className="text-base font-bold leading-tight tracking-tight text-[var(--foreground)]">
            Agent Conversation &amp; Live Workspace
          </h2>
        </div>

        <label className="flex min-w-[250px] items-center gap-3 rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2 shadow-xs">
          <span className="flex h-9 w-9 flex-none items-center justify-center rounded-lg bg-[var(--blue-soft)] text-[var(--blue)]">
            <MorphIcon icon={Users} size={18} />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-[10px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              Agent đích
            </span>
            <select
              className="mt-0.5 w-full truncate border-0 bg-transparent p-0 text-xs font-semibold text-[var(--foreground)] outline-none"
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
          </span>
        </label>
      </div>

      <div className={`flex-1 bg-[var(--background)] px-5 py-6 md:px-8 ${isEmpty ? 'overflow-hidden' : 'overflow-y-auto'}`}>
        {isEmpty && (
          <div className="flex min-h-full flex-col items-center justify-center pt-2 text-center">
            <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-full bg-[var(--secondary)] text-[var(--muted-foreground)] shadow-inner">
              <MorphIcon icon={MessageSquare} size={28} />
            </div>
            <h3 className="text-lg font-bold tracking-tight text-[var(--foreground)]">Chưa có hội thoại</h3>

            <div className="mt-6 grid w-full max-w-4xl grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {starterCards.map((card) => (
                <button
                  key={card.title}
                  type="button"
                  disabled={sending || replyPending}
                  onClick={() => sendText(card.prompt)}
                  className="group min-h-[124px] rounded-lg border border-[var(--border)] bg-[var(--card)] p-4 text-left shadow-xs transition hover:-translate-y-0.5 hover:border-[var(--blue)] hover:shadow-md disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <span className="mb-3 flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--blue-soft)] text-[var(--blue)]">
                    <MorphIcon icon={card.icon} size={18} />
                  </span>
                  <strong className="block text-sm font-bold leading-snug text-[var(--foreground)]">
                    {card.title}
                  </strong>
                  <span className="mt-2 block text-xs leading-5 text-[var(--muted-foreground)]">
                    {card.description}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}

        {!isEmpty && (
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-7">
            {history.map(message => {
              const isOwnMessage = message.author_ref === currentPersona.id;
              return (
                <article
                  key={message.message_id}
                  className={isOwnMessage ? 'flex justify-end' : 'flex items-start gap-3'}
                  aria-label={`Tin nhắn từ ${message.author_ref}`}
                >
                  {isOwnMessage ? (
                    <div className="max-w-[76%] rounded-[1.35rem] bg-[var(--secondary)] px-4 py-2.5 text-left text-sm leading-6 text-[var(--foreground)] shadow-xs whitespace-pre-wrap break-words">
                      {message.text ?? 'Nội dung đính kèm'}
                    </div>
                  ) : (
                    <>
                      <div className="mt-1 flex h-8 w-8 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] text-[11px] font-bold">
                        AI
                      </div>
                      <div className="min-w-0 flex-1 pt-1">
                        <div className="mb-1 text-xs font-semibold text-[var(--foreground)]">
                          {message.author_ref}
                        </div>
                        <div className="whitespace-pre-wrap break-words text-sm leading-7 text-[var(--foreground)]">
                          {message.text ?? 'Nội dung đính kèm'}
                        </div>
                        <MessageSources sources={message.source_refs} devUser={currentPersona.id} />
                      </div>
                    </>
                  )}
                </article>
              );
            })}

            {outbox.map((message) => (
              <article key={message.localId} className="flex justify-end" aria-label="Tin nhắn đang gửi">
                <div className="flex max-w-[76%] flex-col items-end gap-1">
                  <div className="rounded-[1.35rem] bg-[var(--secondary)] px-4 py-2.5 text-left text-sm leading-6 text-[var(--foreground)] shadow-xs whitespace-pre-wrap break-words">
                    {message.text}
                  </div>
                  <span className="px-2 text-[10px] text-[var(--muted-foreground)]">Đang gửi…</span>
                  {message.error && (
                    <div className="mt-1 w-full text-left">
                      <ApiErrorBanner error={message.error} />
                    </div>
                  )}
                </div>
              </article>
            ))}

            {error && <ApiErrorBanner error={error} onRetry={onResumePolling} />}
            {polling && (
              <div className="flex items-start gap-3">
                <div className="mt-1 flex h-8 w-8 flex-none items-center justify-center rounded-full bg-[var(--foreground)] text-[var(--background)] text-[11px] font-bold">
                  AI
                </div>
                <div className="pt-2 text-sm text-[var(--muted-foreground)]">
                  Agent đang suy nghĩ…
                </div>
              </div>
            )}
            {pollExhausted && (
              <div role="alert" className="flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 text-[11px] text-[var(--amber)]">
                <span>Đã dừng theo dõi vì chưa có trạng thái cuối sau nhiều lần đọc. Có thể worker chưa chạy.</span>
                <button type="button" className="btn ghost text-xs" onClick={onResumePolling}>Tiếp tục theo dõi</button>
              </div>
            )}
          </div>
        )}

        {requests.length > 0 && <section className="mx-auto mt-5 w-full max-w-3xl space-y-3" aria-label="Tiến độ công việc">
          {requests.map(request => request.run_id && runs[request.run_id]
            ? <RunTree key={request.request_id} run={runs[request.run_id]} runs={runs} onOpenApproval={onOpenApproval} />
            : <p key={request.request_id} className="text-sm text-[var(--muted-foreground)]">Yêu cầu: {request.status}</p>)}
        </section>}
        <div ref={feedEndRef} />
      </div>

      {inputWait && (
        <p role="status" className="border-t border-[var(--border)] bg-[var(--amber-soft)] px-5 py-2 text-sm text-[var(--foreground)]">
          {replyPending
            ? 'Đã nhận câu trả lời. Đang chờ agent tiếp tục…'
            : inputWait.wait_reason === 'access'
              ? 'Agent đang thiếu quyền. Sau khi quyền được xử lý, trả lời để kiểm tra lại; câu trả lời không tự cấp quyền.'
              : 'Agent đang cần thêm thông tin. Câu trả lời bên dưới sẽ tiếp tục công việc đang chờ.'}
        </p>
      )}

      <form onSubmit={handleSubmit} className="border-t border-[var(--border)] bg-[var(--card)] p-5">
        <div className="rounded-lg border border-[var(--border)] bg-[var(--background)] p-3 shadow-xs focus-within:border-[var(--blue)] focus-within:ring-2 focus-within:ring-blue-500/15">
          <input
            type="text"
            value={inputValue}
            onChange={(event) => setInputValue(event.target.value)}
            aria-label={t('conversation.placeholder', 'Nhập yêu cầu gửi cho đội tác tử…')}
            placeholder='Nhập tin nhắn của bạn... (ví dụ: "Phân tích hiệu suất bán hàng tháng này")'
            className="w-full border-0 bg-transparent px-1 py-1.5 text-sm text-[var(--foreground)] outline-none placeholder:text-[var(--muted-foreground)]"
          />

          <div className="mt-3 flex items-center gap-2">
            <button type="button" className="btn ghost !h-8 !px-3 text-xs">
              <MorphIcon icon={Paperclip} size={15} />
              <span>Đính kèm</span>
            </button>
            <button type="button" className="btn ghost !h-8 !px-3 text-xs">
              <MorphIcon icon={Grid2X2} size={15} />
              <span>Công cụ</span>
            </button>
            <span className="flex-1" />
            <button
              type="submit"
              disabled={!inputValue.trim() || sending || replyPending}
              className="inline-flex h-9 items-center justify-center gap-2 rounded-lg bg-[var(--blue)] px-5 text-xs font-semibold text-white shadow-xs transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <MorphIcon icon={Send} size={15} />
              <span>{sending ? 'Đang gửi…' : inputWait ? 'Trả lời agent' : t('conversation.send', 'Gửi')}</span>
            </button>
          </div>
        </div>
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
