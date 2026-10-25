import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  asApiError,
  ApiError,
  listConnectorAssets,
  setDefaultConnectorAccount,
  startConnectorPicker,
  unlinkConnectorAccount,
  type AccountHealth,
  type ConnectedAccountView,
  type ConnectorAssetsView,
} from '../../api/client';
import { formatDateTime } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { toast } from '../common/Toaster';
import { isOAuthReturnMessage, openConnectWindow, type OAuthReturn } from './connectWindow';

/**
 * Danh sách tài khoản đã kết nối của một connector (Spec 130 §9.2, north star AP-2/AP-3/AP-10): mỗi tài khoản có nhãn
 * (email, tên Page…), dấu mặc định, trạng thái sức khỏe bằng chữ và gợi ý việc cần làm; thao tác Kết nối lại đúng tài
 * khoản đó, Đặt làm mặc định, Ngắt một tài khoản (xác nhận ngay trong dòng, nói rõ cái gì được giữ lại), Thêm tài khoản.
 * Tài khoản của org có tài sản (Page, Instagram, tài khoản quảng cáo… Spec 132) thì mở được danh sách tài sản ngay dưới dòng.
 * Connector có trang chọn file (`picker`, Spec 131 §5: Google Drive với `drive.file`) thêm nút "Chọn file cho cAI" trên
 * từng tài khoản: trang chọn file của server mở ở cửa sổ con, chọn xong danh sách file đã chọn mở ngay dưới dòng.
 *
 * Dùng cho tài khoản của org (`scope: org`, admin) và tài khoản cá nhân của chính người dùng (`scope: my`). Kết nối
 * lại / thêm tài khoản là luồng đăng nhập của trang cha (`onLink`) vì nó có cảnh báo và chuyển trình duyệt.
 */

export const HEALTH_TONE: Record<AccountHealth, string> = {
  ok: 'green', expiring: 'amber', rate_limited: 'amber', degraded: 'amber', missing_scopes: 'amber', reauth_required: 'red',
};

/** Server đã theo chuẩn nhiều tài khoản (Spec 130): mọi tài khoản có `account_id`. Server cũ: một tài khoản `legacy`. */
export const isMultiAccount = (accounts: ConnectedAccountView[] | undefined) =>
  (accounts ?? []).length > 0 && (accounts ?? []).every((account) => !account.legacy && account.account_id);

/** Tên của tài khoản đang dùng cho dòng "Đã kết nối với …": email (Google); không có email thì nhãn của tài khoản mặc
 * định (tên doanh nghiệp, tên người… Spec 132). */
export const accountName = (account: { email?: string | null; accounts?: ConnectedAccountView[] } | null | undefined) =>
  account?.email || account?.accounts?.find((item) => item.default)?.label || account?.accounts?.[0]?.label || null;

type Translate = (key: string, options?: Record<string, unknown>) => string;

/** Câu báo sau trang chọn file: thêm được bao nhiêu mục, bỏ qua mục tài khoản không đọc được (chọn bằng tài khoản
 * Google khác…). */
export function pickerNotice(returned: OAuthReturn, t: Translate): { tone: 'ok' | 'warn'; text: string } {
  const count = returned.count ?? 0;
  const skipped = returned.skipped ?? 0;
  if (count === 0) return { tone: 'warn', text: t('connections.accounts.picker.pickedNone') };
  if (skipped > 0) return { tone: 'warn', text: t('connections.accounts.picker.pickedSkipped', { count, skipped }) };
  return { tone: 'ok', text: t('connections.accounts.picker.picked', { count }) };
}

/** Trang Google Picker cần cửa sổ rộng (lưới file), khác màn đăng nhập. */
const PICKER_WINDOW = { width: 1080, height: 760 };

interface Props {
  scope: 'org' | 'my';
  connectorId: string;
  connectorName: string;
  accounts: ConnectedAccountView[];
  devUser: string;
  /** Mở luồng đăng nhập: `accountId` = kết nối lại đúng tài khoản đó, không có = thêm tài khoản. */
  onLink: (accountId?: string) => void;
  /** Sau khi đổi mặc định, ngắt hoặc chọn file: tải lại danh sách của trang (`message` null = không cần báo thêm). */
  onChanged: (message: string | null) => void;
  /** Spec 131 §5: server có trang chọn file (mục danh mục `picker: true`). */
  picker?: boolean;
  /** false: không mời thêm tài khoản (connector chưa được admin bật). */
  canAdd?: boolean;
}

export function ConnectedAccounts({ scope, connectorId, connectorName, accounts, devUser, onLink, onChanged, picker = false,
  canAdd = true }: Props) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  // Trang chọn file đang mở ở cửa sổ con cho tài khoản này; tài khoản vừa chọn xong (mở sẵn danh sách file) và lượt
  // chọn (để tải lại danh sách).
  const [choosing, setChoosing] = useState<string | null>(null);
  const [picked, setPicked] = useState<{ account: string; round: number } | null>(null);
  const pickerWindow = useRef<Window | null>(null);
  // Tài khoản đang chờ kết quả, đặt ngay khi mở cửa sổ con (trước lần render): kết quả về sớm vẫn không bị lỡ.
  const waitingFor = useRef<string | null>(null);
  const changed = useRef(onChanged);
  changed.current = onChanged;
  const labelOf = (account: ConnectedAccountView) => account.label || t('connections.accounts.unnamed');

  // Chọn xong ở cửa sổ con: trang Kết nối trong cửa sổ đó gửi kết quả về đây rồi tự đóng. Lắng nghe suốt đời component,
  // chỉ nhận khi đang chờ.
  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      const account = waitingFor.current;
      if (!account || !isOAuthReturnMessage(event) || event.data.connector !== connectorId
        || event.data.result !== 'picked') return;
      const notice = pickerNotice(event.data, t);
      toast(notice.text, { severity: notice.tone === 'ok' ? 'success' : 'warning' });
      setPicked((previous) => ({ account: event.data.account || account, round: (previous?.round ?? 0) + 1 }));
      waitingFor.current = null;
      pickerWindow.current = null;
      setChoosing(null);
      changed.current(null);
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [connectorId, t]);

  // Cửa sổ con đã đóng (chọn xong hoặc người dùng tự đóng): thôi hiện "đang chờ" và đọc lại danh sách. Giữ `waitingFor`:
  // cửa sổ con gửi kết quả rồi mới đóng, nhưng lần kiểm `closed` có thể chạy trước khi tin nhắn tới, tin tới sau vẫn phải
  // được nhận (lần chọn sau ghi đè nó).
  useEffect(() => {
    if (!choosing) return undefined;
    const timer = window.setInterval(() => {
      if (pickerWindow.current && pickerWindow.current.closed) {
        pickerWindow.current = null;
        setChoosing(null);
        changed.current(null);
      }
    }, 600);
    return () => window.clearInterval(timer);
  }, [choosing]);

  const choose = async (account: ConnectedAccountView) => {
    if (!account.account_id) return;
    setBusy(account.account_id);
    setError(null);
    try {
      const link = await startConnectorPicker(scope, connectorId, account.account_id, { devUser });
      const popup = openConnectWindow(link.picker_url, PICKER_WINDOW);
      if (!popup) {
        // Trình duyệt chặn cửa sổ con: chọn trong tab này, server đưa về trang Kết nối kèm kết quả.
        window.location.assign(link.picker_url);
        return;
      }
      pickerWindow.current = popup;
      waitingFor.current = account.account_id;
      setChoosing(account.account_id);
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setBusy(null);
    }
  };

  const makeDefault = async (account: ConnectedAccountView) => {
    if (!account.account_id) return;
    setBusy(account.account_id);
    setError(null);
    try {
      await setDefaultConnectorAccount(scope, connectorId, account.account_id, { devUser });
      onChanged(t('connections.accounts.defaultChanged', { label: labelOf(account) }));
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setBusy(null);
    }
  };
  const disconnect = async (account: ConnectedAccountView) => {
    if (!account.account_id) return;
    setBusy(account.account_id);
    setError(null);
    try {
      const receipt = await unlinkConnectorAccount(scope, connectorId, account.account_id, { devUser });
      setConfirming(null);
      onChanged(receipt.revoked ? t('connections.accounts.unlinked', { label: labelOf(account) })
        : t('connections.accounts.unlinkedNotRevoked', { label: labelOf(account) }));
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setBusy(null);
    }
  };

  const multiple = accounts.length > 1;
  return (
    <div className="space-y-2">
      <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]"
        aria-label={t('connections.accounts.listLabel', { name: connectorName })}>
        {accounts.map((account) => {
          const id = account.account_id ?? '';
          const label = labelOf(account);
          const nextDefault = account.default ? accounts.find((other) => other.account_id !== id) : undefined;
          return (
            <li key={id} className="space-y-2 p-3" aria-label={label}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="min-w-0 truncate text-sm font-medium">{label}</span>
                {account.default && multiple && <span className="badge">{t('connections.accounts.default')}</span>}
                <span className={`badge ${HEALTH_TONE[account.health] ?? ''}`}>{t(`connections.accounts.health.${account.health}`)}</span>
              </div>
              <HealthHint account={account} />
              {(scope === 'org' || picker) && id && (account.assets_count ?? 0) > 0 && (
                <AccountAssets key={`${id}-${picked?.account === id ? picked.round : 0}`} scope={scope}
                  connectorId={connectorId} accountId={id} label={label} count={account.assets_count ?? 0}
                  devUser={devUser} picker={picker} initiallyOpen={picked?.account === id} />
              )}
              {picker && id && (account.assets_count ?? 0) === 0 && (
                <p className="text-xs text-[var(--muted-foreground)]">{t('connections.accounts.picker.none')}</p>
              )}
              {choosing === id && (
                <p className="text-xs text-[var(--muted-foreground)]" role="status">{t('connections.accounts.picker.waiting')}</p>
              )}
              {confirming === id ? (
                <div role="group" aria-label={t('connections.accounts.disconnectTitle', { label })}
                  className="space-y-2 rounded-md bg-[var(--muted)] p-3 text-xs">
                  <p className="font-medium">{t('connections.accounts.disconnectTitle', { label })}</p>
                  <p>{t('connections.accounts.disconnectBody')}</p>
                  <p>{t('connections.accounts.disconnectKeeps')}</p>
                  {nextDefault ? <p>{t('connections.accounts.disconnectNextDefault', { label: labelOf(nextDefault) })}</p>
                    : accounts.length === 1 && <p>{t('connections.accounts.disconnectLast')}</p>}
                  <div className="flex justify-end gap-2">
                    <button type="button" className="btn small" onClick={() => setConfirming(null)}>{t('connections.cancel')}</button>
                    <button type="button" className="btn small primary" disabled={busy === id} onClick={() => void disconnect(account)}>
                      {t('connections.accounts.confirmDisconnect')}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-wrap justify-end gap-2">
                  {picker && id && account.health !== 'reauth_required' && (
                    <button type="button" className={`btn small ${(account.assets_count ?? 0) === 0 ? 'primary' : ''}`}
                      disabled={busy === id} onClick={() => void choose(account)}
                      aria-label={t('connections.accounts.picker.openLabel', { label })}>
                      {t('connections.accounts.picker.open')}
                    </button>
                  )}
                  {!account.default && (
                    <button type="button" className="btn small" disabled={busy === id} onClick={() => void makeDefault(account)}
                      aria-label={t('connections.accounts.makeDefaultLabel', { label })}>
                      {t('connections.accounts.makeDefault')}
                    </button>
                  )}
                  <button type="button" className={`btn small ${account.action ? 'primary' : ''}`} onClick={() => onLink(id)}
                    aria-label={t(account.action === 'grant_write' ? 'connections.accounts.grantWriteLabel'
                      : 'connections.accounts.reconnectLabel', { label })}>
                    {t(account.action === 'grant_write' ? 'connections.accounts.grantWrite' : 'connections.account.reconnect')}
                  </button>
                  <button type="button" className="btn small" onClick={() => { setError(null); setConfirming(id); }}
                    aria-label={t('connections.accounts.disconnectLabel', { label })}>
                    {t('connections.accounts.disconnect')}
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {multiple && <p className="text-xs text-[var(--muted-foreground)]">{t('connections.accounts.defaultHint')}</p>}
      {error && <ApiErrorBanner error={error} onDismiss={() => setError(null)} />}
      {canAdd && (
        <div className="flex justify-end">
          <button type="button" className="btn small" onClick={() => onLink()}>{t('connections.accounts.add')}</button>
        </div>
      )}
    </div>
  );
}

/** Tài sản của một tài khoản (Page, Instagram, tài khoản quảng cáo… hoặc file Drive đã chọn cho cAI): tải khi mở, mỗi
 * dòng có loại và trạng thái bằng chữ. */
function AccountAssets({ scope, connectorId, accountId, label, count, devUser, picker, initiallyOpen }: {
  scope: 'org' | 'my'; connectorId: string; accountId: string; label: string; count: number; devUser: string;
  picker: boolean; initiallyOpen: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(initiallyOpen);
  const [view, setView] = useState<ConnectorAssetsView | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const listId = `assets-${scope}-${connectorId}-${accountId}`;
  const known = (key: string) => i18n.exists(key);

  const load = async () => {
    setError(null);
    try {
      setView(await listConnectorAssets(scope, connectorId, { devUser, accountId }));
    } catch (cause) {
      setError(asApiError(cause));
    }
  };
  // Vừa chọn file xong: danh sách mở sẵn để người dùng thấy ngay mục đã thêm.
  useEffect(() => {
    if (initiallyOpen) void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- chỉ một lần khi dòng được dựng lại sau lượt chọn
  }, []);
  const toggle = async () => {
    const next = !open;
    setOpen(next);
    if (next && !view) await load();
  };

  const kindOf = (kind?: string | null) => (kind && known(`connections.accounts.assets.kind.${kind}`)
    ? t(`connections.accounts.assets.kind.${kind}`) : kind ?? '');
  const statusOf = (status?: string | null) => (status && known(`connections.accounts.assets.status.${status}`)
    ? t(`connections.accounts.assets.status.${status}`) : status ?? '');
  return (
    <div className="text-xs">
      <button type="button" className="btn small ghost" aria-expanded={open} aria-controls={listId} onClick={() => void toggle()}>
        {open ? t(picker ? 'connections.accounts.picker.hide' : 'connections.accounts.assets.hide')
          : t(picker ? 'connections.accounts.picker.show' : 'connections.accounts.assets.show', { count })}
      </button>
      {open && (
        <div id={listId} className="mt-2 space-y-2">
          {error && <ApiErrorBanner error={error} />}
          {!error && !view && <p className="text-[var(--muted-foreground)]" role="status">{t('connections.accounts.assets.loading')}</p>}
          {view && view.assets.length === 0 && <p className="text-[var(--muted-foreground)]">{t('connections.accounts.assets.empty')}</p>}
          {view && view.assets.length > 0 && (
            <>
              <ul className="space-y-1" aria-label={t('connections.accounts.assets.listLabel', { label })}>
                {view.assets.map((asset) => (
                  <li key={asset.id} className="flex flex-wrap items-center gap-2 rounded-md bg-[var(--muted)] px-2 py-1.5">
                    {safeUrl(asset.url) ? (
                      <a className="min-w-0 truncate font-medium underline-offset-2 hover:underline" href={safeUrl(asset.url)}
                        target="_blank" rel="noopener noreferrer">{asset.name || asset.id}</a>
                    ) : <span className="min-w-0 truncate font-medium">{asset.name || asset.id}</span>}
                    {asset.kind && <span className="badge">{kindOf(asset.kind)}</span>}
                    {asset.currency && <span className="text-[var(--muted-foreground)]">{asset.currency}</span>}
                    {asset.status && (
                      <span className={`badge ${GOOD_STATUS.has(asset.status) ? 'green' : 'amber'}`}>{statusOf(asset.status)}</span>
                    )}
                  </li>
                ))}
              </ul>
              <p className="text-[var(--muted-foreground)]">
                {t(picker ? 'connections.accounts.picker.hint' : 'connections.accounts.assets.hint')}
              </p>
            </>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * Trạng thái tài sản tốt (xanh): ad account đang chạy; thư mục Drive cAI đọc được cả bên trong; site Search Console
 * người dùng có quyền (chủ sở hữu, toàn quyền, hạn chế).
 */
const GOOD_STATUS = new Set(['active', 'listed', 'owner', 'full_user', 'restricted_user']);

/** Link của tài sản do server connector trả: chỉ http(s), không `javascript:`. */
function safeUrl(url?: string | null): string | undefined {
  if (!url) return undefined;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.href : undefined;
  } catch {
    return undefined;
  }
}

/** Một dòng giải thích trạng thái và việc cần làm (không chỉ màu). */
function HealthHint({ account }: { account: ConnectedAccountView }) {
  const { t, i18n } = useTranslation();
  const at = (value?: string | null) => (value ? formatDateTime(value, i18n.language) : '—');
  let text: string | null = null;
  switch (account.health) {
    case 'expiring':
      text = t('connections.accounts.hint.expiring', { at: at(account.expires_at) });
      break;
    case 'reauth_required':
      text = t('connections.accounts.hint.reauth_required');
      break;
    case 'missing_scopes':
      text = account.action === 'grant_write' && (account.missing_scopes ?? []).length === 0
        ? t('connections.account.writeMissing')
        : t('connections.accounts.hint.missing_scopes', { scopes: (account.missing_scopes ?? []).join(', ') || '—' });
      break;
    case 'rate_limited':
      text = t('connections.accounts.hint.rate_limited', { at: at(account.rate_limited_until) });
      break;
    case 'degraded':
      text = t('connections.accounts.hint.degraded', { code: account.last_error_code ?? '—', at: at(account.last_error_at) });
      break;
    default:
      text = account.connected_at ? t('connections.accounts.connectedAt', { at: at(account.connected_at) }) : null;
  }
  if (!text) return null;
  return <p className="text-xs text-[var(--muted-foreground)]">{text}</p>;
}
