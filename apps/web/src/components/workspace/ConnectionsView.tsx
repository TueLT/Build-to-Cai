import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError,
  disableConnector,
  enableConnector,
  listConnectors,
  previewConnectorTools,
  type ConnectorPreviewView,
  type ConnectorView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';
import { Modal } from '../common/Modal';

/**
 * Trang "Kết nối" (Spec 016 §5): danh mục connector MCP do deployment cấu hình, trạng thái cho org, nút
 * Kết nối (xem trước tool rồi xác nhận) / Ngắt kết nối. Chỉ hiện khi `GET /connectors` trả 200
 * (`connector.manage`); mọi quyền vẫn kiểm ở server.
 */

interface ConnectionsViewProps {
  devUser: string;
}

const REACHABILITY_TONE: Record<string, string> = { reachable: 'green', unreachable: 'red', blocked: 'red', misconfigured: 'amber' };

function toApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

/** Mục "Kết nối" chỉ hiện khi API cho phép: thử GET /connectors, 403 thì ẩn. */
export function useConnectionsAccess(devUser: string): boolean {
  const probe = useApiResource((signal) => listConnectors({ devUser, signal }).then(() => true), [devUser]);
  return probe.data === true;
}

export function ConnectionsView({ devUser }: ConnectionsViewProps) {
  const { t } = useTranslation();
  const listing = useApiResource((signal) => listConnectors({ devUser, signal }), [devUser]);
  const [connecting, setConnecting] = useState<ConnectorView | null>(null);
  const [disconnecting, setDisconnecting] = useState<ConnectorView | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  if (listing.error) return <ApiErrorBanner error={listing.error} onRetry={listing.reload} />;
  if (listing.loading || !listing.data) return <ApiLoading label={t('connections.loading')} />;
  const { items, template_version: version } = listing.data;

  const finished = (templateVersion: number) => {
    setConnecting(null);
    setDisconnecting(null);
    setNotice(t('connections.done', { version: templateVersion }));
    listing.reload();
  };

  return (
    <div className="max-w-4xl space-y-4">
      <header className="space-y-1">
        <h2 className="text-lg font-semibold">{t('connections.title')}</h2>
        <p className="text-sm text-[var(--muted-foreground)]">{t('connections.intro')}</p>
        <p role="note" className="text-xs text-[var(--amber,inherit)]">{t('connections.warning')}</p>
        <p className="text-xs text-[var(--muted-foreground)]">{t('connections.templateVersion', { version })}</p>
      </header>
      {notice && <div role="status" className="text-xs text-[var(--green,inherit)]">{notice}</div>}
      {items.length === 0 ? (
        <p className="text-sm text-[var(--muted-foreground)]">{t('connections.empty')}</p>
      ) : (
        <ul className="space-y-3" aria-label={t('connections.listLabel')}>
          {items.map((item) => (
            <li key={item.connector_id}>
              <ConnectorCard
                item={item}
                onConnect={() => { setNotice(null); setConnecting(item); }}
                onDisconnect={() => { setNotice(null); setDisconnecting(item); }}
              />
            </li>
          ))}
        </ul>
      )}
      {connecting && (
        <ConnectDialog devUser={devUser} connector={connecting} onClose={() => setConnecting(null)} onDone={finished} />
      )}
      {disconnecting && (
        <DisconnectDialog devUser={devUser} connector={disconnecting} templateVersion={version}
          onClose={() => setDisconnecting(null)} onDone={finished} />
      )}
    </div>
  );
}

function ConnectorCard({ item, onConnect, onDisconnect }: {
  item: ConnectorView; onConnect: () => void; onDisconnect: () => void;
}) {
  const { t } = useTranslation();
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
        </div>
      </div>
      <p className="text-xs"><span className="text-[var(--muted-foreground)]">{t('connections.origin')}: </span><span className="mono">{item.origin}</span></p>
      {item.enabled && (
        <div className="text-xs space-y-1">
          <div className="text-[var(--muted-foreground)]">{t('connections.tools')}</div>
          {item.tools.length === 0 ? <p>{t('connections.noTools')}</p> : (
            <ul className="space-y-0.5">
              {item.tools.map((tool) => (
                <li key={tool.tool_id}>
                  <span className="mono">{tool.tool_id}</span>{' — '}
                  {tool.bound_agents.length
                    ? t('connections.boundAgents', { agents: tool.bound_agents.join(', ') })
                    : t('connections.noAgents')}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="flex justify-end">
        {item.enabled ? (
          <button type="button" className="btn" onClick={onDisconnect}>{t('connections.disconnect')}</button>
        ) : (
          <button type="button" className="btn primary" onClick={onConnect}>{t('connections.connect')}</button>
        )}
      </div>
    </section>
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
  devUser: string; connector: ConnectorView; templateVersion: number; onClose: () => void; onDone: (version: number) => void;
}) {
  const { t } = useTranslation();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const confirm = async () => {
    setSaving(true);
    setError(null);
    try {
      const receipt = await disableConnector(connector.connector_id, { expected_template_version: templateVersion }, { devUser });
      onDone(receipt.template_version);
    } catch (cause) {
      setError(toApiError(cause));
    } finally {
      setSaving(false);
    }
  };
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
      <p className="text-sm">{t('connections.disconnectBody')}</p>
      {connector.tools.length > 0 && (
        <p className="text-xs mono mt-2">{connector.tools.map((tool) => tool.tool_id).join(', ')}</p>
      )}
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}
