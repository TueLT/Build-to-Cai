import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError, asApiError, downloadOrgExport, listOrgExports, requestOrgExport, type OrgExportStatus, type OrgExportView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { formatDateTime } from '../../lib/locale';
import { formatBytes } from '../../lib/numbers';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { InlineAlert } from '../common/InlineAlert';
import { LoadingRegion } from '../common/Loading';
import { toastSuccess } from '../common/Toaster';
import { useRefDisplay } from '../workspace/identityDisplay';
import { sectionClass, sectionHeadingClass } from '../workspace/AgentFormParts';

/** Đọc lại danh sách khi có bản đang chờ/đang tạo (worker tạo archive trong vài giây tới vài phút). */
const EXPORT_POLL_MS = 4000;
/** Mã lỗi của route bản xuất có câu riêng (i18n `settings.data.errors.*`); mã khác dùng banner chung. */
const EXPORT_ERRORS = new Set(['export_in_progress', 'export_expired', 'export_not_ready', 'export_not_found']);
const STATUS_TONE: Record<OrgExportStatus, string> = {
  queued: '', running: 'amber', ready: 'green', failed: 'red', expired: '',
};

export function useDataSettingsAccess(devUser: string): boolean | null {
  const probe = useApiResource((signal) => listOrgExports({ devUser, signal }).then(() => true), [devUser]);
  if (probe.data === true) return true;
  return probe.loading ? null : false;
}

const inProgress = (item: OrgExportView) => item.status === 'queued' || item.status === 'running';

/**
 * Mục "Dữ liệu" (Spec 113): chủ org gốc tải về toàn bộ dữ liệu của tổ chức (org gốc và mọi space) thành một file zip,
 * không có secret. Bản xuất chạy nền; xong thì người yêu cầu nhận thông báo, file tải được tới hạn rồi tự xóa.
 */
export function DataSettings({ devUser }: { devUser: string }) {
  const { t } = useTranslation();
  const [polling, setPolling] = useState(false);
  const exports = useApiResource((signal) => listOrgExports({ devUser, signal }), [devUser],
    polling ? EXPORT_POLL_MS : undefined, `settings:data:exports:${devUser}`);
  const items = exports.data?.items ?? [];
  const busy = items.some(inProgress);
  useEffect(() => setPolling(busy), [busy]);
  const [requesting, setRequesting] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  if (!exports.data) {
    return exports.error ? <ApiErrorBanner error={exports.error} onRetry={exports.reload} />
      : <LoadingRegion loading label={t('settings.loading')} />;
  }

  const request = async () => {
    setRequesting(true);
    setError(null);
    try {
      await requestOrgExport({ devUser });
      toastSuccess(t('settings.data.export.requested'));
    } catch (cause) {
      const failure = asApiError(cause);
      // Đã có bản đang làm (tab khác vừa bấm): chỉ cần đọc lại danh sách, không phải lỗi.
      if (failure.code !== 'export_in_progress') setError(failure);
    } finally {
      setRequesting(false);
      exports.reload();
    }
  };

  return (
    <div className="max-w-2xl space-y-8">
      <section className={sectionClass} aria-label={t('settings.data.export.title')}>
        <h3 className={sectionHeadingClass}>{t('settings.data.export.title')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('settings.data.export.intro')}</p>
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="btn primary" disabled={requesting || busy} onClick={() => void request()}>
            {busy ? t('settings.data.export.preparing') : t('settings.data.export.request')}
          </button>
          {busy && <span className="text-xs text-[var(--muted-foreground)]">{t('settings.data.export.notifyHint')}</span>}
        </div>
        {error && <ExportError error={error} />}
        {items.length === 0
          ? <p className="text-sm text-[var(--muted-foreground)]">{t('settings.data.export.empty')}</p>
          : (
            <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)]"
              aria-label={t('settings.data.export.listLabel')}>
              {items.map((item) => <ExportRow key={item.export_id} devUser={devUser} item={item} onGone={exports.reload} />)}
            </ul>
          )}
      </section>
    </div>
  );
}

function ExportRow({ devUser, item, onGone }: { devUser: string; item: OrgExportView; onGone: () => void }) {
  const { t, i18n } = useTranslation();
  const display = useRefDisplay();
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const when = (value: string) => formatDateTime(value, i18n.language);

  const download = async () => {
    setDownloading(true);
    setError(null);
    try {
      await downloadOrgExport(item.export_id, { devUser });
    } catch (cause) {
      const failure = asApiError(cause);
      setError(failure);
      // Hết hạn giữa chừng (job dọn vừa chạy): đọc lại để dòng chuyển sang "Đã hết hạn".
      if (failure.code === 'export_expired') onGone();
    } finally {
      setDownloading(false);
    }
  };

  const detail = (() => {
    switch (item.status) {
      case 'ready':
        return t('settings.data.export.readyDetail', {
          size: formatBytes(item.size_bytes ?? 0), until: item.expires_at ? when(item.expires_at) : '—',
        });
      case 'failed':
        return t('settings.data.export.failedDetail');
      case 'expired':
        return item.expires_at ? t('settings.data.export.expiredDetail', { when: when(item.expires_at) }) : null;
      default:
        return t('settings.data.export.pendingDetail');
    }
  })();

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 px-4 py-3" aria-label={when(item.created_at)}>
      <div className="min-w-0 space-y-0.5">
        <p className="text-sm font-medium">{when(item.created_at)}</p>
        <p className="text-xs text-[var(--muted-foreground)]">
          {t('settings.data.export.requestedBy', { name: display(item.requested_by).label })}
          {detail && <> · {detail}</>}
        </p>
        {error && <div className="pt-1"><ExportError error={error} /></div>}
      </div>
      <div className="flex items-center gap-2">
        <span className={`badge ${STATUS_TONE[item.status]}`} aria-live={inProgress(item) ? 'polite' : undefined}>
          {t(`settings.data.export.status.${item.status}`)}
        </span>
        {item.status === 'ready' && (
          <button type="button" className="btn" disabled={downloading} onClick={() => void download()}>
            {downloading ? t('settings.data.export.downloading') : t('settings.data.export.download')}
          </button>
        )}
      </div>
    </li>
  );
}

function ExportError({ error }: { error: ApiError }) {
  const { t } = useTranslation();
  return EXPORT_ERRORS.has(error.code)
    ? <InlineAlert severity="error" live="alert">{t(`settings.data.errors.${error.code}`)}</InlineAlert>
    : <ApiErrorBanner error={error} />;
}
