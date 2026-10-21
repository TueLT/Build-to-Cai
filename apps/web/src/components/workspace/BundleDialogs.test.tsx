import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithToaster } from '../../test/renderWithToaster';
import { errorResponse, jsonResponse, stubFetch } from '../../test/apiStub';
import { SkillImportDialog, SpaceExportDialog, TemplateImportDialog } from './BundleDialogs';

/** Dữ liệu tổng hợp theo contract xuất/nhập gói (Spec 160, 161); không phải dữ liệu thật. */
const ADMIN = 'user-sample-admin';
const CONFIG = '/api/v1/admin/template-config';

const SUMMARY = {
  agents: [{ agent_id: 'stock-analyst', name: 'Phân tích tồn kho', disabled: false }],
  skills: ['stock-review'], roles: ['org-admin'],
  slots: [{ name: 'kho', type: 'drive_folder', required: true, description: 'Thư mục kho' }],
  connectors: [{ server_ref: 'directory:google-workspace', available: false, tools: 2 }],
  corpora: 1, artifacts: 0, triggers: 1, has_scripts: false,
};

const PREVIEW = {
  bundle_digest: 'digest-1', kind: 'template', template_id: '_sample', source_template_id: '_sample', name: 'Mẫu tồn kho',
  description: 'Template mẫu', mode: 'new', current_version: null, next_version: 1, summary: SUMMARY, files: [], issues: [],
  needs_connector_manage: false, space: null,
};

function zip(name = 'sample.zip') {
  return new File([new Uint8Array([80, 75, 3, 4])], name, { type: 'application/zip' });
}

function form(init?: RequestInit): FormData {
  return init?.body as FormData;
}

afterEach(() => vi.unstubAllGlobals());

describe('TemplateImportDialog', () => {
  it('chọn file → xem trước (không ghi) → nhập gửi lại file với digest và Idempotency-Key', async () => {
    const onImported = vi.fn();
    const api = stubFetch((url) => {
      if (url.endsWith(`${CONFIG}/import/preview`)) return jsonResponse(PREVIEW);
      if (url.endsWith(`${CONFIG}/import`)) {
        return jsonResponse({ template_id: '_sample', name: 'Mẫu tồn kho', version: 1, created: true, digest: 'd', space: null });
      }
      return undefined;
    });
    renderWithToaster(<TemplateImportDialog devUser={ADMIN} onClose={vi.fn()} onImported={onImported} />);
    const dialog = await screen.findByRole('dialog');
    const submit = within(dialog).getByRole('button', { name: 'Nhập thành v1' });
    expect(submit).toBeDisabled();

    fireEvent.change(within(dialog).getByLabelText('Chọn file .zip hoặc kéo thả vào đây'), { target: { files: [zip()] } });
    expect(await within(dialog).findByText('Mẫu tồn kho')).toBeInTheDocument();
    expect(within(dialog).getByText('Template mới')).toBeInTheDocument();
    expect(within(dialog).getByText('Phân tích tồn kho')).toBeInTheDocument();
    expect(within(dialog).getByText(/chưa có trên hệ thống này/)).toBeInTheDocument();
    const [preview] = api.mock.mock.calls.filter(([url]) => String(url).endsWith('/import/preview'));
    expect(form(preview[1]).get('file')).toBeInstanceOf(File);
    expect((preview[1]?.headers as Record<string, string>)['Idempotency-Key']).toBeUndefined();

    fireEvent.change(within(dialog).getByLabelText('Ghi chú (tùy chọn)'), { target: { value: 'Từ chi nhánh' } });
    fireEvent.click(submit);
    await waitFor(() => expect(onImported).toHaveBeenCalledWith(expect.objectContaining({ template_id: '_sample', version: 1 })));
    const [apply] = api.mock.mock.calls.filter(([url]) => String(url).endsWith(`${CONFIG}/import`));
    expect((apply[1]?.headers as Record<string, string>)['Idempotency-Key']).toBeTruthy();
    expect(JSON.parse(String(form(apply[1]).get('options')))).toEqual({
      expected_bundle_digest: 'digest-1', expected_version: null, as_template_id: null, note: 'Từ chi nhánh',
    });
    expect(await screen.findByText('Đã nhập Template Mẫu tồn kho v1.')).toBeInTheDocument();
  });

  it('Template tổ chức đang chạy không nhập đè được; nhập thành bản sao với id hợp lệ', async () => {
    const api = stubFetch((url, init) => {
      if (!url.endsWith(`${CONFIG}/import/preview`)) return undefined;
      const copy = form(init).get('as_template_id');
      return jsonResponse(copy ? { ...PREVIEW, template_id: String(copy), mode: 'new' } : { ...PREVIEW, mode: 'in_use', current_version: 3, next_version: null });
    });
    renderWithToaster(<TemplateImportDialog devUser={ADMIN} onClose={vi.fn()} onImported={vi.fn()} />);
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Chọn file .zip hoặc kéo thả vào đây'), { target: { files: [zip()] } });
    expect(await within(dialog).findByText(/không nhập đè lên được/)).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: /Nhập thành v/ })).toBeDisabled();

    const id = within(dialog).getByLabelText('Id Template mới');
    const check = within(dialog).getByRole('button', { name: 'Kiểm tra lại' });
    fireEvent.change(id, { target: { value: 'Bad Id' } });
    expect(check).toBeDisabled();
    expect(id).toHaveAttribute('aria-invalid', 'true');
    fireEvent.change(id, { target: { value: 'sample-copy' } });
    fireEvent.click(check);
    expect(await within(dialog).findByText('Từ Template _sample')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Nhập thành v1' })).toBeEnabled();
    expect(api.callsTo('/import/preview')).toHaveLength(2);
  });

  it('lỗi đọc gói hiện rõ, không có nút nhập', async () => {
    stubFetch((url) => (url.endsWith('/import/preview')
      ? errorResponse(422, 'bundle_corrupt', 'File template/roles.yaml không khớp manifest (gói bị sửa hoặc hỏng).') : undefined));
    renderWithToaster(<TemplateImportDialog devUser={ADMIN} onClose={vi.fn()} onImported={vi.fn()} />);
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Chọn file .zip hoặc kéo thả vào đây'), { target: { files: [zip()] } });
    expect(await within(dialog).findByText(/không khớp manifest/)).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Nhập thành v1' })).toBeDisabled();
  });
});

const SKILLS = {
  bundle_digest: 'digest-s', template_id: '_sample', template_name: 'Mẫu tồn kho', template_version: 4,
  skills: [
    { source_id: 'report-writer', skill_id: 'report-writer', name: 'Report writer', description: 'Viết báo cáo tuần', status: 'new',
      required_tools: [], files: [{ path: 'scripts/build.py', size: 16 }], has_scripts: true,
      notes: ['allowed-tools (Bash) bị bỏ qua'], issues: [], diff: '', bound_agents: [] },
    { source_id: 'stock-review', skill_id: 'stock-review', name: 'Rà soát tồn kho', description: 'Rà soát kho', status: 'conflict',
      required_tools: ['metrics_query'], files: [], has_scripts: false, notes: [], issues: [], diff: '-a\n+b',
      bound_agents: ['stock-analyst'] },
    { source_id: 'broken', skill_id: 'broken', name: 'Broken', description: '', status: 'invalid', required_tools: [], files: [],
      has_scripts: false, notes: [], issues: [{ file: 'broken/SKILL.md', path: '', message: 'thiếu front matter YAML' }],
      diff: '', bound_agents: [] },
  ],
  ignored_files: [],
  agents: [{ agent_id: 'stock-analyst', name: 'Phân tích tồn kho', disabled: false, tools: ['metrics_query'] }],
};

describe('SkillImportDialog', () => {
  it('mặc định chỉ chọn skill mới; skill trùng id cần chọn ghi đè/đổi tên; skill lỗi không chọn được', async () => {
    const onImported = vi.fn();
    const api = stubFetch((url) => {
      if (url.endsWith('/skills/import/preview')) return jsonResponse(SKILLS);
      if (url.endsWith('/skills/import')) {
        return jsonResponse({ template_version: 5, digest: 'd', changed_sections: ['skills'], skills: ['report-writer', 'stock-review-2'] });
      }
      return undefined;
    });
    renderWithToaster(<SkillImportDialog devUser={ADMIN} templateId="_sample_b" onClose={vi.fn()} onImported={onImported} />);
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Chọn file .zip hoặc SKILL.md, hoặc kéo thả vào đây'),
      { target: { files: [zip('skills.zip')] } });
    expect(await within(dialog).findByText('Vào Template Mẫu tồn kho (đang ở v4). Lưu sẽ tạo v5.')).toBeInTheDocument();
    const [preview] = api.mock.mock.calls.filter(([url]) => String(url).endsWith('/skills/import/preview'));
    expect(form(preview[1]).get('template_id')).toBe('_sample_b');

    expect(within(dialog).getByRole('checkbox', { name: 'Nhập kỹ năng Report writer' })).toBeChecked();
    const conflict = within(dialog).getByRole('checkbox', { name: 'Nhập kỹ năng Rà soát tồn kho' });
    expect(conflict).not.toBeChecked();
    expect(within(dialog).getByRole('checkbox', { name: 'Nhập kỹ năng Broken' })).toBeDisabled();
    expect(within(dialog).getByText(/Ghi đè đổi hành vi của họ/)).toBeInTheDocument();
    expect(within(dialog).getByText(/thiếu front matter YAML/)).toBeInTheDocument();

    fireEvent.click(conflict);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đổi tên' }));
    const rename = within(dialog).getByLabelText('Id mới');
    const submit = within(dialog).getByRole('button', { name: 'Nhập 2 kỹ năng' });
    fireEvent.change(rename, { target: { value: 'stock-review' } });
    expect(submit).toBeDisabled();
    fireEvent.change(rename, { target: { value: 'stock-review-2' } });
    expect(submit).toBeEnabled();
    fireEvent.click(submit);

    await waitFor(() => expect(onImported).toHaveBeenCalled());
    const [apply] = api.mock.mock.calls.filter(([url]) => String(url).endsWith('/skills/import'));
    expect(JSON.parse(String(form(apply[1]).get('options')))).toEqual({
      expected_bundle_digest: 'digest-s', expected_template_version: 4, template_id: '_sample_b', note: null,
      skills: [
        { source_id: 'report-writer', action: 'add', skill_id: null, bind_agents: [] },
        { source_id: 'stock-review', action: 'rename', skill_id: 'stock-review-2', bind_agents: [] },
      ],
    });
  });
});

describe('SpaceExportDialog', () => {
  beforeEach(() => {
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:x'), revokeObjectURL: vi.fn() }));
  });

  it('chỉ kèm slot và người khi chọn; tải file theo tên server trả', async () => {
    const onClose = vi.fn();
    const api = stubFetch((url) => (url.includes('/admin/spaces/org-a-lop-a/export') ? new Response(new Uint8Array([80, 75]), {
      status: 200, headers: { 'content-type': 'application/zip', 'content-disposition': 'attachment; filename="org-a-lop-a.zip"' },
    }) : undefined));
    const space = { org_id: 'org-a-lop-a', name: 'Lớp A' } as never;
    renderWithToaster(<SpaceExportDialog devUser={ADMIN} space={space} onClose={onClose} />);
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Kèm người (id, tên, vai trò; không có email)' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tải gói' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    const [call] = api.callsTo('/export');
    expect(call.url).toContain('include_people=true');
    expect(call.url).not.toContain('include_slot_values');
    expect(await screen.findByText('Đã tải org-a-lop-a.zip.')).toBeInTheDocument();
  });
});
