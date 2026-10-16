import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import i18n from '../../../i18n';
import {
  addArtifactVersion, asApiError, describeApiError, fetchArtifactContent, getWorkspace, patchArtifact,
  createArtifact, saveWorkspaceLayout, saveArtifactState, type ApiError, type TemplateArtifactView,
  type ArtifactView, type ArtifactStateView, type WorkspaceLayoutItem, type WorkspaceLayoutView,
} from '../../../api/client';
import { useApiResource } from '../../../api/useApiResource';
import { mergeLayout, normalizeLayout, sameLayout } from './workspaceLayout';

/**
 * Workspace của người dùng lưu ở server (Spec 068): `GET /me/workspace` qua `useApiResource`, bố cục và state artifact lưu qua
 * API — đổi máy, đổi trình duyệt, xoá dữ liệu trang vẫn còn. Không còn `localStorage`.
 *
 * - **Bố cục:** ô lưới `{ref, x, y, w, h}`; đọc vào thì kẹp vào lưới và dồn lên (`normalizeLayout`). UI đổi ngay (bản
 *   tạm `override`), các lần lưu chạy nối tiếp và chỉ gửi bản mới nhất. Gặp 409 (tab/máy khác vừa lưu) thì gộp theo `ref`
 *   với bố cục server trả về (`mergeLayout`) rồi lưu lần nữa; lỗi khác thì quay về bản server và báo lỗi.
 * - **State artifact:** gom các lần `caiCard.saveState` (debounce ~800 ms) rồi `PUT /me/artifacts/{ref}/state`. Gặp 409
 *   thì lấy bản mới nhất của server và dựng lại artifact với state đó (`stateEpoch`), kèm thông báo.
 */

const STATE_DEBOUNCE_MS = 800;
/** Số lần gộp-rồi-lưu-lại liên tiếp sau 409 trước khi bỏ và lấy bản server. */
const MAX_MERGE_RETRIES = 3;

export interface WorkspaceData {
  loading: boolean;
  error: ApiError | null;
  layout: WorkspaceLayoutItem[];
  artifacts: ArtifactView[];
  templates: TemplateArtifactView[];
  states: Record<string, ArtifactStateView>;
  /** Tăng khi state của thẻ được thay bằng bản server (409): khóa React của thẻ đổi để dựng lại với state mới. */
  stateEpoch: Record<string, number>;
  /** Lỗi lưu gần nhất (bố cục đã quay về bản server) hoặc thông báo state vừa được thay. */
  saveError: ApiError | null;
  notice: 'state_replaced' | 'artifact_rebuilt' | null;
  clearMessages: () => void;
  /** Đổi bố cục (kéo thả, đổi cỡ, ẩn, thêm; gọi khi thả, không phải mỗi lần di chuột): UI đổi ngay rồi lưu. */
  changeLayout: (update: (items: WorkspaceLayoutItem[]) => WorkspaceLayoutItem[]) => void;
  pin: (fileId: string, prompt?: string) => Promise<ArtifactView>;
  rebuild: (artifactId: string, fileId: string, prompt?: string) => Promise<ArtifactView>;
  archive: (artifactId: string) => Promise<void>;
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

  // ---------- artifact cá nhân ----------
  /** Artifact vừa ghim / dựng lại / lưu trữ trong phiên này, áp lên bản đọc từ server tới khi server có bản mới hơn. */
  const [patches, setPatches] = useState<Record<string, ArtifactView>>({});
  useEffect(() => setPatches({}), [devUser]);
  const remember = (artifact: ArtifactView) => setPatches((current) => ({ ...current, [artifact.artifact_id]: artifact }));

  const artifacts = useMemo(() => {
    const fromServer = (data?.artifacts ?? []).map((artifact) => {
      const patch = patches[artifact.artifact_id];
      return patch && (patch.version > artifact.version || patch.updated_at >= artifact.updated_at) ? patch : artifact;
    });
    const known = new Set(fromServer.map((artifact) => artifact.artifact_id));
    const added = Object.values(patches).filter((artifact) => !known.has(artifact.artifact_id));
    return [...added, ...fromServer].filter((artifact) => !artifact.archived);
  }, [data, patches]);

  const pin = useCallback(async (fileId: string, prompt?: string) => {
    const created = await createArtifact({ file_id: fileId, add_to_layout: true, prompt: prompt ?? null }, { devUser });
    remember(created.artifact);
    adopt(created.layout);
    return created.artifact;
  }, [devUser, adopt]);

  const rebuild = useCallback(async (artifactId: string, fileId: string, prompt?: string) => {
    const changed = await addArtifactVersion(artifactId, { file_id: fileId, prompt: prompt ?? null }, { devUser });
    remember(changed.artifact);
    setNotice('artifact_rebuilt');
    return changed.artifact;
  }, [devUser]);

  const archive = useCallback(async (artifactId: string) => {
    const changed = await patchArtifact(artifactId, { archived: true }, { devUser });
    remember(changed.artifact);
    // Server đã gỡ artifact khỏi bố cục (version bố cục tăng): đọc lại để có mốc mới.
    reload();
  }, [devUser, reload]);

  // ---------- state thẻ ----------
  const [savedStates, setSavedStates] = useState<Record<string, ArtifactStateView>>({});
  const [stateEpoch, setStateEpoch] = useState<Record<string, number>>({});
  useEffect(() => { setSavedStates({}); setStateEpoch({}); }, [devUser]);
  const states = useMemo(() => {
    const merged: Record<string, ArtifactStateView> = { ...(data?.states ?? {}) };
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
      const saved = await saveArtifactState(ref, {
        state: pending.state, artifact_version: pending.revision, expected_version: expected,
      }, { devUser });
      savedVersions.current.set(ref, saved.version);
      setSavedStates((current) => ({ ...current, [ref]: saved }));
    } catch (cause) {
      const error = asApiError(cause);
      const current = error.status === 409 ? (error.details.current as ArtifactStateView | undefined) : undefined;
      if (current && error.code === 'version_conflict') {
        // Tab/máy khác vừa lưu state của thẻ này: lấy bản mới nhất của server, dựng lại thẻ với bản đó.
        savedVersions.current.set(ref, current.version);
        setSavedStates((states) => ({ ...states, [ref]: current }));
        setStateEpoch((epochs) => ({ ...epochs, [ref]: (epochs[ref] ?? 0) + 1 }));
        setNotice('state_replaced');
      } else if (error.code === 'artifact_version_conflict') {
        setNotice('artifact_rebuilt');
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
    loading: resource.loading, error: resource.error, layout, artifacts, templates: data?.template_artifacts ?? [], states,
    stateEpoch, saveError, notice, clearMessages, changeLayout, pin, rebuild, archive, saveState, reload,
  };
}

/** Mã lỗi của route workspace/artifact có câu riêng (i18n `intelligentWs.errors.*`); mã khác theo nhãn lỗi chung của API. */
const WORKSPACE_ERRORS = new Set([
  'not_an_artifact_file', 'artifact_html_invalid', 'too_many_artifacts', 'too_many_versions', 'layout_full', 'layout_invalid',
  'state_too_large', 'artifact_content_missing', 'file_deleted',
]);

export function workspaceErrorMessage(error: ApiError): string {
  return WORKSPACE_ERRORS.has(error.code) ? i18n.t(`intelligentWs.errors.${error.code}`) : describeApiError(error);
}

// ---------- HTML của artifact ----------

const htmlCache = new Map<string, Promise<string>>();

/** HTML của artifact theo (người, ref, sha256): đọc một lần mỗi version (`GET /me/artifacts/{ref}/content`), dùng lại khi đổi chỗ. */
export function useArtifactHtml(devUser: string, ref: string, sha256: string): { html: string | null; error: ApiError | null } {
  const key = `${devUser}|${ref}|${sha256}`;
  const [value, setValue] = useState<{ key: string; html: string | null; error: ApiError | null }>(
    { key, html: null, error: null });
  useEffect(() => {
    let active = true;
    let request = htmlCache.get(key);
    if (!request) {
      request = fetchArtifactContent(ref, { devUser });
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
export function clearArtifactHtmlCache(): void {
  htmlCache.clear();
}
