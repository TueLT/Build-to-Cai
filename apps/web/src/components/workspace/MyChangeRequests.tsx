import { useEffect, useState } from 'react';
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

const COLLAPSE_KEY = 'cai:my-requests:collapsed';
function readCollapsed(): boolean | null {
  try {
    const stored = window.localStorage.getItem(COLLAPSE_KEY);
    return stored === null ? null : stored === '1';
  } catch { return null; }
}
function writeCollapsed(collapsed: boolean): void {
  try { window.localStorage.setItem(COLLAPSE_KEY, collapsed ? '1' : '0'); } catch { /* storage bị chặn: chỉ đổi trong phiên này */ }
}

const seenKey = (devUser: string) => `cai:my-requests:seen:${devUser}`;
function readSeen(devUser: string): string | null {
  try { return window.localStorage.getItem(seenKey(devUser)); } catch { return null; }
}
function writeSeen(devUser: string, at: string): void {
  try { window.localStorage.setItem(seenKey(devUser), at); } catch { /* storage bị chặn: chấm đỏ hiện lại lần sau */ }
}

/**
 * Yêu cầu sửa Template do chính người dùng gửi, kèm trạng thái (Spec 058 §12): người gửi không có `admin.view` nên không
 * vào được tab duyệt, đây là chỗ duy nhất họ thấy yêu cầu đang chờ ai, đã duyệt hay bị từ chối kèm ghi chú.
 * Tự đọc lại định kỳ khi còn yêu cầu đang mở. Khối thu gọn được (mặc định mở khi còn yêu cầu đang chờ, gọn khi đã xong hết);
 * yêu cầu đã áp/hết hạn hiện một dòng (bấm để mở chi tiết), và ẩn được khỏi danh sách (chỉ phía người gửi, admin vẫn thấy).
 */
export function MyChangeRequests({ devUser, reloadKey }: { devUser: string; reloadKey: number }) {
  const { t } = useTranslation();
  const humanize = useHumanizeRefs();
  const refDisplay = useRefDisplay();
  const list = useApiResource((signal) => listTemplateChanges({ devUser, signal }), [devUser, reloadKey],
    undefined, `template-changes:mine:${devUser}`);
  const [pref, setPref] = useState<boolean | null>(readCollapsed);
  const [seen, setSeen] = useState<string | null>(() => readSeen(devUser));
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [showHidden, setShowHidden] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const mine = (list.data?.items ?? []).filter((change) => change.requester_id === devUser);
  const open = mine.some((change) => OPEN.includes(change.status));
  const { reload } = list;
  useEffect(() => {
    if (!open) return undefined;
    const timer = window.setInterval(reload, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [open, reload]);

  // Kết quả mới (đã xử lý sau lần cuối người dùng mở khối) hiện chấm đỏ; mở khối là đã xem. Lần đầu chưa có mốc thì lấy
  // mốc hiện tại để không báo ticket cũ.
  const stamp = (value: string) => Date.parse(value);
  const finished = mine.filter((change) => !OPEN.includes(change.status) && !change.dismissed);
  const latestFinished = finished.reduce<string | null>((latest, change) =>
    latest === null || stamp(change.updated_at) > stamp(latest) ? change.updated_at : latest, null);
  const unseenCount = seen === null ? 0 : finished.filter((change) => stamp(change.updated_at) > stamp(seen)).length;
  const blockOpen = (pref ?? !mine.some((change) => OPEN.includes(change.status) && !change.dismissed)) === false;
  useEffect(() => {
    if (!latestFinished) return;
    if (seen === null || (blockOpen && stamp(latestFinished) > stamp(seen))) {
      writeSeen(devUser, latestFinished);
      setSeen(latestFinished);
    }
  }, [devUser, latestFinished, seen, blockOpen]);

  if (list.error) return <ApiErrorBanner error={list.error} onRetry={list.reload} />;
  if (!mine.length) return null;

  const hidden = mine.filter((change) => change.dismissed);
  const shown = mine.filter((change) => !change.dismissed || showHidden);
  const openCount = mine.filter((change) => OPEN.includes(change.status) && !change.dismissed).length;
  // Chưa chọn thì tự quyết: còn yêu cầu đang chờ thì mở để thấy kết quả, xong hết thì gọn.
  const collapsed = pref ?? openCount === 0;
  const toggle = () => { writeCollapsed(!collapsed); setPref(!collapsed); };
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
      <div className="flex items-center justify-between gap-2">
        <button type="button" onClick={toggle} aria-expanded={!collapsed}
          aria-label={collapsed ? t('myRequests.expand') : t('myRequests.collapse')}
          className={`flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-semibold uppercase tracking-wide ${
            unseenCount > 0 ? 'border-[var(--red)] bg-[var(--red-soft)] text-[var(--red)]'
              : openCount > 0 ? 'border-[var(--amber)] bg-[var(--amber-soft)] text-[var(--foreground)]'
                : 'border-[var(--border)] text-[var(--muted-foreground)]'}`}>
          <MorphIcon icon={collapsed ? ChevronRight : ChevronDown} size={14} />
          <span>{t('myRequests.title')} <span className="font-normal">({mine.length - hidden.length})</span></span>
          {unseenCount > 0 && (
            <span data-testid="my-requests-new" aria-label={t('myRequests.newResults', { count: unseenCount })}
              className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-[var(--red)] px-1.5 text-[11px] font-bold leading-none text-white">
              {unseenCount}
            </span>
          )}
          {openCount > 0 && <span className="badge amber normal-case">{t('myRequests.open', { count: openCount })}</span>}
        </button>
        {!collapsed && <button type="button" className="btn ghost small" onClick={list.reload}>{t('myRequests.refresh')}</button>}
      </div>
      {actionError && <ApiErrorBanner error={actionError} onRetry={() => setActionError(null)} />}
      {!collapsed && (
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
                        <details><summary className="cursor-pointer">{t('myRequests.changes')}</summary><ChangesTable change={change} /></details>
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
