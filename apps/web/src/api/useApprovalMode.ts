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
 * Spec 140 §5: cùng bản ghi còn có ngôn ngữ của tài khoản (`locale`, để email/thông báo gửi đúng ngôn ngữ và máy khác
 * mở đúng ngôn ngữ) và preference thông báo kênh × nhóm (`notification_preferences`). Mỗi lần lưu chỉ gửi trường đổi
 * (server giữ trường không gửi). Spec 140 §8c: múi giờ riêng (`timezone`, IANA; null = theo trình duyệt).
 *
 * Một trạng thái dùng chung cho cả workspace: `App` dựng bằng `useApprovalModeState` và đưa qua `ApprovalModeContext`,
 * nên đổi ở chip cạnh ô nhập thì trang Cài đặt thấy ngay và ngược lại. Bấm đổi cập nhật ngay trên màn hình rồi mới lưu;
 * lưu lỗi (kể cả 409 khi đã đổi ở máy khác) thì tải lại bản của server và báo lỗi.
 */
import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';
import {
  asApiError,
  ApiError, getUserPreferences, saveUserPreferences, type AccountLocale, type ApprovalMode, type NotificationPreferences,
  type UpdateUserPreferencesCommand,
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
  /** Ngôn ngữ đã lưu cho tài khoản (null = chưa chọn, theo trình duyệt). */
  locale: AccountLocale | null;
  setLocale: (locale: AccountLocale) => Promise<void>;
  /** Múi giờ đã chọn (null = theo trình duyệt); `''` khi lưu = bỏ múi giờ riêng. */
  timezone: string | null;
  setTimezone: (timezone: string) => Promise<void>;
  /** Preference thông báo (null khi server chưa trả). */
  notifications: NotificationPreferences | null;
  setNotifications: (next: NotificationPreferences) => Promise<void>;
  /** Version preference trên server (0 = chưa lưu lần nào); thẻ "Bắt đầu" (Spec 140 §1) coi > 0 là đã chọn. */
  version: number;
}

/** Ngoài provider (test component lẻ): mặc định `auto`, đổi không làm gì. */
const DEFAULT_STATE: ApprovalModeState = {
  mode: 'auto', effective: 'auto', orgDisabled: false, loaded: false, saving: false, error: null,
  setMode: async () => {}, freebusyShared: true, setFreebusyShared: async () => {},
  locale: null, setLocale: async () => {}, timezone: null, setTimezone: async () => {}, notifications: null, setNotifications: async () => {}, version: 0,
};

export const ApprovalModeContext = createContext<ApprovalModeState>(DEFAULT_STATE);
export const useApprovalMode = () => useContext(ApprovalModeContext);

interface LocalPrefs {
  mode: ApprovalMode;
  freebusy: boolean | undefined;
  locale: AccountLocale | null;
  timezone: string | null;
  notifications: NotificationPreferences | null;
  version: number;
}
type PrefsChange = { mode?: ApprovalMode; freebusy?: boolean; locale?: AccountLocale; timezone?: string;
  notifications?: NotificationPreferences };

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
  const locale = current ? current.locale : server?.locale ?? null;
  const timezone = current ? current.timezone : server?.timezone ?? null;
  const notifications = current ? current.notifications : server?.notification_preferences ?? null;
  const version = current?.version ?? server?.version ?? 0;
  const orgDisabled = server?.org_auto_mode_disabled ?? false;
  const stateRef = useRef<LocalPrefs>({ mode, freebusy, locale, timezone, notifications, version });
  stateRef.current = { mode, freebusy, locale, timezone, notifications, version };

  /** PUT chỉ trường đổi (server giữ trường không gửi); màn hình đổi ngay, lỗi thì đọc lại bản server. */
  const save = useCallback(async (change: PrefsChange) => {
    const call = ++latest.current;
    const base = stateRef.current;
    const next: LocalPrefs = {
      mode: change.mode ?? base.mode,
      freebusy: change.freebusy ?? base.freebusy,
      locale: change.locale ?? base.locale,
      timezone: change.timezone === undefined ? base.timezone : change.timezone || null,
      notifications: change.notifications ?? base.notifications,
      version: base.version,
    };
    setLocal(next);
    setError(null);
    setSaving(true);
    try {
      const body: UpdateUserPreferencesCommand = { expected_version: next.version };
      if (change.mode !== undefined) body.approval_mode = change.mode;
      if (change.freebusy !== undefined) body.calendar_freebusy_shared = change.freebusy;
      if (change.locale !== undefined) body.locale = change.locale;
      if (change.timezone !== undefined) body.timezone = change.timezone;
      if (change.notifications !== undefined) {
        const { channels: { email, browser }, categories } = change.notifications;
        body.notification_preferences = { channels: { email, browser }, categories };
      }
      const saved = await saveUserPreferences(body, { devUser });
      if (call !== latest.current) return;
      setLocal({ mode: saved.approval_mode, freebusy: saved.calendar_freebusy_shared ?? next.freebusy,
        locale: saved.locale ?? next.locale, timezone: saved.timezone ?? null, notifications: saved.notification_preferences ?? next.notifications,
        version: saved.version });
    } catch (cause) {
      if (call !== latest.current) return;
      setLocal(null);
      setError(asApiError(cause));
      reload();
    } finally {
      if (call === latest.current) setSaving(false);
    }
  }, [devUser, reload]);

  const setMode = useCallback((next: ApprovalMode) => save({ mode: next }), [save]);
  const setFreebusyShared = useCallback((shared: boolean) => save({ freebusy: shared }), [save]);
  const setLocale = useCallback((next: AccountLocale) => save({ locale: next }), [save]);
  const setTimezone = useCallback((next: string) => save({ timezone: next }), [save]);
  const setNotifications = useCallback((next: NotificationPreferences) => save({ notifications: next }), [save]);

  return useMemo(() => ({
    mode, effective: orgDisabled ? 'plan_first' : mode, orgDisabled, loaded: Boolean(server), saving, error, setMode,
    freebusyShared: freebusy ?? true, setFreebusyShared, locale, setLocale, timezone, setTimezone, notifications,
    setNotifications, version,
  }), [mode, orgDisabled, server, saving, error, setMode, freebusy, setFreebusyShared, locale, setLocale, timezone,
    setTimezone, notifications, setNotifications, version]);
}
