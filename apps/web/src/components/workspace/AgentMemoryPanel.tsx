import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError,
  deleteAgentMemoryContent,
  describeApiError,
  getAgentMemory,
  getAgentMemoryContent,
  saveAgentMemoryContent,
  type AgentMemoryFileView,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';

/**
 * Panel "Memory" của hồ sơ agent (Spec 054): kho ghi chú bền `/memories` mà agent tự đọc/ghi giữa các
 * phần việc (clone cơ chế auto memory của Claude). Người xem ở đây giống `/memory` của Claude Code:
 * duyệt file, sửa, xóa — ghi từ FE là ghi đè nguyên file; mọi thay đổi của agent vẫn qua tool `memory`
 * trong run và được audit.
 *
 * Không có `memory.read` (403) thì hiện thông báo lịch sự, không chặn các tab khác của hồ sơ.
 */

function formatBytes(size: number): string {
  if (size >= 1024) return `${(size / 1024).toFixed(1)}K`;
  return `${size}B`;
}

function toApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

export function AgentMemoryPanel({ agentId, devUser }: { agentId: string; devUser: string }) {
  const { t } = useTranslation();
  const list = useApiResource((signal) => getAgentMemory(agentId, { devUser, signal }), [agentId, devUser],
    undefined, `agent-memory:${devUser}:${agentId}`);
  const [selected, setSelected] = useState<AgentMemoryFileView | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [loadingContent, setLoadingContent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'ok' | 'warn'; text: string } | null>(null);

  const open = async (file: AgentMemoryFileView) => {
    setSelected(file);
    setNotice(null);
    setLoadingContent(true);
    try {
      const content = await getAgentMemoryContent(agentId, file.path, { devUser });
      setDraft(content.content);
    } catch (cause) {
      setNotice({ tone: 'warn', text: describeApiError(toApiError(cause)) });
      setSelected(null);
    } finally {
      setLoadingContent(false);
    }
  };

  const save = async () => {
    if (!selected || draft === null) return;
    setBusy(true);
    setNotice(null);
    try {
      await saveAgentMemoryContent(agentId, selected.path, draft, { devUser });
      setNotice({ tone: 'ok', text: t('agentMemory.saved') });
      list.reload();
    } catch (cause) {
      setNotice({ tone: 'warn', text: describeApiError(toApiError(cause)) });
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!selected) return;
    setBusy(true);
    setNotice(null);
    try {
      const receipt = await deleteAgentMemoryContent(agentId, selected.path, { devUser });
      setNotice({ tone: 'ok', text: t('agentMemory.deleted', { count: receipt.deleted.length }) });
      setSelected(null);
      setDraft(null);
      list.reload();
    } catch (cause) {
      setNotice({ tone: 'warn', text: describeApiError(toApiError(cause)) });
    } finally {
      setBusy(false);
    }
  };

  if (list.loading && !list.data) return <ApiLoading />;
  if (list.error) {
    return list.error.status === 403 ? (
      <p className="text-xs text-[var(--muted-foreground)]" data-testid="agent-memory-no-access">
        {t('agentMemory.noAccess')}
      </p>
    ) : (
      <ApiErrorBanner error={list.error} onRetry={list.reload} />
    );
  }

  const files = list.data?.items ?? [];
  const limits = list.data?.limits;
  return (
    <div className="space-y-3 text-xs" data-testid="agent-memory">
      <p className="text-[var(--muted-foreground)]">{t('agentMemory.explainer')}</p>
      {files.length === 0 ? (
        <p className="text-[var(--muted-foreground)]" data-testid="agent-memory-empty">{t('agentMemory.empty')}</p>
      ) : (
        <ul className="space-y-1" aria-label={t('agentMemory.listLabel')} data-testid="agent-memory-files">
          {files.map((file) => (
            <li key={file.path}>
              <button
                type="button"
                className={`w-full text-left px-2 py-1 rounded border hover:bg-[var(--muted)] ${
                  selected?.path === file.path ? 'border-[var(--primary)]' : 'border-[var(--border)]'}`}
                onClick={() => void open(file)}
                data-testid="agent-memory-file"
              >
                <span className="mono">{file.path}</span>
                <span className="float-right text-[var(--muted-foreground)]">
                  {formatBytes(file.size_bytes)} · r{file.revision}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {selected && (
        <div className="space-y-2" data-testid="agent-memory-editor">
          <div className="flex items-center gap-2">
            <span className="mono font-semibold">{selected.path}</span>
            <button type="button" className="px-2 py-1 rounded border border-[var(--border)]"
                    onClick={() => void save()} disabled={busy || draft === null}>
              {t('agentMemory.save')}
            </button>
            <button type="button"
                    className="px-2 py-1 rounded border border-[var(--border)] text-[var(--red)]"
                    onClick={() => void remove()} disabled={busy}>
              {t('agentMemory.delete')}
            </button>
          </div>
          {loadingContent ? <ApiLoading /> : (
            <textarea
              className="w-full h-48 p-2 rounded border border-[var(--border)] bg-transparent mono"
              value={draft ?? ''}
              onChange={(event) => setDraft(event.target.value)}
              aria-label={t('agentMemory.editorLabel')}
            />
          )}
          {limits && (
            <p className="text-[11px] text-[var(--muted-foreground)]">
              {t('agentMemory.indexLimits', { path: limits.index_path, lines: limits.max_lines,
                chars: limits.max_chars })}
            </p>
          )}
        </div>
      )}
      {notice && (
        <p role="status" className={notice.tone === 'ok' ? 'text-emerald-600' : 'text-[var(--red)]'}>
          {notice.text}
        </p>
      )}
    </div>
  );
}
