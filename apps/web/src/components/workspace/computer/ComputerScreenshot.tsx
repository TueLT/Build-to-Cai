import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { asApiError, fetchComputerScreenshot, type ApiError } from '../../../api/client';
import { Skeleton } from '../../common/Loading';

export interface Highlight {
  x: number;
  y: number;
  width: number;
  height: number;
}

/**
 * Ảnh chụp của một bước trong trace (`GET /computer/actions/{id}/screenshot`, ô mật khẩu đã che), tuỳ chọn khung phần tử
 * sắp bị tác động (toạ độ theo viewport của phiên). Ảnh đọc bằng quyền của người xem; lỗi thì nói rõ, không để khung trống.
 */
export function ComputerScreenshot({ actionId, devUser, alt, highlight, viewport, className = '' }: {
  actionId: string;
  devUser: string;
  alt: string;
  highlight?: Highlight | null;
  viewport?: readonly number[];
  className?: string;
}) {
  const { t } = useTranslation();
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let objectUrl: string | null = null;
    setUrl(null);
    setError(null);
    fetchComputerScreenshot(actionId, { devUser, signal: controller.signal })
      .then((blob) => {
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(asApiError(cause));
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [actionId, devUser]);

  const [width, height] = viewport && viewport.length === 2 ? viewport : [0, 0];
  const box = highlight && width && height ? {
    left: `${(highlight.x / width) * 100}%`,
    top: `${(highlight.y / height) * 100}%`,
    width: `${(highlight.width / width) * 100}%`,
    height: `${(highlight.height / height) * 100}%`,
  } : null;

  return (
    <figure className={`relative overflow-hidden rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--secondary)] ${className}`}
      style={width && height ? { aspectRatio: `${width} / ${height}` } : undefined}>
      {url ? (
        <img src={url} alt={alt} className="block h-full w-full object-contain" data-testid="computer-screenshot" />
      ) : error ? (
        <p role="status" className="flex h-full min-h-24 items-center justify-center p-3 text-center text-xs text-[var(--muted-foreground)]">
          {error.kind === 'not_found' ? t('computer.screenshot.missing') : t('computer.screenshot.error')}
        </p>
      ) : (
        <Skeleton className="h-full min-h-24 w-full" />
      )}
      {url && box && (
        <span aria-hidden="true" data-testid="computer-highlight"
          className="pointer-events-none absolute rounded-sm outline outline-2 outline-offset-1 outline-[var(--decide)]"
          style={{ ...box, boxShadow: '0 0 0 9999px color-mix(in srgb, black 25%, transparent)' }} />
      )}
    </figure>
  );
}
