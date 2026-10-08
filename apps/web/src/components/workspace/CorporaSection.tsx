import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, listCorpora, refreshCorpus, type CorpusRefreshReceipt, type CorpusView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';

/**
 * Khối "Corpus" trên trang Kết nối (Spec 032 §1): corpus của Template hiện hành kèm trạng thái nạp. Corpus nguồn Drive
 * qua kết nối Google của org (`workspace_drive`) có `pending` / `ready`, số tài liệu, lần làm mới, lỗi gần nhất + gợi ý
 * và nút **Làm mới** (nạp lại thành snapshot mới; run đang chạy giữ bản đã ghim). Quyền kiểm ở server (connector.manage).
 */

const STATUS_TONE: Record<string, string> = { ready: 'green', pending: 'amber', static: '', legacy: '' };

function toApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

export function CorporaSection({ devUser }: { devUser: string }) {
  const { t, i18n } = useTranslation();
  const listing = useApiResource((signal) => listCorpora({ devUser, signal }), [devUser], undefined, `corpora:${devUser}`);
  const [busy, setBusy] = useState<string | null>(null);
  const [result, setResult] = useState<CorpusRefreshReceipt | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  if (listing.error) return <ApiErrorBanner error={listing.error} onRetry={listing.reload} />;
  if (listing.loading || !listing.data) return <LoadingRegion loading label={t('connections.corpora.loading')} />;
  const items = listing.data.corpora;
  if (items.length === 0) return null;

  const refresh = async (corpus: CorpusView) => {
    setBusy(corpus.corpus_id);
    setResult(null);
    setError(null);
    try {
      setResult(await refreshCorpus(corpus.corpus_id, { devUser }));
      listing.reload();
    } catch (cause) {
      setError(toApiError(cause));
    } finally {
      setBusy(null);
    }
  };
  const when = (value: string | null | undefined) =>
    value ? new Date(value).toLocaleString(i18n.language === 'en' ? 'en-GB' : 'vi-VN') : '';

  return (
    <section aria-label={t('connections.corpora.title')} className="space-y-2">
      <h2 className="text-sm font-semibold">{t('connections.corpora.title')}</h2>
      <p className="text-xs text-[var(--muted-foreground)]">{t('connections.corpora.intro')}</p>
      {result && (
        <div role="status" className={`text-xs ${result.ok ? 'text-[var(--green,inherit)]' : 'text-[var(--red,inherit)]'}`}>
          {result.ok
            ? t(result.created ? 'connections.corpora.refreshed' : 'connections.corpora.unchanged',
              { corpus: result.corpus_id, documents: result.documents ?? 0 })
            : t('connections.corpora.refreshFailed', { corpus: result.corpus_id, code: result.error_code ?? '' })}
          {!result.ok && result.hint && <span className="block">{result.hint}</span>}
        </div>
      )}
      {error && <ApiErrorBanner error={error} />}
      <ul className="space-y-2" aria-label={t('connections.corpora.listLabel')}>
        {items.map((corpus) => (
          <li key={corpus.corpus_id} className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-3 space-y-1"
            data-testid={`corpus-${corpus.corpus_id}`}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <span className="mono text-xs">{corpus.corpus_id}</span>
                <p className="text-xs text-[var(--muted-foreground)]">{corpus.description}</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span className={`badge ${STATUS_TONE[corpus.status] ?? ''}`}>{t(`connections.corpora.status.${corpus.status}`)}</span>
                <span className="badge">{corpus.strategy}</span>
                {corpus.refreshable && (
                  <button type="button" className="btn" disabled={busy !== null}
                    aria-label={t('connections.corpora.refreshLabel', { corpus: corpus.corpus_id })}
                    onClick={() => void refresh(corpus)}>
                    {busy === corpus.corpus_id ? t('connections.corpora.refreshing') : t('connections.corpora.refresh')}
                  </button>
                )}
              </div>
            </div>
            {corpus.status === 'ready' && (
              <p className="text-xs text-[var(--muted-foreground)]">
                {t('connections.corpora.loaded', { documents: corpus.documents ?? 0, at: when(corpus.refreshed_at) })}
              </p>
            )}
            {corpus.status === 'pending' && !corpus.last_error && (
              <p className="text-xs text-[var(--amber,inherit)]">{t('connections.corpora.pendingHint')}</p>
            )}
            {(corpus.skipped ?? []).length > 0 && (
              <p className="text-xs text-[var(--muted-foreground)]">
                {t('connections.corpora.skipped', { files: (corpus.skipped ?? []).map((item) => item.name ?? item.reason).join(', ') })}
              </p>
            )}
            {corpus.last_error && (
              <p role="note" className="text-xs text-[var(--red,inherit)]">
                {t('connections.corpora.lastError', { code: corpus.last_error.code, at: when(corpus.last_error.at) })}
                {corpus.last_error.hint && <span className="block">{corpus.last_error.hint}</span>}
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
