import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApprovalPanel } from './ApprovalPanel';
import type { ApprovalView } from '../../api/client';
import { MANAGER, REVIEWER, WithDirectory, directoryValue } from '../../test/fixtures';
import { jsonResponse, stubFetch } from '../../test/apiStub';

const FUTURE = new Date(Date.now() + 3_600_000).toISOString();

function approval(overrides: Partial<ApprovalView>): ApprovalView {
  return {
    proposal_id: 'prop-1', revision: 1, version: 1, run_id: 'run-1', status: 'pending', approver_ref: MANAGER,
    action: 'assign_task', recipient_ref: REVIEWER, candidates: [], content_digest: 'digest', expires_at: FUTURE,
    source_refs: [], effect_ref: null, kind: 'effect', step: null,
    canonical_payload: { title: 'Rà soát kho A', summary: 'Tồn kho lệch', requested_followup: 'Kiểm tra thực tế kho A' },
    ...overrides,
  };
}

function renderPanel(view: ApprovalView, extra: (url: string) => Response | undefined = () => undefined) {
  const stub = stubFetch((url) => url.endsWith(`/api/v1/approvals/${encodeURIComponent(view.proposal_id)}`) ? jsonResponse(view) : extra(url));
  render(<WithDirectory><ApprovalPanel proposalId={view.proposal_id} devUser={MANAGER} onClose={vi.fn()} /></WithDirectory>);
  return stub;
}

describe('ApprovalPanel', () => {
  it('effect: loại, effect type và danh sách ứng viên người nhận', async () => {
    renderPanel(approval({ candidates: [REVIEWER, 'user-sample-reviewer-2'] }));
    expect(await screen.findByTestId('approval-kind')).toHaveTextContent('Việc có tác động');
    // Mã loại effect không nằm ở cột quyết định (chỉ trong "Chi tiết kỹ thuật").
    expect(screen.getByRole('complementary', { name: 'Quyết định' })).not.toHaveTextContent('assign_task');
    const candidates = screen.getByRole('region', { name: 'Ứng viên người nhận' });
    const items = within(candidates).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('Chuyên viên rà soát 1');
    expect(items[0]).toHaveTextContent('Được đề xuất');
    expect(items[1]).toHaveTextContent('Không khả dụng');
    expect(screen.getByText('Kiểm tra thực tế kho A')).toBeInTheDocument();
  });

  it('assignment: đề xuất giao việc cho người, gửi quyết định từ chối kèm version', async () => {
    const view = approval({ proposal_id: 'asg-1:approval', kind: 'assignment', action: 'assignment.human_task',
      canonical_payload: { title: 'Giao việc cho Chuyên viên', summary: 'Kiểm tra kệ B', requested_followup: 'Kiểm tra kệ B' } });
    const stub = renderPanel(view, (url) => url.includes('/decisions')
      ? jsonResponse({ decision_id: 'd1', proposal_id: view.proposal_id, proposal_revision: 1, choice: 'reject', processing_status: 'accepted', status: 'rejected' }, 202)
      : undefined);
    expect(await screen.findByTestId('approval-kind')).toHaveTextContent('Giao việc cho người');
    expect(screen.getByText('Đề xuất giao việc cho')).toBeInTheDocument();
    expect(screen.getByTestId('approval-status')).toHaveTextContent('Chờ duyệt');
    fireEvent.click(screen.getByLabelText(/Từ chối/));
    fireEvent.click(screen.getByRole('button', { name: 'Từ chối' }));
    expect(await screen.findByText(/Đã ghi nhận quyết định/)).toBeInTheDocument();
    // Thẻ trạng thái ở đầu cập nhật theo biên nhận, không còn "Chờ duyệt".
    expect(screen.getByTestId('approval-status')).toHaveTextContent('Đã từ chối');
    const [call] = stub.callsTo('/decisions');
    expect(call.body).toEqual({ proposal_revision: 1, expected_version: 1, choice: 'reject', comment: null });
    // Chỉ effect mới có bản ghi chuyển việc để theo dõi.
    expect(stub.callsTo('/effect')).toHaveLength(0);
  });

  it('gửi quyết định xong: đầu thẻ đọc lại trạng thái từ server, không đứng ở "Chờ duyệt"', async () => {
    let decided = false;
    const view = approval({ proposal_id: 'asg-2:approval', kind: 'assignment', action: 'assignment.human_task' });
    stubFetch((url) => {
      if (url.includes('/decisions')) {
        decided = true;
        return jsonResponse({ decision_id: 'd2', proposal_id: view.proposal_id, proposal_revision: 1, choice: 'reject',
          processing_status: 'accepted' }, 202);
      }
      return url.endsWith(`/api/v1/approvals/${encodeURIComponent(view.proposal_id)}`)
        ? jsonResponse(decided ? { ...view, status: 'rejected', version: 2 } : view) : undefined;
    });
    render(<WithDirectory><ApprovalPanel proposalId={view.proposal_id} devUser={MANAGER} onClose={vi.fn()} /></WithDirectory>);
    expect(await screen.findByTestId('approval-status')).toHaveTextContent('Chờ duyệt');
    fireEvent.click(screen.getByLabelText(/Từ chối/));
    fireEvent.click(screen.getByRole('button', { name: 'Từ chối' }));
    expect(await screen.findByText(/Đã ghi nhận quyết định/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('approval-status')).toHaveTextContent('Đã từ chối'));
  });

  it('plan: tiêu đề dùng tên hiển thị của agent, bỏ mã trích dẫn thô, lựa chọn duyệt bằng lời thường', async () => {
    renderPanel(approval({
      proposal_id: 'run-2:plan', kind: 'plan', action: 'plan.approval', recipient_ref: 'sample-orchestrator',
      canonical_payload: { title: 'Kế hoạch của sample-orchestrator: Rà soát kho A', summary: 'Kho A' },
      plan: {
        title: 'Rà soát kho A', agent_ref: 'sample-orchestrator', allowed_agents: ['sample-orchestrator'],
        scope: 'Kho A, tuần này [51c3c6cba2364ac6b28efde5864f464c:0]',
        steps: [{ step_id: 's1', number: 1, title: 'Đọc số liệu [mau-ke-hoach/1o4mAbCdEf#**4\\. Nguyên tắc chung**]',
                  agent_ref: null, expected_output: 'Bảng số liệu' }],
        assumptions: ['Dữ liệu tổng hợp [51c3c6cba2364ac6b28efde5864f464c:1, mcp:fleet_export_kpi:0123456789abcdef0123456789abcdef]'],
        open_questions: ['Có so tuần trước?'],
      },
    }));
    expect(await screen.findByRole('heading', { name: 'Kế hoạch của Điều phối mẫu: Rà soát kho A' })).toBeInTheDocument();
    const details = screen.getByLabelText('Duyệt kế hoạch');
    // Sửa đổi 12/10/2026: không hiện phạm vi và giả định.
    expect(details).not.toHaveTextContent('Kho A, tuần này');
    expect(details).toHaveTextContent('Đọc số liệu');
    expect(details).not.toHaveTextContent('Dữ liệu tổng hợp');
    expect(details.textContent).not.toMatch(/51c3c6|mau-ke-hoach|mcp:|\[/);
    expect(screen.getByLabelText(/Duyệt/, { selector: 'input[value="approve"]' })).toBeInTheDocument();
    expect(screen.getByText('Đồng ý cho thực hiện đúng nội dung đề xuất đang hiển thị, không thêm bớt.')).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('canonical payload');
  });

  it('step: mô tả, lý do, nguồn duyệt, hành động giao việc và corpus cần duyệt; revise bắt buộc góp ý', async () => {
    const view = approval({
      proposal_id: 'run-1:step:1', kind: 'step', action: 'step.approval', recipient_ref: 'sample-orchestrator',
      canonical_payload: { title: 'Duyệt bước', summary: 'Giao phân tích' },
      step: {
        description: 'Giao phân tích số liệu kho A', reason: 'Phạm vi chưa rõ', origin: 'agent_request',
        agent_ref: 'sample-orchestrator', corpus_refs: ['service-handbook'],
        action: { outcome_kind: 'delegate', assignments: [{ target_agent_id: 'sample-orchestrator', objective: 'Đọc số liệu kho A' }] },
      },
    });
    const stub = renderPanel(view);
    expect(await screen.findByTestId('approval-kind')).toHaveTextContent('Duyệt một bước');
    expect(screen.getByText('Giao phân tích số liệu kho A')).toBeInTheDocument();
    expect(screen.getByText('Phạm vi chưa rõ')).toBeInTheDocument();
    expect(screen.getByText('Agent tự xin duyệt')).toBeInTheDocument();
    expect(screen.getByText(/Đọc số liệu kho A/)).toBeInTheDocument();
    expect(screen.getByText('service-handbook')).toBeInTheDocument();
    expect(screen.queryByText('Đề xuất chuyển cho')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Yêu cầu sửa/));
    fireEvent.click(screen.getByRole('button', { name: 'Gửi yêu cầu sửa' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('bắt buộc có nội dung góp ý');
    expect(stub.callsTo('/decisions')).toHaveLength(0);
  });

  it('effect gọi tool ghi: connector, tool, mức rủi ro, đúng đối số; sau khi duyệt hiện receipt hoặc "chưa xác nhận"', async () => {
    const view = approval({
      proposal_id: 'run-9:proposal', action: 'update_ticket_status', recipient_ref: 'tool:ticket_update_status',
      canonical_payload: { title: 'Đóng ticket TCK-1002', summary: 'Ticket đã xử lý xong',
        fields: { ticket_id: 'TCK-1002', status: 'closed' } },
      tool_effect: { tool_id: 'ticket_update_status', connector: 'mcp', connector_id: 'servicedesk',
        remote_tool: 'update_ticket_status', risk_tier: 'W',
        input_schema: { type: 'object' } },
    });
    const effect = { effect_id: 'effect_1', effect_type: 'update_ticket_status', proposal_id: view.proposal_id,
      proposal_revision: 1, status: 'unconfirmed', version: 3, reason: 'effect_outcome_unconfirmed',
      task_ref: null, receipt_ref: null, tool_ref: null, call_id: null, result_status: null, result_digest: null };
    const stub = renderPanel(view, (url) => {
      if (url.includes('/decisions')) {
        return jsonResponse({ decision_id: 'd1', proposal_id: view.proposal_id, proposal_revision: 1, choice: 'approve',
          processing_status: 'accepted', status: 'approved' }, 202);
      }
      return url.includes('/effect') ? jsonResponse(effect) : undefined;
    });
    const section = await screen.findByRole('region', { name: 'Gọi tool ghi ra hệ thống ngoài' });
    expect(within(section).getByTestId('tool-effect-tier')).toHaveTextContent('W');
    expect(within(section).getByText('servicedesk')).toBeInTheDocument();
    expect(within(section).getByText('update_ticket_status')).toBeInTheDocument();
    // Người duyệt không thấy địa chỉ máy chủ connector.
    expect(within(section).queryByText('Máy chủ')).not.toBeInTheDocument();
    const args = within(section).getByRole('table', { name: 'Đối số sẽ gửi' });
    expect(within(args).getByText('ticket_id')).toBeInTheDocument();
    expect(within(args).getByText('"TCK-1002"')).toBeInTheDocument();
    expect(within(args).getByText('"closed"')).toBeInTheDocument();
    // Không có người nhận: không hiện "Đề xuất chuyển cho".
    expect(screen.queryByText('Đề xuất chuyển cho')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/^Duyệt/, { selector: 'input' }));
    fireEvent.click(screen.getByRole('button', { name: 'Duyệt và cho chạy' }));
    expect(await screen.findByText('Trạng thái gọi tool')).toBeInTheDocument();
    expect(await screen.findByText('Chưa xác nhận kết quả')).toBeInTheDocument();
    expect(screen.getByText(/Platform không tự gọi lại/)).toBeInTheDocument();
    expect(stub.callsTo('/effect')).toHaveLength(1);  // trạng thái cuối: dừng theo dõi
  });

  it('template_update chạy xong thì tải lại danh bạ: agent vừa tạo hiện ngay ở thanh bên và Tổng quan', async () => {
    const view = approval({
      proposal_id: 'run-11:proposal', action: 'template_update', recipient_ref: 'tool:template_update',
      canonical_payload: { title: 'Sửa Template: tạo agent tro-giang', summary: 'Tạo trợ giảng' },
      template_update: { status: 'ok', base_version: 2, note: 'Tạo trợ giảng',
        files: [{ path: 'agents/tro-giang/agent.yaml', change: 'create', diff: '+agent_id: tro-giang' }] },
    });
    const effect = { effect_id: 'effect_2', effect_type: 'template_update', proposal_id: view.proposal_id,
      proposal_revision: 1, status: 'succeeded', version: 2, reason: null, task_ref: null, receipt_ref: null,
      tool_ref: null, call_id: 'call-1', result_status: 'success', result_digest: null };
    stubFetch((url) => {
      if (url.endsWith(`/api/v1/approvals/${encodeURIComponent(view.proposal_id)}`)) return jsonResponse(view);
      if (url.includes('/decisions')) {
        return jsonResponse({ decision_id: 'd1', proposal_id: view.proposal_id, proposal_revision: 1, choice: 'approve',
          processing_status: 'accepted', status: 'approved' }, 202);
      }
      return url.includes('/effect') ? jsonResponse(effect) : undefined;
    });
    const reload = vi.fn();
    render(<WithDirectory value={directoryValue({ reload })}>
      <ApprovalPanel proposalId={view.proposal_id} devUser={MANAGER} onClose={vi.fn()} />
    </WithDirectory>);
    fireEvent.click(await screen.findByLabelText(/^Duyệt/, { selector: 'input' }));
    fireEvent.click(screen.getByRole('button', { name: 'Duyệt và cho chạy' }));
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
  });

  it('effect ghi Sheet: thẻ duyệt hiện diff trước → sau, ô công thức và lý do máy chủ sẽ từ chối (Spec 032)', async () => {
    const view = approval({
      proposal_id: 'run-10:proposal', action: 'sheets_update_cells', recipient_ref: 'tool:sheets_update_cells',
      canonical_payload: { title: 'Sửa kế hoạch', summary: 'Cập nhật số xe bảo dưỡng',
        fields: { spreadsheet_id: 'sheet-1', range: "'Tuần 40'!D4:E4", values: '[[4, 16]]' } },
      tool_effect: { tool_id: 'sheets_update_cells', connector: 'mcp', connector_id: 'google-workspace',
        remote_tool: 'sheets_update_cells', risk_tier: 'X',
        input_schema: { type: 'object' },
        preview: { status: 'ok', summary: 'Ghi đè 2 ô có thay đổi', target: "'Tuần 40'!D4:E4", name: 'Kế hoạch (tổng hợp)',
          sheet: 'Tuần 40', changes: [
            { cell: 'D4', before: '3', after: '4' },
            { cell: 'E4', before: '15', after: '16', before_formula: '=C4+D4' },
            { cell: 'B11', kind: 'format', before: 'nền mặc định, thường', after: 'nền #fff2cc, đậm', value_after: '0.90' },
          ], changes_total: 5, changes_truncated: true, warnings: ['Sheet có hàng ẩn trong vùng'],
          blocked: { code: 'formula_protected', message: 'ô E4 đang có công thức' } } },
    });
    renderPanel(view);
    const preview = await screen.findByTestId('tool-preview');
    const table = within(preview).getByRole('table', { name: 'Xem trước thay đổi' });
    expect(within(table).getByText('D4')).toBeInTheDocument();
    expect(within(table).getByText('15')).toHaveClass('line-through');
    expect(within(table).getByText('16')).toBeInTheDocument();
    expect(within(table).getByText('=C4+D4')).toBeInTheDocument();
    expect(within(table).getByText('(định dạng)')).toBeInTheDocument();
    expect(within(preview).getByTestId('tool-preview-blocked')).toHaveTextContent('formula_protected');
    expect(within(preview).getByText('Sheet có hàng ẩn trong vùng')).toBeInTheDocument();
    expect(within(preview).getByText('Chỉ hiện 3 / 5 thay đổi.')).toBeInTheDocument();
  });

  it('effect quảng cáo Meta: thẻ duyệt hiện ai nhìn thấy, khoản chi theo tiền tệ và cột "Mục" (Spec 132)', async () => {
    renderPanel(approval({
      proposal_id: 'run-12:proposal', action: 'meta_ads_set_status', recipient_ref: 'tool:meta_ads_set_status',
      canonical_payload: { title: 'Bật quảng cáo', summary: 'Bật chiến dịch Tết',
        fields: { object_id: '238000000000001', status: 'ACTIVE' } },
      tool_effect: { tool_id: 'meta_ads_set_status', connector: 'mcp', connector_id: 'meta-ads',
        remote_tool: 'meta_ads_set_status', risk_tier: 'W',
        input_schema: { type: 'object' },
        preview: { status: 'ok', summary: 'Bật quảng cáo (bắt đầu chi tiền)', target: '238000000000001',
          name: 'Tết 2027 - nhận diện', visibility: 'Quảng cáo hiển thị với người xem theo nhắm mục tiêu',
          changes: [{ cell: 'status', before: 'PAUSED', after: 'ACTIVE' }], changes_total: 1, changes_truncated: false,
          warnings: [], blocked: null,
          spend: { ad_account_id: 'act_2002', currency: 'USD', daily_budget: 25.5, lifetime_budget: null,
            monthly_max: 775.2, account_spend_cap: null, amount_spent: 120, note: 'Chi theo ngân sách ngày' } } },
    }));
    const preview = await screen.findByTestId('tool-preview');
    expect(within(preview).getByTestId('tool-preview-visibility')).toHaveTextContent('Ai nhìn thấy: Quảng cáo hiển thị');
    expect(within(preview).getByText(/^Đích:/)).toBeInTheDocument();
    const table = within(preview).getByRole('table', { name: 'Xem trước thay đổi' });
    expect(within(table).getByRole('columnheader', { name: 'Mục' })).toBeInTheDocument();
    const spend = within(preview).getByRole('group', { name: 'Khoản chi nếu duyệt' });
    expect(spend).toHaveTextContent('act_2002');
    expect(spend).toHaveTextContent(/25,50\s?US\$ mỗi ngày/);
    expect(spend).toHaveTextContent(/Tối đa khoảng 775,20\s?US\$ mỗi tháng/);
    expect(spend).toHaveTextContent('Chi theo ngân sách ngày');
  });

  it('quảng cáo vượt trần chi tiêu admin đặt: thẻ duyệt hiện trần và câu giải thích, không mã kỹ thuật (Spec 135)', async () => {
    renderPanel(approval({
      proposal_id: 'run-14:proposal', action: 'google_ads_update_budget', recipient_ref: 'tool:google_ads_update_budget',
      canonical_payload: { title: 'Đổi ngân sách', summary: 'Tăng ngân sách chiến dịch Tết',
        fields: { campaign_id: '111', daily_budget: 300000 } },
      tool_effect: { tool_id: 'google_ads_update_budget', connector: 'mcp', connector_id: 'google-ads',
        remote_tool: 'google_ads_update_budget', risk_tier: 'W',
        input_schema: { type: 'object' },
        preview: { status: 'ok', summary: 'Đổi ngân sách ngày', target: '111', changes: [
          { cell: 'ngân sách ngày', before: '200.000 VND', after: '300.000 VND' }], changes_total: 1,
          changes_truncated: false, warnings: [],
          blocked: { code: 'spend_cap_exceeded', message: 'khoản chi cam kết vượt trần' },
          spend: { ad_account_id: '1234567890', currency: 'VND', daily_budget: 300000, lifetime_budget: null,
            monthly_max: 9120000, account_spend_cap: null, amount_spent: null, cai_monthly_cap: 5000000, note: null } } },
    }));
    const preview = await screen.findByTestId('tool-preview');
    const spend = within(preview).getByRole('group', { name: 'Khoản chi nếu duyệt' });
    expect(spend).toHaveTextContent(/Trần chi tiêu admin đặt: 5\.000\.000\s?₫ một tháng/);
    const blocked = within(preview).getByTestId('tool-preview-blocked');
    expect(blocked).toHaveTextContent(/Vượt trần chi tiêu admin đặt \(5\.000\.000\s?₫ một tháng\)/);
    expect(blocked).not.toHaveTextContent('spend_cap_exceeded');
  });

  it('bài TikTok: thẻ duyệt có link mở nội dung (chỉ https), cảnh báo và lý do máy chủ sẽ từ chối (Spec 133)', async () => {
    const tiktok = (link: string) => approval({
      proposal_id: 'run-13:proposal', action: 'tiktok_publish_video', recipient_ref: 'tool:tiktok_publish_video',
      canonical_payload: { title: 'Đăng video Tết', summary: 'Đăng video lên TikTok',
        fields: { video_url: link, privacy_level: 'PUBLIC_TO_EVERYONE' } },
      tool_effect: { tool_id: 'tiktok_publish_video', connector: 'mcp', connector_id: 'tiktok-content',
        remote_tool: 'tiktok_publish_video', risk_tier: 'X',
        input_schema: { type: 'object' },
        preview: { status: 'ok', summary: 'Đăng video lên TikTok @hoamai.shop', target: 'hoamai.shop', name: '@hoamai.shop',
          link, visibility: 'Công khai: mọi người trên TikTok đều xem được',
          changes: [{ cell: 'quyền riêng tư', before: '', after: 'Công khai' }], changes_total: 1, changes_truncated: false,
          warnings: ['TikTok gắn nhãn "Promotional content" cho bài.'],
          blocked: { code: 'invalid_argument', message: 'tài khoản đã tắt duet' } } },
    });
    renderPanel(tiktok('https://media.hoamai.example/tet.mp4'));
    const preview = await screen.findByTestId('tool-preview');
    const link = within(preview).getByRole('link', { name: 'Mở nội dung (tab mới)' });
    expect(link).toHaveAttribute('href', 'https://media.hoamai.example/tet.mp4');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(within(preview).getByText('TikTok gắn nhãn "Promotional content" cho bài.')).toBeInTheDocument();
    expect(within(preview).getByTestId('tool-preview-blocked')).toHaveTextContent('tài khoản đã tắt duet');
    cleanup();
    // Link không phải https (javascript:, http:) không thành thẻ <a>.
    renderPanel(tiktok('javascript:alert(1)'));
    expect(within(await screen.findByTestId('tool-preview')).queryByRole('link')).toBeNull();
  });

  it('không lấy được bản xem trước: báo rõ, vẫn hiện đối số', async () => {
    renderPanel(approval({
      proposal_id: 'run-11:proposal', action: 'sheets_set_note', recipient_ref: 'tool:sheets_set_note',
      canonical_payload: { title: 'Ghi chú', summary: 'Ghi chú ô', fields: { cell: 'A1', note: 'x' } },
      tool_effect: { tool_id: 'sheets_set_note', connector: 'mcp', connector_id: 'google-workspace',
        remote_tool: 'sheets_set_note', risk_tier: 'W',
        input_schema: { type: 'object' }, preview: { status: 'unavailable', code: 'folder_not_allowed' } },
    }));
    expect(await screen.findByTestId('tool-preview-unavailable')).toHaveTextContent('folder_not_allowed');
    expect(screen.getByRole('table', { name: 'Đối số sẽ gửi' })).toBeInTheDocument();
  });

  it('tool không có bản xem trước: câu thường, không có mã; id dài xuống dòng', async () => {
    renderPanel(approval({
      proposal_id: 'run-12:proposal', action: 'sheets_values_batch_update', recipient_ref: 'tool:sheets_values_batch_update',
      canonical_payload: { title: 'Ghi ô', summary: 'Ghi nhiều ô', fields: { range: 'A1:B2' } },
      tool_effect: { tool_id: 'google-workspace.sheets_values_batch_update', connector: 'mcp',
        connector_id: 'google-workspace', remote_tool: 'sheets_values_batch_update', risk_tier: 'W',
        input_schema: { type: 'object' }, preview: { status: 'unavailable', code: 'preview_not_supported' } },
    }));
    const line = await screen.findByTestId('tool-preview-unavailable');
    expect(line).toHaveTextContent('Tool này không có bản xem trước; hãy duyệt theo đối số bên dưới.');
    expect(line).not.toHaveTextContent('preview_not_supported');
    expect(screen.getByText('google-workspace.sheets_values_batch_update')).toHaveClass('break-all');
  });

  it('phiếu quá hạn không cho gửi quyết định', async () => {
    renderPanel(approval({ expires_at: new Date(Date.now() - 1000).toISOString() }));
    expect(await screen.findByText(/đã quá hạn/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Chọn quyết định|Duyệt và cho chạy/ })).not.toBeInTheDocument();
  });

  it('không chọn sẵn quyết định: nút gửi bị khóa tới khi chọn, chữ nút đọc đúng lựa chọn', async () => {
    renderPanel(approval({}));
    const submit = await screen.findByRole('button', { name: 'Chọn quyết định để gửi' });
    expect(submit).toBeDisabled();
    for (const value of ['approve', 'reject', 'revise']) {
      expect(screen.getByDisplayValue(value)).not.toBeChecked();
    }
    fireEvent.click(screen.getByDisplayValue('approve'));
    expect(screen.getByRole('button', { name: 'Duyệt và cho chạy' })).toBeEnabled();
  });

  it('bàn phím: focus vào dialog khi mở, Esc đóng, Tab không thoát khỏi dialog', async () => {
    const onClose = vi.fn();
    stubFetch((url) => url.endsWith('/api/v1/approvals/prop-1') ? jsonResponse(approval({})) : undefined);
    render(
      <WithDirectory>
        <button type="button">Phía sau</button>
        <ApprovalPanel proposalId="prop-1" devUser={MANAGER} onClose={onClose} />
      </WithDirectory>
    );
    const dialog = screen.getByRole('dialog', { name: 'Yêu cầu duyệt' });
    expect(dialog).toHaveFocus();
    await screen.findByRole('button', { name: 'Chọn quyết định để gửi' });

    const closeButtons = within(dialog).getAllByRole('button', { name: 'Đóng' });
    closeButtons[closeButtons.length - 1].focus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(dialog.contains(document.activeElement)).toBe(true);
    expect(screen.getByRole('button', { name: 'Phía sau' })).not.toHaveFocus();

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  // Spec 167 §5–§6 (AV-2, CV-10): sửa bản nháp và "Luôn cho phép" chỉ đi cùng Duyệt.
  it('sửa bản nháp và luôn cho phép: gửi trường đã đổi và câu quy tắc cùng quyết định Duyệt', async () => {
    const view = approval({
      editable_fields: [
        { path: 'title', value: 'Rà soát kho A', multiline: false, label: 'title' },
        { path: 'summary', value: 'Tồn kho lệch', multiline: true, label: 'summary' },
      ],
      rule_offer: { text: 'Cho phép Điều phối mẫu: giao việc rà soát mà không cần hỏi lại', agent_id: 'sample-orchestrator',
                    action: 'assign_task', connector_id: null },
      auto_review: { verdict: 'ask', reason: 'Quy tắc Hỏi trước: Hỏi tôi trước khi giao việc' },
    });
    const stub = renderPanel(view, (url) => url.includes('/decisions')
      ? jsonResponse({ decision_id: 'd1', proposal_id: view.proposal_id, proposal_revision: 1, choice: 'approve', processing_status: 'accepted' }, 202)
      : undefined);
    expect(await screen.findByRole('note')).toHaveTextContent('Cần bạn duyệt: Quy tắc Hỏi trước: Hỏi tôi trước khi giao việc');
    fireEvent.click(screen.getByRole('button', { name: 'Sửa bản nháp' }));
    const editor = screen.getByRole('region', { name: 'Sửa trước khi duyệt' });
    fireEvent.change(within(editor).getByLabelText('Tiêu đề'), { target: { value: 'Rà soát kho A (gấp)' } });
    expect(within(editor).getByRole('status')).toHaveTextContent('Bạn sẽ duyệt bản đã sửa.');
    // "Luôn cho phép" chỉ hiện khi chọn Duyệt.
    expect(screen.queryByLabelText('Luôn cho phép việc này')).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/Duyệt/, { selector: 'input[value="approve"]' }));
    fireEvent.click(screen.getByLabelText('Luôn cho phép việc này'));
    expect(screen.getByLabelText('Câu quy tắc')).toHaveValue(view.rule_offer!.text);
    fireEvent.change(screen.getByLabelText('Câu quy tắc'), { target: { value: 'Cho phép giao việc rà soát kho' } });
    fireEvent.click(screen.getByRole('button', { name: 'Duyệt và cho chạy' }));
    expect(await screen.findByText(/Đã ghi nhận quyết định/)).toBeInTheDocument();
    const [call] = stub.callsTo('/decisions');
    expect(call.body).toEqual({ proposal_revision: 1, expected_version: 1, choice: 'approve', comment: null,
      edits: { title: 'Rà soát kho A (gấp)' }, always_allow: { text: 'Cho phép giao việc rà soát kho' } });
  });

  it('không gửi bản sửa khi chọn quyết định khác Duyệt; lý do không có "Luôn cho phép"', async () => {
    const view = approval({
      editable_fields: [{ path: 'title', value: 'Rà soát kho A', multiline: false, label: 'title' }],
      rule_offer: null, rule_offer_blocked: 'connector_floor',
    });
    const stub = renderPanel(view, (url) => url.includes('/decisions')
      ? jsonResponse({ decision_id: 'd1', proposal_id: view.proposal_id, proposal_revision: 1, choice: 'reject', processing_status: 'accepted' }, 202)
      : undefined);
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa bản nháp' }));
    fireEvent.change(screen.getByLabelText('Tiêu đề'), { target: { value: 'Khác' } });
    fireEvent.click(screen.getByLabelText(/Duyệt/, { selector: 'input[value="approve"]' }));
    expect(screen.getByTestId('always-allow-unavailable')).toHaveTextContent(
      'Không có "Luôn cho phép" cho việc này: đăng bài, chi tiền hoặc nhắn khách hàng luôn cần người duyệt.');
    fireEvent.click(screen.getByLabelText(/Từ chối/));
    fireEvent.click(screen.getByRole('button', { name: 'Từ chối' }));
    expect(await screen.findByText(/Đã ghi nhận quyết định/)).toBeInTheDocument();
    expect(stub.callsTo('/decisions')[0].body).toEqual({ proposal_revision: 1, expected_version: 1, choice: 'reject', comment: null });
  });

  it('phiếu đã duyệt bản sửa: hiện từng trường trước → sau, không còn nút sửa', async () => {
    renderPanel(approval({
      status: 'approved', editable_fields: [],
      edited: { fields: [{ path: 'title', before: 'Rà soát kho A', after: 'Rà soát kho A (gấp)' }], digest: 'd2' },
    }));
    const summary = await screen.findByRole('region', { name: 'Đã duyệt bản đã sửa' });
    expect(summary).toHaveTextContent('Tiêu đề');
    expect(summary).toHaveTextContent('Trước: Rà soát kho A');
    expect(summary).toHaveTextContent('Sau: Rà soát kho A (gấp)');
    expect(screen.queryByRole('button', { name: 'Sửa bản nháp' })).not.toBeInTheDocument();
  });
});
