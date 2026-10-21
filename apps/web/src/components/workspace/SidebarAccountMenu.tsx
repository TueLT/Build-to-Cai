import React from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { Check, ChevronsUpDown, CircleHelp, LogOut, MessageSquareHeart, Settings } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import type { Persona } from '../../types/cai-workspace';
import type { OrgMembership } from '../../api/client';

const MENU_ITEMS = '[role="menuitem"], [role="menuitemradio"]';

/**
 * Chân sidebar: bấm thẻ tài khoản (thu gọn: avatar) mở menu nhỏ — tên, mã đăng nhập, Cài đặt, Đăng xuất — như Linear/Slack,
 * thay cho nút Đăng xuất đứng riêng (dễ bấm nhầm). Menu vẽ ra body (fixed) để không bị thanh 64px hay vùng cuộn cắt: bản đầy
 * đủ mở lên trên thẻ, bản thu gọn mở sang phải avatar. Esc hoặc bấm ra ngoài thì đóng; mũi tên lên/xuống chuyển mục.
 * Người ở nhiều org (Spec 087 §7: org gốc và space) chọn org đang làm việc ngay trong menu này. Spec 140 §7: Trợ giúp và
 * Gửi góp ý cũng ở đây (như menu tài khoản của ChatGPT), không thêm nút riêng ở chân sidebar.
 */
export function SidebarAccountMenu({ persona, rail, onOpenSettings, onOpenHelp, onSendFeedback, onLogout, orgs = [], onSwitchOrg }: {
  persona: Persona;
  rail: boolean;
  /** Không truyền thì menu không có mục Cài đặt. */
  onOpenSettings?: () => void;
  /** Spec 140 §7: trang Trợ giúp và hộp thoại góp ý; không truyền thì không có mục. */
  onOpenHelp?: () => void;
  onSendFeedback?: () => void;
  onLogout: () => void;
  /** Org của người dùng (org gốc trước); từ hai org trở lên thì menu có mục chọn org. */
  orgs?: OrgMembership[];
  onSwitchOrg?: (orgId: string) => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = React.useState(false);
  const [place, setPlace] = React.useState<React.CSSProperties>({});
  const buttonRef = React.useRef<HTMLButtonElement>(null);
  const menuRef = React.useRef<HTMLDivElement>(null);
  const menuId = React.useId();
  // Ở nhiều org thì thẻ tài khoản ghi org đang làm việc (như tên workspace của Slack).
  const currentOrg = orgs.length > 1 ? orgs.find((org) => org.current) : undefined;

  const close = (refocus: boolean) => {
    setOpen(false);
    if (refocus) buttonRef.current?.focus();
  };
  const toggle = () => {
    if (open) { close(false); return; }
    const rect = buttonRef.current?.getBoundingClientRect();
    if (rect) {
      setPlace(rail
        ? { left: rect.right + 10, bottom: window.innerHeight - rect.bottom, width: 240 }
        : { left: rect.left, bottom: window.innerHeight - rect.top + 6, width: Math.max(rect.width, 220) });
    }
    setOpen(true);
  };

  React.useEffect(() => {
    if (!open) return;
    menuRef.current?.querySelector<HTMLElement>(MENU_ITEMS)?.focus();
    const onPointer = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!menuRef.current?.contains(target) && !buttonRef.current?.contains(target)) close(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); close(true); }
    };
    const onResize = () => close(false);
    document.addEventListener('pointerdown', onPointer);
    document.addEventListener('keydown', onKey);
    window.addEventListener('resize', onResize);
    return () => {
      document.removeEventListener('pointerdown', onPointer);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('resize', onResize);
    };
  }, [open]);

  const onMenuKey = (event: React.KeyboardEvent) => {
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>(MENU_ITEMS) ?? []);
    const index = items.indexOf(document.activeElement as HTMLElement);
    const next = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: items.length - 1 }[event.key];
    if (next === undefined || !items.length) {
      if (event.key === 'Tab') close(false);
      return;
    }
    event.preventDefault();
    items[(next + items.length) % items.length]?.focus();
  };
  const run = (action: () => void) => { close(false); action(); };

  const avatar = (size: string) => (
    // Chữ viết tắt vẽ bằng CSS (`data-initials`) để không thành chữ của nút tài khoản (WCAG 2.5.3: tên nút chứa chữ đang hiện).
    <span aria-hidden data-initials={persona.initials}
      className={`initials-avatar ${size} flex flex-none items-center justify-center rounded-full bg-[var(--info-soft)] text-xs font-semibold text-[var(--info)]`} />
  );

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        // WCAG 2.5.3: tên nút chứa đúng chữ đang hiện (tên người và tổ chức).
        aria-label={t('nav.accountMenu', { name: currentOrg ? `${persona.full} ${currentOrg.name}` : persona.full })}
        data-rail-tip={open ? undefined : persona.full}
        onClick={toggle}
        className={`rail-account flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left transition-colors hover:bg-[var(--secondary)] focus:outline-none focus-visible:ring-1 focus-visible:ring-[var(--ring)] ${
          open ? 'bg-[var(--secondary)]' : ''}`}
      >
        {avatar('h-7 w-7')}
        <span className="rail-label min-w-0 flex-1 leading-tight">
          <span className="block truncate text-xs font-semibold text-[var(--foreground)]">{persona.full}</span>
          {currentOrg ? (
            <span className="block truncate text-2xs text-[var(--muted-foreground)]">{currentOrg.name}</span>
          ) : null}
        </span>
        <MorphIcon icon={ChevronsUpDown} size={14} className="rail-hide flex-none text-[var(--muted-foreground)]" />
      </button>
      {open && createPortal(
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-label={t('nav.accountMenu', { name: persona.full })}
          onKeyDown={onMenuKey}
          style={place}
          className="account-menu fixed z-[60] rounded-xl border border-[var(--border)] bg-[var(--card)] p-1.5 shadow-lg"
        >
          <div className="flex items-center gap-2.5 px-2 pb-2 pt-1.5">
            {avatar('h-8 w-8')}
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-semibold leading-tight text-[var(--foreground)]">{persona.full}</div>
              <div className="truncate text-xs leading-tight text-[var(--muted-foreground)]">{persona.role}</div>
            </div>
          </div>
          <div className="mx-1 mb-1 border-t border-[var(--border)]" aria-hidden="true" />
          {orgs.length > 1 && onSwitchOrg && (
            <div role="group" aria-label={t('nav.orgs')}>
              <div className="px-2 pb-1 pt-0.5 text-2xs font-medium text-[var(--muted-foreground)]">{t('nav.orgs')}</div>
              {orgs.map((org) => (
                <button key={org.org_id} type="button" role="menuitemradio" aria-checked={org.current}
                  onClick={() => run(() => { if (!org.current) onSwitchOrg(org.org_id); })} className="account-menu-item">
                  <MorphIcon icon={Check} size={14}
                    className={`flex-none ${org.current ? 'text-[var(--foreground)]' : 'invisible'}`} />
                  <span className="min-w-0 flex-1 truncate">{org.name}</span>
                  {org.parent_org_id ? (
                    <span className="flex-none text-2xs text-[var(--muted-foreground)]">{t('nav.orgSpace')}</span>
                  ) : null}
                </button>
              ))}
              <div className="mx-1 my-1 border-t border-[var(--border)]" aria-hidden="true" />
            </div>
          )}
          {onOpenSettings && (
            <button type="button" role="menuitem" onClick={() => run(onOpenSettings)} className="account-menu-item">
              <MorphIcon icon={Settings} size={14} className="flex-none text-[var(--muted-foreground)]" />
              {t('nav.settings')}
            </button>
          )}
          {onOpenHelp && (
            <button type="button" role="menuitem" onClick={() => run(onOpenHelp)} className="account-menu-item">
              <MorphIcon icon={CircleHelp} size={14} className="flex-none text-[var(--muted-foreground)]" />
              {t('nav.help')}
            </button>
          )}
          {onSendFeedback && (
            <button type="button" role="menuitem" onClick={() => run(onSendFeedback)} className="account-menu-item">
              <MorphIcon icon={MessageSquareHeart} size={14} className="flex-none text-[var(--muted-foreground)]" />
              {t('nav.sendFeedback')}
            </button>
          )}
          <div className="mx-1 my-1 border-t border-[var(--border)]" aria-hidden="true" />
          <button type="button" role="menuitem" onClick={() => run(onLogout)} className="account-menu-item">
            <MorphIcon icon={LogOut} size={14} className="flex-none text-[var(--muted-foreground)]" />
            {t('auth.logout', 'Đăng xuất')}
          </button>
        </div>,
        document.body,
      )}
    </>
  );
}
