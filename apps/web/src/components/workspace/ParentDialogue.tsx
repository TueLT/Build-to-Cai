/**
 * Trao đổi con ↔ cha (Spec 055 §5): câu agent nhận việc hỏi agent giao việc (`ask_parent`, "A02 → @A01") và câu trả lời
 * (`answer_child`, "A01 → @A02"), cùng nhãn "tiếp nối việc trước" khi việc liên kết việc cũ của cùng agent. Thành phần nhỏ,
 * tách riêng để dòng thời gian của phòng (Spec 055 slice 1) gắn lại; trạng thái "A02 đang hỏi A01" đi qua nhãn holder
 * `parent_answer` của trao đổi.
 */
import { useTranslation } from 'react-i18next';
import { CornerDownRight, Link2, MessageCircleQuestion } from 'lucide';
import type { AgentThreadItem, AgentThreadSummary } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { Markdown } from '../common/Markdown';

export function isParentDialogue(kind: string): boolean {
  return kind === 'ask_parent' || kind === 'answer_child';
}

/** Một câu hỏi/câu trả lời giữa agent nhận việc và agent giao việc (chỉ xem). */
export function ParentDialogueItem({ item, name }: { item: AgentThreadItem; name: (ref: string) => string }) {
  const { t } = useTranslation();
  const asking = item.kind === 'ask_parent';
  const label = t(asking ? 'threads.dialogue.asked' : 'threads.dialogue.answered',
    { from: name(item.author_ref), to: name(item.to_agent_ref ?? '') });
  return (
    <article data-testid="parent-dialogue" data-kind={item.kind} aria-label={label} className="flex min-w-0 flex-col gap-1">
      <div className="flex min-w-0 items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
        <MorphIcon icon={asking ? MessageCircleQuestion : CornerDownRight} size={13}
          className={`flex-none ${asking ? 'text-[var(--amber)]' : 'text-[var(--blue)]'}`} />
        <span className="min-w-0 truncate font-medium text-[var(--foreground)]">{label}</span>
      </div>
      {item.text && <Markdown className="pl-5 text-[13px] leading-relaxed text-[var(--foreground)]">{item.text}</Markdown>}
    </article>
  );
}

/** "tiếp nối việc trước": việc này liên kết việc đã xong của cùng agent trong hội thoại (`reference_assignment_ids`).
 * Spec 066 §4: việc tiếp nối theo `continue_task` (có `thread_root_id`) nằm trong luồng của chuỗi — nhãn chỉ ở đầu đoạn
 * của nó (`inChain`); liên kết tự động cũ (không `thread_root_id`) vẫn hiện ở meta như trước. */
export function ContinuesPreviousWork({ thread, className = '', inChain = false }: {
  thread: AgentThreadSummary;
  className?: string;
  inChain?: boolean;
}) {
  const { t } = useTranslation();
  if (inChain ? !thread.thread_root_id : !thread.reference_assignment_ids?.length || !!thread.thread_root_id) return null;
  return (
    <span data-testid="continues-previous" className={`flex flex-none items-center gap-1 text-[length:var(--chat-meta)] text-[var(--muted-foreground)] ${className}`}>
      <MorphIcon icon={Link2} size={11} className="flex-none" />{t('threads.dialogue.continues')}
    </span>
  );
}
