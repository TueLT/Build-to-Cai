import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { WithDirectory, MANAGER } from '../../test/fixtures';
import { stubFetch } from '../../test/apiStub';
import { buildSourceTree, type SourceRefExt } from './sourceTree';
import { MessageDetails } from './MessageDetails';
import { formatClock } from './MessageRow';

/** Phòng vòng 2, mục H: nguồn của câu trả lời dạng cây hai tầng. Dữ liệu tổng hợp. */
function ref(id: string, extra: Partial<SourceRefExt> = {}): SourceRefExt {
  return { source_id: id, connection_ref: 'c', provider: 'google', locator: `google-drive://${id}`, source_version: 'v1',
    content_hash: `h-${id}`, citation_ref: id, synthetic: true, access_ref: id, ...extra } as SourceRefExt;
}

const STATUS = ref('data:status', { title: 'Bảng trạng thái xe 06:10', source_kind: 'data', provider: 'mcp' });
const RULES = ref('doc:rules', { title: 'Quy định điều phối', source_kind: 'document' });
const LOOKUP = ref('lookup:1', { title: 'Tra mã trạm', source_kind: 'lookup' });
const CALC = ref('sandbox:ci_1', { source_kind: 'calculation', provider: 'sandbox', derived_from: ['data:status'] });
const REPORT = ref('report:asg-1', { title: 'Báo cáo tình trạng xe', source_kind: 'agent_report', agent_id: 'stock-analyst',
  assignment_id: 'asg-1', message_id: 'msg:run-a:final', derived_from: ['data:status', 'doc:rules', 'lookup:1'] });

describe('buildSourceTree', () => {
  it('tầng trên = nguồn không nằm trong `derived_from` của nguồn khác; tầng dưới = `derived_from`; ẩn `lookup`', () => {
    const tree = buildSourceTree([REPORT, STATUS, RULES, LOOKUP]);
    expect(tree.nodes.map((node) => node.ref.source_id)).toEqual(['report:asg-1']);
    expect(tree.nodes[0].children.map((child) => child.ref.source_id)).toEqual(['data:status', 'doc:rules']);
    expect(tree.count).toBe(3);
  });

  it('phép tính không là nguồn: đầu vào đứng vào chỗ của nó, thành dòng "Cách tính" của mức đó', () => {
    const tree = buildSourceTree([CALC, STATUS, RULES]);
    expect(tree.nodes.map((node) => node.ref.source_id)).toEqual(['data:status', 'doc:rules']);
    expect(tree.calculation?.calculations.map((item) => item.source_id)).toEqual(['sandbox:ci_1']);
    expect(tree.calculation?.inputs).toEqual(['Bảng trạng thái xe 06:10']);
  });

  it('tin cũ (không field mới): đoán loại theo provider, không có tên; nguồn của agent con (`hiddenIds`) không ở tầng trên', () => {
    const legacyTool = ref('mcp:export_kho:00000000000000000000000000000001', { provider: 'mcp' });
    const legacySandbox = ref('sandbox:ci_9', { provider: 'sandbox' });
    const childOnly = ref('kho-quy-dinh');
    const tree = buildSourceTree([legacyTool, legacySandbox, childOnly], ['kho-quy-dinh']);
    expect(tree.nodes.map((node) => [node.kind, node.title, node.tool])).toEqual([['data', null, 'export_kho']]);
    expect(tree.calculation?.calculations).toHaveLength(1);
  });
});

describe('MessageDetails — "Dựa trên: …" (mục H)', () => {
  it('dòng gọn: tối đa 2 tên nguồn cấp trên + "+N"; mở ra là cây, báo cáo của agent con mở luồng, cách tính một dòng', () => {
    stubFetch(() => undefined);
    const onOpen = vi.fn();
    const extra = [ref('doc:a', { title: 'Tài liệu A', source_kind: 'document' }), ref('doc:b', { title: 'Tài liệu B', source_kind: 'document' })];
    render(<WithDirectory><MessageDetails sources={[REPORT, STATUS, RULES, LOOKUP, CALC, ...extra]} devUser={MANAGER}
      resolveReport={() => ({ time: '2026-10-04T07:33:00Z', onOpen })} /></WithDirectory>);
    const toggle = screen.getByTestId('details-toggle');
    // Tầng trên: báo cáo, bảng trạng thái (đầu vào của phép tính trực tiếp dưới câu trả lời), A, B; "+N" đếm nguồn khác
    // nhau chưa nêu tên (quy định, A, B).
    expect(toggle).toHaveTextContent('Dựa trên:Báo cáo của Phân tích mẫu, Bảng trạng thái xe 06:10 · +3');
    expect(toggle).not.toHaveTextContent(/report:|doc:|sandbox:/);
    fireEvent.click(toggle);
    const tree = screen.getByTestId('source-tree');
    const report = within(tree).getByTestId('source-report');
    expect(report).toHaveTextContent(`Báo cáo của Phân tích mẫu· ${formatClock('2026-10-04T07:33:00Z')}Xem luồng`);
    fireEvent.click(report);
    expect(onOpen).toHaveBeenCalled();
    // Tầng dưới của báo cáo: nguồn đầu vào (lookup ẩn).
    const children = within(tree).getAllByTestId('source-child').map((node) => node.textContent);
    expect(children).toEqual(['Bảng trạng thái xe 06:10', 'Quy định điều phối']);
    expect(tree).not.toHaveTextContent('Tra mã trạm');
    // Phép tính: một dòng "Cách tính", không liệt kê như nguồn.
    expect(screen.getByTestId('source-calc')).toHaveTextContent('Cách tính: 1 phép tính trên Bảng trạng thái xe 06:10');
  });

  it('tin cũ: nhãn chung theo loại ("Dữ liệu từ <tool>", "Tài liệu"), id chỉ trong "Chi tiết kỹ thuật"', () => {
    stubFetch(() => undefined);
    const legacyTool = ref('mcp:fleet_export_vehicles:00000000000000000000000000000001', { provider: 'mcp' });
    const legacyDoc = ref('kho-quy-dinh');
    render(<WithDirectory><MessageDetails sources={[legacyTool, legacyDoc]} devUser={MANAGER} /></WithDirectory>);
    const toggle = screen.getByTestId('details-toggle');
    expect(toggle).toHaveTextContent('Dựa trên:Dữ liệu từ fleet export vehicles, Tài liệu');
    fireEvent.click(toggle);
    const nodes = screen.getAllByTestId('source-node');
    expect(nodes.map((node) => node.textContent)).toEqual(['Dữ liệu từ fleet export vehicles', 'Tài liệu']);
    expect(screen.getByTestId('details-body')).not.toHaveTextContent('kho-quy-dinh');
    fireEvent.click(within(nodes[1]).getByRole('button', { name: 'Tài liệu' }));
    fireEvent.click(within(nodes[1]).getByRole('button', { name: 'Chi tiết kỹ thuật' }));
    expect(within(nodes[1]).getByTestId('source-technical')).toHaveTextContent('google · kho-quy-dinh · v1');
  });

  it('chỉ có observation/giả thuyết/giới hạn: nút "Chi tiết & nguồn" (không "Dựa trên")', () => {
    render(<WithDirectory><MessageDetails sources={[]} devUser={MANAGER}
      report={{ observations: [], hypotheses: [], limitations: ['Chưa có dữ liệu ca đêm'] }} /></WithDirectory>);
    expect(screen.getByRole('button', { name: 'Chi tiết & nguồn' })).toBeInTheDocument();
    expect(screen.queryByText('Dựa trên:')).toBeNull();
  });
});
