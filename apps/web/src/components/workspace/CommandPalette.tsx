import React, { useCallback, useDeferredValue, useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { FileText, MessageSquareText, Search, X, type IconNode } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { StaticIcon } from '../common/StaticIcon';
import { useDialogFocus } from '../common/useDialogFocus';
import { searchWorkspace, type FileSearchHit, type MessageSearchHit } from '../../api/client';
import { usePresence } from '../../lib/motion';
import { matchRanges, matchScore, queryTerms } from '../../lib/textMatch';

/**
 * Bảng lệnh Ctrl/⌘ K (Spec 140 D4, §3; north-star NV-1, NV-3, CV-16): đi tới trang, hội thoại, agent, thành viên, việc,
 * mục Cài đặt và thao tác, tìm trên dữ liệu đã tải; tin nhắn và tệp tìm ở server (`GET /search`). Khớp không dấu, ưu
 * tiên khớp đầu từ. Mẫu ARIA APG "combobox + listbox" trong dialog: mũi tên chọn, Enter mở, Esc đóng và trả focus.
 * Lọc theo loại bằng hàng chip (trên điện thoại là cách chính để thu hẹp kết quả).
 */
export type PaletteKind = 'page' | 'conversation' | 'message' | 'file' | 'agent' | 'member' | 'task' | 'action';

export interface PaletteItem {
  id: string;
  kind: PaletteKind;
  label: string;
  /** Dòng phụ: agent của hội thoại, vai trò, trạng thái việc… */
  hint?: string;
  /** Chữ khớp thêm ngoài nhãn (tên tiếng Anh của trang, id…). */
  keywords?: string;
  icon: IconNode;
  /** Phím tắt hiện bên phải (vd "G H"). */
  shortcut?: string;
  run: () => void;
}

export interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  devUser: string;
  items: PaletteItem[];
  /** Mục hiện khi chưa gõ gì (hội thoại gần đây, trang, thao tác). */
  suggested: PaletteItem[];
  onOpenMessage: (hit: MessageSearchHit) => void;
  onOpenFile: (hit: FileSearchHit) => void;
}

const GROUP_ORDER: readonly PaletteKind[] = ['page', 'conversation', 'message', 'file', 'agent', 'member', 'task', 'action'];
const FILTERS: readonly ('all' | PaletteKind)[] = ['all', 'conversation', 'message', 'file', 'agent', 'member', 'task', 'page', 'action'];
const PER_GROUP = 6;
const FILTERED_LIMIT = 40;
const SEARCH_DEBOUNCE_MS = 250;
/** Server chỉ tìm khi câu tìm đủ dài (tránh quét cả lịch sử với một chữ). */
const MIN_SERVER_QUERY = 2;

interface ServerState { query: string; loading: boolean; messages: MessageSearchHit[]; files: FileSearchHit[]; failed: boolean }
const EMPTY_SERVER: ServerState = { query: '', loading: false, messages: [], files: [], failed: false };

interface PaletteResults { groups: { kind: PaletteKind; items: PaletteItem[] }[]; terms: string[] }
const NO_RESULTS: PaletteResults = { groups: [], terms: [] };

function Highlighted({ text, terms }: { text: string; terms: string[] }) {
  const ranges = matchRanges(text, terms);
  if (ranges.length === 0) return <>{text}</>;
  const parts: React.ReactNode[] = [];
  let cursor = 0;
  ranges.forEach(([start, end], index) => {
    if (start > cursor) parts.push(text.slice(cursor, start));
    parts.push(<mark key={index} className="bg-transparent font-semibold text-[var(--foreground)]">{text.slice(start, end)}</mark>);
    cursor = end;
  });
  if (cursor < text.length) parts.push(text.slice(cursor));
  return <>{parts}</>;
}

interface ResultGroupsProps {
  results: PaletteResults;
  activeItem: PaletteItem | undefined;
  baseId: string;
  onHover: (item: PaletteItem) => void;
  onRun: (item: PaletteItem) => void;
}

/** Các nhóm kết quả, tách riêng và memo để gõ phím, Esc (hiệu ứng đóng) không vẽ lại cả danh sách. */
const ResultGroups = React.memo(function ResultGroups({ results, activeItem, baseId, onHover, onRun }: ResultGroupsProps) {
  const { t } = useTranslation();
  return results.groups.map((group) => {
    const headingId = `${baseId}-group-${group.kind}`;
    return (
      <div key={group.kind} role="group" aria-labelledby={headingId} className="mb-1">
        <div id={headingId} role="presentation" className="px-2 pb-1 pt-2 text-xs font-medium text-[var(--muted-foreground)]">
          {t(`palette.groups.${group.kind}`)}
        </div>
        {group.items.map((item) => {
          const selected = item === activeItem;
          return (
            <div
              key={item.id}
              id={`${baseId}-opt-${item.id}`}
              role="option"
              aria-selected={selected}
              onMouseMove={() => { if (!selected) onHover(item); }}
              onClick={() => onRun(item)}
              className={`flex cursor-pointer items-center gap-3 rounded-md px-2 py-2 text-sm ${selected ? 'bg-[var(--secondary)]' : ''}`}
            >
              <StaticIcon icon={item.icon} size={15} className="flex-none text-[var(--muted-foreground)]" />
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate"><Highlighted text={item.label} terms={results.terms} /></span>
                {item.hint && <span className="truncate text-xs text-[var(--muted-foreground)]">{item.hint}</span>}
              </span>
              {item.shortcut && (
                <kbd className="hidden flex-none rounded border border-[var(--border)] px-1.5 text-[11px] text-[var(--muted-foreground)] sm:inline">
                  {item.shortcut}
                </kbd>
              )}
            </div>
          );
        })}
      </div>
    );
  });
});

export function CommandPalette({ open, onClose, devUser, items, suggested, onOpenMessage, onOpenFile }: CommandPaletteProps) {
  const { t } = useTranslation();
  const presence = usePresence(open);
  const panelRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const baseId = useId();
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<'all' | PaletteKind>('all');
  const [active, setActive] = useState(0);
  const [server, setServer] = useState<ServerState>(EMPTY_SERVER);
  useDialogFocus(panelRef, { active: open, onEscape: onClose, initialFocus: inputRef });

  // Mở lại thì bắt đầu trống (như Linear, Slack): không giữ câu tìm cũ.
  useEffect(() => {
    if (!open) return;
    setQuery('');
    setFilter('all');
    setActive(0);
    setServer(EMPTY_SERVER);
  }, [open]);

  const terms = useMemo(() => queryTerms(query), [query]);
  const serverQuery = query.trim();
  const wantsServer = open && serverQuery.length >= MIN_SERVER_QUERY
    && (filter === 'all' || filter === 'message' || filter === 'file');

  useEffect(() => {
    if (!wantsServer) { setServer(EMPTY_SERVER); return undefined; }
    const controller = new AbortController();
    setServer((current) => ({ ...current, query: serverQuery, loading: true, failed: false }));
    const timer = window.setTimeout(() => {
      searchWorkspace(serverQuery, { devUser, signal: controller.signal })
        .then((result) => setServer({ query: serverQuery, loading: false, messages: result.messages, files: result.files, failed: false }))
        .catch(() => { if (!controller.signal.aborted) setServer({ ...EMPTY_SERVER, query: serverQuery, failed: true }); });
    }, SEARCH_DEBOUNCE_MS);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [wantsServer, serverQuery, devUser]);

  const serverItems = useMemo<PaletteItem[]>(() => [
    ...server.messages.map((hit) => ({
      id: `message:${hit.message_id}`, kind: 'message' as const, icon: MessageSquareText,
      label: hit.snippet, hint: hit.conversation.title ?? t('palette.untitledConversation'),
      run: () => onOpenMessage(hit),
    })),
    ...server.files.map((hit) => ({
      id: `file:${hit.file_id}`, kind: 'file' as const, icon: FileText, label: hit.name,
      hint: hit.conversation.title ?? t('palette.untitledConversation'), run: () => onOpenFile(hit),
    })),
  ], [server.messages, server.files, onOpenMessage, onOpenFile, t]);

  const groups = useMemo(() => {
    const inFilter = (item: PaletteItem) => filter === 'all' || item.kind === filter;
    let ranked: PaletteItem[];
    if (terms.length === 0) {
      ranked = (filter === 'all' ? suggested : items.filter(inFilter));
    } else {
      ranked = items.filter(inFilter)
        .map((item) => ({ item, score: matchScore(terms, `${item.label} ${item.keywords ?? ''}`) }))
        .filter((entry) => entry.score > 0)
        .sort((a, b) => b.score - a.score)
        .map((entry) => entry.item);
      // Kết quả server đã khớp theo nội dung (đoạn trích có thể không chứa đủ mọi từ): giữ thứ tự mới nhất trước.
      ranked = ranked.concat(serverItems.filter(inFilter));
    }
    const limit = filter === 'all' ? PER_GROUP : FILTERED_LIMIT;
    return GROUP_ORDER.map((kind) => ({ kind, items: ranked.filter((item) => item.kind === kind).slice(0, limit) }))
      .filter((group) => group.items.length > 0);
  }, [items, suggested, serverItems, terms, filter]);
  const flat = useMemo(() => groups.flatMap((group) => group.items), [groups]);
  // Danh sách vẽ sau khung hình đầu (`useDeferredValue`): Ctrl/⌘ K và mỗi phím gõ chỉ vẽ khung và ô tìm trước, kết quả
  // vẽ ngay sau khi trình duyệt đã hiện khung (INP, Spec 140 D16). Đóng hẳn thì về rỗng, để lần mở sau cũng vẽ khung trước
  // (component luôn mount, chỉ phần hiển thị bật tắt). Bàn phím vẫn đi theo kết quả mới nhất (`flat`), nên Enter ngay sau
  // khi gõ mở đúng mục đầu của câu vừa gõ.
  const results = useMemo<PaletteResults>(
    () => (presence.mounted ? { groups, terms } : NO_RESULTS), [presence.mounted, groups, terms]
  );
  const shown = useDeferredValue(results, NO_RESULTS);
  const pending = shown !== results;
  const flatRef = useRef(flat);
  flatRef.current = flat;

  useEffect(() => { setActive(0); }, [query, filter]);
  const activeIndex = Math.min(active, Math.max(flat.length - 1, 0));
  const activeItem = flat[activeIndex];
  // Cùng lượt vẽ sau với danh sách: gõ phím đổi mục đầu nhưng không vẽ lại danh sách cũ chỉ để đổi mục được chọn.
  const shownActive = useDeferredValue(activeItem);
  const optionId = (item: PaletteItem) => `${baseId}-opt-${item.id}`;

  useEffect(() => {
    if (!activeItem) return;
    document.getElementById(optionId(activeItem))?.scrollIntoView?.({ block: 'nearest' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeItem]);

  const runItem = useCallback((item: PaletteItem) => { onClose(); item.run(); }, [onClose]);
  const hoverItem = useCallback((item: PaletteItem) => {
    const index = flatRef.current.indexOf(item);
    if (index >= 0) setActive(index);
  }, []);

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') { event.preventDefault(); setActive((activeIndex + 1) % Math.max(flat.length, 1)); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActive((activeIndex - 1 + flat.length) % Math.max(flat.length, 1)); }
    else if (event.key === 'Home' && event.ctrlKey) { event.preventDefault(); setActive(0); }
    else if (event.key === 'End' && event.ctrlKey) { event.preventDefault(); setActive(flat.length - 1); }
    else if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (activeItem) runItem(activeItem);
    }
  };

  if (!presence.mounted) return null;
  const closing = presence.closing;
  const listboxId = `${baseId}-listbox`;
  const searching = wantsServer && server.loading;
  const nothing = !pending && flat.length === 0 && !searching;

  const content = (
    <div
      role={closing ? undefined : 'dialog'}
      aria-modal={closing ? undefined : 'true'}
      aria-label={t('palette.title')}
      aria-hidden={closing || undefined}
      inert={closing || undefined}
      onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}
      className={`fixed inset-0 z-[60] flex items-start justify-center bg-[var(--backdrop)] sm:px-4 sm:pt-[12vh] ${closing ? 'animate-overlayOut pointer-events-none' : 'animate-overlayIn'}`}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        className={`flex h-[100dvh] w-full flex-col overflow-hidden bg-[var(--background)] text-[var(--foreground)] focus:outline-none sm:h-auto sm:max-h-[min(560px,76vh)] sm:max-w-xl sm:rounded-[var(--radius-xl)] sm:border sm:border-[var(--border)] sm:shadow-[var(--shadow-dialog)] ${closing ? 'animate-fadeOut' : 'animate-fadeIn'}`}
      >
        <div className="flex flex-none items-center gap-2 border-b border-[var(--border)] px-4 py-3">
          <MorphIcon icon={Search} size={16} className="flex-none text-[var(--muted-foreground)]" />
          <input
            ref={inputRef}
            role="combobox"
            aria-expanded="true"
            aria-controls={listboxId}
            aria-autocomplete="list"
            aria-activedescendant={activeItem && !pending ? optionId(activeItem) : undefined}
            aria-label={t('palette.inputLabel')}
            placeholder={t('palette.placeholder')}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onKeyDown}
            enterKeyHint="go"
            autoComplete="off"
            spellCheck={false}
            className="min-w-0 flex-1 border-0 bg-transparent text-base outline-none placeholder:text-[var(--muted-foreground)] sm:text-sm"
          />
          <button type="button" className="icon-button flex-none" aria-label={t('common.close')} title={t('common.closeEsc')}
            onClick={onClose}>
            <MorphIcon icon={X} size={16} />
          </button>
        </div>
        <div role="toolbar" aria-label={t('palette.filterLabel')}
          className="no-scrollbar flex flex-none gap-1.5 overflow-x-auto border-b border-[var(--border)] px-4 py-2">
          {FILTERS.map((value) => (
            <button key={value} type="button" aria-pressed={filter === value}
              onClick={() => { setFilter(value); inputRef.current?.focus(); }}
              className={`flex-none rounded-full border px-2.5 py-1 text-xs ${filter === value
                ? 'border-[var(--foreground)] bg-[var(--foreground)] text-[var(--background)]'
                : 'border-[var(--border)] text-[var(--muted-foreground)] hover:text-[var(--foreground)]'}`}>
              {t(`palette.filters.${value}`)}
            </button>
          ))}
        </div>
        {/* Cuộn được bằng bàn phím khi Tab tới (axe scrollable-region-focusable); chọn mục vẫn bằng mũi tên ở ô tìm. */}
        <div ref={listRef} tabIndex={0} className="min-h-0 flex-1 overflow-y-auto px-2 py-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--ring)]">
          <div id={listboxId} role="listbox" aria-label={t('palette.resultsLabel')}>
            <ResultGroups results={shown} activeItem={shownActive} baseId={baseId} onHover={hoverItem} onRun={runItem} />
          </div>
          <div role="status" className="px-2 py-2 text-xs text-[var(--muted-foreground)]">
            {searching ? t('palette.searching')
              : server.failed && wantsServer ? t('palette.searchFailed')
                : nothing ? t('palette.empty') : ''}
          </div>
        </div>
        <div className="hidden flex-none items-center gap-3 border-t border-[var(--border)] px-4 py-2 text-[11px] text-[var(--muted-foreground)] sm:flex">
          <span>{t('palette.footer.navigate')}</span>
          <span>{t('palette.footer.open')}</span>
          <span>{t('palette.footer.close')}</span>
        </div>
      </div>
    </div>
  );
  return createPortal(content, document.body);
}
