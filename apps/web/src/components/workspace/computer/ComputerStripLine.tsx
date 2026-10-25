import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { Monitor } from 'lucide';
import { listComputerSessions, type ComputerSessionView } from '../../../api/client';
import { useApiResource } from '../../../api/useApiResource';
import { MorphIcon } from '../../common/MorphIcon';
import { useRefDisplay } from '../identityDisplay';
import { pageLabel } from './computerLabels';

const REFRESH_MS = 5000;

/**
 * Phiên máy tính đang sống của chính người xem cho các agent của hội thoại này (agent đích/của phòng và agent đã chạy
 * trong hội thoại). Đọc lại định kỳ khi trang đang hiện; lỗi đọc thì không hiện dòng nào (dải "đang làm" không là chỗ
 * báo lỗi).
 */
export function useConversationComputers(devUser: string, agentIds: readonly string[], enabled: boolean): ComputerSessionView[] {
  const key = [...new Set(agentIds)].sort().join(',');
  const resource = useApiResource(
    (signal) => (enabled && key ? listComputerSessions({ devUser, signal }) : Promise.resolve({ items: [] })),
    [devUser, key, enabled], enabled && key ? REFRESH_MS : undefined, `computer:sessions:${devUser}`);
  return useMemo(() => {
    const wanted = new Set(key.split(','));
    return (resource.data?.items ?? []).filter((session) => wanted.has(session.agent_id)
      && session.status !== 'ended' && session.status !== 'failed');
  }, [resource.data, key]);
}

/** Dòng "đang dùng máy tính" trong dải đang làm (Spec 171 §1): bấm để xem trực tiếp ở khung bên phải. */
export function ComputerStripLine({ session, onOpen }: { session: ComputerSessionView; onOpen: (sessionId: string) => void }) {
  const { t } = useTranslation();
  const refDisplay = useRefDisplay();
  const page = pageLabel(session.url, session.title);
  return (
    <button type="button" data-testid="live-computer" onClick={() => onOpen(session.session_id)}
      className="-ml-1.5 flex min-w-0 max-w-full flex-wrap items-center gap-x-1.5 gap-y-0.5 rounded-md px-1.5 py-0.5 text-left text-[length:var(--chat-small)] text-[var(--muted-foreground)] hover:bg-[var(--secondary)]">
      {/* Hai cụm: hẹp (điện thoại, tiếng Anh, tên agent dài) thì nhãn và "Xem" xuống hàng dưới, không bị cắt; tên trang co
          trước, rồi tên agent. */}
      <span className="flex min-w-0 max-w-full items-center gap-1.5">
        <MorphIcon icon={Monitor} size={16} className="flex-none" />
        <span className="max-w-[50%] flex-none truncate font-semibold text-[var(--foreground)]">{refDisplay(session.agent_id).label}</span>
        <span className="flex-none">{t(session.status === 'starting' ? 'computer.strip.starting' : 'computer.strip.using')}</span>
        {page && <><span aria-hidden="true" className="flex-none">·</span><span className="min-w-0 shrink-[16] truncate">{page}</span></>}
      </span>
      <span className="flex flex-none items-center gap-1.5">
        {/* Đang điều khiển thì phiên cũng được giữ (`waiting_for_user`): "Bạn đang điều khiển" đứng trước "Cần bạn". */}
        {session.controller === 'user' ? <span className="badge decide">{t('computer.live.youControl')}</span>
          : session.waiting_for_user ? <span className="badge amber">{t('computer.live.needsYou')}</span> : null}
        <span className="font-medium link">{t('computer.strip.watch')}</span>
      </span>
    </button>
  );
}
