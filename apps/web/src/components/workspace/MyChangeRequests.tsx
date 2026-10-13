import { useEffect, useState } from 'react';
import { isPageHidden } from '../../lib/pageVisibility';
import { useTranslation } from 'react-i18next';
import { formatDateTime } from '../../lib/locale';
import { dismissTemplateChange, listTemplateChanges, restoreTemplateChange, type ApiError, type TemplateChangeReceipt, type TemplateChangeStatus, type TemplateChangeView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ChevronDown, ChevronRight, CircleCheck, CircleX, Clock, TriangleAlert } from 'lucide';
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
 * Tự đọc lại định kỳ khi còn yêu cầu đang mở. Nằm trong tab "Yêu cầu của tôi" của màn Agent; yêu cầu đã áp/hết hạn hiện một
 * dòng (bấm để mở chi tiết), và ẩn được khỏi danh sách (chỉ phía người gửi, admin vẫn thấy).
 */
export function MyChangeRequests({ devUser, reloadKey }: { devUser: string; reloadKey: number }) {
  const { t } = useTranslation();
  const humanize = useHumanizeRefs();
  const refDisplay = useRefDisplay();
  const list = useApiResource((signal) => listTemplateChanges({ devUser, signal }), [devUser, reloadKey],
    undefined, `template-changes:mine:${devUser}`);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [showHidden, setShowHidden] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const mine = (list.data?.items ?? []).filter((change) => change.requester_id === devUser);
  const open = mine.some((change) => OPEN.includes(change.status));
  const { reload } = list;
  useEffect(() => {
    if (!open) return undefined;
    // Tab trình duyệt ẩn: bỏ lượt đọc lại (không ai xem).
    const timer = window.setInterval(() => { if (!isPageHidden()) reload(); }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [open, reload]);

  if (list.error) return <ApiErrorBanner error={list.error} onRetry={list.reload} />;
  if (!list.data) return null;
  // Spec 058 §12: tab hiện cho mọi người có `template.propose`; chưa gửi lần nào thì nói cách gửi thay vì để trống.
  if (!mine.length) {
    return <section aria-label={t('myRequests.title')}><p className="text-xs text-[var(--muted-foreground)]">{t('myRequests.empty')}</p></section>;
  }

  const hidden = mine.filter((change) => change.dismissed);
  const shown = mine.filter((change) => !change.dismissed || showHidden);
  const toggleOne = (id: string) => setExpanded((prev) => {
    const next = new Set(prev);
    if (!next.delete(id)) next.add(id);
    return next;
  });
  const setDismissed = async (change: TemplateChangeView, dismissed: boolean) => {
    setActionError(null);
    try {
      await (dismissed ? dismissTemplateChange : restoreTemplateChange)(change.proposal_id, { devUser });
      reload();
    } catch (error) { setActionError(error as ApiError); }
  };

  return (
    <section className="space-y-2" aria-label={t('myRequests.title')}>
      {actionError && <ApiErrorBanner error={actionError} onRetry={() => setActionError(null)} />}
      {(
        <>
          {!shown.length && <p className="text-xs text-[var(--muted-foreground)]">{t('myRequests.allHidden')}</p>}
          <ul className="max-h-72 space-y-2 overflow-y-auto">
            {shown.map((change) => {
              const look = LOOK[change.status];
              const name = (ref: string) => refDisplay(ref).label;
              const finished = !OPEN.includes(change.status);
              // Đang chờ và bị từ chối/lỗi (có ghi chú hoặc việc cần làm) mở sẵn; đã áp/hết hạn gọn một dòng. Bấm tiêu đề để đảo.
              const attention = !finished || change.status === 'rejected' || change.status === 'failed';
              const isOpen = attention !== expanded.has(change.proposal_id);
              return (
                <li key={change.proposal_id} data-status={change.status} data-dismissed={change.dismissed || undefined}
                  className={`space-y-1.5 rounded-[var(--radius-md)] border border-l-4 border-[var(--border)] p-3 text-xs ${look.card} ${change.dismissed ? 'opacity-60' : ''}`}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    {finished ? (
                      <button type="button" onClick={() => toggleOne(change.proposal_id)} aria-expanded={isOpen}
                        title={t('myRequests.details')} className="flex min-w-0 items-center gap-1.5 text-left">
                        <MorphIcon icon={isOpen ? ChevronDown : ChevronRight} size={14} className="shrink-0" />
                        <span className="truncate font-semibold text-sm">{humanize(change.title)}</span>
                      </button>
                    ) : <span className="font-semibold text-sm">{humanize(change.title)}</span>}
                    <span className="flex items-center gap-2">
                      <span className={`badge ${TONE[change.status]}`}>{t(`admin.changes.status.${change.status}`)}</span>
                      {finished && (
                        <button type="button" className="btn ghost small" title={t('myRequests.dismissHint')}
                          onClick={() => setDismissed(change, !change.dismissed)}>
                          {change.dismissed ? t('myRequests.restore') : t('myRequests.dismiss')}
                        </button>
                      )}
                    </span>
                  </div>
                  {!isOpen && <p className="text-[var(--muted-foreground)]">{formatDateTime(change.created_at)}</p>}
                  {isOpen && (
                    <>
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
                        <details><summary className="cursor-pointer">{t('myRequests.changes')}</summary><ChangesTable rows={change.changes ?? []} /></details>
                      )}
                    </>
                  )}
                </li>
              );
            })}
          </ul>
          {hidden.length > 0 && (
            <button type="button" className="btn ghost small" onClick={() => setShowHidden((value) => !value)}>
              {t(showHidden ? 'myRequests.hideDismissed' : 'myRequests.showDismissed', { count: hidden.length })}
            </button>
          )}
        </>
      )}
    </section>
  );
}
