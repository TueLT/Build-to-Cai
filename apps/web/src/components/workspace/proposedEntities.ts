/**
 * Spec 082: agent và skill mới chỉ có trong một đề xuất `template_update` (trợ lý quản trị đang tạo, chưa được duyệt) vẫn
 * thành chip trong chữ của agent. Lấy từ thẻ duyệt (`TemplateUpdateView`): mục `agents` tạo mới (`create`) và mục `skills`
 * thêm mới (`add`); YAML đề xuất là các dòng `+` của diff. Thuần.
 */
import type { TemplateUpdateView } from '../../api/client';

export interface ProposedEntity {
  proposalId: string;
  section: 'agents' | 'skills';
  id: string;
  /** Tên hiển thị trong YAML đề xuất (`display_name` của agent, `name` của skill); không có thì rỗng. */
  name: string;
  /** YAML của mục sau khi áp đề xuất. */
  yaml: string;
}

function unquote(value: string): string {
  const text = value.trim();
  return /^(['"]).*\1$/.test(text) ? text.slice(1, -1) : text;
}

export function proposedEntities(proposalId: string, update: TemplateUpdateView | null | undefined): ProposedEntity[] {
  if (!update || update.status !== 'ok') return [];
  return (update.items ?? []).flatMap((item): ProposedEntity[] => {
    const section = item.section === 'agents' && item.change === 'create' ? 'agents'
      : item.section === 'skills' && item.change === 'add' ? 'skills' : null;
    if (!section || !item.id) return [];
    const lines = item.diff.split('\n').filter((line) => line.startsWith('+') && !line.startsWith('+++'))
      .map((line) => line.slice(1));
    const key = section === 'agents' ? 'display_name' : 'name';
    const nameLine = lines.find((line) => line.startsWith(`${key}:`));
    return [{ proposalId, section, id: item.id, name: nameLine ? unquote(nameLine.slice(key.length + 1)) : '',
      yaml: lines.join('\n').trim() }];
  });
}
