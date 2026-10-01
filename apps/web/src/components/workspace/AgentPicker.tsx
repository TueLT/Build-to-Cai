import React, { useCallback, useId } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, ChevronDown, Pin } from 'lucide';
import type { AgentOption } from '../../api/useDirectory';
import { usePinnedAgents } from '../../api/usePinnedAgents';
import { usePopoverList } from '../common/usePopoverList';
import { MorphIcon } from '../common/MorphIcon';

/**
 * Bộ chọn agent đích đặt trong khung soạn (như bộ chọn model), chỉ dùng khi mở hội thoại mới. Agent đã ghim (Spec 040,
 * lưu trên server theo tài khoản) đứng đầu danh sách; ghim/bỏ ghim ngay trên từng dòng. Đủ giới hạn ghim thì ghi rõ lý do
 * bằng chữ trong danh sách (màn cảm ứng không có tooltip).
 */
export function AgentPicker({ agents, value, onChange }: {
  agents: AgentOption[];
  value: string;
  onChange: (agentId: string) => void;
}) {
  const { t } = useTranslation();
  const pinned = usePinnedAgents();
  const listboxId = `agent-picker-${useId()}`;
  // Agent ghim theo thứ tự ghim, rồi các agent còn lại; agent ghim không còn trong danh bạ thì bỏ qua.
  const options = [
    ...pinned.pins.flatMap((id) => agents.filter((agent) => agent.agent_id === id)),
    ...agents.filter((agent) => !pinned.isPinned(agent.agent_id)),
  ];
  const selected = agents.find((agent) => agent.agent_id === value);
  const activate = useCallback((agent: AgentOption) => onChange(agent.agent_id), [onChange]);
  const list = usePopoverList<AgentOption & { disabled?: boolean }>({
    options,
    closeOnActivate: true,
    onActivate: activate,
    getInitialActiveIndex: () => options.findIndex((agent) => agent.agent_id === value),
  });

  // Phím trên nút ghim (Enter/Space bấm nút, Tab đi qua các nút ghim) không bị điều hướng danh sách nuốt; Esc vẫn đóng.
  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === 'Tab') return;
    if (event.key !== 'Escape' && (event.target as HTMLElement).dataset.pinToggle) return;
    list.handleKeyDown(event);
  };

  return (
    <div
      ref={list.containerRef}
      className="relative min-w-0 flex-none"
      onKeyDown={onKeyDown}
      onBlur={(event) => {
        if (list.isOpen && !list.containerRef.current?.contains(event.relatedTarget as Node | null)) list.close();
      }}
    >
      <button
        ref={list.triggerRef}
        type="button"
        onClick={list.toggle}
        aria-haspopup="listbox"
        aria-expanded={list.isOpen}
        aria-controls={listboxId}
        aria-activedescendant={list.isOpen && list.activeIndex >= 0 ? `${listboxId}-${list.activeIndex}` : undefined}
        aria-label={t('conversation.targetAgent')}
        title={selected?.agent_id}
        className="flex h-7 max-w-[11rem] items-center gap-1 rounded-full px-2.5 text-xs font-medium text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)]"
      >
        <span className="truncate">{selected?.name ?? t('conversation.chooseAgent')}</span>
        <MorphIcon icon={ChevronDown} size={12} className={`flex-none transition-transform ${list.isOpen ? 'rotate-180' : ''}`} />
      </button>

      {list.isOpen && (
        // tabIndex -1: bấm vào vùng trống của popover vẫn giữ focus bên trong, onBlur không đóng nhầm.
        <div tabIndex={-1} className="absolute bottom-full right-0 z-30 mb-2 w-72 max-w-[calc(100vw-2rem)] overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--card)] shadow-lg outline-none">
          <ul ref={list.listboxRef} id={listboxId} role="listbox" aria-label={t('conversation.targetAgent')}
            className="max-h-64 overflow-y-auto p-1">
            {options.map((agent, index) => {
              const isSelected = agent.agent_id === value;
              const isPinned = pinned.isPinned(agent.agent_id);
              const blocked = !isPinned && pinned.isFull;
              return (
                <li key={agent.agent_id} role="none"
                  className={`flex items-center gap-1 rounded-lg ${index === list.activeIndex ? 'bg-[var(--secondary)]' : ''}`}>
                  <div
                    id={`${listboxId}-${index}`}
                    role="option"
                    tabIndex={-1}
                    aria-selected={isSelected}
                    onClick={() => list.activateOption(agent)}
                    onMouseEnter={() => list.setActiveIndex(index)}
                    className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 px-2.5 py-1.5 text-left outline-none"
                  >
                    <span className="min-w-0 flex-1">
                      <span className={`block truncate text-xs font-medium ${isSelected ? 'text-[var(--blue)]' : 'text-[var(--foreground)]'}`}>
                        {agent.name}
                      </span>
                      <span className="block truncate text-[10px] text-[var(--muted-foreground)]">{agent.agent_id}</span>
                    </span>
                    {isSelected && <MorphIcon icon={Check} size={14} className="flex-none text-[var(--blue)]" />}
                  </div>
                  <button
                    type="button"
                    data-pin-toggle="true"
                    aria-pressed={isPinned}
                    aria-label={t(isPinned ? 'nav.unpinAgent' : 'nav.pinAgent', { name: agent.name })}
                    disabled={blocked}
                    onClick={() => void pinned.togglePin(agent.agent_id)}
                    className={`mr-1 flex h-7 w-7 flex-none items-center justify-center rounded-md transition disabled:cursor-not-allowed disabled:opacity-30 ${isPinned
                      ? 'text-[var(--blue)] hover:bg-[var(--blue-soft)]'
                      : 'text-[var(--muted-foreground)] hover:bg-[var(--card)] hover:text-[var(--foreground)]'}`}
                  >
                    <MorphIcon icon={Pin} size={14} />
                  </button>
                </li>
              );
            })}
          </ul>
          {pinned.isFull && (
            <p className="border-t border-[var(--border)] px-3 py-2 text-[11px] leading-4 text-[var(--muted-foreground)]">
              {t('conversation.pinned.limit', { max: pinned.maxPins })}
            </p>
          )}
          {pinned.error && (
            <p role="alert" className="border-t border-[var(--border)] px-3 py-2 text-[11px] leading-4 text-[var(--red)]">
              {t('conversation.pinned.saveFailed')} {pinned.error.message}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
