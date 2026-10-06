import React, { useState } from 'react';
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
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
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

/** Bảng trước/sau của các trường agent bị đổi (Spec 058 §11), lấy từ lúc gửi yêu cầu. */
export function ChangesTable({ change }: { change: TemplateChangeView }) {
  const { t, i18n } = useTranslation();
  const rows = change.changes ?? [];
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
          {rows.map((row) => (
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
          {t('admin.changes.rejectReason')}
          <textarea autoFocus rows={4} maxLength={2000} value={comment} onChange={(event) => setComment(event.target.value)}
            placeholder={t('admin.changes.rejectPlaceholder')}
            className="resize-y px-3 py-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] text-xs font-normal" />
        </label>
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
      <ChangesTable change={change} />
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
      {!changes.error && (changes.loading || !changes.data) && <ApiLoading label={t('admin.loading')} />}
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
