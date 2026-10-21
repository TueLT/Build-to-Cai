import React, { useSyncExternalStore } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { AlertTriangle, Compass, Lock, WifiOff, type IconNode } from 'lucide';
import { MorphIcon } from './MorphIcon';

/**
 * Trạng thái cả trang (Spec 140 §2, D11): không tìm thấy, không có quyền, lỗi hiển thị, mất mạng. Câu nói chuyện gì xảy ra
 * và làm gì tiếp, không đổ lỗi, không dùng từ hệ thống (NN/g "Error message guidelines").
 */
const HOME_PATH = '/workspace';

function StatePage({ icon, title, body, children }: {
  icon: IconNode; title: string; body: string; children?: React.ReactNode;
}) {
  return (
    <section className="mx-auto flex max-w-md flex-col items-center gap-3 py-16 text-center" aria-labelledby="page-state-title">
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-[var(--secondary)] text-[var(--muted-foreground)]">
        <MorphIcon icon={icon} size={22} />
      </span>
      <h1 id="page-state-title" className="text-lg font-semibold">{title}</h1>
      <p className="text-sm text-[var(--muted-foreground)]">{body}</p>
      <div className="mt-2 flex flex-wrap justify-center gap-2">{children}</div>
    </section>
  );
}

function HomeLink() {
  const { t } = useTranslation();
  return <Link to={HOME_PATH} className="btn primary">{t('pageState.home')}</Link>;
}

/** URL không có trong app (thay cho chuyển thầm về Trang chính). */
export function NotFoundPage() {
  const { t } = useTranslation();
  return (
    <StatePage icon={Compass} title={t('pageState.notFound.title')} body={t('pageState.notFound.body')}>
      <HomeLink />
    </StatePage>
  );
}

/** Trang của quản trị viên (Quản trị, Tổng quan, Template) hoặc Tickets khi người dùng không có quyền. */
export function NoAccessPage() {
  const { t } = useTranslation();
  return (
    <StatePage icon={Lock} title={t('pageState.noAccess.title')} body={t('pageState.noAccess.body')}>
      <HomeLink />
    </StatePage>
  );
}

/** Thông tin lỗi để người dùng dán vào góp ý hoặc gửi quản trị viên: không có dữ liệu của người dùng, chỉ lỗi và trang. */
export function errorReport(error: unknown): string {
  const message = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
  return [message, `URL: ${window.location.pathname}`, `Time: ${new Date().toISOString()}`].join('\n');
}

function ErrorFallback({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { t } = useTranslation();
  const [copied, setCopied] = React.useState(false);
  const copy = () => {
    void navigator.clipboard?.writeText(errorReport(error)).then(() => setCopied(true)).catch(() => undefined);
  };
  return (
    <div role="alert">
      <StatePage icon={AlertTriangle} title={t('pageState.crash.title')} body={t('pageState.crash.body')}>
        <button type="button" className="btn primary" onClick={onRetry}>{t('pageState.crash.retry')}</button>
        <a href={HOME_PATH} className="btn">{t('pageState.home')}</a>
        <button type="button" className="btn ghost" onClick={copy}>
          <span aria-live="polite">{copied ? t('apiError.copied') : t('pageState.crash.copy')}</span>
        </button>
      </StatePage>
    </div>
  );
}

/**
 * Lỗi khi vẽ một vùng (trang hoặc cả app) không làm trắng màn hình: hiện trang lỗi có "Thử lại". `resetKey` đổi (vd đổi
 * URL) thì tự thử lại.
 */
export class ErrorBoundary extends React.Component<
  { children: React.ReactNode; resetKey?: string },
  { error: unknown; key: string | undefined }
> {
  state = { error: null as unknown, key: this.props.resetKey };

  static getDerivedStateFromError(error: unknown) {
    return { error };
  }

  static getDerivedStateFromProps(props: { resetKey?: string }, state: { error: unknown; key: string | undefined }) {
    return props.resetKey !== state.key ? { error: null, key: props.resetKey } : null;
  }

  componentDidCatch(error: unknown, info: React.ErrorInfo) {
    console.error('Lỗi hiển thị', error, info.componentStack);
  }

  render() {
    if (this.state.error) return <ErrorFallback error={this.state.error} onRetry={() => this.setState({ error: null })} />;
    return this.props.children;
  }
}

function subscribeOnline(listener: () => void) {
  window.addEventListener('online', listener);
  window.addEventListener('offline', listener);
  return () => {
    window.removeEventListener('online', listener);
    window.removeEventListener('offline', listener);
  };
}

export function useOnline(): boolean {
  return useSyncExternalStore(subscribeOnline, () => navigator.onLine, () => true);
}

/** Dải báo mất mạng ở cạnh trên; có mạng lại thì tự ẩn (stream và dữ liệu tự đọc lại). */
export function OfflineBanner() {
  const { t } = useTranslation();
  const online = useOnline();
  if (online) return null;
  return (
    <div role="status" className="fixed inset-x-0 top-0 z-[90] flex items-center justify-center gap-2 bg-[var(--foreground)] px-4 py-1.5 text-xs text-[var(--background)]">
      <MorphIcon icon={WifiOff} size={14} />
      {t('pageState.offline')}
    </div>
  );
}
