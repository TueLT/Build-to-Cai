import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Plus, Search } from 'lucide';
import { formatDateTime } from '../../lib/locale';
import {
  type ApiError,
  type TicketCommentView,
  type TicketList,
  type TicketStatus,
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
import { Dropdown } from '../common/Dropdown';
import { LoadingRegion } from '../common/Loading';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { previewText } from './displayText';

const STATUSES: TicketStatus[] = ['open', 'in_progress', 'resolved', 'rejected'];
const TYPES: TicketType[] = ['wrong_answer', 'new_capability', 'access', 'data', 'other'];
const STATUS_TONE: Record<TicketStatus, string> = { open: 'amber', in_progress: 'info', resolved: 'green', rejected: '' };
const FIELD_LABEL = 'block text-xs font-medium text-[var(--muted-foreground)]';

/** Quyền ở trang Tickets (Spec 065 §7) và số ticket từ `T-n` — ở accessProbes.ts (App dùng mà không tải màn này). */
export { ticketNumber, useTicketAccess } from './accessProbes';

function StatusBadge({ status }: { status: TicketStatus }) {
  const { t } = useTranslation();
  return <span className={`badge ${STATUS_TONE[status]}`} data-status={status}>{t(`tickets.statuses.${status}`)}</span>;
}

function CommentLine({ comment }: { comment: TicketCommentView }) {
  const { t } = useTranslation();
  const system = comment.kind !== 'comment';
  return (
    <li className={`rounded-[var(--radius-md)] border border-[var(--border)] px-3 py-2 ${system ? 'bg-[var(--secondary)] text-[var(--muted-foreground)]' : ''}`}
      data-kind={comment.kind}>
      <p className="flex flex-wrap items-baseline gap-x-2 text-[11px] text-[var(--muted-foreground)]">
        <span className="font-semibold text-[var(--foreground)]">{comment.author_name}</span>
        {comment.via_agent_name && <span>{t('tickets.via', { agent: comment.via_agent_name })}</span>}
        <span>{formatDateTime(comment.created_at)}</span>
      </p>
      <p className="whitespace-pre-wrap break-words text-xs">{comment.text}</p>
    </li>
  );
}

/** Chi tiết ticket: mô tả, khu vực, trích đoạn, luồng bình luận + ô bình luận; người xử lý đổi được trạng thái. */
function TicketDetail({ devUser, number, onChanged }: { devUser: string; number: number; onChanged: () => void }) {
  const { t } = useTranslation();
  const ticket = useApiResource((signal) => getTicket(number, { devUser, signal }), [devUser, number]);
  const [text, setText] = useState('');
  const [status, setStatus] = useState<TicketStatus | ''>('');
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const view: TicketView | null = ticket.data ?? null;
  const statusOptions = STATUSES.map((item) => ({ value: item, label: t(`tickets.statuses.${item}`) }));

  const run = async (action: () => Promise<TicketView>) => {
    setBusy(true); setActionError(null);
    try {
      await action();
      ticket.reload(); onChanged();
      return true;
    } catch (cause) { setActionError(cause as ApiError); return false; } finally { setBusy(false); }
  };

  if (ticket.error) return <ApiErrorBanner error={ticket.error} onRetry={ticket.reload} />;
  if (!view) return <LoadingRegion loading label={t('tickets.loading')} />;
  const excerpt = view.excerpt;
  return (
    <article className="space-y-4 text-xs" aria-label={view.title} data-testid="ticket-detail">
      <header className="space-y-1.5">
        <h2 className="text-base font-semibold">{view.title}</h2>
        <p className="flex flex-wrap items-center gap-2">
          <StatusBadge status={view.status} />
          <span className="badge">{t(`tickets.types.${view.type}`)}</span>
          {view.resolved_version != null && (
            <span className="badge green">{t('tickets.resolvedIn', { version: view.resolved_version })}</span>
          )}
          {view.source_org_name && view.can_manage && (
            <span className="badge">{t('tickets.fromSpace', { name: view.source_org_name })}</span>
          )}
        </p>
      </header>
      {actionError && <ApiErrorBanner error={actionError} onRetry={() => setActionError(null)} />}
      <section className="space-y-1">
        <h3 className="font-semibold">{t('tickets.description')}</h3>
        <p className="whitespace-pre-wrap break-words text-sm">{view.description}</p>
      </section>
      {excerpt && (
        <section className="space-y-1.5 rounded-xl bg-[var(--secondary)] px-3.5 py-2.5" data-testid="ticket-excerpt">
          <h3 className="font-semibold">{t('tickets.excerpt')}</h3>
          <p className="text-[var(--muted-foreground)]">{t('tickets.excerptHint')}</p>
          <p><span className="font-semibold">{t('tickets.question')}:</span> <span className="whitespace-pre-wrap">{excerpt.question}</span></p>
          {excerpt.answer && <p><span className="font-semibold">{t('tickets.answer')}:</span> <span className="whitespace-pre-wrap">{excerpt.answer}</span></p>}
          <p>
            <span className="font-semibold">{t('tickets.toolsRan')}:</span>{' '}
            {(excerpt.tools ?? []).length
              ? (excerpt.tools ?? []).map((tool) => `${tool.tool_id} (${tool.agent_id})`).join(', ')
              : t('tickets.noTools')}
          </p>
          {excerpt.truncated && <p className="text-[var(--muted-foreground)]">{t('tickets.truncated')}</p>}
          {excerpt.run_id && <p className="mono text-[var(--muted-foreground)]">{t('tickets.source', { run: excerpt.run_id })}</p>}
        </section>
      )}
      {view.can_manage && (
        <section className="flex flex-wrap items-end gap-2">
          <div className="space-y-1">
            <span className="block font-semibold">{t('tickets.status')}</span>
            <Dropdown<TicketStatus> options={statusOptions} value={status || view.status} disabled={busy} showCheckmark
              onChange={setStatus} aria-label={t('tickets.status')} />
          </div>
          <button type="button" className="btn !h-8" disabled={busy || !status || status === view.status}
            onClick={() => void run(() => setTicketStatus(number, status as TicketStatus, { devUser })).then((ok) => ok && setStatus(''))}>
            {t('tickets.saveStatus')}
          </button>
        </section>
      )}
      <section className="space-y-2">
        <h3 className="font-semibold">{t('tickets.comments')}</h3>
        {(view.comments ?? []).length === 0
          ? <p className="text-[var(--muted-foreground)]">{t('tickets.noComments')}</p>
          : <ul className="space-y-2" aria-label={t('tickets.comments')}>{(view.comments ?? []).map((item) => <CommentLine key={item.comment_id} comment={item} />)}</ul>}
        {view.can_comment && (
          <form className="space-y-2" onSubmit={(event) => {
            event.preventDefault();
            if (!text.trim()) return;
            void run(() => commentTicket(number, text.trim(), { devUser })).then((ok) => ok && setText(''));
          }}>
            <label className="block space-y-1">
              <span className="sr-only">{t('tickets.commentLabel')}</span>
              <textarea className="control w-full !h-auto min-h-16" value={text} disabled={busy}
                aria-label={t('tickets.commentLabel')} placeholder={t('tickets.commentPlaceholder')}
                onChange={(event) => setText(event.target.value)} />
            </label>
            <button type="submit" className="btn primary small" disabled={busy || !text.trim()}>{t('tickets.send')}</button>
          </form>
        )}
      </section>
    </article>
  );
}

/** Nội dung điền sẵn cho form "Tạo ticket" (vd từ khung soạn khi agent chờ quyền). */
export interface TicketDraft {
  title?: string;
  type?: TicketType;
  description?: string;
}

/** Form "Tạo ticket" (không có trích đoạn — trích đoạn chỉ có khi tạo qua agent trong hội thoại, Spec 065 §3). */
function CreateTicketModal({ devUser, areaOptions, initial, onClose, onCreated }: {
  devUser: string; areaOptions: TicketList['area_options']; initial?: TicketDraft | null; onClose: () => void;
  onCreated: (ticket: TicketView) => void;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState({ title: initial?.title ?? '', type: initial?.type ?? ('other' as TicketType), area: '',
    description: initial?.description ?? '' });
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
  const typeOptions = TYPES.map((item) => ({ value: item, label: t(`tickets.types.${item}`) }));
  const areaChoices = [
    { value: '', label: t('tickets.areaNone') },
    { value: 'unknown', label: t('tickets.areaUnknown') },
    ...(areaOptions ?? []).map((item) => ({ value: item.area, label: item.label })),
  ];
  return (
    <Modal isOpen onClose={onClose} title={t('tickets.form.heading')} size="md" footer={
      <div className="flex justify-end gap-2">
        <button type="button" className="btn ghost" onClick={onClose}>{t('tickets.form.cancel')}</button>
        <button type="button" className="btn primary" disabled={busy || !valid} onClick={() => void submit()}>{t('tickets.form.submit')}</button>
      </div>}>
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        {error && <ApiErrorBanner error={error} onRetry={() => setError(null)} />}
        <label className="block space-y-1.5"><span className={FIELD_LABEL}>{t('tickets.form.title')}</span>
          <input className="control block w-full" maxLength={120} value={draft.title} placeholder={t('tickets.form.titlePlaceholder')}
            onChange={(event) => setDraft({ ...draft, title: event.target.value })} /></label>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="min-w-0 space-y-1.5"><span className={FIELD_LABEL}>{t('tickets.form.type')}</span>
            <Dropdown<TicketType> options={typeOptions} value={draft.type} onChange={(type) => setDraft({ ...draft, type })}
              width="full" showCheckmark disabled={busy} menuClassName="!max-h-44" aria-label={t('tickets.form.type')} /></div>
          <div className="min-w-0 space-y-1.5"><span className={FIELD_LABEL}>{t('tickets.form.area')}</span>
            <Dropdown options={areaChoices} value={draft.area} onChange={(area) => setDraft({ ...draft, area })}
              width="full" showCheckmark disabled={busy} menuClassName="!max-h-44" aria-label={t('tickets.form.area')} /></div>
        </div>
        <label className="block space-y-1.5"><span className={FIELD_LABEL}>{t('tickets.form.description')}</span>
          <textarea className="control block w-full min-h-36" maxLength={8000} value={draft.description} placeholder={t('tickets.form.descriptionPlaceholder')}
            onChange={(event) => setDraft({ ...draft, description: event.target.value })} /></label>
      </fieldset>
    </Modal>
  );
}

/**
 * Trang Tickets (Spec 065 §7): danh sách (`T-n`, tiêu đề, loại, trạng thái, cập nhật lúc) — người gửi thấy ticket của
 * mình, `ticket.manage` thấy mọi ticket — và chi tiết ticket đang chọn (`/tickets/:number`). Bare-bones: lọc theo trạng
 * thái và từ khóa, không gán người xử lý/hạn/độ khẩn.
 */
export function TicketsView({ devUser, selected, onSelect, draft = null, onDraftUsed }: {
  devUser: string; selected: number | null; onSelect: (number: number | null) => void;
  /** Mở form "Tạo ticket" điền sẵn khi vào trang (dùng một lần, `onDraftUsed` xóa bản nháp khỏi nơi giữ nó). */
  draft?: TicketDraft | null; onDraftUsed?: () => void;
}) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<TicketStatus | ''>('');
  const [query, setQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [initial, setInitial] = useState<TicketDraft | null>(null);
  const statusOptions = STATUSES.map((item) => ({ value: item, label: t(`tickets.statuses.${item}`) }));
  const list = useApiResource((signal) => listTickets({ devUser, signal, status: status || undefined, q: query.trim() || undefined }),
    [devUser, status, query], undefined, `tickets:list:${devUser}:${status}:${query.trim()}`);
  const data = list.data;
  const items = data?.items ?? [];
  const onDraftUsedRef = useRef(onDraftUsed);
  onDraftUsedRef.current = onDraftUsed;
  useEffect(() => {
    if (!draft || !data?.can_create) return;
    setInitial(draft);
    setCreating(true);
    onDraftUsedRef.current?.();
  }, [draft, data?.can_create]);
  return (
    <section className="space-y-4" aria-label={t('tickets.title')}>
      <div className="flex items-center gap-2">
        <div className="relative w-64 max-w-full">
          <MorphIcon icon={Search} size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]" />
          <input className="control w-full !pl-8" type="search" aria-label={t('tickets.search')} placeholder={t('tickets.search')}
            value={query} onChange={(event) => setQuery(event.target.value)} />
        </div>
        <Dropdown<TicketStatus | ''> options={[{ value: '', label: t('tickets.allStatuses') }, ...statusOptions]} value={status}
          onChange={setStatus} showCheckmark aria-label={t('tickets.filterStatus')} />
        {data?.can_create && (
          <button type="button" className="btn primary !h-8 ml-auto" onClick={() => { setInitial(null); setCreating(true); }}>
            <MorphIcon icon={Plus} size={14} />{t('tickets.create')}
          </button>
        )}
      </div>
      <div className="grid gap-6 lg:grid-cols-[minmax(260px,360px)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-3">
          {list.error && <ApiErrorBanner error={list.error} onRetry={list.reload} />}
          {!data && !list.error && <LoadingRegion loading label={t('tickets.loading')} />}
          {data && items.length === 0 && <p className="text-xs text-[var(--muted-foreground)]">{t('tickets.empty')}</p>}
          {items.length > 0 && (
            <ul className="space-y-1.5" aria-label={t('tickets.list')}>
              {items.map((item) => (
                <li key={item.ticket_id}>
                  <button type="button" onClick={() => onSelect(item.number)} aria-current={item.number === selected || undefined}
                    className={`w-full space-y-1 rounded-[var(--radius-md)] border px-3 py-2 text-left text-xs ${item.number === selected
                      ? 'border-[var(--foreground)] bg-[var(--secondary)]' : 'border-[var(--border)] hover:bg-[var(--secondary)]'}`}>
                    <span className="flex items-center justify-between gap-2">
                      <span className="min-w-0 truncate font-semibold" title={previewText(item.title, Infinity)}>{previewText(item.title)}</span>
                      <StatusBadge status={item.status} />
                    </span>
                    <span className="flex flex-wrap gap-x-2 text-[11px] text-[var(--muted-foreground)]">
                      <span>{t(`tickets.types.${item.type}`)}</span>
                      {data?.can_manage && <span>{item.created_by_name}</span>}
                      {data?.can_manage && item.source_org_name && <span>{t('tickets.fromSpace', { name: item.source_org_name })}</span>}
                      <span>{t('tickets.updatedAt', { time: formatDateTime(item.updated_at) })}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="min-w-0">
          {selected != null ? <TicketDetail key={selected} devUser={devUser} number={selected} onChanged={list.reload} /> : data && (
            // Chưa chọn ticket: cột chi tiết nói phải làm gì thay vì để trống nửa màn hình.
            <div data-testid="ticket-detail-empty"
              className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-[var(--radius-lg)] border border-dashed border-[var(--border)] px-6 py-10 text-center text-xs text-[var(--muted-foreground)]">
              <p>{t(items.length ? 'tickets.pickOne' : 'tickets.emptyDetail')}</p>
              {!items.length && data.can_create && (
                <button type="button" className="btn !h-8" onClick={() => { setInitial(null); setCreating(true); }}>
                  <MorphIcon icon={Plus} size={14} />{t('tickets.create')}
                </button>
              )}
            </div>
          )}
        </div>
      </div>
      {creating && data && (
        <CreateTicketModal devUser={devUser} areaOptions={data.area_options} initial={initial} onClose={() => setCreating(false)}
          onCreated={(ticket) => {
            setCreating(false); list.reload(); onSelect(ticket.number);
          }} />
      )}
    </section>
  );
}
