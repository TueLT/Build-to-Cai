/**
 * Agent đang làm cho ai (Spec 055 §3, Q10.3/Q14): chip "cho <Người>" theo màu requester trên dòng việc và tin agent, huy
 * hiệu chữ đầu tên requester trên avatar agent đang làm (nhiều huy hiệu khi agent chính làm cho nhiều người), bộ lọc "Lọc
 * theo người" ở đầu phòng. Chỉ hiện trong phòng (`conversation.kind === 'room'`); hội thoại riêng ẩn hết:
 * `palette.show = false`.
 *
 * Màu là màu thành viên phòng (`color_index` của `GET /rooms`, Spec 055 slice 4 — một người giữ một màu ở mọi phòng);
 * người không có trong danh sách thành viên lấy màu theo thứ tự xuất hiện trong hội thoại.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, RequestView, RoomMemberView } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { Filter } from 'lucide';
import { useRefDisplay } from './identityDisplay';
import { memberTone } from './RoomParts';

export interface RequesterPalette {
  /** Requester theo thứ tự xuất hiện. */
  ids: string[];
  /** Hội thoại là phòng: hiện chip, huy hiệu, bộ lọc. */
  show: boolean;
  /** `color` (chữ/huy hiệu) và `background` (nền chip) của một người. */
  tone: (ref: string) => { color: string; background: string };
}

export function requesterPalette(requests: RequestView[], threads: AgentThreadSummary[] = [],
  { room = false, members = [] }: { room?: boolean; members?: RoomMemberView[] } = {}): RequesterPalette {
  const ordered = [...requests].sort((a, b) => a.enqueue_sequence - b.enqueue_sequence).map((item) => item.requester_id);
  const ids = [...new Set([...ordered, ...threads.flatMap((thread) => (thread.requester_ref ? [thread.requester_ref] : []))])];
  const index = new Map(ids.map((id, position) => [id, position]));
  const colors = new Map(members.map((member) => [member.principal_id, member.color_index]));
  return { ids, show: room, tone: (ref) => memberTone(colors.get(ref) ?? index.get(ref) ?? 0) };
}

/** Chip "cho <Người>"; ẩn ở hội thoại một requester. */
export function RequesterChip({ refId, palette }: { refId?: string | null; palette: RequesterPalette }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  if (!palette.show || !refId) return null;
  const tone = palette.tone(refId);
  return (
    <span data-testid="requester-chip" data-requester={refId}
      className="inline-flex max-w-[12rem] flex-none items-center truncate rounded-full px-1.5 py-px text-[11px] font-medium"
      style={{ background: tone.background, color: tone.color }}>
      {t('room.for', { name: refDisplay(refId).label })}
    </span>
  );
}

/** Avatar kèm huy hiệu chữ đầu tên các requester mà agent đang làm cho (góc dưới phải). */
export function WithRequesterBadges({ refs, palette, children }: {
  refs: string[];
  palette: RequesterPalette;
  children: React.ReactNode;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const shown = palette.show ? [...new Set(refs)] : [];
  if (!shown.length) return <>{children}</>;
  return (
    <span className="relative inline-flex flex-none">
      {children}
      <span className="absolute -bottom-1.5 -right-2 flex" aria-label={t('room.workingFor', {
        names: shown.map((ref) => refDisplay(ref).label).join(', ') })}>
        {shown.map((ref) => {
          const tone = palette.tone(ref);
          return (
            <span key={ref} data-testid="requester-badge" title={refDisplay(ref).label}
              className="-ml-1 grid h-3.5 min-w-3.5 place-items-center rounded-full border border-[var(--background)] px-0.5 text-[8px] font-bold leading-none"
              style={{ background: tone.color, color: 'var(--background)' }}>
              {refDisplay(ref).initials}
            </span>
          );
        })}
      </span>
    </span>
  );
}

/** "Lọc theo người" ở đầu phòng: chỉ hiện việc/tin của một requester; rỗng = mọi người. */
export function RequesterFilter({ palette, value, onChange }: {
  palette: RequesterPalette;
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  if (!palette.show) return null;
  return (
    <label className="flex min-w-0 items-center gap-1.5 text-xs text-[var(--muted-foreground)]">
      <MorphIcon icon={Filter} size={13} className="flex-none" />
      <span className="sr-only sm:not-sr-only">{t('room.filter')}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)} data-testid="requester-filter"
        aria-label={t('room.filter')}
        className="h-7 min-w-0 max-w-[10rem] rounded-md border border-[var(--border)] bg-[var(--card)] px-1.5 text-xs text-[var(--foreground)]">
        <option value="">{t('room.everyone')}</option>
        {palette.ids.map((id) => <option key={id} value={id}>{refDisplay(id).label}</option>)}
      </select>
    </label>
  );
}
