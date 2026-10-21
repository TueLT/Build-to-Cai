import React from 'react';
import { useTranslation } from 'react-i18next';
import { Headphones, Handshake, Megaphone, Sparkles, Truck } from 'lucide';
import type { IconNode } from 'lucide';
import type { CatalogCard, LibraryCategory } from '../../../api/client';
import { MorphIcon } from '../../common/MorphIcon';

/** Phần dùng chung của trang Thư viện Template (Spec 162): biểu tượng theo loại, chữ hai ngôn ngữ, dòng số đếm. */

export const LIBRARY_CATEGORIES: LibraryCategory[] = ['general', 'marketing', 'sales', 'operations', 'support'];

const CATEGORY_ICON: Record<LibraryCategory, IconNode> = {
  general: Sparkles, marketing: Megaphone, sales: Handshake, operations: Truck, support: Headphones,
};
const CATEGORY_TONE: Record<LibraryCategory, string> = {
  general: 'bg-[var(--muted)] text-[var(--foreground)]',
  marketing: 'bg-[var(--purple-soft)] text-[var(--purple)]',
  sales: 'bg-[var(--green-soft)] text-[var(--green)]',
  operations: 'bg-[var(--info-soft)] text-[var(--info)]',
  support: 'bg-[var(--amber-soft)] text-[var(--amber)]',
};

export const CARD = 'rounded-xl border border-[var(--border)] bg-[var(--card)]';
export const CARD_BUTTON = `${CARD} flex h-full w-full flex-col gap-3 p-4 text-left transition-[border-color,box-shadow] hover:border-[var(--muted-foreground)] hover:shadow-[0_2px_12px_rgb(0_0_0/0.06)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]`;
export const BADGE = 'inline-flex items-center whitespace-nowrap rounded-full border border-[var(--border)] px-2 py-0.5 text-xs';

export function CategoryTile({ category, large = false }: { category: LibraryCategory; large?: boolean }) {
  return (
    <span aria-hidden="true" className={`grid flex-none place-items-center rounded-lg ${large ? 'h-12 w-12' : 'h-10 w-10'} ${CATEGORY_TONE[category]}`}>
      <MorphIcon icon={CATEGORY_ICON[category]} size={large ? 24 : 20} />
    </span>
  );
}

/** Chữ theo ngôn ngữ giao diện (`en…` → en, còn lại → vi). */
export function useLocalized() {
  const { i18n } = useTranslation();
  const english = i18n.language?.startsWith('en');
  return (text: CatalogCard['title']) => (english ? text.en : text.vi);
}

export function CountsLine({ counts, className = '' }: { counts: CatalogCard['counts']; className?: string }) {
  const { t } = useTranslation();
  const parts = [
    t('library.countAgents', { count: counts.agents }), t('library.countSkills', { count: counts.skills }),
    t('library.countRoutines', { count: counts.routines }), t('library.countApps', { count: counts.apps }),
  ];
  return <span className={`text-xs text-[var(--muted-foreground)] ${className}`}>{parts.join(' · ')}</span>;
}

/** Bỏ dấu + chữ thường để tìm "noi dung" khớp "Nội dung". */
export const fold = (text: string) => text.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase();

export function matches(query: string, ...texts: (string | undefined)[]) {
  const needle = fold(query.trim());
  return !needle || texts.some((text) => text && fold(text).includes(needle));
}

export function Section({ id, title, hint, children }: { id?: string; title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section id={id} className="scroll-mt-4 space-y-3" aria-labelledby={id ? `${id}-title` : undefined} aria-label={id ? undefined : title}>
      <div className="space-y-0.5">
        <h2 id={id ? `${id}-title` : undefined} className="text-base font-semibold">{title}</h2>
        {hint ? <p className="text-xs text-[var(--muted-foreground)]">{hint}</p> : null}
      </div>
      {children}
    </section>
  );
}
