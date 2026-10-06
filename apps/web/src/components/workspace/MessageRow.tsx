/**
 * Hàng tin kiểu Slack (wireframe phòng đã duyệt 04/10, phản hồi #6/#9/#10): avatar 36px · tên đậm · nhãn AGENT · giờ
 * (HH:mm) ở đầu hàng, nội dung bên dưới. Tin của người khác căn trái; tin của chính mình (`own`) căn phải kiểu Messenger —
 * không avatar, tên chỉ còn cho trình đọc màn hình, đầu hàng chỉ có giờ — để nhìn là biết đang đăng nhập role nào. Người dùng
 * có thể chọn bố cục dạng luồng (`useChatLayout() === 'stream'`, kiểu Discord): tin của mình cũng căn trái, có avatar và tên
 * như mọi người (Cài đặt › Giao diện chat). Mục sau của
 * nhóm cùng người (≤ 5 phút) không lặp đầu hàng, giờ hiện ở lề trái khi rê chuột. Thanh thao tác (chép, tải, xem các
 * bước…) chỉ hiện khi rê chuột/focus vào hàng — vẫn Tab tới được.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { useChatLayout } from '../../lib/chatLayout';
import { AgentRefAvatar } from './AgentAvatar';
import { usePersonHue } from './Mentions';
import { useRefDescription, useRefDisplay } from './identityDisplay';

/** Giờ "HH:mm" theo giờ máy; chuỗi không phải thời điểm → rỗng. */
export function formatClock(time: string | null | undefined): string {
  const value = time ? new Date(time) : null;
  if (!value || Number.isNaN(value.getTime())) return '';
  return `${String(value.getHours()).padStart(2, '0')}:${String(value.getMinutes()).padStart(2, '0')}`;
}

/** Nhãn vạch ngày: "Hôm nay · 29/09", "Hôm qua · 28/09", hoặc "<thứ> · 27/09/2026". */
export function useDayLabel(): (time: string) => string {
  const { t, i18n } = useTranslation();
  return React.useCallback((time: string) => {
    const date = new Date(time);
    const short = `${String(date.getDate()).padStart(2, '0')}/${String(date.getMonth() + 1).padStart(2, '0')}`;
    const startOf = (value: Date) => new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
    const days = Math.round((startOf(new Date()) - startOf(date)) / 86_400_000);
    if (days === 0) return t('chat.today', { date: short });
    if (days === 1) return t('chat.yesterday', { date: short });
    const weekday = new Intl.DateTimeFormat(i18n.language, { weekday: 'long' }).format(date);
    return t('chat.otherDay', { weekday, date: `${short}/${date.getFullYear()}` });
  }, [t, i18n.language]);
}

export function DayDivider({ time }: { time: string }) {
  const label = useDayLabel()(time);
  return <div role="separator" aria-label={label} data-testid="day-divider" className="day-divider">{label}</div>;
}

export function UnreadDivider() {
  const { t } = useTranslation();
  return (
    <div role="separator" aria-label={t('chat.unread')} data-testid="unread-divider" className="day-divider unread">
      {t('chat.unread')}
    </div>
  );
}

/** Avatar của người: ô vuông bo góc theo màu thành viên (`--person-hue`), chữ đầu tên. */
export function PersonAvatar({ refId, size = 36 }: { refId: string; size?: number }) {
  const display = useRefDisplay()(refId);
  const hue = usePersonHue()(refId);
  return (
    <span aria-hidden="true" data-testid="person-avatar"
      className="person-avatar inline-flex flex-none select-none items-center justify-center font-semibold"
      style={{ width: size, height: size, borderRadius: Math.round(size / 4.5), fontSize: size >= 30 ? 13 : 12,
        '--person-hue': String(hue) } as React.CSSProperties}>
      {display.initials}
    </span>
  );
}

/** Avatar 36px của agent: mascot theo màu agent trong ô vuông nền nhạt. */
export function AgentAvatarBox({ agentRef, size = 36 }: { agentRef: string; size?: number }) {
  return (
    <span aria-hidden="true" className="inline-flex flex-none items-center justify-center bg-[var(--secondary)]"
      style={{ width: size, height: size, borderRadius: Math.round(size / 4.5) }}>
      <AgentRefAvatar agentRef={agentRef} size={Math.round(size * 0.72)} />
    </span>
  );
}

/** Ref là agent: theo danh sách agent đã biết, hoặc danh bạ ghi `kind = agent`. */
export function useIsAgent(agentIds: ReadonlySet<string>): (ref: string) => boolean {
  const refDisplay = useRefDisplay();
  return React.useCallback((ref: string) => agentIds.has(ref) || refDisplay(ref).kind === 'agent', [agentIds, refDisplay]);
}

export function RowAvatar({ refId, agent, size = 36 }: { refId: string; agent: boolean; size?: number }) {
  return agent ? <AgentAvatarBox agentRef={refId} size={size} /> : <PersonAvatar refId={refId} size={size} />;
}

/** Tên người nói (tooltip là vai trò/mô tả, không phải id — phản hồi #14) + nhãn AGENT. */
export function AuthorName({ refId, agent, className = '' }: { refId: string; agent: boolean; className?: string }) {
  const { t } = useTranslation();
  const display = useRefDisplay()(refId);
  const description = useRefDescription()(refId);
  return (
    <>
      <span data-testid="message-author" title={description || display.label}
        className={`font-bold text-[var(--foreground)] ${className}`}>{display.label}</span>
      {agent && <span className="agent-badge" data-testid="agent-badge">{t('chat.agentBadge')}</span>}
    </>
  );
}

/** Nút của thanh thao tác khi rê chuột. */
export function ToolButton({ label, icon, onClick, pressed }: {
  label: string;
  icon?: React.ReactNode;
  onClick: () => void;
  pressed?: boolean;
}) {
  return (
    <button type="button" className="msg-tool" onClick={onClick} aria-pressed={pressed}>
      {icon}
      <span>{label}</span>
    </button>
  );
}

/**
 * Một hàng của luồng chính. `head`: hàng đầu nhóm (avatar, tên, giờ); không có thì giờ ở lề trái khi rê chuột.
 * `author = null`: mục hệ thống — không avatar, nội dung thẳng cột nội dung.
 */
export function MessageRow({ author, agent = false, own = false, time, head, tools, children, id, label, testId, busy,
  as = 'article', avatarWrap }: {
  author: string | null;
  agent?: boolean;
  /** Tin của người đang xem: hàng căn phải (avatar bên phải). */
  own?: boolean;
  time?: string | null;
  head: boolean;
  tools?: React.ReactNode;
  children: React.ReactNode;
  id?: string;
  label?: string;
  testId?: string;
  busy?: boolean;
  as?: 'article' | 'div';
  /** Bọc avatar đầu hàng (chấm màu người mà agent đang làm cho). */
  avatarWrap?: (avatar: React.ReactNode) => React.ReactNode;
}) {
  const { t } = useTranslation();
  // Chỉ bố cục hai phía mới dồn tin của mình sang phải; dạng luồng coi tin của mình như tin của mọi người.
  const layout = useChatLayout();
  const alignRight = own && layout === 'split';
  const clock = formatClock(time);
  const Tag = as;
  return (
    <Tag id={id} aria-label={label} aria-busy={busy || undefined} data-testid={testId}
      className={`msg-row ${head && author ? 'msg-head-row' : ''} ${alignRight ? 'msg-own' : ''}`}>
      {tools ? <div className="msg-tools" role="toolbar" aria-label={t('chat.actions')}>{tools}</div> : null}
      <div className="msg-avatar flex justify-end">
        {alignRight ? null : head && author ? (avatarWrap ?? ((node: React.ReactNode) => node))(<RowAvatar refId={author} agent={agent} />)
          : clock ? <time className="msg-gutter-time" dateTime={time ?? undefined}>{clock}</time> : null}
      </div>
      <div className="msg-body min-w-0">
        {head && author && (
          <div className="flex flex-wrap items-baseline gap-x-2" data-testid="message-head">
            <AuthorName refId={author} agent={agent} className={alignRight ? 'sr-only' : ''} />
            {clock && <time className="text-[length:var(--chat-meta)] text-[var(--muted-foreground)]" dateTime={time ?? undefined}>{clock}</time>}
          </div>
        )}
        {children}
      </div>
    </Tag>
  );
}
