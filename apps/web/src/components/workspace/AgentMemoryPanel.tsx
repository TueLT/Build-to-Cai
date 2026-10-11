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
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { LoadingRegion } from '../common/Loading';
import { sectionClass, sectionHeadingClass } from './AgentFormParts';

/**
 * Panel "Memory" của hồ sơ agent (F16, persistent memory): kho ghi chú bền `/memories` mà agent tự
 * đọc/ghi giữa các phần việc (clone cơ chế auto memory của Claude). Người xem ở đây giống `/memory`
 * của Claude Code: tạo file (đầu tiên thường là chỉ mục `MEMORY.md`), duyệt, sửa, xóa — ghi từ FE là
 * ghi đè nguyên file; mọi thay đổi của agent vẫn qua tool `memory` trong run và được audit.
 *
 * Quyền do Template role khai: `memory.read` để xem, `memory.write` để tạo/sửa/xóa — thiếu (403) thì
 * hiện thông báo lịch sự, không chặn các tab khác của hồ sơ.
 *
 * Spec 063 §3 (C6): hai kho — `/memories/shared/…` (chung, theo quyền trên) và `/memories/user/…` (của riêng người đang
 * xem với agent này, chỉ cần dùng được agent; không ai xem được kho riêng của người khác). Danh sách chia hai nhóm.
 */

function formatBytes(size: number): string {
  if (size >= 1024) return `${(size / 1024).toFixed(1)}K`;
  return `${size}B`;
}

function toApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

const USER_ROOT = '/memories/user';

/** Chuẩn hóa path người nhập: thiếu tiền tố thì tự thêm `/memories/shared/` (`user/…` → kho riêng); rỗng trả null. */
export function toMemoryPath(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (trimmed.startsWith('/')) return trimmed;
  if (trimmed.startsWith('user/') || trimmed.startsWith('shared/')) return `/memories/${trimmed}`;
  return `/memories/shared/${trimmed}`;
}

const isUserFile = (path?: string | null) => typeof path === 'string' && (path === USER_ROOT || path.startsWith(`${USER_ROOT}/`));

/**
 * Kho memory của agent. Có `heading` thì panel tự dựng mục có tiêu đề và **ẩn cả mục** khi người xem không có `memory.read`
 * (màn sửa agent); không có thì hiện thông báo thiếu quyền tại chỗ (hồ sơ agent ở Inspector).
 */
export function AgentMemoryPanel({ agentId, devUser, heading }: { agentId: string; devUser: string; heading?: string }) {
  const { t } = useTranslation();
  const list = useApiResource((signal) => getAgentMemory(agentId, { devUser, signal }), [agentId, devUser],
    undefined, `agent-memory:${devUser}:${agentId}`);
  const [selected, setSelected] = useState<AgentMemoryFileView | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [loadingContent, setLoadingContent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [newPath, setNewPath] = useState('');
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

  /** Tạo file mới (PUT nội dung rỗng) rồi mở luôn để sửa; path đã có thì mở file đó, không ghi đè. */
  const createOrOpen = async () => {
    const path = toMemoryPath(newPath);
    if (!path || busy) return;
    const existing = (list.data?.items ?? []).find((file) => file.path === path);
    if (existing) {
      setNewPath('');
      await open(existing);
      setNotice({ tone: 'warn', text: t('agentMemory.exists') });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const created = await saveAgentMemoryContent(agentId, path, '', { devUser });
      setNewPath('');
      setSelected({ path: created.path, revision: created.revision, size_bytes: created.size_bytes,
                    updated_at: created.updated_at });
      setDraft(created.content);
      setNotice({ tone: 'ok', text: t('agentMemory.created') });
      list.reload();
    } catch (cause) {
      setNotice({ tone: 'warn', text: describeApiError(toApiError(cause)) });
    } finally {
      setBusy(false);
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

  const section = (node: React.ReactNode) => heading
    ? <section className={sectionClass} aria-label={heading}><h3 className={sectionHeadingClass}>{heading}</h3>{node}</section>
    : node;
  if (list.loading && !list.data) return heading ? null : <LoadingRegion loading />;
  if (list.error) {
    if (heading && list.error.status === 403) return null;
    return list.error.status === 403 ? (
      <p className="text-xs text-[var(--muted-foreground)]" data-testid="agent-memory-no-access">
        {t('agentMemory.noAccess')}
      </p>
    ) : (
      section(<ApiErrorBanner error={list.error} onRetry={list.reload} />)
    );
  }

  const files = list.data?.items ?? [];
  const limits = list.data?.limits;
  return section(
    <div className="space-y-3 text-xs" data-testid="agent-memory">
      <p className="text-[var(--muted-foreground)]">{t('agentMemory.explainer')}</p>
      <form
        className="flex items-center gap-2"
        data-testid="agent-memory-create"
        onSubmit={(event) => { event.preventDefault(); void createOrOpen(); }}
      >
        <input
          type="text"
          className="flex-1 px-2 py-1 rounded border border-[var(--border)] bg-transparent mono"
          value={newPath}
          onChange={(event) => setNewPath(event.target.value)}
          placeholder={t('agentMemory.pathPlaceholder')}
          aria-label={t('agentMemory.createLabel')}
          disabled={busy}
        />
        <button
          type="submit"
          className="px-2 py-1 rounded border border-[var(--primary)] disabled:opacity-50"
          disabled={busy || !newPath.trim()}
        >
          {t('agentMemory.create')}
        </button>
      </form>
      {files.length === 0 ? (
        <p className="text-[var(--muted-foreground)]" data-testid="agent-memory-empty">{t('agentMemory.empty')}</p>
      ) : ([false, true] as const).map((own) => {
        const group = files.filter((file) => isUserFile(file.path) === own);
        if (!group.length) return null;
        return (
        <div key={own ? 'user' : 'shared'} className="space-y-1">
        <p className="font-semibold text-[var(--muted-foreground)]" data-testid={own ? 'agent-memory-user' : 'agent-memory-shared'}>
          {t(own ? 'agentMemory.userGroup' : 'agentMemory.sharedGroup')}
        </p>
        <ul className="space-y-1" aria-label={t('agentMemory.listLabel')} data-testid="agent-memory-files">
          {group.map((file) => (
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
        </div>
        );
      })}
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
          {loadingContent ? <LoadingRegion loading /> : (
            <textarea
              className="w-full h-48 p-2 rounded border border-[var(--border)] bg-transparent mono"
              value={draft ?? ''}
              onChange={(event) => setDraft(event.target.value)}
              aria-label={t('agentMemory.editorLabel')}
            />
          )}
          {limits && (
            <p className="text-xs text-[var(--muted-foreground)]">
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
