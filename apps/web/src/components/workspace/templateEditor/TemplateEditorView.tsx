/* eslint-disable @typescript-eslint/no-explicit-any */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import yaml from 'js-yaml';
import {
  asApiError,
  ApiError, getAgentCreationOptions, getTemplateConfig, listAdminTemplateVersions, saveTemplateConfig, setAgentStatus,
  type AdminTemplateVersionView, type AgentCreationOptions, type AgentLifecycleReceipt, type SaveTemplateConfigCommand,
  type TemplateConfigView,
} from '../../../api/client';
import { CaiMascot } from '../../common/CaiMascot';
import { Modal } from '../../common/Modal';
import { agentMascotColor } from '../../../lib/agentMascotColor';
import type { CaiMascotColor } from '../../../lib/caiMascotSprite';
import { AgentCreateForm, hasAgentDraft } from '../AgentCreateForm';
import { ROLE_ACTIONS } from '../roleActions';
import { EMPTY_STAT, useAgentStats } from '../agentStats';
import { AgentImpactCard, AgentStatRow } from './TemplateStats';
import {
  arr, changeList, clone, isDirty, labelOf, modelFrom, patchOf, shown, validate, type ApiContent, type Docs, type Model,
} from './docs';
import { FormFor } from './forms';
import { Ctx, Svg, type EditorContext } from './ui';
import { setTemplateEditorLang, tr } from './i18n';
import './templateEditor.css';
import './versions.css';

const TITLES: Record<string, string> = {
  template: 'Thông tin Template', 'agents-md': 'Quy ước chung (AGENTS.md)', corpora: 'Kho tri thức', tools: 'Công cụ', effects: 'Hành động cần duyệt',
  roles: 'Vai trò và quyền', rooms: 'Phòng chat', rules: 'Quy tắc hội thoại', triggers: 'Lịch chạy tự động', people: 'Người dùng và người giám sát',
};
/** Mỗi thực thể danh sách tự mở mục đầu tiên khi chọn (như mock). */
const LIST_OF: Record<string, string> = { corpora: 'corpora', tools: 'tools', effects: 'effects', roles: 'roles', rooms: 'rooms', triggers: 'triggers', people: 'people' };
const ACTIONS = Object.keys(ROLE_ACTIONS);


/** Đường dẫn file mà bản nháp sẽ được ghi về (để người dùng thấy file nào đang sửa). */
function fileOf(id: string, templateId: string): string {
  const root = `templates/${templateId}/`;
  if (id === 'agents-md') return `${root}AGENTS.md`;
  if (id === 'people') return tr('Người của tổ chức — lưu trong cơ sở dữ liệu theo từng phiên bản');
  if (id.startsWith('agent:')) return `${root}agents/${id.slice(6)}.yaml`;
  if (id.startsWith('skill:')) return `${root}skills/${id.slice(6)}/SKILL.md`;
  return `${root}${id}.yaml`;
}

function yamlText(id: string, docs: Docs): string {
  const dump = (value: unknown) => yaml.dump(value, { lineWidth: -1, noRefs: true });
  if (id === 'agents-md') return docs[id].text ?? '';
  if (id.startsWith('skill:')) return `---\n${dump(docs[id].front)}---\n${docs[id].body ?? ''}`;
  return dump(docs[id]);
}

type Load = { state: 'loading' } | { state: 'forbidden' } | { state: 'error'; error: ApiError } | { state: 'ready'; view: TemplateConfigView };

/**
 * Màn Cấu hình Template (Spec 061): một mục riêng ở thanh bên trái, giao diện theo file mock `index.html` — cột trái là các
 * file của Template theo nhóm, giữa là biểu mẫu (hoặc YAML), phải là thay đổi chưa lưu, ghi chú bắt buộc, nút lưu và lịch sử.
 * Mỗi lần lưu tạo một Template version mới; chỉ người có `role.manage` mở được (server trả 403 cho người khác).
 */
/** Ô gõ tên agent để xác nhận (tắt/xóa): chặn dán, kéo thả chữ vào, cắt/chép và menu chuột phải — người dùng phải tự gõ từng ký tự. */
const blockClipboard = (event: React.SyntheticEvent) => event.preventDefault();
// Mục menu trái chỉ có tooltip khi nhãn bị cắt (hoặc đã rút gọn so với tên đầy đủ); không lặp lại chữ đang hiện.
function truncatedTitle(button: HTMLElement, full: string) {
  const label = button.querySelector<HTMLElement>('.nav-label');
  if (label && label.scrollWidth > label.clientWidth) button.title = full;
  else if (label?.textContent === full) button.removeAttribute('title');
}
const noClipboardProps = {
  onPaste: blockClipboard, onCopy: blockClipboard, onCut: blockClipboard, onDrop: blockClipboard, onContextMenu: blockClipboard,
};

export function TemplateEditorView({ devUser }: { devUser: string }) {
  const { i18n } = useTranslation();
  setTemplateEditorLang(i18n.language);
  const [load, setLoad] = useState<Load>({ state: 'loading' });
  // Số liệu 24 giờ theo agent (Spec 062); người không có `admin.view` thì lỗi 403 và phần số liệu tự ẩn.
  const agentStats = useAgentStats(devUser);
  // Cột mục cấu hình bên trái đóng/mở được để form rộng hơn; nhớ lựa chọn trong trình duyệt (không có thì mặc định mở).
  const [navOpen, setNavOpen] = useState(() => {
    try { return window.localStorage.getItem('cai.template.navOpen') !== '0'; } catch { return true; }
  });
  const toggleNav = () => setNavOpen((open) => {
    try { window.localStorage.setItem('cai.template.navOpen', open ? '0' : '1'); } catch { /* trình duyệt chặn lưu: bỏ qua */ }
    return !open;
  });
  // Lịch sử version (dropdown ở thanh trên): tải khi mở, làm mới sau mỗi lần lưu.
  const [versions, setVersions] = useState<AdminTemplateVersionView[] | null>(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versionsError, setVersionsError] = useState(false);
  // Version cũ đang được nạp vào bản nháp (chưa lưu); lưu lại sẽ tạo version mới với nội dung đó.
  const [restoredFrom, setRestoredFrom] = useState<number | null>(null);
  // Agent đã tạo mặc định bị khóa (chỉ xem) để admin không sửa nhầm; bấm "Chỉnh sửa agent" mới mở khóa, một agent một lúc.
  const [editingAgent, setEditingAgent] = useState<string | null>(null);
  // Thêm/tắt agent (Spec 014): mỗi thao tác tạo Template version mới nên chỉ làm khi không có thay đổi chưa lưu.
  const [creationOptions, setCreationOptions] = useState<AgentCreationOptions | null>(null);
  const [creating, setCreating] = useState(false);
  const [lifecycleBusy, setLifecycleBusy] = useState(false);
  const [lifecycleError, setLifecycleError] = useState<ApiError | null>(null);
  const [confirmDisable, setConfirmDisable] = useState(false);
  const [confirmName, setConfirmName] = useState('');
  // Xóa agent (bản mẫu, chưa có chức năng): 'confirm' = hỏi gõ tên, 'blocked' = báo tính năng đang tắt.
  const [deleteStep, setDeleteStep] = useState<'confirm' | 'blocked' | null>(null);
  const versionsRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!versionsOpen || versions !== null) return;
    setVersionsError(false);
    listAdminTemplateVersions({ devUser })
      .then((page) => setVersions(page.items))
      .catch(() => { setVersionsError(true); setVersions([]); });
  }, [versionsOpen, versions, devUser]);
  useEffect(() => {
    if (!versionsOpen) return undefined;
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent ? event.key === 'Escape' : !versionsRef.current?.contains(event.target as Node)) setVersionsOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close); };
  }, [versionsOpen]);
  const [model, setModel] = useState<Model | null>(null);
  const [base, setBase] = useState<Docs>({});
  const [draft, setDraft] = useState<Docs>({});
  const [sel, setSel] = useState('template');
  const [tab, setTab] = useState<'form' | 'yaml'>('form');
  const [open, setOpenSet] = useState<Set<string>>(new Set());
  const [note, setNote] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<ApiError | null>(null);
  const [history, setHistory] = useState<{ v: number; note: string; n: number; at: string }[]>([]);
  const [toastText, setToastText] = useState('');
  const [toastShown, setToastShown] = useState(false);
  const toastTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const editorRef = useRef<HTMLDivElement>(null);

  const toast = useCallback((message: string) => {
    setToastText(message);
    setToastShown(true);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToastShown(false), 3200);
  }, []);
  useEffect(() => () => clearTimeout(toastTimer.current), []);

  const fetchView = useCallback(async () => {
    setLoad({ state: 'loading' });
    try {
      const view = await getTemplateConfig({ devUser });
      const next = modelFrom(view.content as unknown as ApiContent, {
        templateId: view.template_id, orgId: view.org_id, modelRefs: view.options.model_refs, builtinTools: view.options.builtin_tools,
      });
      setModel(next);
      setBase(next.docs);
      setDraft(clone(next.docs));
      setSel((cur) => (cur in next.docs ? cur : 'template'));
      setLoad({ state: 'ready', view });
    } catch (cause) {
      const error = asApiError(cause);
      setLoad(error.kind === 'forbidden' ? { state: 'forbidden' } : { state: 'error', error });
    }
  }, [devUser]);
  useEffect(() => { void fetchView(); }, [fetchView]);

  const ready = load.state === 'ready' && model !== null;
  const version = load.state === 'ready' ? load.view.template_version : 0;
  const ids = useMemo(() => (model ? Object.keys(model.docs) : []), [model]);
  const v = useMemo(() => (model ? validate(model, base, draft, ACTIONS) : { map: new Map<string, string>(), list: [] }), [model, base, draft]);
  const changes = useMemo(() => (model ? changeList(ids, base, draft) : []), [model, ids, base, draft]);

  const update = useCallback((entity: string, fn: (doc: any) => any) => {
    setSaveError(null);
    setDraft((prev) => ({ ...prev, [entity]: fn(prev[entity]) }));
  }, []);
  const setOpen = useCallback((key: string, isOpen: boolean) => {
    setOpenSet((prev) => {
      if (prev.has(key) === isOpen) return prev;
      const next = new Set(prev);
      if (isOpen) next.add(key); else next.delete(key);
      return next;
    });
  }, []);
  const forgetOpen = useCallback((prefix: string) => setOpenSet((prev) => new Set([...prev].filter((k) => !k.startsWith(prefix)))), []);

  const titleOf = (id: string) => {
    if (id.startsWith('agent:')) return draft[id]?.display_name || id.slice(6);
    if (id.startsWith('skill:')) return draft[id]?.front?.name || id.slice(6);
    return tr(TITLES[id] || id);
  };

  // Nhãn ở menu trái: bỏ phần chú thích trong ngoặc ở cuối tên skill, ví dụ "Chỉ số hạ tầng sạc (tính trong sandbox)" → "Chỉ số hạ tầng sạc".
  // Tên đầy đủ vẫn nằm ở tiêu đề trang và tooltip.
  const navLabel = (id: string) => {
    const title = titleOf(id);
    return id.startsWith('skill:') ? title.replace(/\s*\([^()]*\)\s*$/, '') || title : title;
  };

  const select = (id: string) => {
    setCreating(false); // form tạo agent tự lưu nháp nên rời đi không mất
    // Rời agent đang mở khóa thì khóa lại, trừ khi còn thay đổi chưa lưu (khóa lại sẽ che mất chúng).
    if (editingAgent && editingAgent !== id && !isDirty(base, draft, editingAgent)) setEditingAgent(null);
    setSel(id);
    setTab('form');
    setConfirm(false);
    const lp = LIST_OF[id];
    if (lp && draft[id] && ((draft[id][lp] as unknown[]) || []).length) setOpen(`${id}#${lp}#0`, true);
    editorRef.current?.scrollTo?.(0, 0);
  };

  const dirtyCount = changes.length;
  const errCount = v.list.length;
  const noteOk = note.trim().length > 0;
  const canSave = ready && dirtyCount > 0 && errCount === 0 && noteOk && !saving;
  const reason = !dirtyCount ? tr('Chưa có thay đổi để lưu.') : errCount ? tr('Còn {{n}} lỗi cần sửa trước khi lưu.', { n: errCount }) : !noteOk ? tr('Nhập ghi chú thay đổi để lưu.') : '';

  const restoreVersion = async (target: number) => {
    setVersionsOpen(false);
    try {
      const old = await getTemplateConfig({ devUser, version: target });
      const next = modelFrom(old.content as unknown as ApiContent, {
        templateId: old.template_id, orgId: old.org_id, modelRefs: old.options.model_refs, builtinTools: old.options.builtin_tools,
      });
      setDraft(clone(next.docs));
      setRestoredFrom(target);
      setNote(tr('Khôi phục nội dung v{{v}}', { v: target }));
      setSaveError(null);
      toast(tr('Đã nạp nội dung v{{v}} vào bản nháp. Kiểm tra rồi lưu để áp dụng.', { v: target }));
    } catch (cause) {
      setSaveError(asApiError(cause));
    }
  };

  const openCreate = async () => {
    setLifecycleError(null);
    try {
      setCreationOptions(await getAgentCreationOptions({ devUser }));
      setCreating(true);
    } catch (cause) {
      setLifecycleError(asApiError(cause));
    }
  };

  const agentCreated = async (receipt: AgentLifecycleReceipt) => {
    setCreating(false);
    setVersions(null);
    toast(tr('Đã thêm agent {{id}} (v{{v}}).', { id: receipt.agent_id, v: receipt.template_version }));
    await fetchView();
    select(`agent:${receipt.agent_id}`);
  };

  const toggleAgent = async () => {
    const id = sel.slice('agent:'.length);
    const disabled = !!draft[sel]?.disabled;
    setLifecycleBusy(true);
    setLifecycleError(null);
    try {
      const receipt = await setAgentStatus(id, { expected_template_version: version, disabled: !disabled }, { devUser });
      setConfirmDisable(false);
      setVersions(null);
      toast(tr(disabled ? 'Đã bật lại agent {{id}} (v{{v}}).' : 'Đã tắt agent {{id}} (v{{v}}).', { id, v: receipt.template_version }));
      await fetchView();
    } catch (cause) {
      setLifecycleError(asApiError(cause));
    } finally {
      setLifecycleBusy(false);
    }
  };

  const save = async () => {
    if (!model || !canSave) return;
    setSaving(true);
    setSaveError(null);
    try {
      const patch = patchOf(model, base, draft);
      const receipt = await saveTemplateConfig({ expected_template_version: version, note: note.trim(), ...patch } as SaveTemplateConfigCommand, { devUser });
      setHistory((h) => [{ v: receipt.template_version, note: note.trim(), n: dirtyCount, at: new Date().toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' }) }, ...h]);
      setNote('');
      setConfirm(false);
      setRestoredFrom(null);
      setEditingAgent(null);
      setVersions(null);
      toast(tr('Đã lưu thành v{{v}}.', { v: receipt.template_version }));
      await fetchView();
    } catch (cause) {
      setSaveError(asApiError(cause));
    } finally {
      setSaving(false);
    }
  };
  const discard = () => { setDraft(clone(base)); setRestoredFrom(null); setEditingAgent(null); setNote(''); setConfirm(false); setSaveError(null); toast(tr('Đã hủy thay đổi chưa lưu.')); };

  const copyYaml = () => {
    const text = yamlText(sel, draft);
    if (navigator.clipboard?.writeText) navigator.clipboard.writeText(text).then(() => toast(tr('Đã chép nội dung file.')), () => toast(tr('Trình duyệt chặn sao chép. Hãy chọn nội dung rồi bấm Ctrl+C.')));
    else toast(tr('Trình duyệt chặn sao chép. Hãy chọn nội dung rồi bấm Ctrl+C.'));
  };

  if (load.state === 'loading' && !ready) return <div className="tpl"><div className="editor" aria-busy="true"><div className="state" role="status">{tr('Đang đọc cấu hình Template…')}</div></div></div>;
  if (load.state === 'forbidden') {
    return (
      <div className="tpl"><div className="editor"><div className="state" role="alert">
        <p className="state-title">{tr('Bạn không có quyền sửa cấu hình Template')}</p>
        <p className="help">{tr('Cần quyền quản lý vai trò và người của tổ chức (role.manage). Liên hệ quản trị viên của tổ chức.')}</p>
      </div></div></div>
    );
  }
  if (load.state === 'error') {
    return (
      <div className="tpl"><div className="editor"><div className="state" role="alert">
        <p className="state-title">{tr('Không đọc được cấu hình Template')}</p>
        <p className="help">{load.error.message || tr('Thử lại sau ít phút.')}</p>
        <p><button type="button" className="tp-btn tp-btn-primary" onClick={() => void fetchView()}><Svg name="retry" size={14} />{tr('Thử lại')}</button></p>
      </div></div></div>
    );
  }
  if (!ready || !model) return null;

  const groups: { title: string; ids: string[] }[] = [
    { title: 'Template', ids: ['template', 'agents-md'] },
    { title: tr('Người dùng'), ids: ['people'] },
    // Chỉ sắp thứ tự hiển thị theo tên (A01 → A05); thứ tự trong template.yaml giữ nguyên.
    { title: 'Agent', ids: model.agentIds.map((f) => `agent:${f}`)
      .sort((a, b) => titleOf(a).localeCompare(titleOf(b), undefined, { numeric: true })) },
    { title: tr('Tri thức và công cụ'), ids: ['corpora', 'tools'] },
    { title: tr('Hành động và quyền'), ids: ['effects', 'roles'] },
    { title: tr('Phòng, quy tắc, lịch'), ids: ['rooms', 'rules', 'triggers'] },
    ...(model.skillIds.length ? [{ title: tr('Kỹ năng'), ids: model.skillIds.map((f) => `skill:${f}`) }] : []),
  ];
  const ctx: EditorContext = { model, base, draft, v, open, setOpen, forgetOpen, update, toast, devUser };
  const statusClass = errCount ? 'bad' : dirtyCount ? 'warn' : 'ok';
  const statusText = errCount ? tr('{{n}} lỗi cần sửa', { n: errCount }) : dirtyCount ? tr('{{n}} thay đổi chưa lưu', { n: dirtyCount }) : tr('Không có thay đổi so với v{{v}}', { v: version });
  const grouped = new Map<string, typeof changes>();
  changes.forEach((c) => grouped.set(c.e, [...(grouped.get(c.e) || []), c]));

  return (
    <Ctx.Provider value={ctx}>
      <div className="tpl">
        <header className="tp-topbar">
          <div className="tb-left">
            <button type="button" className="tp-btn tp-btn-sm tp-nav-toggle" aria-expanded={navOpen} aria-controls="tp-nav" onClick={toggleNav}
              aria-label={navOpen ? tr('Ẩn danh sách mục') : tr('Hiện danh sách mục')} title={navOpen ? tr('Ẩn danh sách mục') : tr('Hiện danh sách mục')}>
              <span aria-hidden="true">{navOpen ? '«' : '»'}</span>
            </button>
            <strong className="tb-title">{String(draft.template?.name || 'Template')}</strong>
          </div>
          <div className="tb-right" aria-live="polite">
            {errCount || dirtyCount ? <span className={`tp-status ${statusClass}`}>{statusText}</span> : null}
          </div>
        </header>
        <div className={`layout${navOpen ? '' : ' nav-collapsed'}`}>
          {navOpen ? <nav className="tp-nav" id="tp-nav" aria-label={tr('Các mục cấu hình')}>
            {groups.map((g) => (
              <div className="nav-group" key={g.title}>
                <p className="nav-group-title">{g.title}</p>
                {g.ids.map((id) => {
                  const bad = v.list.some((x) => x.e === id), dirty = isDirty(base, draft, id);
                  return (
                    <button type="button" key={id} className="tp-nav-item" title={navLabel(id) !== titleOf(id) ? titleOf(id) : undefined} onMouseEnter={(ev) => truncatedTitle(ev.currentTarget, titleOf(id))} aria-current={sel === id ? 'true' : undefined} onClick={() => select(id)}>
                      <span className="nav-label">{navLabel(id)}</span>
                      {bad ? <><span className="tp-dot bad" aria-hidden="true" /><span className="sr">{tr('có lỗi')}</span></> : null}
                      {dirty ? <><span className="tp-dot" aria-hidden="true" /><span className="sr">{tr('có thay đổi')}</span></> : null}
                    </button>
                  );
                })}
                {g.title === 'Agent' ? (
                  <button type="button" className="tp-nav-item tp-nav-add" onClick={() => void openCreate()}
                    disabled={dirtyCount > 0} title={dirtyCount > 0 ? tr('Lưu hoặc hủy thay đổi trước khi thêm agent.') : undefined}>
                    + {tr('Thêm agent')}{hasAgentDraft(`${devUser}:${model.templateId}`) ? ` · ${tr('bản nháp')}` : ''}
                  </button>
                ) : null}
              </div>
            ))}
          </nav> : null}

          {creating && creationOptions ? (
            <div className="editor editor-form" ref={editorRef} role="region" aria-label={tr('Thêm agent')}>
              <AgentCreateForm devUser={devUser} options={creationOptions} draftKey={`${devUser}:${model.templateId}`}
                onCreated={(receipt) => void agentCreated(receipt)} onCancel={() => setCreating(false)} />
            </div>
          ) : (
          <div className="editor" ref={editorRef} role="region" aria-label={titleOf(sel)}>
            {restoredFrom !== null ? (
              <p className="callout info tp-restore-note" role="status">
                {tr('Đang xem nội dung v{{v}} trong bản nháp. Lưu để áp dụng thành v{{next}}; các thay đổi được liệt kê ở cột phải.', { v: restoredFrom, next: version + 1 })}
              </p>
            ) : null}
            <header className="ehead">
              {/* Agent: mascot đại diện (cùng màu với sidebar/sơ đồ) đứng bên trái tên và đường dẫn file. */}
              <div style={sel.startsWith('agent:') ? { display: 'flex', alignItems: 'center', gap: 14 } : undefined}>
                {sel.startsWith('agent:') ? (
                  <CaiMascot color={(draft[sel]?.mascot_color as CaiMascotColor | undefined) ?? agentMascotColor(sel.slice('agent:'.length))} scale={6}
                    className="h-[42px] w-[60px] flex-none" />
                ) : null}
                <div style={{ minWidth: 0, display: 'grid', gap: 6 }}>
                  <h2>{titleOf(sel)}</h2>
                  <p className="file tp-mono">{fileOf(sel, model.templateId)}</p>
                </div>
              </div>
              {sel.startsWith('agent:') ? (
                <div className="tp-lifecycle">
                  <span className={`tp-pixel-badge ${draft[sel]?.disabled ? 'off' : 'ok'}`}>{draft[sel]?.disabled ? tr('Đang tắt') : tr('Đang hoạt động')}</span>
                  {editingAgent === sel ? (
                    <button type="button" className="tp-btn tp-btn-sm" disabled={isDirty(base, draft, sel)}
                      title={isDirty(base, draft, sel) ? tr('Lưu hoặc hủy thay đổi trước khi khóa lại.') : undefined}
                      onClick={() => setEditingAgent(null)}>{tr('Khóa lại')}</button>
                  ) : (
                    <>
                      <span className="tp-pixel-badge warn">{tr('Đang khóa')}</span>
                      <button type="button" className="tp-btn tp-btn-sm tp-btn-primary" onClick={() => setEditingAgent(sel)}>{tr('Chỉnh sửa agent')}</button>
                    </>
                  )}
                </div>
              ) : null}
              {sel.startsWith('agent:') && !agentStats.loading && !agentStats.failed ? (
                <AgentStatRow locale={i18n.language} stat={agentStats.byAgent[sel.slice(6)] ?? EMPTY_STAT(sel.slice(6))} />
              ) : null}
              <div className="tp-tabs" role="tablist" aria-label={tr('Chế độ xem')}>
                <button type="button" role="tab" className="tp-tab" id="tab-form" aria-selected={tab === 'form'} aria-controls="panel" onClick={() => setTab('form')}>{tr('Biểu mẫu')}</button>
                <button type="button" role="tab" className="tp-tab" id="tab-yaml" aria-selected={tab === 'yaml'} aria-controls="panel" onClick={() => setTab('yaml')}>{tr('YAML (nâng cao)')}</button>
              </div>
            </header>
            <div role="tabpanel" id="panel" aria-labelledby={`tab-${tab}`} className="tp-panel">
              {tab === 'yaml' ? (
                <section className="sec">
                  <h2>{tr('Nội dung file')}</h2>
                  <p className="help">{tr('Đây là bản nháp hiện tại, chưa lưu, ở dạng file sẽ được ghi khi lưu phiên bản mới.')}</p>
                  <div className="yaml-wrap">
                    <div className="yaml-bar"><button type="button" className="tp-btn tp-btn-sm" onClick={copyYaml}><Svg name="copy" size={12} />{tr('Chép nội dung')}</button></div>
                    <pre className="code" tabIndex={0} id="yaml-pre" aria-label={tr('Nội dung file')}>{yamlText(sel, draft)}</pre>
                  </div>
                </section>
              ) : sel.startsWith('agent:') && editingAgent !== sel ? (
                <>
                  <p className="callout info" role="note">{tr('Agent đã tạo đang được khóa để tránh sửa nhầm. Bấm “Chỉnh sửa agent” để mở khóa.')}</p>
                  <fieldset disabled aria-label={tr('Nội dung agent (đang khóa)')} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}><FormFor id={sel} /></fieldset>
                </>
              ) : <FormFor id={sel} />}
              {sel.startsWith('agent:') && tab === 'form' ? (
                <section className="tp-danger" aria-label={tr('Vùng nguy hiểm')}>
                  <h2>{tr('Vùng nguy hiểm')}</h2>
                  <div className="tp-danger-box">
                    <div className="tp-danger-row">
                      <div>
                        <strong>{draft[sel]?.disabled ? tr('Bật lại agent này') : tr('Tắt agent này')}</strong>
                        <p>{draft[sel]?.disabled ? tr('Agent sẽ nhận việc mới trở lại.') : tr('Agent sẽ không nhận việc mới; lịch sử được giữ.')}
                          {dirtyCount > 0 ? ` ${tr('Lưu hoặc hủy thay đổi trước khi tắt/bật agent.')}` : ''}</p>
                      </div>
                      {draft[sel]?.disabled ? (
                        <button type="button" className="tp-btn" disabled={dirtyCount > 0 || lifecycleBusy} onClick={() => void toggleAgent()}>{tr('Bật lại agent')}</button>
                      ) : (
                        <button type="button" className="tp-btn tp-btn-danger" disabled={dirtyCount > 0 || lifecycleBusy}
                          onClick={() => { setConfirmName(''); setLifecycleError(null); setConfirmDisable(true); }}>{tr('Tắt agent')}</button>
                      )}
                    </div>
                    {lifecycleError && !confirmDisable ? <p className="err" role="alert">{lifecycleError.message}</p> : null}
                    {/* Nút xóa chỉ là bản mẫu: hỏi gõ tên rồi báo tính năng đang bị hệ thống tắt, không gọi API, không xóa gì. */}
                    <div className="tp-danger-row tp-danger-row-sep">
                      <div>
                        <strong>{tr('Xóa agent này')}</strong>
                        <p>{tr('Xóa vĩnh viễn agent khỏi Template. Không thể hoàn tác.')}</p>
                      </div>
                      <button type="button" className="tp-btn tp-btn-danger" onClick={() => { setConfirmName(''); setDeleteStep('confirm'); }}>{tr('Xóa agent')}</button>
                    </div>
                  </div>
                </section>
              ) : null}
            </div>
          </div>
          )}
          <aside className="changes" aria-label={tr('Thay đổi chưa lưu')}>
            <div className="chg-head"><h2>{tr('Thay đổi chưa lưu')}</h2><span className="count">{dirtyCount ? tr('{{n}} thay đổi', { n: dirtyCount }) : ''}</span></div>
            <div>
              {errCount ? (
                <div className="issues"><h3>{tr('Cần sửa trước khi lưu ({{n}})', { n: errCount })}</h3>
                  <ul className="issue-list">
                    {v.list.slice(0, 30).map((x, i) => (
                      <li key={i}><button type="button" className="issue" onClick={() => select(x.e)}>
                        <span className="issue-where">{titleOf(x.e)}</span><span className="issue-msg">{x.msg}</span></button></li>
                    ))}
                  </ul></div>
              ) : null}
              {!dirtyCount ? <div className="empty-box">{tr('Chưa có thay đổi. Sửa một trường ở giữa màn hình để bắt đầu.')}</div> : [...grouped].map(([e, rows]) => (
                <div className="chg-group" key={e}><h3>{titleOf(e)}</h3>
                  {rows.slice(0, 40).map((r, i) => (
                    <div className="chg-row" key={i}><span className="chg-label">{labelOf(r.p)}</span><span className="old">{shown(r.before)}</span><span className="new">{shown(r.after)}</span></div>
                  ))}
                  {rows.length > 40 ? <p className="help">{tr('Và {{n}} thay đổi khác.', { n: rows.length - 40 })}</p> : null}
                </div>
              ))}
            </div>
            <div className="save-box">
              <label className="field-label" htmlFor="note">{tr('Ghi chú thay đổi (bắt buộc)')}</label>
              <textarea id="note" rows={3} maxLength={500} value={note} aria-describedby="note-h" onChange={(ev) => setNote(ev.target.value)} />
              <p className="help" id="note-h">{tr('Ghi rõ vì sao đổi để người xem lịch sử hiểu sau này.')}</p>
              <div>
                {confirm ? (
                  <>
                    <p className="confirm">{tr('Hủy {{n}} thay đổi chưa lưu? Không hoàn tác được.', { n: dirtyCount })}</p>
                    <div className="row-btns"><button type="button" className="tp-btn tp-btn-danger" onClick={discard}>{tr('Hủy thay đổi')}</button><button type="button" className="tp-btn" onClick={() => setConfirm(false)}>{tr('Giữ lại')}</button></div>
                  </>
                ) : (
                  <>
                    <div className="row-btns">
                      <button type="button" className="tp-btn tp-btn-primary" disabled={!canSave} aria-describedby="save-reason" onClick={() => void save()}>
                        {saving ? tr('Đang lưu…') : tr('Lưu thành v{{v}}', { v: version + 1 })}
                      </button>
                      <button type="button" className="tp-btn tp-btn-ghost" disabled={!dirtyCount || saving} onClick={() => setConfirm(true)}>{tr('Hủy thay đổi')}</button>
                    </div>
                    <p className="help" id="save-reason">{reason}</p>
                  </>
                )}
              </div>
              {saveError ? (
                <div className="issues" role="alert"><h3>{tr('Không lưu được')}</h3>
                  <p className="issue-msg">{saveError.message}</p>
                  {saveError.kind === 'conflict' ? <button type="button" className="tp-btn tp-btn-sm" onClick={() => { setSaveError(null); void fetchView(); }}>{tr('Tải bản mới nhất (bỏ thay đổi của tôi)')}</button> : null}
                </div>
              ) : null}
            </div>
            {sel.startsWith('agent:') && !agentStats.loading && !agentStats.failed ? (
              <AgentImpactCard agentId={sel.slice(6)} stat={agentStats.byAgent[sel.slice(6)] ?? EMPTY_STAT(sel.slice(6))} />
            ) : null}
            {history.length ? (
              <div>
                <h3 className="hist-h">{tr('Đã lưu trong phiên này')}</h3>
                <ol className="hist">{history.map((h) => <li key={h.v}><span className="tp-mono">v{h.v}</span> {h.note}<span className="muted"> · {tr('{{n}} thay đổi', { n: h.n })} · {h.at}</span></li>)}</ol>
              </div>
            ) : null}
            <div className="tp-versions" ref={versionsRef}>
              <button type="button" className="tp-btn tp-version-btn" aria-expanded={versionsOpen}
                onClick={() => setVersionsOpen((open) => !open)}>
                {tr('Lịch sử chỉnh sửa')} <span className="muted">{tr('v{{v}} đang áp dụng', { v: version })}</span> <span aria-hidden="true">{versionsOpen ? '▴' : '▾'}</span>
              </button>
              {versionsOpen ? (
                <div className="dd-panel tp-version-panel" role="list" aria-label={tr('Lịch sử chỉnh sửa')}>
                  {versions === null ? <p className="help">{tr('Đang tải lịch sử version…')}</p> : null}
                  {versionsError ? <p className="err">{tr('Không tải được lịch sử version.')}</p> : null}
                  {versions && !versions.length && !versionsError ? <p className="help">{tr('Chưa có version nào.')}</p> : null}
                  {(versions ?? []).map((item) => (
                    <div role="listitem" key={item.version}>
                    <button type="button" className="tp-version-row" disabled={item.current}
                      aria-label={tr('Nạp nội dung v{{v}}', { v: item.version })} onClick={() => void restoreVersion(item.version)}>
                      <div className="tp-version-head">
                        <span className="tp-mono">v{item.version}</span>
                        {item.current ? <span className="badge green">{tr('hiện tại')}</span> : null}
                        <span className="tp-version-meta">{new Date(item.created_at).toLocaleString(i18n.language === 'en' ? 'en-GB' : 'vi-VN')} · {item.created_by}</span>
                      </div>
                      <div className="tp-version-note">{item.note || tr('(không có ghi chú)')}</div>
                    </button>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          </aside>
        </div>
        {confirmDisable && sel.startsWith('agent:') ? (() => {
          const agentName = String(draft[sel]?.display_name || sel.slice('agent:'.length));
          const matches = confirmName === agentName;
          return (
            <Modal isOpen onClose={() => { if (!lifecycleBusy) setConfirmDisable(false); }} size="md" title={tr('Tắt agent {{name}}?', { name: agentName })}
              footer={<>
                <button type="button" className="btn ghost" disabled={lifecycleBusy} onClick={() => setConfirmDisable(false)}>{tr('Hủy')}</button>
                <button type="button" className="btn primary" style={{ background: 'var(--red)', borderColor: 'var(--red)', color: '#fff' }}
                  disabled={!matches || lifecycleBusy} onClick={() => void toggleAgent()}>{tr('Tôi hiểu, tắt agent này')}</button>
              </>}>
              <div className="space-y-3 text-sm">
                <p>{tr('Agent sẽ không nhận request hay lịch chạy mới và bị ẩn khỏi danh sách giao việc. Lịch sử được giữ; bật lại được sau.')}</p>
                <label className="block space-y-1">
                  <span>{tr('Gõ đúng tên agent để xác nhận:')} <strong className="select-none" onCopy={blockClipboard} onCut={blockClipboard} onContextMenu={blockClipboard}>{agentName}</strong></span>
                  <input className="w-full rounded-lg border border-[var(--input)] bg-[var(--background)] px-3 py-2 text-sm" autoFocus autoComplete="off" {...noClipboardProps}
                    spellCheck={false} aria-label={tr('Tên agent để xác nhận')} value={confirmName} onChange={(ev) => setConfirmName(ev.target.value)} />
                </label>
                {lifecycleError ? <p role="alert" className="text-[var(--red)]">{lifecycleError.message}</p> : null}
              </div>
            </Modal>
          );
        })() : null}
        {deleteStep && sel.startsWith('agent:') ? (() => {
          const agentName = String(draft[sel]?.display_name || sel.slice('agent:'.length));
          if (deleteStep === 'blocked') {
            return (
              <Modal isOpen onClose={() => setDeleteStep(null)} size="md" title={tr('Chưa thể xóa agent')}
                footer={<button type="button" className="btn primary" autoFocus onClick={() => setDeleteStep(null)}>{tr('Đã hiểu')}</button>}>
                <div className="space-y-2 text-sm" role="alert">
                  <p>{tr('Tính năng xóa agent hiện đang bị hệ thống tắt.')}</p>
                  <p className="text-[var(--muted-foreground)]">{tr('Không có gì bị xóa: agent {{name}} vẫn nguyên vẹn. Nếu cần ngừng dùng agent, hãy dùng “Tắt agent”.', { name: agentName })}</p>
                </div>
              </Modal>
            );
          }
          return (
            <Modal isOpen onClose={() => setDeleteStep(null)} size="md" title={tr('Xóa agent {{name}}?', { name: agentName })}
              footer={<>
                <button type="button" className="btn ghost" onClick={() => setDeleteStep(null)}>{tr('Hủy')}</button>
                <button type="button" className="btn primary" style={{ background: 'var(--red)', borderColor: 'var(--red)', color: '#fff' }}
                  disabled={confirmName !== agentName} onClick={() => setDeleteStep('blocked')}>{tr('Tôi hiểu, xóa agent này')}</button>
              </>}>
              <div className="space-y-3 text-sm">
                <p>{tr('Agent sẽ bị xóa vĩnh viễn khỏi Template và không thể hoàn tác.')}</p>
                <label className="block space-y-1">
                  <span>{tr('Gõ đúng tên agent để xác nhận:')} <strong className="select-none" onCopy={blockClipboard} onCut={blockClipboard} onContextMenu={blockClipboard}>{agentName}</strong></span>
                  <input className="w-full rounded-lg border border-[var(--input)] bg-[var(--background)] px-3 py-2 text-sm" autoFocus autoComplete="off" {...noClipboardProps}
                    spellCheck={false} aria-label={tr('Tên agent để xác nhận')} value={confirmName} onChange={(ev) => setConfirmName(ev.target.value)} />
                </label>
              </div>
            </Modal>
          );
        })() : null}
        <div className={`toast${toastShown ? ' show' : ''}`} role="status" aria-live="polite">{toastText}</div>
      </div>
    </Ctx.Provider>
  );
}
