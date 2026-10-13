import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { asApiError, ApiError, listCorpora, refreshCorpus, type CorpusRefreshReceipt, type CorpusView } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';

/**
 * Khối "Corpus" trên trang Kết nối (Spec 032 §1): corpus của Template hiện hành kèm trạng thái nạp. Corpus nguồn Drive
 * qua kết nối Google của org (`workspace_drive`) có `pending` / `ready`, số tài liệu, lần làm mới, lỗi gần nhất + gợi ý
 * và nút **Làm mới** (nạp lại thành snapshot mới; run đang chạy giữ bản đã ghim). Quyền kiểm ở server (connector.manage).
 */

const STATUS_TONE: Record<string, string> = { ready: 'green', pending: 'amber', static: '', legacy: '' };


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
      setError(asApiError(cause));
    } finally {
      setBusy(null);
    }
  };
  const when = (value: string | null | undefined) =>
    value ? new Date(value).toLocaleString(i18n.language === 'en' ? 'en-GB' : 'vi-VN') : '';
  // Lỗi cùng mã ở nhiều corpus (vd. org chưa kết nối Google → mọi corpus Drive cùng lỗi) gom thành một thông báo phía
  // trên; thẻ chỉ còn lỗi riêng của nó.
  const errorCounts = new Map<string, number>();
  for (const corpus of items) {
    if (corpus.last_error) errorCounts.set(corpus.last_error.code, (errorCounts.get(corpus.last_error.code) ?? 0) + 1);
  }
  const shared = [...errorCounts].filter(([, count]) => count > 1).map(([code, count]) => ({
    code, count, hint: items.find((corpus) => corpus.last_error?.code === code)?.last_error?.hint ?? null }));
  const ownError = (corpus: CorpusView) => corpus.last_error && (errorCounts.get(corpus.last_error.code) ?? 0) < 2;

  return (
    <section aria-label={t('connections.corpora.title')} className="space-y-3 border-t border-[var(--border)] pt-8">
      <h2 className="text-base font-semibold">{t('connections.corpora.title')}</h2>
      {shared.map((error) => (
        <p key={error.code} role="note" data-testid="corpora-shared-error"
          className="rounded-lg bg-[var(--red-soft)] px-3 py-2 text-xs text-[var(--red)]">
          {t('connections.corpora.sharedError', { count: error.count, code: error.code })}
          {error.hint && <span className="block">{error.hint}</span>}
        </p>
      ))}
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
            <div className="flex items-center justify-between gap-4">
              <div className="min-w-0">
                <span className="mono text-xs">{corpus.corpus_id}</span>
                <p className="text-xs text-[var(--muted-foreground)]">{corpus.description}</p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span className={`badge min-w-20 justify-center ${STATUS_TONE[corpus.status] ?? ''}`}>{t(`connections.corpora.status.${corpus.status}`)}</span>
                <span className="badge min-w-24 justify-center">{corpus.strategy}</span>
                {corpus.refreshable && (
                  <button type="button" className="btn min-w-28" disabled={busy !== null}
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
            {corpus.status === 'pending' && !corpus.last_error && shared.length === 0 && (
              <p className="text-xs text-[var(--amber,inherit)]">{t('connections.corpora.pendingHint')}</p>
            )}
            {(corpus.skipped ?? []).length > 0 && (
              <p className="text-xs text-[var(--muted-foreground)]">
                {t('connections.corpora.skipped', { files: (corpus.skipped ?? []).map((item) => item.name ?? item.reason).join(', ') })}
              </p>
            )}
            {corpus.last_error && ownError(corpus) && (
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
