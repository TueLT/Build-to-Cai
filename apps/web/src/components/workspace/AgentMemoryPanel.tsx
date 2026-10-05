import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ApiError,
  describeApiError,
  getAgentMemory,
  getAgentMemoryContent,
  resetAgentMemory,
  saveAgentMemoryContent,
} from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { ApiErrorBanner, ApiLoading } from '../common/ApiStateBanner';

/**
 * Panel "Memory" của hồ sơ agent (F16, persistent memory): agent có **một file memory duy nhất**
 * (`/memories/MEMORY.md`, tự tạo — người dùng không phải tạo) để lưu thông tin quan trọng và chỉ dẫn
 * mà người dùng yêu cầu lưu giữa các run. Agent tự cập nhật qua tool `memory` trong run (view /
 * append / replace); người xem và sửa tại đây. Ghi từ FE là ghi đè nguyên file; "reset" xóa rồi tự
 * tạo lại stub — file không bao giờ biến mất, mọi thay đổi được audit.
 *
 * Quyền do Template role khai: `memory.read` để xem, `memory.write` để sửa/reset — thiếu (403) thì
 * hiện thông báo lịch sự, không chặn các tab khác của hồ sơ.
 */

function toApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) });
}

export function AgentMemoryPanel({ agentId, devUser }: { agentId: string; devUser: string }) {
  const { t } = useTranslation();
  const view = useApiResource((signal) => getAgentMemory(agentId, { devUser, signal }), [agentId, devUser],
    undefined, `agent-memory:${devUser}:${agentId}`);
  const [draft, setDraft] = useState<string | null>(null);
  const [loadingContent, setLoadingContent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'ok' | 'warn'; text: string } | null>(null);

  // File tự tạo nên GET view luôn có dữ liệu (trừ 403): nạp nội dung một lần khi view sẵn sàng.
  useEffect(() => {
    if (!view.data || draft !== null) return;
    let cancelled = false;
    setLoadingContent(true);
    getAgentMemoryContent(agentId, { devUser })
      .then((content) => { if (!cancelled) setDraft(content.content); })
      .catch((cause) => { if (!cancelled) setNotice({ tone: 'warn', text: describeApiError(toApiError(cause)) }); })
      .finally(() => { if (!cancelled) setLoadingContent(false); });
    return () => { cancelled = true; };
  }, [view.data, agentId, devUser]);

  const save = async () => {
    if (draft === null || busy) return;
    setBusy(true);
    setNotice(null);
    try {
      await saveAgentMemoryContent(agentId, draft, { devUser });
      setNotice({ tone: 'ok', text: t('agentMemory.saved') });
      view.reload();
    } catch (cause) {
      setNotice({ tone: 'warn', text: describeApiError(toApiError(cause)) });
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    if (busy) return;
    setBusy(true);
    setNotice(null);
    try {
      await resetAgentMemory(agentId, { devUser });
      const content = await getAgentMemoryContent(agentId, { devUser });
      setDraft(content.content);
      setNotice({ tone: 'ok', text: t('agentMemory.resetDone') });
      view.reload();
    } catch (cause) {
      setNotice({ tone: 'warn', text: describeApiError(toApiError(cause)) });
    } finally {
      setBusy(false);
    }
  };

  if (view.loading && !view.data) return <ApiLoading />;
  if (view.error) {
    return view.error.status === 403 ? (
      <p className="text-xs text-[var(--muted-foreground)]" data-testid="agent-memory-no-access">
        {t('agentMemory.noAccess')}
      </p>
    ) : (
      <ApiErrorBanner error={view.error} onRetry={view.reload} />
    );
  }

  const current = view.data;
  const limits = current?.limits;
  return (
    <div className="space-y-3 text-xs" data-testid="agent-memory">
      <p className="text-[var(--muted-foreground)]">{t('agentMemory.explainer')}</p>
      {current && (
        <div className="space-y-2" data-testid="agent-memory-editor">
          <div className="flex items-center gap-2">
            <span className="mono font-semibold">{current.path}</span>
            <span className="text-[var(--muted-foreground)]">
              {current.size_bytes}B · r{current.revision}
            </span>
            <button type="button" className="px-2 py-1 rounded border border-[var(--primary)] disabled:opacity-50"
                    onClick={() => void save()} disabled={busy || draft === null}>
              {t('agentMemory.save')}
            </button>
            <button type="button"
                    className="px-2 py-1 rounded border border-[var(--border)] text-[var(--red)]"
                    onClick={() => void reset()} disabled={busy}>
              {t('agentMemory.reset')}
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
              {t('agentMemory.limits', { path: limits.memory_path, lines: limits.max_lines,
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
