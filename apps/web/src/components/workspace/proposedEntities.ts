/**
 * Spec 082: agent và skill mới chỉ có trong một đề xuất `template_update` (trợ lý quản trị đang tạo, chưa được duyệt) vẫn
 * thành chip trong chữ của agent. Lấy từ thẻ duyệt (`TemplateUpdateView`): Spec 090 — file `agents/<id>.yaml` tạo mới
 * (`create`) và `skills/<id>/SKILL.md` thêm mới (`add`); đề xuất trước Spec 090 — mục `agents` tạo mới và mục `skills` thêm
 * mới. Nội dung đề xuất là các dòng `+` của diff. Thuần.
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

const AGENT_FILE = /^agents\/([a-z0-9][a-z0-9-]*)\.yaml$/;
const SKILL_FILE = /^skills\/([a-z0-9][a-z0-9-]*)\/SKILL\.md$/;

function entity(proposalId: string, section: 'agents' | 'skills', id: string, diff: string): ProposedEntity {
  const lines = diff.split('\n').filter((line) => line.startsWith('+') && !line.startsWith('+++'))
    .map((line) => line.slice(1));
  const key = section === 'agents' ? 'display_name' : 'name';
  const nameLine = lines.find((line) => line.startsWith(`${key}:`));
  return { proposalId, section, id, name: nameLine ? unquote(nameLine.slice(key.length + 1)) : '', yaml: lines.join('\n').trim() };
}

export function proposedEntities(proposalId: string, update: TemplateUpdateView | null | undefined): ProposedEntity[] {
  if (!update || update.status !== 'ok') return [];
  const fromFiles = (update.files ?? []).flatMap((file): ProposedEntity[] => {
    const agent = file.change === 'create' ? AGENT_FILE.exec(file.path) : null;
    if (agent) return [entity(proposalId, 'agents', agent[1], file.diff)];
    const skill = file.change === 'add' ? SKILL_FILE.exec(file.path) : null;
    return skill ? [entity(proposalId, 'skills', skill[1], file.diff)] : [];
  });
  const fromItems = (update.items ?? []).flatMap((item): ProposedEntity[] => {
    const section = item.section === 'agents' && item.change === 'create' ? 'agents'
      : item.section === 'skills' && item.change === 'add' ? 'skills' : null;
    return section && item.id ? [entity(proposalId, section, item.id, item.diff)] : [];
  });
  return [...fromFiles, ...fromItems];
}
