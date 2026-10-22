import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithToaster } from '../../test/renderWithToaster';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { DirectoryContext, EMPTY_DIRECTORY, type AgentOption } from '../../api/useDirectory';
import type { UsageReportView } from '../../api/client';
import { UsageSettings } from './UsageSettings';

/** Dữ liệu tổng hợp theo contract `/api/v1/settings/usage` (Spec 122 §5); không phải số liệu thật. */
const ADMIN = 'user-sample-admin';
const ROOT = 'org-sample';
const ZERO = { calls: 0, unpriced_calls: 0, input_tokens: 0, cached_input_tokens: 0, cache_write_tokens: 0,
  output_tokens: 0, cost_usd: 0 };
const AGENTS = [{ agent_id: 'agent-marketing', name: 'Trợ lý marketing' }] as unknown as AgentOption[];

function report(overrides: Partial<UsageReportView> = {}): UsageReportView {
  return {
    org_id: ROOT, billing_org_id: ROOT, scope: 'tenant', month: '2026-10',
    period_start: '2026-10-01T00:00:00Z', period_end: '2026-11-01T00:00:00Z', generated_at: '2026-10-21T08:00:00Z',
    current: true, state: 'reached', cap_usd: 10, grace_usd: 1, warning_percent: 80, spent_usd: 10.4, byok_usd: 2.5,
    percent: 104, total_usd: 12.9, prices_as_of: '2026-10-21',
    by_model: [
      { ...ZERO, provider: 'openai', model: 'gpt-5.6-terra', billing: 'platform', calls: 41, input_tokens: 820_000,
        cached_input_tokens: 400_000, output_tokens: 61_000, cost_usd: 10.4 },
      { ...ZERO, provider: 'compatible', model: 'llama-fixture', billing: 'platform', calls: 2, unpriced_calls: 2 },
    ],
    by_purpose: [
      { ...ZERO, purpose: 'agent', calls: 38, cost_usd: 10.1 },
      { ...ZERO, purpose: 'approval', calls: 5, cost_usd: 0.3 },
    ],
    by_org: [
      { ...ZERO, org_id: ROOT, name: 'Cửa hàng mẫu', calls: 30, cost_usd: 8 },
      { ...ZERO, org_id: 'org-sample-space', name: 'Chiến dịch Tết', calls: 13, cost_usd: 4.9 },
    ],
    daily: [{ date: '2026-10-20', platform_usd: 6, byok_usd: 2.5 }, { date: '2026-10-21', platform_usd: 4.4, byok_usd: 0 }],
    top_runs: [{ run_id: 'run-1', org_id: ROOT, agent_id: 'agent-marketing', status: 'succeeded',
      created_at: '2026-10-21T07:00:00Z', cost_usd: 1.2, platform_usd: 1.2 }],
    ...overrides,
  };
}

afterEach(() => vi.unstubAllGlobals());

function renderPage() {
  return renderWithToaster(
    <MemoryRouter>
      <DirectoryContext.Provider value={{ ...EMPTY_DIRECTORY, agents: AGENTS }}>
        <UsageSettings devUser={ADMIN} />
      </DirectoryContext.Provider>
    </MemoryRouter>,
  );
}

describe('UsageSettings (Spec 122)', () => {
  it('hết hạn mức: thanh đầy, cảnh báo dẫn tới khóa riêng, bảng theo model, loại, space và lượt chạy', async () => {
    stubFetch((url) => url.includes('/api/v1/settings/usage') ? jsonResponse(report()) : undefined);
    renderPage();
    expect(await screen.findByText('Đã hết hạn mức')).toBeTruthy();
    expect(screen.getByRole('progressbar', { name: 'Hạn mức tháng đã dùng' }).getAttribute('aria-valuenow')).toBe('100');
    expect(screen.getByText(/Đã hết hạn mức tháng này: yêu cầu mới tạm dừng/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Thêm khóa API' }).getAttribute('href')).toBe('/settings/providers');
    expect(screen.getByText(/trên khóa API riêng của tổ chức \(không tính vào hạn mức\)/)).toBeTruthy();

    const byModel = screen.getByRole('region', { name: 'Theo model' });
    const terra = within(byModel).getByText('gpt-5.6-terra').closest('tr') as HTMLElement;
    expect(within(terra).getByText('Khóa nền tảng')).toBeTruthy();
    expect(within(terra).getByText(/từ cache/)).toBeTruthy();
    const llama = within(byModel).getByText('llama-fixture').closest('tr') as HTMLElement;
    expect(within(llama).getByText('Chưa có giá').getAttribute('title')).toMatch(/chưa có trong bảng giá/);

    expect(within(screen.getByRole('region', { name: 'Theo loại lời gọi' })).getByText('Duyệt tự động')).toBeTruthy();
    const bySpace = screen.getByRole('region', { name: 'Theo space' });
    expect(within(bySpace).getByText('Cửa hàng mẫu (tổ chức gốc)')).toBeTruthy();
    expect(within(bySpace).getByText('Chiến dịch Tết')).toBeTruthy();
    expect(within(screen.getByRole('region', { name: 'Lượt chạy tốn nhất' })).getByText('Trợ lý marketing')).toBeTruthy();
    expect(screen.getByText(/cập nhật ngày 2026-10-21/)).toBeTruthy();
  });

  it('chuyển sang tháng trước, quay lại tháng hiện tại; tháng trống báo chưa có lời gọi', async () => {
    const stub = stubFetch((url) => {
      if (!url.includes('/api/v1/settings/usage')) return undefined;
      return url.includes('month=2026-09')
        ? jsonResponse(report({ month: '2026-09', current: false, state: 'ok', spent_usd: 0, byok_usd: 0, percent: 0,
          by_model: [], by_purpose: [], by_org: [], daily: [], top_runs: [] }))
        : jsonResponse(report({ state: 'warning', spent_usd: 8.5, percent: 85 }));
    });
    renderPage();
    expect(await screen.findByText('Đã dùng 85% hạn mức tháng này.')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Tháng sau' }) as HTMLButtonElement).disabled).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Tháng trước' }));
    await waitFor(() => expect(screen.getAllByText('Chưa có lời gọi model nào trong tháng này.').length).toBe(3));
    expect(screen.queryByText(/Đã dùng 85%/)).toBeNull();
    expect(screen.queryByRole('region', { name: 'Theo space' })).toBeNull();
    expect(stub.callsTo('month=2026-09')).toHaveLength(1);

    fireEvent.click(screen.getByRole('button', { name: 'Tháng sau' }));
    expect(await screen.findByText('Đã dùng 85% hạn mức tháng này.')).toBeTruthy();
  });

  it('không giới hạn: không có thanh hạn mức; space không có nút thêm khóa', async () => {
    stubFetch((url) => url.includes('/api/v1/settings/usage')
      ? jsonResponse(report({ state: 'unlimited', cap_usd: null, grace_usd: null, percent: null })) : undefined);
    const { unmount } = renderPage();
    expect(await screen.findByText('Tổ chức không có hạn mức tháng.')).toBeTruthy();
    expect(screen.queryByRole('progressbar')).toBeNull();
    unmount();

    vi.unstubAllGlobals();
    stubFetch((url) => url.includes('/api/v1/settings/usage')
      ? jsonResponse(report({ org_id: 'org-sample-space', scope: 'space', state: 'exhausted', spent_usd: 11.2 })) : undefined);
    renderPage();
    expect(await screen.findByText(/phần du di cho việc đang chạy/)).toBeTruthy();
    expect(screen.getByText(/Hạn mức là của tổ chức gốc/)).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Thêm khóa API' })).toBeNull();
  });
});
