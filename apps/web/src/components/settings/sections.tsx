import { lazy, type ReactNode } from 'react';
import { Bell, Building2, ChartColumn, Cpu, Database, Globe, KeyRound, ListChecks, MessageSquare, Monitor, MonitorSmartphone, Plug, SlidersHorizontal, UserRound, type IconNode } from 'lucide';
import { useAccessFlag } from '../../api/useAccess';
import { useAccount } from './accountContext';

// Registry nằm trong bundle đầu (thanh bên, bảng lệnh đọc danh sách mục), nên trang của từng mục là chunk riêng, tải khi
// mở mục (Spec 140 D16, ngân sách E5). Import thẳng trang ở đây kéo mọi màn Cài đặt và Kết nối vào JS ban đầu.
const settingsView = () => import('../workspace/SettingsView');
const ProfileSettings = lazy(() => import('./ProfileSettings').then((m) => ({ default: m.ProfileSettings })));
const PreferencesSettings = lazy(() => import('./PreferencesSettings').then((m) => ({ default: m.PreferencesSettings })));
const NotificationSettings = lazy(() => import('./NotificationSettings').then((m) => ({ default: m.NotificationSettings })));
const ComputerSettings = lazy(() => import('./ComputerSettings').then((m) => ({ default: m.ComputerSettings })));
const ComputerPolicySettings = lazy(() => import('./ComputerPolicySettings')
  .then((m) => ({ default: m.ComputerPolicySettings })));
const ConnectionsView = lazy(() => import('../workspace/ConnectionsView').then((m) => ({ default: m.ConnectionsView })));
const ApprovalModeSettings = lazy(() => settingsView().then((m) => ({ default: m.ApprovalModeSettings })));
const ChatAppearanceSettings = lazy(() => settingsView().then((m) => ({ default: m.ChatAppearanceSettings })));
const SessionsSettings = lazy(() => import('./SessionsSettings').then((m) => ({ default: m.SessionsSettings })));
const ModelSettingsPanel = lazy(() => settingsView().then((m) => ({ default: m.ModelSettingsPanel })));
const ProviderKeySettings = lazy(() => import('./ProviderKeySettings').then((m) => ({ default: m.ProviderKeySettings })));
const UsageSettings = lazy(() => import('./UsageSettings').then((m) => ({ default: m.UsageSettings })));
const DataSettings = lazy(() => import('./DataSettings').then((m) => ({ default: m.DataSettings })));
const ApprovalRulesSettings = lazy(() => import('./ApprovalRulesSettings').then((m) => ({ default: m.ApprovalRulesSettings })));
const OrgSettings = lazy(() => import('./OrgSettings').then((m) => ({ default: m.OrgSettings })));

export type SettingsGroup = 'personal' | 'org';

/**
 * Một mục của Cài đặt (Spec 140 §4). Thêm mục mới = thêm một dòng vào `SETTINGS_SECTIONS`: route `/settings/<path>`,
 * nhãn ở `settings.nav.<id>` (vi và en), icon lucide, nội dung (component `lazy` ở trên). `useVisible` là hook probe quyền/API của mục: `null` khi
 * đang probe, `false` thì mục ẩn và mở thẳng URL chuyển về trang đầu của Cài đặt. Hook được gọi ở mọi lần render theo
 * đúng thứ tự của danh sách, nên danh sách phải cố định (không thêm/bớt lúc chạy).
 */
export interface SettingsSection {
  id: string;
  path: string;
  group: SettingsGroup;
  icon: IconNode;
  render: (props: { devUser: string }) => ReactNode;
  useVisible?: (devUser: string) => boolean | null;
}

const always = () => true;
function useGoogleSession(): boolean { return useAccount()?.authMethod === 'google'; }
// Mục của tổ chức hiện theo cờ của `GET /me/access` (Spec 140 PR 8b); `null` = chưa biết.
function useModelSettingsAccess(devUser: string) { return useAccessFlag(devUser, 'model_settings'); }
function useProviderKeysAccess(devUser: string) { return useAccessFlag(devUser, 'provider_keys'); }
/** Chi phí và hạn mức: cùng quyền `admin.view` với dashboard Quản trị. */
function useUsageAccess(devUser: string) { return useAccessFlag(devUser, 'admin'); }
function useDataSettingsAccess(devUser: string) { return useAccessFlag(devUser, 'data_export'); }
function useComputerPolicyAccess(devUser: string) { return useAccessFlag(devUser, 'computer_policy'); }
function useOrgSettingsAccess(devUser: string) { return useAccessFlag(devUser, 'org_settings'); }

export const SETTINGS_SECTIONS: readonly SettingsSection[] = [
  { id: 'profile', path: 'profile', group: 'personal', icon: UserRound, render: () => <ProfileSettings /> },
  { id: 'preferences', path: 'preferences', group: 'personal', icon: SlidersHorizontal, render: () => <PreferencesSettings /> },
  { id: 'notifications', path: 'notifications', group: 'personal', icon: Bell, render: () => <NotificationSettings /> },
  // Kết nối luôn hiện (Spec 032: phần "Tài khoản của bạn" cho mọi member; phần quản trị tự ẩn khi GET /connectors 403).
  { id: 'connectors', path: 'connectors', group: 'personal', icon: Plug,
    render: ({ devUser }) => <ConnectionsView devUser={devUser} /> },
  // Spec 171 §4: máy tính của agent của chính người dùng — máy đang chạy, mật khẩu đã lưu, đặt lại.
  { id: 'computer', path: 'computer', group: 'personal', icon: Monitor,
    render: ({ devUser }) => <ComputerSettings devUser={devUser} /> },
  // Spec 167: quy tắc duyệt (của mình, theo ứng dụng; của tổ chức cho người quản trị) dưới chế độ duyệt.
  { id: 'approval', path: 'approval', group: 'personal', icon: ListChecks,
    render: ({ devUser }) => <div className="space-y-10"><ApprovalModeSettings /><ApprovalRulesSettings devUser={devUser} /></div> },
  { id: 'appearance', path: 'appearance', group: 'personal', icon: MessageSquare, render: () => <ChatAppearanceSettings /> },
  // Spec 112 §4: phiên đăng nhập chỉ có với đăng nhập Google (người mẫu không có dòng phiên).
  { id: 'sessions', path: 'sessions', group: 'personal', icon: MonitorSmartphone, render: () => <SessionsSettings />,
    useVisible: useGoogleSession },
  // Spec 177 §3: múi giờ, giờ làm việc, hạn duyệt của tổ chức, chỉ admin ở org gốc (GET /settings/organization trả 200).
  { id: 'organization', path: 'organization', group: 'org', icon: Building2,
    render: ({ devUser }) => <OrgSettings devUser={devUser} />, useVisible: useOrgSettingsAccess },
  // Spec 033: thiết lập model của org, chỉ khi GET /settings/model trả 200 (`agent.configure` trên mọi agent).
  { id: 'model', path: 'model', group: 'org', icon: Cpu, render: ({ devUser }) => <ModelSettingsPanel devUser={devUser} />,
    useVisible: useModelSettingsAccess },
  // Spec 121: khóa API riêng của tổ chức, chỉ khi GET /settings/provider-keys trả 200 (`connector.manage` ở org gốc).
  { id: 'providers', path: 'providers', group: 'org', icon: KeyRound,
    render: ({ devUser }) => <ProviderKeySettings devUser={devUser} />, useVisible: useProviderKeysAccess },
  // Spec 172 §4: chính sách mạng và quản lý máy tính của agent trong org, chỉ khi GET /computer/policy không trả 403 (admin).
  { id: 'computerPolicy', path: 'computer-network', group: 'org', icon: Globe,
    render: ({ devUser }) => <ComputerPolicySettings devUser={devUser} />, useVisible: useComputerPolicyAccess },
  // Spec 122: chi phí model và hạn mức tháng, chỉ khi GET /settings/usage trả 200 (`admin.view`).
  { id: 'usage', path: 'usage', group: 'org', icon: ChartColumn,
    render: ({ devUser }) => <UsageSettings devUser={devUser} />, useVisible: useUsageAccess },
  // Spec 113: xuất dữ liệu và xóa tổ chức, chỉ khi GET /org/deletion trả 200 (`role.manage` ở org gốc).
  { id: 'data', path: 'data', group: 'org', icon: Database,
    render: ({ devUser }) => <DataSettings devUser={devUser} />, useVisible: useDataSettingsAccess },
];

export const SETTINGS_GROUPS: readonly SettingsGroup[] = ['personal', 'org'];

/** Mục hiện được (probe xong và cho phép) và còn đang probe, theo đúng thứ tự registry. */
export function useSettingsSections(devUser: string): { visible: SettingsSection[]; pending: boolean } {
  const states = SETTINGS_SECTIONS.map((section) => (section.useVisible ?? always)(devUser));
  return {
    visible: SETTINGS_SECTIONS.filter((_, index) => states[index] === true),
    pending: states.some((state) => state === null),
  };
}
