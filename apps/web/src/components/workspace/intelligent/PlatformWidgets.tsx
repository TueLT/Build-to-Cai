import React from 'react';
import { useTranslation } from 'react-i18next';
import { AlertCircle, CircleHelp, Hash, Hourglass, PauseCircle, Ticket } from 'lucide';
import type { ConversationView, NotificationView, TaskView } from '../../../api/client';
import { agentMascotColor } from '../../../lib/agentMascotColor';
import { formatRelativeTime } from '../../../lib/locale';
import { MorphIcon } from '../../common/MorphIcon';
import { previewText } from '../displayText';
import { Mascot } from './AgentsWidget';
import { WidgetBody } from './WidgetBlocks';
import type { WidgetBlock, WidgetSize } from './widgetSpec';

/**
 * Widget platform "Cần bạn xử lý", "Tổng quan công việc" và "Cuộc trò chuyện gần đây" đổi cách trình bày theo cỡ (như "Sơ đồ agent"):
 * - S: một con số chính để liếc qua (tổng việc cần xử lý / vòng % hoàn tất) kèm chia nhỏ theo loại;
 * - M: danh sách / thẻ số như trước;
 * - L: tách theo nhóm (cột theo loại việc / bảng theo người nhận việc / cột theo agent), hiện nhiều dòng hơn, chữ không cắt cụt.
 */

// ---------- Cần bạn xử lý ----------

export type ActionCategory = 'approve' | 'answer' | 'ticket' | 'waiting';

export const CATEGORY_ORDER: ActionCategory[] = ['approve', 'answer', 'ticket', 'waiting'];

export const CATEGORY_VIEW: Record<ActionCategory, { icon: typeof AlertCircle; text: string; soft: string }> = {
  approve: { icon: AlertCircle, text: 'text-[var(--decide)]', soft: 'bg-[var(--decide-soft)]' },
  answer: { icon: CircleHelp, text: 'text-[var(--decide)]', soft: 'bg-[var(--decide-soft)]' },
  ticket: { icon: Ticket, text: 'text-[var(--info)]', soft: 'bg-[var(--info-soft)]' },
  waiting: { icon: Hourglass, text: 'text-[var(--muted-foreground)]', soft: 'bg-[var(--secondary)]' },
};

/**
 * Spec 096 §3: thông báo nào là việc cần làm (server tự đánh dấu đọc khi việc đóng) và thuộc nhóm nào. Duyệt và ticket mới
 * không có nguồn trực tiếp khác. Câu hỏi trong phòng và chờ quyền đã có dòng hội thoại đang chờ khi hội thoại nằm trong danh
 * sách hội thoại riêng; hội thoại phòng không có ở đó nên thông báo của nó là dòng thay thế. `task.assigned` đã có dòng task;
 * thông báo thông tin (kết quả, lỗi, nhắc tên…) chỉ ở chuông.
 */
export const TODO_KINDS: Record<string, ActionCategory> = {
  'approval.requested': 'approve',
  'access.requested': 'answer',
  'room.question': 'answer',
  // Spec 168 §1: agent hỏi chính requester; trùng đích với dòng hội thoại đang chờ thì bỏ.
  'request.question': 'answer',
  'ticket.created': 'ticket',
};

/** Mỗi việc một dòng: khóa theo đích (proposal, hội thoại, ticket). */
const todoKey = (category: ActionCategory, target: string) => `${category}:${target}`;

/** Thông báo chưa đọc còn là việc cần làm, bỏ trùng theo đích với nhau và với `taken` (dòng đã có); mới nhất trước. */
export function todoNotifications(unread: NotificationView[], taken: Set<string> = new Set()): NotificationView[] {
  const seen = new Set(taken);
  return [...unread].sort((a, b) => b.sequence - a.sequence).filter((item) => {
    const category = TODO_KINDS[item.kind];
    if (!category || item.read_at) return false;
    const key = todoKey(category, item.target_ref);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export interface ActionItem {
  key: string;
  category: ActionCategory;
  /** Chữ xem trước một dòng (Spec 097); `full` là chữ thường đầy đủ cho tooltip. */
  text: string;
  full: string;
  meta?: string;
  /** Lúc việc bắt đầu chờ (hội thoại chờ, thông báo); việc đang chờ không có. */
  at?: string;
  open: () => void;
  openLabel: string;
}

export interface ActionSources {
  unread: NotificationView[]; waiting: TaskView[]; humanize: (text: string) => string; refLabel: (ref: string) => string;
  /** Hội thoại có agent đang chờ chính người xem trả lời, cấp quyền hoặc duyệt (`waiting_reason` của danh sách hội thoại). */
  asking?: ConversationView[];
  onOpenNotification: (item: NotificationView) => void; onSelectTask: (task: TaskView) => void;
  onOpenConversation?: (conversationId: string) => void;
  /** Mở phiếu duyệt đang chờ (`waiting_proposal_id`); không truyền thì mở hội thoại. */
  onOpenProposal?: (proposalId: string) => void;
}

/** Khóa bỏ trùng của một hội thoại đang chờ: phiếu duyệt theo đề xuất (trùng thông báo duyệt), còn lại theo hội thoại. */
const askingKey = (item: ConversationView) => (item.waiting_reason === 'approval' && item.waiting_proposal_id
  ? todoKey('approve', item.waiting_proposal_id) : todoKey('answer', item.conversation_id));

const ASKING_TEXT = { input: 'intelligentWs.action.inputWait', access: 'intelligentWs.action.accessWait',
  approval: 'intelligentWs.action.approvalWait' } as const;

/** Thông báo việc cần làm còn lại sau khi bỏ trùng với hội thoại đang chờ người xem (cùng hội thoại chỉ một dòng). */
function notesBesides(unread: NotificationView[], asking: ConversationView[]) {
  return todoNotifications(unread, new Set(asking.map(askingKey)));
}

/**
 * Số trên mục "Cần bạn xử lý" (Spec 140 §6): việc chỉ người xem gỡ được — duyệt, trả lời/cấp quyền, ticket. Việc đang chờ
 * không tính vì đã có số ở mục Công việc.
 */
export function attentionCount(unread: NotificationView[], asking: ConversationView[]): number {
  return asking.length + notesBesides(unread, asking).length;
}

/** Danh sách việc cần xử lý dùng chung cho widget Trang chính và trang `/inbox`: việc gấp (duyệt, trả lời) trước. */
export function useActionItems({ unread, waiting, asking = [], humanize, refLabel, onOpenNotification, onSelectTask,
  onOpenConversation, onOpenProposal }: ActionSources): ActionItem[] {
  const { t } = useTranslation();
  const notes = notesBesides(unread, asking);
  // Việc đang chờ của chính hội thoại đang hỏi/chờ duyệt đã có dòng ở trên: một việc, một dòng.
  const askingIds = new Set(asking.map((item) => item.conversation_id));
  const tasks = waiting.filter((task) => !(task.status === 'waiting' && task.conversation_id && askingIds.has(task.conversation_id)));
  const plain = (raw: string) => ({ text: previewText(raw), full: previewText(raw, Infinity) });
  const items: ActionItem[] = [
    ...asking.map((item) => {
      const proposalId = item.waiting_reason === 'approval' ? item.waiting_proposal_id : null;
      return {
        key: `asking:${item.conversation_id}`, category: proposalId ? 'approve' as const : 'answer' as const,
        ...plain(t(ASKING_TEXT[item.waiting_reason ?? 'input'], { name: refLabel(item.target_agent_id) })),
        // Tên đầy đủ: dòng tự cắt bằng CSS theo bề ngang (widget, trang /inbox).
        meta: previewText(item.title, Infinity) || undefined, at: item.waiting_since ?? undefined,
        open: () => (proposalId && onOpenProposal ? onOpenProposal(proposalId) : onOpenConversation?.(item.conversation_id)),
        openLabel: proposalId && onOpenProposal ? t('workspace.notification.open') : t('workspace.openChat'),
      };
    }),
    ...notes.map((item) => ({
      key: item.notification_id, category: TODO_KINDS[item.kind], ...plain(humanize(item.summary)), at: item.created_at,
      open: () => onOpenNotification(item), openLabel: t('workspace.notification.open'),
    })),
    ...tasks.map((task) => ({
      key: task.task_id, category: 'waiting' as const, ...plain(task.objective),
      meta: task.status === 'open' ? t('intelligentWs.action.toAccept') : refLabel(task.assignee_ref),
      open: () => onSelectTask(task), openLabel: t('workspace.view'),
    })),
  ];
  // Việc gấp (cần duyệt, lỗi) lên trước; trong cùng loại giữ thứ tự mới nhất của API.
  return items.sort((a, b) => CATEGORY_ORDER.indexOf(a.category) - CATEGORY_ORDER.indexOf(b.category));
}

export function ActionWidget({ size, ...sources }: ActionSources & { size: WidgetSize }) {
  const { t } = useTranslation();
  const items = useActionItems(sources);
  if (!items.length) {
    return <p className="py-2 text-xs text-[var(--muted-foreground)]">{t('workspace.noActionItems')}</p>;
  }
  const counts = CATEGORY_ORDER.map((category) => [category, items.filter((item) => item.category === category).length] as const)
    .filter(([, count]) => count > 0);

  if (size === 's') {
    // Khung nhỏ: tổng số, nhãn theo loại, rồi các việc gấp nhất (bấm cả dòng để mở).
    const top = items.slice(0, 4);
    return (
      <div className="flex h-full flex-col gap-3">
        <div className="flex items-baseline gap-2">
          <span className="text-3xl font-semibold tabular-nums tracking-tight text-[var(--foreground)]">{items.length}</span>
          <span className="text-xs text-[var(--muted-foreground)]">{t('intelligentWs.action.total', { count: items.length })}</span>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {counts.map(([category, count]) => (
            <span key={category} className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-2xs font-medium ${CATEGORY_VIEW[category].soft} ${CATEGORY_VIEW[category].text}`}>
              <MorphIcon icon={CATEGORY_VIEW[category].icon} size={11} />{count} {t(`intelligentWs.action.${category}`)}
            </span>
          ))}
        </div>
        <ul className="space-y-1.5">
          {top.map((item) => {
            const view = CATEGORY_VIEW[item.category];
            return (
              <li key={item.key}>
                <button type="button" onClick={item.open} title={item.full}
                  className="flex w-full items-start gap-2 rounded-lg border border-[var(--border)] px-2.5 py-2 text-left transition hover:bg-[var(--secondary)]">
                  <MorphIcon icon={view.icon} size={14} className={`mt-px flex-none ${view.text}`} />
                  <span className="line-clamp-2 min-w-0 flex-1 text-xs leading-snug text-[var(--foreground)]">{item.text}</span>
                </button>
              </li>
            );
          })}
        </ul>
        {items.length > top.length && (
          <p className="mt-auto text-2xs text-[var(--muted-foreground)]">{t('intelligentWs.action.more', { count: items.length - top.length })}</p>
        )}
      </div>
    );
  }

  if (size === 'l') {
    return (
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-[repeat(auto-fit,minmax(220px,1fr))]">
        {counts.map(([category, count]) => {
          const view = CATEGORY_VIEW[category];
          const shown = items.filter((item) => item.category === category).slice(0, 6);
          return (
            <section key={category} className="min-w-0">
              <h3 className={`mb-1 flex items-center gap-1.5 text-xs font-semibold ${view.text}`}>
                <MorphIcon icon={view.icon} size={13} />{t(`intelligentWs.action.${category}`)}
                <span className={`rounded-full px-1.5 text-[10px] tabular-nums ${view.soft}`}>{count}</span>
              </h3>
              <ul className="divide-y divide-[var(--border)]">
                {shown.map((item) => (
                  <li key={item.key}>
                    <button type="button" onClick={item.open} title={item.openLabel}
                      className="w-full rounded-md px-1.5 py-2 text-left transition hover:bg-[var(--secondary)]">
                      <span className="line-clamp-2 text-xs leading-snug text-[var(--foreground)]" title={item.full}>{item.text}</span>
                      {item.meta && <span className="block truncate text-2xs text-[var(--muted-foreground)]">{item.meta}</span>}
                    </button>
                  </li>
                ))}
              </ul>
              {count > shown.length && (
                <p className="px-1.5 pt-1 text-2xs text-[var(--muted-foreground)]">{t('intelligentWs.action.more', { count: count - shown.length })}</p>
              )}
            </section>
          );
        })}
      </div>
    );
  }

  // M: danh sách gọn, mỗi dòng một việc.
  const shown = items.slice(0, 6);
  return (
    <div>
      <ul className="divide-y divide-[var(--border)]">
        {shown.map((item) => {
          const view = CATEGORY_VIEW[item.category];
          return (
            <li key={item.key} className="flex items-center gap-2.5 py-2">
              <MorphIcon icon={view.icon} size={15} className={`flex-none ${view.text}`} />
              <span className="min-w-0 flex-1 truncate text-xs text-[var(--foreground)]" title={item.full}>{item.text}
                {item.meta && <span className="text-xs text-[var(--muted-foreground)]"> · {item.meta}</span>}</span>
              <button type="button" className="btn ghost !h-6 text-xs" onClick={item.open}>{item.openLabel}</button>
            </li>
          );
        })}
      </ul>
      {items.length > shown.length && (
        <p className="pt-1 text-2xs text-[var(--muted-foreground)]">{t('intelligentWs.action.more', { count: items.length - shown.length })}</p>
      )}
    </div>
  );
}

// ---------- Tổng quan công việc ----------

type TaskStatus = TaskView['status'];

const STATUS_ORDER: TaskStatus[] = ['in_progress', 'waiting', 'open', 'completed', 'failed', 'cancelled'];

const STATUS_FILL: Record<TaskStatus, string> = {
  in_progress: 'var(--info)',
  waiting: 'var(--amber)',
  open: 'var(--muted-foreground)',
  completed: 'var(--green)',
  failed: 'var(--red)',
  cancelled: 'var(--border)',
};

function countBy(tasks: TaskView[]) {
  const counts = Object.fromEntries(STATUS_ORDER.map((status) => [status, 0])) as Record<TaskStatus, number>;
  tasks.forEach((task) => { counts[task.status] += 1; });
  return counts;
}

/** Vòng % hoàn tất (SVG co theo bề ngang khung, tối đa `max` px), số % và "x/y" ở giữa. */
function Ring({ pct, caption, max = 200 }: { pct: number; caption: string; max?: number }) {
  const radius = 42;
  const length = 2 * Math.PI * radius;
  return (
    <svg viewBox="0 0 100 100" className="aspect-square w-full flex-none" style={{ maxWidth: max }} role="img" aria-label={`${pct}% · ${caption}`}>
      <circle cx={50} cy={50} r={radius} fill="none" stroke="var(--secondary)" strokeWidth={9} />
      <circle cx={50} cy={50} r={radius} fill="none" stroke="var(--green)" strokeWidth={9} strokeLinecap="round"
        strokeDasharray={`${(pct / 100) * length} ${length}`} transform="rotate(-90 50 50)"
        style={{ transition: 'stroke-dasharray 700ms var(--ease-out)' }} />
      <text x={50} y={47} textAnchor="middle" dominantBaseline="central" fontSize={22} fontWeight={600} fill="var(--foreground)">{pct}%</text>
      <text x={50} y={64} textAnchor="middle" dominantBaseline="central" fontSize={8} fill="var(--muted-foreground)">{caption}</text>
    </svg>
  );
}

/** Thanh chồng theo trạng thái (tỉ lệ số việc). */
function StackedBar({ counts, total, height = 8 }: { counts: Record<TaskStatus, number>; total: number; height?: number }) {
  const { t } = useTranslation();
  return (
    <div className="flex w-full overflow-hidden rounded-full bg-[var(--secondary)]" style={{ height }}>
      {STATUS_ORDER.filter((status) => counts[status] > 0).map((status) => (
        <span key={status} className="iw-grow block h-full" title={`${t(`intelligentWs.overview.status.${status}`)}: ${counts[status]}`}
          style={{ width: `${(counts[status] / Math.max(1, total)) * 100}%`, background: STATUS_FILL[status] }} />
      ))}
    </div>
  );
}

export function OverviewWidget({ size, tasks, refLabel }: { size: WidgetSize; tasks: TaskView[]; refLabel: (ref: string) => string }) {
  const { t } = useTranslation();
  const counts = countBy(tasks);
  const total = tasks.length;
  const pct = Math.round((counts.completed / Math.max(1, total)) * 100);

  if (size === 's') {
    // Vòng lấp gần hết khung (khung S bị kéo cao bằng widget cùng hàng), chú thích trạng thái thành một hàng bên dưới.
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 py-1">
        <Ring pct={pct} caption={t('intelligentWs.overview.doneOf', { done: counts.completed, total })} />
        <div className="flex flex-wrap justify-center gap-x-3 gap-y-1 text-xs text-[var(--muted-foreground)]">
          {(['open', 'in_progress', 'waiting', 'failed'] as TaskStatus[]).filter((status) => status !== 'failed' || counts[status] > 0).map((status) => (
            <span key={status} className="flex items-center gap-1.5">
              <span className="h-2 w-2 flex-none rounded-full" style={{ background: STATUS_FILL[status] }} />
              <span className="tabular-nums text-[var(--foreground)]">{counts[status]}</span>{t(`intelligentWs.overview.status.${status}`)}
            </span>
          ))}
        </div>
      </div>
    );
  }

  if (size === 'l') {
    // Gộp theo người/agent nhận việc; nhiều việc đang dở lên trước.
    const byAssignee = new Map<string, TaskView[]>();
    tasks.forEach((task) => byAssignee.set(task.assignee_ref, [...(byAssignee.get(task.assignee_ref) ?? []), task]));
    const rows = [...byAssignee.entries()]
      .map(([ref, list]) => ({ ref, total: list.length, counts: countBy(list) }))
      .sort((a, b) => (b.counts.in_progress + b.counts.waiting) - (a.counts.in_progress + a.counts.waiting) || b.total - a.total);
    return (
      <div className="space-y-4">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
          {(['open', 'in_progress', 'waiting', 'completed', 'failed'] as TaskStatus[]).map((status) => (
            <div key={status} className="rounded-lg bg-[var(--secondary)] px-3 py-2.5">
              <div className="flex items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
                <span className="h-2 w-2 rounded-full" style={{ background: STATUS_FILL[status] }} />{t(`intelligentWs.overview.status.${status}`)}
              </div>
              <div className="text-xl font-semibold tabular-nums tracking-tight text-[var(--foreground)]">{counts[status]}</div>
            </div>
          ))}
        </div>
        <div className="space-y-1.5">
          <div className="flex items-baseline justify-between text-xs">
            <span className="font-medium text-[var(--foreground)]">{t('intelligentWs.overview.doneShare')}</span>
            <span className="tabular-nums text-[var(--muted-foreground)]">{counts.completed}/{total} · {pct}%</span>
          </div>
          <StackedBar counts={counts} total={total} height={10} />
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-2xs text-[var(--muted-foreground)]">
            {STATUS_ORDER.filter((status) => counts[status] > 0).map((status) => (
              <span key={status} className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-full" style={{ background: STATUS_FILL[status] }} />
                {t(`intelligentWs.overview.status.${status}`)} {counts[status]}
              </span>
            ))}
          </div>
        </div>
        {rows.length > 0 && (
          <div>
            <h3 className="mb-1.5 text-xs font-medium text-[var(--muted-foreground)]">{t('intelligentWs.overview.byAssignee')}</h3>
            <ul className="space-y-1.5">
              {rows.slice(0, 8).map((row) => (
                <li key={row.ref} className="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)_2.5rem] items-center gap-3 text-xs">
                  <span className="truncate text-[var(--foreground)]" title={refLabel(row.ref)}>{refLabel(row.ref)}</span>
                  <StackedBar counts={row.counts} total={row.total} />
                  <span className="text-right tabular-nums text-[var(--muted-foreground)]">{row.total}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  }

  // M: thẻ số + thanh tiến độ. Có cả "Chờ nhận": thiếu nó thì các thẻ cộng lại không ra tổng và lệch với "Cần bạn xử lý".
  const blocks: WidgetBlock[] = [{
    type: 'stats',
    items: [
      { label: t('intelligentWs.overview.status.open'), value: String(counts.open), tone: counts.open ? 'warn' : 'default' },
      { label: t('intelligentWs.overview.running'), value: String(counts.in_progress), tone: 'info' },
      { label: t('intelligentWs.overview.waiting'), value: String(counts.waiting), tone: counts.waiting ? 'warn' : 'default' },
      { label: t('intelligentWs.overview.done'), value: String(counts.completed), tone: 'good' },
    ],
  }, {
    type: 'progress', label: t('intelligentWs.overview.doneShare'), value: counts.completed, max: Math.max(1, total), tone: 'good',
  }];
  return <WidgetBody blocks={blocks} />;
}

// ---------- Cuộc trò chuyện gần đây ----------

function ConversationIcon({ item, pixel }: { item: ConversationView; pixel: number }) {
  if (item.kind === 'room') {
    return <span className="flex flex-none items-center justify-center text-[var(--muted-foreground)]" style={{ width: 14 * pixel, height: 14 * pixel }}>
      <MorphIcon icon={Hash} size={Math.round(7 * pixel)} /></span>;
  }
  return <Mascot color={agentMascotColor(item.target_agent_id)} status="idle" pixel={pixel} />;
}

export function RecentWidget({ size, conversations, refLabel, onOpen }: {
  size: WidgetSize; conversations: ConversationView[]; refLabel: (ref: string) => string; onOpen: (id: string) => void;
}) {
  const { t } = useTranslation();
  if (!conversations.length) return <p className="py-2 text-xs text-[var(--muted-foreground)]">{t('workspace.noConversations')}</p>;
  const titleOf = (item: ConversationView) => previewText(item.title) || refLabel(item.target_agent_id);

  if (size === 's') {
    // Tiếp tục nhanh: hội thoại mới nhất thành thẻ lớn, vài hội thoại kế tiếp chỉ còn một dòng.
    const [latest, ...rest] = conversations;
    return (
      <div className="space-y-2">
        <button type="button" onClick={() => onOpen(latest.conversation_id)} title={titleOf(latest)}
          className="flex w-full items-center gap-3 rounded-lg bg-[var(--secondary)] px-3 py-2.5 text-left transition hover:bg-[var(--sidebar-accent)]">
          <ConversationIcon item={latest} pixel={2.2} />
          <span className="min-w-0 flex-1">
            <span className="line-clamp-2 text-xs font-medium leading-snug text-[var(--foreground)]">{titleOf(latest)}</span>
            <span className="block truncate text-2xs text-[var(--muted-foreground)]">{refLabel(latest.target_agent_id)} · {formatRelativeTime(latest.created_at)}</span>
          </span>
        </button>
        <ul>
          {rest.slice(0, 3).map((item) => (
            <li key={item.conversation_id}>
              <button type="button" onClick={() => onOpen(item.conversation_id)} title={titleOf(item)}
                className="flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-xs hover:bg-[var(--secondary)]">
                <ConversationIcon item={item} pixel={1.2} />
                <span className="min-w-0 flex-1 truncate text-[var(--foreground)]">{titleOf(item)}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    );
  }

  if (size === 'l') {
    // Gom theo agent (phòng chat thành một nhóm riêng); agent có hội thoại mới nhất đứng trước.
    const groups = new Map<string, ConversationView[]>();
    conversations.forEach((item) => {
      const key = item.kind === 'room' ? `room:${item.room_id ?? ''}` : item.target_agent_id;
      groups.set(key, [...(groups.get(key) ?? []), item]);
    });
    return (
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-[repeat(auto-fit,minmax(220px,1fr))]">
        {[...groups.entries()].slice(0, 6).map(([key, list]) => (
          <section key={key} className="min-w-0">
            <h3 className="mb-1 flex items-center gap-2 text-xs font-semibold text-[var(--foreground)]">
              <ConversationIcon item={list[0]} pixel={1.6} />
              <span className="truncate">{list[0].kind === 'room' ? titleOf(list[0]) : refLabel(list[0].target_agent_id)}</span>
              <span className="rounded-full bg-[var(--secondary)] px-1.5 text-[10px] tabular-nums text-[var(--muted-foreground)]">{list.length}</span>
            </h3>
            <ul className="divide-y divide-[var(--border)]">
              {list.slice(0, 4).map((item) => (
                <li key={item.conversation_id}>
                  <button type="button" onClick={() => onOpen(item.conversation_id)}
                    className="w-full rounded-md px-1.5 py-2 text-left transition hover:bg-[var(--secondary)]">
                    <span className="line-clamp-2 text-xs leading-snug text-[var(--foreground)]">{titleOf(item)}</span>
                    <span className="flex items-center gap-2 text-2xs text-[var(--muted-foreground)]">
                      {formatRelativeTime(item.created_at)}
                      {Boolean(item.thread_count) && <span>{t('intelligentWs.recent.threads', { count: item.thread_count })}</span>}
                      {item.paused_at && <span className="flex items-center gap-0.5 text-[var(--amber)]"><MorphIcon icon={PauseCircle} size={11} />{t('intelligentWs.recent.paused')}</span>}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    );
  }

  // M: 5 hội thoại mới nhất, mỗi dòng có mascot agent và thời gian.
  return (
    <ul className="space-y-0.5">
      {conversations.slice(0, 5).map((item) => (
        <li key={item.conversation_id}>
          <button type="button" onClick={() => onOpen(item.conversation_id)} title={titleOf(item)}
            className="flex w-full min-w-0 items-center gap-2.5 rounded-md px-1.5 py-1.5 text-left text-xs hover:bg-[var(--secondary)]">
            <ConversationIcon item={item} pixel={1.6} />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-xs text-[var(--foreground)]">{titleOf(item)}</span>
              {item.title && <span className="block truncate text-[var(--muted-foreground)]">{refLabel(item.target_agent_id)}</span>}
            </span>
            <span className="flex-none text-2xs text-[var(--muted-foreground)]">{formatRelativeTime(item.created_at)}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
