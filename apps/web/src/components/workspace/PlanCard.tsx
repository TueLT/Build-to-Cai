/**
 * Kế hoạch của run (Spec 042, plan & execute).
 *
 * - `PlanCard` (hội thoại chính): thẻ kế hoạch — tiêu đề, phạm vi, các bước theo thứ tự (agent nhận, kết quả mong đợi),
 *   giả định, câu hỏi mở. Khi chờ duyệt và viewer là người duyệt: Duyệt / Sửa (bản sửa là bản được duyệt) / Từ chối kèm
 *   lý do (agent lập lại). Sau quyết định thẻ chỉ xem, ghi ai quyết định. Quyết định đi qua `POST /approvals/{id}/decisions`
 *   với đúng revision/version do API trả (FE không tự suy ra proposal ID).
 * - `PlanProgress` (bảng Tiến độ): các bước của kế hoạch đã duyệt kèm trạng thái (chưa làm / đang làm / xong / một phần /
 *   lỗi), thay cho dãy chấm không nhãn khi run có kế hoạch.
 *
 * Cập nhật sống: đọc lại kế hoạch khi bất kỳ run nào trong cây đổi trạng thái/phiên bản (runs đến từ SSE + polling).
 */
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  ApiError, getRunPlan, postDecision, type PlanEditCommand, type PlanStepStatus, type PlanStepView,
  type PlanVersionView, type PlanView, type RunView,
} from '../../api/client';
import { useRefDisplay } from './identityDisplay';
import { stripCitations } from './displayText';
import { MorphIcon } from '../common/MorphIcon';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { Check, CircleDashed, CircleX, ListChecks, LoaderCircle, TriangleAlert } from 'lucide';

type StepStatus = NonNullable<PlanStepStatus>;

const STEP_CLASS: Record<StepStatus, string> = {
  pending: 'bg-[var(--secondary)] text-[var(--muted-foreground)]',
  in_progress: 'bg-[var(--blue-soft)] text-[var(--blue)]',
  done: 'bg-[var(--green-soft)] text-[var(--green)]',
  partial: 'bg-[var(--amber-soft)] text-[var(--foreground)]',
  failed: 'bg-[var(--red-soft)] text-[var(--red)]',
};

const STEP_ICON: Record<StepStatus, typeof Check> = {
  pending: CircleDashed,
  in_progress: LoaderCircle,
  done: Check,
  partial: TriangleAlert,
  failed: CircleX,
};

/** Khóa đổi khi bất kỳ run nào trong cây (run + child_refs) đổi trạng thái/phiên bản; dùng để đọc lại kế hoạch. */
export function runTreeKey(run: RunView, runs: Record<string, RunView>): string {
  const parts: string[] = [];
  const seen = new Set<string>();
  const visit = (item: RunView) => {
    if (seen.has(item.run_id)) return;
    seen.add(item.run_id);
    parts.push(`${item.run_id}:${item.status}:${item.version}:${item.wait_revision ?? ''}`);
    item.child_refs.forEach((id) => { if (runs[id]) visit(runs[id]); });
  };
  visit(run);
  return parts.join('|');
}

/** Kế hoạch của run (None khi run không có kế hoạch); đọc lại theo `refreshKey`. */
export function useRunPlan(run: RunView | undefined, devUser: string, refreshKey: string) {
  const [plan, setPlan] = useState<PlanView | null>(null);
  const [error, setError] = useState(false);
  const [nonce, setNonce] = useState(0);
  const runId = run?.has_plan ? run.run_id : null;
  useEffect(() => {
    if (!runId) {
      setPlan(null);
      return;
    }
    const controller = new AbortController();
    getRunPlan(runId, { devUser, signal: controller.signal })
      .then((view) => { setPlan(view); setError(false); })
      .catch((cause) => {
        if (controller.signal.aborted || (cause instanceof DOMException && cause.name === 'AbortError')) return;
        setError(true);
      });
    return () => controller.abort();
  }, [runId, devUser, refreshKey, nonce]);
  return { plan, error, reload: () => setNonce((value) => value + 1) };
}

export function StepStatusBadge({ status }: { status: StepStatus }) {
  const { t } = useTranslation();
  return (
    <span data-testid="plan-step-status"
      className={`inline-flex flex-none items-center gap-1 rounded-full px-1.5 py-px text-[10px] font-medium ${STEP_CLASS[status]}`}>
      <MorphIcon icon={STEP_ICON[status]} size={10} />
      {t(`plan.stepStatus.${status}`)}
    </span>
  );
}

function stepAgentLabel(step: PlanStepView, owner: string, nameOf: (ref: string) => string, t: TFunction) {
  return step.agent_ref ? t('plan.stepAgent', { name: nameOf(step.agent_ref) }) : t('plan.selfStep', { name: nameOf(owner) });
}

function Steps({ version, owner, showStatus }: { version: PlanVersionView; owner: string; showStatus: boolean }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const nameOf = (ref: string) => refDisplay(ref).label;
  return (
    <ol className="space-y-2" aria-label={t('plan.steps')}>
      {version.steps.map((step) => (
        <li key={step.step_id} className="flex gap-2.5" data-testid="plan-step">
          <span className="mt-0.5 flex h-5 w-5 flex-none items-center justify-center rounded-full bg-[var(--secondary)] text-[10px] font-semibold text-[var(--foreground)]">
            {step.number}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-sm font-medium text-[var(--foreground)]">{stripCitations(step.title)}</span>
              {showStatus && <StepStatusBadge status={step.status ?? 'pending'} />}
            </div>
            <div className="text-[11px] text-[var(--muted-foreground)]">
              {stepAgentLabel(step, owner, nameOf, t)}
              {(step.attempts ?? 0) > 1 ? ` · ${t('plan.attempts', { count: step.attempts })}` : ''}
            </div>
            {step.expected_output && (
              <div className="text-[11px] text-[var(--muted-foreground)]">{t('plan.expected', { text: stripCitations(step.expected_output) })}</div>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

function Lines({ label, items }: { label: string; items: string[] | undefined }) {
  if (!items || !items.length) return null;
  return (
    <div className="text-xs text-[var(--foreground)]">
      <div className="font-semibold">{label}</div>
      <ul className="list-disc pl-5">{items.map((item, index) => <li key={`${index}-${item}`}>{stripCitations(item)}</li>)}</ul>
    </div>
  );
}

function DiffNote({ version }: { version: PlanVersionView }) {
  const { t } = useTranslation();
  const diff = version.diff;
  if (!diff) return null;
  const parts = [
    diff.added?.length ? t('plan.diff.added', { steps: diff.added.join(', ') }) : null,
    diff.removed?.length ? t('plan.diff.removed', { steps: diff.removed.join(', ') }) : null,
    diff.reassigned?.length ? t('plan.diff.reassigned', { steps: diff.reassigned.join(', ') }) : null,
    diff.changed?.length ? t('plan.diff.changed', { steps: diff.changed.join(', ') }) : null,
    diff.reordered ? t('plan.diff.reordered') : null,
  ].filter(Boolean);
  if (!parts.length) return null;
  return <p className="text-[11px] text-[var(--amber)]" data-testid="plan-diff">{parts.join(' · ')}</p>;
}

type EditStep = { step_id: string; title: string; agent_ref: string | null; expected_output: string };

function toLines(text: string): string[] {
  return text.split('\n').map((line) => line.trim()).filter(Boolean);
}

function PlanEditor({ version, owner, allowed, busy, onCancel, onSave }: {
  version: PlanVersionView;
  owner: string;
  allowed: string[];
  busy: boolean;
  onCancel: () => void;
  onSave: (plan: PlanEditCommand) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const [title, setTitle] = useState(version.title);
  const [scope, setScope] = useState(version.scope ?? '');
  const [steps, setSteps] = useState<EditStep[]>(version.steps.map((step) => ({
    step_id: step.step_id, title: step.title, agent_ref: step.agent_ref ?? null, expected_output: step.expected_output ?? '',
  })));
  const [assumptions, setAssumptions] = useState((version.assumptions ?? []).join('\n'));
  const [questions, setQuestions] = useState((version.open_questions ?? []).join('\n'));
  const [invalid, setInvalid] = useState(false);
  const agents = allowed.filter((ref) => ref !== owner);
  const update = (index: number, change: Partial<EditStep>) =>
    setSteps((items) => items.map((item, position) => (position === index ? { ...item, ...change } : item)));
  const addStep = () => setSteps((items) => {
    const used = new Set(items.map((item) => item.step_id));
    let number = items.length + 1;
    while (used.has(`step-${number}`)) number += 1;
    return [...items, { step_id: `step-${number}`, title: '', agent_ref: null, expected_output: '' }];
  });
  const save = () => {
    const kept = steps.filter((step) => step.title.trim());
    if (!title.trim() || !kept.length) {
      setInvalid(true);
      return;
    }
    setInvalid(false);
    onSave({
      title: title.trim(), scope: scope.trim(),
      steps: kept.map((step) => ({ step_id: step.step_id, title: step.title.trim(), agent_ref: step.agent_ref,
                                   expected_output: step.expected_output.trim() })),
      assumptions: toLines(assumptions), open_questions: toLines(questions),
    });
  };
  const field = 'w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-1.5 text-sm';
  return (
    <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); save(); }} data-testid="plan-editor">
      <label className="block text-xs">
        <span className="mb-1 block font-medium">{t('plan.editTitle')}</span>
        <input className={field} value={title} onChange={(event) => setTitle(event.target.value)} />
      </label>
      <label className="block text-xs">
        <span className="mb-1 block font-medium">{t('plan.editScope')}</span>
        <textarea className={field} rows={2} value={scope} onChange={(event) => setScope(event.target.value)} />
      </label>
      <ol className="space-y-2">
        {steps.map((step, index) => (
          <li key={step.step_id} className="space-y-1 rounded-lg border border-[var(--border)] p-2">
            <div className="flex items-center gap-2">
              <input aria-label={t('plan.editStepTitle', { number: index + 1 })} className={field} value={step.title}
                onChange={(event) => update(index, { title: event.target.value })} />
              {index > 0 && (
                <button type="button" className="btn ghost !h-7 text-xs" aria-label={t('plan.moveUp', { number: index + 1 })}
                  onClick={() => setSteps((items) => {
                    const next = [...items];
                    [next[index - 1], next[index]] = [next[index], next[index - 1]];
                    return next;
                  })}>↑</button>
              )}
              <button type="button" className="btn ghost !h-7 text-xs" aria-label={t('plan.removeStep', { number: index + 1 })}
                disabled={steps.length <= 1} onClick={() => setSteps((items) => items.filter((_, position) => position !== index))}>
                ✕
              </button>
            </div>
            <div className="flex flex-wrap gap-2">
              <select aria-label={t('plan.editStepAgent', { number: index + 1 })} className={`${field} w-auto`}
                value={step.agent_ref ?? ''} onChange={(event) => update(index, { agent_ref: event.target.value || null })}>
                <option value="">{t('plan.selfStep', { name: refDisplay(owner).label })}</option>
                {agents.map((ref) => <option key={ref} value={ref}>{refDisplay(ref).label}</option>)}
              </select>
              <input aria-label={t('plan.editStepExpected', { number: index + 1 })} className={`${field} min-w-0 flex-1`}
                value={step.expected_output} onChange={(event) => update(index, { expected_output: event.target.value })} />
            </div>
          </li>
        ))}
      </ol>
      <button type="button" className="btn ghost !h-7 text-xs" onClick={addStep} disabled={steps.length >= 12}>
        + {t('plan.addStep')}
      </button>
      <label className="block text-xs">
        <span className="mb-1 block font-medium">{t('plan.editAssumptions')}</span>
        <textarea className={field} rows={2} value={assumptions} onChange={(event) => setAssumptions(event.target.value)} />
      </label>
      <label className="block text-xs">
        <span className="mb-1 block font-medium">{t('plan.editOpenQuestions')}</span>
        <textarea className={field} rows={2} value={questions} onChange={(event) => setQuestions(event.target.value)} />
      </label>
      {invalid && <p role="alert" className="text-xs text-[var(--red)]">{t('plan.editInvalid')}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn primary !h-7 text-xs" disabled={busy}>{t('plan.saveApprove')}</button>
        <button type="button" className="btn ghost !h-7 text-xs" onClick={onCancel}>{t('plan.cancel')}</button>
      </div>
    </form>
  );
}

export function PlanCard({ run, runs, devUser, onDecided }: {
  run: RunView;
  runs: Record<string, RunView>;
  devUser: string;
  /** Sau khi quyết định được ghi nhận (202): theo dõi tiếp run (resume do worker làm). */
  onDecided?: (runId: string, revision: number) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const { plan, error, reload } = useRunPlan(run, devUser, runTreeKey(run, runs));
  const [mode, setMode] = useState<'view' | 'edit' | 'reject'>('view');
  const [reason, setReason] = useState('');
  const [reasonError, setReasonError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [decisionError, setDecisionError] = useState<ApiError | null>(null);

  if (error && !plan) return <div role="alert" className="text-xs text-[var(--red)]">{t('plan.loadError')}</div>;
  if (!plan) return null;
  const version = plan.pending ?? plan.approved;
  if (!version) return null;
  const pending = plan.pending_decision ?? null;
  const canDecide = !!pending && pending.can_decide && !!plan.pending;
  const showStatus = !plan.pending && !!plan.approved;
  const lastDecision = plan.decisions && plan.decisions.length ? plan.decisions[plan.decisions.length - 1] : null;

  const decide = async (choice: 'approve' | 'revise', extra: { comment?: string; plan?: PlanEditCommand } = {}) => {
    if (!pending || busy) return;
    setBusy(true);
    setDecisionError(null);
    try {
      await postDecision(pending.proposal_id, {
        proposal_revision: pending.revision, expected_version: pending.version, choice,
        comment: extra.comment ?? null, plan: extra.plan ?? null,
      }, { devUser });
      setMode('view');
      setReason('');
      onDecided?.(run.run_id, pending.revision);
      reload();
    } catch (cause) {
      setDecisionError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label={t('plan.region', { title: version.title })}
      className="rounded-xl border border-[var(--border)] bg-[var(--card)] p-4" data-testid="plan-card">
      <header className="flex flex-wrap items-center gap-2">
        <MorphIcon icon={ListChecks} size={16} className="text-[var(--blue)]" />
        <h3 className="text-sm font-bold text-[var(--foreground)]">{t('plan.title')}</h3>
        <span className="rounded-full bg-[var(--secondary)] px-2 py-0.5 text-[11px]" data-testid="plan-status">
          {t(`plan.status.${plan.status}`)}
        </span>
        <span className="text-[11px] text-[var(--muted-foreground)]">{t('plan.revision', { revision: version.revision })}</span>
      </header>
      <p className="mt-2 text-sm font-semibold text-[var(--foreground)]">{stripCitations(version.title)}</p>
      {version.scope && (
        <p className="mt-0.5 text-xs text-[var(--muted-foreground)]">{t('plan.scope')}: {stripCitations(version.scope)}</p>
      )}
      {plan.pending && plan.approved && (
        <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">{t('plan.revisionOf', { revision: plan.approved.revision })}</p>
      )}
      {plan.pending && <div className="mt-1"><DiffNote version={plan.pending} /></div>}
      {!plan.pending && plan.approved?.approval === 'not_required' && (
        <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">{t('plan.autoApplied', { revision: plan.approved.revision })}</p>
      )}

      {mode === 'edit' && plan.pending && pending ? (
        <div className="mt-3">
          <PlanEditor version={plan.pending} owner={plan.agent_ref} allowed={pending.allowed_agents} busy={busy}
            onCancel={() => setMode('view')} onSave={(edited) => void decide('approve', { plan: edited })} />
        </div>
      ) : (
        <div className="mt-3 space-y-3">
          <Steps version={version} owner={plan.agent_ref} showStatus={showStatus} />
          <Lines label={t('plan.assumptions')} items={version.assumptions} />
          <Lines label={t('plan.openQuestions')} items={version.open_questions} />
        </div>
      )}

      {canDecide && mode === 'view' && (
        <div role="group" aria-label={t('plan.title')} className="mt-4 flex flex-wrap gap-2 border-t border-[var(--border)] pt-3">
          <p className="w-full text-[11px] text-[var(--muted-foreground)]">{t('plan.waitingYou')}</p>
          <button type="button" className="btn primary !h-7 text-xs" disabled={busy} onClick={() => void decide('approve')}>
            {t('plan.approve')}
          </button>
          <button type="button" className="btn ghost !h-7 text-xs" disabled={busy} onClick={() => setMode('edit')}>
            {t('plan.edit')}
          </button>
          <button type="button" className="btn ghost !h-7 text-xs" disabled={busy} onClick={() => setMode('reject')}>
            {t('plan.reject')}
          </button>
        </div>
      )}
      {canDecide && mode === 'reject' && (
        <form className="mt-4 space-y-2 border-t border-[var(--border)] pt-3" onSubmit={(event) => {
          event.preventDefault();
          if (!reason.trim()) {
            setReasonError(true);
            return;
          }
          setReasonError(false);
          void decide('revise', { comment: reason.trim() });
        }}>
          <label className="block text-xs">
            <span className="mb-1 block font-medium">{t('plan.rejectReason')}</span>
            <textarea className="w-full rounded-lg border border-[var(--border)] bg-[var(--background)] p-2 text-sm" rows={2}
              value={reason} onChange={(event) => setReason(event.target.value)} />
          </label>
          <p className="text-[11px] text-[var(--muted-foreground)]">{t('plan.rejectHint')}</p>
          {reasonError && <p role="alert" className="text-xs text-[var(--red)]">{t('plan.rejectReasonRequired')}</p>}
          <div className="flex gap-2">
            <button type="submit" className="btn primary !h-7 text-xs" disabled={busy}>{t('plan.sendReject')}</button>
            <button type="button" className="btn ghost !h-7 text-xs" onClick={() => setMode('view')}>{t('plan.cancel')}</button>
          </div>
        </form>
      )}
      {pending && !pending.can_decide && (
        <p className="mt-3 text-[11px] text-[var(--muted-foreground)]">
          {t('plan.waitingFor', { name: refDisplay(pending.approver_ref).label })}
        </p>
      )}
      {!plan.pending && lastDecision && (
        <p className="mt-3 text-[11px] text-[var(--muted-foreground)]" data-testid="plan-decided-by">
          {t('plan.decidedBy', { choice: t(`plan.choice.${lastDecision.choice}`), name: refDisplay(lastDecision.actor_ref).label })}
          {lastDecision.edited ? t('plan.decidedEdited') : ''}
          {lastDecision.comment ? ` — ${lastDecision.comment}` : ''}
        </p>
      )}
      {decisionError && <div className="mt-2"><ApiErrorBanner error={decisionError} /></div>}
    </section>
  );
}

/** Tiến độ theo kế hoạch đã duyệt (bảng bên phải): mỗi bước một dòng có số thứ tự, tên, agent, trạng thái. */
export function PlanProgress({ plan }: { plan: PlanView }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const nameOf = (ref: string) => refDisplay(ref).label;
  const version = plan.approved;
  if (!version) return <p className="text-[11px] text-[var(--muted-foreground)]">{t('plan.noPlanYet')}</p>;
  return (
    <div>
      <p className="mb-2 text-xs font-semibold text-[var(--foreground)]">{stripCitations(version.title)}</p>
      <ol className="space-y-1.5" aria-label={t('plan.progressLabel')}>
        {version.steps.map((step) => {
          const status = step.status ?? 'pending';
          return (
            <li key={step.step_id} className="flex items-start gap-2" data-testid="plan-progress-step"
              aria-current={status === 'in_progress' ? 'step' : undefined}>
              <span className={`mt-0.5 flex h-[17px] w-[17px] flex-none items-center justify-center rounded-full text-[9px] font-semibold ${STEP_CLASS[status]}`}>
                {status === 'done' ? <MorphIcon icon={Check} size={9} /> : step.number}
              </span>
              <div className="min-w-0 flex-1">
                <div className="text-xs leading-4 text-[var(--foreground)]">{stripCitations(step.title)}</div>
                <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-[var(--muted-foreground)]">
                  <span>{stepAgentLabel(step, plan.agent_ref, nameOf, t)}</span>
                  <StepStatusBadge status={status} />
                </div>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export function planProgressMeta(plan: PlanView): { done: number; total: number } | null {
  if (!plan.approved) return null;
  const steps = plan.approved.steps;
  return { done: steps.filter((step) => ['done', 'partial', 'failed'].includes(step.status ?? 'pending')).length,
           total: steps.length };
}
