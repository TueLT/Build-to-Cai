import React from 'react';
import { useTranslation } from 'react-i18next';
import { Hash, Lock, Share2 } from 'lucide';
import type { ConversationView, Message, RoomView } from '../../api/client';
import { AvatarGroup } from '../common/AvatarGroup';
import { toast } from '../common/Toaster';
import { MorphIcon } from '../common/MorphIcon';
import { previewText } from './displayText';
import { useRefDisplay } from './identityDisplay';
import { AgentAvatarBox, PersonAvatar } from './MessageRow';
import { MentionColorProvider, usePersonHue } from './Mentions';
import { useOpenAgentProfile } from './agentProfileLink';

/*
 * Phòng nhiều người (Spec 055 slice 4): mục "Phòng" ở sidebar, đầu phòng (thành viên + agent như đồng đội), thẻ "xem riêng"
 * (Chia sẻ với nhóm / Giữ riêng) và dòng "đã trả lời riêng". Kiểu Grok Bot ở mức platform (phòng, đồng đội), kiểu Claude
 * Code trong hội thoại (dòng gọn, chi tiết một cú bấm).
 */

/**
 * Sắc độ ổn định theo `color_index` (0..7) của thành viên — avatar, @nhắc người, thanh màu câu trả lời, chấm của bộ lọc.
 * Phản hồi #7 ("đổi màu của role, vì màu agent cần đổi asset"): màu người tránh hẳn năm màu mascot của agent (đỏ ~357°,
 * vàng ~43°, xanh lá ~140°, xanh lam ~220°, tím ~266° — `MASCOT_COLORS`) với khoảng cách ≥ 25°; chỉ còn ba dải
 * 68–115° (xanh nõn chuối, ô liu), 165–195° (xanh mòng két, lơ), 291–332° — dải này chỉ lấy cánh sen 314° (hồng sát đỏ, tím sát tím của
 * agent nhìn dễ lẫn khi tối màu). Thứ tự để hai người đầu đã
 * khác nhau rõ (mòng két, xanh nõn chuối như wireframe).
 */
export const MEMBER_HUES = [176, 88, 314, 194, 72, 166, 108, 186];

/** `hue`: sắc độ cho avatar (`.person-avatar`), chấm của bộ lọc và @nhắc người (`.mention`); độ
 * sáng do CSS chọn theo giao diện sáng/tối để đủ tương phản. */
export function memberTone(colorIndex: number): { color: string; background: string; hue: number } {
  const hue = MEMBER_HUES[((colorIndex % MEMBER_HUES.length) + MEMBER_HUES.length) % MEMBER_HUES.length];
  return { color: `hsl(${hue} 65% 34%)`, background: `hsl(${hue} 65% 45% / 0.14)`, hue };
}

/** Hội thoại của phòng dạng `ConversationView` để mở bằng luồng hội thoại sẵn có (tin không nhắc @ đi tới lead). */
export function roomConversation(room: RoomView, conversationId: string): ConversationView {
  return {
    conversation_id: conversationId, target_agent_id: room.lead_agent_id, created_at: new Date(0).toISOString(),
    version: 0, title: room.name, thread_count: 0, kind: 'room', room_id: room.room_id,
  };
}

/** Mục "Phòng" của sidebar, đặt trên danh sách hội thoại riêng. Không có phòng nào → không hiện gì. */
export function SidebarRooms({ rooms, activeConversationId, onOpenRoom, forceOpen = false }: {
  rooms: RoomView[];
  activeConversationId?: string | null;
  onOpenRoom: (room: RoomView) => void;
  /** Thanh thu gọn: không có tiêu đề để bấm nên luôn hiện danh sách. */
  forceOpen?: boolean;
}) {
  const { t } = useTranslation();
  // Bấm tiêu đề "Phòng" để thu/mở (không mũi tên, như nhóm Agent & cuộc trò chuyện).
  const [toggledOpen, setToggledOpen] = React.useState(true);
  const open = toggledOpen || forceOpen;
  if (rooms.length === 0) return null;
  return (
    <section aria-label={t('rooms.section')} data-testid="sidebar-rooms">
      <div className="sidebar-section">
        <button type="button" className="sidebar-section-toggle" aria-expanded={open} onClick={() => setToggledOpen(!toggledOpen)}>
          <span>{t('rooms.section')}</span>
        </button>
      </div>
      {open && <div className="agent-threads">
        {rooms.map((room) => {
          const active = !!room.conversation_id && room.conversation_id === activeConversationId;
          return (
            <button key={room.room_id} type="button" onClick={() => onOpenRoom(room)}
              aria-current={active ? 'page' : undefined} data-rail-tip={room.name}
              className={`conversation min-w-0 ${active ? 'active' : ''}`}>
              <MorphIcon icon={Hash} size={13} className="flex-none text-[var(--muted-foreground)]" />
              <span className="rail-label flex min-w-0 flex-1 flex-col">
                <span className="title" title={room.name}>{room.name}</span>
                <span className="truncate text-xs text-[var(--muted-foreground)]">
                  {t('rooms.counts', { people: room.members.length, agents: room.agent_ids.length })}
                </span>
              </span>
            </button>
          );
        })}
      </div>}
    </section>
  );
}

/** Popover nhỏ của thanh phòng: nút mở/đóng, Esc hoặc bấm ra ngoài thì đóng (focus về nút). */
function BarPopover({ label, trigger, testId, children, buttonClassName = '', align = 'right' }: {
  label: string;
  trigger: React.ReactNode;
  testId?: string;
  children: (close: () => void) => React.ReactNode;
  buttonClassName?: string;
  /** Mép của bảng thẳng hàng với nút: `left` cho nút nằm sát sidebar (bảng rộng 340px, canh phải sẽ tràn sang sidebar). */
  align?: 'left' | 'right';
}) {
  const [open, setOpen] = React.useState(false);
  const ref = React.useRef<HTMLDivElement>(null);
  const buttonRef = React.useRef<HTMLButtonElement>(null);
  const panelId = React.useId();
  React.useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => { if (!ref.current?.contains(event.target as Node)) setOpen(false); };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      setOpen(false);
      buttonRef.current?.focus();
    };
    document.addEventListener('pointerdown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('pointerdown', onPointer); document.removeEventListener('keydown', onKey); };
  }, [open]);
  return (
    <div ref={ref} className="relative flex-none">
      <button ref={buttonRef} type="button" data-testid={testId} aria-expanded={open} aria-controls={open ? panelId : undefined}
        aria-label={label} title={label} onClick={() => setOpen(!open)}
        className={`flex h-8 items-center gap-1.5 rounded-lg px-2 text-[length:var(--chat-small)] font-semibold text-[var(--foreground)] hover:bg-[var(--secondary)] ${buttonClassName}`}>
        {trigger}
      </button>
      {open && (
        <div id={panelId} role="dialog" aria-label={label}
          className={`absolute ${align === 'left' ? 'left-0' : 'right-0'} top-full z-40 mt-1.5 max-h-[70vh] w-[min(340px,calc(100vw-2rem))] overflow-y-auto rounded-xl bg-[var(--card)] p-2 shadow-lg`}>
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

/** Đường kính avatar trong nhóm ảnh thành viên của thanh phòng (px). */
const AVATAR_PILE_SIZE = 26;

/** Một việc đang chạy trong phòng (lượt của agent gốc hoặc việc agent giao) cho danh sách "Việc đang chạy". */
export interface RunningTask {
  key: string;
  agentRef: string;
  title: string;
  status: React.ReactNode;
  onOpen: () => void;
}

/**
 * Thanh phòng (wireframe 04/10, phản hồi #16/#18): nhóm ảnh thành viên kèm số (người + agent) bấm ra bảng thành viên
 * (người: vai trò, màu; agent: mô tả, agent chính), nút "Việc đang chạy · N" mở danh sách việc đang chạy, và các nút thêm
 * (bộ lọc theo người, bảng tiến độ). Đứng cạnh tên phòng ở đầu khung chat (RoomHeader).
 */
export function RoomBar({ room, viewer, running, children }: {
  room: RoomView;
  viewer: string;
  running: RunningTask[];
  children?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const openAgent = useOpenAgentProfile();
  const agents = [room.lead_agent_id, ...room.agent_ids.filter((id) => id !== room.lead_agent_id)];
  const total = room.members.length + agents.length;
  // Thứ tự cố định: người theo thứ tự thành viên phòng, rồi agent (agent chính đứng đầu); AvatarGroup lo "+N".
  const pile = [
    ...room.members.map((member) => ({ key: `person-${member.principal_id}`, label: member.display_name,
      fallback: <PersonAvatar refId={member.principal_id} size={AVATAR_PILE_SIZE} /> })),
    ...agents.map((id) => ({ key: `agent-${id}`, label: refDisplay(id).label,
      fallback: <AgentAvatarBox agentRef={id} size={AVATAR_PILE_SIZE} /> })),
  ];
  // Màu người theo `color_index` của thành viên phòng.
  const outerHue = usePersonHue();
  const hueOf = React.useCallback((ref: string) => {
    const member = room.members.find((item) => item.principal_id === ref);
    return member ? memberTone(member.color_index).hue : outerHue(ref);
  }, [room.members, outerHue]);
  return (
    <MentionColorProvider hueOf={hueOf}>
    <div data-testid="room-header" className="flex min-w-0 items-center justify-end gap-2">
      <BarPopover testId="room-members" align="left" label={t('rooms.membersCount', { count: total })} trigger={(
        <>
          <span className="hidden sm:flex" aria-hidden="true">
            <AvatarGroup items={pile} max={4} size={AVATAR_PILE_SIZE} />
          </span>
          {/* Dưới `sm` nhóm ảnh ẩn: giữ số để nút không trống. */}
          <span className="sm:hidden">{total}</span>
        </>
      )}>
        {(close) => (
          <div className="flex flex-col gap-3 text-[length:var(--chat-small)]">
            <section aria-label={t('rooms.members')}>
              <h3 className="px-1 pb-1 text-[length:var(--chat-meta)] font-semibold text-[var(--muted-foreground)]">
                {t('rooms.peopleHeading', { count: room.members.length })}
              </h3>
              <ul role="list" aria-label={t('rooms.members')} className="flex flex-col gap-1">
                {room.members.map((member) => (
                  <li key={member.principal_id} role="listitem" className="flex items-center gap-2 rounded-lg px-1 py-1"
                    aria-label={member.principal_id === viewer ? t('rooms.you', { name: member.display_name }) : member.display_name}>
                    <PersonAvatar refId={member.principal_id} size={28} />
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate font-semibold text-[var(--foreground)]">
                        {member.principal_id === viewer ? t('rooms.you', { name: member.display_name }) : member.display_name}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </section>
            <section aria-label={t('rooms.agents')}>
              <h3 className="px-1 pb-1 text-[length:var(--chat-meta)] font-semibold text-[var(--muted-foreground)]">
                {t('rooms.agentsHeading', { count: agents.length })}
              </h3>
              <ul role="list" aria-label={t('rooms.agents')} className="flex flex-col gap-1">
                {agents.map((agentId) => {
                  const row = (
                    <>
                      <AgentAvatarBox agentRef={agentId} size={28} />
                      <span className="flex min-w-0 flex-col">
                        <span className="flex items-center gap-1.5 font-semibold text-[var(--foreground)]">
                          <span className="truncate">{refDisplay(agentId).label}</span>
                          {agentId === room.lead_agent_id && <span className="agent-badge">{t('steer.mentionLead')}</span>}
                        </span>
                      </span>
                    </>
                  );
                  return (
                    <li key={agentId} role="listitem"
                      aria-label={agentId === room.lead_agent_id ? t('rooms.lead', { name: refDisplay(agentId).label })
                        : refDisplay(agentId).label}>
                      {/* Bấm agent: đóng bảng thành viên, mở hồ sơ agent ở khung bên phải. */}
                      {openAgent ? (
                        <button type="button" onClick={() => { close(); openAgent(agentId); }}
                          aria-label={t('chat.openAgentProfile', { name: refDisplay(agentId).label })}
                          className="flex w-full items-center gap-2 rounded-lg px-1 py-1 text-left hover:bg-[var(--secondary)]">
                          {row}
                        </button>
                      ) : <div className="flex items-center gap-2 rounded-lg px-1 py-1">{row}</div>}
                    </li>
                  );
                })}
              </ul>
            </section>
          </div>
        )}
      </BarPopover>
      <BarPopover testId="room-running" label={t('rooms.running', { count: running.length })} trigger={(
        <>
          <span aria-hidden="true" className={`h-2 w-2 rounded-full ${running.length ? 'bg-[var(--info)]' : 'bg-[var(--border)]'}`} />
          <span className="hidden md:inline">{t('rooms.running', { count: running.length })}</span>
          <span aria-hidden="true" className="md:hidden">{running.length}</span>
        </>
      )}>
        {(close) => running.length === 0 ? (
          <p className="px-1 py-1 text-[length:var(--chat-small)] text-[var(--muted-foreground)]">{t('rooms.noneRunning')}</p>
        ) : (
          <ul role="list" aria-label={t('rooms.runningList')} className="flex flex-col gap-1">
            {running.map((item) => (
              <li key={item.key}>
                <button type="button" onClick={() => { close(); item.onOpen(); }}
                  className="flex w-full min-w-0 items-start gap-2 rounded-lg px-1.5 py-1.5 text-left hover:bg-[var(--secondary)]">
                  <AgentAvatarBox agentRef={item.agentRef} size={24} />
                  <span className="flex min-w-0 flex-col text-[length:var(--chat-small)]">
                    <span className="truncate font-semibold text-[var(--foreground)]">{refDisplay(item.agentRef).label}</span>
                    <span className="truncate text-[var(--foreground)]" title={previewText(item.title, Infinity)}>
                      {previewText(item.title)}
                    </span>
                    <span className="truncate text-[var(--muted-foreground)]">{item.status}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </BarPopover>
      {children}
    </div>
    </MentionColorProvider>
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
  // Chia sẻ cho người không đọc được nguồn là tiết lộ nội dung: hỏi lại một lần trước khi gọi API.
  const [confirming, setConfirming] = React.useState(false);
  const keep = () => {
    setKept(true);
    try {
      window.localStorage.setItem(KEPT_PRIVATE_KEY, JSON.stringify([...readKept(), message.message_id].slice(-200)));
    } catch { /* storage bị chặn: chỉ ẩn trong phiên này */ }
  };
  const share = async () => {
    setSharing(true);
    try { await onShare(message.message_id); } catch { toast(t('rooms.private.shareFailed'), { severity: 'error' }); } finally { setSharing(false); setConfirming(false); }
  };
  return (
    <div data-testid="private-answer" className="msg-prose flex w-full flex-wrap items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--secondary)] px-3 py-1.5 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">
      <MorphIcon icon={Lock} size={12} className="flex-none" />
      <span className="min-w-0 flex-1">
        {kept ? t('rooms.private.kept') : confirming ? t('rooms.private.confirm') : t('rooms.private.note')}
      </span>
      {!kept && confirming && (
        <span className="flex gap-1.5">
          <button type="button" className="btn primary !h-7 gap-1 !px-2 text-xs" disabled={sharing} onClick={() => void share()}>
            <MorphIcon icon={Share2} size={12} />
            {t('rooms.private.confirmShare')}
          </button>
          <button type="button" className="btn ghost !h-7 !px-2 text-xs" disabled={sharing} onClick={() => setConfirming(false)}>
            {t('rooms.private.cancel')}
          </button>
        </span>
      )}
      {!kept && !confirming && (
        <span className="flex gap-1.5">
          <button type="button" className="btn primary !h-7 gap-1 !px-2 text-xs" disabled={sharing} onClick={() => setConfirming(true)}>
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

/** Câu trả lời đã được requester chia sẻ cho cả phòng nhưng viewer không đọc được một số nguồn của nó (issue #109): chữ
 * hiện bình thường, nguồn/chi tiết bị ẩn — dòng này nói rõ vì sao không thấy "Dựa trên …". */
export function SharedAnswerNote({ message }: { message: Message }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  if (!message.sources_withheld || !message.shared_by) return null;
  return (
    <p data-testid="shared-sources-withheld"
      className="mt-1 flex items-center gap-1.5 text-[length:var(--chat-meta)] text-[var(--muted-foreground)]">
      <MorphIcon icon={Lock} size={12} className="flex-none" />
      <span className="min-w-0">{t('rooms.private.sharedBy', { name: refDisplay(message.shared_by).label })}</span>
    </p>
  );
}

/** Dòng gọn thay câu trả lời bị ẩn (server đã thay chữ, không trả nguồn/chi tiết): "xem riêng" của người khác trong phòng,
 * hoặc người xem thiếu quyền đọc nguồn (`withheld_reason = access`) — khi đó có thể kèm hành động xin quyền (`action`).
 * Chữ lấy theo lý do từ catalog của web (theo ngôn ngữ người xem, Spec 140 §8e); lý do lạ thì dùng chữ của server. */
export function WithheldAnswer({ message, action }: { message: Message; action?: React.ReactNode }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const text = message.withheld_reason === 'access' ? t('rooms.withheld.access')
    : message.withheld_reason === 'private' ? t('rooms.withheld.private', {
      author: refDisplay(message.author_ref).label,
      requester: message.requester_ref ? refDisplay(message.requester_ref).label : t('rooms.withheld.requester'),
    })
    : message.text;
  return (
    <div id={`message-${message.message_id}`} data-testid="withheld-answer" data-reason={message.withheld_reason ?? undefined}
      className="msg-prose flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[length:var(--chat-small)] leading-5 text-[var(--muted-foreground)]">
      <MorphIcon icon={Lock} size={12} className="flex-none" />
      <span className="min-w-0 flex-1 break-words">{text}</span>
      {action}
    </div>
  );
}
