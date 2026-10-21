import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { ChevronDown, ChevronRight } from 'lucide';
import { MorphIcon } from '../common/MorphIcon';
import { Dropdown, type DropdownOption } from '../common/Dropdown';
import {
  asApiError, listConnectors, updateRoleConnectorPolicy, type ApiError, type ConnectorColumnView, type RoleConnectorPolicyView,
} from '../../api/client';
import { useDirectory } from '../../api/useDirectory';
import { toast, toastApiError } from '../common/Toaster';
import { AgentRefAvatar } from './AgentAvatar';
import { ConnectorLogo, isPostgresConnector } from './connectorLogo';
import { useApiResource } from '../../api/useApiResource';
import { compareAgentNames } from '../../lib/agentOrder';
import {
  HUMAN_STATES, agentName, cellLevel, draftCommand, draftCount, isDirty, levelOf, setCell, stateOf,
  type HumanState, type PolicyDraft,
} from './policyMatrixModel';

/** Ô hàng Người 4 trạng thái (Spec 069); ô agent: `none` (không dùng), `read`, `write`. */
type CellState = HumanState | 'none';

const TH = 'text-left font-medium text-xs whitespace-nowrap text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]';
const TD = 'py-2.5 px-3 align-middle border-b border-[var(--border)]';
// Cột Actor dính bên trái khi bảng cuộn ngang ở màn hẹp; cần nền đặc để cột connector không lộ qua.
const STICKY = 'sticky left-0 z-[1]';
// Thẻ mức vuông góc nhẹ (không bo tròn kiểu badge) cho đồng bộ với ô nhập và nút của bảng.
const PILL = 'inline-flex items-center whitespace-nowrap rounded-[var(--radius-sm)] px-1.5 py-0.5 text-xs font-medium';

/**
 * Phần nhìn thấy của ô. Độ nặng theo mức cần chú ý: chặn (đỏ) > đọc · ghi (xanh) > đọc (xám); "Không giới hạn" (role chưa
 * khai) và "Không dùng" (agent không bind tool của connector) là chữ mờ. Pill đen đặc trước đây nổi hơn cả ô Chặn,
 * ngược với mức rủi ro.
 */
function CellMark({ state }: { state: CellState }) {
  const { t } = useTranslation();
  const label = t(`admin.roles.matrix.state.${state}`);
  if (state === 'write') return <span className={`${PILL} bg-[var(--info-soft)] text-[var(--info)]`}>{label}</span>;
  if (state === 'read') return <span className={`${PILL} bg-[var(--muted)] text-[var(--foreground)]`}>{label}</span>;
  if (state === 'blocked') {
    return <span className={`${PILL} border border-[color-mix(in_srgb,var(--red)_45%,transparent)] bg-[var(--red-soft)] text-[var(--red)]`}>{label}</span>;
  }
  return <span className="whitespace-nowrap text-xs text-[var(--muted-foreground)]">{label}</span>;
}

/** Ô chỉ đọc (agent, hoặc role khi người xem không có `role.manage`). */
function Cell({ actor, column, state, hint }: { actor: string; column: ConnectorColumnView; state: CellState; hint?: string }) {
  const { t } = useTranslation();
  return (
    <td className={TD} title={hint}>
      <span aria-hidden="true"><CellMark state={state} /></span>
      <span className="sr-only">
        {t('admin.roles.matrix.cellLabel', { actor, connector: column.label, state: t(`admin.roles.matrix.state.${state}`) })}
        {hint ? ` (${hint})` : ''}
      </span>
    </td>
  );
}

/**
 * Ô hàng Người sửa được: Dropdown chung của app (cùng kiểu với các ô lọc), nút hiện pill của mức hiện tại, "Không giới
 * hạn" khi chưa khai. Menu mở trong khung bảng (cuộn ngang) nên cột cuối mở về bên phải để không đẩy rộng bảng. Ô đã đổi (chưa lưu) có viền xanh.
 */
function EditableCell({ actor, column, state, dirty, alignRight, onChange }: {
  actor: string; column: ConnectorColumnView; state: HumanState; dirty: boolean; alignRight: boolean; onChange: (state: HumanState) => void;
}) {
  const { t } = useTranslation();
  const m = (key: string, options?: Record<string, unknown>) => t(`admin.roles.matrix.${key}`, options);
  // Menu chỉ có chữ (không thẻ màu, không dòng mô tả); nút của ô hiện thẻ của mức đang chọn, "Không giới hạn" khi chưa khai.
  const options: DropdownOption<HumanState>[] = HUMAN_STATES.map((option) => ({
    value: option, label: m(`state.${option}`), triggerLabel: <CellMark state={option} />,
  }));
  return (
    // Không đặt `title` trên ô: tooltip trình duyệt hiện đè lên menu đang mở; mô tả từng mức đã nằm trong menu.
    <td className={TD}>
      <Dropdown<HumanState> options={options} value={state} onChange={onChange} size="sm" showCheckmark
        align={alignRight ? 'right' : 'left'}
        className={`min-w-16 [&>button]:w-full ${dirty ? 'rounded-[var(--radius-md)] ring-1 ring-[var(--pending)]' : ''}`}
        aria-label={m('cellLabel', { actor, connector: column.label, state: m(`state.${state}`) })} />
    </td>
  );
}

/** Chữ viết tắt của role trong vòng tròn: hai chữ đầu của chức danh ("Trưởng phòng" → "TP"). */
function RoleAvatar({ title }: { title: string }) {
  const initials = title.trim().split(/\s+/).slice(0, 2).map((word) => [...word][0] ?? '').join('').toUpperCase();
  return (
    <span aria-hidden="true" className="grid h-6 w-6 flex-none place-items-center rounded-full bg-[var(--muted)] text-[10px] font-semibold text-[var(--muted-foreground)]">
      {initials || '?'}
    </span>
  );
}

/** Dòng tiêu đề nhóm (Agent / Người): bấm để đóng mở các hàng của nhóm. */
function GroupRow({ label, hint, span, open, onToggle }: {
  label: string; hint?: string; span: number; open: boolean; onToggle: () => void;
}) {
  return (
    <tr className="bg-[var(--sidebar)]">
      <th scope="rowgroup" colSpan={span} className={`${TH} !py-1.5 text-xs`}>
        <span className={`${STICKY} inline-flex items-center gap-3`}>
          <button type="button" onClick={onToggle} aria-expanded={open}
            className="inline-flex items-center gap-1.5 hover:text-[var(--foreground)] [@media(pointer:coarse)]:min-h-11">
            <MorphIcon icon={open ? ChevronDown : ChevronRight} size={12} />
            {label}
          </button>
          {hint && open && <span className="font-normal">{hint}</span>}
        </span>
      </th>
    </tr>
  );
}

/**
 * Ma trận "Policy theo actor" (Spec 069): hàng là agent (nhóm trên) và role con người, cột là đơn vị connector (backend tính). Hàng
 * agent chỉ đọc (quyền agent sửa ở tab Template). Hàng Người sửa được khi có `role.manage`: nháp ở client, **Lưu** gửi
 * các ô đã đổi = một Template version mới; quyền hiệu lực = quyền role ∩ quyền agent.
 */
export function PolicyMatrix({ devUser, view, draft, onDraftChange, onEditAgent, onSaved, onReload }: {
  devUser: string;
  view: RoleConnectorPolicyView;
  draft: PolicyDraft;
  onDraftChange: (draft: PolicyDraft) => void;
  /** Mở trang Template ở agent đó; không có thì không hiện link "Sửa trong Template". */
  onEditAgent?: (agentId: string) => void;
  onSaved: (version: number) => void;
  onReload: () => void;
}) {
  const { t } = useTranslation();
  const directory = useDirectory();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [agentsOpen, setAgentsOpen] = useState(true);
  const [peopleOpen, setPeopleOpen] = useState(true);
  // Danh mục connector (cần `connector.manage`; cùng cache với trang Kết nối) để nhận cột là PostgreSQL: hiện logo và tên
  // "PostgreSQL" thay cho id kỹ thuật. Không đọc được (403/lỗi) thì giữ nhãn và icon mặc định.
  const catalog = useApiResource((signal) => listConnectors({ devUser, signal }), [devUser], undefined, `connectors:${devUser}`);
  // Cột không phải Google có key = `server_ref` của binding (`directory:<connector_id>`); bỏ tiền tố như `unit_label` ở backend.
  const connectorIdOf = (key: string) => (key.includes(':') ? key.slice(key.indexOf(':') + 1) : key);
  const isPostgres = (column: ConnectorColumnView) => column.kind !== 'google' && Boolean(catalog.data?.items.some((item) =>
    item.connector_id === connectorIdOf(column.key) && isPostgresConnector({ id: item.connector_id, name: item.name, description: item.description })));
  const m = (key: string, options?: Record<string, unknown>) => t(`admin.roles.matrix.${key}`, options);
  // Đổi nhãn ngay ở đây để tiêu đề cột và nhãn đọc màn hình của từng ô cùng một tên.
  const postgresKeys = new Set((view.columns ?? []).filter(isPostgres).map((column) => column.key));
  const columns = (view.columns ?? []).map((column) => (postgresKeys.has(column.key) ? { ...column, label: 'PostgreSQL' } : column));
  const roles = view.roles ?? [];
  // Theo tên hiển thị (A01, A02, …) như thanh bên và danh bạ; API trả theo mã agent.
  const agents = [...(view.agents ?? [])].sort((a, b) => compareAgentNames(
    { name: agentName(directory.agents, a.agent_id) }, { name: agentName(directory.agents, b.agent_id) }));
  const changes = draftCount(draft);

  if (columns.length === 0) {
    return (
      <div className="space-y-2 px-4 py-6 text-center text-sm text-[var(--muted-foreground)]">
        <p>{m('noConnectors')}</p>
        <Link to="/settings/connectors" className="btn">{m('openConnections')}</Link>
      </div>
    );
  }

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const receipt = await updateRoleConnectorPolicy(
        { roles: draftCommand(draft), expected_template_version: view.template_version }, { devUser });
      onDraftChange({});
      onSaved(receipt.template_version);
    } catch (cause) {
      const failure = asApiError(cause);
      if (failure.status === 409) {
        // 409: Template vừa có version mới (lưu ở màn khác) → đọc lại ngay, giữ các ô đã sửa để bấm Lưu lần nữa.
        // Toast đỏ, đồng thời giữ dòng hướng dẫn trong thanh nháp.
        setError(failure);
        toast(m('conflict'), { severity: 'error' });
        onReload();
      } else {
        setError(null);
        toastApiError(failure);
      }
    } finally {
      setSaving(false);
    }
  };

  const span = columns.length + 1;
  const agentHint = (access: 'none' | 'read' | 'write', capped: boolean) =>
    capped ? m('cappedHint') : access === 'write' ? m('writeHint') : undefined;
  return (
    <div>
      <div className="table-scroll overflow-x-auto" tabIndex={0}>
        <table className="w-full border-collapse text-xs" style={{ minWidth: 240 + columns.length * 132 }} aria-label={m('title')}>
          <thead>
            <tr className="bg-[var(--sidebar)]">
              <th scope="col" className={`${TH} ${STICKY} min-w-[220px] bg-[var(--sidebar)]`}>{m('actor')}</th>
              {columns.map((column) => {
                const postgres = postgresKeys.has(column.key);
                return (
                  <th key={column.key} scope="col" className={TH} title={[postgres ? column.key : '', ...(column.tool_ids ?? [])].filter(Boolean).join(', ')}>
                    <span className="inline-flex items-center gap-2 text-[var(--foreground)]">
                      <span className="grid h-5 w-5 place-items-center"><ConnectorLogo product={column.product ?? undefined} name={column.label} postgres={postgres} /></span>
                      {column.label}
                    </span>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            <GroupRow label={m('agents')} hint={onEditAgent ? m('editInTemplateHint') : undefined} span={span} open={agentsOpen}
              onToggle={() => setAgentsOpen((value) => !value)} />
            {agentsOpen && agents.map((agent) => {
              const name = agentName(directory.agents, agent.agent_id);
              return (
                <tr key={agent.agent_id}>
                  <th scope="row" className={`${TD} ${STICKY} bg-[var(--background)] text-left font-normal`}>
                    <span className="flex items-center gap-2">
                      <span className="grid h-6 w-6 flex-none place-items-center"><AgentRefAvatar agentRef={agent.agent_id} size={20} /></span>
                      {/* Tên agent là link sửa trong Template (một gợi ý ở dòng nhóm thay cho chữ lặp ở mọi dòng). */}
                      {onEditAgent ? (
                        <button type="button" onClick={() => onEditAgent(agent.agent_id)}
                          aria-label={m('editInTemplateOf', { agent: name })} title={m('editInTemplate')}
                          className="min-w-0 truncate text-left font-medium underline decoration-dotted underline-offset-2 hover:decoration-solid">
                          {name}
                        </button>
                      ) : <span className="min-w-0 truncate font-medium">{name}</span>}
                    </span>
                  </th>
                  {columns.map((column) => {
                    const cell = agent.cells?.[column.key];
                    const access = cell?.access ?? 'none';
                    return <Cell key={column.key} actor={name} column={column} state={access} hint={agentHint(access, Boolean(cell?.capped))} />;
                  })}
                </tr>
              );
            })}
          </tbody>
          <tbody>
            <GroupRow label={m('people')} span={span} open={peopleOpen} onToggle={() => setPeopleOpen((value) => !value)} />
            {peopleOpen && roles.length === 0 && (
              <tr><td colSpan={span} className={`${TD} text-xs text-[var(--muted-foreground)]`}>{m('noRoles')}</td></tr>
            )}
            {peopleOpen && roles.map((role) => {
              const title = role.title || role.role_id;
              return (
                <tr key={role.role_id}>
                  <th scope="row" className={`${TD} ${STICKY} bg-[var(--background)] text-left font-normal`}>
                    <span className="flex items-center gap-2">
                      <RoleAvatar title={title} />
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{title}</span>
                        <span className="mono block text-xs text-[var(--muted-foreground)]">{role.role_id}</span>
                      </span>
                    </span>
                  </th>
                  {columns.map((column, index) => {
                    const state = stateOf(cellLevel(view, draft, role.role_id, column.key));
                    return view.can_manage ? (
                      <EditableCell key={column.key} actor={title} column={column} state={state}
                        dirty={isDirty(draft, role.role_id, column.key)} alignRight={index === columns.length - 1}
                        onChange={(next) => onDraftChange(setCell(view, draft, role.role_id, column.key, levelOf(next)))} />
                    ) : <Cell key={column.key} actor={title} column={column} state={state} hint={m(`hint.${state}`)} />;
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {view.can_manage && (changes > 0 || error) && (
        <div className="flex flex-wrap items-center gap-3 border-t border-[var(--border)] px-4 py-3 text-sm" role="region" aria-label={m('draftRegion')}>
          {error ? (
            <p className="mr-auto text-[var(--red)]">{m('conflict')}</p>
          ) : <p className="mr-auto text-[var(--muted-foreground)]" role="status">{m('unsaved', { count: changes })}</p>}
          <button type="button" className="btn" disabled={saving || changes === 0} onClick={() => { setError(null); onDraftChange({}); }}>
            {m('discard')}
          </button>
          <button type="button" className="btn primary" disabled={saving || changes === 0} onClick={() => void save()}>
            {saving ? m('saving') : m('save')}
          </button>
        </div>
      )}
    </div>
  );
}
