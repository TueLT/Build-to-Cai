import { useState, useRef, useEffect, useCallback, RefObject } from 'react';

interface OptionLike {
  disabled?: boolean;
}

export interface UsePopoverListArgs<O extends OptionLike> {
  options: O[];
  disabled?: boolean;
  /** Đóng menu và trả focus về trigger sau khi activate một mục — Dropdown (single-select) dùng
      true; MultiSelect dùng false (mặc định) để chọn liên tiếp nhiều mục mà không đóng menu. */
  closeOnActivate?: boolean;
  /** Side effect khi chọn một option (Enter/Space trên mục active, hoặc click chuột). */
  onActivate: (option: O) => void;
  /** Index active khi mở menu (ví dụ index của giá trị đang chọn). Không hợp lệ thì về 0. */
  getInitialActiveIndex?: () => number;
}

export interface UsePopoverListResult<O extends OptionLike> {
  isOpen: boolean;
  activeIndex: number;
  setActiveIndex: (index: number) => void;
  containerRef: RefObject<HTMLDivElement | null>;
  triggerRef: RefObject<HTMLButtonElement | null>;
  listboxRef: RefObject<HTMLUListElement | null>;
  toggle: () => void;
  close: () => void;
  activateOption: (option: O) => void;
  handleKeyDown: (e: React.KeyboardEvent) => void;
}

/** Logic dùng chung giữa Dropdown và MultiSelect (common/): mở/đóng menu, click-outside, điều
    hướng bàn phím và cuộn mục active vào khung nhìn. Phần render (trigger, listbox, item) vẫn
    thuộc từng component vì hai chỗ khác nhau ở cách hiển thị lựa chọn (single vs checkbox). */
export function usePopoverList<O extends OptionLike>({
  options,
  disabled = false,
  closeOnActivate = false,
  onActivate,
  getInitialActiveIndex,
}: UsePopoverListArgs<O>): UsePopoverListResult<O> {
  const [isOpen, setIsOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const listboxRef = useRef<HTMLUListElement>(null);

  const toggle = useCallback(() => {
    if (disabled) return;
    setIsOpen((prev) => !prev);
  }, [disabled]);

  const close = useCallback(() => {
    setIsOpen(false);
    setActiveIndex(-1);
  }, []);

  const activateOption = useCallback(
    (option: O) => {
      if (option.disabled) return;
      onActivate(option);
      if (closeOnActivate) {
        close();
        triggerRef.current?.focus();
      }
    },
    [onActivate, closeOnActivate, close]
  );

  useEffect(() => {
    if (!isOpen) return;
    const handleClickOutside = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) close();
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isOpen, close]);

  useEffect(() => {
    if (!isOpen) return;
    // Chỉ tính lại khi menu chuyển sang mở (close() đã reset activeIndex về -1 trước đó); không
    // theo dõi getInitialActiveIndex/options trong deps vì closure luôn là bản mới nhất của render.
    const idx = getInitialActiveIndex ? getInitialActiveIndex() : -1;
    setActiveIndex(idx >= 0 && idx < options.length ? idx : 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  useEffect(() => {
    if (isOpen && activeIndex >= 0 && listboxRef.current) {
      // Theo option (không theo con trực tiếp): danh sách có thể chen dòng tiêu đề nhóm không chọn được.
      const activeEl = listboxRef.current.querySelectorAll('[role="option"]')[activeIndex] as HTMLElement | undefined;
      activeEl?.scrollIntoView?.({ block: 'nearest' });
    }
  }, [isOpen, activeIndex]);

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
        while (nextIndex < options.length && options[nextIndex]?.disabled) nextIndex++;
        if (nextIndex < options.length) setActiveIndex(nextIndex);
        break;
      }
      case 'ArrowUp': {
        e.preventDefault();
        let prevIndex = activeIndex - 1;
        while (prevIndex >= 0 && options[prevIndex]?.disabled) prevIndex--;
        if (prevIndex >= 0) setActiveIndex(prevIndex);
        break;
      }
      case 'Enter':
      case ' ': {
        e.preventDefault();
        const opt = options[activeIndex];
        if (opt) activateOption(opt);
        break;
      }
      case 'Tab':
        close();
        break;
      default:
        break;
    }
  };

  return {
    isOpen,
    activeIndex,
    setActiveIndex,
    containerRef,
    triggerRef,
    listboxRef,
    toggle,
    close,
    activateOption,
    handleKeyDown,
  };
}
