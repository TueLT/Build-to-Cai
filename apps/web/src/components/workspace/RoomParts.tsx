import React from 'react';
import { useTranslation } from 'react-i18next';
import { Hash, Lock, Share2, Users } from 'lucide';
import type { ConversationView, Message, RoomMemberView, RoomView } from '../../api/client';
import { MorphIcon } from '../common/MorphIcon';
import { AgentRefAvatar } from './AgentAvatar';
import { useRefDisplay } from './identityDisplay';

/*
 * Phòng nhiều người (Spec 055 slice 4): mục "Phòng" ở sidebar, đầu phòng (thành viên + agent như đồng đội), thẻ "xem riêng"
 * (Chia sẻ với nhóm / Giữ riêng) và dòng "đã trả lời riêng". Kiểu Grok Bot ở mức platform (phòng, đồng đội), kiểu Claude
 * Code trong hội thoại (dòng gọn, chi tiết một cú bấm).
 */

/** Sắc độ ổn định theo `color_index` (0..7) của thành viên — huy hiệu, viền màu requester, @nhắc người dùng chung. */
const MEMBER_HUES = [210, 150, 35, 280, 0, 185, 320, 95];

/** `hue`: sắc độ cho viền màu requester (`.requester-rail`) và @nhắc người (`.mention`); độ sáng do CSS chọn theo giao
 * diện sáng/tối để đủ tương phản. */
export function memberTone(colorIndex: number): { color: string; background: string; hue: number } {
  const hue = MEMBER_HUES[((colorIndex % MEMBER_HUES.length) + MEMBER_HUES.length) % MEMBER_HUES.length];
  return { color: `hsl(${hue} 65% 42%)`, background: `hsl(${hue} 65% 50% / 0.14)`, hue };
}

function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  return (words.length > 1 ? words[0][0] + words[words.length - 1][0] : (words[0] ?? '?').slice(0, 2)).toUpperCase();
}

/** Huy hiệu chữ đầu tên của một thành viên phòng, theo màu ổn định của người đó. */
export function MemberBadge({ member, size = 20 }: { member: RoomMemberView; size?: number }) {
  const tone = memberTone(member.color_index);
  return (
    <span aria-hidden="true" title={member.display_name}
      className="inline-flex flex-none items-center justify-center rounded-full font-semibold"
      style={{ width: size, height: size, fontSize: Math.max(9, Math.round(size * 0.42)), ...tone }}>
      {initials(member.display_name)}
    </span>
  );
}

/** Hội thoại của phòng dạng `ConversationView` để mở bằng luồng hội thoại sẵn có (tin không nhắc @ đi tới lead). */
export function roomConversation(room: RoomView, conversationId: string): ConversationView {
  return {
    conversation_id: conversationId, target_agent_id: room.lead_agent_id, created_at: new Date(0).toISOString(),
    version: 0, title: room.name, thread_count: 0, kind: 'room', room_id: room.room_id,
  };
}

/** Mục "Phòng" của sidebar, đặt trên danh sách hội thoại riêng. Không có phòng nào → không hiện gì. */
export function SidebarRooms({ rooms, activeConversationId, onOpenRoom }: {
  rooms: RoomView[];
  activeConversationId?: string | null;
  onOpenRoom: (room: RoomView) => void;
}) {
  const { t } = useTranslation();
  if (rooms.length === 0) return null;
  return (
    <section aria-label={t('rooms.section')} data-testid="sidebar-rooms">
      <div className="sidebar-section">
        <span className="sidebar-section-toggle">{t('rooms.section')}</span>
      </div>
      <div className="agent-threads">
        {rooms.map((room) => {
          const active = !!room.conversation_id && room.conversation_id === activeConversationId;
          return (
            <button key={room.room_id} type="button" onClick={() => onOpenRoom(room)}
              aria-current={active ? 'page' : undefined}
              className={`conversation min-w-0 ${active ? 'active' : ''}`}>
              <MorphIcon icon={Hash} size={13} className="flex-none text-[var(--muted-foreground)]" />
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="title" title={room.name}>{room.name}</span>
                <span className="truncate text-[11px] text-[var(--muted-foreground)]">
                  {t('rooms.counts', { people: room.members.length, agents: room.agent_ids.length })}
                </span>
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

/** Đầu phòng: tên, người và agent của phòng như đồng đội (agent chính đứng đầu). */
export function RoomHeader({ room, viewer }: { room: RoomView; viewer: string }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const agents = [room.lead_agent_id, ...room.agent_ids.filter((id) => id !== room.lead_agent_id)];
  return (
    <div data-testid="room-header" className="flex min-w-0 flex-1 items-center gap-3 text-xs">
      <span className="flex min-w-0 items-center gap-1.5 font-semibold text-[var(--foreground)]">
        <MorphIcon icon={Hash} size={14} className="flex-none text-[var(--muted-foreground)]" />
        <span className="truncate">{room.name}</span>
      </span>
      <span className="flex min-w-0 items-center gap-1" role="list" aria-label={t('rooms.members')}>
        <MorphIcon icon={Users} size={12} className="flex-none text-[var(--muted-foreground)]" />
        {room.members.map((member) => (
          <span key={member.principal_id} role="listitem" className="flex items-center"
            aria-label={member.principal_id === viewer ? t('rooms.you', { name: member.display_name }) : member.display_name}>
            <MemberBadge member={member} />
          </span>
        ))}
      </span>
      <span className="hidden min-w-0 items-center gap-1 sm:flex" role="list" aria-label={t('rooms.agents')}>
        {agents.map((agentId) => (
          <span key={agentId} role="listitem" title={refDisplay(agentId).label}
            aria-label={agentId === room.lead_agent_id ? t('rooms.lead', { name: refDisplay(agentId).label })
              : refDisplay(agentId).label}
            className={`flex items-center rounded-md p-0.5 ${agentId === room.lead_agent_id ? 'bg-[var(--secondary)]' : ''}`}>
            <AgentRefAvatar agentRef={agentId} size={16} />
          </span>
        ))}
      </span>
    </div>
  );
}

const KEPT_PRIVATE_KEY = 'cai.rooms.keptPrivate';

function readKept(): string[] {
  try {
    const raw = window.localStorage.getItem(KEPT_PRIVATE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string') : [];
  } catch {
    return [];
  }
}

/** Q10.4: câu trả lời "xem riêng" của chính viewer — Chia sẻ với nhóm / Giữ riêng. "Giữ riêng" chỉ ẩn lời nhắc trên máy
 * này (tin vẫn riêng trên server); chia sẻ gọi `POST /messages/{id}/share`. */
export function PrivateAnswerNote({ message, onShare }: { message: Message; onShare: (messageId: string) => Promise<void> }) {
  const { t } = useTranslation();
  const [kept, setKept] = React.useState(() => readKept().includes(message.message_id));
  const [sharing, setSharing] = React.useState(false);
  const [failed, setFailed] = React.useState(false);
  const keep = () => {
    setKept(true);
    try {
      window.localStorage.setItem(KEPT_PRIVATE_KEY, JSON.stringify([...readKept(), message.message_id].slice(-200)));
    } catch { /* storage bị chặn: chỉ ẩn trong phiên này */ }
  };
  const share = async () => {
    setSharing(true);
    setFailed(false);
    try { await onShare(message.message_id); } catch { setFailed(true); } finally { setSharing(false); }
  };
  return (
    <div data-testid="private-answer" className="flex w-full flex-wrap items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--secondary)] px-3 py-1.5 text-xs text-[var(--muted-foreground)]">
      <MorphIcon icon={Lock} size={12} className="flex-none" />
      <span className="min-w-0 flex-1">{kept ? t('rooms.private.kept') : t('rooms.private.note')}</span>
      {failed && <span role="alert" className="text-[var(--red)]">{t('rooms.private.shareFailed')}</span>}
      {!kept && (
        <span className="flex gap-1.5">
          <button type="button" className="btn primary !h-7 gap-1 !px-2 text-xs" disabled={sharing} onClick={() => void share()}>
            <MorphIcon icon={Share2} size={12} />
            {t('rooms.private.share')}
          </button>
          <button type="button" className="btn ghost !h-7 !px-2 text-xs" disabled={sharing} onClick={keep}>
            {t('rooms.private.keep')}
          </button>
        </span>
      )}
    </div>
  );
}

/** Dòng gọn thay câu trả lời "xem riêng" của người khác (server đã thay chữ, không trả nguồn/chi tiết). */
export function WithheldAnswer({ message }: { message: Message }) {
  return (
    <p id={`message-${message.message_id}`} data-testid="withheld-answer"
      className="flex items-center gap-2 text-[13px] leading-5 text-[var(--muted-foreground)]">
      <AgentRefAvatar agentRef={message.author_ref} size={16} />
      <MorphIcon icon={Lock} size={12} className="flex-none" />
      <span className="min-w-0 break-words">{message.text}</span>
    </p>
  );
}
