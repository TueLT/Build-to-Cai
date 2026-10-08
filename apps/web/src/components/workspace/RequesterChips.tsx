/**
 * Agent đang làm cho ai (Spec 055 §3, Q10.3/Q14; wireframe phòng kiểu Slack 04/10, phản hồi #19/#20): màu người yêu cầu
 * là **thanh trái 4px trên câu trả lời của agent** kèm dòng "trả lời @<Người>" (thay viền bao cả yêu cầu); huy hiệu chữ
 * đầu tên requester trên avatar agent đang làm; bộ lọc "Lọc theo người" là popover có chấm màu thật của từng người. Chỉ
 * hiện trong phòng (`conversation.kind === 'room'`); hội thoại riêng (một requester) ẩn hết: `palette.show = false`.
 *
 * Màu là màu thành viên phòng (`color_index` của `GET /rooms`, Spec 055 slice 4 — một người giữ một màu ở mọi phòng);
 * người không có trong danh sách thành viên lấy màu theo thứ tự xuất hiện trong hội thoại. Màu không phải tín hiệu duy
 * nhất: dòng "trả lời @<Người>" ghi tên, bộ lọc ghi tên.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { AgentThreadSummary, RequestView, RoomMemberView } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { Dropdown } from '../common/Dropdown';
import { Filter } from 'lucide';
import { useRefDisplay } from './identityDisplay';
import { memberTone } from './RoomParts';

export interface RequesterPalette {
  /** Requester theo thứ tự xuất hiện. */
  ids: string[];
  /** Hội thoại là phòng: hiện thanh màu, huy hiệu, bộ lọc. */
  show: boolean;
  /** `color` (chữ/huy hiệu), `background` (nền nhạt), `hue` (thanh màu, avatar, @nhắc) của một người. */
  tone: (ref: string) => { color: string; background: string; hue: number };
}

export function requesterPalette(requests: RequestView[], threads: AgentThreadSummary[] = [],
  { room = false, members = [] }: { room?: boolean; members?: RoomMemberView[] } = {}): RequesterPalette {
  const ordered = [...requests].sort((a, b) => a.enqueue_sequence - b.enqueue_sequence).map((item) => item.requester_id);
  const ids = [...new Set([...ordered, ...threads.flatMap((thread) => (thread.requester_ref ? [thread.requester_ref] : []))])];
  const index = new Map(ids.map((id, position) => [id, position]));
  const colors = new Map(members.map((member) => [member.principal_id, member.color_index]));
  // Thành viên phòng chưa gửi gì vẫn có màu (avatar, @nhắc) theo `color_index`.
  return { ids, show: room, tone: (ref) => memberTone(colors.get(ref) ?? index.get(ref) ?? 0) };
}

/** Chấm màu của một người (khung luồng "Cho", bộ lọc). Trang trí: tên luôn đi kèm bằng chữ. */
export function RequesterSwatch({ refId, palette }: { refId?: string | null; palette: RequesterPalette }) {
  if (!palette.show || !refId) return null;
  return (
    <span aria-hidden="true" data-testid="requester-swatch" data-requester={refId} data-hue={palette.tone(refId).hue}
      className="person-dot inline-block h-2.5 w-2.5 flex-none rounded-full"
      style={{ '--person-hue': String(palette.tone(refId).hue) } as React.CSSProperties} />
  );
}

/** Avatar kèm chấm màu các requester mà agent đang làm cho (góc dưới phải). */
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
      <span className="absolute -bottom-1 -right-1 flex" aria-label={t('room.workingFor', {
        names: shown.map((ref) => refDisplay(ref).label).join(', ') })}>
        {shown.map((ref) => (
          // Chấm màu người (không chữ dưới 12px); tên ở tooltip và nhãn trợ năng.
          <span key={ref} data-testid="requester-badge" title={refDisplay(ref).label}
            className="person-dot -ml-1 block h-3 w-3 rounded-full border-2 border-[var(--background)]"
            style={{ '--person-hue': String(palette.tone(ref).hue) } as React.CSSProperties} />
        ))}
      </span>
    </span>
  );
}

/** "Lọc theo người" ở đầu phòng (phản hồi #19: popover có chấm màu thật thay `<select>`): chỉ hiện việc/tin của một
 * requester; rỗng = mọi người. */
export function RequesterFilter({ palette, value, onChange }: {
  palette: RequesterPalette;
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  if (!palette.show) return null;
  const options = [
    { value: '', label: t('room.everyone'), icon: <MorphIcon icon={Filter} size={12} className="text-[var(--muted-foreground)]" /> },
    ...palette.ids.map((id) => ({ value: id, label: refDisplay(id).label, icon: <RequesterSwatch refId={id} palette={palette} /> })),
  ];
  return (
    <span data-testid="requester-filter" className="inline-flex flex-none">
      <Dropdown options={options} value={value} onChange={onChange} size="md" variant="ghost" align="right" aria-label={t('room.filter')}
        placeholder={t('room.filter')} />
    </span>
  );
}
