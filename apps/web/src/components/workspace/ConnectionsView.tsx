import { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Plus, Search } from 'lucide';
import {
  asApiError,
  ApiError,
  deleteMyAccount,
  disableConnector,
  enableConnector,
  listConnectors,
  listMyConnectors,
  previewConnectorTools,
  setConnectorAccountMode,
  startConnectorAccountLink,
  startMyAccountLink,
  unlinkConnectorAccount,
  type AccountMode,
  type ConnectorPreviewView,
  type ConnectorReceipt,
  type ConnectorView,
  type MyAccountUnlinkReceipt,
  type MyConnectorView,
} from '../../api/client';
import { useApiResource, type ApiResource } from '../../api/useApiResource';
import { useAccessFlag } from '../../api/useAccess';
import { useApprovalMode } from '../../api/useApprovalMode';
import { ApiErrorBanner } from '../common/ApiStateBanner';
import { toast } from '../common/Toaster';
import { LoadingRegion } from '../common/Loading';
import { Modal } from '../common/Modal';
import { MorphIcon } from '../common/MorphIcon';
import { accountName, ConnectedAccounts, HEALTH_TONE, isMultiAccount, pickerNotice } from './ConnectedAccounts';
import { ConnectorTile } from './connectorLogo';
import { relayOAuthReturn, type OAuthReturn } from './connectWindow';
import { MyConsentsSection } from './MyConsents';

/**
 * Mục "Kết nối" trong Cài đặt (`/settings/connectors`; Spec 016 §5, Spec 018 §5, Spec 032): hai phần.
 *
 * - **Tài khoản của bạn** (Spec 032): mọi member đều thấy — kết nối/ngắt tài khoản cá nhân (Google…) của
 *   chính mình cho connector `user_oauth` (route `/connectors/my`, owner rule S2 trên principal của mình). Dưới đó
 *   "Agent được dùng tài khoản của bạn" (Spec 164 §4): đồng ý cho agent dùng tài khoản riêng, Thu hồi.
 * - **Quản lý connector** (Spec 016): chỉ hiện khi `GET /connectors` trả 200 (`connector.manage`) — danh mục
 *   connector MCP dạng lưới thẻ với hai tab "Của org" / "Khám phá" và ô tìm kiếm; thẻ có ＋ để Kết nối (xem trước
 *   tool rồi xác nhận), bấm thẻ mở chi tiết. Không có nút thêm connector theo URL: allowlist là danh mục của
 *   deployment (`CAI_MCP_DIRECTORY_FILE`).
 *
 * Connector có `account` (danh mục khai `org_oauth`, ví dụ Google): Kết nối = cảnh báo tài khoản dùng chung → trình
 * duyệt sang màn đăng nhập; connector `user_oauth` không có tài khoản org — "bật" là chọn tool, còn tài khoản cá
 * nhân từng người tự liên kết ở phần trên. Kết quả OAuth quay về trang này với
 * `?connector=<id>&oauth=connected|denied|error`; cAI không thấy token.
 *
 * Spec 092: connector **đang được dùng** (Template này có binding, hoặc định nghĩa khác của org dùng nó —
 * `used_elsewhere`) thì Kết nối / Kết nối lại chỉ đăng nhập (giữ binding), Ngắt kết nối chỉ ngắt tài khoản (agent giữ
 * tool), và hộp thoại chọn tool là nút riêng "Thêm tool vào Template này" khi Template này chưa bind.
 *
 * Spec 130 §9.2: server theo chuẩn connector có nhiều tài khoản mỗi connector — chi tiết connector và thẻ cá nhân liệt
 * kê từng tài khoản với trạng thái sức khỏe, Kết nối lại đúng tài khoản, Đặt làm mặc định, Ngắt một tài khoản, Thêm tài
 * khoản (`ConnectedAccounts`). Server cũ (một tài khoản) giữ giao diện một dòng như trước.
 *
 * Spec 175 §5: connector có cả hai loại tài khoản (Google) có dòng "Agent dùng tài khoản nào" trong chi tiết: Của từng
 * người (mỗi người tự kết nối, `account.kind: user`) hoặc Dùng chung của tổ chức (`kind: org`). Đổi chế độ qua hộp xác
 * nhận, không ngắt tài khoản nào. Ở chế độ Dùng chung, phần cá nhân chỉ còn nút ngắt tài khoản riêng cũ.
 */

interface ConnectionsViewProps {
  devUser: string;
  /** Chuyển trình duyệt sang trang đăng nhập của nhà cung cấp (test thay bằng hàm giả). */
  navigateExternal?: (url: string) => void;
}

/** `mismatch`: Spec 057 (sửa 06/10/2026) — đã chọn tài khoản Google khác tài khoản đã liên kết; câu báo cần email
 * yêu cầu (`expected_email` của `/connectors/my`) nên dựng lúc hiển thị. */
type Notice = { tone: 'ok' | 'warn'; text: string; mismatch?: boolean };
const ACCOUNT_MISMATCH = 'account_mismatch';

const REACHABILITY_TONE: Record<string, string> = { reachable: 'green', unreachable: 'red', blocked: 'red', misconfigured: 'amber' };
const UNUSABLE_REACHABILITY = ['unreachable', 'blocked', 'misconfigured'];
const ACCOUNT_TONE: Record<string, string> = { connected: 'green', reauth_required: 'red', not_connected: '', unavailable: 'amber' };

type Tab = 'yours' | 'discover';
const TABS: Tab[] = ['yours', 'discover'];
/** Spec 092: Template này có binding của connector, hoặc định nghĩa khác của org (Template của space) dùng nó. */
const inUse = (item: ConnectorView) => item.enabled || (item.used_elsewhere ?? []).length > 0;
/** "Của org": connector đang được dùng, hoặc đã có tài khoản của org (kể cả cần kết nối lại) mà chưa dùng. */
const isYours = (item: ConnectorView) => inUse(item)
  || item.account?.status === 'connected' || item.account?.status === 'reauth_required';
/** Agent của Template này dùng tool của connector (trực tiếp hoặc qua effect). */
const boundAgents = (item: ConnectorView) => [...new Set(item.tools.flatMap((tool) => tool.bound_agents))].sort();
/** Nút tên connector phủ cả thẻ (after:inset-0) để bấm vào đâu trên thẻ cũng mở chi tiết. */
const STRETCHED_BUTTON = "block max-w-full truncate text-left text-[15px] font-semibold after:absolute after:inset-0 after:rounded-xl after:content-[''] focus-visible:outline-none focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:outline-[var(--ring)]";


function defaultNavigate(url: string) {
  window.location.assign(url);
}

/** Kết quả mà server của connector gắn trên URL khi đưa trình duyệt về trang này: luồng đăng nhập (`oauth=…`) hoặc
 * trang chọn file (`picker=picked&count=&skipped=&account=`, Spec 131 §5). */
function readOAuthReturn(): OAuthReturn | null {
  const params = new URLSearchParams(window.location.search);
  const connector = params.get('connector');
  if (connector && params.get('picker') === 'picked') {
    const number = (key: string) => Math.max(0, Number.parseInt(params.get(key) ?? '0', 10) || 0);
    return { connector, result: 'picked', reason: null, count: number('count'), skipped: number('skipped'),
      account: params.get('account') };
  }
  const result = params.get('oauth');
  return result && connector ? { connector, result, reason: params.get('reason') } : null;
}

/** Xóa tham số kết quả khỏi thanh địa chỉ để tải lại trang không lặp thông báo. */
function clearOAuthReturn() {
  const params = new URLSearchParams(window.location.search);
  for (const key of ['oauth', 'connector', 'reason', 'account', 'picker', 'count', 'skipped']) params.delete(key);
  const query = params.toString();
  window.history.replaceState(window.history.state, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`);
}

/** Phần quản trị chỉ hiện khi có `connector.manage` (`/me/access`, Spec 140 PR 8b); trang vẫn hiện phần cá nhân (Spec 032). */
export function useConnectionsAccess(devUser: string): boolean {
  return useAccessFlag(devUser, 'connectors_admin') === true;
}

export function ConnectionsView({ devUser, navigateExternal = defaultNavigate }: ConnectionsViewProps) {
  const { t } = useTranslation();
  const [returned, setReturned] = useState<OAuthReturn | null>(readOAuthReturn);
  // Kết quả quay về từ OAuth: toast một lần khi trang mở (câu "khác tài khoản" cần email nên chờ danh sách tải xong).
  const returnedOnOpen = useRef(returned);
  const announced = useRef(false);
  // Bản đệm theo người dùng (stale-while-revalidate): tải lại sau khi đổi tài khoản hay chọn file không thay cả mục
  // bằng "đang tải" (mất trạng thái của dòng tài khoản, ví dụ danh sách file vừa chọn đang mở).
  const my = useApiResource((signal) => listMyConnectors({ devUser, signal }), [devUser], undefined,
    `connectors:my:${devUser}`);
  const admin = useConnectionsAccess(devUser);

  // Spec 137: trang mở trong cửa sổ đăng nhập của thẻ "Kết nối" ở hội thoại → kết quả về cửa sổ đó, cửa sổ này tự đóng.
  useEffect(() => {
    const opened = returnedOnOpen.current;
    if (opened && relayOAuthReturn(opened)) announced.current = true;
  }, []);
  useEffect(() => {
    if (readOAuthReturn()) clearOAuthReturn();
  }, []);
  useEffect(() => {
    const opened = returnedOnOpen.current;
    if (!opened || announced.current) return;
    const result = returnNotice(opened, t);
    if (result.mismatch && !my.data) return;
    announced.current = true;
    if (result.mismatch) {
      // Tài khoản cá nhân Google phải đúng email đã liên kết (Spec 057); còn lại là kết nối lại đúng một tài khoản
      // (Spec 130) bằng danh tính khác — server giữ nguyên tài khoản cũ.
      const personal = my.data?.items.some((entry) => entry.connector_id === opened.connector);
      toast(personal && my.data?.expected_email
        ? t('connections.account.returnMismatch', { email: my.data.expected_email })
        : t('connections.account.returnWrongAccount'), { severity: 'warning' });
    }
    else toast(result.text, { severity: result.tone === 'ok' ? 'success' : 'error' });
  }, [my.data, t]);
  // Kết quả một thao tác connector: ok → xanh lá, còn lại (không gỡ được tài khoản…) → đỏ.
  const notify = (result: Notice) => { toast(result.text, { severity: result.tone === 'ok' ? 'success' : 'error' }); };

  // Quay về từ màn đăng nhập: connector cá nhân (Spec 032) → reload trạng thái của mình; connector org → giao
  // cho phần quản trị (autoConnectId) để mở hộp thoại chọn tool như Spec 016.
  const inMy = returned && my.data?.items.some((entry) => entry.connector_id === returned.connector);
  const [autoConnectId, setAutoConnectId] = useState<string | null>(null);
  useEffect(() => {
    if (!returned || !my.data) return;
    // Quay về từ trang chọn file (cùng tab, khi trình duyệt chặn cửa sổ con): trang vừa tải nên dữ liệu đã mới.
    if (returned.result === 'picked') {
      setReturned(null);
      return;
    }
    if (inMy) {
      my.reload();
      setReturned(null);
    } else if (admin) {
      setAutoConnectId(returned.connector);
      setReturned(null);
    }
  }, [returned, my.data, admin]);

  return (
    <div className="max-w-4xl space-y-8">
      <MyAccountsSection devUser={devUser} resource={my} navigate={navigateExternal} onNotice={notify} />
      {admin && <AdminConnectorsSection devUser={devUser} navigate={navigateExternal} onNotice={notify}
        autoConnectId={autoConnectId} onAutoConnectDone={() => setAutoConnectId(null)} onModeChanged={my.reload} />}
    </div>
  );
}

function returnNotice(returned: OAuthReturn, t: (key: string, options?: Record<string, unknown>) => string): Notice {
  if (returned.result === 'picked') return pickerNotice(returned, t);
  if (returned.result === 'connected') return { tone: 'ok', text: t('connections.account.returnConnected') };
  if (returned.result === 'denied') return { tone: 'warn', text: t('connections.account.returnDenied') };
  if (returned.reason === ACCOUNT_MISMATCH) return { tone: 'warn', text: '', mismatch: true };
  return { tone: 'warn', text: t('connections.account.returnError', { reason: returned.reason ?? 'error' }) };
}



// --- Tài khoản của bạn (Spec 032) ---

type MyConnectorsData = { template_version: number; subject: string; items: MyConnectorView[]; expected_email?: string | null };

function MyAccountsSection({ devUser, resource, navigate, onNotice }: {
  devUser: string;
  resource: ApiResource<MyConnectorsData>;
  navigate: (url: string) => void;
  onNotice: (notice: Notice) => void;
}) {
  const { t } = useTranslation();
  const [linking, setLinking] = useState<{ connector: MyConnectorView; accountId?: string } | null>(null);
  const [unlinking, setUnlinking] = useState<MyConnectorView | null>(null);
  const data = resource.data;
  if (resource.error) return <ApiErrorBanner error={resource.error} onRetry={resource.reload} />;
  if (resource.loading || !data) return <LoadingRegion loading label={t('connections.loading')} />;
  return (
    <section className="space-y-3" aria-label={t('connections.my.title')}>
      <h2 className="text-base font-semibold">{t('connections.my.title')}</h2>
      {/* Một khung chung: connector cá nhân rồi công tắc rảnh/bận (dựa trên lịch của tài khoản Google ở trên). */}
      <div className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)] bg-[var(--card)]">
        {data.items.length === 0 ? (
          <p className="p-4 text-sm text-[var(--muted-foreground)]">{t('connections.my.empty')}</p>
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {data.items.map((item) => (
              <li key={item.connector_id}>
                <MyConnectorCard item={item} showName={data.items.length > 1} devUser={devUser}
                  onLink={(accountId) => setLinking({ connector: item, accountId })}
                  onUnlink={() => setUnlinking(item)}
                  onAccountsChanged={(message) => { if (message) onNotice({ tone: 'ok', text: message }); resource.reload(); }} />
              </li>
            ))}
          </ul>
        )}
        <FreebusyToggle />
      </div>
      {data.items.length > 0 && <MyConsentsSection devUser={devUser} />}
      {linking && (
        <MyLinkDialog devUser={devUser} connector={linking.connector} accountId={linking.accountId}
          expectedEmail={data.expected_email ?? null} onClose={() => setLinking(null)} navigate={navigate} />
      )}
      {unlinking && (
        <MyUnlinkDialog devUser={devUser} connector={unlinking} onClose={() => setUnlinking(null)}
          onDone={(receipt) => {
            setUnlinking(null);
            onNotice({ tone: receipt.revoked ? 'ok' : 'warn',
              text: t(receipt.revoked ? 'connections.my.unlinked' : 'connections.account.unlinkFailed') });
            resource.reload();
          }} />
      )}
    </section>
  );
}

/**
 * Spec 057 Q14: công tắc của chính người dùng — cho đồng nghiệp (A01 khi họ đặt họp) hỏi khối bận trên
 * lịch của mình. Mặc định bật; admin không bật/tắt hộ. Lưu vào preference (`calendar_freebusy_shared`) qua trạng thái
 * dùng chung với chế độ duyệt (cùng bản ghi, cùng version).
 */
function FreebusyToggle() {
  const { t } = useTranslation();
  const prefs = useApprovalMode();
  const labelId = useId();
  const helpId = useId();
  return (
    <div className="space-y-2 p-4">
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0 space-y-0.5">
          <p id={labelId} className="text-sm font-medium">{t('connections.my.freebusy.label')}</p>
          <p id={helpId} className="text-xs text-[var(--muted-foreground)]">{t('connections.my.freebusy.help')}</p>
        </div>
        <button type="button" role="switch" className="toggle-switch" aria-labelledby={labelId} aria-describedby={helpId}
          aria-checked={prefs.freebusyShared} disabled={prefs.saving}
          onClick={() => void prefs.setFreebusyShared(!prefs.freebusyShared)} />
      </div>
      {prefs.error && <ApiErrorBanner error={prefs.error} />}
    </div>
  );
}

function MyConnectorCard({ item, showName, devUser, onLink, onUnlink, onAccountsChanged }: {
  item: MyConnectorView; showName: boolean; devUser: string; onLink: (accountId?: string) => void; onUnlink: () => void;
  onAccountsChanged: (message: string | null) => void;
}) {
  const { t } = useTranslation();
  const account = item.account;
  if (item.account_mode === 'shared') return <MySharedModeCard item={item} showName={showName} onUnlink={onUnlink} />;
  // Spec 130: server nhiều tài khoản — danh sách tài khoản thay cho dòng trạng thái và hai nút của server cũ.
  const multi = isMultiAccount(account.accounts);
  const writeMissing = !multi && item.allow_write && account.status === 'connected' && account.write_access === false;
  // Phần của chính người dùng: không lặp tên connector và cấu hình của admin (đã bật, mức rủi ro, cho phép ghi) —
  // tên chỉ hiện khi có nhiều connector cá nhân; "Chưa bật" vẫn hiện vì giải thích vì sao agent chưa dùng được.
  return (
    <section className="space-y-2.5 p-4" aria-label={item.name}>
      <div className="flex flex-wrap items-center gap-3">
        <ConnectorTile id={item.connector_id} name={item.name} description={item.description} />
        <div className="min-w-0 flex-1 space-y-1">
          {showName && <h3 className="text-sm font-semibold">{item.name}</h3>}
          <p className="text-xs flex flex-wrap items-center gap-2">
            {!multi && (
              <>
                <span className="text-[var(--muted-foreground)]">{t('connections.account.label')}:</span>
                <span className={`badge ${ACCOUNT_TONE[account.status] ?? ''}`}>
                  {account.status === 'connected' && accountName(account)
                    ? t('connections.account.connectedAs', { email: accountName(account) })
                    : t(`connections.account.status.${account.status}`)}
                </span>
              </>
            )}
            {!item.enabled && <span className="badge">{t('connections.my.disabledByAdmin')}</span>}
          </p>
        </div>
        {/* Một tài khoản: nút nằm cùng hàng với trạng thái (điện thoại thì xuống dòng), không đứng riêng một hàng trống. */}
        {!multi && (item.enabled || account.status !== 'not_connected') && (
          <div className="ml-auto flex gap-2">
            {account.status !== 'not_connected' && (
              <button type="button" className="btn" onClick={onUnlink}>{t('connections.disconnect')}</button>
            )}
            {item.enabled && (
              <button type="button" className="btn primary" onClick={() => onLink()}>
                {account.status === 'reauth_required' ? t('connections.account.reconnect')
                  : writeMissing ? t('connections.account.reconnectForWrite') : t('connections.connect')}
              </button>
            )}
          </div>
        )}
      </div>
      {writeMissing && <p role="note" className="text-xs text-[var(--amber,inherit)]">{t('connections.account.writeMissing')}</p>}
      {item.enabled && (item.tool_ids ?? []).length > 0 && (
        <div className="space-y-1.5">
          <p className="text-xs text-[var(--muted-foreground)]">{t('connections.my.tools')}</p>
          <ul className="flex flex-wrap gap-1.5" aria-label={t('connections.my.tools')}>
            {(item.tool_ids ?? []).map((tool) => <li key={tool} className="badge mono">{tool}</li>)}
          </ul>
        </div>
      )}
      {multi && (
        <ConnectedAccounts scope="my" connectorId={item.connector_id} connectorName={item.name}
          accounts={account.accounts ?? []} devUser={devUser} onLink={onLink} onChanged={onAccountsChanged}
          picker={item.picker} canAdd={item.enabled} />
      )}
      {/* Admin chưa bật: agent chưa dùng được tài khoản nên không mời kết nối; tài khoản đã có vẫn ngắt được. */}
      {!multi && !item.enabled && (
        <p role="note" className="text-xs text-[var(--muted-foreground)]">{t('connections.my.disabledNote')}</p>
      )}
    </section>
  );
}

/** Spec 175 §5: tổ chức dùng tài khoản chung cho connector này; tài khoản riêng cũ của người dùng không được dùng, chỉ
 * còn nút ngắt (server chỉ liệt kê mục này khi người dùng còn tài khoản). */
function MySharedModeCard({ item, showName, onUnlink }: { item: MyConnectorView; showName: boolean; onUnlink: () => void }) {
  const { t } = useTranslation();
  const name = accountName(item.account);
  return (
    <section className="space-y-2.5 p-4" aria-label={item.name}>
      <div className="flex flex-wrap items-center gap-3">
        <ConnectorTile id={item.connector_id} name={item.name} description={item.description} />
        <div className="min-w-0 flex-1 space-y-1">
          {showName && <h3 className="text-sm font-semibold">{item.name}</h3>}
          <p className="text-xs flex flex-wrap items-center gap-2">
            <span className="text-[var(--muted-foreground)]">{t('connections.account.label')}:</span>
            <span className="badge">{name ?? t(`connections.account.status.${item.account.status}`)}</span>
          </p>
        </div>
        <button type="button" className="btn ml-auto" onClick={onUnlink}>{t('connections.disconnect')}</button>
      </div>
      <p role="note" className="text-xs text-[var(--muted-foreground)]">{t('connections.my.sharedNote')}</p>
    </section>
  );
}

/** Cảnh báo rồi chuyển trình duyệt tới màn đăng nhập của nhà cung cấp cho tài khoản cá nhân (Spec 032). */
function MyLinkDialog({ devUser, connector, accountId, expectedEmail, onClose, navigate }: {
  devUser: string; connector: MyConnectorView; accountId?: string; expectedEmail: string | null; onClose: () => void;
  navigate: (url: string) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const proceed = async () => {
    setBusy(true);
    setError(null);
    try {
      const link = await startMyAccountLink(connector.connector_id, { devUser }, accountId);
      navigate(link.authorization_url);
    } catch (cause) {
      setError(asApiError(cause));
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="md" title={t('connections.my.linkTitle', { name: connector.name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('connections.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void proceed()}>
            {t('connections.account.proceed')}
          </button>
        </>
      )}>
      <div className="space-y-2 text-sm">
        <p role="note" className="text-[var(--amber,inherit)]">{t('connections.my.privateNote')}</p>
        <p>{t('connections.my.linkBody')}</p>
        {expectedEmail && <p className="font-medium">{t('connections.my.expectedAccount', { email: expectedEmail })}</p>}
      </div>
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}

function MyUnlinkDialog({ devUser, connector, onClose, onDone }: {
  devUser: string; connector: MyConnectorView; onClose: () => void;
  onDone: (receipt: MyAccountUnlinkReceipt) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone(await deleteMyAccount(connector.connector_id, { devUser }));
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="sm" title={t('connections.my.disconnectTitle', { name: connector.name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('connections.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void confirm()}>
            {t('connections.confirmDisconnect')}
          </button>
        </>
      )}>
      <p className="text-sm">{t('connections.my.disconnectBody', { email: connector.account.email ?? '—' })}</p>
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}

// --- Quản lý connector (Spec 016, connector.manage) ---

function AdminConnectorsSection({ devUser, navigate, onNotice, autoConnectId, onAutoConnectDone, onModeChanged }: {
  devUser: string; navigate: (url: string) => void; onNotice: (notice: Notice) => void;
  autoConnectId: string | null; onAutoConnectDone: () => void;
  /** Spec 175: đổi chế độ tài khoản đổi cả phần "Tài khoản của bạn" (mục cá nhân hiện hay ẩn). */
  onModeChanged: () => void;
}) {
  const { t } = useTranslation();
  const listing = useApiResource((signal) => listConnectors({ devUser, signal }), [devUser], undefined, `connectors:${devUser}`);
  const [tab, setTab] = useState<Tab | null>(null);
  const [query, setQuery] = useState('');
  const [detail, setDetail] = useState<string | null>(null);
  const [connecting, setConnecting] = useState<ConnectorView | null>(null);
  const [linking, setLinking] = useState<{ connector: ConnectorView; accountId?: string } | null>(null);
  const [disconnecting, setDisconnecting] = useState<ConnectorView | null>(null);
  const [switching, setSwitching] = useState<{ connector: ConnectorView; mode: AccountMode } | null>(null);

  // Quay về từ màn đăng nhập của org (autoConnectId do trang truyền vì connector không thuộc phần cá nhân):
  // tài khoản đã kết nối mà connector chưa được dùng ở đâu → mở hộp thoại chọn tool như Spec 016. Đang được dùng
  // (Spec 092) thì đăng nhập lại chỉ là kết nối lại: không mở hộp thoại thêm tool.
  useEffect(() => {
    if (!autoConnectId || !listing.data) return;
    const item = listing.data.items.find((entry) => entry.connector_id === autoConnectId);
    if (item && !inUse(item) && item.account?.status === 'connected') setConnecting(item);
    onAutoConnectDone();
  }, [autoConnectId, listing.data]);

  if (listing.error) return <ApiErrorBanner error={listing.error} onRetry={listing.reload} />;
  if (listing.loading || !listing.data) return <LoadingRegion loading label={t('connections.loading')} />;
  const { items, template_version: version } = listing.data;

  const finished = (receipt: Pick<ConnectorReceipt, 'template_version'> & { account_unlinked?: boolean | null }, changed = true) => {
    setConnecting(null);
    setDisconnecting(null);
    if (receipt.account_unlinked === false) onNotice({ tone: 'warn', text: t('connections.account.unlinkFailed') });
    else onNotice({ tone: 'ok', text: changed ? t('connections.done', { version: receipt.template_version })
      : t('connections.account.unlinked') });
    listing.reload();
  };

  const yours = items.filter(isYours);
  const activeTab: Tab = tab ?? (yours.length ? 'yours' : 'discover');
  const needle = query.trim().toLocaleLowerCase();
  const shown = (activeTab === 'yours' ? yours : items).filter((item) => !needle
    || `${item.name} ${item.description} ${item.connector_id}`.toLocaleLowerCase().includes(needle));
  const detailItem = detail ? items.find((item) => item.connector_id === detail) ?? null : null;
  const connect = (item: ConnectorView) => {
    setDetail(null);
    // Connector user_oauth (Spec 032) không có tài khoản org: "bật" là chọn tool, không qua OAuth org.
    if (item.account?.kind !== 'user' && item.account && item.account.status !== 'connected') setLinking({ connector: item });
    else setConnecting(item);
  };
  const reconnect = (item: ConnectorView, accountId?: string) => { setDetail(null); setLinking({ connector: item, accountId }); };
  const addTools = (item: ConnectorView) => { setDetail(null); setConnecting(item); };
  const disconnect = (item: ConnectorView) => { setDetail(null); setDisconnecting(item); };
  const changeMode = (item: ConnectorView, mode: AccountMode) => { setDetail(null); setSwitching({ connector: item, mode }); };

  return (
    <section className="space-y-5 border-t border-[var(--border)] pt-8" aria-label={t('connections.listLabel')}>
      <h2 className="text-base font-semibold">{t('connections.admin.title')}</h2>
      <header className="flex flex-wrap items-center gap-3">
        <div className="tabs" role="tablist" aria-label={t('connections.admin.title')}>
          {TABS.map((item) => (
            <button key={item} type="button" role="tab" aria-selected={activeTab === item}
              className={`tab ${activeTab === item ? 'active' : ''}`} onClick={() => setTab(item)}>
              {t(`connections.tabs.${item}`)}
            </button>
          ))}
        </div>
        <label className="relative w-full sm:ml-auto sm:w-72">
          <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]">
            <MorphIcon icon={Search} size={16} />
          </span>
          <input type="search" className="control w-full pl-9" placeholder={t('connections.search')}
            aria-label={t('connections.search')} value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
      </header>
      {items.length === 0 ? (
        <p className="text-sm text-[var(--muted-foreground)]">{t('connections.empty')}</p>
      ) : shown.length === 0 ? (
        <p className="text-sm text-[var(--muted-foreground)]">
          {needle ? t('connections.noMatch') : t('connections.yoursEmpty')}
        </p>
      ) : (
        <ul className="grid grid-cols-1 gap-3 md:grid-cols-2" aria-label={t('connections.listLabel')}>
          {shown.map((item) => (
            <li key={item.connector_id}>
              <ConnectorSummary item={item} onOpen={() => setDetail(item.connector_id)} onConnect={() => connect(item)} />
            </li>
          ))}
        </ul>
      )}
      {detailItem && (
        <ConnectorDetailDialog item={detailItem} devUser={devUser} onClose={() => setDetail(null)}
          onConnect={() => connect(detailItem)} onReconnect={(accountId) => reconnect(detailItem, accountId)}
          onAddTools={() => addTools(detailItem)} onDisconnect={() => disconnect(detailItem)}
          onChangeMode={(mode) => changeMode(detailItem, mode)}
          onAccountsChanged={(message) => { if (message) onNotice({ tone: 'ok', text: message }); listing.reload(); }} />
      )}
      {linking && (
        <AccountLinkDialog devUser={devUser} connector={linking.connector} accountId={linking.accountId}
          onClose={() => setLinking(null)} navigate={navigate} />
      )}
      {connecting && (
        <ConnectDialog devUser={devUser} connector={connecting} onClose={() => setConnecting(null)}
          onDone={(templateVersion) => finished({ template_version: templateVersion })} />
      )}
      {switching && (
        <AccountModeDialog devUser={devUser} connector={switching.connector} mode={switching.mode}
          onClose={() => setSwitching(null)}
          onDone={() => {
            const { connector, mode } = switching;
            setSwitching(null);
            onNotice({ tone: 'ok', text: t('connections.mode.changed', { mode: t(`connections.mode.${mode}`) }) });
            listing.reload();
            onModeChanged();
            setDetail(connector.connector_id);
          }} />
      )}
      {disconnecting && (
        <DisconnectDialog devUser={devUser} connector={disconnecting} templateVersion={version}
          onClose={() => setDisconnecting(null)}
          onDone={(receipt) => finished(receipt, receipt.template_version !== version)} />
      )}
    </section>
  );
}

/** Máy chủ của connector hiển thị gọn (host), như dòng "by …" của thẻ. */
function hostOf(origin: string): string {
  try {
    return new URL(origin).host;
  } catch {
    return origin;
  }
}

/** Thẻ gọn trong lưới: icon chữ cái, tên, mô tả, máy chủ; ＋ khi chưa kết nối. Bấm thẻ mở chi tiết. */
function ConnectorSummary({ item, onOpen, onConnect }: { item: ConnectorView; onOpen: () => void; onConnect: () => void }) {
  const { t } = useTranslation();
  const reauth = item.account?.status === 'reauth_required';
  // Connector user_oauth (Spec 032) không có tài khoản org: "bật" là chọn tool.
  const userAccount = item.account?.kind === 'user';
  const connectLabel = reauth ? t('connections.account.reconnect')
    : userAccount ? t('connections.enableTools') : t('connections.connect');
  const attention = item.reachability !== 'reachable' || reauth;
  // Spec 130 §9.2: sức khỏe gộp (xấu nhất) của các tài khoản org khi máy chủ vẫn truy cập được — một tài khoản cần đăng
  // nhập lại cũng hiện trên thẻ; số tài khoản khi có nhiều.
  const health = !userAccount && !attention ? item.account?.health ?? null : null;
  const accountCount = userAccount ? 0 : (item.account?.accounts ?? []).length;
  return (
    <section aria-label={item.name}
      className="relative flex h-full items-start gap-4 rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 transition-[border-color,box-shadow] hover:border-[var(--muted-foreground)] hover:shadow-[0_2px_12px_rgb(0_0_0/0.06)]">
      <ConnectorTile id={item.connector_id} name={item.name} description={item.description} />
      <div className="min-w-0 flex-1 space-y-1">
        {/* Nút phủ cả thẻ (after:inset-0): bấm vào đâu trên thẻ cũng mở chi tiết; nút ＋ nằm trên lớp này. */}
        <button type="button" onClick={onOpen} aria-label={t('connections.details', { name: item.name })}
          className={STRETCHED_BUTTON}>
          {item.name}
        </button>
        <p className="line-clamp-1 text-sm text-[var(--muted-foreground)]">{item.description}</p>
        <p className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
          <span className="mono truncate">{hostOf(item.origin)}</span>
          {(item.account_modes ?? []).length > 1 && item.account_mode && (
            <span className="badge">{t(`connections.mode.badge.${item.account_mode}`)}</span>
          )}
          {inUse(item) && !userAccount && item.account?.status === 'not_connected' && (
            <span className="badge">{t('connections.account.status.not_connected')}</span>
          )}
          {attention && (
            <span className={`badge ${reauth ? 'red' : REACHABILITY_TONE[item.reachability] ?? ''}`}>
              {reauth ? t('connections.account.status.reauth_required') : t(`connections.reachability.${item.reachability}`)}
            </span>
          )}
          {health && health !== 'ok' && (
            <span className={`badge ${HEALTH_TONE[health] ?? ''}`}>{t(`connections.accounts.health.${health}`)}</span>
          )}
          {accountCount > 1 && <span className="badge">{t('connections.accounts.count', { count: accountCount })}</span>}
        </p>
      </div>
      {inUse(item) ? (
        <MorphIcon icon={Check} size={18} className="relative mt-1 flex-none text-[var(--muted-foreground)]" />
      ) : (
        <button type="button" onClick={onConnect} aria-label={connectLabel}
          className="relative z-10 grid h-9 w-9 flex-none place-items-center rounded-lg border border-[var(--border)] bg-[var(--background)] transition-colors hover:bg-[var(--muted)]">
          <MorphIcon icon={Plus} size={16} />
        </button>
      )}
    </section>
  );
}

/** Chi tiết connector (hộp thoại): trạng thái, máy chủ, giới hạn, tài khoản, nơi đang dùng và các thao tác. */
function ConnectorDetailDialog({ item, devUser, onClose, onConnect, onReconnect, onAddTools, onDisconnect, onChangeMode,
  onAccountsChanged }: {
  item: ConnectorView; devUser: string; onClose: () => void; onConnect: () => void;
  onReconnect: (accountId?: string) => void; onAddTools: () => void; onDisconnect: () => void;
  onChangeMode: (mode: AccountMode) => void;
  onAccountsChanged: (message: string | null) => void;
}) {
  const { t } = useTranslation();
  const account = item.account ?? null;
  const used = inUse(item);
  const accountOnly = !item.enabled && (account?.status === 'connected' || account?.status === 'reauth_required');
  // Connector user_oauth (Spec 032) hoặc chế độ Của từng người (Spec 175): tài khoản org không dùng — đếm account cá nhân.
  const userAccount = account?.kind === 'user';
  const twoModes = (item.account_modes ?? []).length > 1;
  // Spec 130: tài khoản org trên server nhiều tài khoản — thao tác theo từng tài khoản nằm trong danh sách.
  const multi = Boolean(account) && !userAccount && isMultiAccount(account?.accounts);
  // Spec 023: connector cho ghi nhưng tài khoản đã kết nối chưa cấp quyền ghi (kết nối trước đó / bỏ chọn quyền ghi).
  const writeMissing = !multi && item.allow_write && account?.status === 'connected' && account.write_access === false;
  // Lần kiểm tra gần nhất thấy máy chủ không dùng được: nút bật đổi thành "Thử kết nối lại" (bật sẽ kiểm tra lại máy chủ)
  // kèm một dòng giải thích, thay vì hai nút "Kết nối" / "Ngắt kết nối" như lúc máy chủ bình thường.
  const serverDown = UNUSABLE_REACHABILITY.includes(item.reachability);
  const thisAgents = boundAgents(item);
  const usages = item.used_elsewhere ?? [];
  // Spec 130: ngắt ở chân hộp thoại ngắt mọi tài khoản; từng tài khoản ngắt trong danh sách.
  const accountCount = multi ? (account?.accounts ?? []).length : 0;
  const disconnectButton = (
    <button type="button" className="btn" onClick={onDisconnect}>
      {accountCount > 1 ? t('connections.accounts.disconnectAll') : t('connections.disconnect')}
    </button>
  );
  let actions;
  if (account && !userAccount && used) {
    // Spec 092: tài khoản org của connector đang được dùng — Kết nối / Kết nối lại chỉ đăng nhập, giữ binding.
    const connected = account.status === 'connected';
    actions = (
      <>
        {connected && !multi && (
          <button type="button" className="btn" onClick={() => onReconnect()}>
            {t(writeMissing ? 'connections.account.reconnectForWrite' : 'connections.account.reconnect')}
          </button>
        )}
        {(connected || account.status === 'reauth_required') && disconnectButton}
        {connected ? (
          // Spec 163 §3: connector đã bật vẫn thêm được tool (bật cộng dồn); tool đã bật hiện "đã bật" trong hộp thoại.
          <button type="button" className="btn primary" onClick={onAddTools}>
            {t(item.enabled ? 'connections.addMoreTools' : 'connections.addTools')}
          </button>
        ) : !multi && (
          <button type="button" className="btn primary" onClick={() => onReconnect()}>
            {t(account.status === 'not_connected' ? 'connections.connect' : 'connections.account.reconnect')}
          </button>
        )}
      </>
    );
  } else if (account && !userAccount) {
    actions = (
      <>
        {writeMissing && (
          <button type="button" className="btn" onClick={() => onReconnect()}>{t('connections.account.reconnectForWrite')}</button>
        )}
        {accountOnly && disconnectButton}
        {serverDown && <p className="mr-auto text-xs text-[var(--muted-foreground)]">{t('connections.serverDownHint')}</p>}
        <button type="button" className="btn primary" onClick={onConnect}>
          {serverDown ? t('connections.retryConnect')
            : account.status === 'reauth_required' ? t('connections.account.reconnect') : t('connections.connect')}
        </button>
      </>
    );
  } else {
    // Connector cá nhân (ngắt = thu hồi tài khoản đã liên kết, giữ binding) hoặc không có tài khoản (ngắt = gỡ tool).
    const canDisconnect = userAccount ? used && account?.linked_accounts !== 0 : item.enabled;
    actions = (
      <>
        {canDisconnect && disconnectButton}
        {serverDown && !item.enabled && (
          <p className="mr-auto text-xs text-[var(--muted-foreground)]">{t('connections.serverDownHint')}</p>
        )}
        {!item.enabled ? (
          <button type="button" className="btn primary" onClick={onConnect}>
            {serverDown ? t('connections.retryConnect') : used ? t('connections.addTools')
              : userAccount ? t('connections.enableTools') : t('connections.connect')}
          </button>
        ) : !serverDown && (
          <button type="button" className="btn primary" onClick={onAddTools}>{t('connections.addMoreTools')}</button>
        )}
      </>
    );
  }
  return (
    <Modal isOpen onClose={onClose} size="md" title={item.name} description={item.description} footer={actions}>
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`badge ${item.enabled ? 'green' : ''}`}>
            {t(item.enabled ? 'connections.enabled' : used ? 'connections.usedElsewhere' : 'connections.notEnabled')}
          </span>
          <span className={`badge ${REACHABILITY_TONE[item.reachability] ?? ''}`}>
            {t(`connections.reachability.${item.reachability}`)}
          </span>
          {item.error_code && <span className="mono text-xs text-[var(--muted-foreground)]">{item.error_code}</span>}
          <span className="badge">{t('connections.riskTier', { tier: item.risk_tier })}</span>
          {item.allow_write && <span className="badge red">{t('connections.allowWrite')}</span>}
        </div>
        <p className="text-xs"><span className="text-[var(--muted-foreground)]">{t('connections.origin')}: </span><span className="mono">{item.origin}</span></p>
        {item.limits && (
          <p className="text-xs text-[var(--muted-foreground)]" data-testid="connector-limits">
            {t('connections.limits', { chars: item.limits.max_output_chars, bytes: item.limits.max_response_bytes,
              seconds: item.limits.timeout_seconds })}
            {(item.limits.custom ?? []).length > 0 && ` ${t('connections.limitsCustom', { names: (item.limits.custom ?? []).join(', ') })}`}
          </p>
        )}
        {(item.account_modes ?? []).length > 1 && <AccountModeChoice item={item} onChange={onChangeMode} />}
        {account && userAccount && (twoModes ? (
          <p className="text-xs">
            <span className={`badge ${account.linked_accounts ? 'green' : ''}`}>
              {account.linked_accounts == null ? t('connections.my.linkedUnknown')
                : t('connections.mode.peopleConnected', { count: account.linked_accounts })}
            </span>
          </p>
        ) : (
          <p className="text-xs flex flex-wrap items-center gap-2">
            <span className="text-[var(--muted-foreground)]">{t('connections.my.linkedAccounts')}:</span>
            <span className={`badge ${account.linked_accounts ? 'green' : ''}`}>
              {account.linked_accounts ?? t('connections.my.linkedUnknown')}
            </span>
          </p>
        ))}
        {account && userAccount && twoModes && (account.accounts ?? []).length > 0 && (
          <UnusedOrgAccount connector={item} devUser={devUser} onChanged={onAccountsChanged} />
        )}
        {multi && account && (
          <div className="space-y-1.5">
            <p className="text-xs text-[var(--muted-foreground)]">{t('connections.account.label')}</p>
            <ConnectedAccounts scope="org" connectorId={item.connector_id} connectorName={item.name}
              accounts={account.accounts ?? []} devUser={devUser} onLink={onReconnect} onChanged={onAccountsChanged}
              picker={item.picker} />
          </div>
        )}
        {account && !userAccount && !multi && (
          <p className="text-xs flex flex-wrap items-center gap-2">
            <span className="text-[var(--muted-foreground)]">{t('connections.account.label')}:</span>
            <span className={`badge ${ACCOUNT_TONE[account.status ?? 'not_connected'] ?? ''}`}>
              {account.status === 'connected' && accountName(account)
                ? t('connections.account.connectedAs', { email: accountName(account) })
                : t(`connections.account.status.${account.status}`)}
            </span>
            {account.error_code && <span className="mono text-[var(--muted-foreground)]">{account.error_code}</span>}
          </p>
        )}
        {writeMissing && <p role="note" className="text-xs text-[var(--amber,inherit)]">{t('connections.account.writeMissing')}</p>}
        {account && !used && !userAccount && <p className="text-xs text-[var(--amber,inherit)]">{t('connections.account.warning')}</p>}
        {used && (
          <div className="text-xs space-y-1" aria-label={t('connections.usedIn.title')}>
            <div className="text-[var(--muted-foreground)]">{t('connections.usedIn.title')}</div>
            <UsageList thisAgents={item.enabled ? thisAgents : null} usages={usages} />
          </div>
        )}
        {item.enabled && (
          <div className="text-xs space-y-1">
            <div className="text-[var(--muted-foreground)]">{t('connections.tools')}</div>
            {item.tools.length === 0 ? <p>{t('connections.noTools')}</p> : (
              <ul className="space-y-0.5">
                {item.tools.map((tool) => (
                  <li key={tool.tool_id}>
                    <span className="mono">{tool.tool_id}</span>
                    {tool.risk_tier && <> <span className={`badge ${tool.risk_tier === 'W' || tool.risk_tier === 'X' ? 'red' : ''}`}>
                      {t('connections.toolTier', { tier: tool.risk_tier })}</span></>}
                    {' — '}
                    {tool.bound_agents.length
                      ? t('connections.boundAgents', { agents: tool.bound_agents.join(', ') })
                      : t('connections.noAgents')}
                    {(tool.bound_effects ?? []).length > 0 && ` ${t('connections.boundEffects', { effects: (tool.bound_effects ?? []).join(', ') })}`}
                    {(tool.binding_scope ?? []).length > 0 && ` · ${t('connections.bindingScope', { refs: (tool.binding_scope ?? []).join(', ') })}`}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        {/* Spec 039: phạm vi tài nguyên theo agent (tool khai một lần, quyền theo agent). */}
        {item.scope_kind && (item.agent_scopes ?? []).length > 0 && (
          <div className="text-xs space-y-1" aria-label={t('connections.scopes', { kind: item.scope_kind })}>
            <div className="text-[var(--muted-foreground)]">
              {t('connections.scopes', { kind: item.scope_kind })}
              {item.scope_required && <> <span className="badge amber">{t('connections.scopesRequired')}</span></>}
            </div>
            <ul className="space-y-0.5">
              {(item.agent_scopes ?? []).map((scope) => (
                <li key={scope.agent_id} className="mono break-all">
                  {scope.unrestricted ? t('connections.agentScopeUnrestricted', { agent: scope.agent_id })
                    : t('connections.agentScope', { agent: scope.agent_id,
                      read: (scope.read ?? []).join(', ') || t('connections.scopeNone'),
                      write: (scope.write ?? []).join(', ') || t('connections.scopeNone') })}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Modal>
  );
}


/** Spec 175 §5: "Agent dùng tài khoản nào" — chọn xong mở hộp xác nhận (đổi thật ở `AccountModeDialog`). Ở space chỉ
 * xem (chế độ của org gốc). */
function AccountModeChoice({ item, onChange }: { item: ConnectorView; onChange: (mode: AccountMode) => void }) {
  const { t } = useTranslation();
  const name = useId();
  const email = accountName(item.account);
  const editable = item.account_mode_editable === true;
  const help = (mode: AccountMode) => mode === 'personal' ? t('connections.mode.personalHelp')
    : email ? t('connections.mode.sharedHelp', { email }) : t('connections.mode.sharedHelpNoAccount');
  return (
    <fieldset className="space-y-2 rounded-lg border border-[var(--border)] p-3">
      <legend className="px-1 text-xs font-medium">{t('connections.mode.label')}</legend>
      {(item.account_modes ?? []).map((mode) => (
        <label key={mode} className={`flex items-start gap-2 ${editable ? 'cursor-pointer' : 'opacity-80'}`}>
          <input type="radio" name={name} value={mode} className="mt-1" checked={item.account_mode === mode}
            disabled={!editable} onChange={() => { if (mode !== item.account_mode) onChange(mode); }} />
          <span>
            <span className="block text-sm font-medium">{t(`connections.mode.${mode}`)}</span>
            <span className="block text-xs text-[var(--muted-foreground)]">{help(mode)}</span>
          </span>
        </label>
      ))}
      {!editable && <p className="text-xs text-[var(--muted-foreground)]">{t('connections.mode.rootOnly')}</p>}
    </fieldset>
  );
}

/** Spec 175 §5: chế độ Của từng người, tài khoản của tổ chức còn kết nối — không dùng, chỉ để admin ngắt. */
function UnusedOrgAccount({ connector, devUser, onChanged }: {
  connector: ConnectorView; devUser: string; onChanged: (message: string | null) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const accounts = connector.account?.accounts ?? [];
  const ids = accounts.flatMap((item) => (item.account_id ? [item.account_id] : []));
  const unlink = async () => {
    setBusy(true);
    setError(null);
    try {
      for (const id of ids) await unlinkConnectorAccount('org', connector.connector_id, id, { devUser });
      onChanged(t('connections.account.unlinked'));
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-1.5" data-testid="unused-org-account">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="text-[var(--muted-foreground)]">{t('connections.mode.orgAccount')}:</span>
        <span className="badge">{accounts.map((item) => item.label || item.account_id).join(', ')}</span>
        <button type="button" className="btn ml-auto" disabled={busy} onClick={() => void unlink()}>
          {t('connections.disconnect')}
        </button>
      </div>
      {error && <ApiErrorBanner error={error} />}
    </div>
  );
}

/** Spec 175 §5: xác nhận đổi chế độ (nói hệ quả); không ngắt tài khoản nào. Lệch version (người khác vừa đổi) → 409. */
function AccountModeDialog({ devUser, connector, mode, onClose, onDone }: {
  devUser: string; connector: ConnectorView; mode: AccountMode; onClose: () => void; onDone: () => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const orgConnected = (connector.account?.accounts ?? []).length > 0 || connector.account?.status === 'connected';
  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await setConnectorAccountMode(connector.connector_id,
        { mode, expected_version: connector.account_mode_version ?? 0 }, { devUser });
      onDone();
    } catch (cause) {
      setError(asApiError(cause));
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="sm" title={t('connections.mode.confirmTitle', { mode: t(`connections.mode.${mode}`) })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('connections.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void confirm()}>
            {t('connections.mode.confirm')}
          </button>
        </>
      )}>
      <div className="space-y-2 text-sm">
        <p>{t(mode === 'personal' ? 'connections.mode.toPersonal' : 'connections.mode.toShared')}</p>
        {mode === 'shared' && !orgConnected && (
          <p role="note" className="text-[var(--amber,inherit)]">{t('connections.mode.toSharedNoAccount')}</p>
        )}
        <p className="text-xs text-[var(--muted-foreground)]">{t('connections.mode.pending')}</p>
      </div>
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}

/** Spec 092: nơi đang dùng connector — agent của Template này (null = Template này chưa bind) và từng định nghĩa khác
 * của org kèm space đang chạy nó. */
function UsageList({ thisAgents, usages }: { thisAgents: string[] | null; usages: NonNullable<ConnectorView['used_elsewhere']> }) {
  const { t } = useTranslation();
  const agents = (names: string[]) => names.join(', ') || t('connections.noAgents');
  return (
    <ul className="space-y-0.5" data-testid="connector-usage">
      {thisAgents && <li>{t('connections.usedIn.thisTemplate', { agents: agents(thisAgents) })}</li>}
      {usages.map((usage) => (
        <li key={usage.template_id}>
          {t('connections.usedIn.definition', { name: usage.name, version: usage.version,
            agents: agents((usage.agents ?? []).map((agent) => agent.name)) })}
          {' · '}
          {(usage.spaces ?? []).length > 0 ? t('connections.usedIn.spaces', { spaces: (usage.spaces ?? []).join(', ') })
            : t('connections.usedIn.noSpaces')}
        </li>
      ))}
    </ul>
  );
}

/** Cảnh báo tài khoản dùng chung (Spec 018 Q3) rồi chuyển trình duyệt tới màn đăng nhập của nhà cung cấp. */
function AccountLinkDialog({ devUser, connector, accountId, onClose, navigate }: {
  devUser: string; connector: ConnectorView; accountId?: string; onClose: () => void; navigate: (url: string) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const proceed = async () => {
    setBusy(true);
    setError(null);
    try {
      const link = await startConnectorAccountLink(connector.connector_id, { devUser }, accountId);
      navigate(link.authorization_url);
    } catch (cause) {
      setError(asApiError(cause));
      setBusy(false);
    }
  };
  return (
    <Modal isOpen onClose={onClose} size="md" title={t('connections.account.linkTitle', { name: connector.name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('connections.cancel')}</button>
          <button type="button" className="btn primary" disabled={busy} onClick={() => void proceed()}>
            {t('connections.account.proceed')}
          </button>
        </>
      )}>
      <div className="space-y-2 text-sm">
        <p role="note" className="text-[var(--amber,inherit)]">{t('connections.account.warning')}</p>
        <p>{t('connections.account.linkBody')}</p>
      </div>
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}

function ConnectDialog({ devUser, connector, onClose, onDone }: {
  devUser: string; connector: ConnectorView; onClose: () => void; onDone: (version: number) => void;
}) {
  const { t } = useTranslation();
  const preview = useApiResource<ConnectorPreviewView>(
    (signal) => previewConnectorTools(connector.connector_id, { devUser, signal }), [devUser, connector.connector_id]);
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const tools = preview.data?.tools ?? [];
  const bindable = tools.filter((tool) => tool.bindable).map((tool) => tool.remote_tool);
  // Spec 091 §4: tool ghi (có đường duyệt) nằm trong nhóm "Cho phép thay đổi", không chọn sẵn.
  const writes = tools.filter(isWriteTool);
  const reads = tools.filter((tool) => !isWriteTool(tool));
  const bindableWrites = writes.filter((tool) => tool.bindable).map((tool) => tool.remote_tool);
  const chosen = selected ?? new Set(reads.filter((tool) => tool.bindable).map((tool) => tool.remote_tool));
  const writesChosen = bindableWrites.filter((name) => chosen.has(name)).length;

  const toggle = (name: string) => {
    const next = new Set(chosen);
    if (next.has(name)) next.delete(name); else next.add(name);
    setSelected(next);
  };
  const toggleWrites = () => {
    const next = new Set(chosen);
    const on = writesChosen < bindableWrites.length;
    bindableWrites.forEach((name) => (on ? next.add(name) : next.delete(name)));
    setSelected(next);
  };
  const row = (tool: ConnectorPreviewView['tools'][number]) => (
    <label key={tool.remote_tool} className={`flex items-start gap-2 text-sm ${tool.bindable ? '' : 'opacity-60'}`}>
      <input type="checkbox" disabled={!tool.bindable}
        checked={tool.reason === 'already_enabled' || (tool.bindable && chosen.has(tool.remote_tool))}
        onChange={() => toggle(tool.remote_tool)} aria-label={tool.tool_id} />
      <span>
        <span className="mono">{tool.tool_id}</span>
        {tool.read_only_hint && <span className="text-xs text-[var(--muted-foreground)]"> · {t('connections.readOnly')}</span>}
        {tool.approval && (
          <> <span className={`badge ${tool.approval === 'human' ? 'amber' : ''}`}>
            {t(`connections.approval.${tool.approval}`)}</span></>
        )}
        <span className="block text-xs text-[var(--muted-foreground)]">{tool.description}</span>
        {tool.reason && (
          // Spec 163 §3: tool đã bật của connector không phải lỗi.
          <span className={`block text-xs ${tool.reason === 'already_enabled' ? 'text-[var(--muted-foreground)]'
            : 'text-[var(--red,inherit)]'}`}>{t(`connections.reason.${tool.reason}`)}</span>
        )}
      </span>
    </label>
  );

  const confirm = async () => {
    if (!preview.data) return;
    setSaving(true);
    setError(null);
    try {
      const receipt = await enableConnector(connector.connector_id, {
        expected_template_version: preview.data.template_version,
        manifest_digest: preview.data.manifest_digest,
        tools: bindable.filter((name) => chosen.has(name)),
      }, { devUser });
      onDone(receipt.template_version);
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setSaving(false);
    }
  };

  return (
    // Spec 163 §3: connector đã bật thì hộp thoại là "thêm tool", không phải kết nối lần đầu.
    <Modal isOpen onClose={onClose} size="md"
      title={t(connector.enabled ? 'connections.addToolsTitle' : 'connections.previewTitle', { name: connector.name })}
      description={t('connections.previewIntro')}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('connections.cancel')}</button>
          <button type="button" className="btn primary" disabled={!preview.data || saving || chosen.size === 0}
            onClick={() => void confirm()}>{t(connector.enabled ? 'connections.confirmAdd' : 'connections.confirm')}</button>
        </>
      )}>
      {connector.account?.kind !== 'user' && accountName(connector.account) && (
        <p className="text-xs mb-2">{t('connections.account.connectedAs', { email: accountName(connector.account) })}</p>
      )}
      {preview.error ? <ApiErrorBanner error={preview.error} onRetry={preview.reload} /> : !preview.data ? (
        <LoadingRegion loading label={t('connections.previewLoading')} />
      ) : (
        <div className="space-y-4">
          {reads.length > 0 && (
            <fieldset className="space-y-2">
              <legend className="text-xs text-[var(--muted-foreground)]">{t('connections.toolsLabel')}</legend>
              {reads.map(row)}
            </fieldset>
          )}
          {writes.length > 0 && (
            <fieldset className="space-y-2">
              <legend className="text-xs text-[var(--muted-foreground)]">{t('connections.writes.label')}</legend>
              <label className={`flex items-start gap-2 text-sm font-medium ${bindableWrites.length ? '' : 'opacity-60'}`}>
                <input type="checkbox" disabled={bindableWrites.length === 0}
                  checked={bindableWrites.length > 0 && writesChosen === bindableWrites.length}
                  ref={(node) => { if (node) node.indeterminate = writesChosen > 0 && writesChosen < bindableWrites.length; }}
                  onChange={toggleWrites} aria-label={t('connections.writes.all')} />
                <span>
                  {t('connections.writes.all')}
                  <span className="block text-xs font-normal text-[var(--muted-foreground)]">{t('connections.writes.hint')}</span>
                </span>
              </label>
              <div className="space-y-2 pl-6">{writes.map(row)}</div>
            </fieldset>
          )}
        </div>
      )}
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}

/** Tool ghi (W/X): server trả đường duyệt cho tool ghi; tool ghi không bật được thì vẫn có tier W/X. */
function isWriteTool(tool: ConnectorPreviewView['tools'][number]): boolean {
  return Boolean(tool.approval) || tool.risk_tier === 'W' || tool.risk_tier === 'X' || tool.reason === 'write_tool';
}

function DisconnectDialog({ devUser, connector, templateVersion, onClose, onDone }: {
  devUser: string; connector: ConnectorView; templateVersion: number; onClose: () => void; onDone: (receipt: ConnectorReceipt) => void;
}) {
  const { t } = useTranslation();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const confirm = async () => {
    setSaving(true);
    setError(null);
    try {
      onDone(await disableConnector(connector.connector_id, { expected_template_version: templateVersion }, { devUser }));
    } catch (cause) {
      setError(asApiError(cause));
    } finally {
      setSaving(false);
    }
  };
  const account = connector.account;
  const usages = connector.used_elsewhere ?? [];
  const agents = boundAgents(connector);
  return (
    <Modal isOpen onClose={onClose} size="sm" title={t('connections.disconnectTitle', { name: connector.name })}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>{t('connections.cancel')}</button>
          <button type="button" className="btn primary" disabled={saving} onClick={() => void confirm()}>
            {t('connections.confirmDisconnect')}
          </button>
        </>
      )}>
      {account ? (
        // Spec 092: connector có tài khoản — chỉ ngắt tài khoản; tool của agent giữ nguyên.
        <div className="space-y-2 text-sm">
          {inUse(connector) && <p>{t('connections.account.disconnectKeepsTools')}</p>}
          {account.kind === 'user' && (account.linked_accounts ?? 0) > 0 && (
            <p>{t('connections.my.disconnectAllBody', { count: account.linked_accounts ?? 0 })}</p>
          )}
          {account.kind !== 'user' && account.status !== 'not_connected' && (
            <p>{(account.accounts ?? []).length > 1
              ? t('connections.accounts.disconnectAllBody', { count: (account.accounts ?? []).length })
              : t('connections.account.disconnectBody', { email: account.email ?? account.accounts?.[0]?.label ?? '—' })}</p>
          )}
          {inUse(connector) && (
            <div className="text-xs space-y-1" aria-label={t('connections.usedIn.title')}>
              <div className="text-[var(--muted-foreground)]">{t('connections.usedIn.title')}</div>
              <UsageList thisAgents={connector.enabled ? agents : null} usages={usages} />
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-2">
          {connector.enabled && <p className="text-sm">{t('connections.disconnectBody')}</p>}
          {connector.tools.length > 0 && (
            <p className="text-xs mono">{connector.tools.map((tool) => tool.tool_id).join(', ')}</p>
          )}
          {agents.length > 0 && <p className="text-sm">{t('connections.disconnectAgents', { agents: agents.join(', ') })}</p>}
        </div>
      )}
      {error && <div className="mt-2"><ApiErrorBanner error={error} /></div>}
    </Modal>
  );
}
