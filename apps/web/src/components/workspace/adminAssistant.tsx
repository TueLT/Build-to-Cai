import { createContext, useContext } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { MessageSquare, Settings2 } from 'lucide';
import { getSpaces } from '../../api/client';
import { useApiResource } from '../../api/useApiResource';
import { useDirectory } from '../../api/useDirectory';
import { MorphIcon } from '../common/MorphIcon';

/**
 * Trợ lý quản trị (Spec 065): agent bind `template_update` mà viewer chạy được. App tìm agent này từ danh bạ (`administers_template`)
 * và đưa xuống qua context; chưa có (org không có trợ lý, hoặc viewer không chạy được) thì không hiện nút "Hỏi trợ lý".
 * `ask()` mở hội thoại mới với trợ lý; có `prompt` thì gửi luôn nội dung đó (người dùng vừa bấm đúng nút mang ngữ cảnh).
 */
export interface AdminAssistant {
  agentId: string;
  name: string;
  ask: (prompt?: string) => void;
}

export const AdminAssistantContext = createContext<AdminAssistant | null>(null);
export const useAdminAssistant = () => useContext(AdminAssistantContext);

/**
 * Thẻ "Dựng tổ chức của bạn" trên Tổng quan (Spec 089 §4): org vừa tạo từ Template khởi đầu chỉ có trợ lý quản trị (mọi agent
 * trong danh bạ đều quản trị Template). Nút chính mở hội thoại với trợ lý và gửi câu mở đầu; nút phụ mở tab Template để tự
 * thiết lập. Có agent thứ hai thì thẻ tự mất; không lưu trạng thái, không có nút đóng.
 *
 * Spec 087 §11 (sửa 19/10/2026): org gốc chỉ chạy Template quản trị, việc chạy trong space. `devUser` có thì đọc tab Spaces
 * (cùng cache): org đã có space hoặc đã có Template làm việc (định nghĩa thứ hai) thì không phải org mới, thẻ không hiện.
 */
export function NewOrgSetupCard({ devUser }: { devUser?: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const assistant = useAdminAssistant();
  const { agents, agentsLoading, agentsError } = useDirectory();
  const spaces = useApiResource(
    (signal) => (devUser ? getSpaces({ devUser, signal }) : Promise.resolve(null)), [devUser], undefined,
    devUser ? `admin:spaces:${devUser}` : undefined);
  if (!assistant || agentsLoading || agentsError || agents.length === 0 || !agents.every((agent) => agent.administers_template)) {
    return null;
  }
  if (devUser && (spaces.loading || (spaces.data && (spaces.data.items.length > 0 || spaces.data.templates.length > 1)))) {
    return null;
  }
  return (
    <section aria-label={t('assistant.setupTitle')} className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
      <h2 className="text-base font-semibold">{t('assistant.setupTitle')}</h2>
      <p className="mt-1 text-sm text-[var(--muted-foreground)]">{t('assistant.setupBody', { name: assistant.name })}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className="btn primary [@media(pointer:coarse)]:!h-11" onClick={() => assistant.ask(t('assistant.setupPrompt'))}>
          <MorphIcon icon={MessageSquare} size={14} />{t('assistant.setupChat', { name: assistant.name })}
        </button>
        <button type="button" className="btn [@media(pointer:coarse)]:!h-11" onClick={() => navigate('/template')}>
          <MorphIcon icon={Settings2} size={14} />{t('assistant.setupManual')}
        </button>
      </div>
    </section>
  );
}

/** Nút "Hỏi <trợ lý>"; `label` là khóa i18n của nhãn (nhận `{{name}}`), `prompt` là nội dung gửi kèm ngữ cảnh. Không có trợ lý thì không hiện. */
/** `compact`: dưới màn lg chỉ còn icon (nhãn vẫn là tên truy cập + tooltip) để nhường chỗ cho thanh tab Quản trị. */
export function AskAssistantButton({ label = 'assistant.ask', prompt, className = 'btn small', compact = false }: {
  label?: string; prompt?: string; className?: string; compact?: boolean;
}) {
  const { t } = useTranslation();
  const assistant = useAdminAssistant();
  if (!assistant) return null;
  const text = t(label, { name: assistant.name });
  return (
    <button type="button" className={`${className} flex-none [@media(pointer:coarse)]:!h-11`} onClick={() => assistant.ask(prompt)}
      title={compact ? text : undefined}>
      <MorphIcon icon={MessageSquare} size={14} /><span className={compact ? 'max-lg:sr-only' : undefined}>{text}</span>
    </button>
  );
}
