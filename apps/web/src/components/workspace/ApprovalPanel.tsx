import React, { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  DecisionChoice,
  DecisionReceipt,
  HandoffPayload,
  HandoffView,
  POLL_INTERVAL_MS,
  POLL_MAX_ATTEMPTS,
  getApproval,
  getHandoff,
  postDecision,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { ChevronDown, ChevronRight, X, ShieldCheck } from 'lucide';
import { getRefDisplay, RefAvatar } from './identityDisplay';
import { MessageSources } from './MessageSources';
import {
  HANDOFF_STATUS_LABEL,
  HANDOFF_STATUS_TONE,
  PROPOSAL_STATUS_LABEL,
} from './apiLabels';

/** Toggle gọn cho các khối thông tin phụ (phân tích chi tiết, chi tiết kỹ thuật). */
function Disclosure({ label, children }: { label: string; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
      >
        <MorphIcon icon={open ? ChevronDown : ChevronRight} size={12} />
        {label}
      </button>
      {open && <div className="mt-2">{children}</div>}
    </div>
  );
}

interface ApprovalPanelProps {
  proposalId: string;
  /** Giá trị X-Dev-User đang chọn; đổi persona phải đọc lại phiếu bằng quyền mới. */
  devUser: string;
  onClose: () => void;
  onAccepted?: (runId: string, revision: number) => void;
}

const CHOICES: { value: DecisionChoice; label: string; hint: string }[] = [
  { value: 'approve', label: 'Duyệt', hint: 'Cho phép thực hiện đúng nội dung canonical payload bên trên.' },
  { value: 'reject', label: 'Từ chối', hint: 'Không thực hiện; run sẽ kết thúc theo quyết định này.' },
  { value: 'revise', label: 'Yêu cầu sửa', hint: 'Bắt buộc ghi rõ cần sửa gì (comment).' },
];

function formatDateTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('vi-VN');
}

/**
 * Màn duyệt: hiển thị **canonical payload đầy đủ** (đúng nội dung effect sẽ chạy, không phải tóm tắt)
 * rồi ghi quyết định kèm proposal_revision + expected_version. Sau khi duyệt, theo dõi
 * `GET /approvals/{id}/handoff?revision=` vì "approved" chưa có nghĩa là đã chuyển việc xong.
 */
export const ApprovalPanel: React.FC<ApprovalPanelProps> = ({ proposalId, devUser, onClose, onAccepted }) => {
  const approval = useApiResource(
    (signal) => getApproval(proposalId, { devUser, signal }),
    [proposalId, devUser]
  );

  const [choice, setChoice] = useState<DecisionChoice>('approve');
  const [comment, setComment] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [decisionError, setDecisionError] = useState<ApiError | null>(null);
  const [commentError, setCommentError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<DecisionReceipt | null>(null);

  const [handoff, setHandoff] = useState<HandoffView | null>(null);
  const [handoffError, setHandoffError] = useState<ApiError | null>(null);
  const [handoffPolling, setHandoffPolling] = useState(false);
  const [handoffExhausted, setHandoffExhausted] = useState(false);
  const [handoffAttempt, setHandoffAttempt] = useState(0);

  const view = approval.data;

  const submit = useCallback(async () => {
    if (!view) return;
    if (choice === 'revise' && !comment.trim()) {
      setCommentError('Yêu cầu sửa bắt buộc có nội dung góp ý.');
      return;
    }
    setCommentError(null);
    setDecisionError(null);
    setSubmitting(true);
    try {
      const result = await postDecision(
        proposalId,
        {
          proposal_revision: view.revision,
          expected_version: view.version,
          choice,
          comment: comment.trim() ? comment.trim() : null,
        },
        { devUser }
      );
      setReceipt(result);
      onAccepted?.(view.run_id, view.revision);
      if (choice === 'approve') {
        setHandoffPolling(true);
        setHandoffExhausted(false);
        setHandoffAttempt(0);
      }
    } catch (cause) {
      setDecisionError(
        cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) })
      );
    } finally {
      setSubmitting(false);
    }
  }, [choice, comment, devUser, proposalId, view, onAccepted]);

  // Theo dõi handoff sau khi duyệt: pending/waiting_access chưa phải thành công (Spec 004 §3).
  useEffect(() => {
    if (!handoffPolling || !view) return;
    let active = true;
    const controller = new AbortController();

    const run = async () => {
      try {
        const result = await getHandoff(proposalId, view.revision, {
          devUser,
          signal: controller.signal,
        });
        if (!active) return;
        setHandoff(result);
        setHandoffError(null);
        if (result.status === 'succeeded' || result.status === 'failed') {
          setHandoffPolling(false);
          return;
        }
      } catch (cause) {
        if (!active || controller.signal.aborted) return;
        // 404 nghĩa là effect chưa được worker tạo; vẫn tiếp tục chờ trong hạn mức polling.
        if (cause instanceof ApiError && cause.kind !== 'not_found') {
          setHandoffError(cause);
          setHandoffPolling(false);
          return;
        }
      }
      if (!active) return;
      if (handoffAttempt + 1 >= POLL_MAX_ATTEMPTS) {
        setHandoffPolling(false);
        setHandoffExhausted(true);
        return;
      }
      timer = window.setTimeout(() => {
        if (active) setHandoffAttempt((value) => value + 1);
      }, POLL_INTERVAL_MS);
    };

    let timer = 0;
    void run();
    return () => {
      active = false;
      controller.abort();
      if (timer) window.clearTimeout(timer);
    };
  }, [handoffPolling, handoffAttempt, proposalId, devUser, view]);

  const expired = view ? new Date(view.expires_at).getTime() < Date.now() : false;
  const decided = receipt !== null;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 backdrop-blur-sm p-4 overflow-y-auto">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Phiếu duyệt"
        className="bg-[var(--background)] border border-[var(--border)] rounded-2xl w-full max-w-3xl shadow-2xl overflow-hidden my-6"
      >
        <div className="flex items-center justify-between p-4 border-b border-[var(--border)] bg-[var(--sidebar)]">
          <div className="flex items-center gap-2">
            <MorphIcon icon={ShieldCheck} size={16} className="text-[var(--amber)]" />
            <h2 className="text-sm font-semibold text-[var(--foreground)]">Phiếu duyệt</h2>
          </div>
          <button type="button" onClick={onClose} className="icon-button" aria-label="Đóng">
            <MorphIcon icon={X} size={16} />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs">
          {approval.loading && <ApiLoading label="Đang tải phiếu duyệt…" />}
          {approval.error && <ApiErrorBanner error={approval.error} onRetry={approval.reload} />}

          {view && (() => {
            const payload = view.canonical_payload as unknown as HandoffPayload;
            const observations = payload.observations ?? [];
            const hypotheses = payload.hypotheses ?? [];
            const limitations = payload.limitations ?? [];
            const recipient = getRefDisplay(view.recipient_ref);
            return (
            <>
              <div className="flex items-center justify-between">
                <span className="badge">{PROPOSAL_STATUS_LABEL[view.status]}</span>
                <span className={expired ? 'font-medium text-[var(--red)]' : 'text-[var(--muted-foreground)]'}>
                  Hết hạn: {formatDateTime(view.expires_at)}
                  {expired ? ' · đã quá hạn' : ''}
                </span>
              </div>

              <div aria-label="Nội dung đề xuất">
                <h3 className="text-base font-semibold leading-snug text-[var(--foreground)]">{payload.title}</h3>
                <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[var(--muted-foreground)]">
                  <span>Đề xuất chuyển cho</span>
                  <RefAvatar refId={view.recipient_ref} size="tiny" />
                  <span className="font-medium text-[var(--foreground)]">{recipient.label}</span>
                  <span>xử lý.</span>
                </p>
              </div>

              <p className="leading-6 text-[var(--foreground)] whitespace-pre-wrap break-words">{payload.summary}</p>

              <div className="rounded-lg border border-[var(--amber)]/30 bg-[var(--amber-soft)] p-3">
                <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-[var(--amber)]">
                  Cần làm tiếp
                </p>
                <p className="text-[var(--foreground)] whitespace-pre-wrap break-words">{payload.requested_followup}</p>
              </div>

              {(observations.length > 0 || hypotheses.length > 0 || limitations.length > 0) && (
                <Disclosure label="Xem phân tích chi tiết">
                  <div className="space-y-3">
                    {observations.length > 0 && (
                      <div>
                        <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
                          Quan sát
                        </h4>
                        <ul className="list-disc space-y-1 pl-4">
                          {observations.map((item, index) => <li key={index}>{item.statement}</li>)}
                        </ul>
                      </div>
                    )}
                    {hypotheses.length > 0 && (
                      <div>
                        <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
                          Giả thuyết
                        </h4>
                        <ul className="list-disc space-y-1.5 pl-4">
                          {hypotheses.map((item, index) => (
                            <li key={index}>
                              <p>{item.statement}</p>
                              <p className="text-[var(--muted-foreground)]">Cơ sở: {item.basis}</p>
                              <p className="text-[var(--muted-foreground)]">Cần xác minh: {item.needs_verification}</p>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {limitations.length > 0 && (
                      <div>
                        <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
                          Giới hạn
                        </h4>
                        <ul className="list-disc space-y-1 pl-4">
                          {limitations.map((item, index) => <li key={index}>{item}</li>)}
                        </ul>
                      </div>
                    )}
                  </div>
                </Disclosure>
              )}

              <MessageSources sources={view.source_refs} devUser={devUser} />

              <Disclosure label="Chi tiết kỹ thuật">
                <dl className="grid grid-cols-2 gap-x-4 gap-y-2">
                  <dt className="text-[var(--muted-foreground)]">Proposal</dt>
                  <dd className="mono break-all">{proposalId}</dd>

                  <dt className="text-[var(--muted-foreground)]">Hành động (action)</dt>
                  <dd className="mono">{view.action}</dd>

                  <dt className="text-[var(--muted-foreground)]">Người duyệt (approver_ref)</dt>
                  <dd className="mono">{view.approver_ref}</dd>

                  <dt className="text-[var(--muted-foreground)]">Revision / version</dt>
                  <dd className="mono">
                    r{view.revision} · v{view.version}
                  </dd>

                  <dt className="text-[var(--muted-foreground)]">Run</dt>
                  <dd className="mono break-all">{view.run_id}</dd>

                  <dt className="text-[var(--muted-foreground)]">Digest nội dung</dt>
                  <dd className="mono break-all">{view.content_digest}</dd>

                  {view.effect_ref && (
                    <>
                      <dt className="text-[var(--muted-foreground)]">Effect</dt>
                      <dd className="mono break-all">{view.effect_ref}</dd>
                    </>
                  )}
                </dl>
              </Disclosure>

              {!decided && view.status === 'pending' && !expired && (
                <div className="space-y-3 pt-2 border-t border-[var(--border)]">
                  <div className="flex flex-wrap gap-2">
                    {CHOICES.map((item) => (
                      <label
                        key={item.value}
                        className={`flex-1 min-w-[160px] p-2.5 rounded-lg border cursor-pointer transition-colors ${
                          choice === item.value
                            ? 'border-[var(--blue)] bg-[var(--blue-soft)]/50'
                            : 'border-[var(--border)] hover:bg-[var(--secondary)]'
                        }`}
                      >
                        <span className="flex items-center gap-2 font-medium">
                          <input
                            type="radio"
                            name="decision-choice"
                            value={item.value}
                            checked={choice === item.value}
                            onChange={() => setChoice(item.value)}
                          />
                          {item.label}
                        </span>
                        <span className="block text-[11px] text-[var(--muted-foreground)] mt-1">
                          {item.hint}
                        </span>
                      </label>
                    ))}
                  </div>

                  <div>
                    <label className="block font-medium mb-1" htmlFor="decision-comment">
                      Góp ý {choice === 'revise' ? '(bắt buộc)' : '(tùy chọn)'}
                    </label>
                    <textarea
                      id="decision-comment"
                      rows={3}
                      value={comment}
                      onChange={(event) => setComment(event.target.value)}
                      className="w-full border border-[var(--input)] rounded-lg p-2 bg-[var(--background)] outline-none focus:border-[var(--ring)] resize-none"
                    />
                    {commentError && (
                      <p role="alert" className="text-[11px] text-[var(--red)] mt-1">
                        {commentError}
                      </p>
                    )}
                  </div>

                  {decisionError && (
                    <div role="alert" className="space-y-2">
                      <ApiErrorBanner error={decisionError} />
                      {decisionError.kind === 'conflict' && (
                        <button type="button" className="btn ghost text-xs" onClick={approval.reload}>
                          Tải lại phiếu duyệt bản mới
                        </button>
                      )}
                    </div>
                  )}

                  <div className="flex items-center justify-end gap-2">
                    <button type="button" onClick={onClose} className="btn ghost text-xs">
                      Đóng
                    </button>
                    <button
                      type="button"
                      onClick={() => void submit()}
                      disabled={submitting}
                      className="btn primary text-xs"
                    >
                      {submitting ? 'Đang gửi quyết định…' : 'Gửi quyết định'}
                    </button>
                  </div>
                </div>
              )}

              {receipt && (
                <div className="space-y-2 pt-2 border-t border-[var(--border)]">
                  <p className="font-medium">
                    Đã ghi nhận quyết định <span className="mono">{receipt.choice}</span> cho revision r
                    {receipt.proposal_revision} · trạng thái xử lý:{' '}
                    <span className="mono">{receipt.processing_status}</span>.
                  </p>
                  <p className="text-[11px] text-[var(--muted-foreground)]">
                    Đã nhận quyết định không có nghĩa là effect đã chạy xong; trạng thái chuyển việc đọc
                    riêng bên dưới.
                  </p>

                  {receipt.choice === 'approve' && (
                    <div className="p-3 rounded-lg border border-[var(--border)] bg-[var(--sidebar)] space-y-1.5">
                      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
                        Trạng thái chuyển việc (handoff)
                      </h3>
                      {handoff ? (
                        <>
                          <span className={`status ${HANDOFF_STATUS_TONE[handoff.status]}`}>
                            <span className="dot" />
                            <span>{HANDOFF_STATUS_LABEL[handoff.status]}</span>
                          </span>
                          {handoff.reason && (
                            <p className="text-[11px] text-[var(--muted-foreground)]">
                              Lý do: {handoff.reason}
                            </p>
                          )}
                          {handoff.task_ref && (
                            <p className="text-[11px] text-[var(--muted-foreground)]">
                              Task được tạo: <span className="mono">{handoff.task_ref}</span>
                            </p>
                          )}
                        </>
                      ) : handoffPolling ? (
                        <ApiLoading label="Đang chờ worker thực hiện chuyển việc…" />
                      ) : (
                        <p className="text-[11px] text-[var(--muted-foreground)]">
                          Chưa có bản ghi chuyển việc.
                        </p>
                      )}
                      {handoffError && <ApiErrorBanner error={handoffError} />}
                      {handoffExhausted && (
                        <div className="space-y-1">
                          <p role="alert" className="text-[11px] text-[var(--amber)]">
                            Đã dừng theo dõi sau {POLL_MAX_ATTEMPTS} lần đọc mà chưa có trạng thái cuối.
                            Có thể worker chưa chạy.
                          </p>
                          <button
                            type="button"
                            className="btn ghost text-xs"
                            onClick={() => {
                              setHandoffExhausted(false);
                              setHandoffAttempt(0);
                              setHandoffPolling(true);
                            }}
                          >
                            Tiếp tục theo dõi
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </>
            );
          })()}
        </div>
      </div>
    </div>
  );
};
