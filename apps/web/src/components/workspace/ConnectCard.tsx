import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError, asApiError, listConnectorAccounts, startConnectorAccountLink, startMyAccountLink,
  type ConnectedAccountView, type ConnectionNeeded, type RunActivityItem,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { ConsentCards } from './ConsentCard';
import { ConnectorTile } from './connectorLogo';
import { isOAuthReturnMessage, openConnectWindow } from './connectWindow';

/**
 * Thẻ "Kết nối" dưới câu trả lời (Spec 137, north star AP-4): lời gọi tool của lượt (agent gốc hoặc agent con) thất bại
 * vì tài khoản của connector chưa kết nối / hết hạn / thiếu quyền → một thẻ cho mỗi connector, ngay trong hội thoại.
 *
 * - Tài khoản riêng (`account: user`): chỉ người yêu cầu thấy; bấm Kết nối mở cửa sổ đăng nhập, xong thẻ thành "Đã kết
 *   nối" kèm "Làm tiếp" (gửi lại agent một câu nhờ làm tiếp).
 * - Tài khoản của tổ chức (`account: org`): admin thấy nút như trên (kèm lời nhắc dùng tài khoản riêng cho agent); người
 *   khác chỉ thấy câu nhờ admin kết nối ở Cài đặt › Kết nối.
 * - Đã kết nối từ trước khi thẻ hiện (lượt cũ, hoặc người khác đã kết nối) → không vẽ gì.
 * - Người hỏi chưa cho agent dùng tài khoản riêng (`reason: consent`, Spec 164) → thẻ "Cho phép" (`ConsentCard`).
 */

/** Mỗi connector (theo loại tài khoản) một thẻ: lần cần gần nhất của lượt; thiếu đồng ý (Spec 164) ở `consentNeeds`. */
export function connectionNeeds(items: RunActivityItem[]): ConnectionNeeded[] {
  const needs = new Map<string, ConnectionNeeded>();
  for (const item of items) {
    const need = item.kind === 'tool_call' ? item.connection_needed : null;
    if (!need || need.reason === 'consent') continue;
    const key = `${need.account}:${need.connector_id}`;
    needs.delete(key);
    needs.set(key, need);
  }
  return [...needs.values()];
}

/** Tài khoản agent sẽ dùng (mặc định) đã dùng được chưa. */
function targetAccount(accounts: ConnectedAccountView[]): ConnectedAccountView | undefined {
  return accounts.find((account) => account.default) ?? accounts[0];
}
const usable = (account: ConnectedAccountView | undefined) =>
  !!account && account.status === 'connected' && account.health !== 'reauth_required' && account.health !== 'missing_scopes';

interface CardsProps {
  items: RunActivityItem[];
  devUser: string;
  /** Người yêu cầu của lượt: thẻ tài khoản riêng chỉ dành cho họ. */
  requester?: string | null;
  /** Hội thoại của lượt: thẻ "Cho phép" ghi đồng ý một lần cho hội thoại này. */
  conversationId?: string | null;
  /** "Làm tiếp" sau khi kết nối: gửi câu nhờ agent của lượt làm tiếp; không có thì thẻ chỉ báo đã kết nối. */
  onContinue?: (prompt: string) => void;
  navigateExternal?: (url: string) => void;
}

export function ConnectCards({ items, devUser, requester, conversationId, onContinue, navigateExternal }: CardsProps) {
  const needs = connectionNeeds(items).filter((need) => need.account === 'org' || requester === devUser);
  const consent = <ConsentCards items={items} devUser={devUser} requester={requester} conversationId={conversationId}
    onContinue={onContinue} navigateExternal={navigateExternal} />;
  if (needs.length === 0) return consent;
  return (
    <>
      <div className="mt-2 space-y-2" data-testid="connect-cards">
        {needs.map((need) => (
          <ConnectCard key={`${need.account}:${need.connector_id}`} need={need} devUser={devUser} onContinue={onContinue}
            navigateExternal={navigateExternal} />
        ))}
      </div>
      {consent}
    </>
  );
}

type Phase = 'idle' | 'waiting';

function ConnectCard({ need, devUser, onContinue, navigateExternal = (url) => window.location.assign(url) }: {
  need: ConnectionNeeded;
  devUser: string;
  onContinue?: (prompt: string) => void;
  navigateExternal?: (url: string) => void;
}) {
  const { t } = useTranslation();
  const scope = need.account === 'user' ? 'my' : 'org';
  const name = need.connector_name || need.connector_id;
  const status = useApiResource((signal) => listConnectorAccounts(scope, need.connector_id, { devUser, signal }),
    [scope, need.connector_id, devUser]);
  const [phase, setPhase] = useState<Phase>('idle');
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [continued, setContinued] = useState(false);
  const [touched, setTouched] = useState(false);
  const popup = useRef<Window | null>(null);
  const reload = useRef(status.reload);
  reload.current = status.reload;

  const accounts = status.data?.accounts ?? [];
  const target = targetAccount(accounts);
  const ready = usable(target);

  // Đăng nhập xong ở cửa sổ con: trang Kết nối trong cửa sổ đó gửi kết quả về đây; người dùng đóng cửa sổ: đọc lại.
  useEffect(() => {
    if (phase !== 'waiting') return undefined;
    const onMessage = (event: MessageEvent) => {
      if (!isOAuthReturnMessage(event) || event.data.connector !== need.connector_id) return;
      if (event.data.result === 'picked') return; // trang chọn file của trang Kết nối, không phải đăng nhập của thẻ
      if (event.data.result === 'denied') setNotice(t('connections.account.returnDenied'));
      else if (event.data.result !== 'connected') {
        setNotice(event.data.reason === 'account_mismatch' ? t('connections.account.returnWrongAccount')
          : t('connections.account.returnError', { reason: event.data.reason ?? 'error' }));
      }
      setPhase('idle');
      reload.current();
    };
    const timer = window.setInterval(() => {
      if (popup.current && popup.current.closed) {
        popup.current = null;
        setPhase('idle');
        reload.current();
      }
    }, 600);
    window.addEventListener('message', onMessage);
    return () => { window.removeEventListener('message', onMessage); window.clearInterval(timer); };
  }, [phase, need.connector_id, t]);

  if (status.loading && !status.data) return null;
  const forbidden = status.error?.status === 403;
  // Đã dùng được từ trước (lượt cũ, người khác đã kết nối) → không có thẻ. Dùng được sau khi người dùng bấm Kết nối ở
  // chính thẻ này → "Đã kết nối" (thẻ không biến mất ngay dưới tay họ).
  if (!touched && ready && !forbidden) return null;
  const connected = touched && ready && phase === 'idle';

  const connect = async () => {
    setTouched(true);
    setError(null);
    setNotice(null);
    const accountId = need.reason !== 'not_connected' && target && !target.legacy ? target.account_id ?? undefined : undefined;
    try {
      const view = scope === 'my' ? await startMyAccountLink(need.connector_id, { devUser }, accountId)
        : await startConnectorAccountLink(need.connector_id, { devUser }, accountId);
      const opened = openConnectWindow(view.authorization_url);
      if (!opened) {
        navigateExternal(view.authorization_url);
        return;
      }
      popup.current = opened;
      setPhase('waiting');
    } catch (cause) {
      setError(asApiError(cause));
    }
  };

  const title = connected ? t('connections.card.connectedTitle', { name })
    : t(`connections.card.title.${need.reason}`, { name });
  const action = need.reason === 'not_connected' ? t('connections.card.connect')
    : need.reason === 'missing_scopes' ? t('connections.card.grant') : t('connections.card.reconnect');
  return (
    <section aria-label={title} data-testid="connect-card" data-connector={need.connector_id} data-phase={connected ? 'connected' : phase}
      className="flex max-w-xl items-start gap-3 rounded-xl border border-[var(--border)] bg-[var(--card)] p-3">
      <ConnectorTile id={need.connector_id} name={name} />
      <div className="min-w-0 flex-1 space-y-2">
        <p className="text-sm font-medium">{title}</p>
        {connected ? (
          <p className="text-xs text-[var(--muted-foreground)]">
            {t('connections.card.connectedBody', { label: target?.label || name })}
          </p>
        ) : forbidden ? (
          <p className="text-xs text-[var(--muted-foreground)]">{t('connections.card.askAdmin', { name })}</p>
        ) : (
          <>
            <p className="text-xs text-[var(--muted-foreground)]">
              {t(need.account === 'user' ? 'connections.card.bodyUser' : 'connections.card.bodyOrg', { name })}
            </p>
            {need.account === 'org' && need.reason === 'not_connected' && (
              <p className="text-xs text-[var(--muted-foreground)]">{t('connections.account.warning')}</p>
            )}
          </>
        )}
        {phase === 'waiting' && (
          <p role="status" className="text-xs text-[var(--muted-foreground)]">{t('connections.card.waiting')}</p>
        )}
        {notice && <p role="status" className="text-xs text-[var(--amber)]">{notice}</p>}
        {error && <ApiErrorBanner error={error} />}
        {status.error && !forbidden && <ApiErrorBanner error={status.error} onRetry={status.reload} />}
        {!forbidden && (
          <div className="flex flex-wrap gap-2">
            {connected ? (
              onContinue && (
                <button type="button" className="btn small primary" disabled={continued}
                  onClick={() => { setContinued(true); onContinue(t('connections.card.continuePrompt', { name })); }}>
                  {t('connections.card.continue')}
                </button>
              )
            ) : (
              <button type="button" className="btn small primary" disabled={phase === 'waiting'} onClick={() => void connect()}>
                {action}
              </button>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
