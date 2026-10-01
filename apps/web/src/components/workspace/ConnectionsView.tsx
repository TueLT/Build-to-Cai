import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError,
  disableConnector,
  enableConnector,
  listConnectors,
  previewConnectorTools,
  startConnectorAccountLink,
  type ConnectorPreviewView,
  type ConnectorReceipt,
  type ConnectorView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Modal } from '../common/Modal';
import { CorporaSection } from './CorporaSection';

/**
 * Trang "Kết nối" (Spec 016 §5, Spec 018 §5): danh mục connector MCP do deployment cấu hình, trạng thái cho org,
 * nút Kết nối (xem trước tool rồi xác nhận) / Ngắt kết nối. Chỉ hiện khi `GET /connectors` trả 200
 * (`connector.manage`); mọi quyền vẫn kiểm ở server.
 *
 * Connector có `account` (danh mục khai `org_oauth`, ví dụ Google): Kết nối = cảnh báo tài khoản dùng chung → trình
 * duyệt đi tới màn đăng nhập (authorization URL do server của connector tạo) → server nhận token và đưa trình duyệt
 * về trang này với `?connector=<id>&oauth=connected|denied|error` → mở hộp thoại chọn tool như Spec 016. cAI không
 * thấy token; trang chỉ hiện trạng thái và email tài khoản.
 */

interface ConnectionsViewProps {
  devUser: string;
  /** Chuyển trình duyệt sang trang đăng nhập của nhà cung cấp (test thay bằng hàm giả). */
  navigateExternal?: (url: string) => void;
}

type Notice = { tone: 'ok' | 'warn'; text: string };
interface OAuthReturn { connector: string; result: string; reason: string | null }

const REACHABILITY_TONE: Record<string, string> = { reachable: 'green', unreachable: 'red', blocked: 'red', misconfigured: 'amber' };
const ACCOUNT_TONE: Record<string, string> = { connected: 'green', reauth_required: 'red', not_connected: '', unavailable: 'amber' };

function toApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

function defaultNavigate(url: string) {
  window.location.assign(url);
}

/** Kết quả luồng đăng nhập mà server của connector gắn trên URL khi đưa trình duyệt về trang này. */
function readOAuthReturn(): OAuthReturn | null {
  const params = new URLSearchParams(window.location.search);
  const result = params.get('oauth');
  const connector = params.get('connector');
  return result && connector ? { connector, result, reason: params.get('reason') } : null;
}

/** Xóa tham số kết quả khỏi thanh địa chỉ để tải lại trang không lặp thông báo. */
function clearOAuthReturn() {
  const params = new URLSearchParams(window.location.search);
  for (const key of ['oauth', 'connector', 'reason']) params.delete(key);
  const query = params.toString();
  window.history.replaceState(window.history.state, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`);
}

/** Mục "Kết nối" chỉ hiện khi API cho phép: thử GET /connectors, 403 thì ẩn. */
export function useConnectionsAccess(devUser: string): boolean {
  const probe = useApiResource((signal) => listConnectors({ devUser, signal }).then(() => true), [devUser]);
  return probe.data === true;
}

export function ConnectionsView({ devUser, navigateExternal = defaultNavigate }: ConnectionsViewProps) {
  const { t } = useTranslation();
  const listing = useApiResource((signal) => listConnectors({ devUser, signal }), [devUser]);
  const [connecting, setConnecting] = useState<ConnectorView | null>(null);
  const [linking, setLinking] = useState<ConnectorView | null>(null);
  const [disconnecting, setDisconnecting] = useState<ConnectorView | null>(null);
  const [returned, setReturned] = useState<OAuthReturn | null>(readOAuthReturn);
  const [notice, setNotice] = useState<Notice | null>(() => (returned ? returnNotice(returned, t) : null));

  useEffect(() => {
    if (readOAuthReturn()) clearOAuthReturn();
  }, []);

  // Quay về từ màn đăng nhập: tài khoản đã kết nối mà connector chưa bật tool → mở ngay hộp thoại chọn tool.
  useEffect(() => {
    if (!returned || !listing.data) return;
    const item = listing.data.items.find((entry) => entry.connector_id === returned.connector);
    if (returned.result === 'connected' && item && !item.enabled && item.account?.status === 'connected') setConnecting(item);
    setReturned(null);
  }, [returned, listing.data]);

  if (listing.error) return <ApiErrorBanner error={listing.error} onRetry={listing.reload} />;
  if (listing.loading || !listing.data) return <ApiLoading label={t('connections.loading')} />;
  const { items, template_version: version } = listing.data;

  const finished = (receipt: Pick<ConnectorReceipt, 'template_version'> & { account_unlinked?: boolean | null }, changed = true) => {
    setConnecting(null);
    setDisconnecting(null);
    if (receipt.account_unlinked === false) setNotice({ tone: 'warn', text: t('connections.account.unlinkFailed') });
    else setNotice({ tone: 'ok', text: changed ? t('connections.done', { version: receipt.template_version })
      : t('connections.account.unlinked') });
    listing.reload();
  };

  return (
    <div className="max-w-4xl space-y-4">
      <header className="space-y-1">
        <p className="text-sm text-[var(--muted-foreground)]">{t('connections.intro')}</p>
        <p role="note" className="text-xs text-[var(--amber,inherit)]">{t('connections.warning')}</p>
        <p className="text-xs text-[var(--muted-foreground)]">{t('connections.templateVersion', { version })}</p>
      </header>
      {notice && (
        <div role="status" className={`text-xs ${notice.tone === 'ok' ? 'text-[var(--green,inherit)]' : 'text-[var(--red,inherit)]'}`}>
          {notice.text}
        </div>
      )}
      {items.length === 0 ? (
        <p className="text-sm text-[var(--muted-foreground)]">{t('connections.empty')}</p>
      ) : (
        <ul className="space-y-3" aria-label={t('connections.listLabel')}>
          {items.map((item) => (
            <li key={item.connector_id}>
              <ConnectorCard
                item={item}
                onConnect={() => {
                  setNotice(null);
                  if (item.account && item.account.status !== 'connected') setLinking(item);
                  else setConnecting(item);
                }}
                onReconnect={() => { setNotice(null); setLinking(item); }}
                onDisconnect={() => { setNotice(null); setDisconnecting(item); }}
              />
            </li>
          ))}
        </ul>
      )}
      <CorporaSection devUser={devUser} />
      {linking && (
        <AccountLinkDialog devUser={devUser} connector={linking} onClose={() => setLinking(null)} navigate={navigateExternal} />
      )}
      {connecting && (
        <ConnectDialog devUser={devUser} connector={connecting} onClose={() => setConnecting(null)}
          onDone={(templateVersion) => finished({ template_version: templateVersion })} />
      )}
      {disconnecting && (
        <DisconnectDialog devUser={devUser} connector={disconnecting} templateVersion={version}
          onClose={() => setDisconnecting(null)}
          onDone={(receipt) => finished(receipt, receipt.template_version !== version)} />
      )}
    </div>
  );
}

function returnNotice(returned: OAuthReturn, t: (key: string, options?: Record<string, unknown>) => string): Notice {
  if (returned.result === 'connected') return { tone: 'ok', text: t('connections.account.returnConnected') };
  if (returned.result === 'denied') return { tone: 'warn', text: t('connections.account.returnDenied') };
  return { tone: 'warn', text: t('connections.account.returnError', { reason: returned.reason ?? 'error' }) };
}

function ConnectorCard({ item, onConnect, onReconnect, onDisconnect }: {
  item: ConnectorView; onConnect: () => void; onReconnect: () => void; onDisconnect: () => void;
}) {
  const { t } = useTranslation();
  const account = item.account ?? null;
  const accountOnly = !item.enabled && (account?.status === 'connected' || account?.status === 'reauth_required');
  // Spec 023: connector cho ghi nhưng tài khoản đã kết nối chưa cấp quyền ghi (kết nối trước đó / bỏ chọn quyền ghi).
  const writeMissing = item.allow_write && account?.status === 'connected' && account.write_access === false;
  return (
    <section className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-4 space-y-2" aria-label={item.name}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <h3 className="text-sm font-semibold">{item.name}</h3>
          <p className="text-xs text-[var(--muted-foreground)]">{item.description}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className={`badge ${item.enabled ? 'green' : ''}`}>{t(item.enabled ? 'connections.enabled' : 'connections.notEnabled')}</span>
          <span className={`badge ${REACHABILITY_TONE[item.reachability] ?? ''}`} title={item.error_code ?? undefined}>
            {t(`connections.reachability.${item.reachability}`)}
          </span>
          <span className="badge">{t('connections.riskTier', { tier: item.risk_tier })}</span>
          {item.allow_write && <span className="badge red">{t('connections.allowWrite')}</span>}
        </div>
      </div>
      <p className="text-xs"><span className="text-[var(--muted-foreground)]">{t('connections.origin')}: </span><span className="mono">{item.origin}</span></p>
      {item.limits && (
        <p className="text-xs text-[var(--muted-foreground)]" data-testid="connector-limits">
          {t('connections.limits', { chars: item.limits.max_output_chars, bytes: item.limits.max_response_bytes,
            seconds: item.limits.timeout_seconds })}
          {(item.limits.custom ?? []).length > 0 && ` ${t('connections.limitsCustom', { names: (item.limits.custom ?? []).join(', ') })}`}
        </p>
      )}
      {account && (
        <p className="text-xs flex flex-wrap items-center gap-2">
          <span className="text-[var(--muted-foreground)]">{t('connections.account.label')}:</span>
          <span className={`badge ${ACCOUNT_TONE[account.status] ?? ''}`} title={account.error_code ?? undefined}>
            {account.status === 'connected' && account.email
              ? t('connections.account.connectedAs', { email: account.email })
              : t(`connections.account.status.${account.status}`)}
          </span>
        </p>
      )}
      {writeMissing && <p role="note" className="text-xs text-[var(--amber,inherit)]">{t('connections.account.writeMissing')}</p>}
      {account && !item.enabled && <p className="text-xs text-[var(--amber,inherit)]">{t('connections.account.warning')}</p>}
      {item.enabled && (
        <div className="text-xs space-y-1">
          <div className="text-[var(--muted-foreground)]">{t('connections.tools')}</div>
          {item.tools.length === 0 ? <p>{t('connections.noTools')}</p> : (
            <ul className="space-y-0.5">
              {item.tools.map((tool) => (
                <li key={tool.tool_id}>
                  <span className="mono">{tool.tool_id}</span>
                  {tool.risk_tier && <> <span className={`badge ${tool.risk_tier === 'W' || tool.risk_tier === 'X' ? 'red' : ''}`}>
                    {t('connections.toolTier', { tier: tool.risk_tier })}</span></>}
                  {' — '}
                  {tool.bound_agents.length
                    ? t('connections.boundAgents', { agents: tool.bound_agents.join(', ') })
                    : t('connections.noAgents')}
                  {(tool.bound_effects ?? []).length > 0 && ` ${t('connections.boundEffects', { effects: (tool.bound_effects ?? []).join(', ') })}`}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="flex justify-end gap-2">
        {item.enabled && account?.status === 'reauth_required' && (
          <button type="button" className="btn primary" onClick={onReconnect}>{t('connections.account.reconnect')}</button>
        )}
        {/* Template đã bind tool của connector (đã bật) nhưng org chưa có tài khoản: chỉ liên kết tài khoản, giữ binding. */}
        {item.enabled && account?.status === 'not_connected' && (
          <button type="button" className="btn primary" onClick={onReconnect}>{t('connections.account.link')}</button>
        )}
        {writeMissing && (
          <button type="button" className="btn" onClick={onReconnect}>{t('connections.account.reconnectForWrite')}</button>
        )}
        {(item.enabled || accountOnly) && (
          <button type="button" className="btn" onClick={onDisconnect}>{t('connections.disconnect')}</button>
        )}
        {!item.enabled && (
          <button type="button" className="btn primary" onClick={onConnect}>
            {account?.status === 'reauth_required' ? t('connections.account.reconnect') : t('connections.connect')}
          </button>
        )}
      </div>
    </section>
  );
}

/** Cảnh báo tài khoản dùng chung (Spec 018 Q3) rồi chuyển trình duyệt tới màn đăng nhập của nhà cung cấp. */
function AccountLinkDialog({ devUser, connector, onClose, navigate }: {
  devUser: string; connector: ConnectorView; onClose: () => void; navigate: (url: string) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const proceed = async () => {
    setBusy(true);
    setError(null);
    try {
      const link = await startConnectorAccountLink(connector.connector_id, { devUser });
      navigate(link.authorization_url);
    } catch (cause) {
      setError(toApiError(cause));
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="md" title={t('connections.account.linkTitle', { name: connector.name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('connections.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void proceed()}>
            {t('connections.account.proceed')}
          </button>
        </>
      )}>
      <div className="space-y-2 text-sm">
        <p role="note" className="text-[var(--amber,inherit)]">{t('connections.account.warning')}</p>
        <p>{t('connections.account.linkBody')}</p>
      </div>
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}

function ConnectDialog({ devUser, connector, onClose, onDone }: {
  devUser: string; connector: ConnectorView; onClose: () => void; onDone: (version: number) => void;
}) {
  const { t } = useTranslation();
  const preview = useApiResource<ConnectorPreviewView>(
    (signal) => previewConnectorTools(connector.connector_id, { devUser, signal }), [devUser, connector.connector_id]);
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const bindable = preview.data?.tools.filter((tool) => tool.bindable).map((tool) => tool.remote_tool) ?? [];
  const chosen = selected ?? new Set(bindable);

  const toggle = (name: string) => {
    const next = new Set(chosen);
    if (next.has(name)) next.delete(name); else next.add(name);
    setSelected(next);
  };

  const confirm = async () => {
    if (!preview.data) return;
    setSaving(true);
    setError(null);
    try {
      const receipt = await enableConnector(connector.connector_id, {
        expected_template_version: preview.data.template_version,
        manifest_digest: preview.data.manifest_digest,
        tools: bindable.filter((name) => chosen.has(name)),
      }, { devUser });
      onDone(receipt.template_version);
    } catch (cause) {
      setError(toApiError(cause));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} size="md" title={t('connections.previewTitle', { name: connector.name })}
      description={t('connections.previewIntro')}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('connections.cancel')}</button>
          <button type="button" className="btn primary" disabled={!preview.data || saving || chosen.size === 0}
            onClick={() => void confirm()}>{t('connections.confirm')}</button>
        </>
      )}>
      {connector.account?.email && (
        <p className="text-xs mb-2">{t('connections.account.connectedAs', { email: connector.account.email })}</p>
      )}
      {preview.error ? <ApiErrorBanner error={preview.error} onRetry={preview.reload} /> : !preview.data ? (
        <ApiLoading label={t('connections.previewLoading')} />
      ) : (
        <fieldset className="space-y-2">
          <legend className="text-xs text-[var(--muted-foreground)]">{t('connections.toolsLabel')}</legend>
          {preview.data.tools.map((tool) => (
            <label key={tool.remote_tool} className={`flex items-start gap-2 text-sm ${tool.bindable ? '' : 'opacity-60'}`}>
              <input type="checkbox" disabled={!tool.bindable} checked={tool.bindable && chosen.has(tool.remote_tool)}
                onChange={() => toggle(tool.remote_tool)} aria-label={tool.tool_id} />
              <span>
                <span className="mono">{tool.tool_id}</span>
                {tool.read_only_hint && <span className="text-[10px] text-[var(--muted-foreground)]"> · {t('connections.readOnly')}</span>}
                <span className="block text-xs text-[var(--muted-foreground)]">{tool.description}</span>
                {tool.reason && <span className="block text-xs text-[var(--red,inherit)]">{t(`connections.reason.${tool.reason}`)}</span>}
              </span>
            </label>
          ))}
        </fieldset>
      )}
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}

function DisconnectDialog({ devUser, connector, templateVersion, onClose, onDone }: {
  devUser: string; connector: ConnectorView; templateVersion: number; onClose: () => void; onDone: (receipt: ConnectorReceipt) => void;
}) {
  const { t } = useTranslation();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const confirm = async () => {
    setSaving(true);
    setError(null);
    try {
      onDone(await disableConnector(connector.connector_id, { expected_template_version: templateVersion }, { devUser }));
    } catch (cause) {
      setError(toApiError(cause));
    } finally {
      setSaving(false);
    }
  };
  const account = connector.account;
  return (
    <Modal isOpen onClose={onClose} size="sm" title={t('connections.disconnectTitle', { name: connector.name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('connections.cancel')}</button>
          <button type="button" className="btn primary" disabled={saving} onClick={() => void confirm()}>
            {t('connections.confirmDisconnect')}
          </button>
        </>
      )}>
      {connector.enabled && <p className="text-sm">{t('connections.disconnectBody')}</p>}
      {connector.tools.length > 0 && (
        <p className="text-xs mono mt-2">{connector.tools.map((tool) => tool.tool_id).join(', ')}</p>
      )}
      {account && account.status !== 'not_connected' && (
        <p className="text-sm mt-2">{t('connections.account.disconnectBody', { email: account.email ?? '—' })}</p>
      )}
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}
