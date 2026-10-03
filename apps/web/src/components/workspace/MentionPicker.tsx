import React, { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { RoomMemberView } from '../../api/client';
import type { AgentOption } from '../../api/useDirectory';
import { AgentRefAvatar } from './AgentAvatar';
import { MemberBadge } from './RoomParts';

/** Token "@…" đang gõ ở cuối ô nhập (sau khoảng trắng hoặc ở đầu). */
const MENTION_QUERY = /(^|\s)@([^\s@]*)$/;

/**
 * Spec 055 §4 (Q17/Q26): gõ "@" trong khung soạn để nhắc một agent → tin thành việc mới giao thẳng agent đó (backend kiểm
 * agent thuộc hội thoại và `agent.execute`). Chọn agent chèn "@<tên> " và nhớ ref `agent:<id>`; khi gửi, chỉ ref mà
 * "@<tên>" còn trong chữ mới đi kèm (`mentionsFor`). Mỗi tin một agent ở v1 (nhiều hơn → 422 `multiple_agent_mentions`).
 * Phòng (Spec 055 §6): `agents` là agent của phòng, `members` là thành viên phòng (ref `user:<id>`, người được @ nhận
 * thông báo; không tạo việc).
 */
type MentionOption = { ref: string; label: string; agent?: AgentOption; member?: RoomMemberView };

export function useMentionPicker({ value, setValue, agents, members = [] }: {
  value: string;
  setValue: (value: string) => void;
  agents: AgentOption[];
  members?: RoomMemberView[];
}) {
  const { t } = useTranslation();
  const listId = useId();
  const [activeIndex, setActiveIndex] = useState(0);
  const [dismissedFor, setDismissedFor] = useState<string | null>(null);
  const [picked, setPicked] = useState<{ label: string; ref: string }[]>([]);
  const listRef = useRef<HTMLUListElement>(null);

  const match = MENTION_QUERY.exec(value);
  const query = match ? match[2] : null;
  const needle = (query ?? '').toLowerCase();
  const options: MentionOption[] = [
    ...agents.map((agent) => ({ ref: `agent:${agent.agent_id}`, label: agent.name || agent.agent_id, agent })),
    ...members.map((member) => ({ ref: `user:${member.principal_id}`, label: member.display_name, member })),
  ];
  const items = query === null ? [] : options.filter((option) =>
    `${option.ref.replace(/^(agent|user):/, '')} ${option.label}`.toLowerCase().includes(needle));
  const open = query !== null && options.length > 0 && dismissedFor !== value;

  useEffect(() => { setActiveIndex(0); }, [query]);
  useEffect(() => {
    listRef.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest' });
  }, [activeIndex]);

  const choose = (option: MentionOption) => {
    setValue(value.replace(MENTION_QUERY, `$1@${option.label} `));
    setPicked((items) => [...items.filter((item) => item.ref !== option.ref), { label: option.label, ref: option.ref }]);
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (!open) return;
    if (event.key === 'Escape') { event.preventDefault(); setDismissedFor(value); return; }
    if (!items.length) return;
    if (event.key === 'ArrowDown') { event.preventDefault(); setActiveIndex((index) => (index + 1) % items.length); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActiveIndex((index) => (index - 1 + items.length) % items.length); }
    else if (event.key === 'Enter' || event.key === 'Tab') { event.preventDefault(); choose(items[activeIndex]); }
  };

  /** Ref được @ còn trong chữ sắp gửi (người dùng có thể đã xóa "@<tên>"). */
  const mentionsFor = (text: string) => picked.filter((item) => text.includes(`@${item.label}`)).map((item) => item.ref);
  const reset = () => setPicked([]);

  const optionId = (index: number) => `${listId}-option-${index}`;
  const inputProps = {
    role: 'combobox',
    'aria-autocomplete': 'list' as const,
    'aria-expanded': open,
    'aria-controls': open ? listId : undefined,
    'aria-activedescendant': open && items.length ? optionId(activeIndex) : undefined,
  };

  const menu = open ? (
    <div className="absolute bottom-full left-0 right-0 z-30 mb-2 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-lg">
      <div className="border-b border-[var(--border)] px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
        {t('steer.mentionHelp')}
      </div>
      {items.length === 0 ? (
        <p className="px-3 py-2.5 text-xs text-[var(--muted-foreground)]">{t('steer.mentionEmpty', { query })}</p>
      ) : (
        <ul ref={listRef} id={listId} role="listbox" aria-label={t('steer.mentionList')} className="no-scrollbar max-h-56 overflow-y-auto p-1">
          {items.map((option, index) => (
            <li
              key={option.ref}
              id={optionId(index)}
              role="option"
              aria-selected={index === activeIndex}
              onMouseEnter={() => setActiveIndex(index)}
              onMouseDown={(event) => { event.preventDefault(); choose(option); }}
              className={`flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[13px] text-[var(--foreground)] ${
                index === activeIndex ? 'bg-[var(--secondary)]' : ''}`}
            >
              {option.member ? <MemberBadge member={option.member} size={16} />
                : <AgentRefAvatar agentRef={option.agent!.agent_id} size={16} />}
              <span className="font-medium">{option.label}</span>
              {option.agent?.name && (
                <span className="truncate font-mono text-[11px] text-[var(--muted-foreground)]">{option.agent.agent_id}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  ) : null;

  return { open, menu, onKeyDown, inputProps, mentionsFor, reset };
}
