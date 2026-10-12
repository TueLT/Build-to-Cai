import React, { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { RoomMemberView } from '../../api/client';
import type { AgentOption } from '../../api/useDirectory';
import { AgentRefAvatar } from './AgentAvatar';
import { PersonAvatar } from './MessageRow';

/** Token "@…" đang gõ ở cuối ô nhập (sau khoảng trắng hoặc ở đầu). */
const MENTION_QUERY = /(^|\s)@([^\s@]*)$/;
/** Ký tự nối tiếp tên (chữ/số): "@<tên>" theo sau bởi ký tự này là một tên khác dài hơn, không phải tên này. */
const NAME_CHAR = /[\p{L}\p{N}_]/u;

/**
 * Spec 055 §4 (Q17/Q26): gõ "@" trong khung soạn để nhắc một agent → tin thành việc mới giao thẳng agent đó (backend kiểm
 * agent thuộc hội thoại và `agent.execute`). Chọn agent chèn "@<tên> "; khi gửi, ref đi kèm được đọc từ chính chữ sắp gửi
 * (`mentionsFor`), nên "@<tên>" dán vào hay gõ tay cũng nhận như chọn từ danh sách. Nhiều agent được @ → mỗi agent một việc (`request_ids`); phòng không @ agent nào → chỉ là tin giữa người (`status = posted`).
 * Phòng (Spec 055 §6): `agents` là agent của phòng, `members` là thành viên phòng (ref `user:<id>`, người được @ nhận
 * thông báo; không tạo việc). Phản hồi #15: agent chính đứng đầu, rồi agent khác, rồi người. Bản tối giản (user yêu cầu
 * 07/10): không dòng hướng dẫn, không tiêu đề nhóm, không mô tả, không nhãn "chính" — mỗi mục chỉ avatar · tên.
 */
type MentionOption = { ref: string; label: string; agent?: AgentOption; member?: RoomMemberView };

export function useMentionPicker({ value, setValue, agents, members = [], leadAgentId }: {
  value: string;
  setValue: (value: string) => void;
  agents: AgentOption[];
  members?: RoomMemberView[];
  /** Agent chính của phòng/hội thoại: đứng đầu danh sách. */
  leadAgentId?: string;
}) {
  const { t } = useTranslation();
  const listId = useId();
  const [activeIndex, setActiveIndex] = useState(0);
  const [dismissedFor, setDismissedFor] = useState<string | null>(null);
  const listRef = useRef<HTMLUListElement>(null);

  const match = MENTION_QUERY.exec(value);
  const query = match ? match[2] : null;
  const needle = (query ?? '').toLowerCase();
  const orderedAgents = [...agents].sort((a, b) => Number(b.agent_id === leadAgentId) - Number(a.agent_id === leadAgentId));
  const options: MentionOption[] = [
    ...orderedAgents.map((agent) => ({ ref: `agent:${agent.agent_id}`, label: agent.name || agent.agent_id, agent })),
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
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (!open) return;
    if (event.key === 'Escape') { event.preventDefault(); setDismissedFor(value); return; }
    if (!items.length) return;
    if (event.key === 'ArrowDown') { event.preventDefault(); setActiveIndex((index) => (index + 1) % items.length); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActiveIndex((index) => (index - 1 + items.length) % items.length); }
    else if (event.key === 'Enter' || event.key === 'Tab') { event.preventDefault(); choose(items[activeIndex]); }
  };

  /**
   * Ref được @ trong chữ sắp gửi, theo thứ tự xuất hiện, không lặp. Mỗi "@" (ở đầu hoặc sau khoảng trắng) khớp tên dài
   * nhất bắt đầu tại đó, để "@A01 Quản lý đội xe" không bị nhận nhầm thành một tên ngắn hơn trùng phần đầu. F16 (sửa đổi
   * 12/10/2026): agent còn nhận theo tên ngắn gõ tay — từ đầu của tên khi chỉ một agent có từ đó ("@A01 …"), hoặc agent_id.
   */
  const mentionsFor = (text: string) => {
    const firstWord = (label: string) => (label.includes(' ') ? label.split(' ')[0] : '');
    const firstWords = options.filter((option) => option.agent).map((option) => firstWord(option.label));
    const names = options.flatMap((option) => [
      { name: option.label, ref: option.ref },
      ...(option.agent ? [
        { name: option.agent.agent_id, ref: option.ref },
        ...(firstWord(option.label) && firstWords.filter((word) => word === firstWord(option.label)).length === 1
          ? [{ name: firstWord(option.label), ref: option.ref }] : []),
      ] : []),
    ]).filter((item) => item.name).sort((a, b) => b.name.length - a.name.length);
    const refs: string[] = [];
    for (let at = text.indexOf('@'); at !== -1; at = text.indexOf('@', at + 1)) {
      if (at > 0 && !/\s/.test(text[at - 1])) continue;
      const hit = names.find((item) => text.startsWith(item.name, at + 1)
        && !NAME_CHAR.test(text.charAt(at + 1 + item.name.length)));
      if (hit && !refs.includes(hit.ref)) refs.push(hit.ref);
    }
    return refs;
  };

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
      {items.length === 0 ? (
        <p className="px-3 py-2.5 text-[length:var(--chat-small)] text-[var(--muted-foreground)]">{t('steer.mentionEmpty', { query })}</p>
      ) : (
        <ul ref={listRef} id={listId} role="listbox" aria-label={t('steer.mentionList')} className="no-scrollbar max-h-64 overflow-y-auto p-1">
          {items.map((option, index) => (
            <li
              key={option.ref}
              id={optionId(index)}
              role="option"
              aria-selected={index === activeIndex}
              data-ref={option.ref}
              onMouseEnter={() => setActiveIndex(index)}
              onMouseDown={(event) => { event.preventDefault(); choose(option); }}
              className={`flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[length:var(--chat-small)] text-[var(--foreground)] ${
                index === activeIndex ? 'bg-[var(--secondary)]' : ''}`}
            >
              {option.member ? <PersonAvatar refId={option.member.principal_id} size={20} />
                : <AgentRefAvatar agentRef={option.agent!.agent_id} size={18} />}
              <span className="min-w-0 truncate font-medium">{option.label}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  ) : null;

  return { open, menu, onKeyDown, inputProps, mentionsFor };
}
