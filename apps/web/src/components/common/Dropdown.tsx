import React, { useState, useRef, useEffect, useId, useCallback } from 'react';
import { ChevronDown, Check } from 'lucide';
import { MorphIcon } from './MorphIcon';

export interface DropdownOption<T = string> {
  value: T;
  label: React.ReactNode;
  sublabel?: React.ReactNode;
  icon?: React.ReactNode;
  badge?: React.ReactNode;
  disabled?: boolean;
}

export interface DropdownProps<T = string> {
  options: DropdownOption<T>[];
  value?: T;
  onChange?: (value: T) => void;
  placeholder?: string;
  disabled?: boolean;
  size?: 'sm' | 'md' | 'lg';
  align?: 'left' | 'right';
  placement?: 'top' | 'bottom';
  showCheckmark?: boolean;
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
  placeholder = 'Select an option…',
  disabled = false,
  size = 'md',
  align = 'left',
  placement = 'bottom',
  showCheckmark = false,
  width = 'auto',
  className = '',
  menuClassName = '',
  id: customId,
  'aria-label': ariaLabel,
  renderTrigger,
}: DropdownProps<T>) {
  const [isOpen, setIsOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState<number>(-1);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const listboxRef = useRef<HTMLUListElement>(null);

  const reactId = useId();
  const dropdownId = customId || `cai-dropdown-${reactId}`;
  const listboxId = `${dropdownId}-listbox`;

  const selectedOption = options.find((opt) => opt.value === value);

  const toggle = useCallback(() => {
    if (disabled) return;
    setIsOpen((prev) => !prev);
  }, [disabled]);

  const close = useCallback(() => {
    setIsOpen(false);
    setActiveIndex(-1);
  }, []);

  const handleSelect = useCallback(
    (option: DropdownOption<T>) => {
      if (option.disabled) return;
      onChange?.(option.value);
      close();
      triggerRef.current?.focus();
    },
    [onChange, close]
  );

  // Click outside to close
  useEffect(() => {
    if (!isOpen) return;

    const handleClickOutside = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        close();
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isOpen, close]);

  // Set initial active index when opened
  useEffect(() => {
    if (isOpen) {
      const idx = options.findIndex((opt) => opt.value === value);
      setActiveIndex(idx >= 0 ? idx : 0);
    }
  }, [isOpen, options, value]);

  // Scroll active item into view
  useEffect(() => {
    if (isOpen && activeIndex >= 0 && listboxRef.current) {
      const activeEl = listboxRef.current.children[activeIndex] as HTMLElement;
      if (activeEl?.scrollIntoView) {
        activeEl.scrollIntoView({ block: 'nearest' });
      }
    }
  }, [isOpen, activeIndex]);

  // Keyboard navigation
  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (disabled) return;

    if (!isOpen) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        setIsOpen(true);
      }
      return;
    }

    switch (e.key) {
      case 'Escape':
        e.preventDefault();
        close();
        triggerRef.current?.focus();
        break;

      case 'ArrowDown': {
        e.preventDefault();
        let nextIndex = activeIndex + 1;
        while (nextIndex < options.length && options[nextIndex]?.disabled) {
          nextIndex++;
        }
        if (nextIndex < options.length) {
          setActiveIndex(nextIndex);
        }
        break;
      }

      case 'ArrowUp': {
        e.preventDefault();
        let prevIndex = activeIndex - 1;
        while (prevIndex >= 0 && options[prevIndex]?.disabled) {
          prevIndex--;
        }
        if (prevIndex >= 0) {
          setActiveIndex(prevIndex);
        }
        break;
      }

      case 'Enter':
      case ' ': {
        e.preventDefault();
        if (activeIndex >= 0 && activeIndex < options.length) {
          const opt = options[activeIndex];
          if (opt && !opt.disabled) {
            handleSelect(opt);
          }
        }
        break;
      }

      case 'Tab':
        close();
        break;

      default:
        break;
    }
  };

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
          aria-label={ariaLabel || (typeof selectedOption?.label === 'string' ? selectedOption.label : placeholder)}
          className={`flex items-center justify-between rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--background)] text-[var(--foreground)] hover:border-[var(--connector)] transition-colors focus:outline-none focus:ring-1 focus:ring-[var(--ring)] disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer ${sizeClasses} ${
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
              {selectedOption ? selectedOption.label : placeholder}
            </span>
          </div>

          <div className="flex items-center gap-1.5 ml-2 flex-none">
            {selectedOption?.badge && (
              <span className="text-[10px] px-1.5 py-0.2 rounded bg-[var(--secondary)] text-[var(--muted-foreground)] border border-[var(--border)]">
                {selectedOption.badge}
              </span>
            )}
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

            return (
              <li
                key={String(option.value)}
                role="option"
                aria-selected={isSelected}
                aria-disabled={option.disabled}
                onClick={() => handleSelect(option)}
                onMouseEnter={() => !option.disabled && setActiveIndex(idx)}
                className={`flex items-center justify-between px-2.5 py-1.5 rounded-[var(--radius-md)] text-xs cursor-pointer select-none transition-colors ${
                  option.disabled
                    ? 'opacity-40 cursor-not-allowed text-[var(--muted-foreground)]'
                    : isSelected
                    ? 'bg-[var(--blue-soft)] text-[var(--blue)] font-semibold dark:bg-[var(--blue)]/20 dark:text-[var(--blue)]'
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
                        className={`truncate text-[10px] leading-tight mt-0.5 ${
                          isSelected
                            ? 'text-[var(--blue)]/80 dark:text-[var(--blue)]/90'
                            : 'text-[var(--muted-foreground)]'
                        }`}
                      >
                        {option.sublabel}
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-1.5 ml-2 flex-none">
                  {option.badge && (
                    <span
                      className={`text-[10px] px-1.5 py-0.2 rounded border ${
                        isSelected
                          ? 'bg-[var(--background)] text-[var(--blue)] border-[var(--blue)]/30 font-medium'
                          : 'bg-[var(--secondary)] text-[var(--muted-foreground)] border border-[var(--border)]'
                      }`}
                    >
                      {option.badge}
                    </span>
                  )}
                  {showCheckmark && isSelected && (
                    <MorphIcon icon={Check} size={14} className="text-[var(--blue)]" />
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
