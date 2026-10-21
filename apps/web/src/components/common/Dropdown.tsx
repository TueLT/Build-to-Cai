import React, { useId, useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronDown, Check } from 'lucide';
import { MorphIcon } from './MorphIcon';
import { usePopoverList } from './usePopoverList';

export interface DropdownOption<T = string> {
  value: T;
  label: React.ReactNode;
  /** Nhãn trên nút khi option này đang chọn, nếu khác nhãn trong menu (vd. "—" trên nút, "Chưa khai" trong menu). */
  triggerLabel?: React.ReactNode;
  sublabel?: React.ReactNode;
  icon?: React.ReactNode;
  badge?: React.ReactNode;
  disabled?: boolean;
  /** Tên nhóm: option liền nhau cùng nhóm hiện dưới một dòng tiêu đề nhỏ, các nhóm ngăn bằng một vạch mảnh. */
  group?: string;
}

export interface DropdownProps<T = string> {
  options: DropdownOption<T>[];
  value?: T;
  onChange?: (value: T) => void;
  placeholder?: string;
  disabled?: boolean;
  size?: 'sm' | 'md' | 'lg';
  /** `ghost`: nút trigger không viền/nền, chỉ có nền khi rê chuột (thanh trên cùng). Mặc định `outline`. */
  variant?: 'outline' | 'ghost';
  align?: 'left' | 'right';
  placement?: 'top' | 'bottom';
  showCheckmark?: boolean;
  /** Cỡ chữ của menu: `xs` (mặc định) hoặc `sm` cho màn thoáng như đăng nhập. */
  menuTextSize?: 'xs' | 'sm';
  width?: 'auto' | 'full' | string;
  className?: string;
  menuClassName?: string;
  id?: string;
  'aria-label'?: string;
  renderTrigger?: (props: {
    selectedOption?: DropdownOption<T>;
    isOpen: boolean;
    disabled?: boolean;
    toggle: () => void;
  }) => React.ReactNode;
}

export function Dropdown<T extends string = string>({
  options,
  value,
  onChange,
  placeholder,
  disabled = false,
  size = 'md',
  variant = 'outline',
  align = 'left',
  placement = 'bottom',
  showCheckmark = false,
  menuTextSize = 'xs',
  width = 'auto',
  className = '',
  menuClassName = '',
  id: customId,
  'aria-label': ariaLabel,
  renderTrigger,
}: DropdownProps<T>) {
  const { t } = useTranslation();
  const placeholderText = placeholder ?? t('common.selectPlaceholder');
  const reactId = useId();
  const dropdownId = customId || `cai-dropdown-${reactId}`;
  const listboxId = `${dropdownId}-listbox`;

  const selectedOption = options.find((opt) => opt.value === value);
  // WCAG 2.5.3 (Label in Name): tên của nút phải chứa chữ đang hiện trên nút, nên nhãn riêng (`aria-label`) đi kèm giá trị
  // đang chọn: "Agent đích: Điều phối rà soát kho".
  const visibleText = selectedOption ? (selectedOption.triggerLabel ?? selectedOption.label) : placeholderText;
  const visibleString = typeof visibleText === 'string' ? visibleText : null;
  const triggerName = !ariaLabel ? (visibleString ?? placeholderText)
    : visibleString && !ariaLabel.includes(visibleString) ? `${ariaLabel}: ${visibleString}` : ariaLabel;

  const handleSelect = useCallback(
    (option: DropdownOption<T>) => {
      onChange?.(option.value);
    },
    [onChange]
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
  } = usePopoverList<DropdownOption<T>>({
    options,
    disabled,
    closeOnActivate: true,
    onActivate: handleSelect,
    getInitialActiveIndex: () => options.findIndex((opt) => opt.value === value),
  });

  const sizeClasses = {
    sm: 'h-7 px-2 text-xs gap-1.5',
    md: 'h-8 px-2.5 text-xs gap-2',
    lg: 'h-9 px-3 text-sm gap-2.5',
  }[size];

  const widthStyle = width === 'full' ? 'w-full' : width === 'auto' ? 'w-auto' : width;

  return (
    <div
      ref={containerRef}
      className={`relative inline-block text-left ${widthStyle} ${className}`}
      onKeyDown={handleKeyDown}
    >
      {/* Trigger */}
      {renderTrigger ? (
        renderTrigger({ selectedOption, isOpen, disabled, toggle })
      ) : (
        <button
          ref={triggerRef}
          type="button"
          id={dropdownId}
          disabled={disabled}
          onClick={toggle}
          aria-haspopup="listbox"
          aria-expanded={isOpen}
          aria-controls={listboxId}
          aria-label={triggerName}
          className={`flex items-center justify-between rounded-[var(--radius-md)] text-[var(--foreground)] transition-colors focus:outline-none ${
            variant === 'ghost' ? 'hover:bg-[var(--secondary)]' : 'border border-[var(--border)] bg-[var(--background)] hover:border-[var(--connector)]'
          }  focus-visible:ring-1 focus-visible:ring-[var(--ring)] disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer ${sizeClasses} ${
            width === 'full' ? 'w-full' : ''
          }`}
        >
          <div className="flex items-center gap-2 truncate">
            {selectedOption?.icon && (
              <span className="flex-none text-[var(--muted-foreground)]">
                {selectedOption.icon}
              </span>
            )}
            <span className={`truncate font-medium ${!selectedOption ? 'text-[var(--muted-foreground)]' : ''}`}>
              {selectedOption ? (selectedOption.triggerLabel ?? selectedOption.label) : placeholderText}
            </span>
          </div>

          <div className="flex items-center gap-1.5 ml-2 flex-none">
            <MorphIcon
              icon={ChevronDown}
              size={size === 'sm' ? 12 : 14}
              className={`text-[var(--muted-foreground)] transition-transform duration-150 ${
                isOpen ? 'rotate-180' : ''
              }`}
            />
          </div>
        </button>
      )}

      {/* Dropdown Menu */}
      {isOpen && (
        <ul
          ref={listboxRef}
          id={listboxId}
          role="listbox"
          aria-labelledby={dropdownId}
          tabIndex={-1}
          className={`absolute z-50 min-w-[160px] max-h-60 overflow-y-auto rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--card)] p-1 shadow-lg backdrop-blur-sm animate-fadeIn ${
            placement === 'top' ? 'bottom-full mb-1.5' : 'top-full mt-1.5'
          } ${align === 'right' ? 'right-0' : 'left-0'} ${
            width === 'full' ? 'w-full' : ''
          } ${menuClassName}`}
        >
          {options.map((option, idx) => {
            const isSelected = option.value === value;
            const isActive = idx === activeIndex;
            const startsGroup = option.group !== undefined && option.group !== options[idx - 1]?.group;

            return (
              <React.Fragment key={String(option.value)}>
              {startsGroup && (
                <li
                  role="presentation"
                  className={`px-2.5 pb-1 pt-1.5 ${menuTextSize === 'sm' ? 'text-xs' : 'text-[10px]'} font-semibold text-[var(--muted-foreground)] select-none ${
                    idx > 0 ? 'mt-1 border-t border-[var(--border)] pt-2' : ''
                  }`}
                >
                  {option.group}
                </li>
              )}
              <li
                role="option"
                data-value={option.value}
                aria-selected={isSelected}
                aria-disabled={option.disabled}
                onClick={() => activateOption(option)}
                onMouseEnter={() => !option.disabled && setActiveIndex(idx)}
                className={`flex items-center justify-between px-2.5 py-1.5 rounded-[var(--radius-md)] ${menuTextSize === 'sm' ? 'text-sm' : 'text-xs'} cursor-pointer select-none transition-colors ${
                  option.disabled
                    ? 'opacity-40 cursor-not-allowed text-[var(--muted-foreground)]'
                    : isSelected
                    ? 'bg-[var(--selected-soft)] text-[var(--selected)] font-semibold'
                    : isActive
                    ? 'bg-[var(--secondary)] text-[var(--foreground)]'
                    : 'text-[var(--foreground)]'
                }`}
              >
                <div className="flex items-center gap-2 min-w-0 flex-1">
                  {option.icon && (
                    <span className="flex-none">
                      {option.icon}
                    </span>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium leading-tight">{option.label}</div>
                    {option.sublabel && (
                      <div
                        className={`truncate text-xs leading-tight mt-0.5 ${
                          isSelected
                            ? 'text-[var(--muted-foreground)]'
                            : 'text-[var(--muted-foreground)]'
                        }`}
                      >
                        {option.sublabel}
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-1.5 ml-2 flex-none">
                  {showCheckmark && isSelected && (
                    <MorphIcon icon={Check} size={14} className="text-[var(--selected)]" />
                  )}
                </div>
              </li>
              </React.Fragment>
            );
          })}
        </ul>
      )}
    </div>
  );
}
