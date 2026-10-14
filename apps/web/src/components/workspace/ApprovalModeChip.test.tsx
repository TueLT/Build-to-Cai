import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';
import { ApprovalModeContext, useApprovalModeState } from '../../api/useApprovalMode';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { ApprovalModeChip } from './ApprovalModeChip';
import { ApprovalModeSettings, ModelSettingsPanel } from './SettingsView';
import { renderWithToaster } from '../../test/renderWithToaster';

/** Dữ liệu tổng hợp theo contract `/api/v1/me/preferences` (Spec 054 §1); không phải dữ liệu thật. */
const MANAGER = 'user-sample-manager';
const DEFAULT_PREFS = { approval_mode: 'auto', effective_approval_mode: 'auto', org_auto_mode_disabled: false, version: 0,
  updated_at: null };

function WithApproval({ children }: { children: ReactNode }) {
  const state = useApprovalModeState(MANAGER);
  return <ApprovalModeContext.Provider value={state}>{children}</ApprovalModeContext.Provider>;
}

function preferencesHandler(view: typeof DEFAULT_PREFS, onPut?: (body: Record<string, unknown>) => Response) {
  return (url: string, init?: RequestInit) => {
    if (!url.endsWith('/api/v1/me/preferences')) return undefined;
    if (init?.method === 'PUT') return onPut ? onPut(JSON.parse(String(init.body))) : undefined;
    return jsonResponse(view);
  };
}

describe('Chế độ duyệt (Spec 054 §1)', () => {
  it('chip cạnh ô nhập: mặc định Tự động, bấm đổi sang Duyệt kế hoạch và lưu kèm expected_version', async () => {
    const stub = stubFetch(preferencesHandler(DEFAULT_PREFS, (body) => jsonResponse({
      ...DEFAULT_PREFS, approval_mode: body.approval_mode, effective_approval_mode: body.approval_mode, version: 1 })));
    render(<WithApproval><ApprovalModeChip /></WithApproval>);

    const chip = await screen.findByRole('button', { name: /Chế độ duyệt: Tự động/ });
    expect(chip).toHaveTextContent('Tự động');
    fireEvent.click(chip);
    expect(await screen.findByRole('button', { name: /Chế độ duyệt: Duyệt kế hoạch trước/ })).toHaveTextContent('Duyệt kế hoạch');
    const put = stub.calls.find((call) => call.method === 'PUT');
    expect(put?.body).toEqual({ approval_mode: 'plan_first', expected_version: 0 });
    expect(put?.headers['Idempotency-Key']).toBeTruthy();
  });

  it('lưu lỗi (409 đổi ở máy khác) thì quay về bản của server', async () => {
    // Máy khác đã lưu bản 2 (`auto`): PUT với version 0 bị 409, GET sau lỗi trả bản mới nhất của server.
    let view = DEFAULT_PREFS;
    const stub = stubFetch((url, init) => {
      if (!url.endsWith('/api/v1/me/preferences')) return undefined;
      if (init?.method === 'PUT') {
        view = { ...DEFAULT_PREFS, version: 2 };
        return errorResponse(409, 'conflict', 'Thiết lập đã được sửa ở nơi khác.');
      }
      return jsonResponse(view);
    });
    render(<WithApproval><ApprovalModeChip /></WithApproval>);
    fireEvent.click(await screen.findByRole('button', { name: /Chế độ duyệt: Tự động/ }));
    await waitFor(() => expect(screen.getByTestId('approval-mode-chip')).toHaveAttribute('title', 'Chưa đổi được chế độ duyệt.'));
    expect(screen.getByTestId('approval-mode-chip')).toHaveTextContent('Tự động');
    await waitFor(() => expect(stub.calls.filter((call) => call.method === 'GET')).toHaveLength(2));
  });

  it('admin org tắt Tự động: chip khóa ở Duyệt kế hoạch và nói lý do; Cài đặt khóa lựa chọn', async () => {
    stubFetch(preferencesHandler({ ...DEFAULT_PREFS, effective_approval_mode: 'plan_first', org_auto_mode_disabled: true }));
    renderWithToaster(<WithApproval><ApprovalModeChip /><ApprovalModeSettings /></WithApproval>);

    const chip = await screen.findByRole('button', { name: /admin của org đã tắt chế độ Tự động/ });
    expect(chip).toBeDisabled();
    expect(chip).toHaveTextContent('Duyệt kế hoạch');
    expect(screen.getByRole('note')).toHaveTextContent('mọi yêu cầu chạy "Duyệt kế hoạch trước"');
    for (const radio of screen.getAllByRole('radio')) expect(radio).toBeDisabled();
  });

  it('mục Cài đặt chọn chế độ, cùng trạng thái với chip', async () => {
    const stub = stubFetch(preferencesHandler(DEFAULT_PREFS, (body) => jsonResponse({
      ...DEFAULT_PREFS, approval_mode: body.approval_mode, effective_approval_mode: body.approval_mode, version: 1 })));
    renderWithToaster(<WithApproval><ApprovalModeChip /><ApprovalModeSettings /></WithApproval>);

    const auto = await screen.findByRole('radio', { name: /^Tự động/ });
    await waitFor(() => expect(auto).toBeChecked());
    fireEvent.click(screen.getByRole('radio', { name: /^Duyệt kế hoạch trước/ }));
    expect(await screen.findByText('Đã lưu. Áp dụng cho yêu cầu kế tiếp.')).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: /^Duyệt kế hoạch trước/ })).toBeChecked();
    expect(screen.getByTestId('approval-mode-chip')).toHaveTextContent('Duyệt kế hoạch');
    expect(stub.calls.filter((call) => call.method === 'PUT').map((call) => call.body)).toEqual([
      { approval_mode: 'plan_first', expected_version: 0 }]);
  });

  it('trang Model: công tắc org "Cho phép chế độ Tự động" gửi auto_mode_disabled', async () => {
    const view = {
      max_output_tokens: null, model_ref: null, max_model_steps: null, tree_max_model_steps: null, reasoning_summary: null,
      max_tokens: null, tree_max_tokens: null, tree_max_seconds: null, auto_mode_disabled: false,
      effective_max_output_tokens: 4000, max_output_tokens_ceiling: 4000, effective_max_model_steps: 16,
      max_model_steps_ceiling: 16, effective_tree_max_model_steps: 48, tree_max_model_steps_ceiling: 48,
      effective_max_tokens: 400000, max_tokens_ceiling: 400000, effective_tree_max_tokens: 1200000,
      tree_max_tokens_ceiling: 1200000, effective_tree_max_seconds: 900, tree_max_seconds_ceiling: 900,
      effective_reasoning_summary: 'auto', default_reasoning_summary: 'auto', reasoning_summary_available: true,
      model_catalog: ['model-coordinator'], model_labels: {}, version: 2, updated_by: null, updated_at: null,
    };
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/api/v1/settings/model/revisions')) return jsonResponse({ items: [], next_cursor: null });
      if (!url.endsWith('/api/v1/settings/model')) return undefined;
      if (init?.method === 'PUT') return jsonResponse({ ...view, ...JSON.parse(String(init.body)), version: 3 });
      return jsonResponse(view);
    });
    renderWithToaster(<ModelSettingsPanel devUser={MANAGER} />);

    const allow = await screen.findByRole('checkbox', { name: /Cho phép chế độ Tự động/ });
    expect(allow).toBeChecked();
    fireEvent.click(allow);
    fireEvent.click(screen.getByRole('button', { name: 'Lưu cài đặt' }));
    await screen.findByText('Đã lưu (phiên bản 3).');
    expect(stub.calls.find((call) => call.method === 'PUT')?.body).toMatchObject({ expected_version: 2,
      auto_mode_disabled: true });
  });
});
