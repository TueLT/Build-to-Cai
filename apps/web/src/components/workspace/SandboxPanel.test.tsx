import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import type { RunView, SandboxExecutionsView } from '../../api/client';
import { changeLanguage } from '../../i18n';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { WithDirectory, directoryValue, member } from '../../test/fixtures';
import { SandboxPanel } from './SandboxPanel';

/** Dữ liệu tổng hợp theo Template test `_sample_sandbox` (Spec 024); không phải dữ liệu thật. */
const OWNER = 'user-sandbox-owner';
const ANALYST = 'ticket-analyst';

const RUN: RunView = {
  run_id: 'run-analyst', status: 'succeeded', wait_reason: null, wait_id: null, wait_revision: null, proposal_id: null,
  agent_ref: ANALYST, child_refs: [], output_refs: [], version: 3, has_debate: false, has_sandbox: true,
};

function view(overrides: Partial<SandboxExecutionsView['items'][number]> = {}): SandboxExecutionsView {
  return {
    run_id: RUN.run_id,
    items: [
      { call_id: 'ci_read', source_id: 'sandbox:ci_read', agent_ref: ANALYST, status: 'completed',
        code: "df = pd.read_csv('/mnt/data/ticket-export.csv')", outputs: [{ type: 'logs', logs: '48 dòng' }],
        files: [{ file_id: 'rf_1', name: 'ticket-export.csv', digest: 'a'.repeat(64) }], produced_files: [],
        duration_ms: 2400, created_at: '2026-09-29T08:00:00Z', withheld: false },
      { call_id: 'ci_mean', source_id: 'sandbox:ci_mean', agent_ref: ANALYST, status: 'completed',
        code: "df.groupby('category').mean()", outputs: [],
        files: [{ file_id: 'rf_1', name: 'ticket-export.csv', digest: 'a'.repeat(64) }],
        produced_files: [{ file_id: 'rf_2', name: 'sandbox-trung-binh.csv', digest: 'b'.repeat(64) }],
        duration_ms: 2400, created_at: '2026-09-29T08:00:01Z', withheld: false, ...overrides },
    ],
  };
}

const directory = directoryValue({ members: new Map([
  [ANALYST, member({ member_id: ANALYST, kind: 'agent', display_name: 'Phân tích sổ ticket (mẫu)' })],
]) });

function renderPanel(body: SandboxExecutionsView | Response) {
  const stub = stubFetch((url) => (url.includes(`/runs/${RUN.run_id}/sandbox-executions`)
    ? (body instanceof Response ? body : jsonResponse(body)) : undefined));
  render(<WithDirectory value={directory}><SandboxPanel run={RUN} devUser={OWNER} /></WithDirectory>);
  return stub;
}

describe('SandboxPanel', () => {
  afterEach(async () => { await changeLanguage('vi'); });

  it('thu gọn mặc định; mở rộng thấy code, output và file theo từng lần chạy', async () => {
    renderPanel(view());
    const region = await screen.findByRole('region', { name: 'Chạy code trong sandbox của Phân tích sổ ticket (mẫu)' });
    expect(within(region).getByText('2 lần chạy')).toBeInTheDocument();
    expect(within(region).getByText(/phân tích thăm dò/)).toBeInTheDocument();
    expect(screen.queryByTestId('sandbox-code')).not.toBeInTheDocument();

    fireEvent.click(within(region).getByRole('button', { name: 'Xem code và output' }));
    const first = within(region).getByRole('listitem', { name: 'Lần chạy 1' });
    expect(within(first).getByTestId('sandbox-code')).toHaveTextContent("pd.read_csv('/mnt/data/ticket-export.csv')");
    expect(within(first).getByTestId('sandbox-output')).toHaveTextContent('48 dòng');
    expect(within(first).getByText('sandbox:ci_read')).toBeInTheDocument();
    expect(within(first).getByText('File đã gắn: ticket-export.csv')).toBeInTheDocument();
    const second = within(region).getByRole('listitem', { name: 'Lần chạy 2' });
    expect(within(second).getByText('Không có output văn bản.')).toBeInTheDocument();
    expect(within(second).getByText('File code sinh ra: sandbox-trung-binh.csv')).toBeInTheDocument();

    fireEvent.click(within(region).getByRole('button', { name: 'Ẩn code và output' }));
    expect(screen.queryByTestId('sandbox-code')).not.toBeInTheDocument();
  });

  it('ẩn code/output khi viewer không còn quyền đọc nguồn', async () => {
    renderPanel(view({ code: null, outputs: [], withheld: true }));
    fireEvent.click(await screen.findByRole('button', { name: 'Xem code và output' }));
    const second = screen.getByRole('listitem', { name: 'Lần chạy 2' });
    expect(within(second).getByText('Code và output không còn khả dụng với quyền truy cập hiện tại.')).toBeInTheDocument();
    expect(within(second).queryByTestId('sandbox-code')).not.toBeInTheDocument();
  });

  it('không vẽ gì khi run không có lần chạy', async () => {
    const empty = renderPanel({ run_id: RUN.run_id, items: [] });
    await waitFor(() => expect(empty.callsTo('/sandbox-executions')).toHaveLength(1));
    expect(screen.queryByRole('region')).not.toBeInTheDocument();
  });

  it('báo lỗi khi API lỗi', async () => {
    renderPanel(errorResponse(403, 'forbidden', 'Không có quyền'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Không tải được các lần chạy code.');
  });

  it('hiển thị tiếng Anh', async () => {
    await changeLanguage('en');
    renderPanel(view());
    const region = await screen.findByRole('region', { name: 'Code run in the sandbox of Phân tích sổ ticket (mẫu)' });
    expect(within(region).getByRole('button', { name: 'Show code and output' })).toBeInTheDocument();
  });
});
