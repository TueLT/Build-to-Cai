import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  asApiError,
  ApiError,
  listConnectorAssets,
  setDefaultConnectorAccount,
  unlinkConnectorAccount,
  type AccountHealth,
  type ConnectedAccountView,
  type ConnectorAssetsView,
} from '../../api/client';
import { formatDateTime } from '../../lib/locale';
import { ApiErrorBanner } from '../common/ApiStateBanner';

/**
 * Danh sách tài khoản đã kết nối của một connector (Spec 130 §9.2, north star AP-2/AP-3/AP-10): mỗi tài khoản có nhãn
 * (email, tên Page…), dấu mặc định, trạng thái sức khỏe bằng chữ và gợi ý việc cần làm; thao tác Kết nối lại đúng tài
 * khoản đó, Đặt làm mặc định, Ngắt một tài khoản (xác nhận ngay trong dòng, nói rõ cái gì được giữ lại), Thêm tài khoản.
 * Tài khoản của org có tài sản (Page, Instagram, tài khoản quảng cáo… Spec 132) thì mở được danh sách tài sản ngay dưới dòng.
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

interface Props {
  scope: 'org' | 'my';
  connectorId: string;
  connectorName: string;
  accounts: ConnectedAccountView[];
  devUser: string;
  /** Mở luồng đăng nhập: `accountId` = kết nối lại đúng tài khoản đó, không có = thêm tài khoản. */
  onLink: (accountId?: string) => void;
  /** Sau khi đổi mặc định hoặc ngắt: tải lại danh sách của trang. */
  onChanged: (message: string) => void;
}

export function ConnectedAccounts({ scope, connectorId, connectorName, accounts, devUser, onLink, onChanged }: Props) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const labelOf = (account: ConnectedAccountView) => account.label || t('connections.accounts.unnamed');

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
              {scope === 'org' && id && (account.assets_count ?? 0) > 0 && (
                <AccountAssets connectorId={connectorId} accountId={id} label={label} count={account.assets_count ?? 0}
                  devUser={devUser} />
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
      {error && <ApiErrorBanner error={error} />}
      <div className="flex justify-end">
        <button type="button" className="btn small" onClick={() => onLink()}>{t('connections.accounts.add')}</button>
      </div>
    </div>
  );
}

/** Tài sản của một tài khoản (Page, Instagram, tài khoản quảng cáo…): tải khi mở, mỗi dòng có loại và trạng thái bằng chữ. */
function AccountAssets({ connectorId, accountId, label, count, devUser }: {
  connectorId: string; accountId: string; label: string; count: number; devUser: string;
}) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<ConnectorAssetsView | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const listId = `assets-${connectorId}-${accountId}`;
  const known = (key: string) => i18n.exists(key);

  const toggle = async () => {
    const next = !open;
    setOpen(next);
    if (!next || view) return;
    setError(null);
    try {
      setView(await listConnectorAssets(connectorId, { devUser, accountId }));
    } catch (cause) {
      setError(asApiError(cause));
    }
  };

  const kindOf = (kind?: string | null) => (kind && known(`connections.accounts.assets.kind.${kind}`)
    ? t(`connections.accounts.assets.kind.${kind}`) : kind ?? '');
  const statusOf = (status?: string | null) => (status && known(`connections.accounts.assets.status.${status}`)
    ? t(`connections.accounts.assets.status.${status}`) : status ?? '');
  return (
    <div className="text-xs">
      <button type="button" className="btn small ghost" aria-expanded={open} aria-controls={listId} onClick={() => void toggle()}>
        {open ? t('connections.accounts.assets.hide') : t('connections.accounts.assets.show', { count })}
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
                    <span className="min-w-0 truncate font-medium">{asset.name || asset.id}</span>
                    {asset.kind && <span className="badge">{kindOf(asset.kind)}</span>}
                    {asset.currency && <span className="text-[var(--muted-foreground)]">{asset.currency}</span>}
                    {asset.status && (
                      <span className={`badge ${asset.status === 'active' ? 'green' : 'amber'}`}>{statusOf(asset.status)}</span>
                    )}
                  </li>
                ))}
              </ul>
              <p className="text-[var(--muted-foreground)]">{t('connections.accounts.assets.hint')}</p>
            </>
          )}
        </div>
      )}
    </div>
  );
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
