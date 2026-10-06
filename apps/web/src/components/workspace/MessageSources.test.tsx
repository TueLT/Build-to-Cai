import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MessageSources } from './MessageSources';
import { MANAGER } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';

const CALL = '0123456789abcdef0123456789abcdef';
const MCP_SOURCE = {
  source_id: `mcp:ticket_lookup:${CALL}`, connection_ref: 'mcp:ticket_lookup', provider: 'mcp' as const,
  locator: `mcp://ticket_lookup/${CALL}`, source_version: 'manifest:abc', content_hash: 'h1',
  citation_ref: `mcp:ticket_lookup:${CALL}`, synthetic: false, access_ref: 'tool:ticket_lookup',
};

describe('MessageSources', () => {
  it('evidence tool MCP: mở kết quả tool đã lưu qua source viewer, ghi rõ dữ liệu không tin cậy', async () => {
    const stub = stubFetch((url) => url.includes('/api/v1/sources/')
      ? jsonResponse({ source_ref: MCP_SOURCE, kind: 'tool', title: 'Tra ticket', body: 'ticket_id: TCK-1001\nstatus: open',
        rows: [], passage_locator: 'tool_result' })
      : undefined);
    render(<MessageSources sources={[MCP_SOURCE]} devUser={MANAGER} />);
    fireEvent.click(screen.getByRole('button', { name: '1 nguồn' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xem kết quả tool: ticket_lookup' }));
    const region = await screen.findByRole('region', { name: `Nội dung nguồn ${MCP_SOURCE.source_id}` });
    expect(region).toHaveTextContent('dữ liệu không tin cậy');
    expect(await screen.findByText(/ticket_id: TCK-1001/)).toBeInTheDocument();
    const [call] = stub.callsTo('/api/v1/sources/');
    expect(call.url).toContain(encodeURIComponent(MCP_SOURCE.source_id));
    expect(call.url).toContain('expected_hash=h1');
  });

  it('lần chạy code trong sandbox (Spec 024): mở code + output đã audit qua source viewer', async () => {
    const SANDBOX = {
      source_id: 'sandbox:ci_mean', connection_ref: 'sandbox:code_sandbox', provider: 'sandbox' as const,
      locator: `sandbox://ci_mean?inputs=mcp:ticket_export:${CALL}`, source_version: 'container:cntr_1',
      content_hash: 'h2', citation_ref: 'sandbox:ci_mean', synthetic: false, access_ref: 'tool:code_sandbox',
    };
    stubFetch((url) => url.includes('/api/v1/sources/')
      ? jsonResponse({ source_ref: SANDBOX, kind: 'tool', title: 'code_sandbox',
        body: 'Code: df.groupby(category).mean() / Output: mang 12.5', rows: [], passage_locator: 'sandbox_execution' })
      : undefined);
    render(<MessageSources sources={[SANDBOX]} devUser={MANAGER} />);
    fireEvent.click(screen.getByRole('button', { name: '1 nguồn' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xem kết quả tool: code_sandbox' }));
    const region = await screen.findByRole('region', { name: 'Nội dung nguồn sandbox:ci_mean' });
    expect(region).toHaveTextContent('phân tích thăm dò');
    expect(await screen.findByText(/mang 12.5/)).toBeInTheDocument();
  });

  it('sandbox: code hiện thành khối code Python, output là khối riêng giữ nguyên khoảng trắng', async () => {
    const SANDBOX = {
      source_id: 'sandbox:ci_rows', connection_ref: 'sandbox:code_sandbox', provider: 'sandbox' as const,
      locator: 'sandbox://ci_rows?inputs=', source_version: 'container:cntr_1', content_hash: 'h3',
      citation_ref: 'sandbox:ci_rows', synthetic: false, access_ref: 'tool:code_sandbox',
    };
    stubFetch((url) => url.includes('/api/v1/sources/')
      ? jsonResponse({ source_ref: SANDBOX, kind: 'tool', title: 'code_sandbox', rows: [], passage_locator: 'sandbox_execution',
        body: 'Code:\nd1 = pd.read_csv(f)\nd1.shape\n\nOutput:\n   vehicle_id  trang_thai\n0  TX0001      SAN_SANG' })
      : undefined);
    render(<MessageSources sources={[SANDBOX]} devUser={MANAGER} collapsed={false} />);
    fireEvent.click(screen.getByRole('button', { name: 'Xem kết quả tool: code_sandbox' }));
    const block = await screen.findByTestId('code-block');
    expect(block).toHaveTextContent('python');
    expect(block.querySelector('pre')?.textContent).toBe('d1 = pd.read_csv(f)\nd1.shape\n');
    expect(block).not.toHaveTextContent('Output');
    expect(screen.getByTestId('code-output').querySelector('pre')?.textContent)
      .toBe('   vehicle_id  trang_thai\n0  TX0001      SAN_SANG');
    expect(screen.queryByText(/Vị trí: sandbox_execution/)).not.toBeInTheDocument();
    expect(screen.queryByText(/container:cntr_1/)).not.toBeInTheDocument();
  });

  it('kết quả tool là JSON: định dạng lại thành khối code json', async () => {
    stubFetch((url) => url.includes('/api/v1/sources/')
      ? jsonResponse({ source_ref: MCP_SOURCE, kind: 'tool', title: 'Tra ticket', rows: [], passage_locator: 'tool_result',
        body: '{"ticket_id":"TCK-1001","rows":2}' })
      : undefined);
    render(<MessageSources sources={[MCP_SOURCE]} devUser={MANAGER} collapsed={false} />);
    fireEvent.click(screen.getByRole('button', { name: 'Xem kết quả tool: ticket_lookup' }));
    const block = await screen.findByTestId('code-block');
    expect(block).toHaveTextContent('json');
    expect(block.querySelector('pre')?.textContent).toBe('{\n  "ticket_id": "TCK-1001",\n  "rows": 2\n}\n');
  });

  it('nguồn MCP sai hình dạng không mở viewer', () => {
    render(<MessageSources sources={[{ ...MCP_SOURCE, source_id: 'mcp:ticket_lookup:khong-hop-le' }]} devUser={MANAGER} />);
    fireEvent.click(screen.getByRole('button', { name: '1 nguồn' }));
    expect(screen.getAllByRole('button')).toHaveLength(1);
    expect(screen.getByText(/Nguồn: mcp:ticket_lookup:khong-hop-le/)).toBeInTheDocument();
  });

  it('Spec 040: một chip "N nguồn" (đếm nguồn khác nhau), bấm mới mở danh sách; nguồn corpus cũng nằm trong chip', () => {
    const CORPUS = { ...MCP_SOURCE, source_id: 'kho-quy-dinh', provider: 'google' as const, locator: 'google-drive://kho-quy-dinh',
      connection_ref: 'workspace_drive', citation_ref: 'kho-quy-dinh', access_ref: 'kho-quy-dinh', synthetic: true };
    render(<MessageSources sources={[MCP_SOURCE, CORPUS, MCP_SOURCE]} devUser={MANAGER} />);
    const chip = screen.getByRole('button', { name: '2 nguồn' });
    expect(chip).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(/Nguồn: kho-quy-dinh/)).toBeNull();
    expect(screen.queryByRole('button', { name: /Xem kết quả tool/ })).toBeNull();
    fireEvent.click(chip);
    expect(chip).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getAllByRole('button', { name: 'Xem kết quả tool: ticket_lookup' })).toHaveLength(1);
    expect(screen.getByText('Nguồn: kho-quy-dinh · Mô phỏng')).toBeInTheDocument();
  });

  it('Spec 040: hiddenIds bỏ nguồn của agent con; hết nguồn thì không vẽ gì; collapsed=false hiện thẳng danh sách', () => {
    const { rerender } = render(<MessageSources sources={[MCP_SOURCE]} devUser={MANAGER} hiddenIds={[MCP_SOURCE.source_id]} />);
    expect(screen.queryByRole('group', { name: 'Nguồn của tin nhắn' })).toBeNull();
    rerender(<MessageSources sources={[MCP_SOURCE]} devUser={MANAGER} collapsed={false} />);
    expect(screen.queryByTestId('sources-chip')).toBeNull();
    expect(screen.getByRole('button', { name: 'Xem kết quả tool: ticket_lookup' })).toBeInTheDocument();
  });
});
