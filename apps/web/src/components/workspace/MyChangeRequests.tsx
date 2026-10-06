import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { formatDateTime } from '../../lib/locale';
import { listTemplateChanges, type TemplateChangeReceipt, type TemplateChangeStatus, type TemplateChangeView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { CircleCheck, CircleX, Clock, TriangleAlert } from 'lucide';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { MorphIcon } from '../common/MorphIcon';
import { ChangesTable } from './TemplateChangesTab';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';

/** Câu xác nhận sau khi gửi yêu cầu: nói rõ đã chuyển cho ai duyệt (Spec 058 §12). */
export function sentNotice(t: (key: string, options?: Record<string, unknown>) => string, receipt: Pick<TemplateChangeReceipt, 'approvers'> | undefined): string {
  const names = (receipt?.approvers ?? []).map((approver) => `${approver.display_name} (${approver.principal_id})`);
  return names.length ? t('agents.requestSentTo', { names: names.join(', ') }) : t('agents.requestSent');
}

const TONE: Record<TemplateChangeStatus, string> = {
  pending: 'amber', approved: 'blue', applied: 'green', rejected: 'red', failed: 'red', expired: '',
};
/** Kết quả phải nhìn là biết ngay (được duyệt hay bị từ chối): viền trái + nền + icon theo trạng thái, không chỉ một huy hiệu nhỏ. */
const LOOK: Record<TemplateChangeStatus, { card: string; text: string; icon: typeof Clock }> = {
  pending: { card: 'border-l-[var(--amber)] bg-[var(--amber-soft)]', text: 'text-[var(--foreground)]', icon: Clock },
  approved: { card: 'border-l-[var(--blue)] bg-[var(--blue-soft)]', text: 'text-[var(--blue)]', icon: Clock },
  applied: { card: 'border-l-[var(--green)] bg-[var(--green-soft)]', text: 'text-[var(--green)]', icon: CircleCheck },
  rejected: { card: 'border-l-[var(--red)] bg-[var(--red-soft)]', text: 'text-[var(--red)]', icon: CircleX },
  failed: { card: 'border-l-[var(--red)] bg-[var(--red-soft)]', text: 'text-[var(--red)]', icon: TriangleAlert },
  expired: { card: 'border-l-[var(--border)]', text: 'text-[var(--muted-foreground)]', icon: Clock },
};
const OPEN: TemplateChangeStatus[] = ['pending', 'approved'];
const REFRESH_MS = 10_000;

function detail(t: (key: string, options?: Record<string, unknown>) => string, change: TemplateChangeView,
  nameOf: (ref: string) => string): string {
  const names = (change.approvers ?? []).map((approver) => approver.display_name).join(', ');
  switch (change.status) {
    case 'pending': return names ? t('myRequests.waitingFor', { names }) : t('myRequests.waiting');
    case 'approved': return t('myRequests.approved', { by: change.decision ? nameOf(change.decision.actor_id) : '' });
    case 'applied': return t('myRequests.applied', { version: change.result?.template_version ?? '' });
    case 'rejected': return t('myRequests.rejected', { by: change.decision ? nameOf(change.decision.actor_id) : '' });
    case 'failed': return t('myRequests.failed', { message: change.result?.message ?? change.result?.code ?? '' });
    default: return t('myRequests.expired');
  }
}

/**
 * Yêu cầu sửa Template do chính người dùng gửi, kèm trạng thái (Spec 058 §12): người gửi không có `admin.view` nên không
 * vào được tab duyệt, đây là chỗ duy nhất họ thấy yêu cầu đang chờ ai, đã duyệt hay bị từ chối kèm ghi chú.
 * Tự đọc lại định kỳ khi còn yêu cầu đang mở.
 */
export function MyChangeRequests({ devUser, reloadKey }: { devUser: string; reloadKey: number }) {
  const { t } = useTranslation();
  const humanize = useHumanizeRefs();
  const refDisplay = useRefDisplay();
  const list = useApiResource((signal) => listTemplateChanges({ devUser, signal }), [devUser, reloadKey],
    undefined, `template-changes:mine:${devUser}`);
  const mine = (list.data?.items ?? []).filter((change) => change.requester_id === devUser);
  const open = mine.some((change) => OPEN.includes(change.status));
  const { reload } = list;
  useEffect(() => {
    if (!open) return undefined;
    const timer = window.setInterval(reload, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [open, reload]);

  if (list.error) return <ApiErrorBanner error={list.error} onRetry={list.reload} />;
  if (!mine.length) return null;
  return (
    <section className="space-y-2" aria-label={t('myRequests.title')}>
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
          {t('myRequests.title')} <span className="font-normal">({mine.length})</span>
        </h2>
        <button type="button" className="btn ghost small" onClick={list.reload}>{t('myRequests.refresh')}</button>
      </div>
      <ul className="max-h-72 space-y-2 overflow-y-auto">
        {mine.map((change) => {
          const look = LOOK[change.status];
          const name = (ref: string) => refDisplay(ref).label;
          return (
            <li key={change.proposal_id} data-status={change.status}
              className={`space-y-1.5 rounded-[var(--radius-md)] border border-l-4 border-[var(--border)] p-3 text-xs ${look.card}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-sm">{humanize(change.title)}</span>
                <span className={`badge ${TONE[change.status]}`}>{t(`admin.changes.status.${change.status}`)}</span>
              </div>
              <p className={`flex items-start gap-1.5 text-sm font-semibold ${look.text}`}>
                <MorphIcon icon={look.icon} size={16} className="mt-0.5 shrink-0" />
                <span>{detail(t, change, name)}</span>
              </p>
              <p className="text-[var(--muted-foreground)]">{formatDateTime(change.created_at)}</p>
              {change.summary && <p><span className="font-semibold">{t('admin.changes.reasonLabel')}:</span> {change.summary}</p>}
              {change.decision?.comment && (
                <p className="rounded border border-[var(--border)] bg-[var(--background)] px-2 py-1.5">
                  <span className="font-semibold">{t('myRequests.adminNote')}:</span> “{change.decision.comment}”
                </p>
              )}
              {(change.changes ?? []).length > 0 && (
                <details><summary className="cursor-pointer">{t('myRequests.changes')}</summary><ChangesTable change={change} /></details>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
