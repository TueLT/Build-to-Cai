import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { uiLocale } from '../../lib/locale';
import {
  ApiError,
  listTemplateChanges,
  postDecision,
  type TemplateChangeStatus,
  type TemplateChangeView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, Skeleton } from '../common/Loading';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import { Modal } from '../common/Modal';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';

const STATUSES: TemplateChangeStatus[] = ['pending', 'approved', 'applied', 'rejected', 'failed', 'expired'];
const STATUS_TONE: Record<TemplateChangeStatus, string> = {
  pending: 'amber', approved: 'blue', applied: 'green', rejected: '', failed: 'red', expired: '',
};

function formatTime(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString(uiLocale(), { dateStyle: 'short', timeStyle: 'short' }) : '—';
}

/** Giá trị một trường cấu hình agent cho người đọc: null nghĩa là "theo model" (mức suy nghĩ) hoặc "trần chung" (budget). */
function formatValue(t: (key: string, options?: Record<string, unknown>) => string, field: string, value: unknown): string {
  if (value === null || value === undefined) {
    if (field === 'reasoning_effort') return t('admin.changes.valueModelDefault');
    if (field.startsWith('budget.')) return t('admin.changes.valueSharedLimit');
    return '—';
  }
  if (field === 'reasoning_effort') return t(`agents.reasoningEfforts.${String(value)}`);
  if (typeof value === 'number') return value.toLocaleString(uiLocale());
  if (Array.isArray(value)) return value.length ? value.map(String).join(', ') : '—';
  const text = typeof value === 'string' ? value : JSON.stringify(value);
  return text.length > 160 ? `${text.slice(0, 160)}…` : text;
}

type DiffLine = { kind: 'same' | 'del' | 'add'; text: string };

/** Diff theo dòng (LCS): đủ cho instructions vài trăm dòng; quá lớn thì coi như thay toàn bộ để không treo trình duyệt. */
function lineDiff(before: string, after: string): DiffLine[] {
  const a = before.split('\n'); const b = after.split('\n');
  if (a.length * b.length > 4_000_000) {
    return [...a.map((text) => ({ kind: 'del' as const, text })), ...b.map((text) => ({ kind: 'add' as const, text }))];
  }
  const lcs = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }
  const out: DiffLine[] = [];
  let i = 0; let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { out.push({ kind: 'same', text: a[i] }); i += 1; j += 1; }
    else if (lcs[i + 1][j] >= lcs[i][j + 1]) { out.push({ kind: 'del', text: a[i] }); i += 1; }
    else { out.push({ kind: 'add', text: b[j] }); j += 1; }
  }
  for (; i < a.length; i += 1) out.push({ kind: 'del', text: a[i] });
  for (; j < b.length; j += 1) out.push({ kind: 'add', text: b[j] });
  return out;
}

const CONTEXT_LINES = 2;

/** Văn bản dài (instructions…): mặc định hiện TOÀN BỘ nội dung (cuộn được) với dòng bị xóa/thêm được tô màu, để admin đọc cả
    ngữ cảnh; nút chuyển sang chỉ chỗ thay đổi (kèm vài dòng ngữ cảnh, đoạn không đổi dài được gập lại). */
function TextDiff({ before, after }: { before: string; after: string }) {
  const { t } = useTranslation();
  const [changesOnly, setChangesOnly] = useState(false);
  const lines = lineDiff(before, after);
  // Mở ticket là thấy ngay chỗ thay đổi đầu tiên (kèm vài dòng ngữ cảnh phía trên), không phải cuộn từ đầu văn bản.
  const scroller = useRef<HTMLDivElement>(null);
  const firstChange = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = scroller.current; const target = firstChange.current;
    if (box && target) box.scrollTop = Math.max(0, target.offsetTop - target.offsetHeight * (CONTEXT_LINES + 1));
  }, [changesOnly, before, after]);
  const firstChangeIndex = lines.findIndex((line) => line.kind !== 'same');
  const near = lines.map((_, index) => !changesOnly || lines.slice(Math.max(0, index - CONTEXT_LINES), index + CONTEXT_LINES + 1)
    .some((line) => line.kind !== 'same'));
  const rows: React.ReactNode[] = [];
  for (let index = 0; index < lines.length; index += 1) {
    if (lines[index].kind === 'same' && !near[index]) {
      let end = index;
      while (end < lines.length && lines[end].kind === 'same' && !near[end]) end += 1;
      rows.push(<div key={`skip-${index}`} className="px-2 py-0.5 italic text-[var(--muted-foreground)]">
        {t('admin.changes.diffUnchanged', { count: end - index })}</div>);
      index = end - 1;
      continue;
    }
    const { kind, text } = lines[index];
    const style = kind === 'add' ? 'bg-[var(--green-soft)] text-[var(--green)]'
      : kind === 'del' ? 'bg-[var(--red-soft)] text-[var(--red)]' : 'text-[var(--muted-foreground)]';
    rows.push(<div key={index} ref={index === firstChangeIndex ? firstChange : undefined}
      className={`whitespace-pre-wrap break-words px-2 py-0.5 ${style}`}>
      <span aria-hidden="true" className="mr-2 select-none">{kind === 'add' ? '+' : kind === 'del' ? '−' : ' '}</span>
      <span className="sr-only">{t(`admin.changes.diffKind.${kind}`)}</span>{text || ' '}
    </div>);
  }
  const added = lines.filter((line) => line.kind === 'add').length;
  const removed = lines.filter((line) => line.kind === 'del').length;
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted-foreground)]">
        <span>{t('admin.changes.diffSummary', { added, removed, total: lines.filter((line) => line.kind !== 'add').length })}</span>
        <button type="button" className="btn ghost small" aria-pressed={changesOnly} onClick={() => setChangesOnly((value) => !value)}>
          {changesOnly ? t('admin.changes.diffShowAll') : t('admin.changes.diffChangesOnly')}
        </button>
      </div>
      <div ref={scroller} tabIndex={0} aria-label={t('admin.changes.diffScrollArea')}
        className="relative max-h-[32rem] overflow-auto rounded border border-[var(--border)] font-mono text-xs leading-relaxed">{rows}</div>
    </div>
  );
}

const isLongText = (value: unknown): value is string => typeof value === 'string' && (value.length > 160 || value.includes('\n'));

export type FieldChange = NonNullable<TemplateChangeView['changes']>[number];

/** Bảng trước/sau của các trường agent bị đổi (Spec 058 §11): lấy từ lúc gửi yêu cầu, hoặc từ form khi người gửi xem lại trước khi gửi. */
export function ChangesTable({ rows }: { rows: FieldChange[] }) {
  const { t, i18n } = useTranslation();
  if (!rows.length) return null;
  const label = (field: string) => i18n.exists(`admin.changes.fields.${field}`) ? t(`admin.changes.fields.${field}`) : field;
  return (
    <div className="overflow-hidden rounded-[var(--radius-md)] border border-[var(--border)]">
      <table className="w-full table-fixed border-collapse text-left text-xs" aria-label={t('admin.changes.diff')}>
        <colgroup><col className="w-[30%]" /><col className="w-[35%]" /><col className="w-[35%]" /></colgroup>
        <thead className="bg-[var(--muted)] text-xs text-[var(--muted-foreground)]">
          <tr><th className="px-3 py-1.5 font-medium">{t('admin.changes.diffField')}</th>
            <th className="px-3 py-1.5 font-medium">{t('admin.changes.diffBefore')}</th>
            <th className="px-3 py-1.5 font-medium">{t('admin.changes.diffAfter')}</th></tr>
        </thead>
        <tbody>
          {rows.map((row) => (isLongText(row.before) || isLongText(row.after)) ? (
            <tr key={row.field} className="border-t border-[var(--border)] align-top">
              <th scope="row" className="px-3 py-2 font-medium">{label(row.field)}</th>
              <td colSpan={2} className="px-3 py-2">
                <TextDiff before={typeof row.before === 'string' ? row.before : ''} after={typeof row.after === 'string' ? row.after : ''} />
              </td>
            </tr>
          ) : (
            <tr key={row.field} className="border-t border-[var(--border)] align-top">
              <th scope="row" className="px-3 py-2 font-medium">{label(row.field)}</th>
              <td className="px-3 py-2 text-[var(--muted-foreground)]">
                <span className="break-words rounded bg-[var(--muted)] px-1.5 py-0.5">{formatValue(t, row.field, row.before)}</span>
              </td>
              <td className="px-3 py-2">
                <span className="break-words rounded bg-[var(--green-soft)] px-1.5 py-0.5 font-semibold text-[var(--green)]">
                  {formatValue(t, row.field, row.after)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Duyệt/từ chối qua `POST /approvals/{id}/decisions` như mọi phiếu duyệt trong hội thoại (Spec 058 §4). Duyệt gửi ngay;
 * Từ chối mở hộp thoại để admin viết lý do (bắt buộc), người gửi đọc được lý do này. */
function DecisionForm({ devUser, change, onDecided }: { devUser: string; change: TemplateChangeView; onDecided: () => void }) {
  const { t } = useTranslation();
  const [comment, setComment] = useState('');
  const [rejecting, setRejecting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const decide = async (choice: 'approve' | 'reject') => {
    setBusy(true);
    setError(null);
    try {
      await postDecision(change.proposal_id, {
        proposal_revision: change.revision, expected_version: change.expected_version, choice,
        comment: choice === 'reject' ? comment.trim() : null,
      }, { devUser });
      setRejecting(false);
      onDecided();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
      setBusy(false);
    }
  };
  const closeReject = () => { if (!busy) setRejecting(false); };
  return (
    <div className="space-y-2">
      <div className="flex gap-2">
        <button type="button" className="btn primary" disabled={busy} onClick={() => void decide('approve')}>
          {busy && !rejecting ? t('admin.changes.deciding') : t('admin.changes.approve')}
        </button>
        <button type="button" className="btn" disabled={busy} onClick={() => setRejecting(true)}>
          {t('admin.changes.reject')}
        </button>
      </div>
      {error && !rejecting && <ApiErrorBanner error={error} />}
      <Modal isOpen={rejecting} onClose={closeReject} size="sm" title={t('admin.changes.rejectTitle')}
        footer={<>
          <button type="button" className="btn ghost" disabled={busy} onClick={closeReject}>{t('admin.changes.rejectCancel')}</button>
          <button type="button" className="btn primary" disabled={busy || !comment.trim()} onClick={() => void decide('reject')}>
            {busy ? t('admin.changes.deciding') : t('admin.changes.rejectConfirm')}
          </button>
        </>}>
        <label className="flex flex-col gap-1 text-xs font-medium">
          <span>{t('admin.changes.rejectReason')} <span aria-hidden="true" className="text-[var(--red)]">*</span></span>
          <textarea autoFocus required aria-required="true" aria-describedby="reject-reason-hint" rows={4} maxLength={2000}
            value={comment} onChange={(event) => setComment(event.target.value)}
            placeholder={t('admin.changes.rejectPlaceholder')}
            className="resize-y px-3 py-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] text-xs font-normal" />
        </label>
        <p id="reject-reason-hint" className={`mt-1 text-xs ${comment.trim() ? 'text-[var(--muted-foreground)]' : 'text-[var(--red)]'}`}
          role={comment.trim() ? undefined : 'note'}>
          {comment.trim() ? t('admin.changes.rejectReasonReady') : t('admin.changes.rejectReasonRequired')}
        </p>
        {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
      </Modal>
    </div>
  );
}

function ChangeCard({ devUser, change, onDecided }: { devUser: string; change: TemplateChangeView; onDecided: () => void }) {
  const { t } = useTranslation();
  // Tiêu đề do platform dựng chứa id (`Sửa cấu hình agent <agent_id>`): đổi id sang tên hiển thị của danh bạ.
  const humanize = useHumanizeRefs();
  const refDisplay = useRefDisplay();
  const title = humanize(change.title);
  const target = refDisplay(change.target).label;
  const result = change.result;
  return (
    <article className="space-y-3 rounded-[var(--radius-md)] border border-[var(--border)] p-4 text-xs" aria-label={title}>
      <header className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-semibold">{title}</span>
        <span className={`badge ${STATUS_TONE[change.status]}`}>{t(`admin.changes.status.${change.status}`)}</span>
      </header>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
        <div><dt className="text-xs text-[var(--muted-foreground)]">{t('admin.changes.infoSender')}</dt>
          <dd className="font-medium">{change.requester_name ?? change.requester_id}</dd></div>
        <div><dt className="text-xs text-[var(--muted-foreground)]">{t('admin.changes.infoTime')}</dt>
          <dd>{formatTime(change.created_at)}</dd></div>
        <div><dt className="text-xs text-[var(--muted-foreground)]">{t('admin.changes.infoTarget')}</dt>
          <dd>{target === change.target ? <span className="mono">{target}</span> : target}</dd></div>
        <div><dt className="text-xs text-[var(--muted-foreground)]">{t('admin.changes.infoBase')}</dt>
          <dd>v{change.base_template_version}</dd></div>
        {change.via_agent_id && (
          <div className="col-span-2 sm:col-span-4"><dt className="text-xs text-[var(--muted-foreground)]">{t('admin.changes.infoVia')}</dt>
            <dd>{t('admin.changes.viaAgent', { agent: refDisplay(change.via_agent_id).label })}</dd></div>
        )}
      </dl>
      <div>
        <p className="text-xs text-[var(--muted-foreground)]">{t('admin.changes.infoReason')}</p>
        {change.summary.trim()
          ? <p className="whitespace-pre-wrap break-words font-medium">{change.summary}</p>
          : <p className="italic text-[var(--muted-foreground)]">{t('admin.changes.noReason')}</p>}
      </div>
      <ChangesTable rows={change.changes ?? []} />
      {!(change.changes ?? []).length && (
        <details className="rounded-[var(--radius-md)] border border-[var(--border)] p-2">
          <summary className="cursor-pointer font-medium">{t('admin.changes.rawBody')}</summary>
          <pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap break-words font-mono text-xs">{JSON.stringify(change.body, null, 2)}</pre>
        </details>
      )}
      {change.decision && (
        <p>
          <span className="font-semibold">{t('admin.changes.decidedBy')}:</span>{' '}
          {t(`admin.changes.choice.${change.decision.choice}`)} · {refDisplay(change.decision.actor_id).label} ·{' '}
          {formatTime(change.decision.created_at)}
          {change.decision.comment && <span className="block text-[var(--muted-foreground)]">“{change.decision.comment}”</span>}
        </p>
      )}
      {result?.template_version != null && change.status === 'applied' && (
        <p className="text-[var(--green)]">{t('admin.changes.applied', { version: result.template_version })}</p>
      )}
      {result?.code && (
        <p className="text-[var(--red)]">{t('admin.changes.failed', { code: result.code, message: result.message ?? '' })}</p>
      )}
      {change.status === 'pending' && (change.can_decide
        ? <DecisionForm devUser={devUser} change={change} onDecided={onDecided} />
        : (
          <p className="text-xs text-[var(--muted-foreground)]">
            {change.requester_id === devUser ? t('admin.changes.ownRequest') : t('admin.changes.noRight')}
          </p>
        ))}
    </article>
  );
}

/** Khung thẻ yêu cầu lúc đang tải: tiêu đề + trạng thái, lưới 4 ô thông tin và dòng lý do như ChangeCard. */
function ChangeCardSkeleton({ rows = 2 }: { rows?: number }) {
  return (
    <div aria-hidden="true" className="space-y-2">
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="space-y-3 rounded-[var(--radius-md)] border border-[var(--border)] p-4">
          <div className="flex items-center justify-between gap-2">
            <Skeleton className="h-4 w-2/5" />
            <Skeleton className="h-5 w-16 rounded-full" />
          </div>
          <div className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
            {Array.from({ length: 4 }, (_, cell) => (
              <div key={cell} className="space-y-1.5"><Skeleton className="h-3 w-1/2" /><Skeleton className="h-3 w-4/5" /></div>
            ))}
          </div>
          <div className="space-y-1.5"><Skeleton className="h-3 w-24" /><Skeleton className="h-3 w-3/5" /></div>
        </div>
      ))}
    </div>
  );
}

/** Tab "Yêu cầu sửa Template" của `/admin/` (Spec 058 §6). */
export function TemplateChangesTab({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<'all' | TemplateChangeStatus>('pending');
  const [decided, setDecided] = useState(false);
  const changes = useApiResource(
    (signal) => listTemplateChanges({ devUser, signal, status: status === 'all' ? undefined : status }),
    [devUser, status], undefined, `admin:template-changes:${devUser}:${status}`,
  );
  const options: DropdownOption<'all' | TemplateChangeStatus>[] = [
    { value: 'all', label: t('admin.all') },
    ...STATUSES.map((value) => ({ value, label: t(`admin.changes.status.${value}`) })),
  ];
  const onDecided = () => {
    setDecided(true);
    changes.reload();
  };
  return (
    <div className="space-y-3">
      <Dropdown options={options} value={status} onChange={setStatus} showCheckmark aria-label={t('admin.changes.statusFilter')} />
      {decided && <p className="text-xs text-[var(--green)]" role="status">{t('admin.changes.decided')}</p>}
      {changes.error && <ApiErrorBanner error={changes.error} onRetry={changes.reload} />}
      {!changes.error && (changes.loading || !changes.data) && <LoadingRegion loading label={t('admin.loading')}
        skeleton={<ChangeCardSkeleton />} />}
      {changes.data && !changes.error && (
        changes.data.items.length === 0
          ? <p className="text-xs text-[var(--muted-foreground)]">{t('admin.changes.empty')}</p>
          : (
            <div className="space-y-2">
              {changes.data.items.map((change) => (
                <ChangeCard key={change.proposal_id} devUser={devUser} change={change} onDecided={onDecided} />
              ))}
            </div>
          )
      )}
    </div>
  );
}
