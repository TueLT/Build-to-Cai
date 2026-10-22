import React, { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowRight, CheckCircle2 } from 'lucide';
import { listNotifications, type ApiError, type ConversationView, type NotificationView, type TaskView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { formatDateTime, formatRelativeTime } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion, SkeletonList } from '../common/Loading';
import { MorphIcon } from '../common/MorphIcon';
import { previewText } from './displayText';
import { useHumanizeRefs, useRefDisplay } from './identityDisplay';
import { notificationKindKey } from './NotificationBell';
import { CATEGORY_ORDER, CATEGORY_VIEW, TODO_KINDS, useActionItems, type ActionItem } from './intelligent/PlatformWidgets';

/** Tab "Đã xử lý" giữ việc đã đọc trong khoảng này (Spec 140 §6). */
const DONE_DAYS = 30;
const CARD = 'rounded-xl border border-[var(--border)] bg-[var(--background)]';

type Tab = 'pending' | 'done';

function When({ at }: { at?: string | null }) {
  if (!at) return null;
  return (
    <time dateTime={at} title={formatDateTime(at)} className="flex-none text-2xs text-[var(--muted-foreground)]">
      {formatRelativeTime(at)}
    </time>
  );
}

function OpenButton({ label, onClick, name }: { label: string; onClick: () => void; name: string }) {
  return (
    <button type="button" className="btn ghost small flex-none gap-1" onClick={onClick} aria-label={`${label}: ${name}`}>
      {label}<MorphIcon icon={ArrowRight} size={13} />
    </button>
  );
}

/**
 * Hộp "Cần bạn xử lý" `/inbox` (Spec 140 §6, D10; north-star AC-4): một chỗ cho mọi việc đang chờ chính người xem — duyệt,
 * agent hỏi hoặc chờ cấp quyền, ticket mới, việc đang chờ — cùng tập với widget ở Trang chính, nhóm theo loại, mỗi dòng mở
 * đúng chỗ. Tab "Đã xử lý": thông báo việc cần làm đã đọc trong 30 ngày. Không thêm bảng: đọc API thông báo, hội thoại, việc.
 */
export function InboxView({ devUser, unread, tasks, conversations, loading, error, onReload, onOpenNotification, onSelectTask,
  onOpenConversation, onOpenProposal }: {
  devUser: string;
  unread: NotificationView[];
  tasks: TaskView[];
  conversations: ConversationView[];
  loading: boolean;
  error: ApiError | null;
  onReload: () => void;
  onOpenNotification: (item: NotificationView) => void;
  onSelectTask: (task: TaskView) => void;
  onOpenConversation: (conversationId: string) => void;
  onOpenProposal?: (proposalId: string) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const humanize = useHumanizeRefs();
  const [tab, setTab] = useState<Tab>('pending');
  const tabsId = useId();
  // Cùng tập với "Cần bạn xử lý" ở Trang chính (IntelligentWorkspaceView).
  const waiting = tasks.filter((task) => task.status === 'waiting' || (task.status === 'open' && task.assignee_ref === devUser));
  const asking = conversations.filter((item) => item.waiting_reason);
  const items = useActionItems({ unread, waiting, asking, humanize, refLabel: (id) => refDisplay(id).label,
    onOpenNotification, onSelectTask, onOpenConversation, onOpenProposal });

  const tabs: { id: Tab; label: string }[] = [
    { id: 'pending', label: items.length ? t('inbox.tabs.pendingCount', { count: items.length }) : t('inbox.tabs.pending') },
    { id: 'done', label: t('inbox.tabs.done') },
  ];
  const onTabKeys = (event: React.KeyboardEvent) => {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    event.preventDefault();
    const next: Tab = tab === 'pending' ? 'done' : 'pending';
    setTab(next);
    document.getElementById(`${tabsId}-${next}`)?.focus();
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <header className="space-y-1">
        <h1 className="text-lg font-semibold">{t('inbox.title')}</h1>
        <p className="text-sm text-[var(--muted-foreground)]">{t('inbox.intro')}</p>
      </header>

      <div className="tabs" role="tablist" aria-label={t('inbox.title')} onKeyDown={onTabKeys}>
        {tabs.map((item) => (
          <button key={item.id} id={`${tabsId}-${item.id}`} type="button" role="tab" aria-selected={tab === item.id}
            aria-controls={`${tabsId}-${item.id}-panel`} tabIndex={tab === item.id ? 0 : -1}
            className={`tab ${tab === item.id ? 'active' : ''}`} onClick={() => setTab(item.id)}>
            {item.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`${tabsId}-${tab}-panel`} aria-labelledby={`${tabsId}-${tab}`}>
        {tab === 'pending'
          ? <Pending items={items} loading={loading} error={error} onReload={onReload} />
          : <Done devUser={devUser} humanize={humanize} onOpenNotification={onOpenNotification} />}
      </div>
    </div>
  );
}

function Pending({ items, loading, error, onReload }: {
  items: ActionItem[]; loading: boolean; error: ApiError | null; onReload: () => void;
}) {
  const { t } = useTranslation();
  if (error) return <ApiErrorBanner error={error} onRetry={onReload} />;
  if (loading && !items.length) {
    return <LoadingRegion loading label={t('inbox.loading')} skeleton={<SkeletonList rows={3} lines={2} className="space-y-2" />} />;
  }
  if (!items.length) {
    return (
      <div className={`${CARD} flex flex-col items-center gap-2 px-6 py-10 text-center`}>
        <MorphIcon icon={CheckCircle2} size={28} className="text-[var(--green)]" />
        <p className="text-sm font-medium">{t('inbox.empty')}</p>
        <p className="text-xs text-[var(--muted-foreground)]">{t('inbox.emptyHint')}</p>
      </div>
    );
  }
  return (
    <div className="space-y-6">
      {CATEGORY_ORDER.map((category) => {
        const shown = items.filter((item) => item.category === category);
        if (!shown.length) return null;
        const view = CATEGORY_VIEW[category];
        const headingId = `inbox-${category}`;
        return (
          <section key={category} aria-labelledby={headingId} className="space-y-2">
            <h2 id={headingId} className={`flex items-center gap-1.5 text-sm font-semibold ${view.text}`}>
              <MorphIcon icon={view.icon} size={15} />{t(`intelligentWs.action.${category}`)}
              <span className={`rounded-full px-1.5 text-xs tabular-nums ${view.soft}`}>{shown.length}</span>
            </h2>
            <ul className={`${CARD} divide-y divide-[var(--border)]`}>
              {shown.map((item) => (
                <li key={item.key} className="flex items-center gap-3 px-4 py-3">
                  <span className="min-w-0 flex-1">
                    <span className="line-clamp-2 text-sm" title={item.full}>{item.text}</span>
                    {(item.meta || item.at) && (
                      <span className="mt-0.5 flex items-baseline gap-2 text-xs text-[var(--muted-foreground)]">
                        {item.meta && <span className="min-w-0 truncate">{item.meta}</span>}
                        <When at={item.at} />
                      </span>
                    )}
                  </span>
                  <OpenButton label={item.openLabel} onClick={item.open} name={item.full} />
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

function Done({ devUser, humanize, onOpenNotification }: {
  devUser: string; humanize: (text: string) => string; onOpenNotification: (item: NotificationView) => void;
}) {
  const { t } = useTranslation();
  const history = useApiResource((signal) => listNotifications({ devUser, signal }), [devUser], undefined,
    `notifications:${devUser}`);
  const since = Date.now() - DONE_DAYS * 24 * 3600 * 1000;
  const done = (history.data?.items ?? [])
    .filter((item) => TODO_KINDS[item.kind] && item.read_at && Date.parse(item.read_at) >= since)
    .sort((a, b) => (b.read_at ?? '').localeCompare(a.read_at ?? ''));
  if (history.error) return <ApiErrorBanner error={history.error} onRetry={history.reload} />;
  if (history.loading && !history.data) {
    return <LoadingRegion loading label={t('inbox.loading')} skeleton={<SkeletonList rows={3} lines={2} className="space-y-2" />} />;
  }
  if (!done.length) return <p className="text-sm text-[var(--muted-foreground)]">{t('inbox.doneEmpty', { days: DONE_DAYS })}</p>;
  return (
    <ul className={`${CARD} divide-y divide-[var(--border)]`} aria-label={t('inbox.tabs.done')}>
      {done.map((item) => {
        const summary = previewText(humanize(item.summary), Infinity);
        return (
          <li key={item.notification_id} className="flex items-center gap-3 px-4 py-3">
            <span className="min-w-0 flex-1">
              <span className="line-clamp-2 text-sm text-[var(--muted-foreground)]" title={summary}>{previewText(humanize(item.summary))}</span>
              <span className="mt-0.5 flex items-baseline gap-2 text-xs text-[var(--muted-foreground)]">
                <span>{t(notificationKindKey(item.kind))}</span>
                <span>{t('inbox.handled')}</span>
                <When at={item.read_at} />
              </span>
            </span>
            <OpenButton label={t('workspace.notification.open')} onClick={() => onOpenNotification(item)} name={summary} />
          </li>
        );
      })}
    </ul>
  );
}
