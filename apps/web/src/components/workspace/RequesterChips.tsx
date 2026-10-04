/**
 * Agent đang làm cho ai (Spec 055 §3, Q10.3/Q14; phản hồi Project Lead 04/10): mọi mục của một yêu cầu — tin của người,
 * dòng tóm tắt hoạt động, dòng việc, dòng hội thoại agent, câu trả lời, phiếu duyệt — có **viền trái theo màu requester**
 * (`RequesterRail`), thay cho chip "cho <Người>"; nhìn là biết mục nào của yêu cầu ai kể cả khi yêu cầu của hai người xen
 * nhau. Huy hiệu chữ đầu tên requester trên avatar agent đang làm (nhiều huy hiệu khi agent chính làm cho nhiều người),
 * bộ lọc "Lọc theo người" (có ô màu của từng người) ở đầu phòng. Chỉ hiện trong phòng (`conversation.kind === 'room'`);
 * hội thoại riêng (một requester) ẩn hết: `palette.show = false`.
 *
 * Màu là màu thành viên phòng (`color_index` của `GET /rooms`, Spec 055 slice 4 — một người giữ một màu ở mọi phòng);
 * người không có trong danh sách thành viên lấy màu theo thứ tự xuất hiện trong hội thoại. Màu không phải tín hiệu duy
 * nhất: viền mang nhãn trợ năng "Yêu cầu của <Người>", bộ lọc ghi tên.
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
  /** Hội thoại là phòng: hiện viền màu, huy hiệu, bộ lọc. */
  show: boolean;
  /** `color` (chữ/huy hiệu), `background` (nền nhạt), `hue` (viền requester, @nhắc) của một người. */
  tone: (ref: string) => { color: string; background: string; hue: number };
}

export function requesterPalette(requests: RequestView[], threads: AgentThreadSummary[] = [],
  { room = false, members = [] }: { room?: boolean; members?: RoomMemberView[] } = {}): RequesterPalette {
  const ordered = [...requests].sort((a, b) => a.enqueue_sequence - b.enqueue_sequence).map((item) => item.requester_id);
  const ids = [...new Set([...ordered, ...threads.flatMap((thread) => (thread.requester_ref ? [thread.requester_ref] : []))])];
  const index = new Map(ids.map((id, position) => [id, position]));
  const colors = new Map(members.map((member) => [member.principal_id, member.color_index]));
  return { ids, show: room, tone: (ref) => memberTone(colors.get(ref) ?? index.get(ref) ?? 0) };
}

/**
 * Viền trái theo màu requester bọc các mục liền nhau của một yêu cầu (kiểu blockquote/rail). Hội thoại riêng hoặc mục
 * không thuộc yêu cầu của ai: không viền.
 */
export function RequesterRail({ refId, palette, children }: {
  refId?: string | null;
  palette: RequesterPalette;
  children: React.ReactNode;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  if (!palette.show || !refId) return <>{children}</>;
  return (
    <div role="group" data-testid="requester-rail" data-requester={refId}
      aria-label={t('room.requestOf', { name: refDisplay(refId).label })}
      className="requester-rail flex min-w-0 flex-col gap-4 pl-3"
      style={{ '--rail-hue': String(palette.tone(refId).hue) } as React.CSSProperties}>
      {children}
    </div>
  );
}

/** Ô màu nhỏ của một người (khung việc "Cho", bộ lọc). Trang trí: tên luôn đi kèm bằng chữ. */
export function RequesterSwatch({ refId, palette }: { refId?: string | null; palette: RequesterPalette }) {
  if (!palette.show || !refId) return null;
  return (
    <span aria-hidden="true" data-testid="requester-swatch" data-requester={refId}
      className="inline-block h-2.5 w-2.5 flex-none rounded-full" style={{ background: palette.tone(refId).color }} />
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

/** "Lọc theo người" ở đầu phòng: chỉ hiện việc/tin của một requester; rỗng = mọi người. Mỗi người có ô màu "●" đúng
 * màu viền của họ (cũng là chú giải màu); người đang lọc có ô màu cạnh ô chọn. */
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
      <RequesterSwatch refId={value || null} palette={palette} />
      <select value={value} onChange={(event) => onChange(event.target.value)} data-testid="requester-filter"
        aria-label={t('room.filter')}
        className="h-7 min-w-0 max-w-[10rem] rounded-md border border-[var(--border)] bg-[var(--card)] px-1.5 text-xs text-[var(--foreground)]">
        <option value="">{t('room.everyone')}</option>
        {palette.ids.map((id) => (
          <option key={id} value={id} data-hue={palette.tone(id).hue} style={{ color: palette.tone(id).color }}>
            {`● ${refDisplay(id).label}`}
          </option>
        ))}
      </select>
    </label>
  );
}
