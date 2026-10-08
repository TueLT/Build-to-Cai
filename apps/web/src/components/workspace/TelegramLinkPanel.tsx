import React, { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatTime } from '../../lib/locale';
import {
  ApiError,
  createTelegramLinkCode,
  describeApiError,
  getTelegramLinkStatus,
  unlinkTelegramIdentity,
  type LinkCodeView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';

/**
 * Trang "Telegram" (Spec 027): liên kết tài khoản Telegram với tài khoản platform bằng code một lần.
 *
 * Mọi route là self-service (owner rule S2): 403 (danh tính không có quyền — ví dụ tài khoản kiểm
 * thử không role) được hiện lịch sự chứ không chặn trang. Code chỉ hiện một lần trong response nên
 * panel giữ trạng thái cục bộ với đồng hồ đếm ngược.
 */

interface TelegramLinkPanelProps {
  devUser: string;
}

function toApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

export function TelegramLinkPanel({ devUser }: TelegramLinkPanelProps) {
  const { t } = useTranslation();
  const status = useApiResource((signal) => getTelegramLinkStatus({ devUser, signal }), [devUser], undefined, `telegram:${devUser}`);
  const [code, setCode] = useState<LinkCodeView | null>(null);
  const [creating, setCreating] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'ok' | 'warn'; text: string } | null>(null);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!code) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [code]);

  const secondsLeft = useMemo(() => {
    if (!code) return 0;
    return Math.max(0, Math.round((new Date(code.expires_at).getTime() - now) / 1000));
  }, [code, now]);

  const createCode = async () => {
    setCreating(true);
    setNotice(null);
    try {
      const created = await createTelegramLinkCode({ devUser });
      setCode(created);
      setNow(Date.now());
    } catch (cause) {
      setNotice({ tone: 'warn', text: describeApiError(toApiError(cause)) });
    } finally {
      setCreating(false);
    }
  };

  const unlink = async () => {
    setRemoving(true);
    setNotice(null);
    try {
      await unlinkTelegramIdentity({ devUser });
      setNotice({ tone: 'ok', text: t('telegram.linked') });
      status.reload();
    } catch (cause) {
      const error = toApiError(cause);
      setNotice({
        tone: 'warn',
        text: error.status === 404 ? t('telegram.unlinkNotFound') : describeApiError(error),
      });
    } finally {
      setRemoving(false);
    }
  };

  if (status.error) return <ApiErrorBanner error={status.error} onRetry={status.reload} />;
  if (status.loading || !status.data) return <LoadingRegion loading label={t('telegram.loading')} />;
  const items = status.data.items;

  return (
    <div className="max-w-4xl space-y-4">
      <header className="space-y-1">
        <p className="text-xs text-[var(--muted-foreground)]">{t('telegram.intro')}</p>
        <p className="text-xs text-[var(--muted-foreground)]">{t('telegram.privateNote')}</p>
      </header>
      {notice && (
        <p role="status" className={`text-xs ${notice.tone === 'ok' ? 'text-[var(--green,inherit)]' : 'text-[var(--red,inherit)]'}`}>
          {notice.text}
        </p>
      )}

      <section className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-4 space-y-2" aria-label={t('telegram.statusTitle')}>
        <h3 className="text-sm font-semibold">{t('telegram.statusTitle')}</h3>
        {items.length === 0 ? (
          <p className="text-xs text-[var(--muted-foreground)]">{t('telegram.notLinked')}</p>
        ) : (
          <ul className="space-y-1 text-xs" data-testid="telegram-links">
            {items.map((item) => (
              <li key={item.external_id}>
                {t('telegram.linkedItem', { name: item.display_name || '—', id: item.external_id, at: formatTime(item.linked_at) })}
              </li>
            ))}
          </ul>
        )}
        {items.length > 0 && (
          <button type="button" className="btn" disabled={removing} onClick={() => void unlink()}>
            {removing ? t('telegram.unlinking') : t('telegram.unlink')}
          </button>
        )}
      </section>

      <section className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-4 space-y-2" aria-label={t('telegram.codeTitle')}>
        <h3 className="text-sm font-semibold">{t('telegram.codeTitle')}</h3>
        <p className="text-xs text-[var(--muted-foreground)]">{t('telegram.codeIntro')}</p>
        {code && secondsLeft > 0 ? (
          <div className="space-y-1" data-testid="telegram-code">
            <p className="text-xs">{t('telegram.codeCreated')}</p>
            <p className="mono text-lg font-semibold tracking-widest" aria-live="polite">{code.code}</p>
            <p className="text-xs text-[var(--muted-foreground)]">
              {t('telegram.codeExpiry', { at: formatTime(code.expires_at), seconds: secondsLeft })}
            </p>
          </div>
        ) : (
          <button type="button" className="btn primary" disabled={creating} onClick={() => void createCode()}>
            {creating ? t('telegram.generating') : t('telegram.generateCode')}
          </button>
        )}
      </section>

      <section className="rounded-lg border border-[var(--border)] bg-[var(--card)] p-4 space-y-1" aria-label={t('telegram.howToTitle')}>
        <h3 className="text-sm font-semibold">{t('telegram.howToTitle')}</h3>
        <ol className="list-decimal list-inside text-xs space-y-1">
          <li>{t('telegram.step1')}</li>
          <li>{t('telegram.step2')}</li>
          <li>{t('telegram.step3')}</li>
        </ol>
      </section>
    </div>
  );
}
