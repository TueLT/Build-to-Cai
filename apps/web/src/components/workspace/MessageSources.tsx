import { useEffect, useRef, useState } from 'react';
import { ApiError, getHeadlineFixture, type HeadlineView, type Message } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';

type Source = Message['source_refs'][number];
export function MessageSources({ sources, devUser }: { sources: Source[]; devUser: string }) {
  if (!sources.length) return null;
  return <div className="space-y-2 text-xs" aria-label="Nguồn của tin nhắn">
    {sources.map(source => source.provider === 'fixture' && source.locator === '/api/v1/demo/headline'
      ? <HeadlineSource key={`${source.source_id}:${source.content_hash}:${devUser}`} source={source} devUser={devUser} />
      : <p key={source.source_id} className="text-[var(--muted-foreground)] break-all">Nguồn: {source.source_id}{source.synthetic ? ' · Mô phỏng' : ''}</p>)}
  </div>;
}

function HeadlineSource({ source, devUser }: { source: Source; devUser: string }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<HeadlineView | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function load() {
    controller.current?.abort();
    const current = new AbortController(); controller.current = current;
    setOpen(true); setLoading(true); setData(null); setError(null);
    try {
      const result = await getHeadlineFixture(source.content_hash, { devUser, signal: current.signal });
      if (current.signal.aborted) return;
      if (result.content_hash !== source.content_hash || result.source_id !== source.source_id) throw new ApiError(409, { message: 'Nguồn đã đổi; không hiển thị nội dung khác với citation của tin nhắn.' });
      setData(result);
    } catch (cause) {
      if (!current.signal.aborted) setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally { if (!current.signal.aborted) setLoading(false); }
  }
  return <div className="space-y-2">
    <button type="button" className="btn ghost text-xs" aria-expanded={open} onClick={() => {
      if (open) { controller.current?.abort(); setOpen(false); setData(null); }
      else void load();
    }}>{open ? 'Đóng nguồn headline' : 'Xem nguồn headline mô phỏng'}</button>
    {open && <section className="p-3 rounded-lg border border-[var(--border)] space-y-2" aria-label="Nội dung headline mô phỏng">
      {loading && <ApiLoading label="Đang đọc đúng phiên bản nguồn…" />}
      {error && <ApiErrorBanner error={error} onRetry={() => void load()} />}
      {data && <><p className="font-medium">Dữ liệu mô phỏng — không phải tin tức thật</p><h4 className="font-semibold break-words">{data.title}</h4><p className="whitespace-pre-wrap break-words">{data.body}</p><p className="text-[var(--muted-foreground)] break-all">{data.source_id} · {data.version}</p></>}
    </section>}
  </div>;
}
