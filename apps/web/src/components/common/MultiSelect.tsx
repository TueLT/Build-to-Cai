import React, { useId, useCallback, useLayoutEffect, useState } from 'react';
import { ChevronDown } from 'lucide';
import { MorphIcon } from './MorphIcon';
import { useTranslation } from 'react-i18next';
import { usePopoverList } from './usePopoverList';

export interface MultiSelectOption<T = string> {
  value: T;
  label: React.ReactNode;
  sublabel?: React.ReactNode;
  disabled?: boolean;
}

export interface MultiSelectProps<T = string> {
  options: MultiSelectOption<T>[];
  values: T[];
  onChange: (values: T[]) => void;
  placeholder?: string;
  /** Hiện khi `options` rỗng, thay cho listbox — ví dụ "Catalog chưa có mục nào." */
  emptyLabel?: React.ReactNode;
  disabled?: boolean;
  size?: 'sm' | 'md' | 'lg';
  align?: 'left' | 'right';
  /** `auto`: mở lên trên khi phía dưới trigger không đủ chỗ cho menu (ví dụ ô gần đáy màn hình). */
  placement?: 'top' | 'bottom' | 'auto';
  /** false: trigger luôn hiện placeholder — dùng khi mục đã chọn hiển thị ở chỗ khác (chip). */
  showSelectedInTrigger?: boolean;
  /** Nội dung đặt trong khung, trước nút mở — ví dụ chip của mục đã chọn. Có `leading` thì khung
      giãn cao theo nội dung và nút mở chiếm phần còn lại của dòng. Nút bên trong `leading` tự
      chặn keydown nếu không muốn Enter/Space mở menu. */
  leading?: React.ReactNode;
  width?: 'auto' | 'full' | string;
  className?: string;
  menuClassName?: string;
  id?: string;
  'aria-label'?: string;
}

/** Dropdown chọn nhiều — cùng khung nhìn/tương tác với Dropdown (common), khác ở chỗ mỗi lựa chọn
    chỉ bật/tắt một mục và menu không tự đóng sau khi chọn, cho phép chọn liên tiếp nhiều mục.
    Logic mở/đóng, bàn phím, click-outside dùng chung với Dropdown qua usePopoverList. */
export function MultiSelect<T extends string = string>({
  options,
  values,
  onChange,
  placeholder,
  emptyLabel,
  disabled = false,
  size = 'md',
  align = 'left',
  placement = 'bottom',
  showSelectedInTrigger = true,
  leading,
  width = 'auto',
  className = '',
  menuClassName = '',
  id: customId,
  'aria-label': ariaLabel,
}: MultiSelectProps<T>) {
  const reactId = useId();
  const dropdownId = customId || `cai-multiselect-${reactId}`;
  const listboxId = `${dropdownId}-listbox`;

  const selectedOptions = options.filter((opt) => values.includes(opt.value));

  const toggleOption = useCallback(
    (option: MultiSelectOption<T>) => {
      onChange(
        values.includes(option.value)
          ? values.filter((v) => v !== option.value)
          : [...values, option.value]
      );
    },
    [onChange, values]
  );

  const {
    isOpen,
    activeIndex,
    setActiveIndex,
    containerRef,
    triggerRef,
    listboxRef,
    toggle,
    activateOption,
    handleKeyDown,
  } = usePopoverList<MultiSelectOption<T>>({
    options,
    disabled,
    onActivate: toggleOption,
  });

  // Chiều cao menu (max-h-60) + dư cho thanh nút dính đáy vùng cuộn có thể che phần dưới khung nhìn.
  const [openUp, setOpenUp] = useState(placement === 'top');
  useLayoutEffect(() => {
    if (placement !== 'auto') { setOpenUp(placement === 'top'); return; }
    if (!isOpen || !triggerRef.current) return;
    const rect = triggerRef.current.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom;
    setOpenUp(below < 340 && rect.top > below);
  }, [isOpen, placement, triggerRef]);
  const placementClass = openUp ? 'bottom-full mb-1.5' : 'top-full mt-1.5';

  const sizeClasses = {
    sm: 'h-7 px-2 text-xs gap-1.5',
    md: 'h-8 px-2.5 text-xs gap-2',
    lg: 'h-9 px-3 text-sm gap-2.5',
  }[size];

  // Có `leading`: khung viền bọc cả leading lẫn nút; nút không viền, cao nhỏ hơn để khung một dòng
  // vẫn bằng chiều cao trigger thường (viền 2px + padding 6px).
  const leadingSizeClasses = {
    sm: 'h-5 px-1 text-xs gap-1.5',
    md: 'h-6 px-1.5 text-xs gap-2',
    lg: 'h-7 px-2 text-sm gap-2.5',
  }[size];
  const boxClasses = 'rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)] hover:border-[var(--connector)] transition-colors';

  const { t } = useTranslation();
  const widthStyle = width === 'full' ? 'w-full' : width === 'auto' ? 'w-auto' : width;

  const showPlaceholder = selectedOptions.length === 0 || !showSelectedInTrigger;
  const triggerLabel =
    showPlaceholder
      ? placeholder ?? t('common.selectPlaceholder')
      : selectedOptions.length <= 2
      ? selectedOptions.map((opt) => opt.label).reduce<React.ReactNode[]>(
          (acc, label, idx) => (idx === 0 ? [label] : [...acc, ', ', label]),
          []
        )
      : t('common.selectedCount', { count: selectedOptions.length });

  const trigger = (
    <button
      ref={triggerRef}
      type="button"
      id={dropdownId}
      disabled={disabled}
      onClick={toggle}
      aria-haspopup="listbox"
      aria-expanded={isOpen}
      aria-controls={listboxId}
      aria-label={ariaLabel}
      className={`flex items-center justify-between focus:outline-none disabled:cursor-not-allowed cursor-pointer ${
        leading === undefined
          ? `${boxClasses} focus-visible:ring-1 focus-visible:ring-[var(--ring)] disabled:opacity-50 ${sizeClasses} ${width === 'full' ? 'w-full' : ''}`
          : `flex-1 min-w-[6rem] rounded-[var(--radius-sm)] ${leadingSizeClasses}`
      }`}
    >
      <span className={`truncate font-medium text-left ${showPlaceholder ? 'text-[var(--muted-foreground)]' : ''}`}>
        {triggerLabel}
      </span>
      <div className="flex items-center gap-1.5 ml-2 flex-none">
        <MorphIcon
          icon={ChevronDown}
          size={size === 'sm' ? 12 : 14}
          className={`text-[var(--muted-foreground)] transition-transform duration-150 ${isOpen ? 'rotate-180' : ''}`}
        />
      </div>
    </button>
  );

  return (
    <div
      ref={containerRef}
      className={`relative inline-block text-left ${widthStyle} ${className}`}
      onKeyDown={handleKeyDown}
    >
      {leading === undefined ? trigger : (
        // Bấm vào khoảng trống của khung (ngoài các nút) cũng mở menu như bấm vào nút mở.
        <div
          className={`flex flex-wrap items-center gap-1 p-[3px] has-[:focus-visible]:ring-1 has-[:focus-visible]:ring-[var(--ring)] ${boxClasses} ${
            disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
          }`}
          onClick={(e) => {
            if ((e.target as Element).closest('button')) return;
            toggle();
            triggerRef.current?.focus();
          }}
        >
          {leading}
          {trigger}
        </div>
      )}

      {isOpen && options.length === 0 && emptyLabel !== undefined && (
        <div
          className={`absolute z-50 min-w-[220px] rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--card)] p-3 shadow-lg animate-fadeIn text-xs text-[var(--muted-foreground)] ${placementClass} ${align === 'right' ? 'right-0' : 'left-0'} ${width === 'full' ? 'w-full' : ''}`}
        >
          {emptyLabel}
        </div>
      )}

      {isOpen && options.length > 0 && (
        <ul
          ref={listboxRef}
          id={listboxId}
          role="listbox"
          aria-multiselectable="true"
          aria-labelledby={dropdownId}
          tabIndex={-1}
          className={`absolute z-50 min-w-[220px] max-h-60 overflow-y-auto rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--card)] p-1 shadow-lg backdrop-blur-sm animate-fadeIn ${placementClass} ${align === 'right' ? 'right-0' : 'left-0'} ${width === 'full' ? 'w-full' : ''} ${menuClassName}`}
        >
          {options.map((option, idx) => {
            const isSelected = values.includes(option.value);
            const isActive = idx === activeIndex;

            return (
              <li
                key={String(option.value)}
                role="option"
                aria-selected={isSelected}
                aria-disabled={option.disabled}
                onClick={() => activateOption(option)}
                onMouseEnter={() => !option.disabled && setActiveIndex(idx)}
                className={`flex items-start gap-2 px-2.5 py-1.5 rounded-[var(--radius-md)] text-xs cursor-pointer select-none transition-colors ${
                  option.disabled
                    ? 'opacity-40 cursor-not-allowed text-[var(--muted-foreground)]'
                    : isActive
                    ? 'bg-[var(--secondary)] text-[var(--foreground)]'
                    : 'text-[var(--foreground)]'
                }`}
              >
                <input
                  type="checkbox"
                  className="mt-0.5 flex-none pointer-events-none"
                  checked={isSelected}
                  disabled={option.disabled}
                  readOnly
                  tabIndex={-1}
                />
                <div className="min-w-0 flex-1">
                  <div className={`truncate leading-tight ${isSelected ? 'font-semibold text-[var(--selected)]' : 'font-medium'}`}>
                    {option.label}
                  </div>
                  {option.sublabel && (
                    <div className="truncate text-xs leading-tight mt-0.5 text-[var(--muted-foreground)]">
                      {option.sublabel}
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
