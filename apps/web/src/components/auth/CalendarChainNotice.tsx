import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation, useNavigate } from 'react-router-dom';
import { asApiError, ApiError, startMyAccountLink } from '../../api/client';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { TOAST_DURATION_MS } from '../common/Toaster';

/**
 * Spec 057 (sửa 06/10/2026): kết quả bước kết nối Google Calendar nối tiếp đăng nhập Google. Backend đưa trình duyệt về
 * trang `next` kèm `?calendar=connected|skipped|error[&connector=<id>][&reason=<mã>]`; thông báo này đọc tham số một lần,
 * xóa khỏi thanh địa chỉ (tải lại không lặp) và cho đóng.
 *
 * - `skipped` (hủy/từ chối ở Google): vẫn vào cAI, nhắc chưa kết nối + nút "Kết nối" (luồng như trang Kết nối).
 * - `error` + `reason=account_mismatch`: đã chọn tài khoản Google khác tài khoản đăng nhập (`googleEmail`).
 * - `error` khác: báo mã lỗi + nút "Kết nối". `connected`: báo thành công, tự đóng như toast (`TOAST_DURATION_MS`).
 *
 * Điện thoại: hộp nằm dưới hàng nút trên cùng (mở menu, tìm, chuông) để không che chúng (check E2: hành trình J1 trên
 * điện thoại, 22/10/2026).
 */
const PARAMS = ['calendar', 'connector', 'reason'] as const;
type Outcome = { result: string; connector: string | null; reason: string | null };

function readOutcome(search: string): Outcome | null {
  const params = new URLSearchParams(search);
  const result = params.get('calendar');
  return result ? { result, connector: params.get('connector'), reason: params.get('reason') } : null;
}

function defaultNavigate(url: string) {
  window.location.assign(url);
}

export function CalendarChainNotice({ devUser, googleEmail, navigateExternal = defaultNavigate }: {
  devUser: string;
  /** Email Google của phiên đăng nhập (`/auth/me`), cho câu báo chọn sai tài khoản. */
  googleEmail: string | null;
  /** Chuyển trình duyệt sang màn đồng ý của Google (test thay bằng hàm giả). */
  navigateExternal?: (url: string) => void;
}) {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const [outcome, setOutcome] = useState<Outcome | null>(() => readOutcome(location.search));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(location.search);
    if (!params.has('calendar')) return;
    for (const key of PARAMS) params.delete(key);
    const query = params.toString();
    navigate(`${location.pathname}${query ? `?${query}` : ''}${location.hash}`, { replace: true, state: location.state });
    // Chỉ chạy lúc vào trang: tham số do backend gắn một lần sau đăng nhập.
  }, []);

  useEffect(() => {
    if (outcome?.result !== 'connected') return undefined;
    const timer = window.setTimeout(() => setOutcome(null), TOAST_DURATION_MS);
    return () => window.clearTimeout(timer);
  }, [outcome]);

  if (!outcome) return null;
  const ok = outcome.result === 'connected';
  const text = ok ? t('auth.calendar.connected')
    : outcome.result === 'skipped' ? t('auth.calendar.skipped')
      : outcome.reason === 'account_mismatch'
        ? t('connections.account.returnMismatch', { email: googleEmail ?? '—' })
        : t('auth.calendar.error', { reason: outcome.reason ?? 'error' });

  const connect = async () => {
    if (!outcome.connector) {
      navigate('/settings/connectors');
      setOutcome(null);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const link = await startMyAccountLink(outcome.connector, { devUser });
      navigateExternal(link.authorization_url);
    } catch (cause) {
      setError(asApiError(cause));
      setBusy(false);
    }
  };

  return (
    <div role={ok ? 'status' : 'alert'}
      className="fixed top-16 md:top-3 left-1/2 z-50 w-[min(36rem,calc(100vw-2rem))] -translate-x-1/2 space-y-2 rounded border bg-[var(--background)] p-3 text-sm shadow">
      <div className="flex items-start justify-between gap-3">
        <p className={ok ? 'text-[var(--green,inherit)]' : 'text-[var(--amber,inherit)]'}>{text}</p>
        <div className="flex flex-none items-center gap-2">
          {!ok && (
            <button type="button" className="btn primary" disabled={busy} onClick={() => void connect()}>
              {t('auth.calendar.connect')}
            </button>
          )}
          <button type="button" className="btn" onClick={() => setOutcome(null)}>{t('common.close')}</button>
        </div>
      </div>
      {error && <ApiErrorBanner error={error} />}
    </div>
  );
}
