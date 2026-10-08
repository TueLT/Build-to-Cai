/**
 * Kế hoạch của run (Spec 042, plan & execute).
 *
 * - `PlanCard` (hội thoại chính, Spec 062 §1–2): tin kế hoạch dạng chữ của agent gốc — tiêu đề, phạm vi, các bước đánh số
 *   (tên — agent — kết quả mong đợi), giả định, câu hỏi mở; bản sửa đổi ghi "Đã sửa kế hoạch (bản n)" + khác biệt. Khi chờ
 *   duyệt và viewer là người duyệt: thanh Duyệt · Sửa (bản sửa là bản được duyệt) · Từ chối kèm lý do (agent lập lại); sau
 *   quyết định ghi ai quyết định; chế độ Tự động ghi "Đã áp dụng". Quyết định đi qua `POST /approvals/{id}/decisions` với
 *   đúng revision/version do API trả (FE không tự suy ra proposal ID). Có bản đã duyệt thì khối thẻ bước
 *   (`PlanStepCards`) đứng ngay dưới chữ, cập nhật tại chỗ — trạng thái từng bước chỉ ở thẻ, không ở chữ.
 * - Spec 062 (D19, D22, D23 — 10/10/2026): mỗi bản kế hoạch là **một mục** của dòng thời gian (`revision`), mở đầu bằng
 *   dòng vết "✓ Lập kế hoạch N bước" / "✓ Sửa kế hoạch (bản n)". Bản đầu có đủ chữ + mọi thẻ; bản sửa chỉ có phần đổi
 *   (bước thêm — chữ và thẻ mới; bước bỏ, đổi tên, đổi agent, đổi thứ tự — một dòng). Bản cũ giữ nguyên chỗ với trạng
 *   thái sống và nhãn "đã sửa ở bản n"; bước bị bỏ ở bản sau gạch ngang ngay trong thẻ của bản cũ. Số thẻ theo thứ tự
 *   bước xuất hiện qua các bản (bản 1: 1–4, bước thêm ở bản 2: 5…), không bước nào có hai thẻ. "Đổi tên" chỉ khi tên
 *   bước đổi (đổi kết quả mong đợi không liệt kê). Kế hoạch chưa có lịch sử bản (ghi trước sửa đổi): một mục như cũ.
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
import { Check, ChevronRight, CircleDashed, CircleX, Clock, LoaderCircle, TriangleAlert } from 'lucide';
import type { AgentThreadSummary } from '../../api/client';
import { PlanStepCards, type StepCardSpec } from './StepCards';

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

/** Lần đọc kế hoạch đang chạy/vừa xong theo `viewer:run` và khóa đọc lại: các nơi cùng đọc một kế hoạch với cùng khóa
 * (dòng thời gian, mỗi mục bản kế hoạch, thẻ ghim) dùng chung một request (Spec 062 D22: một kế hoạch nhiều mục). */
const planReads = new Map<string, { refresh: string; promise: Promise<PlanView> }>();

function readPlan(runId: string, devUser: string, refresh: string): Promise<PlanView> {
  const id = `${devUser}:${runId}`;
  const hit = planReads.get(id);
  if (hit && hit.refresh === refresh) return hit.promise;
  const promise = getRunPlan(runId, { devUser });
  planReads.set(id, { refresh, promise });
  promise.catch(() => { if (planReads.get(id)?.promise === promise) planReads.delete(id); });
  return promise;
}

/** Test: mỗi test bắt đầu không có lần đọc nào (bộ nhớ đệm sống theo module). */
export function clearPlanReads(): void {
  planReads.clear();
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
    let alive = true;
    readPlan(runId, devUser, `${refreshKey}#${nonce}`)
      .then((view) => { if (alive) { setPlan(view); setError(false); } })
      .catch(() => { if (alive) setError(true); });
    return () => { alive = false; };
  }, [runId, devUser, refreshKey, nonce]);
  return { plan, error, reload: () => setNonce((value) => value + 1) };
}

export function StepStatusBadge({ status }: { status: StepStatus }) {
  const { t } = useTranslation();
  return (
    <span data-testid="plan-step-status"
      className={`inline-flex flex-none items-center gap-1 rounded-full px-1.5 py-px text-xs font-medium ${STEP_CLASS[status]}`}>
      <MorphIcon icon={STEP_ICON[status]} size={10} />
      {t(`plan.stepStatus.${status}`)}
    </span>
  );
}

function stepAgentLabel(step: PlanStepView, owner: string, nameOf: (ref: string) => string, t: TFunction) {
  return step.agent_ref ? t('plan.stepAgent', { name: nameOf(step.agent_ref) }) : t('plan.selfStep', { name: nameOf(owner) });
}

function Steps({ steps, owner, numbers }: { steps: PlanStepView[]; owner: string; numbers?: Map<string, number> }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const nameOf = (ref: string) => refDisplay(ref).label;
  if (!steps.length) return null;
  return (
    <ol className="list-none space-y-1" aria-label={t('plan.steps')}>
      {steps.map((step) => (
        <li key={step.step_id} className="flex gap-1.5" data-testid="plan-step">
          <span className="flex-none font-semibold text-[var(--foreground)]">{numbers?.get(step.step_id) ?? step.number}.</span>
          <div className="min-w-0 flex-1">
            <span className="font-medium text-[var(--foreground)]">{stripCitations(step.title)}</span>
            <span className="text-[var(--muted-foreground)]"> — {stepAgentLabel(step, owner, nameOf, t)}</span>
            {step.expected_output && (
              <div className="text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
                {t('plan.expected', { text: stripCitations(step.expected_output) })}
              </div>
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

/** Spec 062 (D22): bản đã áp dụng, cũ trước mới sau (lịch sử + bản hiện hành). */
export function appliedVersions(plan: PlanView): PlanVersionView[] {
  return [...(plan.history ?? []), ...(plan.approved ? [plan.approved] : [])];
}

/** Spec 062 (D22): số thẻ theo thứ tự bước xuất hiện lần đầu qua các bản (bản 1: 1–4; bước thêm ở bản 2: 5…). */
export function creationNumbers(plan: PlanView): Map<string, number> {
  const numbers = new Map<string, number>();
  for (const version of [...appliedVersions(plan), ...(plan.pending ? [plan.pending] : [])]) {
    for (const step of version.steps) if (!numbers.has(step.step_id)) numbers.set(step.step_id, numbers.size + 1);
  }
  return numbers;
}

interface Changes {
  /** Bước chưa có ở bản nào trước (chữ + thẻ mới). */
  added: PlanStepView[];
  /** Bước có ở bản cũ hơn, bị bỏ rồi được thêm lại (thẻ vẫn ở bản cũ). */
  readded: PlanStepView[];
  removed: PlanStepView[];
  /** D23: chỉ khi tên bước đổi. */
  renamed: { before: string; after: string }[];
  reassigned: PlanStepView[];
  reordered: boolean;
}

/** Thay đổi của `version` so với bản trước (theo nội dung hai bản); `seen` = step_id của mọi bản trước. */
function changesOf(version: PlanVersionView, previous: PlanVersionView, seen: Set<string>): Changes {
  const before = new Map(previous.steps.map((step) => [step.step_id, step]));
  const after = new Set(version.steps.map((step) => step.step_id));
  const kept = version.steps.filter((step) => before.has(step.step_id));
  const keptBefore = previous.steps.filter((step) => after.has(step.step_id)).map((step) => step.step_id);
  return {
    added: version.steps.filter((step) => !seen.has(step.step_id)),
    readded: version.steps.filter((step) => seen.has(step.step_id) && !before.has(step.step_id)),
    removed: previous.steps.filter((step) => !after.has(step.step_id)),
    renamed: kept.filter((step) => stripCitations(before.get(step.step_id)!.title) !== stripCitations(step.title))
      .map((step) => ({ before: stripCitations(before.get(step.step_id)!.title), after: stripCitations(step.title) })),
    reassigned: kept.filter((step) => (before.get(step.step_id)!.agent_ref ?? null) !== (step.agent_ref ?? null)),
    reordered: kept.map((step) => step.step_id).join('|') !== keptBefore.join('|'),
  };
}

function DiffLine({ changes }: { changes: Changes }) {
  const { t } = useTranslation();
  const names = (steps: PlanStepView[]) => steps.map((step) => stripCitations(step.title)).join(', ');
  const parts = [
    changes.readded.length ? t('plan.diff.readded', { steps: names(changes.readded) }) : null,
    changes.removed.length ? t('plan.diff.removed', { steps: names(changes.removed) }) : null,
    changes.renamed.length ? t('plan.diff.renamed', {
      steps: changes.renamed.map((item) => t('plan.diff.renamedItem', item)).join(', ') }) : null,
    changes.reassigned.length ? t('plan.diff.reassigned', { steps: names(changes.reassigned) }) : null,
    changes.reordered ? t('plan.diff.reordered') : null,
  ].filter(Boolean);
  if (!parts.length) return null;
  return <p className="text-xs text-[var(--amber)]" data-testid="plan-diff">{parts.join(' · ')}</p>;
}

/** Kế hoạch ghi trước sửa đổi (không biết nội dung bản trước): khác biệt theo `diff` đã lưu, không có "sửa câu chữ"
 * (D23 — không biết tên bước có đổi không). */
function StoredDiff({ version }: { version: PlanVersionView }) {
  const { t } = useTranslation();
  const diff = version.diff;
  if (!diff) return null;
  const titles = new Map([...(version.removed_steps ?? []), ...version.steps]
    .map((step) => [step.step_id, stripCitations(step.title)]));
  const names = (ids: string[]) => ids.map((id) => titles.get(id) ?? id).join(', ');
  const parts = [
    diff.added?.length ? t('plan.diff.added', { steps: names(diff.added) }) : null,
    diff.removed?.length ? t('plan.diff.removed', { steps: names(diff.removed) }) : null,
    diff.reassigned?.length ? t('plan.diff.reassigned', { steps: names(diff.reassigned) }) : null,
    diff.reordered ? t('plan.diff.reordered') : null,
  ].filter(Boolean);
  if (!parts.length) return null;
  return <p className="text-xs text-[var(--amber)]" data-testid="plan-diff">{parts.join(' · ')}</p>;
}

const sameLines = (a: string[] | undefined, b: string[] | undefined) => (a ?? []).join('\n') === (b ?? []).join('\n');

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

export function PlanCard({ run, runs, devUser, onDecided, threads = [], activeThreadId, onOpenThread, revision }: {
  run: RunView;
  runs: Record<string, RunView>;
  devUser: string;
  /** Sau khi quyết định được ghi nhận (202): theo dõi tiếp run (resume do worker làm). */
  onDecided?: (runId: string, revision: number) => void;
  /** Spec 062 §2: luồng của các việc giao (trạng thái sống của thẻ bước) và mở luồng khi bấm thẻ. */
  threads?: AgentThreadSummary[];
  activeThreadId?: string | null;
  onOpenThread?: (thread: AgentThreadSummary) => void;
  /** Spec 062 (D22): bản kế hoạch của mục này; không có = bản mới nhất (kế hoạch chưa có lịch sử bản). */
  revision?: number;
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
  const versions = appliedVersions(plan);
  const isPending = !!plan.pending && (revision === undefined || plan.pending.revision === revision);
  const version = isPending ? plan.pending! : revision === undefined ? plan.approved
    : versions.find((item) => item.revision === revision) ?? null;
  if (!version) return null;
  const index = isPending ? versions.length : versions.indexOf(version);
  // Bản trước biết được nội dung: bản đã áp dụng ngay trước (lịch sử), hoặc bản hiện hành khi đây là bản đang chờ.
  const previous = index > 0 ? versions[index - 1] : null;
  const next = !isPending && index >= 0 ? versions[index + 1] : undefined;
  const seen = new Set(versions.slice(0, Math.max(0, index)).flatMap((item) => item.steps.map((step) => step.step_id)));
  const changes = previous ? changesOf(version, previous, seen) : null;
  const numbers = plan.history?.length || plan.pending ? creationNumbers(plan) : undefined;
  const pending = isPending ? plan.pending_decision ?? null : null;
  const canDecide = !!pending && pending.can_decide;
  const current = !isPending && version === plan.approved;
  const lastDecision = plan.decisions && plan.decisions.length ? plan.decisions[plan.decisions.length - 1] : null;
  // D6: bản sửa đổi (đang chờ duyệt lại, hoặc đã áp dụng có khác biệt) mở đầu bằng "Đã sửa kế hoạch (bản n)".
  const revised = !!changes || (!isPending && version.revision > 1 && !!version.diff);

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

  // Spec 062 (D22): bản sửa chỉ có phần đổi — bước thêm (chữ + thẻ mới), còn lại một dòng khác biệt.
  const textSteps = changes ? [...changes.added, ...changes.readded] : version.steps;
  const showLines = !previous || !sameLines(version.assumptions, previous.assumptions)
    || !sameLines(version.open_questions, previous.open_questions);
  const trace = isPending
    ? (revised ? t('plan.traceProposeRevision', { revision: version.revision })
      : t('plan.traceProposed', { count: version.steps.length }))
    : revised ? t('plan.traceRevise', { revision: version.revision })
    : t('plan.traceCreate', { count: version.steps.length });
  return (
    <section aria-label={t('plan.region', { title: version.title })} data-revision={version.revision}
      className="msg-prose text-[length:var(--chat-body)] leading-6 text-[var(--foreground)]" data-testid="plan-card">
      <p data-testid="plan-trace" className="flex flex-wrap items-center gap-x-1.5 text-[length:var(--chat-small)] text-[var(--muted-foreground)]">
        {isPending ? <MorphIcon icon={Clock} size={13} className="flex-none text-[var(--amber)]" />
          : <span aria-hidden="true" className="w-3 flex-none text-center leading-none text-[var(--green)]">✓</span>}
        <span>{trace}</span>
        {next && (
          <span data-testid="plan-revised-in" className="rounded-full bg-[var(--secondary)] px-1.5 text-xs">
            {t('plan.revisedIn', { revision: next.revision })}
          </span>
        )}
      </p>
      <p className="flex flex-wrap items-center gap-x-2" data-testid="plan-head">
        <span>{revised ? t('plan.revisedHead', { revision: version.revision }) : t('plan.head')}</span>
        <strong className="font-semibold">{stripCitations(version.title)}</strong>
        {isPending && (
          <span className="rounded-full bg-[var(--amber-soft)] px-2 py-0.5 text-xs" data-testid="plan-status">
            {t(`plan.status.${plan.status}`)}
          </span>
        )}
      </p>
      {version.scope && (!previous || previous.scope !== version.scope) && (
        <p className="text-[length:var(--chat-small)] text-[var(--muted-foreground)]">{t('plan.scope')}: {stripCitations(version.scope)}</p>
      )}
      {revised && (
        <div className="mt-0.5">{changes ? <DiffLine changes={changes} /> : <StoredDiff version={version} />}</div>
      )}

      {mode === 'edit' && isPending && pending ? (
        <div className="mt-3">
          <PlanEditor version={plan.pending!} owner={plan.agent_ref} allowed={pending.allowed_agents} busy={busy}
            onCancel={() => setMode('view')} onSave={(edited) => void decide('approve', { plan: edited })} />
        </div>
      ) : (
        <div className="mt-2 space-y-2">
          <Steps steps={textSteps} owner={plan.agent_ref} numbers={numbers} />
          {showLines && <Lines label={t('plan.assumptions')} items={version.assumptions} />}
          {showLines && <Lines label={t('plan.openQuestions')} items={version.open_questions} />}
        </div>
      )}

      {canDecide && mode === 'view' && (
        <div role="group" aria-label={t('plan.title')} className="mt-3 flex flex-wrap items-center gap-2">
          <p className="w-full text-xs font-semibold text-[var(--amber)]">{t('plan.waitingYou')}</p>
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
        <form className="mt-3 space-y-2" onSubmit={(event) => {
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
          <p className="text-xs text-[var(--muted-foreground)]">{t('plan.rejectHint')}</p>
          {reasonError && <p role="alert" className="text-xs text-[var(--red)]">{t('plan.rejectReasonRequired')}</p>}
          <div className="flex gap-2">
            <button type="submit" className="btn primary !h-7 text-xs" disabled={busy}>{t('plan.sendReject')}</button>
            <button type="button" className="btn ghost !h-7 text-xs" onClick={() => setMode('view')}>{t('plan.cancel')}</button>
          </div>
        </form>
      )}
      {pending && !pending.can_decide && (
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">
          {t('plan.waitingFor', { name: refDisplay(pending.approver_ref).label })}
        </p>
      )}
      {!isPending && version.approval === 'auto' && (
        <p className="mt-2 flex items-center gap-1 text-xs text-[var(--green)]" data-testid="plan-applied">
          <MorphIcon icon={Check} size={12} />{t('plan.appliedAuto')}
        </p>
      )}
      {!isPending && version.approval === 'not_required' && (
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">{t('plan.autoApplied', { revision: version.revision })}</p>
      )}
      {current && !plan.pending && lastDecision && version.approval !== 'auto' && version.approval !== 'not_required' && (
        <p className="mt-2 text-xs text-[var(--muted-foreground)]" data-testid="plan-decided-by">
          {t('plan.decidedBy', { choice: t(`plan.choice.${lastDecision.choice}`), name: refDisplay(lastDecision.actor_ref).label })}
          {lastDecision.edited ? t('plan.decidedEdited') : ''}
          {lastDecision.comment ? ` — ${lastDecision.comment}` : ''}
        </p>
      )}
      {decisionError && <div className="mt-2"><ApiErrorBanner error={decisionError} /></div>}
      {/* Spec 062 §2: khối thẻ bước của bản đã áp dụng, cập nhật tại chỗ (không thu gọn sau câu trả lời cuối). D22: bản
          sửa chỉ có thẻ của bước mới; bước bỏ ở bản sau gạch ngang tại thẻ của bản cũ. */}
      {!isPending && (
        <PlanStepCards plan={plan} runs={runs} viewer={devUser} threads={threads} activeThreadId={activeThreadId}
          onOpen={onOpenThread} cards={numbers || previous ? stepCardsOf(plan, version, changes, numbers) : undefined} />
      )}
    </section>
  );
}

/** Thẻ của một bản (D22): bản đầu — mọi bước của bản; bản sửa — bước chưa có ở bản nào trước. Trạng thái/luồng là của
 * bước cùng `step_id` ở bản hiện hành (hoặc danh sách bước đã bỏ); tên là tên ở bản này. */
function stepCardsOf(plan: PlanView, version: PlanVersionView, changes: Changes | null,
  numbers: Map<string, number> | undefined): StepCardSpec[] {
  const live = new Map([...(plan.approved?.removed_steps ?? []), ...(plan.approved?.steps ?? [])]
    .map((step) => [step.step_id, step]));
  const versions = appliedVersions(plan);
  const active = new Set((plan.approved?.steps ?? []).map((step) => step.step_id));
  const removedIn = (stepId: string): number | null => {
    if (active.has(stepId)) return null;
    let last = -1;
    versions.forEach((item, position) => { if (item.steps.some((step) => step.step_id === stepId)) last = position; });
    return versions[last + 1]?.revision ?? null;
  };
  return (changes ? changes.added : version.steps).map((step) => ({
    step: live.get(step.step_id) ?? step, number: numbers?.get(step.step_id) ?? step.number,
    title: stripCitations(step.title), removed: !active.has(step.step_id), removedIn: removedIn(step.step_id),
  }));
}

/**
 * Tiến độ theo kế hoạch đã duyệt (bảng bên phải): mỗi bước một dòng có số thứ tự, tên, agent, trạng thái.
 * Có `onOpenThread` thì bước đã có luồng (`thread_ids`) thành nút mở luồng đầu tiên của bước; bước chưa có luồng giữ
 * dòng thường.
 */
export function PlanProgress({ plan, onOpenThread }: { plan: PlanView; onOpenThread?: (threadId: string) => void }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const nameOf = (ref: string) => refDisplay(ref).label;
  const version = plan.approved;
  if (!version) return <p className="text-xs text-[var(--muted-foreground)]">{t('plan.noPlanYet')}</p>;
  return (
    <div>
      <p className="mb-2 text-xs font-semibold text-[var(--foreground)]">{stripCitations(version.title)}</p>
      <ol className="space-y-1.5" aria-label={t('plan.progressLabel')}>
        {version.steps.map((step) => {
          const status = step.status ?? 'pending';
          const threadId = onOpenThread ? step.thread_ids?.[0] : undefined;
          const body = (
            <>
              <span className={`mt-0.5 flex h-[17px] w-[17px] flex-none items-center justify-center rounded-full text-[9px] font-semibold ${STEP_CLASS[status]}`}>
                {status === 'done' ? <MorphIcon icon={Check} size={9} /> : step.number}
              </span>
              <div className="min-w-0 flex-1">
                <div className="text-xs leading-4 text-[var(--foreground)]">{stripCitations(step.title)}</div>
                <div className="flex flex-wrap items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
                  <span>{stepAgentLabel(step, plan.agent_ref, nameOf, t)}</span>
                  <StepStatusBadge status={status} />
                </div>
              </div>
            </>
          );
          return (
            <li key={step.step_id} className={threadId ? '' : 'flex items-start gap-2'} data-testid="plan-progress-step"
              aria-current={status === 'in_progress' ? 'step' : undefined}>
              {threadId ? (
                <button type="button" data-testid="plan-progress-step-open" onClick={() => onOpenThread!(threadId)}
                  aria-label={`${t('plan.openStepThread', { number: step.number })}: ${stripCitations(step.title)}`}
                  className="-mx-1.5 flex w-[calc(100%+0.75rem)] items-start gap-2 rounded-md px-1.5 py-1 text-left hover:bg-[var(--secondary)]">
                  {body}
                  <MorphIcon icon={ChevronRight} size={14} className="mt-0.5 flex-none text-[var(--muted-foreground)]" />
                </button>
              ) : body}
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
