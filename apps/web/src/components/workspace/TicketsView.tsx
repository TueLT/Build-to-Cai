import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Copy, Plus } from 'lucide';
import { formatDateTime } from '../../lib/locale';
import {
  type ApiError,
  type TicketCommentView,
  type TicketList,
  type TicketStatus,
  type TicketSummaryView,
  type TicketType,
  type TicketView,
  commentTicket,
  createTicket,
  getTicket,
  listTickets,
  setTicketStatus,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { AskAssistantButton } from './adminAssistant';

/** Trễ nhập ở ô tìm kiếm và số ticket hiện mỗi lần (API trả cả danh sách, bước hiện thêm làm ở phía giao diện). */
const QUERY_DELAY_MS = 300;
const PAGE_SIZE = 25;
const STATUSES: TicketStatus[] = ['open', 'in_progress', 'resolved', 'rejected'];
const TYPES: TicketType[] = ['wrong_answer', 'new_capability', 'access', 'data', 'other'];
const STATUS_TONE: Record<TicketStatus, string> = { open: 'amber', in_progress: 'blue', resolved: 'green', rejected: '' };

/** Bộ lọc nhanh theo trạng thái (lọc ở phía giao diện để có số đếm của từng nhóm). "Đang mở" = Mới + Đang xử lý. */
type TicketFilter = 'active' | 'resolved' | 'rejected' | 'all';
const FILTERS: TicketFilter[] = ['active', 'resolved', 'rejected', 'all'];
const matchesFilter = (status: TicketStatus, filter: TicketFilter) => filter === 'all'
  || (filter === 'active' ? status === 'open' || status === 'in_progress' : status === filter);

/** Ticket đang chờ người xử lý trả lời: còn mở và chưa có bình luận nào, hoặc bình luận cuối là của chính người gửi. */
const needsReply = (item: TicketSummaryView) => (item.status === 'open' || item.status === 'in_progress')
  && (!item.last_comment || item.last_comment.author_id === item.created_by);

/** Quyền ở trang Tickets (Spec 065 §7) và số ticket từ `T-n` — ở accessProbes.ts (App dùng mà không tải màn này). */
export { ticketNumber, useTicketAccess } from './accessProbes';

function relativeTime(iso: string, locale: string, justNow: string): string {
  const seconds = Math.round((Date.parse(iso) - Date.now()) / 1000);
  if (Math.abs(seconds) < 60) return justNow;
  const units: [Intl.RelativeTimeFormatUnit, number][] = [['day', 86400], ['hour', 3600], ['minute', 60]];
  const formatter = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' });
  for (const [unit, size] of units) {
    if (Math.abs(seconds) >= size) return formatter.format(Math.round(seconds / size), unit);
  }
  return justNow;
}

/** Dòng "Đổi trạng thái: open → in_progress" do server sinh: thay mã trạng thái bằng nhãn đã dịch. */
const localizeStatusText = (text: string, label: (status: TicketStatus) => string) =>
  text.replace(/(?<![\w])(open|in_progress|resolved|rejected)(?![\w])/g, (code) => label(code as TicketStatus));

function StatusBadge({ status }: { status: TicketStatus }) {
  const { t } = useTranslation();
  return <span className={`badge ${STATUS_TONE[status]}`}>{t(`tickets.statuses.${status}`)}</span>;
}

function Avatar({ name }: { name: string }) {
  return (
    <span aria-hidden="true" className="grid h-8 w-8 flex-none place-items-center rounded-full bg-[var(--secondary)] text-xs font-semibold text-[var(--muted-foreground)]">
      {name.trim().slice(0, 1).toUpperCase() || '?'}
    </span>
  );
}

/** Một mục của dòng thời gian: bình luận có ảnh đại diện; đổi trạng thái và kết quả xử lý là dòng hệ thống (không khung). */
function TimelineItem({ comment }: { comment: TicketCommentView }) {
  const { t } = useTranslation();
  if (comment.kind !== 'comment') {
    return (
      <li data-kind={comment.kind} className="flex items-start gap-3 text-xs text-[var(--muted-foreground)]">
        <span aria-hidden="true" className="mt-1.5 h-2 w-2 flex-none rounded-full bg-[var(--green)]" />
        <span className="min-w-0">
          <span className="whitespace-pre-wrap break-words text-[var(--foreground)]">{comment.kind === 'status' ? localizeStatusText(comment.text, (status) => t(`tickets.statuses.${status}`)) : comment.text}</span>{' '}
          <span>· {comment.author_name}{comment.via_agent_name ? ` ${t('tickets.via', { agent: comment.via_agent_name })}` : ''} · {formatDateTime(comment.created_at)}</span>
        </span>
      </li>
    );
  }
  return (
    <li data-kind={comment.kind} className="flex items-start gap-3">
      <Avatar name={comment.author_name} />
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-baseline gap-x-2 text-xs text-[var(--muted-foreground)]">
          <span className="text-sm font-semibold text-[var(--foreground)]">{comment.author_name}</span>
          {comment.via_agent_name && <span className="badge">{t('tickets.via', { agent: comment.via_agent_name })}</span>}
          <span>{formatDateTime(comment.created_at)}</span>
        </p>
        <p className="mt-0.5 whitespace-pre-wrap break-words text-sm leading-6">{comment.text}</p>
      </div>
    </li>
  );
}

/** Chi tiết ticket: tiêu đề và thao tác nhanh, mô tả, nguồn, dòng thời gian và ô trả lời; người xử lý đổi trạng thái bằng một cú bấm. */
function TicketDetail({ devUser, number, onChanged }: { devUser: string; number: number; onChanged: () => void }) {
  const { t } = useTranslation();
  const ticket = useApiResource((signal) => getTicket(number, { devUser, signal }), [devUser, number]);
  const [text, setText] = useState('');
  const [confirmReject, setConfirmReject] = useState(false);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const view: TicketView | null = ticket.data ?? null;

  const run = async (action: () => Promise<TicketView>) => {
    setBusy(true); setActionError(null);
    try {
      await action();
      ticket.reload(); onChanged();
      return true;
    } catch (cause) { setActionError(cause as ApiError); return false; } finally { setBusy(false); }
  };
  const changeStatus = (next: TicketStatus) => {
    if (!view || next === view.status) return;
    if (next === 'rejected' && !confirmReject) { setConfirmReject(true); return; }
    setConfirmReject(false);
    void run(() => setTicketStatus(number, next, { devUser }));
  };
  const copyRef = async () => {
    if (!view) return;
    try { await navigator.clipboard.writeText(view.ref); setCopied(true); window.setTimeout(() => setCopied(false), 2000); } catch { /* không có quyền clipboard: bỏ qua */ }
  };
  const send = () => {
    if (!text.trim() || busy) return;
    void run(() => commentTicket(number, text.trim(), { devUser })).then((ok) => ok && setText(''));
  };

  if (ticket.error) return <ApiErrorBanner error={ticket.error} onRetry={ticket.reload} />;
  if (!view) return <LoadingRegion loading label={t('tickets.loading')} />;
  const excerpt = view.excerpt;
  return (
    <article className="overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--background)]" aria-label={`${view.ref} ${view.title}`} data-testid="ticket-detail">
      <header className="space-y-3 border-b border-[var(--border)] px-5 py-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h2 className="min-w-0 text-lg font-semibold leading-snug"><span className="mono mr-2 text-[var(--muted-foreground)]">{view.ref}</span>{view.title}</h2>
          {view.can_manage && (
            <div className="flex flex-none flex-wrap items-center gap-2">
              <AskAssistantButton label="assistant.askTicket" prompt={t('assistant.promptTicket', { ref: view.ref })} className="btn small primary" />
              <button type="button" className="btn small flex-none [@media(pointer:coarse)]:!h-11" onClick={() => void copyRef()} title={t('tickets.copyHint')}>
                <MorphIcon icon={Copy} size={14} />{copied ? t('tickets.copied') : t('tickets.copyRef', { ref: view.ref })}
              </button>
            </div>
          )}
        </div>
        <p className="flex flex-wrap items-center gap-2 text-xs">
          <StatusBadge status={view.status} />
          <span className="badge">{t(`tickets.types.${view.type}`)}</span>
          {view.resolved_version != null && <span className="badge green">{t('tickets.resolvedIn', { version: view.resolved_version })}</span>}
          <span className="text-[var(--muted-foreground)]">
            {t('tickets.createdBy', { name: view.created_by_name, time: formatDateTime(view.created_at) })}
            {' · '}{t('tickets.area')}: <span className="mono">{view.area || t('tickets.areaUnknown')}</span>
          </span>
        </p>
        {view.can_manage && (
          <div className="space-y-2">
            <div role="group" aria-label={t('tickets.status')} className="flex flex-wrap items-center gap-1.5">
              <span className="mr-1 text-xs font-medium text-[var(--muted-foreground)]">{t('tickets.status')}</span>
              {STATUSES.map((item) => (
                <button key={item} type="button" aria-pressed={view.status === item} disabled={busy}
                  className={`btn small [@media(pointer:coarse)]:!h-11 ${view.status === item ? 'primary' : ''}`} onClick={() => changeStatus(item)}>
                  {t(`tickets.statuses.${item}`)}
                </button>
              ))}
            </div>
            {confirmReject && (
              <p role="alert" className="flex flex-wrap items-center gap-2 text-xs">
                <span>{t('tickets.confirmReject')}</span>
                <button type="button" className="btn small !text-[var(--red)]" disabled={busy} onClick={() => changeStatus('rejected')}>{t('tickets.confirmRejectYes')}</button>
                <button type="button" className="btn ghost small" onClick={() => setConfirmReject(false)}>{t('tickets.form.cancel')}</button>
              </p>
            )}
            <p className="text-xs text-[var(--muted-foreground)]">{t('tickets.copyHint')}</p>
          </div>
        )}
      </header>
      <div className="space-y-6 px-5 py-5">
        {actionError && <ApiErrorBanner error={actionError} onRetry={() => setActionError(null)} />}
        <section className="space-y-2">
          <h3 className="text-sm font-semibold">{t('tickets.description')}</h3>
          <p className="whitespace-pre-wrap break-words text-sm leading-6">{view.description}</p>
        </section>
        {excerpt && (
          <section className="space-y-2 rounded-lg bg-[var(--secondary)] px-4 py-3 text-sm" data-testid="ticket-excerpt">
            <h3 className="font-semibold">{t('tickets.excerpt')}</h3>
            <p className="text-xs text-[var(--muted-foreground)]">{t('tickets.excerptHint')}</p>
            <p><span className="font-semibold">{t('tickets.question')}:</span> <span className="whitespace-pre-wrap">{excerpt.question}</span></p>
            {excerpt.answer && <p><span className="font-semibold">{t('tickets.answer')}:</span> <span className="whitespace-pre-wrap">{excerpt.answer}</span></p>}
            <p>
              <span className="font-semibold">{t('tickets.toolsRan')}:</span>{' '}
              {(excerpt.tools ?? []).length
                ? (excerpt.tools ?? []).map((tool) => `${tool.tool_id} (${tool.agent_id})`).join(', ')
                : t('tickets.noTools')}
            </p>
            {excerpt.truncated && <p className="text-xs text-[var(--muted-foreground)]">{t('tickets.truncated')}</p>}
            {excerpt.run_id && <p className="mono text-xs text-[var(--muted-foreground)]">{t('tickets.source', { run: excerpt.run_id })}</p>}
          </section>
        )}
        <section className="space-y-3">
          <h3 className="text-sm font-semibold">{t('tickets.comments')}</h3>
          {(view.comments ?? []).length === 0
            ? <p className="text-sm text-[var(--muted-foreground)]">{t('tickets.noComments')}</p>
            : <ul className="space-y-4" aria-label={t('tickets.comments')}>{(view.comments ?? []).map((item) => <TimelineItem key={item.comment_id} comment={item} />)}</ul>}
        </section>
      </div>
      {view.can_comment && (
        <form className="space-y-2 border-t border-[var(--border)] bg-[var(--sidebar)] px-5 py-4" onSubmit={(event) => { event.preventDefault(); send(); }}>
          <label className="block">
            <span className="sr-only">{t('tickets.commentLabel')}</span>
            <textarea className="control w-full !h-auto min-h-20" value={text} disabled={busy} aria-label={t('tickets.commentLabel')}
              placeholder={t('tickets.commentPlaceholder')} onChange={(event) => setText(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); send(); } }} />
          </label>
          <div className="flex items-center justify-between gap-3">
            <span className="text-xs text-[var(--muted-foreground)]">{t('tickets.composerHint')}</span>
            <button type="submit" className="btn primary [@media(pointer:coarse)]:!h-11" disabled={busy || !text.trim()}>{t('tickets.send')}</button>
          </div>
        </form>
      )}
    </article>
  );
}

function CreateTicketModal({ devUser, areaOptions, onClose, onCreated }: {
  devUser: string; areaOptions: TicketList['area_options']; onClose: () => void; onCreated: (ticket: TicketView) => void;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState({ title: '', type: 'other' as TicketType, area: '', description: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const valid = draft.title.trim() && draft.description.trim();
  const submit = async () => {
    setBusy(true); setError(null);
    try {
      onCreated(await createTicket({ title: draft.title.trim(), type: draft.type, description: draft.description.trim(),
        area: draft.area || null }, { devUser }));
    } catch (cause) { setError(cause as ApiError); } finally { setBusy(false); }
  };
  return (
    <Modal isOpen onClose={onClose} title={t('tickets.form.heading')} size="md" footer={
      <div className="flex justify-end gap-2">
        <button type="button" className="btn ghost" onClick={onClose}>{t('tickets.form.cancel')}</button>
        <button type="button" className="btn primary" disabled={busy || !valid} onClick={() => void submit()}>{t('tickets.form.submit')}</button>
      </div>}>
      <fieldset disabled={busy} className="min-w-0 space-y-3 text-xs">
        {error && <ApiErrorBanner error={error} onRetry={() => setError(null)} />}
        <label className="block space-y-1"><span>{t('tickets.form.title')}</span>
          <input className="control w-full" maxLength={120} value={draft.title}
            onChange={(event) => setDraft({ ...draft, title: event.target.value })} /></label>
        <label className="block space-y-1"><span>{t('tickets.form.type')}</span>
          <select className="control w-full" value={draft.type} onChange={(event) => setDraft({ ...draft, type: event.target.value as TicketType })}>
            {TYPES.map((item) => <option key={item} value={item}>{t(`tickets.types.${item}`)}</option>)}
          </select></label>
        <label className="block space-y-1"><span>{t('tickets.form.area')}</span>
          <select className="control w-full" value={draft.area} onChange={(event) => setDraft({ ...draft, area: event.target.value })}>
            <option value="">{t('tickets.areaNone')}</option>
            <option value="unknown">{t('tickets.areaUnknown')}</option>
            {(areaOptions ?? []).map((item) => <option key={item.area} value={item.area}>{item.label} ({item.area})</option>)}
          </select></label>
        <label className="block space-y-1"><span>{t('tickets.form.description')}</span>
          <textarea className="control w-full !h-auto min-h-28" maxLength={8000} value={draft.description}
            placeholder={t('tickets.form.descriptionHint')}
            onChange={(event) => setDraft({ ...draft, description: event.target.value })} /></label>
      </fieldset>
    </Modal>
  );
}

/**
 * Trang Tickets (Spec 065 §7): hộp thư ticket — tab trạng thái có số đếm, danh sách (`T-n`, tiêu đề, bình luận cuối, đang chờ trả
 * lời) và chi tiết ticket đang chọn (`/tickets/:number`). Người gửi thấy ticket của mình, `ticket.manage` thấy mọi ticket. Màn hẹp:
 * chi tiết thay danh sách, có nút quay lại. Chưa có người xử lý/hạn/độ khẩn (spec: bare-bones).
 */
export function TicketsView({ devUser, selected, onSelect }: {
  devUser: string; selected: number | null; onSelect: (number: number | null) => void;
}) {
  const { t, i18n } = useTranslation();
  const [filter, setFilter] = useState<TicketFilter>('active');
  // Ô tìm kiếm có trễ nhập: gửi yêu cầu khi người dùng ngừng gõ, không gửi mỗi ký tự.
  const [queryInput, setQueryInput] = useState('');
  const [query, setQuery] = useState('');
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(queryInput), QUERY_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [queryInput]);
  const [shown, setShown] = useState(PAGE_SIZE);
  useEffect(() => { setShown(PAGE_SIZE); }, [filter, query]);
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState('');
  const list = useApiResource((signal) => listTickets({ devUser, signal, q: query.trim() || undefined }),
    [devUser, query], undefined, `tickets:list:${devUser}:${query.trim()}`);
  const data = list.data;
  const all = useMemo(() => data?.items ?? [], [data]);
  const counts = useMemo(() => Object.fromEntries(FILTERS.map((item) => [item, all.filter((ticket) => matchesFilter(ticket.status, item)).length])) as Record<TicketFilter, number>, [all]);
  const items = all.filter((ticket) => matchesFilter(ticket.status, filter));
  const waiting = all.filter(needsReply).length;
  const listVisible = selected == null;
  return (
    <section className="space-y-4" aria-label={t('tickets.title')}>
      <h2 className="sr-only">{t('tickets.title')}</h2>
      <div className={`flex-wrap items-center gap-3 ${listVisible ? 'flex' : 'hidden lg:flex'}`}>
        <div role="group" aria-label={t('tickets.filtersLabel')} className="flex flex-wrap items-center gap-1">
          {FILTERS.map((item) => (
            <button key={item} type="button" aria-pressed={filter === item} onClick={() => setFilter(item)}
              className={`rounded-md px-3 py-1.5 text-sm [@media(pointer:coarse)]:min-h-11 ${filter === item ? 'bg-[var(--sidebar-accent)] font-medium text-[var(--foreground)]' : 'text-[var(--muted-foreground)] hover:text-[var(--foreground)]'}`}>
              {t(`tickets.filters.${item}`)} <span className="tabular-nums text-[var(--muted-foreground)]">{counts[item]}</span>
            </button>
          ))}
        </div>
        <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2 sm:flex-none">
          <input className="control min-w-0 flex-1 sm:w-64 sm:flex-none" type="search" aria-label={t('tickets.search')} placeholder={t('tickets.searchPlaceholder')}
            value={queryInput} onChange={(event) => setQueryInput(event.target.value)} />
          {data?.can_create && (
            <button type="button" className="btn primary flex-none [@media(pointer:coarse)]:!h-11" onClick={() => { setCreating(true); setNotice(''); }}>
              <MorphIcon icon={Plus} size={14} />{t('tickets.create')}
            </button>
          )}
        </div>
      </div>
      {notice && <p role="status" className="text-xs text-[var(--green)]">{notice}</p>}
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(300px,400px)_minmax(0,1fr)]">
        <div className={`min-w-0 flex-col gap-3 ${listVisible ? 'flex' : 'hidden lg:flex'}`}>
          <h3 className="sr-only">{t('tickets.list')}</h3>
          {list.error && <ApiErrorBanner error={list.error} onRetry={list.reload} />}
          {!data && !list.error && <LoadingRegion loading label={t('tickets.loading')} />}
          {data && items.length === 0 && (
            all.length === 0 && !query ? (
              <div className="space-y-2 rounded-xl border border-dashed border-[var(--border)] px-5 py-6 text-sm text-[var(--muted-foreground)]">
                <p>{t('tickets.empty')}</p>
                {data.can_create && <p className="text-xs">{t('tickets.emptyHint')}</p>}
                {data.can_create && (
                  <button type="button" className="btn small [@media(pointer:coarse)]:!h-11" onClick={() => { setCreating(true); setNotice(''); }}>
                    <MorphIcon icon={Plus} size={14} />{t('tickets.create')}
                  </button>
                )}
              </div>
            ) : <p className="px-1 text-sm text-[var(--muted-foreground)]">{t('tickets.emptyFiltered')}</p>
          )}
          {items.length > 0 && (
            <ul className="divide-y divide-[var(--border)] overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--background)]" aria-label={t('tickets.list')}>
              {items.slice(0, shown).map((item) => (
                <li key={item.ticket_id}>
                  <button type="button" onClick={() => onSelect(item.number)} aria-current={item.number === selected || undefined}
                    className={`block w-full px-4 py-3 text-left [@media(pointer:coarse)]:min-h-11 ${item.number === selected ? 'bg-[var(--sidebar-accent)]' : 'hover:bg-[var(--sidebar)]'}`}>
                    <span className="flex items-start justify-between gap-3">
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium"><span className="mono mr-1.5 text-xs text-[var(--muted-foreground)]">{item.ref}</span>{item.title}</span>
                        {item.last_comment?.kind === 'comment' && (
                          <span className="mt-0.5 block truncate text-[13px] text-[var(--muted-foreground)]">
                            {item.last_comment.author_name}: {item.last_comment.text}
                          </span>
                        )}
                      </span>
                      <span className="flex-none text-xs text-[var(--muted-foreground)]" title={formatDateTime(item.updated_at)}>{relativeTime(item.updated_at, i18n.language, t('tickets.justNow'))}</span>
                    </span>
                    <span className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--muted-foreground)]">
                      <StatusBadge status={item.status} />
                      {data?.can_manage && needsReply(item) && <span className="badge amber">{t('tickets.needsReply')}</span>}
                      <span>{t(`tickets.types.${item.type}`)}</span>
                      {data?.can_manage && <span>{item.created_by_name}</span>}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {items.length > shown && (
            <button type="button" className="btn w-full [@media(pointer:coarse)]:!h-11" onClick={() => setShown((count) => count + PAGE_SIZE)}>
              {t('tickets.showMore', { shown: Math.min(shown, items.length), total: items.length })}
            </button>
          )}
        </div>
        <div className={`min-w-0 ${selected == null ? 'hidden lg:block' : ''}`}>
          {selected != null ? (
            <div className="flex flex-col gap-3">
              {/* Màn hẹp: chi tiết thay danh sách, có nút quay lại (từ lg trở lên hai cột cùng hiện). */}
              <button type="button" className="btn ghost small -ml-2 lg:hidden [@media(pointer:coarse)]:!h-11" onClick={() => onSelect(null)}>
                ← {t('tickets.backToList')}
              </button>
              <TicketDetail key={selected} devUser={devUser} number={selected} onChanged={list.reload} />
            </div>
          ) : (
            <div className="space-y-2 rounded-xl border border-dashed border-[var(--border)] px-6 py-10 text-sm text-[var(--muted-foreground)]">
              {data?.can_manage && (
                <p className="text-[var(--foreground)]">
                  {counts.active === 0 ? t('tickets.summaryNone') : t('tickets.summaryOpen', { open: counts.active, waiting })}
                </p>
              )}
              <p>{t('tickets.select')}</p>
              <p className="text-xs">{data?.can_manage ? t('tickets.introManage') : t('tickets.intro')}</p>
            </div>
          )}
        </div>
      </div>
      {creating && data && (
        <CreateTicketModal devUser={devUser} areaOptions={data.area_options} onClose={() => setCreating(false)}
          onCreated={(ticket) => {
            setCreating(false); setNotice(t('tickets.form.created', { ref: ticket.ref })); list.reload(); onSelect(ticket.number);
          }} />
      )}
    </section>
  );
}
