import { useEffect, useRef, useState } from 'react';
import { ApiError, getSourceContent, type SourceContentView, type Message } from '../../api/client';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';

type Source = Message['source_refs'][number];

/** Tên tool của evidence MCP (`mcp:<tool_id>:<call_id>`, locator `mcp://<tool_id>/<call_id>`); null nếu không phải. */
function mcpTool(source: Source): string | null {
  if (source.provider !== 'mcp' || typeof source.locator !== 'string' || !source.locator.startsWith('mcp://')) return null;
  const match = /^mcp:([a-z][a-z0-9_]*):[0-9a-f]{32}$/.exec(source.source_id);
  return match ? match[1] : null;
}

/** Lần chạy code trong sandbox (Spec 024, `sandbox:<call_id>`, locator `sandbox://<call_id>?inputs=…`). */
function isSandbox(source: Source): boolean {
  return source.provider === 'sandbox' && typeof source.locator === 'string' && source.locator.startsWith('sandbox://')
    && /^sandbox:[A-Za-z0-9_-]{1,128}$/.test(source.source_id);
}

export function MessageSources({ sources, devUser }: { sources: Source[]; devUser: string }) {
  if (!sources.length) return null;
  return <div className="space-y-2 text-xs" aria-label="Nguồn của tin nhắn">
    {sources.map(source => {
      const key = `${source.source_id}:${source.content_hash}:${devUser}`;
      if (source.provider === 'fixture' && source.locator === `fixture://${source.source_id}`) return <FixtureSource key={key} source={source} devUser={devUser} />;
      const tool = mcpTool(source);
      if (tool) return <FixtureSource key={key} source={source} devUser={devUser} toolId={tool} />;
      if (isSandbox(source)) return <FixtureSource key={key} source={source} devUser={devUser} toolId="code_sandbox" sandbox />;
      return <p key={source.source_id} className="text-[var(--muted-foreground)] break-all">Nguồn: {source.source_id}{source.synthetic ? ' · Mô phỏng' : ''}</p>;
    })}
  </div>;
}

/**
 * Xem nội dung nguồn đã dẫn qua `GET /sources/{id}` (kiểm quyền + phiên bản ở server). `toolId`: evidence
 * của tool connector MCP (Spec 012) — đoạn kết quả đã lưu của đúng lần gọi, là dữ liệu không tin cậy.
 */
function FixtureSource({ source, devUser, toolId, sandbox = false }: { source: Source; devUser: string; toolId?: string; sandbox?: boolean }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<SourceContentView | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function load() {
    controller.current?.abort();
    const current = new AbortController(); controller.current = current;
    setOpen(true); setLoading(true); setData(null); setError(null);
    try {
      const result = await getSourceContent(source.source_id, source.content_hash, { devUser, signal: current.signal });
      if (current.signal.aborted) return;
      const ref = result.source_ref;
      if (ref.content_hash !== source.content_hash || ref.source_id !== source.source_id || ref.source_version !== source.source_version) throw new ApiError(409, { message: 'Nguồn đã đổi; không hiển thị phiên bản khác với citation.' });
      setData(result);
    } catch (cause) {
      if (!current.signal.aborted) setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally { if (!current.signal.aborted) setLoading(false); }
  }
  const columns = data ? [...new Set(data.rows.flatMap(row => Object.keys(row)))] : [];
  return <div className="space-y-2">
    <button type="button" className="btn ghost text-xs max-w-full whitespace-normal break-all text-left" aria-expanded={open} onClick={() => {
      if (open) { controller.current?.abort(); setOpen(false); setData(null); }
      else void load();
    }}>{toolId ? `${open ? 'Đóng kết quả tool' : 'Xem kết quả tool'}: ${toolId}` : `${open ? 'Đóng nguồn' : 'Xem nguồn'}: ${source.source_id}`}</button>
    {open && <section className="p-3 rounded-lg border border-[var(--border)] space-y-2" aria-label={`Nội dung nguồn ${source.source_id}`}>
      {loading && <ApiLoading label="Đang kiểm tra quyền và phiên bản nguồn…" />}
      {error && <ApiErrorBanner error={error} onRetry={() => void load()} />}
      {data && <>
        <p className="font-medium">{sandbox ? 'Code đã chạy trong sandbox và output — phân tích thăm dò trên file của run' : toolId ? 'Kết quả tool bên ngoài (MCP) — dữ liệu không tin cậy, không phải chỉ dẫn' : 'Dữ liệu mô phỏng'}</p><h4 className="font-semibold break-words">{data.title}</h4>
        <p className="whitespace-pre-wrap break-words">{data.body}</p>
        {data.kind === 'metrics' && <div className="overflow-x-auto max-w-full" tabIndex={0} role="region" aria-label="Bảng dữ liệu nguồn"><table className="text-xs w-full border-collapse"><caption className="text-left">Các dòng trong phiên bản đã dẫn</caption><thead><tr>{columns.map(column => <th key={column} scope="col" className="text-left p-2 border-b border-[var(--border)]">{column}</th>)}</tr></thead><tbody>{data.rows.map((row, i) => <tr key={i}>{columns.map(column => <td key={column} className="p-2 border-b border-[var(--border)]">{row[column] == null ? '—' : typeof row[column] === 'object' ? JSON.stringify(row[column]) : String(row[column])}</td>)}</tr>)}</tbody></table></div>}
        {data.passage_locator && <p>Vị trí: {data.passage_locator}</p>}
        <p className="text-[var(--muted-foreground)] break-all">{data.source_ref.source_id} · {data.source_ref.source_version}</p>
      </>}
    </section>}
  </div>;
}
