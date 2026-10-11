/**
 * Phiếu duyệt tối giản trong hội thoại: pop-up nhỏ chỉ giữ những gì cần để quyết định — ai xin, việc gì, **đúng nội dung
 * sẽ chạy khi bấm Duyệt** (Spec 054 §5: bản xem trước ô sẽ ghi, đối số tool, việc tạo ra + người/role nhận theo catalog
 * effect, hành động của bước) và ba nút Từ chối / Yêu cầu sửa / Duyệt. Phân tích của agent là câu trả lời trong chat (không
 * lặp ở phiếu); chi tiết đầy đủ (nguồn, kỹ thuật) vẫn ở `ApprovalPanel`, mở qua "Xem chi tiết đầy đủ".
 *
 * Quyết định gửi kèm `proposal_revision` + `expected_version` như ApprovalPanel; chỉ người duyệt (`approver_ref`) thấy
 * nút. Sau khi gửi thì đóng pop-up; trạng thái thực hiện hiện ngay trong luồng chat.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError,
  getApproval,
  postDecision,
  type ApprovalView,
  type DecisionChoice,
  type EffectPayload,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { ArrowRight, X } from 'lucide';
import { useRefDisplay } from './identityDisplay';
import { AgentRefAvatar } from './AgentAvatar';
import { CalendarErrorNotice, MeetingEffectCard, calendarAction, calendarErrorCode } from './MeetingEffectCard';
import { TemplateUpdateCard } from './TemplateUpdateCard';

/** Số thay đổi hiện sẵn trước khi bấm "Xem cả N thay đổi". */
const PREVIEW_ROWS = 3;

type ToolEffect = NonNullable<ApprovalView['tool_effect']>;

/** "Sẽ thực hiện": đúng nội dung sẽ chạy nếu duyệt, rút gọn theo loại phiếu. */
function WhatWillRun({ view }: { view: ApprovalView }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [showAll, setShowAll] = React.useState(false);
  const payload = view.canonical_payload as unknown as EffectPayload;
  const box = 'rounded-xl bg-[var(--secondary)] px-3.5 py-2';
  const head = 'flex items-center justify-between gap-2 py-1.5 text-xs text-[var(--muted-foreground)]';
  const row = 'flex items-baseline gap-2.5 border-t border-[var(--border)] py-2 text-[13px]';

  if (view.kind === 'step' && view.step) {
    const action = view.step.action ?? null;
    const assignments = action?.outcome_kind === 'delegate' && Array.isArray(action.assignments)
      ? action.assignments as Record<string, unknown>[] : [];
    return (
      <div className={box} data-testid="approval-runs">
        <div className={head}><span>{t('approvalDialog.step')}</span></div>
        {assignments.map((item, index) => (
          <div key={index} className={row}>
            <span className="flex-none font-medium">{refDisplay(String(item.target_agent_id ?? '')).label}</span>
            <span className="min-w-0 text-[var(--muted-foreground)]">{String(item.objective ?? '')}</span>
          </div>
        ))}
        {!assignments.length && <p className={row}>{view.step.description}</p>}
        {/* Hành động khác giao việc (gọi tool…): từng trường một dòng như đối số tool, không đổ cả khối JSON. */}
        {action && !assignments.length && Object.entries(action)
          .filter(([name, value]) => name !== 'outcome_kind' && value !== null && value !== undefined && value !== '')
          .map(([name, value]) => (
            <div key={name} className={row}>
              <span className="mono flex-none text-xs text-[var(--muted-foreground)]">{name}</span>
              <span className="min-w-0 break-words text-xs">{typeof value === 'string' ? value : JSON.stringify(value)}</span>
            </div>
          ))}
      </div>
    );
  }

  // Spec 065 §7: trợ lý quản trị đề xuất sửa Template — diff trước → sau theo mục (luôn người duyệt).
  if (view.template_update) return <TemplateUpdateCard update={view.template_update} />;

  // Spec 063 §3 (C4): routine của chính requester do agent đề xuất (effect của platform, đích `tool:routine_*`) — tiêu đề,
  // mô tả và các trường của lịch, không phải "chuyển cho" một người.
  if (view.recipient_ref?.startsWith('tool:routine_')) {
    const fields = Object.entries((payload.fields ?? {}) as Record<string, unknown>);
    return (
      <div className={box} data-testid="approval-runs">
        <div className={head}><span>{t('approvalDialog.routine')}</span></div>
        {payload.title && <div className="py-1.5 text-[13px] font-medium" data-testid="approval-routine-title">{payload.title}</div>}
        {payload.summary && <p className={row}>{payload.summary}</p>}
        {fields.map(([name, value]) => (
          <div key={name} className={row}>
            <span className="mono flex-none text-xs text-[var(--muted-foreground)]">{name}</span>
            <span className="min-w-0 break-words text-xs">{typeof value === 'string' ? value : JSON.stringify(value)}</span>
          </div>
        ))}
      </div>
    );
  }
  const tool: ToolEffect | null = view.tool_effect ?? null;
  // Spec 057 §5: effect tạo/dời/hủy sự kiện Calendar cá nhân → thẻ cuộc họp thay cho bảng đối số.
  const meeting = calendarAction(tool);
  if (meeting) return <MeetingEffectCard action={meeting} args={(payload.fields ?? {}) as Record<string, unknown>} />;
  const preview = tool?.preview ?? null;
  if (tool && preview?.status === 'ok') {
    const changes = preview.changes ?? [];
    const total = preview.changes_total || changes.length;
    const shown = showAll ? changes : changes.slice(0, PREVIEW_ROWS);
    return (
      <div className={box} data-testid="approval-runs">
        <div className={head}>
          <span>{t('approvalDialog.writesTo', { target: preview.name ?? preview.target ?? tool.tool_id })}</span>
          <span className="flex-none">{t('approvalDialog.changes', { count: total })}</span>
        </div>
        {preview.blocked && (
          <p role="alert" className="border-t border-[var(--border)] py-2 text-[13px] text-[var(--red)]">
            {t('approval.toolEffect.preview.blocked', { code: preview.blocked.code, message: preview.blocked.message })}
          </p>
        )}
        {shown.map((change) => (
          <div key={`${change.cell}-${change.kind ?? 'value'}`} className={row}>
            <span className="mono min-w-0 flex-1 truncate text-xs text-[var(--muted-foreground)]">{change.cell}</span>
            <span className="min-w-0 truncate text-[var(--muted-foreground)] line-through">{change.before}</span>
            <MorphIcon icon={ArrowRight} size={12} className="flex-none self-center text-[var(--muted-foreground)]" />
            <span className="min-w-0 truncate font-semibold">{change.after}</span>
          </div>
        ))}
        {changes.length > PREVIEW_ROWS && (
          <div className="border-t border-[var(--border)] py-2">
            <button type="button" onClick={() => setShowAll((value) => !value)}
              className="text-xs text-[var(--muted-foreground)] underline decoration-[var(--border)] underline-offset-[3px] hover:text-[var(--foreground)]">
              {showAll ? t('approvalDialog.showLess') : t('approvalDialog.showAll', { count: total })}
            </button>
          </div>
        )}
      </div>
    );
  }
  if (tool) {
    const args = Object.entries((payload.fields ?? {}) as Record<string, unknown>);
    return (
      <div className={box} data-testid="approval-runs">
        <div className={head}><span>{t('approvalDialog.callsTool')}</span><span className="mono">{tool.tool_id}</span></div>
        {args.map(([name, value]) => (
          <div key={name} className={row}>
            <span className="mono flex-none text-xs text-[var(--muted-foreground)]">{name}</span>
            <span className="mono min-w-0 break-all text-xs">{JSON.stringify(value)}</span>
          </div>
        ))}
      </div>
    );
  }
  // Spec 054 §5: effect task/giao việc cho người — việc gì (tiêu đề, việc cần làm, field), giao cho ai (tên + role theo
  // catalog effect của Template đã pin). Phân tích nằm ở câu trả lời trong chat, không ở phiếu.
  const task = view.task_effect ?? null;
  const fields = Object.entries((payload.fields ?? {}) as Record<string, unknown>);
  return (
    <div className={box} data-testid="approval-runs">
      {payload.title && (
        <div className="py-1.5 text-[13px] font-medium" data-testid="approval-task-title">
          {t('approvalDialog.createTask', { title: payload.title })}
        </div>
      )}
      <div className={`${row} flex-wrap`}>
        <span className="text-[var(--muted-foreground)]">
          {t(view.kind === 'assignment' ? 'approvalDialog.assignTo' : task ? 'approvalDialog.taskFor' : 'approvalDialog.handTo')}
        </span>
        <AgentRefAvatar agentRef={view.recipient_ref} size={16} className="self-center" />
        <span className="font-medium" title={view.recipient_ref} data-testid="approval-recipient">{refDisplay(view.recipient_ref).label}</span>
        {task?.recipient_role_title && (
          <span className="text-xs text-[var(--muted-foreground)]">· {t('approvalDialog.roleOf', { role: task.recipient_role_title })}</span>
        )}
      </div>
      {payload.requested_followup && (
        <div className={row}>
          <span className="flex-none text-[var(--muted-foreground)]">{t('approvalDialog.followup')}</span>
          <span className="min-w-0">{payload.requested_followup}</span>
        </div>
      )}
      {fields.map(([name, value]) => (
        <div key={name} className={row}>
          <span className="mono flex-none text-xs text-[var(--muted-foreground)]">{name}</span>
          <span className="min-w-0 break-words text-xs">{typeof value === 'string' ? value : JSON.stringify(value)}</span>
        </div>
      ))}
      {task?.description && (
        <p className="border-t border-[var(--border)] py-2 text-xs text-[var(--muted-foreground)]">
          {t('approvalDialog.effectKind')}: {task.description}
        </p>
      )}
    </div>
  );
}

export function ApprovalDialog({ proposalId, devUser, proposerRef, onClose, onDecided, onOpenFull }: {
  proposalId: string;
  devUser: string;
  /** Agent xin duyệt (agent của run chờ duyệt). */
  proposerRef?: string;
  onClose: () => void;
  /** Đã gửi quyết định: theo dõi run sau quyết định. */
  onDecided?: (view: ApprovalView, choice: DecisionChoice) => void;
  /** Mở màn duyệt đầy đủ (phân tích, nguồn, chi tiết kỹ thuật). */
  onOpenFull?: () => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const approval = useApiResource((signal) => getApproval(proposalId, { devUser, signal }), [proposalId, devUser]);
  const view = approval.data;
  const [revising, setRevising] = React.useState(false);
  const [comment, setComment] = React.useState('');
  const [commentError, setCommentError] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);
  const [error, setError] = React.useState<ApiError | null>(null);
  const dialogRef = React.useRef<HTMLDivElement>(null);
  const returnFocus = React.useRef<Element | null>(typeof document !== 'undefined' ? document.activeElement : null);

  // Esc đóng; Tab vòng trong pop-up; đóng thì trả focus về nút đã mở.
  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); onClose(); return; }
      if (event.key !== 'Tab' || !dialogRef.current) return;
      const focusable = [...dialogRef.current.querySelectorAll<HTMLElement>('button:not([disabled]), textarea, a[href]')];
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKeyDown);
    const previous = returnFocus.current;
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      if (previous instanceof HTMLElement) previous.focus();
    };
  }, [onClose]);

  const payload = (view?.canonical_payload ?? {}) as unknown as EffectPayload;
  const expired = view ? new Date(view.expires_at).getTime() < Date.now() : false;
  const isApprover = view?.approver_ref === devUser;
  const canDecide = !!view && view.status === 'pending' && !expired && isApprover;
  const title = view?.kind === 'step' && view.step ? view.step.description : payload.title;
  const proposer = proposerRef ?? view?.step?.agent_ref;

  // Mở xong thì focus tiêu đề (trình đọc màn hình đọc việc cần duyệt; Enter theo phản xạ sau khi gõ chat không duyệt nhầm
  // một thao tác không hoàn tác được); đang viết góp ý thì focus ô góp ý.
  React.useEffect(() => {
    if (!view) return;
    const target = dialogRef.current?.querySelector<HTMLElement>(revising ? 'textarea' : canDecide ? '#approval-dialog-title' : '[data-close]');
    target?.focus();
  }, [view, revising, canDecide]);

  const decide = async (choice: DecisionChoice) => {
    if (!view) return;
    if (choice === 'revise' && !comment.trim()) { setCommentError(true); return; }
    setSubmitting(true);
    setError(null);
    try {
      await postDecision(proposalId, {
        proposal_revision: view.revision, expected_version: view.version, choice,
        comment: comment.trim() ? comment.trim() : null,
      }, { devUser });
      onDecided?.(view, choice);
      onClose();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally {
      setSubmitting(false);
    }
  };

  const linkButton = 'text-xs text-[var(--muted-foreground)] underline decoration-[var(--border)] underline-offset-[3px] hover:text-[var(--foreground)] hover:decoration-current';

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-[var(--backdrop)] p-4"
      onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="approval-dialog-title"
        className="flex max-h-[calc(100dvh-2rem)] w-full max-w-[460px] flex-col gap-3.5 overflow-y-auto rounded-2xl bg-[var(--card)] p-5 shadow-[var(--shadow-dialog)]">
        <div className="flex items-center gap-2 text-xs text-[var(--muted-foreground)]">
          {proposer && <AgentRefAvatar agentRef={proposer} size={18} />}
          <span className="min-w-0 truncate">
            {view && t('approvalDialog.asks', {
              agent: proposer ? refDisplay(proposer).label : t('approvalDialog.agent'),
              approver: isApprover ? t('approvalDialog.you') : refDisplay(view.approver_ref).label,
            })}
          </span>
          <button type="button" data-close onClick={onClose} aria-label={t('common.close')} title={t('common.close')}
            className="ml-auto grid h-7 w-7 flex-none place-items-center rounded-md hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
            <MorphIcon icon={X} size={15} />
          </button>
        </div>

        {!view && approval.loading && <LoadingRegion loading label={t('approvalDialog.loading')} />}
        {!view && approval.error && <ApiErrorBanner error={approval.error} onRetry={approval.reload} />}

        {view && (
          <>
            <h2 id="approval-dialog-title" tabIndex={-1} className="-mt-1 text-[17px] outline-none font-semibold leading-snug text-[var(--foreground)]">
              {title || t('approvalDialog.untitled')}
            </h2>
            {/* Spec 054 §5: phiếu chỉ mô tả việc sẽ xảy ra khi Duyệt; phân tích của agent là câu trả lời trong chat. */}
            <p className="-mb-2 text-xs font-medium text-[var(--muted-foreground)]" data-testid="approval-will-do">
              {t('approvalDialog.willDo')}
            </p>
            <WhatWillRun view={view} />
            {/* Spec 054 §7: phiếu về requester vì bộ duyệt tự động chặn/không kết luận/chạm ngưỡng — kèm lý do. */}
            {view.auto_review && (
              <p data-testid="auto-review" className="rounded-lg bg-[var(--secondary)] px-3 py-2 text-xs leading-relaxed text-[var(--muted-foreground)]">
                {t(`approvalDialog.autoReview.${view.auto_review.verdict}`, { reason: view.auto_review.reason })}
              </p>
            )}
            {onOpenFull && (
              <button type="button" className={`self-start ${linkButton}`} onClick={onOpenFull}>{t('approvalDialog.openFull')}</button>
            )}

            {error && (calendarErrorCode(error.code)
              ? <CalendarErrorNotice code={calendarErrorCode(error.code)!} />
              : <ApiErrorBanner error={error} />)}

            {canDecide && revising && (
              <>
                <textarea value={comment} onChange={(event) => { setComment(event.target.value); setCommentError(false); }}
                  aria-label={t('approvalDialog.comment')} placeholder={t('approvalDialog.commentPlaceholder')}
                  className="min-h-[76px] w-full resize-y rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-[13px] outline-none focus-visible:border-[var(--ring)] focus-visible:ring-2 focus-visible:ring-[var(--ring)]/20" />
                {commentError && <p role="alert" className="-mt-2 text-xs text-[var(--red)]">{t('approvalDialog.commentRequired')}</p>}
                <div className="flex items-center justify-end gap-2">
                  <button type="button" className="btn !h-9 !px-4" onClick={() => { setRevising(false); setCommentError(false); }}>
                    {t('approvalDialog.back')}
                  </button>
                  <button type="button" className="btn primary !h-9 !px-4" disabled={submitting} onClick={() => void decide('revise')}>
                    {t('approvalDialog.sendRevise')}
                  </button>
                </div>
              </>
            )}
            {canDecide && !revising && (
              <div className="flex items-center gap-2 pt-0.5" role="group" aria-label={t('approvalDialog.decision')}>
                <button type="button" data-choice="reject" disabled={submitting} onClick={() => void decide('reject')}
                  className="h-9 rounded-lg px-3 text-[13px] font-medium text-[var(--red)] hover:bg-[var(--red-soft)] disabled:opacity-50">
                  {t('approvalDialog.reject')}
                </button>
                <span className="flex-1" />
                <button type="button" data-choice="revise" className="btn !h-9 !px-4" disabled={submitting} onClick={() => setRevising(true)}>
                  {t('approvalDialog.revise')}
                </button>
                <button type="button" data-choice="approve" className="btn primary !h-9 !px-4" disabled={submitting}
                  onClick={() => void decide('approve')}>
                  {t('approvalDialog.approve')}
                </button>
              </div>
            )}
            {!canDecide && (
              <p className="text-[13px] text-[var(--muted-foreground)]" role="status">
                {view.status !== 'pending' ? t(`approvalDialog.status.${view.status}`)
                  : expired ? t('approvalDialog.expired')
                  : t('approvalDialog.viewOnly', { approver: refDisplay(view.approver_ref).label })}
              </p>
            )}
          </>
        )}
      </div>
    </div>
  );
}
