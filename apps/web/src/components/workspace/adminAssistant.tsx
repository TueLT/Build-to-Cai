import { createContext, useContext } from 'react';
import { useTranslation } from 'react-i18next';
import { MessageSquare } from 'lucide';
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
