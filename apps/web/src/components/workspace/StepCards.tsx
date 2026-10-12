/**
 * Thẻ bước (Spec 062 §2, D1/D2/D5/D6/D7; sửa đổi 10/10 và 12/10/2026).
 *
 * Thẻ có số **chỉ do agent tạo bằng tool `plan_update`**: mỗi bước trong lời gọi tool (bản đã áp dụng,
 * `PlanView.approved`) là một thẻ. Việc giao ngoài kế hoạch là thẻ không số. Thẻ ở luồng chính chỉ có tên việc + @agent
 * (sửa đổi 12/10): trạng thái, thời lượng, số bước, "N trả lời" chỉ ở khung luồng.
 *
 * - `PlanStepCards`: khối thẻ bước của kế hoạch đã áp dụng, ngay dưới tin kế hoạch của agent gốc (`PlanCard`) — mỗi bước
 *   một thẻ (số bước · tên ngắn · @agent); bước bị bỏ ở bản sửa đổi còn thẻ gạch ngang (vẫn mở được luồng). Spec 062
 *   (D22): `cards` = thẻ của một bản (bản đầu: mọi bước; bản sửa: bước mới), số theo thứ tự xuất hiện qua các bản.
 *   Bấm thẻ của bước đã giao → mở luồng của lần giao gần nhất (brief ở đầu luồng). Bước chưa giao (thẻ mờ) và bước agent
 *   gốc tự làm không bấm được và không ghi ai làm (sửa đổi 12/10). Không thu gọn sau câu trả lời cuối.
 * - `StepCard`: một thẻ bước.
 * - `DelegationMessage`: việc giao không gắn bước nào của kế hoạch (D5 sửa đổi 12/10) — thẻ bước không số, bấm mở luồng.
 *
 * Brief (objective gửi agent con) không hiện ở luồng chính (D1) — chỉ ở khung luồng của việc.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, PlanStepStatus, PlanStepView, PlanView, RunView } from '../../api/client';
import { useRefDisplay } from './identityDisplay';
import { stripCitations } from './displayText';
import { AgentAvatarBox } from './MessageRow';

type StepStatus = NonNullable<PlanStepStatus>;

const STATUS_TONE: Record<StepStatus, string> = {
  pending: 'text-[var(--muted-foreground)]',
  in_progress: 'text-[var(--blue)]',
  done: 'text-[var(--green)]',
  partial: 'text-[var(--amber)]',
  failed: 'text-[var(--red)]',
};

/** Tên ngắn của một việc giao không theo kế hoạch (D5): câu đầu của brief, bỏ markdown, tối đa `limit` ký tự. */
export function shortTaskTitle(text: string | null | undefined, limit = 60): string {
  const line = (text ?? '').split('\n').map((item) => item.trim()).find(Boolean) ?? '';
  const plain = stripCitations(line).replace(/\*\*|__|`/g, '').replace(/^[#>*\-\s]+/, '').trim();
  const sentence = plain.split(/(?<=[.!?…])\s/)[0].trim().replace(/[\s.!?:;]+$/, '');
  return sentence.length <= limit ? sentence : `${sentence.slice(0, limit - 1).trimEnd()}…`;
}

export function StepCard({ number, title, agentRef, ownerRef, thread, status = 'pending', removed = false, removedIn,
  active = false, onOpen }: {
  /** Số bước của kế hoạch; không có = việc giao ngoài kế hoạch hoặc bước bị bỏ ở bản sửa đổi. */
  number?: number;
  title: string;
  /** Agent được giao bước; null = agent gốc tự làm. */
  agentRef: string | null;
  ownerRef: string;
  /** Luồng của lần giao gần nhất; không có = bước chưa giao hoặc tự làm. */
  thread?: AgentThreadSummary;
  status?: StepStatus;
  removed?: boolean;
  /** Spec 062 (D22): bản kế hoạch bỏ bước này (nhãn "Đã bỏ ở bản n"). */
  removedIn?: number | null;
  active?: boolean;
  onOpen?: (thread: AgentThreadSummary) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const agent = agentRef ?? ownerRef;
  const name = refDisplay(agent).label;
  const openable = !!thread && !!onOpen;
  // Sửa đổi 12/10/2026: thẻ ở luồng chính chỉ còn tên việc + @agent; trạng thái, thời lượng, số bước, số trả lời chỉ ở
  // khung luồng (và dòng kết quả "✓ @agent xong" của vết).
  const body = (
    <>
      {number !== undefined && (
        <span className="flex h-5 w-5 flex-none items-center justify-center rounded-full bg-[var(--secondary)] text-xs font-semibold text-[var(--foreground)]">
          {number}
        </span>
      )}
      <span data-testid="step-card-title" title={title}
        className={`min-w-0 flex-1 truncate font-medium text-[var(--foreground)] ${removed ? 'line-through opacity-60' : ''}`}>
        {title}
      </span>
      {/* Sửa đổi 12/10/2026: bước agent gốc tự làm không ghi "<agent> tự làm". */}
      {agentRef && (
        <span data-testid="step-card-agent" className="flex flex-none items-center gap-1 text-[var(--muted-foreground)]">
          <AgentAvatarBox agentRef={agentRef} size={18} />
          <span className="max-w-[10rem] truncate">@{name}</span>
        </span>
      )}
      {removed && (
        <span data-testid="step-card-removed" className="text-[var(--muted-foreground)]">
          {removedIn ? t('stepCards.removedIn', { revision: removedIn }) : t('stepCards.removed')}
        </span>
      )}
    </>
  );
  const className = `step-card flex w-full min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 rounded-lg border px-2.5 py-1.5 text-left text-[length:var(--chat-small)] ${
    active ? 'border-[var(--blue)] bg-[var(--blue-soft)]' : 'border-[var(--border)] bg-[var(--card)]'} ${
    openable ? 'hover:bg-[var(--secondary)]' : ''} ${!thread && agentRef && status === 'pending' && !removed ? 'opacity-60' : ''}`;
  const label = number !== undefined ? t('stepCards.cardLabel', { number, title, name }) : t('stepCards.taskLabel', { title, name });
  return openable ? (
    <button type="button" className={className} data-testid="step-card" data-status={removed ? 'removed' : thread?.status ?? status}
      aria-label={label} aria-pressed={active} onClick={() => onOpen!(thread!)}>
      {body}
    </button>
  ) : (
    <div className={className} data-testid="step-card" data-status={removed ? 'removed' : status} aria-label={label}>
      {body}
    </div>
  );
}

/** Lần giao gần nhất trong các luồng của một bước (giao lại sau lỗi là lần mới). */
function latestThread(ids: string[] | undefined, byId: Map<string, AgentThreadSummary>): AgentThreadSummary | undefined {
  const found = (ids ?? []).map((id) => byId.get(id)).filter((item): item is AgentThreadSummary => !!item);
  return found.sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at)).pop();
}

/** Một thẻ của khối thẻ bước (Spec 062 D22): bước (trạng thái/luồng hiện tại), số theo thứ tự xuất hiện qua các bản, tên
 * ở bản của thẻ, đã bị bỏ ở bản nào. */
export interface StepCardSpec {
  step: PlanStepView;
  number: number;
  title: string;
  removed: boolean;
  removedIn?: number | null;
}

/** Khối thẻ bước của kế hoạch đã duyệt (`plan` do `PlanCard` đã đọc); chưa có bản duyệt thì không có thẻ (AC 3).
 * `cards` (D22): thẻ của một bản; không có = mọi bước của bản hiện hành + bước đã bỏ (kế hoạch chưa có lịch sử bản). */
export function PlanStepCards({ plan, threads, activeThreadId, onOpen, cards }: {
  plan: PlanView;
  runs: Record<string, RunView>;
  viewer: string;
  threads: AgentThreadSummary[];
  activeThreadId?: string | null;
  onOpen?: (thread: AgentThreadSummary) => void;
  cards?: StepCardSpec[];
}) {
  const { t } = useTranslation();
  const approved = plan.approved;
  if (!approved) return null;
  const byId = new Map(threads.map((thread) => [thread.thread_id, thread]));
  const specs: StepCardSpec[] = cards ?? [
    ...approved.steps.map((step) => ({ step, number: step.number, title: stripCitations(step.title), removed: false })),
    ...(approved.removed_steps ?? []).map((step) => ({ step, number: 0, title: stripCitations(step.title), removed: true })),
  ];
  if (!specs.length) return null;
  return (
    <ol aria-label={t('stepCards.region', { title: stripCitations(approved.title) })} data-testid="plan-step-cards"
      className="mt-3 flex flex-col gap-1.5">
      {specs.map(({ step, number, title, removed, removedIn }) => {
        const thread = latestThread(step.thread_ids, byId);
        return (
          <li key={`${removed ? 'removed' : 'step'}-${step.step_id}`}>
            <StepCard number={number || undefined} title={title} agentRef={step.agent_ref ?? null}
              ownerRef={plan.agent_ref} thread={thread} status={step.status ?? 'pending'} removed={removed}
              removedIn={removedIn} active={!!thread && thread.thread_id === activeThreadId} onOpen={onOpen} />
          </li>
        );
      })}
    </ol>
  );
}

/**
 * Mục D + Spec 062 (D1, D5 sửa đổi 12/10/2026): việc agent gốc giao không gắn bước nào của kế hoạch — thẻ bước không số
 * ("<tên ngắn> · @agent"; tên ngắn = câu đầu của brief, ≤ 60 ký tự). Brief đầy đủ, trạng thái, số trả lời và lượt nhắn tiếp
 * chỉ ở khung luồng. Bấm thẻ mở luồng; `active`: luồng đang mở bên phải.
 */
export function DelegationMessage({ thread, text, active = false, onOpen }: {
  thread: AgentThreadSummary;
  /** Chữ của tin giao việc (brief); hội thoại cũ không có tin thì theo brief của assignment. Chỉ lấy tên ngắn. */
  text?: string | null;
  active?: boolean;
  onOpen: (thread: AgentThreadSummary) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const names = { from: refDisplay(thread.from_agent_ref).label, to: refDisplay(thread.to_agent_ref).label };
  const title = shortTaskTitle((text ?? '').trim() || thread.objective_preview) || t('stepCards.untitled');
  return (
    <section aria-label={t('room.taskRegion', names)} data-testid="task-line" data-thread={thread.thread_id} className="msg-prose">
      <StepCard title={title} agentRef={thread.to_agent_ref} ownerRef={thread.from_agent_ref} thread={thread}
        active={active} onOpen={onOpen} />
    </section>
  );
}
