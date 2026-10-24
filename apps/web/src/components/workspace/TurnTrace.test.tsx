import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { AgentThreadSummary, RunActivityItem } from '../../api/client';
import { jsonResponse, stubFetch } from '../../test/apiStub';
import { WithDirectory } from '../../test/fixtures';
import { ResultLine, TraceGroup, traceCalls, traceLabel } from './TurnTrace';
import { doneSummary, isRawToolLabel, tallyActions } from './turnSummary';
import { itemActivity } from './liveStatus';
import i18n from '../../i18n';

/** Sửa đổi 12/10/2026 (Spec 062): nhóm việc liền nhau kiểu Claude Code. Dữ liệu tổng hợp, không phải dữ liệu thật. */
const VIEWER = 'user-sample-manager';
const at = (second: number) => new Date(Date.UTC(2026, 9, 12, 8, 0, second)).toISOString();

function step(id: string, second: number, extra: Partial<RunActivityItem> = {}): RunActivityItem {
  return { step_id: id, run_id: 'run-1', agent_ref: 'sample-orchestrator', kind: 'tool_call', status: 'ok', step_no: 1,
    tool_id: 'knowledge_search', activity_label: 'tra cứu tài liệu FIXTURE', reasoning_requested: false,
    started_at: at(second), ...extra } as RunActivityItem;
}

const skill = (id: string, second: number, extra: Partial<RunActivityItem> = {}) => step(id, second, {
  tool_id: 'skill_load', activity_label: 'đọc kỹ năng Lập kế hoạch', args_preview: '{"skill_id":"lap-ke-hoach","path":"mau/bieu-mau.md"}',
  ...extra });

describe('TraceGroup', () => {
  it('thu gọn mặc định thành một dòng bằng lời thường; mở ra mỗi việc một dòng', () => {
    render(<TraceGroup items={[skill('s1', 1), skill('s2', 2), step('d1', 3)]} devUser={VIEWER} />);
    const summary = screen.getByTestId('trace-group-summary');
    expect(summary).toHaveTextContent(/^Tra 1 tài liệu · đọc 2 kỹ năng›$/);
    expect(summary).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('trace-line')).toBeNull();
    fireEvent.click(summary);
    expect(summary).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getAllByTestId('trace-line').map((line) => line.textContent)).toEqual([
      'Đọc kỹ năng Lập kế hoạch', 'Đọc kỹ năng Lập kế hoạch', 'Tra cứu tài liệu FIXTURE']);
  });

  it('đang chạy: vòng quay + việc mới nhất ở dạng tiếp diễn, vẫn thu gọn; run đã kết thúc thì không quay', () => {
    const items = [skill('s1', 1), step('d1', 2, { status: 'running' })];
    const { rerender } = render(<TraceGroup items={items} devUser={VIEWER} />);
    const group = screen.getByTestId('trace-group');
    expect(group).toHaveAttribute('data-status', 'running');
    expect(screen.getByTestId('trace-group-summary')).toHaveTextContent(/^Đang tra cứu tài liệu FIXTURE…›$/);
    expect(screen.getByTestId('trace-group-summary')).toHaveAttribute('aria-expanded', 'false');
    rerender(<TraceGroup items={items} ended devUser={VIEWER} />);
    expect(screen.getByTestId('trace-group')).toHaveAttribute('data-status', 'idle');
    expect(screen.getByTestId('trace-group-summary')).toHaveTextContent(/^○Tra 1 tài liệu · đọc 1 kỹ năng›$/);
  });

  it('có việc lỗi → dấu ✕ (cảnh báo → ⚠) cho cả nhóm, kèm chữ cho trình đọc màn hình; dòng lỗi ghi rõ', () => {
    const { unmount } = render(<TraceGroup items={[step('d1', 1, { status: 'warning' }), step('d2', 2)]} devUser={VIEWER} />);
    expect(screen.getByTestId('trace-group')).toHaveAttribute('data-status', 'warning');
    expect(screen.getByTestId('trace-group-summary')).toHaveTextContent('⚠Tra 2 tài liệu · có việc không có dữ liệu');
    unmount();
    render(<TraceGroup items={[step('d1', 1, { status: 'warning' }), step('d2', 2, { status: 'error' })]} devUser={VIEWER} />);
    expect(screen.getByTestId('trace-group')).toHaveAttribute('data-status', 'failed');
    const summary = screen.getByTestId('trace-group-summary');
    expect(summary).toHaveTextContent(/^✕Tra 2 tài liệu · có việc lỗi›$/);
    fireEvent.click(summary);
    expect(screen.getAllByTestId('trace-line')[1]).toHaveTextContent('✕Tra cứu tài liệu FIXTURE · lỗi');
  });

  it('F13: lỗi đã được gỡ (sau đó cùng tool thành công) → nhóm ⚠, không ✕; dòng của việc lỗi vẫn ✕', () => {
    const memory = (id: string, second: number, extra: Partial<RunActivityItem> = {}) => step(id, second, {
      tool_id: 'memory', activity_label: 'dùng memory /memories/user/MEMORY.md', ...extra });
    render(<TraceGroup items={[memory('m1', 1), memory('m2', 2, { status: 'error' }), memory('m3', 3)]} devUser={VIEWER} />);
    expect(screen.getByTestId('trace-group')).toHaveAttribute('data-status', 'warning');
    expect(screen.getByTestId('trace-group-summary')).toHaveTextContent(/^⚠/);
    fireEvent.click(screen.getByTestId('trace-group-summary'));
    expect(screen.getAllByTestId('trace-line')[1]).toHaveTextContent(/^✕/);
  });

  it('một việc: hiện thẳng dòng của việc; bấm xem kỹ năng và tệp đã đọc (không có tham số thô)', () => {
    render(<TraceGroup items={[skill('s1', 1, { duration_ms: 40, result_chars: 820 })]} devUser={VIEWER} />);
    expect(screen.queryByTestId('trace-group')).toBeNull();
    const line = screen.getByTestId('trace-line');
    expect(line).toHaveTextContent(/^Đọc kỹ năng Lập kế hoạch$/);
    fireEvent.click(line.closest('button')!);
    const detail = screen.getByTestId('trace-detail');
    expect(detail).toHaveTextContent('Kỹ nănglap-ke-hoach');
    expect(detail).toHaveTextContent('Tệpmau/bieu-mau.md');
    expect(detail).toHaveTextContent('Thời lượng40 ms');
    expect(detail).toHaveTextContent('Kết quả820 ký tự');
    expect(within(detail).queryByTestId('trace-args')).toBeNull();
    fireEvent.click(line.closest('button')!);
    expect(screen.queryByTestId('trace-detail')).toBeNull();
  });

  it('việc xong bình thường không có dấu ✓ (dòng và dòng nhóm); ✕/⚠ vẫn còn', () => {
    render(<TraceGroup items={[step('d1', 1), step('d2', 2, { status: 'error' }), step('d3', 3, { status: 'warning' })]}
      devUser={VIEWER} />);
    fireEvent.click(screen.getByTestId('trace-group-summary'));
    const lines = screen.getAllByTestId('trace-line');
    expect(lines[0].textContent).toBe('Tra cứu tài liệu FIXTURE');
    expect(lines[0].querySelector('[aria-hidden="true"]')).toBeNull();
    expect(lines[1].textContent).toBe('✕Tra cứu tài liệu FIXTURE · lỗi');
    expect(lines[2].textContent).toBe('⚠Tra cứu tài liệu FIXTURE · không có dữ liệu');
    expect(document.body).not.toHaveTextContent('✓');
  });

  it('ResultLine: "@agent xong" không có ✓; xong một phần ⚠, không xong ✕', () => {
    const thread = (status: string) => ({ thread_id: `asg-${status}`, to_agent_ref: 'stock-analyst', status,
      objective_preview: 'Đọc số liệu kho', plan_step: null } as unknown as AgentThreadSummary);
    render(<WithDirectory>{['done', 'partial', 'failed'].map((status) => <ResultLine key={status} thread={thread(status)} />)}</WithDirectory>);
    const [done, partial, failed] = screen.getAllByTestId('trace-result');
    expect(done.textContent).not.toContain('✓');
    expect(done).toHaveTextContent(/xong· Đọc số liệu kho$/);
    expect(partial.textContent?.startsWith('⚠')).toBe(true);
    expect(failed.textContent?.startsWith('✕')).toBe(true);
  });

  it('tham số bị cắt (không phải JSON hợp lệ) hiện nguyên văn', () => {
    render(<TraceGroup items={[step('d1', 1, { args_preview: '{"query":"ca sáng KV01 và…' })]} devUser={VIEWER} />);
    fireEvent.click(screen.getByTestId('trace-line').closest('button')!);
    expect(screen.getByTestId('trace-args').textContent).toBe('{"query":"ca sáng KV01 và…');
  });

  it('chạy code: lời gọi `sandbox_run` và bản ghi `sandbox_exec` của nó là một dòng; bấm thấy code + output của đúng lần chạy', async () => {
    const stub = stubFetch((url) => (url.includes('/runs/run-1/sandbox-executions') ? jsonResponse({ run_id: 'run-1', items: [
      { call_id: 'ci_a', source_id: 'sandbox:ci_a', agent_ref: 'sample-orchestrator', status: 'completed', code: 'print(40 + 2)',
        outputs: [{ type: 'logs', logs: '42' }], files: [], produced_files: [], duration_ms: 900, created_at: at(3), withheld: false },
      { call_id: 'ci_b', source_id: 'sandbox:ci_b', agent_ref: 'sample-orchestrator', status: 'completed', code: 'print(7)',
        outputs: [], files: [], produced_files: [], duration_ms: 900, created_at: at(5), withheld: true },
    ] }) : undefined));
    const items = [
      step('run', 2, { tool_id: 'sandbox_run', activity_label: 'chạy code', step_no: 4, args_preview: '{"code_chars":13}' }),
      step('exec', 3, { kind: 'sandbox_exec', tool_id: null, call_id: 'ci_a', step_no: 4, duration_ms: 900 }),
      step('other', 5, { kind: 'sandbox_exec', tool_id: null, call_id: 'ci_b', step_no: 7 }),
    ];
    expect(traceCalls(items).map((call) => [call.item.step_id, call.exec?.step_id ?? null])).toEqual([
      ['run', 'exec'], ['other', null]]);
    render(<TraceGroup items={items} devUser={VIEWER} />);
    const summary = screen.getByTestId('trace-group-summary');
    // Hai bản ghi của một lần chạy chỉ đếm một lần.
    expect(summary).toHaveTextContent(/^Chạy phép tính 2 lần›$/);
    fireEvent.click(summary);
    const lines = screen.getAllByTestId('trace-line');
    expect(lines.map((line) => line.textContent)).toEqual(['Chạy code', 'Chạy code']);
    fireEvent.click(lines[0].closest('button')!);
    const detail = screen.getByTestId('trace-detail');
    expect(await within(detail).findByTestId('sandbox-code')).toHaveTextContent('print(40 + 2)');
    expect(within(detail).getByTestId('sandbox-output')).toHaveTextContent('42');
    expect(within(detail).queryByTestId('trace-args')).toBeNull();
    // Lần chạy viewer không còn quyền đọc nguồn: code/output ẩn (như thẻ code).
    fireEvent.click(lines[1].closest('button')!);
    expect(await screen.findByText('Code và kết quả dựa trên nguồn bạn chưa có quyền đọc nên đang được ẩn.')).toBeInTheDocument();
    expect(screen.queryByText('print(7)')).toBeNull();
    expect(stub.callsTo('/runs/run-1/sandbox-executions').length).toBeGreaterThanOrEqual(2);
  });
});

describe('nhãn tool connector (F4 12/10/2026)', () => {
  const t = i18n.t.bind(i18n) as unknown as Parameters<typeof itemActivity>[1];
  const raw = (tool: string, label: string) => step('c', 1, { tool_id: tool, activity_label: label,
    args_preview: '{"range":"raw__geo!A1:H13"}' });

  it('nhãn thô kiểu cũ (tool id + args) không hiện: thay bằng loại việc; args còn ở chi tiết', () => {
    expect(isRawToolLabel('gọi sheets_read raw__geo!A1:H13', 'sheets_read')).toBe(true);
    expect(isRawToolLabel('gọi sheets_describe', 'google.sheets_describe')).toBe(true);
    expect(isRawToolLabel('đọc dữ liệu: Bảng tính FIXTURE', 'sheets_read')).toBe(false);
    const item = raw('sheets_read', 'gọi sheets_read raw__geo!A1:H13');
    expect(traceLabel(item, t)).toBe('đọc dữ liệu');
    expect(itemActivity(item, t)).toBe('đang đọc dữ liệu');
    expect(itemActivity(raw('fleet_get_readiness', ''), t)).toBe('đang đọc dữ liệu');
    expect(traceLabel(raw('sheets_read', 'đọc dữ liệu: Bảng tính FIXTURE'), t)).toBe('đọc dữ liệu: Bảng tính FIXTURE');

    render(<TraceGroup items={[item]} devUser={VIEWER} />);
    const line = screen.getByTestId('trace-line');
    expect(line).not.toHaveTextContent('sheets_read');
    expect(line).not.toHaveTextContent('raw__geo');
    fireEvent.click(line.closest('button')!);
    expect(screen.getByTestId('trace-args')).toHaveTextContent('raw__geo!A1:H13');
  });
});

describe('lưu tệp (Spec 140 §8b)', () => {
  it('files_save và artifact_render đếm là "lưu tệp", không phải "đọc tệp"', () => {
    const t = i18n.getFixedT('vi');
    const tally = tallyActions([
      step('a', 1, { kind: 'tool_call', tool_id: 'files_read' }),
      step('b', 2, { kind: 'tool_call', tool_id: 'files_save' }),
      step('c', 3, { kind: 'tool_call', tool_id: 'files_save' }),
      step('d', 4, { kind: 'tool_call', tool_id: 'artifact_render' }),
    ]);
    expect([tally.file, tally.save, tally.data]).toEqual([1, 3, 0]);
    expect(doneSummary(tally, t, (ref) => ref)).toBe('Đã đọc 1 tệp · lưu 3 tệp');
  });
});
