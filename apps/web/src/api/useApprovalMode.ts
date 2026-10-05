/**
 * Chế độ duyệt của người dùng (Spec 054 §1): `auto` (Tự động, mặc định) hoặc `plan_first` (Duyệt kế hoạch trước).
 * Lưu trên server theo tài khoản (`GET/PUT /me/preferences`, có `expected_version`), dùng được trên mọi máy; áp cho
 * request kế tiếp (request đang chạy giữ chế độ đã pin). Admin org tắt `auto` thì chế độ hiệu lực là `plan_first` và
 * không đổi được (`orgDisabled`).
 *
 * Cùng bản ghi preference còn có công tắc "Cho đồng nghiệp xem lúc rảnh/bận" (Spec 057 Q14,
 * `calendar_freebusy_shared`, mặc định bật) — giữ chung một trạng thái/version ở đây để hai chỗ lưu không giẫm
 * `expected_version` của nhau (409).
 *
 * Một trạng thái dùng chung cho cả workspace: `App` dựng bằng `useApprovalModeState` và đưa qua `ApprovalModeContext`,
 * nên đổi ở chip cạnh ô nhập thì trang Cài đặt thấy ngay và ngược lại. Bấm đổi cập nhật ngay trên màn hình rồi mới lưu;
 * lưu lỗi (kể cả 409 khi đã đổi ở máy khác) thì tải lại bản của server và báo lỗi.
 */
import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';
import {
  ApiError, getUserPreferences, saveUserPreferences, type ApprovalMode, type UpdateUserPreferencesCommand,
} from './client';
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
  /** Spec 057 Q14: cho đồng nghiệp xem khối bận khi tìm giờ họp (chưa có trên server = mặc định bật). */
  freebusyShared: boolean;
  setFreebusyShared: (shared: boolean) => Promise<void>;
}

/** Ngoài provider (test component lẻ): mặc định `auto`, đổi không làm gì. */
const DEFAULT_STATE: ApprovalModeState = {
  mode: 'auto', effective: 'auto', orgDisabled: false, loaded: false, saving: false, error: null,
  setMode: async () => {}, freebusyShared: true, setFreebusyShared: async () => {},
};

export const ApprovalModeContext = createContext<ApprovalModeState>(DEFAULT_STATE);
export const useApprovalMode = () => useContext(ApprovalModeContext);

interface LocalPrefs { mode: ApprovalMode; freebusy: boolean | undefined; version: number }

export function useApprovalModeState(devUser: string): ApprovalModeState {
  const resource = useApiResource((signal) => getUserPreferences({ devUser, signal }), [devUser], undefined,
    `me-preferences:${devUser}`);
  const [local, setLocal] = useState<LocalPrefs | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [saving, setSaving] = useState(false);
  const latest = useRef(0);
  const { reload } = resource;

  const server = resource.data;
  // Bản server mới hơn (đổi ở máy khác rồi tải lại) thắng bản vừa bấm ở đây.
  const current = local && !(server && server.version > local.version) ? local : null;
  const mode = current?.mode ?? server?.approval_mode ?? 'auto';
  // `undefined` = server chưa trả field (backend chưa có Spec 057): không gửi lại, hiện mặc định bật.
  const freebusy = current ? current.freebusy : server?.calendar_freebusy_shared;
  const version = current?.version ?? server?.version ?? 0;
  const orgDisabled = server?.org_auto_mode_disabled ?? false;
  const stateRef = useRef({ mode, freebusy, version });
  stateRef.current = { mode, freebusy, version };

  /** PUT cả bản ghi (giá trị hiện hành + phần đổi) để PUT hợp lệ dù backend coi field nào là bắt buộc. */
  const save = useCallback(async (change: { mode?: ApprovalMode; freebusy?: boolean }) => {
    const call = ++latest.current;
    const base = stateRef.current;
    const next: LocalPrefs = {
      mode: change.mode ?? base.mode,
      freebusy: change.freebusy ?? base.freebusy,
      version: base.version,
    };
    setLocal(next);
    setError(null);
    setSaving(true);
    try {
      const body: UpdateUserPreferencesCommand = { approval_mode: next.mode, expected_version: next.version };
      if (next.freebusy !== undefined) body.calendar_freebusy_shared = next.freebusy;
      const saved = await saveUserPreferences(body, { devUser });
      if (call !== latest.current) return;
      setLocal({ mode: saved.approval_mode, freebusy: saved.calendar_freebusy_shared ?? next.freebusy,
        version: saved.version });
    } catch (cause) {
      if (call !== latest.current) return;
      setLocal(null);
      setError(cause instanceof ApiError ? cause : new ApiError(0, { message: String(cause) }));
      reload();
    } finally {
      if (call === latest.current) setSaving(false);
    }
  }, [devUser, reload]);

  const setMode = useCallback((next: ApprovalMode) => save({ mode: next }), [save]);
  const setFreebusyShared = useCallback((shared: boolean) => save({ freebusy: shared }), [save]);

  return useMemo(() => ({
    mode, effective: orgDisabled ? 'plan_first' : mode, orgDisabled, loaded: Boolean(server), saving, error, setMode,
    freebusyShared: freebusy ?? true, setFreebusyShared,
  }), [mode, orgDisabled, server, saving, error, setMode, freebusy, setFreebusyShared]);
}
