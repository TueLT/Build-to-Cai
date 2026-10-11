/* eslint-disable @typescript-eslint/no-explicit-any */
import React, { useState } from 'react';
import { MascotColorPicker } from '../../common/MascotColorPicker';
import { agentMascotColor } from '../../../lib/agentMascotColor';
import type { CaiMascotColor } from '../../../lib/caiMascotSprite';
import { tr } from './i18n';
import { getTemplateSkillFile } from '../../../api/client';
import { arr, getPath, LABELS, setPath, delPath, type Doc } from './docs';
import {
  AddBtn, Callout, Checklist, Field, fid, FreeList, Grid2, Grid3, Item, PermTable, SchemaBlock, Section, Sel, Sw, Svg, Txt, useEditor, type Opt,
} from './ui';

/** Form của từng file Template, port từ `formTemplate` … `formPeople` của mock `index.html`; dùng được cho mọi Template. */

const REASONING: Opt[] = [['minimal', 'Tối thiểu'], ['low', 'Thấp'], ['medium', 'Vừa'], ['high', 'Cao']];
const STRATEGY: Opt[] = [['outline', 'Mục lục — đọc từng section khi cần'], ['indexed', 'Tìm đoạn — lấy đoạn liên quan nhất'], ['full_context', 'Nạp cả tài liệu — có trong mọi lượt']];
const TZ: Opt[] = [['Asia/Ho_Chi_Minh', 'Asia/Ho_Chi_Minh (giờ Việt Nam)'], ['UTC', 'UTC']];
// Built-in có cách hiện nguồn cố định (không khai `source`). `plan_update` (Spec 062 sửa đổi 10/10/2026): kế hoạch / thẻ bước.
const FIXED_SOURCE_TOOLS = ['knowledge_search', 'knowledge_read', 'sandbox_run', 'files_list', 'files_read', 'files_save',
  'memory', 'calendar_find_free_slots', 'template_request_change', 'plan_update',
  // Spec 063 §3: routine và thông báo cho requester.
  'routine_list', 'routine_create', 'routine_update', 'routine_delete', 'notify',
  // Spec 065: ticket và công cụ của trợ lý quản trị.
  'ticket_create', 'ticket_list', 'ticket_read', 'ticket_comment', 'ticket_update_status', 'template_read', 'trace_read',
  'template_update'];

const freeId = (stem: string, taken: string[]) => {
  let n = 1;
  while (taken.includes(`${stem}-${n}`)) n += 1;
  return `${stem}-${n}`;
};

/** Danh sách đối tượng dùng cho các ô chọn, suy từ bản nháp (mục mới thêm dùng được ngay). */
function useLists() {
  const { draft, model } = useEditor();
  const agentName = (f: string) => draft[`agent:${f}`]?.display_name || f;
  return {
    agentOpts: (exclude?: string): Opt[] => model.agentIds.filter((f) => f !== exclude).map((f): Opt => [f, `${agentName(f)} · ${f}`]),
    roleOpts: (): Opt[] => arr(draft.roles, 'roles').map((r): Opt => [r.role_id, r.title ? `${r.title} · ${r.role_id}` : r.role_id]),
    roleIds: (): string[] => arr(draft.roles, 'roles').map((r) => r.role_id),
    toolIds: (): string[] => arr(draft.tools, 'tools').map((t) => t.tool_id),
    corpusIds: (): string[] => arr(draft.corpora, 'corpora').map((c) => c.corpus_id),
    effectIds: (): string[] => arr(draft.effects, 'effects').map((f) => f.effect_type),
    agentName,
  };
}

/** Mục chưa có ở bản trên server thì mã còn sửa được; mục đã lưu thì mã cố định (được tham chiếu ở nơi khác). */
function useIsNew() {
  const { base } = useEditor();
  return (e: string, lp: string, key: string, id: string) => !arr(base[e], lp).some((x) => x[key] === id);
}

export function TemplateForm() {
  const e = 'template';
  return (
    <>
      <Section title={tr('Thông tin chung')}>
        <Grid3>
          <Txt e={e} p="template_id" label={tr('Mã Template')} ro mono />
          <Txt e={e} p="org_id" label={tr('Tổ chức áp dụng')} ro mono />
          <Txt e={e} p="format_version" label={tr('Phiên bản định dạng file')} ro mono help={tr('Cố định theo định dạng; không sửa tay.')} />
        </Grid3>
        <Txt e={e} p="name" label={tr('Tên hiển thị')} help={tr('Hiển thị đầu trang và trong danh sách Template của tổ chức.')} />
        <Txt e={e} p="description" label={tr('Mô tả')} multi rows={3} />
      </Section>
      <Section title={tr('Nguồn nội dung ngoài Template')}>
        <Callout kind="info">{tr('Template chỉ chứa cấu hình. Nội dung nằm ở nguồn bên ngoài (Drive, connector), nên không khai nội dung ở đây. Nguồn khai ở Kho tri thức, Công cụ và từng Agent.')}</Callout>
      </Section>
    </>
  );
}

export function AgentsMdForm() {
  return <Section title={tr('Quy ước chung của Template')}><Txt e="agents-md" p="text" label={tr('Nội dung (markdown)')} multi rows={26} help={tr('Áp cho mọi agent của Template. Hướng dẫn riêng của từng agent nằm ở mục Agent.')} /></Section>;
}

export function AgentForm({ id }: { id: string }) {
  const e = `agent:${id}`;
  const { draft, model, update } = useEditor();
  const L = useLists();
  const a: Doc = draft[e] || {};
  const others = L.agentOpts(id);
  const models: Opt[] = model.modelRefs.map((m): Opt => [m, m]);
  const flag = (path: string, on: boolean, value: unknown) => update(e, (doc) => (on ? setPath(doc, path, value) : delPath(doc, path)));
  return (
    <>
      <Section title={tr('Nhận diện')}>
        <Grid2><Txt e={e} p="member_id" label={tr('Mã agent')} ro mono /><Txt e={e} p="display_name" label={tr('Tên hiển thị')} /></Grid2>
        <Txt e={e} p="position" label={tr('Vị trí')} />
        <Field e={e} p="mascot_color" label={tr('Màu mascot')} help={tr('Mascot đại diện agent trong sidebar, hội thoại và sơ đồ. Để Tự động thì hệ thống tự chọn màu.')}>
          <MascotColorPicker id={fid(e, 'mascot_color')} value={(a.mascot_color as CaiMascotColor | undefined) ?? null}
            autoColor={agentMascotColor(id)}
            taken={new Map(model.agentIds.filter((other) => other !== id).map((other): [CaiMascotColor, string] =>
              [(draft[`agent:${other}`]?.mascot_color as CaiMascotColor | undefined) ?? agentMascotColor(other),
                String(draft[`agent:${other}`]?.display_name || other)]))}
            onChange={(color) => update(e, (doc) => (color ? setPath(doc, 'mascot_color', color) : delPath(doc, 'mascot_color')))} />
        </Field>
        <Txt e={e} p="responsibilities" label={tr('Trách nhiệm')} multi rows={3} help={tr('Mô tả việc agent làm, để người dùng biết khi nào nên hỏi agent này.')} />
        {a.disabled ? <Callout kind="warn">{tr('Agent này đang tắt. Bật hoặc tắt agent ở màn Agents.')}</Callout> : null}
      </Section>
      <Section title={tr('Tổ chức')}>
        <Grid2>
          <Sel e={e} p="supervisor_role" label={tr('Vai trò giám sát')} opts={L.roleOpts()} help={tr('Người giám sát agent này phải giữ đúng vai trò này.')} />
          <Sel e={e} p="reports_to" label={tr('Báo cáo cho')} opts={others} allowEmpty emptyNull emptyLabel={tr('Không có')} help={tr('Agent cấp trên trong sơ đồ. Agent chỉ báo cáo cho agent khác.')} />
        </Grid2>
        <Checklist e={e} p="delegates" label={tr('Agent được giao việc (delegates)')} opts={others} empty={tr('Không giao việc cho agent nào.')} help={tr('Agent này có thể giao việc cho các agent được chọn. Không được tạo vòng.')} />
      </Section>
      <Section title={tr('Mô hình và năng lực')}>
        <Grid2>
          <Sel e={e} p="model_ref" label={tr('Mô hình')} opts={models} help={tr('Mục trong danh mục mô hình của hệ thống.')} />
          <Sel e={e} p="reasoning_effort" label={tr('Mức suy nghĩ')} opts={REASONING} allowEmpty emptyNull emptyLabel="Theo model" help={tr('Model suy nghĩ nhiều hay ít trước khi trả lời. Để trống thì theo mặc định của model.')} />
        </Grid2>
        <Checklist e={e} p="tools" label={tr('Công cụ (tools)')} opts={L.toolIds().map((t): Opt => [t, t])} empty={tr('Chưa bind công cụ nào.')} help={tr('Quyền gọi công cụ đi theo quyền chạy agent của người yêu cầu. Chọn plan_update (cùng một kỹ năng hướng dẫn lập kế hoạch) để agent lập kế hoạch và tạo thẻ bước.')} />
        <Checklist e={e} p="corpora" label={tr('Kho tri thức (corpora)')} opts={L.corpusIds().map((c): Opt => [c, c])} empty={tr('Chưa có kho tri thức nào.')} />
        <Checklist e={e} p="skills" label={tr('Kỹ năng (skills)')} opts={model.skillIds.map((s): Opt => [s, s])} empty={tr('Chưa có kỹ năng nào.')} help={tr('Kỹ năng là hướng dẫn quy trình, không cấp thêm quyền.')} />
        <Checklist e={e} p="effects" label={tr('Hành động cần duyệt (effects)')} opts={L.effectIds().map((x): Opt => [x, x])} empty={tr('Chưa có hành động nào.')} help={tr('Mọi hành động đều cần người duyệt trước khi chạy.')} />
      </Section>
      {Object.keys(a.connector_scopes || {}).map((cid) => (
        <Section key={cid} title={tr('Phạm vi tài nguyên: {{cid}}', { cid })}>
          <FreeList e={e} p={`connector_scopes.${cid}.read`} label={tr('Thư mục được đọc')} ph="env:TEN_BIEN" empty={tr('Không được đọc tài nguyên nào.')} help={tr('Công cụ của connector này chỉ thấy tài nguyên nằm trong danh sách (id hoặc env:TEN_BIEN).')} />
          <FreeList e={e} p={`connector_scopes.${cid}.write`} label={tr('Thư mục được ghi')} ph="env:TEN_BIEN" empty={tr('Không được ghi tài nguyên nào.')} help={tr('Chỉ dùng qua hành động đã được người duyệt.')} />
        </Section>
      ))}
      <Section title={tr('Giới hạn và tranh luận')}>
        <Sw e={e} p="__budget" label={tr('Giới hạn một lượt chạy')} on={!!a.budget} onToggle={() => flag('budget', !a.budget, { max_model_steps: 20 })} help={tr('Chỉ hạ được trần chung của hệ thống, không nâng lên được.')} />
        {a.budget ? <Grid2><Txt e={e} p="budget.max_model_steps" label={tr('Số lượt gọi model tối đa')} type="number" min={1} step={1} /><Txt e={e} p="budget.max_tokens" label={tr('Số token tối đa')} type="number" min={1} step={1000} /></Grid2> : null}
        <Sw e={e} p="__debate" label={tr('Tranh luận nhiều vòng')} on={!!a.interaction} onToggle={() => flag('interaction', !a.interaction, { mode: 'debate', participants: (a.delegates || []).slice(0, 2), max_rounds: 3, stop: 'consensus_or_max_rounds', judge: 'requester' })}
          help={tr('Agent này điều phối một cuộc tranh luận nhiều vòng giữa các agent tham gia.')} />
        {a.interaction ? (
          <>
            <Checklist e={e} p="interaction.participants" label="Agent tham gia" opts={(a.delegates || []).map((x: string): Opt => [x, x])} empty={tr('Chọn trong danh sách agent được giao việc.')} />
            <Grid3>
              <Txt e={e} p="interaction.max_rounds" label={tr('Số vòng tối đa')} type="number" min={1} step={1} />
              <Sel e={e} p="interaction.stop" label={tr('Điều kiện dừng')} opts={[['consensus_or_max_rounds', tr('Khi đồng thuận hoặc hết vòng')], ['max_rounds', tr('Chỉ khi hết vòng')]]} />
              <Sel e={e} p="interaction.judge" label={tr('Người phân xử')} opts={[['requester', tr('Người yêu cầu')], ['moderator', tr('Agent điều phối')]]} />
            </Grid3>
          </>
        ) : null}
      </Section>
      <Section title={tr('Hướng dẫn cho agent')}>
        <Txt e={e} p="instructions" label={tr('Hướng dẫn (instructions)')} multi rows={16} collapsible help={tr('Prompt hệ thống của agent. Sửa có hiệu lực từ lượt chạy sau khi lưu phiên bản mới.')} />
      </Section>
    </>
  );
}

export function SkillForm({ id }: { id: string }) {
  const e = `skill:${id}`;
  const L = useLists();
  const { model } = useEditor();
  return (
    <>
      <Section title={tr('Thông tin kỹ năng')}>
        <Grid2><Txt e={e} p="front.skill_id" label={tr('Mã kỹ năng')} ro mono /><Txt e={e} p="front.name" label={tr('Tên kỹ năng')} /></Grid2>
        <Txt e={e} p="front.description" label={tr('Mô tả (agent dùng để chọn kỹ năng)')} multi rows={3} />
        <Checklist e={e} p="front.required_tools" label={tr('Công cụ cần dùng')} opts={[...new Set([...model.builtinTools, ...L.toolIds()])].map((t): Opt => [t, t])} empty={tr('Kỹ năng không cần công cụ nào.')} help={tr('Agent dùng kỹ năng này phải được bind đủ các công cụ này.')} />
      </Section>
      <Section title={tr('Nội dung kỹ năng')}>
        <Txt e={e} p="body" label={tr('Nội dung (markdown)')} multi rows={22} help={tr('Phần thân file sau khối đầu (frontmatter). Đây là hướng dẫn agent làm theo khi kỹ năng được gọi.')} />
      </Section>
      <SkillFiles id={id} />
    </>
  );
}

const sizeText = (size: number) => (size < 1024 ? `${size} B` : `${(size / 1024).toFixed(1)} KB`);

/** Spec 063 §3 (C1): file kèm của skill — text (`references/…`) sửa tại chỗ; `scripts/`, `assets/` chỉ liệt kê (text xem được),
 * đổi bằng seed lại thư mục Template. */
function SkillFiles({ id }: { id: string }) {
  const e = `skill:${id}`;
  const { draft, update, devUser } = useEditor();
  const references: Record<string, string> = draft[e]?.references ?? {};
  const files: { path: string; sha256: string; size: number }[] = draft[e]?.files ?? [];
  const [viewing, setViewing] = useState<{ path: string; text: string | null } | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!Object.keys(references).length && !files.length) return null;
  const view = async (path: string) => {
    setError(null);
    try {
      const file = await getTemplateSkillFile({ skill_id: id, path, devUser: devUser ?? '' });
      setViewing({ path, text: file.text ?? null });
    } catch {
      setError(tr('Không đọc được file.'));
    }
  };
  return (
    <Section title={tr('Tệp kèm của kỹ năng')}>
      {Object.entries(references).sort(([a], [b]) => a.localeCompare(b)).map(([path, text]) => (
        <label key={path} className="block space-y-1" data-testid="skill-reference">
          <span className="mono">{path}</span>
          <textarea className="control w-full !h-auto min-h-32 mono" value={text}
            onChange={(ev) => update(e, (doc) => ({ ...doc, references: { ...(doc.references ?? {}), [path]: ev.target.value } }))} />
        </label>
      ))}
      {files.length > 0 && (
        <div className="space-y-1" data-testid="skill-blob-files">
          <p className="text-xs text-[var(--muted-foreground)]">{tr('scripts/ và assets/ có sẵn (chỉ đọc) trong sandbox ở /work/skills/<mã kỹ năng>/. Sửa trong thư mục Template rồi seed lại.')}</p>
          <ul className="space-y-1">
            {files.map((file) => (
              <li key={file.path} className="flex items-center gap-2 text-xs">
                <span className="mono flex-1 truncate">{file.path}</span>
                <span className="text-[var(--muted-foreground)]">{sizeText(file.size)}</span>
                <button type="button" className="btn ghost !h-6 text-xs" onClick={() => void view(file.path)}>{tr('Xem')}</button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {error && <p role="alert" className="text-xs text-[var(--red)]">{error}</p>}
      {viewing && (
        <div className="space-y-1" data-testid="skill-file-view">
          <p className="mono text-xs font-semibold">{viewing.path}</p>
          {viewing.text === null
            ? <p className="text-xs text-[var(--muted-foreground)]">{tr('File nhị phân, không xem được dạng chữ.')}</p>
            : <pre className="max-h-80 overflow-auto rounded border border-[var(--border)] p-2 text-xs mono">{viewing.text}</pre>}
        </div>
      )}
    </Section>
  );
}

/** Tham số dạng khóa → giá trị (nguồn corpus, tên hiển thị của tool): chuỗi, số, bật/tắt hoặc danh sách; thêm khóa mới được. */
function ParamsGrid({ e, base, readOnly, title }: { e: string; base: string; readOnly?: boolean; title?: string }) {
  const { draft, update } = useEditor();
  const params: Record<string, any> = getPath(draft[e], base) || {};
  const [key, setKey] = useState('');
  const add = () => {
    const k = key.trim();
    if (!/^[A-Za-z_][A-Za-z0-9_.-]*$/.test(k) || k in params) return;
    update(e, (doc) => setPath(doc, `${base}.${k}`, ''));
    setKey('');
  };
  return (
    <>
      {title ? <h3 className="schema-h">{title}</h3> : null}
      <Grid2>
        {Object.keys(params).map((k) => {
          const val = params[k], p = `${base}.${k}`, label = LABELS[k] || k;
          if (Array.isArray(val)) return <FreeList key={k} e={e} p={p} label={label} ph={k} empty={tr('Chưa có mục nào.')} />;
          if (typeof val === 'boolean') return <Sw key={k} e={e} p={p} label={label} locked={readOnly} />;
          return <Txt key={k} e={e} p={p} label={label} mono ro={readOnly || k === 'server_ref'} type={typeof val === 'number' ? 'number' : 'text'} />;
        })}
      </Grid2>
      {!readOnly ? (
        <div className="free">
          <input className="tp-mono" aria-label={tr('Tên tham số mới')} placeholder={tr('tên tham số mới')} value={key} onChange={(ev) => setKey(ev.target.value)}
            onKeyDown={(ev) => { if (ev.key === 'Enter') { ev.preventDefault(); add(); } }} />
          <button type="button" className="tp-btn tp-btn-sm" onClick={add}><Svg name="plus" size={12} />{tr('Thêm tham số')}</button>
        </div>
      ) : null}
    </>
  );
}

export function CorporaForm() {
  const e = 'corpora', lp = 'corpora';
  const { draft } = useEditor();
  const L = useLists();
  const isNew = useIsNew();
  const items = arr(draft[e], lp).map((c, i) => {
    const p = `${lp}.${i}`, indexed = c.strategy === 'indexed', fresh = isNew(e, lp, 'corpus_id', c.corpus_id);
    return (
      <Item key={i} e={e} lp={lp} i={i} title={c.corpus_id || tr('(chưa có mã)')} sub={c.description || ''}>
        <Grid2><Txt e={e} p={`${p}.corpus_id`} label={tr('Mã corpus')} ro={!fresh} mono /><Txt e={e} p={`${p}.source.connector`} label={tr('Nguồn (connector)')} ro={!fresh} mono help={tr('Loại nguồn dữ liệu, ví dụ workspace_drive hoặc fixture_file.')} /></Grid2>
        <Txt e={e} p={`${p}.description`} label={tr('Mô tả')} multi rows={2} />
        <ParamsGrid e={e} base={`${p}.source.params`} title={tr('Tham số nguồn')} />
        <Grid3>
          <Sel e={e} p={`${p}.strategy`} label={tr('Chiến lược truy xuất')} opts={STRATEGY} help={tr('Quyết định cách agent đọc tài liệu trong corpus này.')} />
          {indexed ? (
            <><Txt e={e} p={`${p}.top_k`} label={tr('Số đoạn lấy về (top-k)')} type="number" min={1} max={50} step={1} /><Txt e={e} p={`${p}.min_similarity`} label={tr('Ngưỡng tương đồng')} type="number" min={0} max={1} step={0.05} help={tr('Từ 0 đến 1. Đoạn giống ít hơn mức này bị bỏ.')} /></>
          ) : <Txt e={e} p={`${p}.max_tokens`} label={tr('Trần token của corpus')} type="number" min={1} step={100} help={tr('Vượt trần thì corpus báo lỗi và không được nạp; không tự cắt.')} />}
        </Grid3>
        <Checklist e={e} p={`${p}.readers`} label={tr('Vai trò được đọc')} opts={L.roleOpts()} empty={tr('Chưa có vai trò nào được đọc corpus này.')} />
        {indexed ? <Sw e={e} p={`${p}.requires_approval`} label={tr('Mỗi lần truy xuất cần duyệt')} help={tr('Truy xuất kho này phải được người yêu cầu duyệt trước. Chỉ dùng cho truy xuất theo chỉ mục.')} /> : null}
      </Item>
    );
  });
  return (
    <Section title={tr('Kho tri thức')}>
      <p className="help">{tr('Mỗi corpus là một nguồn tri thức. Chiến lược quyết định cách agent đọc: theo mục lục, tìm đoạn hoặc nạp cả tài liệu.')}</p>
      <div className="items">{items}</div>
      <AddBtn e={e} lp={lp} label={tr('Thêm corpus')} make={() => ({ corpus_id: freeId('corpus-moi', arr(draft[e], lp).map((c) => c.corpus_id)), description: '', source: { connector: 'fixture_file', params: {} }, strategy: 'full_context', max_tokens: 20000, readers: [], requires_approval: false })} />
    </Section>
  );
}

export function ToolsForm() {
  const e = 'tools', lp = 'tools';
  const { draft, update } = useEditor();
  const [q, setQ] = useState('');
  const needle = q.trim().toLowerCase();
  const tools = arr(draft[e], lp);
  const match = (t: Doc) => !needle || `${t.tool_id} ${t.description}`.toLowerCase().includes(needle);
  const items = tools.map((t, i) => {
    const p = `${lp}.${i}`, hasParams = t.params && Object.keys(t.params).length > 0;
    const src = t.source;
    return (
      <Item key={i} e={e} lp={lp} i={i} title={t.tool_id || tr('(chưa có mã)')} sub={t.description || ''} removable={false} hidden={!match(t)}>
        <Txt e={e} p={`${p}.tool_id`} label={tr('Mã công cụ')} ro mono />
        <Txt e={e} p={`${p}.description`} label={tr('Mô tả (agent đọc để biết khi nào dùng)')} multi rows={2} />
        {t.connector ? (
          <>
            <Callout kind="info">{tr('Kết nối của công cụ quản lý ở tab Kết nối (MCP) trong Quản trị. Ở đây chỉ sửa mô tả, cách trả kết quả và cách hiện nguồn.')}</Callout>
            <Txt e={e} p={`${p}.connector`} label={tr('Loại kết nối')} ro mono />
            {hasParams ? <ParamsGrid e={e} base={`${p}.params`} readOnly /> : null}
          </>
        ) : <Callout kind="info">{tr('Công cụ có sẵn của platform, không khai connector. Chỉ có mô tả để agent biết khi nào dùng.')}</Callout>}
        <Sel e={e} p={`${p}.result`} label={tr('Cách trả kết quả')} opts={[['file', tr('Lưu thành file cho sandbox')]]} allowEmpty emptyLabel={tr('Trả về nội dung trực tiếp')} help={tr('Kết quả dạng file được sandbox đọc; model chỉ thấy tóm tắt.')} />
        {!FIXED_SOURCE_TOOLS.includes(t.tool_id) ? (
          <>
            <Sw e={e} p={`${p}.__source`} label={tr('Cách hiện nguồn cho người đọc')} on={!!src} onToggle={() => update(e, (doc) => (src ? delPath(doc, `${p}.source`) : setPath(doc, `${p}.source`, { kind: 'data' })))}
              help={tr('Chỉ để hiển thị: không đổi quyền, trích dẫn hay dữ liệu gửi model.')} />
            {src ? (
              <>
                <Grid2>
                  <Sel e={e} p={`${p}.source.kind`} label={tr('Loại nguồn')} opts={[['data', tr('Dữ liệu — bằng chứng số liệu')], ['document', tr('Tài liệu')], ['lookup', tr('Tra cứu — cấu trúc, danh mục')]]} />
                  <Txt e={e} p={`${p}.source.title`} label={tr('Tiêu đề hiển thị')} optional />
                  <Txt e={e} p={`${p}.source.name_arg`} label={tr('Tham số chọn bảng')} mono optional help={tr('Tham số của lời gọi dùng để chọn bảng hoặc view.')} />
                </Grid2>
                <FreeList e={e} p={`${p}.source.scope_args`} label={tr('Tham số phạm vi')} ph={tr('tên tham số')} empty={tr('Không có tham số phạm vi.')} />
                <ParamsGrid e={e} base={`${p}.source.value_titles`} title={tr('Tên hiển thị theo giá trị')} />
              </>
            ) : null}
          </>
        ) : null}
      </Item>
    );
  });
  return (
    <Section title={tr('Công cụ')}>
      <div className="field"><label className="field-label" htmlFor="tool-filter">{tr('Tìm công cụ')}</label>
        <input id="tool-filter" type="search" placeholder={tr('Nhập mã hoặc mô tả')} value={q} onChange={(ev) => setQ(ev.target.value)} /></div>
      <div className="items">{items}</div>
      {needle && !tools.some(match) ? <p className="help">{tr('Không có công cụ khớp từ khóa.')}</p> : null}
      <div className="add-row"><button type="button" className="tp-btn" disabled><Svg name="plus" size={14} />{tr('Thêm công cụ')}</button>
        <p className="help">{tr('Thêm công cụ mới cần quyền connector.manage và danh mục connector của deployment (Spec 016).')}</p></div>
    </Section>
  );
}

export function EffectsForm() {
  const e = 'effects', lp = 'effects';
  const { draft, update } = useEditor();
  const L = useLists();
  const isNew = useIsNew();
  const tools = L.toolIds().map((t): Opt => [t, t]);
  const roles = L.roleOpts();
  const switchKind = (i: number, kind: string) => update(e, (doc) => {
    let next = setPath(doc, `${lp}.${i}.kind`, kind);
    if (kind === 'tool') {
      next = setPath(next, `${lp}.${i}.tool`, L.toolIds()[0] || '');
      next = delPath(delPath(next, `${lp}.${i}.recipient_role`), `${lp}.${i}.payload_schema`);
    } else {
      next = delPath(delPath(delPath(next, `${lp}.${i}.kind`), `${lp}.${i}.tool`), `${lp}.${i}.attendee_field`);
      next = setPath(next, `${lp}.${i}.recipient_role`, L.roleIds()[0] || '');
      next = setPath(next, `${lp}.${i}.payload_schema`, { type: 'object', required: ['title', 'summary'], properties: { title: { type: 'string' }, summary: { type: 'string' } } });
    }
    return next;
  });
  const items = arr(draft[e], lp).map((f, i) => {
    const p = `${lp}.${i}`, isTool = f.kind === 'tool', fresh = isNew(e, lp, 'effect_type', f.effect_type);
    return (
      <Item key={i} e={e} lp={lp} i={i} title={f.effect_type || tr('(chưa có mã)')} sub={f.description || ''}>
        <Grid3>
          <Txt e={e} p={`${p}.effect_type`} label={tr('Mã hành động')} ro={!fresh} mono help={tr('Chữ thường, số, gạch dưới; không đổi được sau khi lưu.')} />
          <Field e={e} p={`${p}.kind`} label={tr('Kiểu hành động')} help={tr('Đề xuất: gửi task cho vai trò nhận. Ghi qua công cụ: chạy công cụ ghi đúng một lần sau khi được duyệt.')}>
            <select id={fid(e, `${p}.kind`)} value={isTool ? 'tool' : ''} onChange={(ev) => switchKind(i, ev.target.value === 'tool' ? 'tool' : 'task')}>
              <option value="">{tr('Đề xuất từ agent (mặc định)')}</option><option value="tool">{tr('Ghi qua công cụ (tool)')}</option>
            </select>
          </Field>
          {isTool ? <Sel e={e} p={`${p}.tool`} label={tr('Công cụ ghi')} opts={tools} help={tr('Công cụ ghi; chỉ chạy sau khi người duyệt.')} /> : <Sel e={e} p={`${p}.recipient_role`} label={tr('Người nhận đề xuất')} opts={roles} help={tr('Người giữ vai trò này nhận task.')} />}
        </Grid3>
        <Grid2>
          <Sw e={e} p={`${p}.requires_approval`} label={tr('Cần con người duyệt')} locked help={tr('Platform luôn yêu cầu người duyệt effect; không tắt được.')} />
          <Sw e={e} p={`${p}.always_ask_human`} label={tr('Luôn hỏi người duyệt')} help={tr('Luôn cần người duyệt, kể cả khi bộ duyệt tự động đang bật.')} />
        </Grid2>
        <Txt e={e} p={`${p}.description`} label={tr('Mô tả')} multi rows={2} />
        {isTool ? <Txt e={e} p={`${p}.attendee_field`} label={tr('Tham số chứa email người được mời')} mono optional help={tr('Chỉ cho công cụ lịch họp: nền tảng kiểm mọi email là tài khoản Google đã liên kết của người trong org.')} /> : null}
        {f.payload_schema ? <SchemaBlock i={i} schema={f.payload_schema} /> : <Callout kind="info">{tr('Đối số của công cụ lấy từ input_schema của công cụ, không khai ở đây.')}</Callout>}
      </Item>
    );
  });
  return (
    <Section title={tr('Hành động cần duyệt')}>
      <p className="help">{tr('Hành động có tác động tới người, ví dụ gửi cảnh báo hoặc ghi Sheet. Mọi hành động đều cần người duyệt trước khi chạy.')}</p>
      <div className="items">{items}</div>
      <AddBtn e={e} lp={lp} label={tr('Thêm hành động')} make={() => ({ effect_type: freeId('hanh_dong_moi', arr(draft[e], lp).map((x) => x.effect_type)).replace(/-/g, '_'), recipient_role: L.roleIds()[0] || '', requires_approval: true, description: '', payload_schema: { type: 'object', required: ['title', 'summary'], properties: { title: { type: 'string' }, summary: { type: 'string' } } } })} />
    </Section>
  );
}

export function RolesForm() {
  const e = 'roles', lp = 'roles';
  const { draft, model } = useEditor();
  const L = useLists();
  const isNew = useIsNew();
  const roleOpts = L.roleOpts();
  const items = arr(draft[e], lp).map((r, i) => {
    const p = `${lp}.${i}`, fresh = isNew(e, lp, 'role_id', r.role_id);
    return (
      <Item key={i} e={e} lp={lp} i={i} title={r.role_id || tr('(chưa có mã)')} sub={r.title || ''}>
        <Grid2><Txt e={e} p={`${p}.role_id`} label={tr('Mã vai trò')} ro={!fresh} mono /><Txt e={e} p={`${p}.title`} label={tr('Chức danh')} /></Grid2>
        <Txt e={e} p={`${p}.responsibilities`} label={tr('Trách nhiệm')} multi rows={3} />
        <Sel e={e} p={`${p}.reports_to`} label={tr('Báo cáo cho')} opts={roleOpts.filter((x) => x[0] !== r.role_id)} allowEmpty emptyNull emptyLabel={tr('Không có (cấp cao nhất)')} />
        <div className="field"><span className="field-label">{tr('Quyền của vai trò')}</span>
          <PermTable e={e} lp={`${p}.permissions`} perms={r.permissions || []} />
          <AddBtn e={e} lp={`${p}.permissions`} label={tr('Thêm quyền')} make={() => ({ action: 'agent.read', resource: `agent:${model.agentIds[0] || ''}` })} /></div>
      </Item>
    );
  });
  return (
    <Section title={tr('Vai trò và quyền')}>
      <Callout kind="warn">{tr('Quyền của vai trò áp dụng cho request mới sau khi lưu; lượt chạy đang diễn ra giữ phiên bản cũ. Không xóa được vai trò còn người giữ hoặc còn được tham chiếu, và không gỡ quyền quản lý của người quản trị cuối cùng.')}</Callout>
      <div className="items">{items}</div>
      <AddBtn e={e} lp={lp} label={tr('Thêm vai trò')} make={() => ({ role_id: freeId('vai-tro-moi', arr(draft[e], lp).map((r) => r.role_id)), title: tr('Vai trò mới'), responsibilities: '', reports_to: null, permissions: [] })} />
    </Section>
  );
}

export function RoomsForm() {
  const e = 'rooms', lp = 'rooms';
  const { draft, model } = useEditor();
  const L = useLists();
  const isNew = useIsNew();
  const items = arr(draft[e], lp).map((rm, i) => {
    const p = `${lp}.${i}`;
    return (
      <Item key={i} e={e} lp={lp} i={i} title={rm.name || rm.id || tr('(chưa đặt tên)')} sub={rm.id || ''}>
        <Grid2><Txt e={e} p={`${p}.id`} label={tr('Mã phòng')} ro={!isNew(e, lp, 'id', rm.id)} mono /><Txt e={e} p={`${p}.name`} label={tr('Tên phòng')} /></Grid2>
        <Checklist e={e} p={`${p}.roles`} label={tr('Vai trò trong phòng')} opts={L.roleOpts()} empty={tr('Chưa có vai trò nào trong phòng.')} help={tr('Người giữ các vai trò này vào được phòng.')} />
        <Checklist e={e} p={`${p}.agents`} label={tr('Agent trong phòng')} opts={L.agentOpts()} empty={tr('Chưa có agent nào trong phòng.')} help={tr('Agent khác agent điều phối phải nằm trong danh sách được giao việc của agent điều phối.')} />
        <Sel e={e} p={`${p}.lead`} label={tr('Agent điều phối (lead)')} opts={L.agentOpts()} allowEmpty emptyLabel={tr('Chưa chọn')} help={tr('Tin nhắn không nhắc @ sẽ tới agent này.')} />
      </Item>
    );
  });
  return (
    <Section title={tr('Phòng chat')}>
      <p className="help">{tr('Phòng là nhóm chat chung của người giữ vai trò và các agent. Phòng không cấp quyền; quyền vẫn theo từng agent và vai trò.')}</p>
      <div className="items">{items}</div>
      <AddBtn e={e} lp={lp} label={tr('Thêm phòng')} make={() => ({ id: freeId('phong-moi', arr(draft[e], lp).map((r) => r.id)), name: tr('Phòng mới'), roles: L.roleIds().slice(0, 1), agents: model.agentIds.slice(0, 1), lead: model.agentIds[0] || '' })} />
    </Section>
  );
}

export function RulesForm() {
  const e = 'rules';
  const { draft } = useEditor();
  const L = useLists();
  const refs: Opt[] = [...L.roleIds().map((r): Opt => [`role:${r}`, `role:${r}`]), ...L.agentOpts().map((o): Opt => [`agent:${o[0]}`, `agent:${o[0]}`])];
  const evidenceTools = [...new Set([...draft.tools?.tools?.map((t: Doc) => t.tool_id) ?? [], 'metrics_query', 'knowledge_search', 'knowledge_read'])];
  const inter = arr(draft[e], 'interactions').map((r, i) => (
    <Item key={i} e={e} lp="interactions" i={i} title={r.rule_id || tr('(chưa có mã)')} sub={`${r.assigner} → ${r.assignee}`}>
      <Txt e={e} p={`interactions.${i}.rule_id`} label={tr('Mã luật')} mono />
      <Grid2><Sel e={e} p={`interactions.${i}.assigner`} label={tr('Người giao')} opts={refs} /><Sel e={e} p={`interactions.${i}.assignee`} label={tr('Người nhận')} opts={refs} /></Grid2>
      <Sw e={e} p={`interactions.${i}.requires_approval`} label={tr('Cần duyệt')} />
    </Item>
  ));
  const evid = arr(draft[e], 'evidence').map((r, i) => (
    <Item key={i} e={e} lp="evidence" i={i} title={r.rule_id || tr('(chưa có mã)')} sub={r.claim_type}>
      <Grid2>
        <Txt e={e} p={`evidence.${i}.rule_id`} label={tr('Mã luật')} mono />
        <Sel e={e} p={`evidence.${i}.claim_type`} label={tr('Loại nhận định')} opts={[['metric', tr('metric — số liệu')], ['observation', tr('observation — quan sát')], ['hypothesis', tr('hypothesis — giả thuyết')]]} />
        <Sel e={e} p={`evidence.${i}.require.0.tool`} label={tr('Công cụ phải có kết quả')} opts={evidenceTools.map((t): Opt => [t, t])} help={tr('Công cụ phải có kết quả với trạng thái đã chọn, trong chính lượt chạy.')} />
        <Txt e={e} p={`evidence.${i}.require.0.status`} label={tr('Trạng thái')} mono />
      </Grid2>
      <Sel e={e} p={`evidence.${i}.on_missing`} label={tr('Khi thiếu bằng chứng')} opts={[['block', tr('Chặn câu trả lời')], ['add_limitation', tr('Thêm ghi chú giới hạn')]]} />
      <Txt e={e} p={`evidence.${i}.message`} label={tr('Thông báo')} multi rows={2} />
    </Item>
  ));
  const appr = arr(draft[e], 'approval_rules').map((r, i) => (
    <Item key={i} e={e} lp="approval_rules" i={i} title={`Giao việc cho ${r.role || '…'}`} sub="assign_to_role">
      <Sel e={e} p={`approval_rules.${i}.role`} label={tr('Giao việc cho vai trò này phải được duyệt')} opts={L.roleOpts()} help={tr('Giao việc cho vai trò này luôn phải được người yêu cầu duyệt, kể cả khi người nhận nằm trong chuỗi của họ.')} />
    </Item>
  ));
  return (
    <>
      <Section title={tr('Điều tra')}><Sw e={e} p="investigate_gate" label={tr('Bật cổng “có điều tra không?”')} help={tr('Bật thì agent phải hỏi lại trước khi điều tra thay vì tự điều tra.')} /></Section>
      <Section title={tr('Tương tác giữa agent')}>
        <p className="help">{tr('Ngoài giao việc qua danh sách được giao việc của từng agent. Mỗi luật có thể yêu cầu duyệt.')}</p>
        <div className="items">{inter}</div>
        <AddBtn e={e} lp="interactions" label={tr('Thêm tương tác')} make={() => ({ rule_id: freeId('luat', arr(draft[e], 'interactions').map((r) => r.rule_id)), assigner: refs[0]?.[0] || '', assignee: refs[0]?.[0] || '', requires_approval: true })} />
      </Section>
      <Section title={tr('Bằng chứng (evidence)')}>
        <p className="help">{tr('Loại nhận định bắt buộc có kết quả công cụ làm bằng chứng trong chính lượt chạy. Yêu cầu evidence là AND và áp cho cả Template.')}</p>
        <div className="items">{evid}</div>
        <AddBtn e={e} lp="evidence" label={tr('Thêm luật bằng chứng')} make={() => ({ rule_id: freeId('bang-chung', arr(draft[e], 'evidence').map((r) => r.rule_id)), claim_type: 'metric', require: [{ tool: evidenceTools[0] || '', status: 'ok' }], on_missing: 'block', message: '' })} />
      </Section>
      <Section title={tr('Luật phải duyệt')}>
        <div className="items">{appr}</div>
        <AddBtn e={e} lp="approval_rules" label={tr('Thêm luật phải duyệt')} make={() => ({ kind: 'assign_to_role', role: L.roleIds()[0] || '' })} />
      </Section>
    </>
  );
}

export function TriggersForm() {
  const e = 'triggers', lp = 'triggers';
  const { draft, model } = useEditor();
  const L = useLists();
  const isNew = useIsNew();
  const items = arr(draft[e], lp).map((t, i) => {
    const p = `${lp}.${i}`;
    return (
      <Item key={i} e={e} lp={lp} i={i} title={t.trigger_id || tr('(chưa có mã)')} sub={`${t.schedule || '--:--'} · ${L.agentName(t.target)}`}>
        <Grid2><Txt e={e} p={`${p}.trigger_id`} label={tr('Mã lịch')} ro={!isNew(e, lp, 'trigger_id', t.trigger_id)} mono /><Txt e={e} p={`${p}.kind`} label={tr('Loại')} ro mono /></Grid2>
        <Grid2><Txt e={e} p={`${p}.schedule`} label={tr('Giờ chạy (HH:MM)')} type="time" help={tr('Giờ 24 giờ, ví dụ 07:30. Chạy mỗi ngày.')} /><Sel e={e} p={`${p}.timezone`} label={tr('Múi giờ')} opts={TZ} help={tr('Múi giờ IANA.')} /></Grid2>
        <Sel e={e} p={`${p}.target`} label={tr('Agent được kích hoạt')} opts={L.agentOpts()} help={tr('Lịch chạy bằng quyền của người giám sát agent này.')} />
        <Txt e={e} p={`${p}.task_content`} label={tr('Nội dung giao cho agent')} multi rows={3} help={tr('Đề bài mỗi lần lịch kích hoạt.')} />
      </Item>
    );
  });
  return (
    <Section title={tr('Lịch chạy tự động')}>
      <p className="help">{tr('Lịch kích hoạt agent theo giờ. Lịch chạy bằng quyền của người giám sát agent được chọn.')}</p>
      <div className="items">{items}</div>
      <AddBtn e={e} lp={lp} label={tr('Thêm lịch')} make={() => ({ trigger_id: freeId('lich-moi', arr(draft[e], lp).map((t) => t.trigger_id)), kind: 'routine', schedule: '08:00', timezone: 'Asia/Ho_Chi_Minh', target: model.agentIds[0] || '', task_content: '' })} />
    </Section>
  );
}

export function PeopleForm() {
  const e = 'people', lp = 'people';
  const { draft, model, update } = useEditor();
  const L = useLists();
  const isNew = useIsNew();
  const list = arr(draft[e], lp);
  const pidOpts: Opt[] = list.map((x): Opt => [x.principal_id, `${x.display_name || x.principal_id} · ${x.principal_id}`]);
  const sups = arr(draft[e], 'supervisors');
  const items = list.map((x, i) => {
    const p = `${lp}.${i}`;
    return (
      <Item key={i} e={e} lp={lp} i={i} title={x.display_name || x.principal_id || tr('(chưa có tên)')} sub={`${x.principal_id || ''} · ${(x.role_ids || []).join(', ') || tr('không có vai trò')}`}>
        <Grid2><Txt e={e} p={`${p}.principal_id`} label={tr('Mã người dùng')} ro={!isNew(e, lp, 'principal_id', x.principal_id)} mono help={tr('Định danh trong tổ chức; không trùng người khác; không đổi được sau khi lưu.')} /><Txt e={e} p={`${p}.org_id`} label={tr('Tổ chức')} ro mono /></Grid2>
        <Txt e={e} p={`${p}.display_name`} label={tr('Tên hiển thị')} />
        <Txt e={e} p={`${p}.position`} label={tr('Vị trí (không bắt buộc)')} optional />
        <Checklist e={e} p={`${p}.role_ids`} label={tr('Vai trò được gắn')} opts={L.roleOpts()} empty={tr('Chưa gắn vai trò nào; người này không có quyền theo vai trò.')} help={tr('Vai trò lấy từ mục Vai trò và quyền của Template.')} />
        <Grid2>
          <Sel e={e} p={`${p}.reports_to`} label={tr('Báo cáo cho')} opts={pidOpts.filter((o) => o[0] !== x.principal_id)} allowEmpty emptyNull emptyLabel={tr('Không có')} />
          <Sel e={e} p={`${p}.availability`} label={tr('Trạng thái')} opts={[['available', tr('Đang làm việc')], ['unavailable', tr('Vắng mặt')]]} />
        </Grid2>
      </Item>
    );
  });
  const setSupervisor = (agent: string, principal: string) => update(e, (doc) => {
    const rest = arr(doc, 'supervisors').filter((s) => s.agent !== agent);
    return setPath(doc, 'supervisors', principal ? [...rest, { org_id: model.orgId, agent, principal_id: principal }] : rest);
  });
  return (
    <>
      <Section title={tr('Người dùng')}>
        <Callout kind="info">{tr('Người thêm hoặc gỡ ở đây có hiệu lực khi lưu thành phiên bản mới. Người gỡ không đăng nhập hay nhận việc được nữa nhưng lịch sử được giữ. Không gỡ được chính mình, người đang giám sát agent, người còn có người báo cáo hoặc người quản trị cuối cùng.')}</Callout>
        <div className="items">{items}</div>
        <AddBtn e={e} lp={lp} label={tr('Thêm người dùng')} make={() => ({ principal_id: freeId('user-moi', list.map((x) => x.principal_id)), display_name: tr('Người dùng mới'), org_id: model.orgId, role_ids: [], reports_to: null, availability: 'available' })} />
      </Section>
      <Section title={tr('Người giám sát từng agent')}>
        <p className="help">{tr('Mỗi agent có một người giám sát. Khi một vai trò có nhiều người, khai người giám sát ở đây; chọn “Chưa gán” để để hệ thống tự chọn khi vai trò chỉ có một người.')}</p>
        {model.agentIds.map((f) => {
          const cur = sups.find((s) => s.agent === f), id = `f-people-sup-${f}`;
          return (
            <div className="field" key={f}>
              <label className="field-label" htmlFor={id}>{L.agentName(f)}</label>
              <select id={id} value={cur?.principal_id ?? ''} onChange={(ev) => setSupervisor(f, ev.target.value)}>
                <option value="">{tr('Chưa gán')}</option>
                {pidOpts.map((o) => <option key={o[0]} value={o[0]}>{tr(o[1])}</option>)}
              </select>
            </div>
          );
        })}
      </Section>
    </>
  );
}

export function FormFor({ id }: { id: string }) {
  if (id === 'template') return <TemplateForm />;
  if (id === 'agents-md') return <AgentsMdForm />;
  if (id.startsWith('agent:')) return <AgentForm id={id.slice(6)} />;
  if (id.startsWith('skill:')) return <SkillForm id={id.slice(6)} />;
  switch (id) {
    case 'corpora': return <CorporaForm />;
    case 'tools': return <ToolsForm />;
    case 'effects': return <EffectsForm />;
    case 'roles': return <RolesForm />;
    case 'rooms': return <RoomsForm />;
    case 'rules': return <RulesForm />;
    case 'triggers': return <TriggersForm />;
    case 'people': return <PeopleForm />;
    default: return null;
  }
}
