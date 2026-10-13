/* eslint-disable @typescript-eslint/no-explicit-any */
import React, { createContext, useContext, useEffect, useId, useRef, useState } from 'react';
import { ROLE_ACTIONS } from '../roleActions';
import { tr } from './i18n';
import { arr, delPath, getPath, setPath, stableEqual, type Doc, type Docs, type Model, type Validation } from './docs';

/**
 * Bộ thành phần form của màn Cấu hình Template: port từng hàm dựng form của mock `index.html` (field, txt, sel, sw,
 * chipsBlock, freeBlock, itemBlock, addBtn, section, callout, permTable, schemaBlock) thành component React, giữ nguyên
 * cấu trúc DOM và tên class. Khác mock: chú thích hiện khi rê chuột vào ⓘ, trường nhiều giá trị là dropdown tích chọn.
 */

export interface EditorContext {
  model: Model;
  base: Docs;
  draft: Docs;
  v: Validation;
  open: Set<string>;
  setOpen: (key: string, open: boolean) => void;
  forgetOpen: (prefix: string) => void;
  update: (entity: string, fn: (doc: Doc) => Doc) => void;
  toast: (message: string) => void;
  /** Spec 063 §3: người xem (đọc file scripts/assets của skill qua API). */
  devUser?: string;
}

export const Ctx = createContext<EditorContext | null>(null);
export function useEditor(): EditorContext {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error(tr('Thiếu EditorContext'));
  return ctx;
}

const PATHS: Record<string, React.ReactNode> = {
  chev: <path d="M6 9l6 6 6-6" />,
  x: <path d="M6 6l12 12M18 6L6 18" />,
  plus: <path d="M12 5v14M5 12h14" />,
  alert: <><circle cx="12" cy="12" r="9" /><path d="M12 8v5" /><circle cx="12" cy="16.5" r=".6" fill="currentColor" /></>,
  info: <><circle cx="12" cy="12" r="9" /><path d="M12 11v5" /><circle cx="12" cy="8" r=".6" fill="currentColor" /></>,
  copy: <><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V5a2 2 0 012-2h10" /></>,
  retry: <><path d="M21 12a9 9 0 11-3-6.7" /><path d="M21 3v6h-6" /></>,
};
export function Svg({ name, size = 16 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true" focusable="false">{PATHS[name]}</svg>
  );
}

export const fid = (e: string, p: string) => `f-${`${e}-${p}`.replace(/[^a-zA-Z0-9]+/g, '-')}`;
const useErr = (e: string, p: string) => useEditor().v.map.get(`${e}|${p}`) || '';

/** ⓘ + thẻ giải thích: hiện khi rê chuột, khi focus bàn phím hoặc sau khi bấm (bấm lần nữa hay Esc để đóng). */
export function Hint({ label, text }: { label: string; text: string }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return undefined;
    const close = (event: Event) => { if (event instanceof KeyboardEvent ? event.key === 'Escape' : !ref.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close); };
  }, [open]);
  return (
    <span className={`hint-wrap${open ? ' open' : ''}`} ref={ref}>
      <button type="button" className="hint-btn" aria-label={tr('Giải thích: {{label}}', { label })} aria-describedby={id} onClick={() => setOpen((v) => !v)}>
        <Svg name="info" size={14} />
      </button>
      <span className="hint-card" id={id} role="tooltip">{text}</span>
    </span>
  );
}

export function Field({ e, p, label, help, ro, children }: { e: string; p: string; label: string; help?: string; ro?: boolean; children: React.ReactNode }) {
  const err = useErr(e, p);
  return (
    <div className="field">
      <div className="lbl-row">
        <label htmlFor={fid(e, p)}>{label}{ro ? <span className="tag">{tr('chỉ đọc')}</span> : null}</label>
        {help ? <Hint label={label} text={help} /> : null}
      </div>
      {children}
      {err ? <p className="err" id={`${fid(e, p)}-e`}>{err}</p> : null}
    </div>
  );
}

interface TxtOpts { optional?: boolean; ro?: boolean; multi?: boolean; rows?: number; mono?: boolean; type?: string; min?: number; max?: number; step?: number; ph?: string; help?: string; list?: string; collapsible?: boolean }

export function Txt({ e, p, label, ...o }: { e: string; p: string; label: string } & TxtOpts) {
  const { draft, update, v } = useEditor();
  // Ô dài có `collapsible`: mặc định thu gọn (cao vài dòng, không phải cuộn cả trang), bấm để xem toàn bộ.
  const [expanded, setExpanded] = useState(false);
  const collapsed = Boolean(o.collapsible) && !expanded;
  const raw = getPath(draft[e], p);
  const val = raw == null ? '' : String(raw);
  const invalid = v.map.has(`${e}|${p}`) || undefined;
  const write = (value: string) => update(e, (doc) => {
    if (o.type === 'number') return value === '' ? delPath(doc, p) : setPath(doc, p, Number(value));
    if (o.type === 'time') return value ? setPath(doc, p, value) : delPath(doc, p);
    return o.optional && value === '' ? delPath(doc, p) : setPath(doc, p, value);
  });
  const common = { id: fid(e, p), readOnly: o.ro, placeholder: o.ph, 'aria-invalid': invalid, className: o.mono ? 'tp-mono' : undefined,
    'aria-describedby': invalid ? `${fid(e, p)}-e` : undefined };
  return (
    <Field e={e} p={p} label={label} help={o.help} ro={o.ro}>
      {o.multi
        // Ô dài (từ 12 dòng) tự cao theo nội dung để đọc hết mà không cuộn trong ô; tối thiểu vẫn bằng số dòng khai.
        ? <>
          <textarea rows={collapsed ? 7 : (o.rows || 3)} value={val} {...common}
            className={[common.className, !collapsed && (o.rows || 3) >= 12 ? 'grow' : ''].filter(Boolean).join(' ') || undefined}
            style={!collapsed && (o.rows || 3) >= 12 ? { minHeight: `${(o.rows || 3) * 1.55}em` } : collapsed ? { maxHeight: '11.5em' } : undefined}
            onChange={(ev) => write(ev.target.value)} />
          {o.collapsible ? (
            <button type="button" className="tp-btn tp-btn-sm" aria-expanded={expanded} onClick={() => setExpanded((open) => !open)}>
              {expanded ? tr('Thu gọn') : tr('Xem toàn bộ')}
            </button>
          ) : null}
        </>
        : <input type={o.type || 'text'} value={val} list={o.list} min={o.min} max={o.max} step={o.step} {...common} onChange={(ev) => write(ev.target.value)} />}
    </Field>
  );
}

export type Opt = [string, string];

export function Sel({ e, p, label, opts, allowEmpty, emptyNull, emptyLabel, help, ro }: {
  e: string; p: string; label: string; opts: Opt[]; allowEmpty?: boolean; emptyNull?: boolean; emptyLabel?: string; help?: string; ro?: boolean;
}) {
  const { draft, update, v } = useEditor();
  const cur = getPath(draft[e], p);
  const empty = cur == null || cur === '';
  const list: Opt[] = !empty && !opts.some((x) => String(x[0]) === String(cur)) ? [[cur, tr('{{v}} (không có trong danh mục)', { v: cur })], ...opts] : opts;
  const invalid = v.map.has(`${e}|${p}`) || undefined;
  return (
    <Field e={e} p={p} label={label} help={help}>
      <select id={fid(e, p)} value={empty ? '' : String(cur)} disabled={ro} aria-invalid={invalid}
        onChange={(ev) => update(e, (doc) => (ev.target.value === '' ? (emptyNull ? setPath(doc, p, null) : delPath(doc, p)) : setPath(doc, p, ev.target.value)))}>
        {allowEmpty ? <option value="">{emptyLabel || tr('Không có')}</option> : null}
        {list.map((x) => <option key={x[0]} value={x[0]}>{tr(x[1])}</option>)}
      </select>
    </Field>
  );
}

/** Select không nhãn (trong bảng quyền, danh sách tương tác). */
export function SelBare({ e, p, label, opts, groups }: { e: string; p: string; label: string; opts?: Opt[]; groups?: [string, Opt[]][] }) {
  const { draft, update } = useEditor();
  const cur = getPath(draft[e], p);
  const flat = opts ?? (groups || []).flatMap((g) => g[1]);
  const extra = cur && !flat.some((x) => x[0] === cur) ? <option value={cur}>{cur}</option> : null;
  return (
    <select aria-label={label} value={cur ?? ''} onChange={(ev) => update(e, (doc) => setPath(doc, p, ev.target.value))}>
      {extra}
      {groups
        ? groups.map((g) => <optgroup key={g[0]} label={g[0]}>{g[1].map((x) => <option key={x[0]} value={x[0]}>{tr(x[1])}</option>)}</optgroup>)
        : (opts || []).map((x) => <option key={x[0]} value={x[0]}>{tr(x[1])}</option>)}
    </select>
  );
}

export function Sw({ e, p, label, help, locked, on, onToggle }: {
  e: string; p: string; label: string; help?: string; locked?: boolean; on?: boolean; onToggle?: () => void;
}) {
  const { draft, update } = useEditor();
  const id = fid(e, p);
  const state = on ?? !!getPath(draft[e], p);
  return (
    <div className="field field-sw">
      <div className="lbl-row"><span className="sw-label" id={`${id}-l`}>{label}</span>{help ? <Hint label={label} text={help} /> : null}</div>
      <button type="button" className="switch" role="switch" id={id} aria-checked={state} aria-labelledby={`${id}-l`} disabled={locked}
        onClick={() => (onToggle ? onToggle() : update(e, (doc) => setPath(doc, p, !state)))} />
    </div>
  );
}

function Chips({ items, label, onRemove }: { items: string[]; label: string; onRemove: (v: string) => void }) {
  return (
    <ul className="chips" aria-label={label}>
      {items.map((v) => (
        <li className="chip" key={v}><span>{v}</span>
          <button type="button" className="chip-x" aria-label={tr('Bỏ {{v}}', { v })} onClick={() => onRemove(v)}><Svg name="x" size={12} /></button>
        </li>
      ))}
    </ul>
  );
}

/** Dropdown tích chọn nhiều mục: bấm một lần mở danh sách, tích liên tiếp, bấm ra ngoài hoặc Esc để đóng. */
export function Checklist({ e, p, label, opts, empty, help }: { e: string; p: string; label: string; opts: Opt[]; empty?: string; help?: string }) {
  const { draft, update, v } = useEditor();
  const cur: string[] = arr(draft[e], p);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const id = fid(e, p);
  const err = v.map.get(`${e}|${p}`);
  useEffect(() => {
    if (!open) return undefined;
    const close = (event: Event) => { if (event instanceof KeyboardEvent ? event.key === 'Escape' : !ref.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close); };
  }, [open]);
  const toggle = (value: string, on: boolean) => update(e, (doc) => {
    const list: string[] = [...arr(doc, p)];
    const at = list.indexOf(value);
    if (on && at < 0) list.push(value);
    if (!on && at >= 0) list.splice(at, 1);
    return setPath(doc, p, list);
  });
  // Mục đã chọn nhưng không còn trong danh mục vẫn hiện để bỏ được.
  const shownOpts: Opt[] = [...opts, ...cur.filter((c) => !opts.some((o) => o[0] === c)).map((c): Opt => [c, tr('{{v}} (không có trong danh mục)', { v: c })])];
  return (
    <div className="field">
      <div className="lbl-row"><span className="field-label" id={`${id}-l`}>{label}</span>{help ? <Hint label={label} text={help} /> : null}</div>
      {cur.length ? <Chips items={cur} label={tr('{{label}} đã chọn', { label })} onRemove={(x) => toggle(x, false)} /> : <p className="help">{empty || tr('Chưa chọn mục nào.')}</p>}
      <div className="dd" ref={ref}>
        <button type="button" className="tp-btn tp-btn-sm" aria-haspopup="listbox" aria-expanded={open} aria-label={tr('Chọn {{label}}', { label })} onClick={() => setOpen((x) => !x)}>
          <Svg name="plus" size={12} />{tr('Chọn…')}<span className="dd-count">{cur.length ? tr('{{n}} đã chọn', { n: cur.length }) : ''}</span>
        </button>
        {open ? (
          <div className="dd-panel" role="group" aria-label={label}>
            {shownOpts.length ? shownOpts.map((o) => (
              <label className="dd-opt" key={o[0]}>
                <input type="checkbox" checked={cur.includes(o[0])} onChange={(ev) => toggle(o[0], ev.target.checked)} />
                <span>{tr(o[1])}</span>
              </label>
            )) : <p className="help">{tr('Chưa có mục nào để chọn.')}</p>}
          </div>
        ) : null}
      </div>
      {err ? <p className="err" id={`${id}-e`}>{err}</p> : null}
    </div>
  );
}

/** Danh sách chuỗi tự nhập (thư mục env:…, loại file, giá trị cho phép): chip + ô nhập + nút Thêm. */
export function FreeList({ e, p, label, suggest, ph, empty, help }: { e: string; p: string; label: string; suggest?: string[]; ph?: string; empty?: string; help?: string }) {
  const { draft, update, v } = useEditor();
  const cur: string[] = arr(draft[e], p);
  const [text, setText] = useState('');
  const id = fid(e, p);
  const listId = `dl-${id}`;
  const err = v.map.get(`${e}|${p}`);
  const add = () => {
    const value = text.trim();
    if (value && !cur.includes(value)) update(e, (doc) => setPath(doc, p, [...arr(doc, p), value]));
    setText('');
  };
  return (
    <div className="field">
      <div className="lbl-row"><span className="field-label" id={`${id}-l`}>{label}</span>{help ? <Hint label={label} text={help} /> : null}</div>
      {cur.length ? <Chips items={cur} label={label} onRemove={(x) => update(e, (doc) => setPath(doc, p, arr(doc, p).filter((y) => y !== x)))} /> : <p className="help">{empty || tr('Chưa có mục nào.')}</p>}
      <div className="free">
        <input type="text" className="tp-mono" list={listId} placeholder={ph || ''} aria-label={tr('Thêm vào {{label}}', { label })} value={text}
          onChange={(ev) => setText(ev.target.value)} onKeyDown={(ev) => { if (ev.key === 'Enter') { ev.preventDefault(); add(); } }} />
        <button type="button" className="tp-btn tp-btn-sm" onClick={add}><Svg name="plus" size={12} />{tr('Thêm')}</button>
        <datalist id={listId}>{(suggest || []).map((s) => <option key={s} value={s} />)}</datalist>
      </div>
      {err ? <p className="err" id={`${id}-e`}>{err}</p> : null}
    </div>
  );
}

/** Mục có thể gập (accordion) của một danh sách: nhãn "Cần sửa"/"Đã đổi", nút "Xóa mục này". */
export function Item({ e, lp, i, title, sub, children, removable = true, hidden }: {
  e: string; lp: string; i: number; title: string; sub?: string; children: React.ReactNode; removable?: boolean; hidden?: boolean;
}) {
  const { open, setOpen, forgetOpen, update, v, draft, base } = useEditor();
  const key = `${e}#${lp}#${i}`, pre = `${lp}.${i}`;
  const errs = v.list.filter((x) => x.e === e && x.p && (x.p === pre || x.p.startsWith(`${pre}.`))).length;
  const changed = !stableEqual(arr(draft[e], lp)[i], arr(base[e], lp)[i]);
  return (
    <details className="item" data-search={`${title} ${sub || ''}`} hidden={hidden} open={open.has(key)} onToggle={(ev) => setOpen(key, (ev.currentTarget as HTMLDetailsElement).open)}>
      <summary>
        <span className="chev"><Svg name="chev" size={14} /></span>
        <span className="item-main"><span className="item-title">{title}</span><span className="item-sub">{sub || ''}</span></span>
        <span className="marks">{errs ? <span className="mark bad">{tr('Cần sửa')}</span> : null}{changed ? <span className="mark chg">{tr('Đã đổi')}</span> : null}</span>
      </summary>
      <div className="item-body">
        {children}
        {removable ? (
          <div className="item-foot">
            <button type="button" className="tp-btn tp-btn-ghost tp-btn-danger tp-btn-sm"
              onClick={() => { update(e, (doc) => setPath(doc, lp, arr(doc, lp).filter((_, j) => j !== i))); forgetOpen(`${e}#${lp}#`); }}>
              <Svg name="x" size={12} /> {tr('Xóa mục này')}
            </button>
          </div>
        ) : null}
      </div>
    </details>
  );
}

export function AddBtn({ e, lp, make, label, disabled, help }: { e: string; lp: string; make: () => unknown; label: string; disabled?: boolean; help?: string }) {
  const { update, setOpen, draft } = useEditor();
  return (
    <div className="add-row">
      <button type="button" className="tp-btn" disabled={disabled}
        onClick={() => { setOpen(`${e}#${lp}#${arr(draft[e], lp).length}`, true); update(e, (doc) => setPath(doc, lp, [...arr(doc, lp), make()])); }}>
        <Svg name="plus" size={14} /> {label}
      </button>
      {help ? <p className="help">{help}</p> : null}
    </div>
  );
}

/** `title` bỏ trống khi mục đã có tiêu đề ở trên (trang Thông tin Template): không đặt thêm một tầng title lặp nghĩa. */
export const Section = ({ title, children }: { title?: string; children: React.ReactNode }) => <section className="sec">{title ? <h2>{title}</h2> : null}{children}</section>;

export function Callout({ kind, children }: { kind: 'info' | 'warn'; children: React.ReactNode }) {
  return <div className={`callout${kind === 'info' ? ' info' : ''}`}><Svg name={kind === 'info' ? 'info' : 'alert'} size={16} /><div className="callout-body"><p>{children}</p></div></div>;
}

export const Grid2 = ({ children }: { children: React.ReactNode }) => <div className="grid2">{children}</div>;
/** Ba ô ngắn (mã, số, lựa chọn) trên một hàng; hẹp thì tự xuống hai rồi một hàng. */
export const Grid3 = ({ children }: { children: React.ReactNode }) => <div className="grid3">{children}</div>;

/** Chọn tài nguyên của một quyền: nhóm theo loại (agent, role, corpus, tool, org). */
function ResSel({ e, p, label }: { e: string; p: string; label: string }) {
  const { draft, model } = useEditor();
  const roles = arr(draft.roles, 'roles').map((r) => r.role_id);
  const corpora = arr(draft.corpora, 'corpora').map((c) => c.corpus_id);
  const tools = arr(draft.tools, 'tools').map((t) => t.tool_id);
  const groups: [string, Opt[]][] = [
    ['Agent', model.agentIds.map((f): Opt => [`agent:${f}`, draft[`agent:${f}`]?.display_name || f])],
    [tr('Vai trò'), roles.map((r): Opt => [`role:${r}`, r])],
    [tr('Kho tri thức'), corpora.map((c): Opt => [`corpus:${c}`, c])],
    [tr('Công cụ'), tools.map((t): Opt => [`tool:${t}`, t])],
    [tr('Tổ chức'), [[`org:${model.orgId}`, model.orgId]]],
  ];
  return <SelBare e={e} p={p} label={label} groups={groups} />;
}

export function PermTable({ e, lp, perms }: { e: string; lp: string; perms: any[] }) {
  const { update } = useEditor();
  if (!perms.length) return <p className="help">{tr('Chưa có quyền nào.')}</p>;
  const actions = Object.keys(ROLE_ACTIONS).map((a): Opt => [a, a]);
  return (
    <div className="scroll-x">
      <table className="table">
        <thead><tr><th scope="col">{tr('Hành động')}</th><th scope="col">{tr('Tài nguyên')}</th><th scope="col"><span className="sr">{tr('Xóa')}</span></th></tr></thead>
        <tbody>
          {perms.map((pm, j) => (
            <tr key={j}>
              <td><SelBare e={e} p={`${lp}.${j}.action`} label={tr('Hành động quyền')} opts={actions} /></td>
              <td><ResSel e={e} p={`${lp}.${j}.resource`} label={tr('Tài nguyên')} /></td>
              <td><button type="button" className="tp-btn tp-btn-ghost tp-btn-danger tp-btn-sm" aria-label={tr('Xóa quyền {{a}}', { a: pm.action })}
                onClick={() => update(e, (doc) => setPath(doc, lp, arr(doc, lp).filter((_, k) => k !== j)))}><Svg name="x" size={12} /></button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const PROP_TYPES = ['string', 'number', 'integer', 'boolean'];

/** Các trường người duyệt thấy của một effect (JSON Schema tập con): thêm/bớt trường, kiểu, bắt buộc, độ dài, giá trị cho phép. */
export function SchemaBlock({ i, schema }: { i: number; schema: any }) {
  const { update, toast, draft } = useEditor();
  const e = 'effects', base = `effects.${i}.payload_schema`;
  const props: Record<string, any> = schema.properties || {};
  const req: string[] = Array.isArray(schema.required) ? schema.required : [];
  const [name, setName] = useState('');
  const toggleReq = (n: string) => update(e, (doc) => {
    const list: string[] = [...arr(doc, `${base}.required`)];
    const at = list.indexOf(n);
    if (at >= 0) list.splice(at, 1); else list.push(n);
    return setPath(doc, `${base}.required`, list);
  });
  const addProp = () => {
    const n = name.trim();
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(n)) { toast(tr('Tên trường chỉ gồm chữ không dấu, số và dấu gạch dưới.')); return; }
    if (getPath(draft[e], `${base}.properties.${n}`) !== undefined) { toast(tr('Trường này đã có.')); return; }
    update(e, (doc) => setPath(doc, `${base}.properties.${n}`, { type: 'string', maxLength: 200 }));
    setName('');
  };
  return (
    <div className="schema">
      <h3 className="schema-h">{tr('Các trường người duyệt thấy')}</h3>
      {Object.keys(props).length ? Object.keys(props).map((n) => {
        const pp = props[n] || {}, pb = `${base}.properties.${n}`;
        const types: Opt[] = [...PROP_TYPES, ...(pp.type && !PROP_TYPES.includes(pp.type) ? [pp.type] : [])].map((t): Opt => [t, t]);
        return (
          <div className="prop" key={n}>
            <div className="prop-head"><span className="tp-mono prop-name">{n}</span>
              <button type="button" className="tp-btn tp-btn-ghost tp-btn-danger tp-btn-sm" onClick={() => update(e, (doc) => {
                const next = delPath(doc, `${base}.properties.${n}`);
                return setPath(next, `${base}.required`, arr(next, `${base}.required`).filter((x) => x !== n));
              })}><Svg name="x" size={12} />{tr('Bỏ trường')}</button></div>
            <div className="grid2">
              <Sel e={e} p={`${pb}.type`} label={tr('Kiểu dữ liệu')} opts={types} />
              <Sw e={e} p={`${pb}.__required`} label={tr('Bắt buộc điền')} on={req.includes(n)} onToggle={() => toggleReq(n)} />
            </div>
            {pp.type === 'string' || pp.maxLength != null ? <Txt e={e} p={`${pb}.maxLength`} label={tr('Độ dài tối đa')} type="number" min={1} step={1} /> : null}
            <FreeList e={e} p={`${pb}.enum`} label={tr('Giá trị cho phép')} ph={tr('Nhập giá trị rồi bấm Thêm')} empty={tr('Không giới hạn giá trị.')} />
          </div>
        );
      }) : <p className="help">{tr('Chưa có trường nào.')}</p>}
      <div className="add-prop">
        <label className="field-label" htmlFor={`np-${i}`}>{tr('Tên trường mới')}</label>
        <div className="free">
          <input id={`np-${i}`} className="tp-mono" placeholder={tr('ví dụ: ghi_chu')} value={name} onChange={(ev) => setName(ev.target.value)}
            onKeyDown={(ev) => { if (ev.key === 'Enter') { ev.preventDefault(); addProp(); } }} />
          <button type="button" className="tp-btn tp-btn-sm" onClick={addProp}><Svg name="plus" size={12} />{tr('Thêm trường')}</button>
        </div>
      </div>
    </div>
  );
}
