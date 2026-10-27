/* eslint-disable @typescript-eslint/no-explicit-any */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  asApiError,
  ApiError, downloadSkillBundle, downloadTemplateBundle, getAgentCreationOptions, getTemplateConfig, saveTemplateConfig,
  setAgentStatus, type AgentCreationOptions, type AgentLifecycleReceipt, type SaveTemplateConfigCommand,
  type SkillImportReceipt, type TemplateConfigView, type TemplateImportReceipt,
} from '../../../api/client';
import { ChevronDown, ChevronRight, Download, Search, Upload, X } from 'lucide';
import { CaiMascot } from '../../common/CaiMascot';
import { Dropdown, type DropdownOption } from '../../common/Dropdown';
import { MorphIcon } from '../../common/MorphIcon';
import { Modal } from '../../common/Modal';
import { toast, toastApiError, toastSuccess } from '../../common/Toaster';
import { agentMascotColor } from '../../../lib/agentMascotColor';
import type { CaiMascotColor } from '../../../lib/caiMascotSprite';
import { AgentCreateForm, hasAgentDraft } from '../AgentCreateForm';
import { SkillImportDialog, TemplateImportDialog } from '../BundleDialogs';
import { ROLE_ACTIONS } from '../roleActions';
import { EMPTY_STAT, useAgentStats } from '../agentStats';
import { AgentImpactCard, AgentStatRow } from './TemplateStats';
import {
  arr, changeList, clone, isDirty, labelOf, modelFrom, patchOf, shown, validate, type ApiContent, type Docs, type Model,
} from './docs';
import { FormFor } from './forms';
import { Ctx, Svg, type EditorContext } from './ui';
import { setTemplateEditorLang, tr } from './i18n';
import { announceTemplateVersion, useTemplateVersionUpdates } from '../templateVersionSync';
import './templateEditor.css';
import './versions.css';
import './layout.css';

const TITLES: Record<string, string> = {
  template: 'Thông tin Template', 'agents-md': 'Quy ước chung (AGENTS.md)', corpora: 'Kho tri thức', tools: 'Công cụ', effects: 'Hành động cần duyệt',
  roles: 'Vai trò và quyền', rooms: 'Phòng chat', rules: 'Quy tắc hội thoại', triggers: 'Lịch chạy tự động', people: 'Người dùng và người giám sát',
};
/** Mỗi thực thể danh sách tự mở mục đầu tiên khi chọn (như mock). */
const LIST_OF: Record<string, string> = { corpora: 'corpora', tools: 'tools', effects: 'effects', roles: 'roles', rooms: 'rooms', triggers: 'triggers', people: 'people' };
const ACTIONS = Object.keys(ROLE_ACTIONS);


type Load = { state: 'loading' } | { state: 'forbidden' } | { state: 'error'; error: ApiError } | { state: 'ready'; view: TemplateConfigView };

/**
 * Màn Cấu hình Template (Spec 061): một mục riêng ở thanh bên trái, giao diện theo file mock `index.html` — cột trái là các
 * file của Template theo nhóm, giữa là biểu mẫu; thay đổi chưa lưu ở thanh lưu dưới form (chi tiết ở ngăn kéo bên phải).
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

/** Bỏ dấu + chữ thường để ô tìm mục khớp "tinh trang" với "Tình trạng". */
const fold = (text: string) => text.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase();

/** `focus`: mục cần mở khi được gọi từ chỗ khác (ma trận Policy theo actor mở một agent); `nonce` đổi mỗi lần bấm.
 * `openTemplate`: Template cần mở trong bộ chọn (thư viện, Spec 162); `id` null = Template org đang dùng. */
export function TemplateEditorView({ devUser, focus, openTemplate }: {
  devUser: string;
  focus?: { id: string; nonce: number } | null;
  openTemplate?: { id: string | null; nonce: number } | null;
}) {
  const { i18n } = useTranslation();
  setTemplateEditorLang(i18n.language);
  const [load, setLoad] = useState<Load>({ state: 'loading' });
  // Số liệu 24 giờ theo agent (Spec 062); người không có `admin.view` thì lỗi 403 và phần số liệu tự ẩn.
  const agentStats = useAgentStats(devUser);
  // Ngăn kéo "Thay đổi chưa lưu" (chi tiết trước/sau + lỗi), mở từ thanh lưu dưới form.
  const [drawerOpen, setDrawerOpen] = useState(false);
  // Menu trái: mọi nhóm mặc định đóng; bấm tiêu đề để mở/đóng. `revealId`: mục được mở từ chỗ khác (ma trận Policy) thì
  // nhóm chứa nó tự mở.
  const [navFold, setNavFold] = useState<Record<string, boolean>>({});
  const [revealId, setRevealId] = useState<string | null>(null);
  const [navQuery, setNavQuery] = useState('');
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
  const [model, setModel] = useState<Model | null>(null);
  const [base, setBase] = useState<Docs>({});
  const [draft, setDraft] = useState<Docs>({});
  const [sel, setSel] = useState('template');
  // Version mới do màn khác lưu (tab Role & quyền) trong lúc ở đây còn thay đổi chưa lưu: báo trước khi bấm Lưu bị 409.
  const [staleVersion, setStaleVersion] = useState<number | null>(null);
  const [open, setOpenSet] = useState<Set<string>>(new Set());
  const [note, setNote] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<ApiError | null>(null);
  // Bộ chọn Template (Spec 087 §5): null = Template org đang dùng; id khác = định nghĩa org gốc sở hữu mà không dùng.
  const [templateId, setTemplateId] = useState<string | null>(openTemplate?.id ?? null);
  // Xuất/nhập gói (Spec 160, 161): hộp thoại nhập đang mở và nút xuất đang chạy.
  const [bundleDialog, setBundleDialog] = useState<'template' | 'skills' | null>(null);
  const [exporting, setExporting] = useState(false);
  const editorRef = useRef<HTMLDivElement>(null);

  // Thông báo kết quả dùng toast chung (common/Toaster): 5 giây, góc trên bên phải; mặc định là thao tác hợp lệ.
  const notify = useCallback((message: string, severity: 'success' | 'warning' | 'error' = 'success') => { toast(message, { severity }); }, []);

  const fetchView = useCallback(async () => {
    setLoad({ state: 'loading' });
    try {
      const view = await getTemplateConfig({ devUser, template_id: templateId ?? undefined });
      const next = modelFrom(view.content as unknown as ApiContent, {
        templateId: view.template_id, orgId: view.org_id, modelRefs: view.options.model_refs, builtinTools: view.options.builtin_tools,
      });
      setModel(next);
      setBase(next.docs);
      setDraft(clone(next.docs));
      // Template org không dùng không có mục người (người thuộc org).
      setSel((cur) => (cur in next.docs && (view.in_use !== false || cur !== 'people') ? cur : 'template'));
      setStaleVersion(null);
      setLoad({ state: 'ready', view });
    } catch (cause) {
      const error = asApiError(cause);
      setLoad(error.kind === 'forbidden' ? { state: 'forbidden' } : { state: 'error', error });
    }
  }, [devUser, templateId]);
  useEffect(() => { void fetchView(); }, [fetchView]);

  const ready = load.state === 'ready' && model !== null;
  const version = load.state === 'ready' ? load.view.template_version : 0;
  // Space (org con, Spec 087 §5): Template do org cha quản lý, trình sửa chỉ để xem.
  const managedBy = load.state === 'ready' ? load.view.managed_by ?? null : null;
  // Template org gốc sở hữu mà không dùng (Spec 087 §5): lưu = version định nghĩa; không có người, không bật/tắt/thêm agent.
  const inUse = load.state !== 'ready' || load.view.in_use !== false;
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
    setConfirm(false);
    const lp = LIST_OF[id];
    if (lp && draft[id] && ((draft[id][lp] as unknown[]) || []).length) setOpen(`${id}#${lp}#0`, true);
    editorRef.current?.scrollTo?.(0, 0);
  };

  // Mở mục được yêu cầu một lần cho mỗi `nonce`, khi Template đã nạp; nạp lại sau khi lưu không kéo người dùng về mục đó.
  const focusedNonce = useRef<number | null>(null);
  // Mục được mở từ chỗ khác (chip skill, ma trận Policy) thuộc Template org đang dùng: quay về Template đó.
  useEffect(() => { if (focus) setTemplateId(null); }, [focus?.nonce]);
  useEffect(() => { if (openTemplate) setTemplateId(openTemplate.id); }, [openTemplate?.nonce]);
  useEffect(() => {
    if (!focus || !ready || focusedNonce.current === focus.nonce || !(focus.id in draft)) return;
    focusedNonce.current = focus.nonce;
    select(focus.id);
    setRevealId(focus.id);
  }, [focus, ready]);

  const dirtyCount = changes.length;
  // Rời trang (đóng tab, tải lại) khi còn thay đổi chưa lưu: trình duyệt hỏi lại, giống trình sửa agent.
  useEffect(() => {
    if (dirtyCount === 0) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirtyCount]);
  const errCount = v.list.length;
  // Chưa có gì để lưu hay để báo: cột phải hẹp lại và ẩn ô ghi chú + nút lưu (todo UI admin: cột này chiếm 1/4 màn).
  const idle = dirtyCount === 0 && errCount === 0 && !saveError && staleVersion === null && !confirm;
  // Màn khác vừa lưu Template version mới: không có thay đổi chưa lưu thì tải lại luôn, có thì báo (không tự bỏ nháp).
  useTemplateVersionUpdates('template-editor', (next) => {
    if (!inUse || next <= version) return;
    if (dirtyCount === 0) void fetchView();
    else setStaleVersion(next);
  });
  const noteOk = note.trim().length > 0;
  const canSave = ready && dirtyCount > 0 && errCount === 0 && noteOk && !saving;
  const reason = !dirtyCount ? tr('Chưa có thay đổi để lưu.') : errCount ? tr('Còn {{n}} lỗi cần sửa trước khi lưu.', { n: errCount }) : !noteOk ? tr('Nhập ghi chú thay đổi để lưu.') : '';

  const openCreate = async () => {
    setLifecycleError(null);
    try {
      setCreationOptions(await getAgentCreationOptions({ devUser }));
      setCreating(true);
    } catch (cause) {
      toastApiError(cause);
    }
  };

  const agentCreated = async (receipt: AgentLifecycleReceipt) => {
    setCreating(false);
    toastSuccess(tr('Đã thêm agent {{id}} (v{{v}}).', { id: receipt.agent_id, v: receipt.template_version }));
    announceTemplateVersion(receipt.template_version, 'template-editor');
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
      toastSuccess(tr(disabled ? 'Đã bật lại agent {{id}} (v{{v}}).' : 'Đã tắt agent {{id}} (v{{v}}).', { id, v: receipt.template_version }));
      announceTemplateVersion(receipt.template_version, 'template-editor');
      await fetchView();
    } catch (cause) {
      // Toast đỏ; dòng trong hộp xác nhận tắt agent vẫn giữ (lifecycleError) vì người dùng đang nhìn hộp đó.
      setLifecycleError(asApiError(cause));
      toastApiError(cause);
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
      const target = inUse ? {} : { template_id: model.templateId };
      const receipt = await saveTemplateConfig({ expected_template_version: version, note: note.trim(), ...target, ...patch } as SaveTemplateConfigCommand, { devUser });
      setDrawerOpen(false);
      setNote('');
      setConfirm(false);
      setEditingAgent(null);
      toastSuccess(tr('Đã lưu thành v{{v}}.', { v: receipt.template_version }));
      // Tab Spaces nghe để cập nhật "version mới nhất" của Template này.
      announceTemplateVersion(receipt.template_version, 'template-editor');
      await fetchView();
    } catch (cause) {
      // Toast đỏ, đồng thời giữ khối chi tiết lỗi (kèm nút tải lại khi 409) bên cạnh thanh lưu.
      setSaveError(asApiError(cause));
      toastApiError(cause);
    } finally {
      setSaving(false);
    }
  };
  // Xuất bản đã lưu (không gồm thay đổi chưa lưu); Template không dùng thì gửi template_id.
  const exportBundle = async (skillId?: string) => {
    if (!model) return;
    setExporting(true);
    try {
      const target = inUse ? undefined : model.templateId;
      const file = skillId ? await downloadSkillBundle([skillId], { devUser, template_id: target })
        : await downloadTemplateBundle({ devUser, template_id: target });
      toastSuccess(tr('Đã tải {{file}}.', { file }));
    } catch (cause) {
      toastApiError(cause);
    } finally {
      setExporting(false);
    }
  };
  const templateImported = async (receipt: TemplateImportReceipt) => {
    setBundleDialog(null);
    announceTemplateVersion(receipt.version, 'template-editor');
    // Gói nhập thành Template tổ chức sở hữu (không phải Template đang chạy): mở nó trong bộ chọn để xem ngay.
    if (templateId === receipt.template_id) await fetchView();
    else setTemplateId(receipt.template_id);
  };
  const skillsImported = async (receipt: SkillImportReceipt) => {
    setBundleDialog(null);
    if (inUse) announceTemplateVersion(receipt.template_version, 'template-editor');
    await fetchView();
    if (receipt.skills[0]) {
      setNavFold((prev) => ({ ...prev, [tr('Kỹ năng')]: false }));
      select(`skill:${receipt.skills[0]}`);
    }
  };
  const discard = () => { setDraft(clone(base)); setEditingAgent(null); setNote(''); setConfirm(false); setSaveError(null); toastSuccess(tr('Đã hủy thay đổi chưa lưu.')); };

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
  if (!ready || !model || load.state !== 'ready') return null;

  const groups: { title: string; ids: string[] }[] = [
    { title: 'Template', ids: ['template', 'agents-md'] },
    ...(inUse ? [{ title: tr('Người dùng'), ids: ['people'] }] : []),
    // Chỉ sắp thứ tự hiển thị theo tên (A01 → A05); thứ tự trong template.yaml giữ nguyên.
    { title: 'Agent', ids: model.agentIds.map((f) => `agent:${f}`)
      .sort((a, b) => titleOf(a).localeCompare(titleOf(b), undefined, { numeric: true })) },
    // Spec 176: kho tri thức đã tháo; mục Kho tri thức chỉ còn khi version còn corpus cũ (để đọc dòng báo và xóa).
    { title: tr('Tri thức và công cụ'), ids: [...(arr(draft.corpora, 'corpora').length ? ['corpora'] : []), 'tools'] },
    { title: tr('Hành động và quyền'), ids: ['effects', 'roles'] },
    { title: tr('Phòng, quy tắc, lịch'), ids: ['rooms', 'rules', 'triggers'] },
    // Nhóm Kỹ năng luôn có (kể cả rỗng) để có lối "Nhập kỹ năng" (Spec 160); space chỉ xem nên ẩn khi rỗng.
    ...(model.skillIds.length || !managedBy ? [{ title: tr('Kỹ năng'), ids: model.skillIds.map((f) => `skill:${f}`) }] : []),
  ];
  const ctx: EditorContext = { model, base, draft, v, open, setOpen, forgetOpen, update, toast: notify, devUser };
  const statusClass = errCount ? 'bad' : dirtyCount ? 'warn' : 'ok';
  const statusText = errCount ? tr('{{n}} lỗi cần sửa', { n: errCount }) : dirtyCount ? tr('{{n}} thay đổi chưa lưu', { n: dirtyCount }) : tr('Không có thay đổi so với v{{v}}', { v: version });
  const grouped = new Map<string, typeof changes>();
  changes.forEach((c) => grouped.set(c.e, [...(grouped.get(c.e) || []), c]));

  // Menu trái: lọc theo ô tìm (bỏ dấu); nhóm dài mặc định thu gọn, nhóm chứa mục đang mở luôn mở.
  const query = fold(navQuery.trim());
  const shownGroups = groups.map((g) => ({ ...g, shown: query ? g.ids.filter((id) => fold(titleOf(id)).includes(query)) : g.ids }))
    .filter((g) => !query || g.shown.length);
  const groupFolded = (g: { title: string; ids: string[] }) => !query
    && !(revealId !== null && g.ids.includes(revealId) && navFold[g.title] === undefined) && (navFold[g.title] ?? true);
  const isAgent = sel.startsWith('agent:');
  const agentStat = isAgent && inUse && !agentStats.loading && !agentStats.failed ? (agentStats.byAgent[sel.slice(6)] ?? EMPTY_STAT(sel.slice(6))) : null;
  const view = load.view;
  const choices = view.templates ?? [];
  const usage = (item: (typeof choices)[number]) => (item.in_use ? tr('Org đang dùng')
    : item.spaces ? tr('{{n}} space đang dùng', { n: item.spaces }) : tr('Chưa space nào dùng'));
  const templateOptions: DropdownOption<string>[] = choices.map((item) => ({
    // Id kèm cách dùng: Template nhập thành bản sao có thể trùng tên với bản gốc (Spec 161).
    value: item.template_id, label: item.name, sublabel: `${usage(item)} · ${item.template_id}`, triggerLabel: item.name,
  }));
  const current = choices.find((item) => item.template_id === view.template_id);
  const pickTemplate = (id: string) => {
    if (id === view.template_id) return;
    setCreating(false);
    setEditingAgent(null);
    setNote('');
    setConfirm(false);
    setSaveError(null);
    setTemplateId(choices.find((item) => item.template_id === id)?.in_use ? null : id);
  };
  const slotsShown = !inUse ? (view.slots ?? []) : [];
  return (
    <Ctx.Provider value={ctx}>
      <div className="tpl">
        {/* Đầu trang: tên Template (nút đóng/mở thanh bên ở đầu sidebar / viên nang góc trên trái của app). */}
        <header className="tp-topbar">
          <div className="tb-left">
            {!managedBy && choices.length ? (
              // Bộ chọn Template (Spec 087 §5): Template org đang dùng và Template org sở hữu để mở space.
              <span className="tp-picker" title={dirtyCount > 0 ? tr('Lưu hoặc hủy thay đổi trước khi đổi Template.') : undefined}>
                <Dropdown<string> options={templateOptions} value={view.template_id} onChange={pickTemplate} size="sm"
                  disabled={dirtyCount > 0} aria-label={tr('Chọn Template để sửa')} />
              </span>
            ) : (
              <strong className="tb-title">{String(draft.template?.name || 'Template')}</strong>
            )}
            {!managedBy && current ? <span className="muted tp-picker-usage">{usage(current)}</span> : null}
          </div>
          {!managedBy ? (
            <div className="tb-right">
              <button type="button" className="tp-btn tp-btn-sm" disabled={exporting} onClick={() => void exportBundle()}
                title={tr('Tải Template (bản đã lưu v{{v}}) thành file .zip để nhập vào tổ chức khác.', { v: version })}>
                <MorphIcon icon={Download} size={14} aria-hidden="true" />{tr('Xuất')}
              </button>
              <button type="button" className="tp-btn tp-btn-sm" disabled={dirtyCount > 0} onClick={() => setBundleDialog('template')}
                title={dirtyCount > 0 ? tr('Lưu hoặc hủy thay đổi trước khi nhập.') : tr('Nhập Template hoặc space từ file .zip đã xuất.')}>
                <MorphIcon icon={Upload} size={14} aria-hidden="true" />{tr('Nhập')}
              </button>
            </div>
          ) : null}
        </header>
        {managedBy ? (
          <p className="tp-managed" role="note">{tr('Do {{name}} quản lý. Bạn chỉ xem được cấu hình này; thay đổi do org cha thực hiện.', { name: managedBy })}</p>
        ) : null}
        {!inUse ? (
          <div className="tp-managed" role="note">
            <p>{tr('Org không dùng Template này; nó dùng để mở space. Lưu tạo version định nghĩa mới, space đang dùng chỉ đổi khi bạn nâng version ở tab Spaces.')}</p>
            {slotsShown.length ? (
              <p className="tp-slots">{tr('Slot (mỗi space điền giá trị riêng; ở đây là giá trị giả):')}{' '}
                {slotsShown.map((slot, i) => (
                  <React.Fragment key={slot.name}>{i ? ', ' : ''}<code>{slot.value}</code>{` → ${slot.name}${slot.description ? ` (${slot.description})` : ''}`}</React.Fragment>
                ))}
              </p>
            ) : null}
          </div>
        ) : null}
        <div className="layout">
          <nav className="tp-nav" id="tp-nav" aria-label={tr('Các mục cấu hình')}>
            <label className="tp-nav-search">
              <MorphIcon icon={Search} size={14} aria-hidden="true" />
              <input type="search" value={navQuery} onChange={(ev) => setNavQuery(ev.target.value)}
                placeholder={tr('Tìm mục…')} aria-label={tr('Tìm mục cấu hình')} />
            </label>
            {shownGroups.map((g) => {
              const folded = groupFolded(g);
              return (
                <div className="nav-group" key={g.title}>
                  <button type="button" className="nav-group-title" aria-expanded={!folded}
                    onClick={() => setNavFold((prev) => ({ ...prev, [g.title]: !folded }))}>
                    {/* Chevron như thanh bên của app: phải khi đóng, xuống khi mở. */}
                    <MorphIcon icon={folded ? ChevronRight : ChevronDown} size={12} aria-hidden="true" className="nav-chevron" />
                    <span>{g.title}</span>
                    {folded ? <span className="nav-count">{g.ids.length}</span> : null}
                  </button>
                  {!folded ? g.shown.map((id) => {
                    const bad = v.list.some((x) => x.e === id), dirty = isDirty(base, draft, id);
                    return (
                      <button type="button" key={id} className="tp-nav-item" title={navLabel(id) !== titleOf(id) ? titleOf(id) : undefined} onMouseEnter={(ev) => truncatedTitle(ev.currentTarget, titleOf(id))} aria-current={sel === id ? 'true' : undefined} onClick={() => select(id)}>
                        <span className="nav-label">{navLabel(id)}</span>
                        {bad ? <><span className="tp-dot bad" aria-hidden="true" /><span className="sr">{tr('có lỗi')}</span></> : null}
                        {dirty ? <><span className="tp-dot" aria-hidden="true" /><span className="sr">{tr('có thay đổi')}</span></> : null}
                      </button>
                    );
                  }) : null}
                  {g.title === tr('Kỹ năng') && !folded && !query && !managedBy ? (
                    <button type="button" className="tp-nav-item tp-nav-add" onClick={() => setBundleDialog('skills')}
                      disabled={dirtyCount > 0} title={dirtyCount > 0 ? tr('Lưu hoặc hủy thay đổi trước khi nhập.') : undefined}>
                      + {tr('Nhập kỹ năng')}
                    </button>
                  ) : null}
                  {g.title === 'Agent' && !folded && !query && !managedBy && inUse ? (
                    <button type="button" className="tp-nav-item tp-nav-add" onClick={() => void openCreate()}
                      disabled={dirtyCount > 0} title={dirtyCount > 0 ? tr('Lưu hoặc hủy thay đổi trước khi thêm agent.') : undefined}>
                      + {tr('Thêm agent')}{hasAgentDraft(`${devUser}:${model.templateId}`) ? ` · ${tr('bản nháp')}` : ''}
                    </button>
                  ) : null}
                </div>
              );
            })}
            {query && !shownGroups.length ? <p className="help">{tr('Không có mục nào khớp.')}</p> : null}
          </nav>

          <div className="tp-main">
          {creating && creationOptions ? (
            <div className="editor editor-form" ref={editorRef} role="region" aria-label={tr('Thêm agent')}>
              <AgentCreateForm devUser={devUser} options={creationOptions} draftKey={`${devUser}:${model.templateId}`}
                onCreated={(receipt) => void agentCreated(receipt)} onCancel={() => setCreating(false)} />
            </div>
          ) : (
          <div className="editor" ref={editorRef} role="region" aria-label={titleOf(sel)}>
            <header className="ehead">
              {/* Agent: mascot đại diện (cùng màu với sidebar/sơ đồ) đứng bên trái tên và đường dẫn file. */}
              <div style={isAgent ? { display: 'flex', alignItems: 'center', gap: 14 } : undefined}>
                {isAgent ? (
                  <CaiMascot color={(draft[sel]?.mascot_color as CaiMascotColor | undefined) ?? agentMascotColor(sel.slice('agent:'.length))} scale={6}
                    className="h-[42px] w-[60px] flex-none" />
                ) : null}
                <div style={{ minWidth: 0 }}>
                  <h2>{titleOf(sel)}</h2>
                </div>
              </div>
              {sel.startsWith('skill:') && !managedBy ? (
                <div className="tp-lifecycle">
                  <button type="button" className="tp-btn tp-btn-sm" disabled={exporting || !base[sel]}
                    title={!base[sel] ? tr('Kỹ năng chưa lưu; lưu trước khi xuất.') : tr('Tải kỹ năng theo chuẩn Agent Skills (bản đã lưu).')}
                    onClick={() => void exportBundle(sel.slice('skill:'.length))}>
                    <MorphIcon icon={Download} size={14} aria-hidden="true" />{tr('Xuất kỹ năng')}
                  </button>
                </div>
              ) : null}
              {isAgent && !managedBy ? (
                // Một chỉ báo khóa: nút mở khóa + dòng chữ nhỏ (không còn badge "Đang khóa" và băng chữ riêng).
                <div className="tp-lifecycle">
                  <span className={`badge ${draft[sel]?.disabled ? '' : 'green'}`}>{draft[sel]?.disabled ? tr('Đang tắt') : tr('Đang hoạt động')}</span>
                  {editingAgent === sel ? (
                    <button type="button" className="tp-btn tp-btn-sm" disabled={isDirty(base, draft, sel)}
                      title={isDirty(base, draft, sel) ? tr('Lưu hoặc hủy thay đổi trước khi khóa lại.') : undefined}
                      onClick={() => setEditingAgent(null)}>{tr('Khóa lại')}</button>
                  ) : (
                    <>
                      <button type="button" className="tp-btn tp-btn-sm tp-btn-primary" onClick={() => setEditingAgent(sel)}>{tr('Chỉnh sửa agent')}</button>
                      <span className="muted">{tr('Đang khóa để tránh sửa nhầm')}</span>
                    </>
                  )}
                </div>
              ) : null}
              {agentStat ? (
                <>
                  <AgentStatRow locale={i18n.language} stat={agentStat} />
                  <details className="tp-hourly">
                    <summary>{tr('Lượt chạy theo giờ (24 giờ)')}</summary>
                    <AgentImpactCard agentId={sel.slice(6)} stat={agentStat} />
                  </details>
                </>
              ) : null}
            </header>
            <div className="tp-panel">
              {managedBy ? (
                <fieldset disabled aria-label={tr('Nội dung (chỉ xem)')} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}><FormFor id={sel} /></fieldset>
              ) : isAgent && editingAgent !== sel ? (
                <fieldset disabled aria-label={tr('Nội dung agent (đang khóa)')} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}><FormFor id={sel} /></fieldset>
              ) : <FormFor id={sel} />}
              {sel.startsWith('agent:') && !managedBy && inUse ? (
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
          {!idle ? (
            // Thanh lưu dính đáy form, chỉ khi có gì để lưu/báo: không còn cột "Thay đổi chưa lưu" chiếm chỗ cố định.
            <div className="tp-savebar" role="region" aria-label={tr('Lưu thay đổi')}>
              <span className={`tp-status ${statusClass}`} aria-live="polite">{statusText}</span>
              <button type="button" className="tp-btn tp-btn-sm tp-btn-ghost" aria-expanded={drawerOpen} aria-controls="tp-changes"
                onClick={() => setDrawerOpen((open) => !open)}>{drawerOpen ? tr('Ẩn chi tiết') : tr('Xem chi tiết')}</button>
              {confirm ? (
                <>
                  <span className="confirm">{tr('Hủy {{n}} thay đổi chưa lưu? Không hoàn tác được.', { n: dirtyCount })}</span>
                  <span className="row-btns"><button type="button" className="tp-btn tp-btn-danger" onClick={discard}>{tr('Hủy thay đổi')}</button><button type="button" className="tp-btn" onClick={() => setConfirm(false)}>{tr('Giữ lại')}</button></span>
                </>
              ) : (
                <>
                  <input id="note" className="sb-note" maxLength={500} value={note} aria-describedby="save-reason"
                    aria-label={tr('Ghi chú thay đổi (bắt buộc)')} placeholder={tr('Ghi chú thay đổi (bắt buộc) — vì sao đổi')}
                    onChange={(ev) => setNote(ev.target.value)} />
                  <span className="row-btns">
                    <button type="button" className="tp-btn tp-btn-ghost" disabled={!dirtyCount || saving} onClick={() => setConfirm(true)}>{tr('Hủy thay đổi')}</button>
                    <button type="button" className="tp-btn tp-btn-primary" disabled={!canSave} aria-describedby="save-reason" onClick={() => void save()}>
                      {saving ? tr('Đang lưu…') : tr('Lưu thành v{{v}}', { v: version + 1 })}
                    </button>
                  </span>
                </>
              )}
              <p className="help sb-reason" id="save-reason">{reason}</p>
              {staleVersion !== null && !saveError ? (
                <div className="issues sb-msg" role="alert"><h3>{tr('Template vừa có version mới')}</h3>
                  <p className="issue-msg">{tr('v{{v}} vừa được lưu ở màn khác (Role & quyền). Lưu thay đổi ở đây bây giờ sẽ bị từ chối.', { v: staleVersion })}</p>
                  <button type="button" className="tp-btn tp-btn-sm" onClick={() => void fetchView()}>{tr('Tải bản mới nhất (bỏ thay đổi của tôi)')}</button>
                </div>
              ) : null}
              {saveError ? (
                <div className="issues sb-msg" role="alert"><h3>{tr('Không lưu được')}</h3>
                  <p className="issue-msg">{saveError.message}</p>
                  {saveError.kind === 'conflict' ? <button type="button" className="tp-btn tp-btn-sm" onClick={() => { setSaveError(null); void fetchView(); }}>{tr('Tải bản mới nhất (bỏ thay đổi của tôi)')}</button> : null}
                </div>
              ) : null}
            </div>
          ) : null}
          </div>
        </div>
        {drawerOpen && !idle ? (
          // Ngăn kéo chi tiết: lỗi cần sửa (bấm để tới mục) và thay đổi trước/sau theo từng mục.
          <aside className="changes tp-drawer" id="tp-changes" aria-label={tr('Thay đổi chưa lưu')}>
            <div className="chg-head"><h2>{tr('Thay đổi chưa lưu')}</h2>
              <button type="button" className="tp-btn tp-btn-sm tp-btn-ghost" aria-label={tr('Đóng')} onClick={() => setDrawerOpen(false)}><MorphIcon icon={X} size={14} aria-hidden="true" /></button></div>
            {errCount ? (
              <div className="issues"><h3>{tr('Cần sửa trước khi lưu ({{n}})', { n: errCount })}</h3>
                <ul className="issue-list">
                  {v.list.slice(0, 30).map((x, i) => (
                    <li key={i}><button type="button" className="issue" onClick={() => select(x.e)}>
                      <span className="issue-where">{titleOf(x.e)}</span><span className="issue-msg">{x.msg}</span></button></li>
                  ))}
                </ul></div>
            ) : null}
            {!dirtyCount ? <p className="help">{tr('Chưa có thay đổi.')}</p> : [...grouped].map(([e, rows]) => (
              <div className="chg-group" key={e}><h3>{titleOf(e)}</h3>
                {rows.slice(0, 40).map((r, i) => (
                  <div className="chg-row" key={i}><span className="chg-label">{labelOf(r.p)}</span><span className="old">{shown(r.before)}</span><span className="new">{shown(r.after)}</span></div>
                ))}
                {rows.length > 40 ? <p className="help">{tr('Và {{n}} thay đổi khác.', { n: rows.length - 40 })}</p> : null}
              </div>
            ))}
          </aside>
        ) : null}
        {bundleDialog === 'template' ? (
          <TemplateImportDialog devUser={devUser} onClose={() => setBundleDialog(null)} onImported={(receipt) => void templateImported(receipt)} />
        ) : null}
        {bundleDialog === 'skills' ? (
          <SkillImportDialog devUser={devUser} templateId={inUse ? undefined : model.templateId} onClose={() => setBundleDialog(null)}
            onImported={(receipt) => void skillsImported(receipt)} />
        ) : null}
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
                  <input className="control w-full" autoFocus autoComplete="off" {...noClipboardProps}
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
                  <input className="control w-full" autoFocus autoComplete="off" {...noClipboardProps}
                    spellCheck={false} aria-label={tr('Tên agent để xác nhận')} value={confirmName} onChange={(ev) => setConfirmName(ev.target.value)} />
                </label>
              </div>
            </Modal>
          );
        })() : null}
      </div>
    </Ctx.Provider>
  );
}
