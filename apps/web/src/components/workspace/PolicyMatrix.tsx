import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import {
  asApiError, updateRoleConnectorPolicy, type ApiError, type ConnectorColumnView, type RoleConnectorPolicyView,
} from '../../api/client';
import { useDirectory } from '../../api/useDirectory';
import { AgentRefAvatar } from './AgentAvatar';
import { ConnectorLogo } from './connectorLogo';
import {
  HUMAN_STATES, agentName, cellLevel, draftCommand, draftCount, isDirty, levelOf, setCell, stateOf,
  type HumanState, type PolicyDraft,
} from './policyMatrixModel';

/** Ô hàng Người 4 trạng thái (Spec 069); ô agent: `none` (không dùng), `read`, `write`. */
type CellState = HumanState | 'none';

const TH = 'text-left font-medium text-[13px] whitespace-nowrap text-[var(--muted-foreground)] py-2.5 px-3 border-b border-[var(--border)]';
const TD = 'py-2.5 px-3 align-middle border-b border-[var(--border)]';
// Cột Actor dính bên trái khi bảng cuộn ngang ở màn hẹp; cần nền đặc để cột connector không lộ qua.
const STICKY = 'sticky left-0 z-[1]';
const PILL = 'inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium';

/** Phần nhìn thấy của ô: pill đặc (đọc · ghi), pill nhạt (đọc), viền đỏ (chặn), — (agent không dùng), · (chưa khai). */
function CellMark({ state }: { state: CellState }) {
  const { t } = useTranslation();
  const label = t(`admin.roles.matrix.state.${state}`);
  if (state === 'write') return <span className={`${PILL} bg-[var(--foreground)] text-[var(--background)]`}>{label}</span>;
  if (state === 'read') return <span className={`${PILL} bg-[var(--muted)] text-[var(--foreground)]`}>{label}</span>;
  if (state === 'blocked') {
    return <span className={`${PILL} border border-[color-mix(in_srgb,var(--red)_45%,transparent)] text-[var(--red)]`}>{label}</span>;
  }
  if (state === 'none') return <span className="text-[var(--muted-foreground)]">—</span>;
  return <span className="text-[var(--muted-foreground)] opacity-60">·</span>;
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
 * Ô hàng Người sửa được: `<select>` gốc trong suốt phủ lên pill — menu của trình duyệt không bị khung bảng cuộn ngang
 * cắt, dùng được bàn phím và màn cảm ứng. Ô đã đổi (chưa lưu) có viền xanh.
 */
function EditableCell({ actor, column, state, dirty, onChange }: {
  actor: string; column: ConnectorColumnView; state: HumanState; dirty: boolean; onChange: (state: HumanState) => void;
}) {
  const { t } = useTranslation();
  const m = (key: string, options?: Record<string, unknown>) => t(`admin.roles.matrix.${key}`, options);
  return (
    <td className={TD} title={m(`hint.${state}`)}>
      <span className={`relative inline-flex min-h-7 min-w-12 items-center gap-1 rounded-md px-1 focus-within:ring-2 focus-within:ring-[var(--ring)] hover:bg-[var(--muted)] ${
        dirty ? 'ring-1 ring-[var(--blue)]' : ''}`}>
        <span aria-hidden="true"><CellMark state={state} /></span>
        <span aria-hidden="true" className="text-[10px] text-[var(--muted-foreground)]">▾</span>
        <select value={state} onChange={(event) => onChange(event.target.value as HumanState)}
          aria-label={m('cellLabel', { actor, connector: column.label, state: m(`state.${state}`) })}
          className="absolute inset-0 h-full w-full cursor-pointer opacity-0">
          {HUMAN_STATES.map((option) => <option key={option} value={option}>{m(`state.${option}`)} — {m(`option.${option}`)}</option>)}
        </select>
      </span>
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

function GroupRow({ label, span }: { label: string; span: number }) {
  return (
    <tr className="bg-[var(--sidebar)]">
      <th scope="rowgroup" colSpan={span} className={`${TH} !py-1.5 text-xs`}>
        <span className={`${STICKY} inline-block`}>{label}</span>
      </th>
    </tr>
  );
}

/**
 * Ma trận "Policy theo actor" (Spec 069): hàng là role con người và agent, cột là đơn vị connector (backend tính). Hàng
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
  const m = (key: string, options?: Record<string, unknown>) => t(`admin.roles.matrix.${key}`, options);
  const columns = view.columns ?? [];
  const roles = view.roles ?? [];
  const agents = view.agents ?? [];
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
      setError(failure);
      // 409: Template vừa có version mới (lưu ở màn khác) → đọc lại ngay, giữ các ô đã sửa để bấm Lưu lần nữa.
      if (failure.status === 409) onReload();
    } finally {
      setSaving(false);
    }
  };

  const span = columns.length + 1;
  const agentHint = (access: 'none' | 'read' | 'write', capped: boolean) =>
    capped ? m('cappedHint') : access === 'write' ? m('writeHint') : undefined;
  return (
    <div>
      <div className="table-scroll overflow-x-auto">
        <table className="w-full border-collapse text-[13px]" style={{ minWidth: 240 + columns.length * 132 }} aria-label={m('title')}>
          <thead>
            <tr className="bg-[var(--sidebar)]">
              <th scope="col" className={`${TH} ${STICKY} min-w-[220px] bg-[var(--sidebar)]`}>{m('actor')}</th>
              {columns.map((column) => (
                <th key={column.key} scope="col" className={TH} title={(column.tool_ids ?? []).join(', ')}>
                  <span className="inline-flex items-center gap-2 text-[var(--foreground)]">
                    <span className="grid h-5 w-5 place-items-center"><ConnectorLogo product={column.product ?? undefined} name={column.label} /></span>
                    {column.label}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <GroupRow label={m('people')} span={span} />
            {roles.length === 0 && (
              <tr><td colSpan={span} className={`${TD} text-xs text-[var(--muted-foreground)]`}>{m('noRoles')}</td></tr>
            )}
            {roles.map((role) => {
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
                  {columns.map((column) => {
                    const state = stateOf(cellLevel(view, draft, role.role_id, column.key));
                    return view.can_manage ? (
                      <EditableCell key={column.key} actor={title} column={column} state={state}
                        dirty={isDirty(draft, role.role_id, column.key)}
                        onChange={(next) => onDraftChange(setCell(view, draft, role.role_id, column.key, levelOf(next)))} />
                    ) : <Cell key={column.key} actor={title} column={column} state={state} hint={m(`hint.${state}`)} />;
                  })}
                </tr>
              );
            })}
          </tbody>
          <tbody>
            <GroupRow label={m('agents')} span={span} />
            {agents.map((agent) => {
              const name = agentName(directory.agents, agent.agent_id);
              return (
                <tr key={agent.agent_id}>
                  <th scope="row" className={`${TD} ${STICKY} bg-[var(--background)] text-left font-normal`}>
                    <span className="flex items-center gap-2">
                      <span className="grid h-6 w-6 flex-none place-items-center"><AgentRefAvatar agentRef={agent.agent_id} size={20} /></span>
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{name}</span>
                        {onEditAgent && (
                          <button type="button" onClick={() => onEditAgent(agent.agent_id)}
                            aria-label={m('editInTemplateOf', { agent: name })}
                            className="text-xs text-[var(--blue)] hover:underline focus-visible:underline">
                            {m('editInTemplate')}
                          </button>
                        )}
                      </span>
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
        </table>
      </div>
      {view.can_manage && (changes > 0 || error) && (
        <div className="flex flex-wrap items-center gap-3 border-t border-[var(--border)] px-4 py-3 text-sm" role="region" aria-label={m('draftRegion')}>
          {error ? (
            <p className="mr-auto text-[var(--red)]" role="alert">{error.status === 409 ? m('conflict') : error.message}</p>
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
