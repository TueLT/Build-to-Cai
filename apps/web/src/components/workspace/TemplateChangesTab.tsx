import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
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

const STATUSES: TemplateChangeStatus[] = ['pending', 'approved', 'applied', 'rejected', 'failed', 'expired'];
const STATUS_TONE: Record<TemplateChangeStatus, string> = {
  pending: 'amber', approved: 'blue', applied: 'green', rejected: '', failed: 'red', expired: '',
};

function formatTime(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : '—';
}

/** Duyệt/từ chối qua `POST /approvals/{id}/decisions` như mọi phiếu duyệt trong hội thoại (Spec 058 §4). */
function DecisionForm({ devUser, change, onDecided }: { devUser: string; change: TemplateChangeView; onDecided: () => void }) {
  const { t } = useTranslation();
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [missingComment, setMissingComment] = useState(false);
  const decide = async (choice: 'approve' | 'reject') => {
    if (choice === 'reject' && !comment.trim()) {
      setMissingComment(true);
      return;
    }
    setBusy(true);
    setError(null);
    setMissingComment(false);
    try {
      await postDecision(change.proposal_id, {
        proposal_revision: change.revision, expected_version: change.expected_version, choice,
        comment: comment.trim() || null,
      }, { devUser });
      onDecided();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2 border-t border-[var(--border)] pt-2">
      <label className="flex flex-col gap-1 text-xs">
        {t('admin.changes.comment')}
        <textarea className="h-14 resize-y px-3 py-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] text-xs"
          value={comment} onChange={(event) => setComment(event.target.value)} />
      </label>
      {missingComment && <p className="text-[11px] text-[var(--amber)]" role="note">{t('admin.changes.commentRequired')}</p>}
      <div className="flex gap-2">
        <button type="button" className="btn primary" disabled={busy} onClick={() => void decide('approve')}>
          {busy ? t('admin.changes.deciding') : t('admin.changes.approve')}
        </button>
        <button type="button" className="btn" disabled={busy} onClick={() => void decide('reject')}>
          {t('admin.changes.reject')}
        </button>
      </div>
      {error && <ApiErrorBanner error={error} />}
    </div>
  );
}

function ChangeCard({ devUser, change, onDecided }: { devUser: string; change: TemplateChangeView; onDecided: () => void }) {
  const { t } = useTranslation();
  const result = change.result;
  return (
    <article className="space-y-2 rounded-[var(--radius-md)] border border-[var(--border)] p-3 text-xs" aria-label={change.title}>
      <header className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold text-sm">{change.title}</span>
        <span className={`badge ${STATUS_TONE[change.status]}`}>{t(`admin.changes.status.${change.status}`)}</span>
      </header>
      <p className="text-[11px] text-[var(--muted-foreground)]">
        {t(`admin.changes.operation.${change.operation}`)} · <span className="mono">{change.target}</span> ·{' '}
        {t('admin.changes.baseVersion', { version: change.base_template_version })} · {t('admin.changes.requestedBy')}{' '}
        {change.requester_name ?? change.requester_id} · {formatTime(change.created_at)}
        {change.via_agent_id && <> · {t('admin.changes.viaAgent', { agent: change.via_agent_id })}</>}
      </p>
      {change.summary && (
        <p><span className="font-semibold">{t('admin.changes.reasonLabel')}:</span> {change.summary}</p>
      )}
      <details>
        <summary className="cursor-pointer">{t('admin.changes.body')}</summary>
        <pre className="mono mt-1 max-h-64 overflow-auto whitespace-pre-wrap rounded-[var(--radius-md)] bg-[var(--muted)] p-2 text-[11px]">
          {JSON.stringify(change.body, null, 2)}
        </pre>
      </details>
      {change.decision && (
        <p>
          <span className="font-semibold">{t('admin.changes.decidedBy')}:</span>{' '}
          {t(`admin.changes.choice.${change.decision.choice}`)} · <span className="mono">{change.decision.actor_id}</span> ·{' '}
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
          <p className="text-[11px] text-[var(--muted-foreground)]">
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
      <p className="text-xs text-[var(--muted-foreground)]">{t('admin.changes.note')}</p>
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
