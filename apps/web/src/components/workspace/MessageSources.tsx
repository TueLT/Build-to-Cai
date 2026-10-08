import { useEffect, useRef, useState } from 'react';
import { ApiError, getSourceContent, type SourceContentView, type Message } from '../../api/client';
import { useTranslation } from 'react-i18next';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { CodeOutput, CodeView } from '../common/CodeView';
import { MorphIcon } from '../common/MorphIcon';
import { ChevronDown, Link } from 'lucide';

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

/** Nguồn khác nhau theo `source_id` (lineage có thể lặp), giữ thứ tự gặp đầu tiên. */
export function distinctSources(sources: Source[], hiddenIds: readonly string[] = []): Source[] {
  const hidden = new Set(hiddenIds);
  const seen = new Map<string, Source>();
  for (const source of sources) {
    if (!hidden.has(source.source_id) && !seen.has(source.source_id)) seen.set(source.source_id, source);
  }
  return [...seen.values()];
}

/**
 * Nguồn của một tin nhắn (Spec 040): một chip "N nguồn" (đếm nguồn khác nhau), bấm mới mở danh sách; mỗi mục xem được
 * nội dung đã dẫn như trước. `hiddenIds`: nguồn không hiện ở đây (nguồn agent con thu thập — xem trong trao đổi).
 */
export function MessageSources({ sources, devUser, hiddenIds = [], collapsed = true }: {
  sources: Source[];
  devUser: string;
  hiddenIds?: readonly string[];
  /** false: hiện thẳng danh sách, không có chip (phiếu duyệt, chi tiết task — người duyệt cần thấy bằng chứng). */
  collapsed?: boolean;
}) {
  const { t } = useTranslation();
  const [expanded, setOpen] = useState(false);
  const open = expanded || !collapsed;
  const visible = distinctSources(sources, hiddenIds);
  if (!visible.length) return null;
  return <div className="space-y-2 text-xs" role="group" aria-label={t('sources.region')}>
    {collapsed && <button type="button" data-testid="sources-chip" aria-expanded={open} onClick={() => setOpen((value) => !value)}
      className="inline-flex items-center gap-1 rounded-full border border-[var(--border)] px-2 py-0.5 text-xs text-[var(--muted-foreground)] transition hover:bg-[var(--secondary)] hover:text-[var(--foreground)]">
      <MorphIcon icon={Link} size={11} />
      <span>{t('sources.count', { count: visible.length })}</span>
      <MorphIcon icon={ChevronDown} size={11} className={`transition-transform ${open ? '' : '-rotate-90'}`} />
    </button>}
    {open && <div className="space-y-2" data-testid="sources-list">
      {visible.map(source => {
        const key = `${source.source_id}:${source.content_hash}:${devUser}`;
        if (source.provider === 'fixture' && source.locator === `fixture://${source.source_id}`) return <FixtureSource key={key} source={source} devUser={devUser} />;
        const tool = mcpTool(source);
        if (tool) return <FixtureSource key={key} source={source} devUser={devUser} toolId={tool} />;
        if (isSandbox(source)) return <FixtureSource key={key} source={source} devUser={devUser} toolId="code_sandbox" sandbox />;
        return <p key={source.source_id} className="text-[var(--muted-foreground)] break-all">{t('sources.plain', { id: source.source_id })}{source.synthetic ? ` · ${t('sources.synthetic')}` : ''}</p>;
      })}
    </div>}
  </div>;
}

/**
 * Xem nội dung nguồn đã dẫn qua `GET /sources/{id}` (kiểm quyền + phiên bản ở server). `toolId`: evidence
 * của tool connector MCP (Spec 012) — đoạn kết quả đã lưu của đúng lần gọi, là dữ liệu không tin cậy.
 */
function FixtureSource({ source, devUser, toolId, sandbox = false }: { source: Source; devUser: string; toolId?: string; sandbox?: boolean }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return <div className="space-y-2">
    <button type="button" className="btn ghost text-xs max-w-full whitespace-normal break-all text-left" aria-expanded={open}
      onClick={() => setOpen(!open)}>
      {toolId ? t(open ? 'sources.closeTool' : 'sources.viewTool', { tool: toolId }) : t(open ? 'sources.closeSource' : 'sources.viewSource', { id: source.source_id })}
    </button>
    {open && <SourceContent source={source} devUser={devUser} note={sandbox ? 'sandbox' : toolId ? 'tool' : 'synthetic'} />}
  </div>;
}

/** Đoạn đã lưu của lần chạy sandbox: `Code:\n<code>` và (nếu có output) `\n\nOutput:\n<output>`
 * (`harness/runtime/sandbox/runtime.py::_excerpt`); đoạn bị cắt ở giới hạn ký tự thì có thể thiếu phần output. */
export function splitSandboxExcerpt(body: string): { code: string; output: string | null } | null {
  const match = /^Code:\n([\s\S]*?)(?:\n\nOutput:\n([\s\S]*))?$/.exec(body);
  return match ? { code: match[1], output: match[2] ?? null } : null;
}

/** JSON của kết quả tool, định dạng lại cho dễ đọc; không phải JSON (vd đoạn bị cắt) thì null. */
function prettyJson(body: string): string | null {
  try {
    const value: unknown = JSON.parse(body);
    return value !== null && typeof value === 'object' ? JSON.stringify(value, null, 2) : null;
  } catch {
    return null;
  }
}

/** Thân nguồn: sandbox → khối code Python + output; kết quả tool → khối JSON (hoặc output thô); còn lại là văn bản. */
function SourceBody({ body, note }: { body: string; note: 'sandbox' | 'tool' | 'synthetic' | null }) {
  const sandbox = note === 'sandbox' ? splitSandboxExcerpt(body) : null;
  if (sandbox) {
    return <div className="space-y-2">
      <CodeView code={sandbox.code} language="python" />
      {sandbox.output !== null && <CodeOutput text={sandbox.output} />}
    </div>;
  }
  if (note === 'tool') {
    const json = prettyJson(body);
    return json ? <CodeView code={json} language="json" /> : <CodeOutput text={body} wrap={!body.includes('\n')} />;
  }
  return <p className="whitespace-pre-wrap break-words">{body}</p>;
}

/** Nội dung đã dẫn của một nguồn (tải khi hiện): kiểm quyền + phiên bản ở server, bảng số liệu nếu có. `note`: ghi chú
 * loại dữ liệu ở đầu (sandbox, kết quả tool MCP không tin cậy, dữ liệu mô phỏng); `null` thì không ghi. Id/phiên bản
 * nguồn là chi tiết kỹ thuật ở cuối (sandbox và kết quả tool thì không hiện). */
export function SourceContent({ source, devUser, note }: {
  source: Source;
  devUser: string;
  note: 'sandbox' | 'tool' | 'synthetic' | null;
}) {
  const { t } = useTranslation();
  const [data, setData] = useState<SourceContentView | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(false);
  const controller = useRef<AbortController | null>(null);
  async function load() {
    controller.current?.abort();
    const current = new AbortController(); controller.current = current;
    setLoading(true); setData(null); setError(null);
    try {
      const result = await getSourceContent(source.source_id, source.content_hash, { devUser, signal: current.signal });
      if (current.signal.aborted) return;
      const ref = result.source_ref;
      if (ref.content_hash !== source.content_hash || ref.source_id !== source.source_id || ref.source_version !== source.source_version) throw new ApiError(409, { message: t('sources.changed') });
      setData(result);
    } catch (cause) {
      if (!current.signal.aborted) setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
    } finally { if (!current.signal.aborted) setLoading(false); }
  }
  useEffect(() => {
    void load();
    return () => controller.current?.abort();
  }, [source.source_id, source.content_hash, devUser]);
  const columns = data ? [...new Set(data.rows.flatMap(row => Object.keys(row)))] : [];
  const machineSource = note === 'sandbox' || note === 'tool';
  return <section className="p-3 rounded-lg border border-[var(--border)] space-y-2" aria-label={t('sources.contentRegion', { id: source.source_id })}>
    {loading && <LoadingRegion loading label={t('sources.checking')} />}
    {error && <ApiErrorBanner error={error} onRetry={() => void load()} />}
    {data && <>
      {note && <p className="font-medium">{t(note === 'sandbox' ? 'sources.sandboxNote' : note === 'tool' ? 'sources.toolNote' : 'sources.syntheticNote')}</p>}
      <h4 className="font-semibold break-words">{data.title}</h4>
      <SourceBody body={data.body} note={note} />
      {data.kind === 'metrics' && <div className="overflow-x-auto max-w-full" tabIndex={0} role="region" aria-label={t('sources.tableRegion')}><table className="text-xs w-full border-collapse"><caption className="text-left">{t('sources.tableCaption')}</caption><thead><tr>{columns.map(column => <th key={column} scope="col" className="text-left p-2 border-b border-[var(--border)]">{column}</th>)}</tr></thead><tbody>{data.rows.map((row, i) => <tr key={i}>{columns.map(column => <td key={column} className="p-2 border-b border-[var(--border)]">{row[column] == null ? '—' : typeof row[column] === 'object' ? JSON.stringify(row[column]) : String(row[column])}</td>)}</tr>)}</tbody></table></div>}
      {/* Sandbox/tool: vị trí (`sandbox_execution`, `tool_result`) và id/phiên bản (`sandbox:ci_…` · `container:…`) là
          chi tiết máy, không có ích cho người đọc nên không hiện; tài liệu vẫn hiện vị trí đoạn trích và phiên bản. */}
      {!machineSource && data.passage_locator && <p>{t('sources.location', { locator: data.passage_locator })}</p>}
      {!machineSource && <p className="text-[var(--muted-foreground)] break-all">{data.source_ref.source_id} · {data.source_ref.source_version}</p>}
    </>}
  </section>;
}
