import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithToaster } from '../../test/renderWithToaster';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import type { ApprovalRulesView } from '../../api/client';
import { ApprovalRulesSettings } from './ApprovalRulesSettings';

/** Dữ liệu tổng hợp theo contract `/api/v1/approval-rules` (Spec 167); không phải dữ liệu thật. */
const MANAGER = 'user-sample-manager';
const ADMIN = 'user-sample-admin';
const T0 = '2026-10-22T08:00:00Z';
const RULE = { rule_id: `arule_${'a'.repeat(32)}`, behavior: 'allow_auto', text: 'Cho phép giao việc rà soát kho',
  agent_id: null, action: 'assign_task', connector_id: null, origin: 'card', owner: 'me', applies: true, version: 1,
  created_at: T0, updated_at: T0 } as const;
const ORG_RULE = { ...RULE, rule_id: `arule_${'b'.repeat(32)}`, behavior: 'ask_first', text: 'Hỏi trước mọi việc ngoài giờ',
  action: null, origin: 'settings', owner: 'org' } as const;
const APP = { connector_id: 'meta-pages', name: 'Meta Pages', human_only: true, level: 'default', org_level: 'default' } as const;
const DRIVE = { connector_id: 'google-drive', name: 'Google Drive', human_only: false, level: 'default', org_level: 'ask' } as const;

function view(overrides: Partial<ApprovalRulesView> = {}): ApprovalRulesView {
  return { rules: [RULE], org_rules: [ORG_RULE], apps: [DRIVE, APP], members_can_allow: true, settings_version: 0,
    max_rules: 50, can_manage_org: false, ...overrides };
}

afterEach(() => vi.unstubAllGlobals());

describe('ApprovalRulesSettings (Spec 167)', () => {
  it('thành viên: thấy quy tắc của tổ chức chỉ đọc, thêm và xóa quy tắc của mình', async () => {
    const stub = stubFetch((url, init) => {
      if (!url.includes('/approval-rules')) return undefined;
      if (init?.method === 'POST') return jsonResponse({ ...RULE, rule_id: `arule_${'c'.repeat(32)}` }, 201);
      if (init?.method === 'DELETE') return new Response(null, { status: 204 });
      return jsonResponse(view());
    });
    renderWithToaster(<ApprovalRulesSettings devUser={MANAGER} />);
    const section = await screen.findByRole('region', { name: 'Quy tắc duyệt' });
    expect(section).toHaveTextContent('Hỏi trước mọi việc ngoài giờ');
    // Quy tắc của tổ chức: không có nút sửa/xóa cho thành viên.
    expect(screen.queryByRole('button', { name: 'Xóa quy tắc: Hỏi trước mọi việc ngoài giờ' })).not.toBeInTheDocument();
    expect(section).toHaveTextContent('Áp cho: assign_task');
    expect(screen.queryByRole('region', { name: 'Quy tắc của tổ chức' })).not.toBeInTheDocument();

    const form = screen.getByRole('form', { name: 'Thêm quy tắc của bạn' });
    fireEvent.change(within(form).getByLabelText('Câu quy tắc'), { target: { value: 'Hỏi tôi trước khi gửi email' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Thêm quy tắc' }));
    await waitFor(() => expect(stub.callsTo('/approval-rules').filter((call) => call.method === 'POST')).toHaveLength(1));
    expect(stub.callsTo('/approval-rules').find((call) => call.method === 'POST')!.body).toEqual({
      behavior: 'ask_first', text: 'Hỏi tôi trước khi gửi email', agent_id: null, scope: 'own' });

    fireEvent.click(screen.getByRole('button', { name: 'Xóa quy tắc: Cho phép giao việc rà soát kho' }));
    await waitFor(() => expect(stub.callsTo(`/approval-rules/${RULE.rule_id}`).filter((call) => call.method === 'DELETE'))
      .toHaveLength(1));
  });

  it('tổ chức tắt Tự cho phép: quy tắc không áp, lựa chọn Tự cho phép bị khóa', async () => {
    stubFetch((url) => url.includes('/approval-rules')
      ? jsonResponse(view({ members_can_allow: false, rules: [{ ...RULE, applies: false }] })) : undefined);
    renderWithToaster(<ApprovalRulesSettings devUser={MANAGER} />);
    expect(await screen.findByText('Không áp')).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('Tổ chức không cho thành viên thêm quy tắc Tự cho phép');
    const form = screen.getByRole('form', { name: 'Thêm quy tắc của bạn' });
    expect(within(form).getByRole('radio', { name: /Tự cho phép/ })).toBeDisabled();
    expect(within(form).getByRole('radio', { name: /Hỏi trước/ })).toBeEnabled();
  });

  it('theo ứng dụng: ứng dụng luôn cần người duyệt không chọn được "Cho phép tất cả"', async () => {
    const stub = stubFetch((url, init) => {
      if (url.includes('/approval-rules/apps/google-drive') && init?.method === 'PUT') {
        return jsonResponse({ ...DRIVE, level: 'allow_all' });
      }
      return url.includes('/approval-rules') ? jsonResponse(view()) : undefined;
    });
    renderWithToaster(<ApprovalRulesSettings devUser={MANAGER} />);
    const apps = await screen.findByRole('region', { name: 'Theo ứng dụng' });
    expect(apps).toHaveTextContent('Tổ chức đặt: Luôn hỏi trước');
    const meta = within(apps).getByLabelText('Meta Pages');
    expect(within(meta).getByRole('option', { name: 'Cho phép tất cả' })).toBeDisabled();
    fireEvent.change(within(apps).getByLabelText('Google Drive'), { target: { value: 'allow_all' } });
    await waitFor(() => expect(stub.callsTo('/approval-rules/apps/google-drive')).toHaveLength(1));
    expect(stub.callsTo('/approval-rules/apps/google-drive')[0].body).toEqual({ scope: 'own', level: 'allow_all' });
  });

  it('người quản trị: sửa quy tắc tổ chức, công tắc thành viên, lỗi xung đột tải lại', async () => {
    let version = 0;
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/approval-rules/org-settings')) {
        return version === 0 ? errorResponse(409, 'conflict', 'Thiết lập đã được sửa ở nơi khác.') : undefined;
      }
      if (url.includes('/approval-rules')) return jsonResponse(view({ can_manage_org: true, settings_version: version }));
      return undefined;
    });
    renderWithToaster(<ApprovalRulesSettings devUser={ADMIN} />);
    const org = await screen.findByRole('region', { name: 'Quy tắc của tổ chức' });
    expect(screen.getByRole('button', { name: 'Xóa quy tắc: Hỏi trước mọi việc ngoài giờ' })).toBeInTheDocument();
    const toggle = within(org).getByRole('switch', { name: 'Thành viên được thêm quy tắc Tự cho phép' });
    expect(toggle).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(toggle);
    await waitFor(() => expect(stub.callsTo('/org-settings')).toHaveLength(1));
    expect(stub.callsTo('/org-settings')[0].body).toEqual({ members_can_allow: false, expected_version: 0 });
    // 409 → tải lại danh sách.
    await waitFor(() => expect(stub.callsTo('/approval-rules').filter((call) => call.method === 'GET').length)
      .toBeGreaterThan(1));
    version = 1;
  });
});
