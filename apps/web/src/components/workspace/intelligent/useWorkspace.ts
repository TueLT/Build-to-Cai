import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import i18n from '../../../i18n';
import {
  addWorkspaceWidgetVersion, asApiError, describeApiError, fetchWorkspaceWidgetContent, getWorkspace, patchWorkspaceWidget,
  pinWorkspaceWidget, saveWorkspaceLayout, saveWorkspaceWidgetState, type ApiError, type TemplateWidgetView,
  type UserWidgetView, type WidgetStateView, type WorkspaceLayoutItem, type WorkspaceLayoutView,
} from '../../../api/client';
import { useApiResource } from '../../../api/useApiResource';
import { mergeLayout, normalizeLayout, sameLayout } from './workspaceLayout';

/**
 * Workspace của người dùng lưu ở server (Spec 068): `GET /me/workspace` qua `useApiResource`, bố cục và state thẻ lưu qua
 * API — đổi máy, đổi trình duyệt, xoá dữ liệu trang vẫn còn. Không còn `localStorage`.
 *
 * - **Bố cục:** ô lưới `{ref, x, y, w, h}`; đọc vào thì kẹp vào lưới và dồn lên (`normalizeLayout`). UI đổi ngay (bản
 *   tạm `override`), các lần lưu chạy nối tiếp và chỉ gửi bản mới nhất. Gặp 409 (tab/máy khác vừa lưu) thì gộp theo `ref`
 *   với bố cục server trả về (`mergeLayout`) rồi lưu lần nữa; lỗi khác thì quay về bản server và báo lỗi.
 * - **State thẻ:** gom các lần `caiCard.saveState` (debounce ~800 ms) rồi `PUT /me/workspace/states/{ref}`. Gặp 409 thì
 *   lấy bản mới nhất của server và dựng lại thẻ với state đó (`stateEpoch`), kèm thông báo.
 */

const STATE_DEBOUNCE_MS = 800;
/** Số lần gộp-rồi-lưu-lại liên tiếp sau 409 trước khi bỏ và lấy bản server. */
const MAX_MERGE_RETRIES = 3;

export interface WorkspaceData {
  loading: boolean;
  error: ApiError | null;
  layout: WorkspaceLayoutItem[];
  widgets: UserWidgetView[];
  templates: TemplateWidgetView[];
  states: Record<string, WidgetStateView>;
  /** Tăng khi state của thẻ được thay bằng bản server (409): khóa React của thẻ đổi để dựng lại với state mới. */
  stateEpoch: Record<string, number>;
  /** Lỗi lưu gần nhất (bố cục đã quay về bản server) hoặc thông báo state vừa được thay. */
  saveError: ApiError | null;
  notice: 'state_replaced' | 'widget_rebuilt' | null;
  clearMessages: () => void;
  /** Đổi bố cục (kéo thả, đổi cỡ, ẩn, thêm; gọi khi thả, không phải mỗi lần di chuột): UI đổi ngay rồi lưu. */
  changeLayout: (update: (items: WorkspaceLayoutItem[]) => WorkspaceLayoutItem[]) => void;
  pin: (fileId: string, prompt?: string) => Promise<UserWidgetView>;
  rebuild: (widgetId: string, fileId: string, prompt?: string) => Promise<UserWidgetView>;
  archive: (widgetId: string) => Promise<void>;
  saveState: (ref: string, revision: string, state: unknown) => void;
  reload: () => void;
}

interface PendingState {
  revision: string;
  state: unknown;
  timer: number;
}

export function useWorkspace(devUser: string): WorkspaceData {
  const resource = useApiResource((signal) => getWorkspace({ devUser, signal }), [devUser], undefined,
    `workspace:${devUser}`);
  const { data, reload } = resource;

  // ---------- bố cục ----------
  const [serverLayout, setServerLayout] = useState<WorkspaceLayoutView | null>(null);
  const [override, setOverride] = useState<WorkspaceLayoutItem[] | null>(null);
  const [saveError, setSaveError] = useState<ApiError | null>(null);
  const [notice, setNotice] = useState<WorkspaceData['notice']>(null);
  /** Bản server mới nhất tab này biết (mốc `expected_version`), và bản tab này muốn lưu (null = không có gì chờ lưu). */
  const base = useRef<WorkspaceLayoutView | null>(null);
  const latest = useRef<WorkspaceLayoutItem[] | null>(null);
  const saving = useRef(false);

  /** Nhận bố cục server (đọc lại, hoặc trả về sau khi ghim): còn thay đổi chờ lưu thì gộp vào. */
  const adopt = useCallback((layout: WorkspaceLayoutView) => {
    const previous = base.current;
    base.current = layout;
    setServerLayout(layout);
    if (latest.current && previous) {
      latest.current = mergeLayout(previous.items, latest.current, layout.items);
      setOverride(latest.current);
    }
  }, []);

  useEffect(() => {
    base.current = null;
    latest.current = null;
    setServerLayout(null);
    setOverride(null);
    // Bản dựng thử lưu workspace trong trình duyệt theo khóa này; Spec 068 Q4 bắt đầu mới (không nhập) — dọn bản cũ.
    try { window.localStorage.removeItem(`cai.intelligentWorkspace.v1:${devUser}`); } catch { /* storage bị chặn */ }
  }, [devUser]);
  useEffect(() => {
    if (data && !saving.current) adopt(data.layout);
  }, [data, adopt]);

  const flush = useCallback(async () => {
    if (saving.current) return;
    saving.current = true;
    let conflicts = 0;
    try {
      while (latest.current && base.current && !sameLayout(latest.current, base.current.items)) {
        const local = latest.current;
        const from = base.current;
        try {
          const saved = await saveWorkspaceLayout({ items: local, expected_version: from.version }, { devUser });
          base.current = saved;
          setServerLayout(saved);
        } catch (cause) {
          const error = asApiError(cause);
          const current = error.status === 409 ? (error.details.current as WorkspaceLayoutView | undefined) : undefined;
          if (current && ++conflicts <= MAX_MERGE_RETRIES) {
            base.current = current;
            setServerLayout(current);
            if (latest.current === local) latest.current = mergeLayout(from.items, local, current.items);
            setOverride(latest.current);
            continue;
          }
          // Không gộp được / lỗi khác: quay về bố cục server và báo.
          latest.current = null;
          setOverride(null);
          setSaveError(error);
          reload();
          return;
        }
      }
      latest.current = null;
      setOverride(null);
    } finally {
      saving.current = false;
    }
  }, [devUser, reload]);

  const shownLayout = override ?? serverLayout?.items;
  const layout = useMemo(() => normalizeLayout(shownLayout ?? []), [shownLayout]);
  const layoutRef = useRef(layout);
  layoutRef.current = layout;

  const changeLayout = useCallback((update: (items: WorkspaceLayoutItem[]) => WorkspaceLayoutItem[]) => {
    if (!base.current) return; // chưa đọc xong workspace
    const next = update(latest.current ?? layoutRef.current);
    latest.current = next;
    setOverride(next);
    setSaveError(null);
    void flush();
  }, [flush]);

  // ---------- thẻ cá nhân ----------
  /** Widget vừa ghim / dựng lại / lưu trữ trong phiên này, áp lên bản đọc từ server tới khi server có bản mới hơn. */
  const [patches, setPatches] = useState<Record<string, UserWidgetView>>({});
  useEffect(() => setPatches({}), [devUser]);
  const remember = (widget: UserWidgetView) => setPatches((current) => ({ ...current, [widget.widget_id]: widget }));

  const widgets = useMemo(() => {
    const fromServer = (data?.widgets ?? []).map((widget) => {
      const patch = patches[widget.widget_id];
      return patch && (patch.version > widget.version || patch.updated_at >= widget.updated_at) ? patch : widget;
    });
    const known = new Set(fromServer.map((widget) => widget.widget_id));
    const added = Object.values(patches).filter((widget) => !known.has(widget.widget_id));
    return [...added, ...fromServer].filter((widget) => !widget.archived);
  }, [data, patches]);

  const pin = useCallback(async (fileId: string, prompt?: string) => {
    const created = await pinWorkspaceWidget({ file_id: fileId, add_to_layout: true, prompt: prompt ?? null }, { devUser });
    remember(created.widget);
    adopt(created.layout);
    return created.widget;
  }, [devUser, adopt]);

  const rebuild = useCallback(async (widgetId: string, fileId: string, prompt?: string) => {
    const changed = await addWorkspaceWidgetVersion(widgetId, { file_id: fileId, prompt: prompt ?? null }, { devUser });
    remember(changed.widget);
    setNotice('widget_rebuilt');
    return changed.widget;
  }, [devUser]);

  const archive = useCallback(async (widgetId: string) => {
    const changed = await patchWorkspaceWidget(widgetId, { archived: true }, { devUser });
    remember(changed.widget);
    // Server đã gỡ thẻ khỏi bố cục (version bố cục tăng): đọc lại để có mốc mới.
    reload();
  }, [devUser, reload]);

  // ---------- state thẻ ----------
  const [savedStates, setSavedStates] = useState<Record<string, WidgetStateView>>({});
  const [stateEpoch, setStateEpoch] = useState<Record<string, number>>({});
  useEffect(() => { setSavedStates({}); setStateEpoch({}); }, [devUser]);
  const states = useMemo(() => {
    const merged: Record<string, WidgetStateView> = { ...(data?.states ?? {}) };
    Object.entries(savedStates).forEach(([ref, state]) => {
      if (!merged[ref] || state.version >= merged[ref].version) merged[ref] = state;
    });
    return merged;
  }, [data, savedStates]);
  const statesRef = useRef(states);
  statesRef.current = states;
  const pendingStates = useRef(new Map<string, PendingState>());
  /** Version state đã lưu gần nhất theo ref (cập nhật ngay, không chờ render) và ref đang có lần lưu chưa xong. */
  const savedVersions = useRef(new Map<string, number>());
  const inFlight = useRef(new Set<string>());

  // Một lần lưu mỗi ref tại một thời điểm: lần lưu sau dùng version của lần trước làm `expected_version`.
  const sendState = async (ref: string): Promise<void> => {
    const pending = pendingStates.current.get(ref);
    if (!pending) return;
    if (inFlight.current.has(ref)) {
      pending.timer = window.setTimeout(() => void sendRef.current(ref), STATE_DEBOUNCE_MS);
      return;
    }
    pendingStates.current.delete(ref);
    inFlight.current.add(ref);
    const expected = Math.max(savedVersions.current.get(ref) ?? 0, statesRef.current[ref]?.version ?? 0);
    try {
      const saved = await saveWorkspaceWidgetState(ref, {
        state: pending.state, widget_version: pending.revision, expected_version: expected,
      }, { devUser });
      savedVersions.current.set(ref, saved.version);
      setSavedStates((current) => ({ ...current, [ref]: saved }));
    } catch (cause) {
      const error = asApiError(cause);
      const current = error.status === 409 ? (error.details.current as WidgetStateView | undefined) : undefined;
      if (current && error.code === 'version_conflict') {
        // Tab/máy khác vừa lưu state của thẻ này: lấy bản mới nhất của server, dựng lại thẻ với bản đó.
        savedVersions.current.set(ref, current.version);
        setSavedStates((states) => ({ ...states, [ref]: current }));
        setStateEpoch((epochs) => ({ ...epochs, [ref]: (epochs[ref] ?? 0) + 1 }));
        setNotice('state_replaced');
      } else if (error.code === 'widget_version_conflict') {
        setNotice('widget_rebuilt');
        reload();
      } else {
        setSaveError(error);
      }
    } finally {
      inFlight.current.delete(ref);
    }
  };
  const sendRef = useRef(sendState);
  sendRef.current = sendState;

  const saveState = useCallback((ref: string, revision: string, state: unknown) => {
    const previous = pendingStates.current.get(ref);
    if (previous) window.clearTimeout(previous.timer);
    const timer = window.setTimeout(() => void sendRef.current(ref), STATE_DEBOUNCE_MS);
    pendingStates.current.set(ref, { revision, state, timer });
  }, []);

  useEffect(() => {
    savedVersions.current.clear();
  }, [devUser]);
  // Rời workspace (hoặc ẩn tab) khi còn state chờ lưu: lưu ngay, không đợi hết debounce.
  useEffect(() => {
    const flushStates = () => {
      for (const [ref, pending] of [...pendingStates.current]) {
        window.clearTimeout(pending.timer);
        void sendRef.current(ref);
      }
    };
    const onHidden = () => { if (document.visibilityState === 'hidden') flushStates(); };
    document.addEventListener('visibilitychange', onHidden);
    return () => {
      document.removeEventListener('visibilitychange', onHidden);
      flushStates();
    };
  }, []);

  const clearMessages = useCallback(() => { setSaveError(null); setNotice(null); }, []);

  return {
    loading: resource.loading, error: resource.error, layout, widgets, templates: data?.template_widgets ?? [], states,
    stateEpoch, saveError, notice, clearMessages, changeLayout, pin, rebuild, archive, saveState, reload,
  };
}

/** Mã lỗi của route workspace có câu riêng (i18n `intelligentWs.errors.*`); mã khác theo nhãn lỗi chung của API. */
const WORKSPACE_ERRORS = new Set([
  'not_a_widget_file', 'widget_html_invalid', 'too_many_widgets', 'too_many_versions', 'layout_full', 'layout_invalid',
  'state_too_large', 'widget_content_missing', 'file_deleted',
]);

export function workspaceErrorMessage(error: ApiError): string {
  return WORKSPACE_ERRORS.has(error.code) ? i18n.t(`intelligentWs.errors.${error.code}`) : describeApiError(error);
}

// ---------- HTML của thẻ ----------

const htmlCache = new Map<string, Promise<string>>();

/** HTML của thẻ theo (người, ref, sha256): đọc một lần mỗi version (`GET …/widgets/{ref}/content`), dùng lại khi đổi chỗ. */
export function useWidgetHtml(devUser: string, ref: string, sha256: string): { html: string | null; error: ApiError | null } {
  const key = `${devUser}|${ref}|${sha256}`;
  const [value, setValue] = useState<{ key: string; html: string | null; error: ApiError | null }>(
    { key, html: null, error: null });
  useEffect(() => {
    let active = true;
    let request = htmlCache.get(key);
    if (!request) {
      request = fetchWorkspaceWidgetContent(ref, { devUser });
      htmlCache.set(key, request);
      request.catch(() => htmlCache.delete(key));
    }
    request
      .then((html) => { if (active) setValue({ key, html, error: null }); })
      .catch((cause) => { if (active) setValue({ key, html: null, error: asApiError(cause) }); });
    return () => { active = false; };
  }, [key, ref, devUser]);
  return value.key === key ? value : { html: null, error: null };
}

/** Chỉ dùng trong test. */
export function clearWidgetHtmlCache(): void {
  htmlCache.clear();
}
