/* eslint-disable @typescript-eslint/no-explicit-any */
/**
 * Mô hình dữ liệu của màn Cấu hình Template (Spec 061), bám file mock `index.html`: mỗi "file" của Template là một tài liệu
 * (`Doc`) có mã thực thể (`template`, `agent:<id>`, `skill:<id>`, `corpora`, ...). Bản nháp (`draft`) và bản trên server
 * (`base`) là hai map thực thể → tài liệu; thay đổi chưa lưu là hiệu từng trường giữa hai bản.
 */

import { tr } from './i18n';

export type Doc = Record<string, any>;
export type Docs = Record<string, Doc>;

/** Nội dung `GET /admin/template-config` (`content`). */
export interface ApiContent {
  name: string; description: string; shared_instructions: string;
  agents: Doc[]; skills: Doc[]; corpora: Doc[]; tools: Doc[]; effects: Doc[]; roles: Doc[]; rooms: Doc[]; triggers: Doc[];
  rules: Doc; people: { people: Doc[]; supervisors: Doc[] };
}

export interface Model {
  docs: Docs;
  agentIds: string[];
  skillIds: string[];
  templateId: string;
  orgId: string;
  /** Giá trị chọn được lấy từ server (catalog model, tool built-in). */
  modelRefs: string[];
  builtinTools: string[];
}

export const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));

export const SINGLE_IDS = ['template', 'agents-md', 'people', 'corpora', 'tools', 'effects', 'roles', 'rooms', 'rules', 'triggers'] as const;

export function modelFrom(content: ApiContent, meta: { templateId: string; orgId: string; modelRefs: string[]; builtinTools: string[] }): Model {
  const docs: Docs = {
    template: { template_id: meta.templateId, org_id: meta.orgId, name: content.name, description: content.description, format_version: 2 },
    'agents-md': { text: content.shared_instructions },
    people: clone(content.people),
    corpora: { corpora: clone(content.corpora) },
    tools: { tools: clone(content.tools) },
    effects: { effects: clone(content.effects) },
    roles: { roles: clone(content.roles) },
    rooms: { rooms: clone(content.rooms) },
    rules: clone(content.rules),
    triggers: { triggers: clone(content.triggers) },
  };
  for (const agent of content.agents) docs[`agent:${agent.member_id}`] = clone(agent);
  for (const skill of content.skills) {
    docs[`skill:${skill.skill_id}`] = {
      front: { skill_id: skill.skill_id, name: skill.name, description: skill.description, required_tools: clone(skill.required_tools ?? []) },
      body: skill.instructions,
      // Spec 063 §3: file text kèm (sửa được) và manifest scripts/assets (chỉ xem; đổi bằng seed lại).
      references: clone(skill.references ?? {}),
      files: clone(skill.files ?? []),
    };
  }
  return { docs, agentIds: content.agents.map((a) => a.member_id), skillIds: content.skills.map((s) => s.skill_id), ...meta };
}

/** Nội dung gửi server dựng từ các tài liệu (ngược lại của `modelFrom`). */
export function contentFrom(model: Model, docs: Docs): ApiContent {
  return {
    name: docs.template.name, description: docs.template.description ?? '', shared_instructions: docs['agents-md'].text ?? '',
    agents: model.agentIds.map((id) => docs[`agent:${id}`]),
    skills: model.skillIds.map((id) => {
      const { front, body, references, files } = docs[`skill:${id}`];
      return { skill_id: front.skill_id, name: front.name, description: front.description, required_tools: front.required_tools ?? [], instructions: body,
        ...(references && Object.keys(references).length ? { references } : {}), ...(files?.length ? { files } : {}) };
    }),
    corpora: docs.corpora.corpora, tools: docs.tools.tools, effects: docs.effects.effects, roles: docs.roles.roles,
    rooms: docs.rooms.rooms, triggers: docs.triggers.triggers, rules: docs.rules, people: docs.people as ApiContent['people'],
  };
}

/** So sánh sâu không phụ thuộc thứ tự khóa; khóa thiếu coi như null. */
export function stableEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((item, i) => stableEqual(item, b[i]));
  }
  if (a && b && typeof a === 'object' && typeof b === 'object') {
    const left = a as Record<string, unknown>, right = b as Record<string, unknown>;
    return [...new Set([...Object.keys(left), ...Object.keys(right)])].every((k) => stableEqual(left[k] ?? null, right[k] ?? null));
  }
  return (a ?? null) === (b ?? null);
}

const SECTION_KEYS = ['name', 'description', 'shared_instructions', 'agents', 'skills', 'corpora', 'tools', 'effects', 'roles', 'rooms', 'triggers', 'rules', 'people'] as const;

/** Chỉ các mục đã đổi so với bản trên server, đúng hình dạng body của `PUT /admin/template-config`. */
export function patchOf(model: Model, base: Docs, draft: Docs): Record<string, unknown> {
  const before = contentFrom(model, base) as unknown as Record<string, unknown>;
  const after = contentFrom(model, draft) as unknown as Record<string, unknown>;
  const patch: Record<string, unknown> = {};
  for (const key of SECTION_KEYS) if (!stableEqual(before[key], after[key])) patch[key] = after[key];
  return patch;
}

// --- Truy cập theo đường dẫn "a.b.0.c" trong một tài liệu ---

export function getPath(doc: Doc | undefined, path: string): any {
  let o: any = doc;
  if (!path) return o;
  for (const k of path.split('.')) {
    if (o == null) return undefined;
    o = o[k];
  }
  return o;
}

/** Trả bản sao tài liệu đã gán `value` tại `path` (tạo object/mảng trung gian khi thiếu). */
export function setPath(doc: Doc, path: string, value: unknown): Doc {
  const next = clone(doc);
  const keys = path.split('.');
  let o: any = next;
  for (let i = 0; i < keys.length - 1; i++) {
    if (o[keys[i]] == null) o[keys[i]] = /^\d+$/.test(keys[i + 1]) ? [] : {};
    o = o[keys[i]];
  }
  o[keys[keys.length - 1]] = value;
  return next;
}

export function delPath(doc: Doc, path: string): Doc {
  const next = clone(doc);
  const keys = path.split('.');
  const last = keys.pop() as string;
  let o: any = next;
  for (const k of keys) { o = o?.[k]; if (o == null) return next; }
  if (o && typeof o === 'object') delete o[last];
  return next;
}

export const arr = (doc: Doc | undefined, path: string): any[] => { const v = getPath(doc, path); return Array.isArray(v) ? v : []; };

// --- Thay đổi chưa lưu theo từng trường ---

function flatten(v: any, pre: string, out: Record<string, string>): Record<string, string> {
  if (v && typeof v === 'object') {
    const keys = Object.keys(v);
    if (!keys.length) { out[pre] = Array.isArray(v) ? '[]' : '{}'; return out; }
    keys.forEach((k) => flatten(v[k], pre ? `${pre}.${k}` : k, out));
  } else {
    out[pre] = v === undefined ? '' : JSON.stringify(v);
  }
  return out;
}

export interface Change { e: string; p: string; before: string; after: string }

export const isDirty = (base: Docs, draft: Docs, id: string) => !stableEqual(base[id], draft[id]);

export function changeList(ids: string[], base: Docs, draft: Docs): Change[] {
  const out: Change[] = [];
  for (const id of ids) {
    if (!isDirty(base, draft, id)) continue;
    const bf = flatten(base[id], '', {}), df = flatten(draft[id], '', {});
    for (const k of new Set([...Object.keys(bf), ...Object.keys(df)])) {
      if (bf[k] !== df[k]) out.push({ e: id, p: k, before: bf[k] == null ? '' : bf[k], after: df[k] == null ? '' : df[k] });
    }
  }
  return out;
}

export const LABELS: Record<string, string> = {
  id: 'Mã phòng', display_name: 'Tên hiển thị', position: 'Vị trí', responsibilities: 'Trách nhiệm', instructions: 'Hướng dẫn', model_ref: 'Mô hình',
  tools: 'Công cụ', corpora: 'Kho tri thức', skills: 'Kỹ năng', effects: 'Hành động', delegates: 'Agent được giao việc', reports_to: 'Báo cáo cho',
  supervisor_role: 'Vai trò giám sát', description: 'Mô tả', name: 'Tên', title: 'Chức danh', recipient_role: 'Người nhận', requires_approval: 'Cần duyệt',
  kind: 'Kiểu', strategy: 'Chiến lược', top_k: 'Top-k', min_similarity: 'Ngưỡng tương đồng', max_tokens: 'Trần token', readers: 'Vai trò được đọc',
  folder_id: 'Biến thư mục', recursive: 'Đọc thư mục con', file_types: 'Loại file', schedule: 'Giờ chạy', timezone: 'Múi giờ', target: 'Agent được kích hoạt',
  task_content: 'Nội dung giao', risk_tier: 'Mức rủi ro', remote_tool: 'Tên tool phía server', auth_ref: 'Biến xác thực', result: 'Cách trả kết quả',
  lead: 'Agent điều phối', roles: 'Vai trò trong phòng', agents: 'Agent trong phòng', action: 'Hành động quyền', resource: 'Tài nguyên',
  investigate_gate: 'Cổng điều tra', enum: 'Giá trị cho phép', maxLength: 'Độ dài tối đa', type: 'Kiểu dữ liệu', required_tools: 'Công cụ cần dùng',
  text: 'Nội dung', body: 'Nội dung', mode: 'Chế độ', read: 'Thư mục được đọc', write: 'Thư mục được ghi', trigger_id: 'Mã lịch', tool_id: 'Mã công cụ',
  effect_type: 'Mã hành động', role_id: 'Mã vai trò', corpus_id: 'Mã corpus', tool: 'Công cụ ghi', interactions: 'Tương tác', evidence: 'Bằng chứng',
  principal_id: 'Mã người dùng', availability: 'Trạng thái', role_ids: 'Vai trò được gắn', agent: 'Agent', org_id: 'Tổ chức',
  reasoning_effort: 'Mức suy nghĩ', mascot_color: 'Màu mascot', max_model_steps: 'Số lượt gọi model tối đa',
  max_rounds: 'Số vòng tối đa', stop: 'Điều kiện dừng', judge: 'Người phân xử', participants: 'Agent tham gia',
  always_ask_human: 'Luôn hỏi người duyệt', attendee_field: 'Tham số email người được mời', payload_schema: 'Cấu trúc nội dung', rule_id: 'Mã luật',
  assigner: 'Người giao', assignee: 'Người nhận', claim_type: 'Loại nhận định', on_missing: 'Khi thiếu bằng chứng', message: 'Thông báo', permissions: 'Quyền',
  approval_rules: 'Luật phải duyệt', skill_id: 'Mã kỹ năng', connector: 'Nguồn (connector)', source: 'Nguồn', params: 'Tham số', status: 'Trạng thái', scope_args: 'Tham số phạm vi',
};

export function labelOf(path: string): string {
  const keys = path.split('.');
  const name = keys.slice().reverse().find((k) => !/^\d+$/.test(k)) || path;
  const idx = keys.find((k) => /^\d+$/.test(k));
  const base = tr(LABELS[name] || name);
  return idx !== undefined ? tr('{{base}} (mục {{n}})', { base, n: Number(idx) + 1 }) : base;
}

export function shown(s: string): string {
  if (s === '' || s == null) return tr('(trống)');
  let v: any = s;
  try { v = JSON.parse(s); } catch { v = s; }
  const text = typeof v === 'string' ? v : String(s);
  return text.length > 140 ? `${text.slice(0, 140)}…` : text;
}

// --- Kiểm tra hợp lệ phía client (server validate lại toàn bộ) ---

export interface Issue { e: string; p: string; msg: string }
export interface Validation { map: Map<string, string>; list: Issue[] }

export const ACTION_HINT = ['agent.execute', 'agent.read', 'agent.configure'];
const SLUG = /^[a-z0-9][a-z0-9-]{0,62}$/;
const EFFECT_ID = /^[a-z][a-z0-9_]{0,62}$/;
const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;

export function validate(model: Model, base: Docs, d: Docs, actions: string[]): Validation {
  const map = new Map<string, string>(), list: Issue[] = [];
  const bad = (e: string, p: string, msg: string) => { map.set(`${e}|${p}`, msg); list.push({ e, p, msg }); };
  const AG = model.agentIds, SK = model.skillIds;
  const TL = arr(d.tools, 'tools').map((t) => t.tool_id), CO = arr(d.corpora, 'corpora').map((c) => c.corpus_id);
  const EF = arr(d.effects, 'effects').map((f) => f.effect_type), RO = arr(d.roles, 'roles').map((r) => r.role_id);
  const refs = (e: string, p: string, items: any[] | undefined, pool: string[], label: string) =>
    (items || []).forEach((v) => { if (!pool.includes(v)) bad(e, p, tr('Không có {{label}} “{{v}}”.', { label, v })); });
  const dup = (e: string, lp: string, items: any[], key: string, label: string) => items.forEach((x, i) => {
    if (x && x[key] && items.findIndex((y) => y && y[key] === x[key]) !== i) bad(e, `${lp}.${i}.${key}`, tr('{{label}} “{{v}}” bị trùng.', { label, v: x[key] }));
  });
  const isNew = (e: string, lp: string, key: string, id: string) => !arr(base[e], lp).some((x) => x[key] === id);
  const slug = (e: string, lp: string, items: any[], key: string, pattern: RegExp) => items.forEach((x, i) => {
    if (isNew(e, lp, key, x[key]) && !pattern.test(String(x[key] ?? ''))) bad(e, `${lp}.${i}.${key}`, tr('Mã chỉ gồm chữ thường, số và gạch ngang (không dấu cách).'));
  });

  if (!String(d.template.name || '').trim()) bad('template', 'name', tr('Cần tên Template.'));
  AG.forEach((f) => {
    const e = `agent:${f}`, a = d[e];
    if (!String(a.display_name || '').trim()) bad(e, 'display_name', tr('Cần tên hiển thị.'));
    if (!String(a.position || '').trim()) bad(e, 'position', tr('Cần vị trí.'));
    if (!String(a.instructions || '').trim()) bad(e, 'instructions', tr('Agent cần hướng dẫn để chạy.'));
    if (!String(a.model_ref || '').trim()) bad(e, 'model_ref', tr('Cần chọn mô hình.'));
    if (a.reports_to && !AG.includes(a.reports_to)) bad(e, 'reports_to', tr('Agent báo cáo cho không tồn tại.'));
    if (a.supervisor_role && !RO.includes(a.supervisor_role)) bad(e, 'supervisor_role', tr('Vai trò giám sát không tồn tại.'));
    refs(e, 'tools', a.tools, TL, tr('công cụ')); refs(e, 'corpora', a.corpora, CO, tr('kho tri thức')); refs(e, 'skills', a.skills, SK, tr('kỹ năng'));
    refs(e, 'effects', a.effects, EF, tr('hành động')); refs(e, 'delegates', a.delegates, AG, 'agent');
    if (a.interaction) refs(e, 'interaction.participants', a.interaction.participants, AG, 'agent');
    // Kỹ năng bind cho agent cần đủ công cụ của nó (như `template.validate`), vd skill lập kế hoạch cần tool `plan_update`.
    (a.skills || []).filter((sid: string) => SK.includes(sid)).forEach((sid: string) => {
      const need = arr(d[`skill:${sid}`]?.front, 'required_tools').filter((tool: string) => !(a.tools || []).includes(tool));
      if (need.length) bad(e, 'skills', tr('Kỹ năng “{{v}}” cần công cụ {{tools}} nhưng agent chưa chọn.', { v: sid, tools: need.join(', ') }));
    });
    if (a.budget && !a.budget.max_model_steps && !a.budget.max_tokens) bad(e, 'budget', tr('Cần ít nhất một giới hạn, hoặc tắt giới hạn một lượt chạy.'));
  });
  const corp = arr(d.corpora, 'corpora');
  slug('corpora', 'corpora', corp, 'corpus_id', SLUG);
  corp.forEach((c, i) => {
    const p = `corpora.${i}`;
    if (!String(c.description || '').trim()) bad('corpora', `${p}.description`, tr('Cần mô tả.'));
    if (!String(c.source?.connector || '').trim()) bad('corpora', `${p}.source.connector`, tr('Cần khai nguồn (connector).'));
    if (c.strategy === 'indexed') {
      if (!(c.top_k >= 1 && c.top_k <= 50)) bad('corpora', `${p}.top_k`, tr('Top-k phải từ 1 đến 50.'));
      if (c.min_similarity != null && !(c.min_similarity >= 0 && c.min_similarity <= 1)) bad('corpora', `${p}.min_similarity`, tr('Ngưỡng phải từ 0 đến 1.'));
    } else if (!(c.max_tokens > 0)) bad('corpora', `${p}.max_tokens`, tr('Trần token phải lớn hơn 0.'));
    refs('corpora', `${p}.readers`, c.readers, RO, tr('vai trò'));
  });
  dup('corpora', 'corpora', corp, 'corpus_id', tr('Mã corpus'));
  const eff = arr(d.effects, 'effects');
  slug('effects', 'effects', eff, 'effect_type', EFFECT_ID);
  eff.forEach((f, i) => {
    const p = `effects.${i}`;
    if (f.kind === 'tool') { if (!TL.includes(f.tool)) bad('effects', `${p}.tool`, tr('Cần chọn công cụ ghi hợp lệ.')); }
    else if (!RO.includes(f.recipient_role)) bad('effects', `${p}.recipient_role`, tr('Cần người nhận hợp lệ.'));
    if (f.requires_approval !== true) bad('effects', `${p}.requires_approval`, tr('Effect luôn cần con người duyệt.'));
    if (!String(f.description || '').trim()) bad('effects', `${p}.description`, tr('Cần mô tả để người duyệt hiểu.'));
  });
  dup('effects', 'effects', eff, 'effect_type', tr('Mã hành động'));
  const roles = arr(d.roles, 'roles');
  slug('roles', 'roles', roles, 'role_id', SLUG);
  roles.forEach((r, i) => {
    const p = `roles.${i}`;
    if (!String(r.title || '').trim()) bad('roles', `${p}.title`, tr('Cần chức danh.'));
    if (r.reports_to && !RO.includes(r.reports_to)) bad('roles', `${p}.reports_to`, tr('Vai trò cấp trên không tồn tại.'));
    (r.permissions || []).forEach((pm: any, j: number) => {
      if (!actions.includes(pm.action)) bad('roles', `${p}.permissions.${j}.action`, tr('Hành động quyền không hợp lệ.'));
    });
  });
  dup('roles', 'roles', roles, 'role_id', tr('Mã vai trò'));
  const rooms = arr(d.rooms, 'rooms');
  slug('rooms', 'rooms', rooms, 'id', SLUG);
  rooms.forEach((rm, i) => {
    const p = `rooms.${i}`;
    if (!String(rm.name || '').trim()) bad('rooms', `${p}.name`, tr('Cần tên phòng.'));
    if (!(rm.roles || []).length) bad('rooms', `${p}.roles`, tr('Cần ít nhất một vai trò.'));
    if (!(rm.agents || []).length) bad('rooms', `${p}.agents`, tr('Cần ít nhất một agent.'));
    refs('rooms', `${p}.roles`, rm.roles, RO, tr('vai trò')); refs('rooms', `${p}.agents`, rm.agents, AG, 'agent');
    if (!(rm.agents || []).includes(rm.lead)) bad('rooms', `${p}.lead`, tr('Agent điều phối phải nằm trong danh sách agent của phòng.'));
  });
  dup('rooms', 'rooms', rooms, 'id', tr('Mã phòng'));
  const trig = arr(d.triggers, 'triggers');
  slug('triggers', 'triggers', trig, 'trigger_id', SLUG);
  trig.forEach((t, i) => {
    const p = `triggers.${i}`;
    if (!HHMM.test(String(t.schedule || ''))) bad('triggers', `${p}.schedule`, tr('Giờ chạy theo dạng HH:MM.'));
    if (!AG.includes(t.target)) bad('triggers', `${p}.target`, tr('Agent được kích hoạt không tồn tại.'));
    if (!String(t.task_content || '').trim()) bad('triggers', `${p}.task_content`, tr('Cần nội dung giao cho agent.'));
  });
  dup('triggers', 'triggers', trig, 'trigger_id', tr('Mã lịch'));
  const rules = d.rules;
  arr(rules, 'interactions').forEach((r, i) => {
    if (!String(r.rule_id || '').trim()) bad('rules', `interactions.${i}.rule_id`, tr('Cần mã luật.'));
  });
  arr(rules, 'approval_rules').forEach((r, i) => { if (!RO.includes(r.role)) bad('rules', `approval_rules.${i}.role`, tr('Vai trò không tồn tại.')); });
  SK.forEach((f) => {
    const e = `skill:${f}`, s = d[e];
    if (!String(s.front.name || '').trim()) bad(e, 'front.name', tr('Cần tên kỹ năng.'));
    if (!String(s.front.description || '').trim()) bad(e, 'front.description', tr('Cần mô tả.'));
    refs(e, 'front.required_tools', s.front.required_tools, [...TL, ...model.builtinTools], tr('công cụ'));
    if (!String(s.body || '').trim()) bad(e, 'body', tr('Kỹ năng cần nội dung.'));
  });
  const PE = arr(d.people, 'people'), PIDS = PE.map((x) => x.principal_id);
  slug('people', 'people', PE, 'principal_id', SLUG);
  PE.forEach((x, i) => {
    const p = `people.${i}`;
    if (!String(x.display_name || '').trim()) bad('people', `${p}.display_name`, tr('Cần tên người dùng.'));
    refs('people', `${p}.role_ids`, x.role_ids, RO, tr('vai trò'));
    if (x.reports_to && !PIDS.includes(x.reports_to)) bad('people', `${p}.reports_to`, tr('Người quản lý không tồn tại.'));
    if (x.reports_to && x.reports_to === x.principal_id) bad('people', `${p}.reports_to`, tr('Không thể báo cáo cho chính mình.'));
    if (!['available', 'unavailable'].includes(x.availability)) bad('people', `${p}.availability`, tr('Trạng thái phải là available hoặc unavailable.'));
  });
  dup('people', 'people', PE, 'principal_id', tr('Mã người dùng'));
  arr(d.people, 'supervisors').forEach((s, i) => {
    if (!PIDS.includes(s.principal_id)) bad('people', `supervisors.${i}.principal_id`, tr('Người giám sát không có trong danh sách người dùng.'));
    if (!AG.includes(s.agent)) bad('people', `supervisors.${i}.agent`, tr('Agent không tồn tại.'));
  });
  if (!String(d['agents-md'].text || '').trim() && String(base['agents-md'].text || '').trim()) bad('agents-md', 'text', tr('Quy ước chung không được để trống khi Template đã có.'));
  return { map, list };
}
