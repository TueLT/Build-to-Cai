/**
 * Chế độ duyệt của người dùng (Spec 054 §1): `auto` (Tự động, mặc định) hoặc `plan_first` (Duyệt kế hoạch trước).
 * Lưu trên server theo tài khoản (`GET/PUT /me/preferences`, có `expected_version`), dùng được trên mọi máy; áp cho
 * request kế tiếp (request đang chạy giữ chế độ đã pin). Admin org tắt `auto` thì chế độ hiệu lực là `plan_first` và
 * không đổi được (`orgDisabled`).
 *
 * Một trạng thái dùng chung cho cả workspace: `App` dựng bằng `useApprovalModeState` và đưa qua `ApprovalModeContext`,
 * nên đổi ở chip cạnh ô nhập thì trang Cài đặt thấy ngay và ngược lại. Bấm đổi cập nhật ngay trên màn hình rồi mới lưu;
 * lưu lỗi (kể cả 409 khi đã đổi ở máy khác) thì tải lại bản của server và báo lỗi.
 */
import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';
import { ApiError, getUserPreferences, saveUserPreferences, type ApprovalMode } from './client';
import { useApiResource } from './useApiResource';

export interface ApprovalModeState {
  /** Lựa chọn của người dùng (chưa chọn = `auto`). */
  mode: ApprovalMode;
  /** Chế độ request mới sẽ chạy (`plan_first` khi org tắt `auto`). */
  effective: ApprovalMode;
  orgDisabled: boolean;
  loaded: boolean;
  saving: boolean;
  error: ApiError | null;
  setMode: (mode: ApprovalMode) => Promise<void>;
}

/** Ngoài provider (test component lẻ): mặc định `auto`, đổi không làm gì. */
const DEFAULT_STATE: ApprovalModeState = {
  mode: 'auto', effective: 'auto', orgDisabled: false, loaded: false, saving: false, error: null,
  setMode: async () => {},
};

export const ApprovalModeContext = createContext<ApprovalModeState>(DEFAULT_STATE);
export const useApprovalMode = () => useContext(ApprovalModeContext);

export function useApprovalModeState(devUser: string): ApprovalModeState {
  const resource = useApiResource((signal) => getUserPreferences({ devUser, signal }), [devUser], undefined,
    `me-preferences:${devUser}`);
  const [local, setLocal] = useState<{ mode: ApprovalMode; version: number } | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [saving, setSaving] = useState(false);
  const latest = useRef(0);
  const { reload } = resource;

  const server = resource.data;
  // Bản server mới hơn (đổi ở máy khác rồi tải lại) thắng bản vừa bấm ở đây.
  const current = local && !(server && server.version > local.version) ? local : null;
  const mode = current?.mode ?? server?.approval_mode ?? 'auto';
  const version = current?.version ?? server?.version ?? 0;
  const orgDisabled = server?.org_auto_mode_disabled ?? false;
  const versionRef = useRef(version);
  versionRef.current = version;

  const setMode = useCallback(async (next: ApprovalMode) => {
    const call = ++latest.current;
    setLocal({ mode: next, version: versionRef.current });
    setError(null);
    setSaving(true);
    try {
      const saved = await saveUserPreferences({ approval_mode: next, expected_version: versionRef.current }, { devUser });
      if (call !== latest.current) return;
      setLocal({ mode: saved.approval_mode, version: saved.version });
    } catch (cause) {
      if (call !== latest.current) return;
      setLocal(null);
      setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
      reload();
    } finally {
      if (call === latest.current) setSaving(false);
    }
  }, [devUser, reload]);

  return useMemo(() => ({
    mode, effective: orgDisabled ? 'plan_first' : mode, orgDisabled, loaded: Boolean(server), saving, error, setMode,
  }), [mode, orgDisabled, server, saving, error, setMode]);
}
