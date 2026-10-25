import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, asApiError, listMyConsents, revokeMyConsent, type ConnectorConsentView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { toast } from '../common/Toaster';

/**
 * Cài đặt › Kết nối › "Agent được dùng tài khoản của bạn" (Spec 164 §4): đồng ý `always` của chính người dùng, mỗi
 * connector một nhóm, mỗi dòng một agent (hoặc "Mọi agent") kèm ngày cho phép và **Thu hồi**; **Thu hồi tất cả** để mọi
 * agent hỏi lại. Đồng ý "một lần" ngắn hạn nên không hiện. Thu hồi không cần xác nhận: agent chỉ hỏi lại lần sau.
 */
export function MyConsentsSection({ devUser }: { devUser: string }) {
  const { t, i18n } = useTranslation();
  const consents = useApiResource((signal) => listMyConsents({ devUser, signal }), [devUser]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const items = consents.data?.items ?? [];

  const revoke = async (consentId: string | null) => {
    setBusy(consentId ?? 'all');
    setError(null);
    try {
      await revokeMyConsent(consentId, { devUser });
      toast(t(consentId ? 'connections.consent.revoked' : 'connections.consent.revokedAll'), { severity: 'success' });
      consents.reload();
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setBusy(null);
    }
  };

  const groups = new Map<string, ConnectorConsentView[]>();
  for (const item of items) groups.set(item.connector_id, [...(groups.get(item.connector_id) ?? []), item]);
  const date = (value: string) => new Date(value).toLocaleDateString(i18n.language === 'en' ? 'en-GB' : 'vi-VN');

  return (
    <section className="space-y-2" aria-label={t('connections.consent.settingsTitle')} data-testid="my-consents">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold">{t('connections.consent.settingsTitle')}</h3>
        {items.length > 0 && (
          <button type="button" className="btn small ghost" disabled={busy !== null} onClick={() => void revoke(null)}>
            {t('connections.consent.revokeAll')}
          </button>
        )}
      </div>
      <p className="text-xs text-[var(--muted-foreground)]">{t('connections.consent.settingsHelp')}</p>
      {consents.error && <ApiErrorBanner error={consents.error} onRetry={consents.reload} />}
      {error && <ApiErrorBanner error={error} />}
      {consents.loading && !consents.data ? (
        <LoadingRegion loading label={t('connections.loading')} />
      ) : items.length === 0 ? (
        <p className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-4 text-sm text-[var(--muted-foreground)]">
          {t('connections.consent.settingsEmpty')}
        </p>
      ) : (
        <div className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)] bg-[var(--card)]">
          {[...groups.entries()].map(([connectorId, rows]) => (
            <ul key={connectorId} className="space-y-1.5 p-4" aria-label={rows[0].connector_name}>
              <li className="text-xs font-medium text-[var(--muted-foreground)]" aria-hidden>{rows[0].connector_name}</li>
              {rows.map((row) => {
                const agent = row.agent_id ? row.agent_name || row.agent_id : t('connections.consent.allAgents');
                return (
                  <li key={row.consent_id} className="flex items-center justify-between gap-3 text-sm">
                    <span className="min-w-0">
                      <span className="font-medium">{agent}</span>
                      <span className="text-xs text-[var(--muted-foreground)]">
                        {' · '}{t('connections.consent.since', { date: date(row.created_at) })}
                      </span>
                    </span>
                    <button type="button" className="btn small ghost" disabled={busy !== null}
                      aria-label={t('connections.consent.revokeLabel', { agent, name: row.connector_name })}
                      onClick={() => void revoke(row.consent_id)}>
                      {t('connections.consent.revoke')}
                    </button>
                  </li>
                );
              })}
            </ul>
          ))}
        </div>
      )}
    </section>
  );
}
