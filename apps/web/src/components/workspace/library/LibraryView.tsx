import React, { useId, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { FileCog, Search, Upload } from 'lucide';
import { getLibrary, type CatalogCard, type LibraryCategory, type OrgTemplateCard, type TemplateImportReceipt } from '../../../api/client';
import { useApiResource } from '../../../api/useApiResource';
import { ApiErrorBanner } from '../../common/ApiStateBanner';
import { LoadingRegion, Skeleton } from '../../common/Loading';
import { MorphIcon } from '../../common/MorphIcon';
import { TemplateImportDialog } from '../BundleDialogs';
import {
  BADGE, CARD, CARD_BUTTON, CategoryTile, CountsLine, LIBRARY_CATEGORIES, Section, matches, useLocalized,
} from './libraryParts';

/**
 * Trang Thư viện Template (Spec 162 §4): danh mục của deployment và Template org gốc đang giữ, tìm + lọc theo loại; bấm
 * thẻ mở trang chi tiết. Chỉ người có `role.manage` ở org gốc (space → `library_root_only`).
 */

type Filter = LibraryCategory | 'all';

function CatalogTile({ card, onOpen }: { card: CatalogCard; onOpen: () => void }) {
  const { t } = useTranslation();
  const text = useLocalized();
  return (
    <button type="button" onClick={onOpen} className={CARD_BUTTON} data-testid={`library-catalog-${card.entry_id}`}>
      <span className="flex w-full items-start gap-3">
        <CategoryTile category={card.category} />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold leading-5">{text(card.title)}</span>
          <span className="block text-xs text-[var(--muted-foreground)]">
            {t(`library.categories.${card.category}`)} · {t('library.publisher', { publisher: card.publisher })}
          </span>
        </span>
      </span>
      <span className="line-clamp-3 text-xs leading-5 text-[var(--muted-foreground)]">{text(card.summary)}</span>
      <span className="mt-auto flex w-full flex-wrap items-center gap-1.5">
        <CountsLine counts={card.counts} className="me-auto" />
        {card.sample ? <span className={BADGE}>{t('library.sample')}</span> : null}
        {card.in_org ? (
          card.in_org.current
            ? <span className={`${BADGE} border-transparent bg-[var(--green-soft)] text-[var(--green)]`}>{t('library.added', { version: card.in_org.version })}</span>
            : <span className={`${BADGE} border-transparent bg-[var(--info-soft)] text-[var(--info)]`}>{t('library.updateAvailable')}</span>
        ) : null}
      </span>
    </button>
  );
}

function OrgTile({ card, onOpen }: { card: OrgTemplateCard; onOpen: () => void }) {
  const { t } = useTranslation();
  const origin = card.origin.startsWith('catalog:') ? 'catalog' : card.origin === 'import' ? 'import' : 'org';
  return (
    <button type="button" onClick={onOpen} className={CARD_BUTTON} data-testid={`library-template-${card.template_id}`}>
      <span className="flex w-full items-start gap-3">
        <span aria-hidden="true" className="grid h-10 w-10 flex-none place-items-center rounded-lg bg-[var(--muted)] text-[var(--foreground)]">
          <MorphIcon icon={FileCog} size={20} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold leading-5 [overflow-wrap:anywhere]">{card.name}</span>
          <span className="mono block truncate text-xs text-[var(--muted-foreground)]">{card.template_id} · {t('library.version', { version: card.version })}</span>
        </span>
      </span>
      {card.description ? <span className="line-clamp-2 text-xs leading-5 text-[var(--muted-foreground)]">{card.description}</span> : null}
      <span className="mt-auto flex w-full flex-wrap items-center gap-1.5">
        <CountsLine counts={card.counts} className="me-auto" />
        {card.in_use ? <span className={`${BADGE} border-transparent bg-[var(--green-soft)] text-[var(--green)]`}>{t('library.inUse')}</span> : null}
        {card.spaces ? <span className={BADGE}>{t('library.spaces', { count: card.spaces })}</span> : null}
        <span className={`${BADGE} text-[var(--muted-foreground)]`}>{t(`library.origin.${origin}`)}</span>
      </span>
    </button>
  );
}

function LibrarySkeleton() {
  return (
    <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {[0, 1, 2].map((key) => (
        <li key={key} className={`${CARD} space-y-3 p-4`}>
          <Skeleton className="h-10 w-10 rounded-lg" />
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-3 w-full" />
        </li>
      ))}
    </ul>
  );
}

/** Nút lọc theo loại: một hàng chip (radio), màn hẹp cuộn ngang trong hàng thay vì tràn trang. */
function CategoryChips({ value, counts, onChange }: { value: Filter; counts: Record<Filter, number>; onChange: (next: Filter) => void }) {
  const { t } = useTranslation();
  const options: Filter[] = ['all', ...LIBRARY_CATEGORIES.filter((item) => counts[item] > 0)];
  return (
    <div role="radiogroup" aria-label={t('library.categoryFilter')} className="table-scroll -mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1">
      {options.map((item) => (
        <button key={item} type="button" role="radio" aria-checked={value === item} onClick={() => onChange(item)}
          className={`whitespace-nowrap rounded-full border px-3 py-1 text-xs transition-colors [@media(pointer:coarse)]:min-h-9 ${
            value === item ? 'border-[var(--foreground)] bg-[var(--foreground)] text-[var(--background)]'
              : 'border-[var(--border)] hover:border-[var(--muted-foreground)]'}`}>
          {t(`library.categories.${item}`)}
          <span className={`ms-1.5 ${value === item ? 'opacity-80' : 'text-[var(--muted-foreground)]'}`}>{counts[item]}</span>
        </button>
      ))}
    </div>
  );
}

export function LibraryView({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const text = useLocalized();
  const searchId = useId();
  const library = useApiResource((signal) => getLibrary({ devUser, signal }), [devUser], undefined, `admin:library:${devUser}`);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState<Filter>('all');
  const [importing, setImporting] = useState(false);

  const catalog = library.data?.catalog ?? [];
  const searched = useMemo(() => catalog.filter((card) => matches(query, card.title.vi, card.title.en, card.summary.vi,
    card.summary.en, card.entry_id)), [catalog, query]);
  const counts = useMemo(() => {
    const result = { all: searched.length } as Record<Filter, number>;
    for (const item of LIBRARY_CATEGORIES) result[item] = searched.filter((card) => card.category === item).length;
    return result;
  }, [searched]);
  const shownCatalog = category === 'all' ? searched : searched.filter((card) => card.category === category);
  const shownOrg = (library.data?.templates ?? []).filter((card) => matches(query, card.name, card.description, card.template_id));
  const rootOnly = library.error?.code === 'library_root_only';

  const imported = (receipt: TemplateImportReceipt) => {
    setImporting(false);
    library.reload();
    navigate(`/library/templates/${encodeURIComponent(receipt.template_id)}`);
  };

  return (
    <section className="mx-auto w-full max-w-6xl space-y-6" aria-labelledby="library-title">
      <header className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1 space-y-1">
          <h1 id="library-title" className="text-xl font-semibold leading-tight">{t('library.title')}</h1>
          <p className="max-w-2xl text-sm text-[var(--muted-foreground)]">{t('library.intro')}</p>
        </div>
        {library.data ? (
          <button type="button" className="btn" onClick={() => setImporting(true)}>
            <MorphIcon icon={Upload} size={14} />{t('library.importBundle')}
          </button>
        ) : null}
      </header>

      {rootOnly ? <p role="status" className={`${CARD} p-4 text-sm`}>{t('library.rootOnly')}</p>
        : library.error ? <ApiErrorBanner error={library.error} onRetry={library.reload} /> : null}

      {!library.error ? (
        <LoadingRegion loading={library.loading} skeleton={<LibrarySkeleton />}>
          <div className="space-y-6">
            <div className="space-y-3">
              <label htmlFor={searchId} className="sr-only">{t('library.search')}</label>
              <div className="relative max-w-md">
                <MorphIcon icon={Search} size={14} className="pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]" />
                <input id={searchId} type="search" className="control w-full !ps-8" value={query} maxLength={80}
                  placeholder={t('library.searchPlaceholder')} onChange={(event) => setQuery(event.target.value)} />
              </div>
              <CategoryChips value={category} counts={counts} onChange={setCategory} />
            </div>

            <Section title={t('library.catalog')} hint={t('library.catalogHint')}>
              {shownCatalog.length ? (
                <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {shownCatalog.map((card) => (
                    <li key={card.entry_id} aria-label={text(card.title)}>
                      <CatalogTile card={card} onOpen={() => navigate(`/library/catalog/${encodeURIComponent(card.entry_id)}`)} />
                    </li>
                  ))}
                </ul>
              ) : (
                <div className={`${CARD} flex flex-wrap items-center gap-3 p-4 text-sm text-[var(--muted-foreground)]`}>
                  <span className="flex-1">{query.trim() ? t('library.empty', { query: query.trim() }) : t('library.emptyCategory')}</span>
                  {query || category !== 'all' ? (
                    <button type="button" className="btn small" onClick={() => { setQuery(''); setCategory('all'); }}>{t('library.clearFilters')}</button>
                  ) : null}
                </div>
              )}
            </Section>

            <Section title={t('library.org')} hint={t('library.orgHint')}>
              {shownOrg.length ? (
                <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {shownOrg.map((card) => (
                    <li key={card.template_id} aria-label={card.name}>
                      <OrgTile card={card} onOpen={() => navigate(`/library/templates/${encodeURIComponent(card.template_id)}`)} />
                    </li>
                  ))}
                </ul>
              ) : <p className={`${CARD} p-4 text-sm text-[var(--muted-foreground)]`}>{t('library.emptyOrg')}</p>}
            </Section>
          </div>
        </LoadingRegion>
      ) : null}

      {importing ? <TemplateImportDialog devUser={devUser} onClose={() => setImporting(false)} onImported={imported} /> : null}
    </section>
  );
}
