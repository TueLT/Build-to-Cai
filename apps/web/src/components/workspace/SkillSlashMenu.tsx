import React, { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Sparkles } from 'lucide';
import type { SkillOption } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { LoadingText } from '../common/Loading';

/** Skill của agent đích: `skill_options` của `GET /agents/{id}/configuration`, chỉ những skill đang bind. */
export type LoadSkills = (agentId: string, signal: AbortSignal) => Promise<SkillOption[]>;

type SkillState =
  | { status: 'idle' }
  | { status: 'loading'; agentId: string }
  | { status: 'ready'; agentId: string; items: SkillOption[] }
  | { status: 'error'; agentId: string };

/**
 * Menu "/" của thanh chat: gõ "/" ở đầu ô nhập để xem skill của agent đích, lọc theo chữ gõ sau "/"
 * (khớp id, tên hoặc mô tả). Skill chỉ tải khi menu mở lần đầu cho mỗi agent. Chọn skill chèn
 * "/<skill_id> " vào đầu tin nhắn; runtime đưa skill đó lên đầu prompt của run (platform-core §1 Skill).
 */
export function useSkillSlashMenu({ value, setValue, agentId, loadSkills }: {
  value: string;
  setValue: (value: string) => void;
  agentId: string;
  loadSkills?: LoadSkills;
}) {
  const { t } = useTranslation();
  const listId = useId();
  const [skills, setSkills] = useState<SkillState>({ status: 'idle' });
  const [activeIndex, setActiveIndex] = useState(0);
  const [dismissedFor, setDismissedFor] = useState<string | null>(null);
  const listRef = useRef<HTMLUListElement>(null);

  const query = /^\/(\S*)$/.exec(value)?.[1] ?? null;
  const open = query !== null && dismissedFor !== value && Boolean(agentId);
  // Ghi nhớ agent đã gọi để việc đổi state loading không hủy chính request đang chạy.
  const requestedAgent = useRef<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);

  useEffect(() => {
    if (!open || requestedAgent.current === agentId) return;
    requestedAgent.current = agentId;
    if (!loadSkills) { setSkills({ status: 'ready', agentId, items: [] }); return; }
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    setSkills({ status: 'loading', agentId });
    loadSkills(agentId, current.signal)
      .then((items) => { if (!current.signal.aborted) setSkills({ status: 'ready', agentId, items }); })
      .catch(() => {
        if (current.signal.aborted) return;
        requestedAgent.current = null; // lần gõ "/" sau thử lại
        setSkills({ status: 'error', agentId });
      });
  }, [open, agentId, loadSkills]);

  const needle = (query ?? '').toLowerCase();
  const items = skills.status === 'ready' && skills.agentId === agentId
    ? skills.items.filter((skill) => `${skill.skill_id} ${skill.name} ${skill.description}`.toLowerCase().includes(needle))
    : [];

  useEffect(() => { setActiveIndex(0); }, [query]);
  useEffect(() => {
    listRef.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' });
  }, [activeIndex]);

  const choose = (skill: SkillOption) => setValue(`/${skill.skill_id} `);

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (!open) return;
    if (event.key === 'Escape') { event.preventDefault(); setDismissedFor(value); return; }
    if (!items.length) return;
    if (event.key === 'ArrowDown') { event.preventDefault(); setActiveIndex((index) => (index + 1) % items.length); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActiveIndex((index) => (index - 1 + items.length) % items.length); }
    else if (event.key === 'Enter' || event.key === 'Tab') { event.preventDefault(); choose(items[activeIndex]); }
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
      <div className="flex items-center justify-between border-b border-[var(--border)] px-3 py-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
        <span>{t('conversation.skillsOf')} <span className="font-mono normal-case tracking-normal">{agentId}</span></span>
        <span className="font-normal normal-case tracking-normal">{t('conversation.skillHelp')}</span>
      </div>
      {skills.status === 'loading' || skills.status === 'idle' ? (
        <LoadingText label={t('conversation.skillsLoading')} className="px-3 py-2.5" />
      ) : skills.status === 'error' ? (
        <p className="px-3 py-2.5 text-xs text-[var(--red)]">{t('conversation.skillsError')}</p>
      ) : items.length === 0 ? (
        <p className="px-3 py-2.5 text-xs text-[var(--muted-foreground)]">
          {query ? t('conversation.skillsNoMatch', { query }) : t('conversation.skillsEmpty')}
        </p>
      ) : (
        <ul ref={listRef} id={listId} role="listbox" aria-label={t('conversation.skillList')} className="no-scrollbar max-h-56 overflow-y-auto p-1">
          {items.map((skill, index) => (
            <li
              key={skill.skill_id}
              id={optionId(index)}
              role="option"
              aria-selected={index === activeIndex}
              onMouseEnter={() => setActiveIndex(index)}
              onMouseDown={(event) => { event.preventDefault(); choose(skill); }}
              className={`flex cursor-pointer items-start gap-2 rounded-lg px-2.5 py-1.5 text-[13px] ${
                index === activeIndex ? 'bg-[var(--secondary)] text-[var(--foreground)]' : 'text-[var(--foreground)]'
              }`}
            >
              <MorphIcon icon={Sparkles} size={13} className="mt-1 flex-none text-[var(--muted-foreground)]" />
              <span className="min-w-0">
                <span className="block">
                  <span className="font-mono text-[12px]">/{skill.skill_id}</span>
                  {skill.name && skill.name !== skill.skill_id && <span className="ml-2 font-medium">{skill.name}</span>}
                </span>
                {skill.description && (
                  <span className="block truncate text-xs text-[var(--muted-foreground)]">{skill.description}</span>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  ) : null;

  return { open, menu, onKeyDown, inputProps };
}
