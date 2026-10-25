import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '../../../test/apiStub';
import { LibraryCatalogDetail, LibraryTemplateDetail } from './LibraryDetail';
import { LibraryView } from './LibraryView';

/**
 * Thư viện Template (Spec 162 §4): thẻ danh mục + Template org, tìm và lọc theo loại, trang chi tiết, thêm vào tổ chức
 * (xem trước rồi thêm, danh mục đổi giữa chừng thì xem trước lại), hành động của Template org.
 */

const ADMIN = 'user-admin';
const COUNTS = { agents: 1, skills: 1, routines: 0, apps: 0 };
const STARTER = {
  entry_id: 'starter', template_id: 'starter', category: 'general', publisher: 'cAI', signup: true, sample: false,
  title: { vi: 'Khởi đầu với trợ lý quản trị', en: 'Start with an admin assistant' },
  summary: { vi: 'Một trợ lý giúp dựng đội agent.', en: 'One assistant.' }, counts: COUNTS, in_org: null,
};
const CONTENT = {
  ...STARTER, entry_id: 'content_team', template_id: 'content_team', category: 'marketing', signup: false,
  title: { vi: 'Đội nội dung', en: 'Content team' }, summary: { vi: 'Viết bài và lịch đăng.', en: 'Posts.' },
};
const FLEET = {
  ...STARTER, entry_id: 'green_sm_fleet', template_id: 'green_sm_fleet', category: 'operations', signup: false, sample: true,
  title: { vi: 'Quản lý đội xe', en: 'Fleet management' }, summary: { vi: 'Báo cáo đội xe.', en: 'Fleet reports.' },
  counts: { agents: 6, skills: 24, routines: 3, apps: 2 }, in_org: { template_id: 'green_sm_fleet', version: 1, current: false },
};
const RUNNING = {
  template_id: 'school', name: 'Trường học', description: 'Template đang chạy', version: 4, in_use: true, spaces: 2,
  origin: 'org', counts: { agents: 3, skills: 5, routines: 1, apps: 1 },
};
const ADDED = { ...RUNNING, template_id: 'content_team', name: 'Content', version: 1, in_use: false, spaces: 0, origin: 'catalog:content_team' };
const VIEW = { catalog: [STARTER, CONTENT, FLEET], templates: [RUNNING, ADDED] };
const SECTIONS = {
  team: [{ agent_id: 'writer', name: 'Biên tập viên', position: 'Viết bài', responsibilities: 'Viết bài đăng', skills: ['getting-started'], reports_to: null, disabled: false }],
  knowledge: { conventions: '# Quy ước\n\n- Viết ngắn.', corpora: [] },
  skills: [{ skill_id: 'getting-started', name: 'Bắt đầu', description: 'Hướng dẫn bắt đầu', required_tools: [] }],
  routines: [],
  apps: [{ app_id: 'drive', name: 'Google Drive', kind: 'mcp', tools: ['search', 'create_file'], writes: 1, available: false }],
  roles: [{ role_id: 'org-admin', title: 'Quản trị', responsibilities: 'Quản trị tổ chức' }],
  slots: [{ name: 'drive_root', type: 'drive_folder', required: true, description: 'Thư mục gốc' }],
};
const PREVIEW = {
  bundle_digest: 'd1', kind: 'template', template_id: 'content_team', source_template_id: null, name: 'Content team',
  description: '', mode: 'new', current_version: null, next_version: 1, issues: [], files: [], needs_connector_manage: false,
  summary: null, space: null,
};

function Where() {
  const location = useLocation();
  return <p data-testid="where">{location.pathname}|{JSON.stringify(location.state ?? null)}</p>;
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/library" element={<LibraryView devUser={ADMIN} />} />
        <Route path="/library/catalog/:entryId" element={<CatalogRoute />} />
        <Route path="/library/templates/:templateId" element={<TemplateRoute />} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
}

function CatalogRoute() {
  const entryId = useLocation().pathname.split('/').pop() ?? '';
  return <LibraryCatalogDetail devUser={ADMIN} entryId={entryId} />;
}

function TemplateRoute() {
  const templateId = useLocation().pathname.split('/').pop() ?? '';
  return <><LibraryTemplateDetail devUser={ADMIN} templateId={templateId} /><Where /></>;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('LibraryView', () => {
  it('liệt kê danh mục và Template org; tìm không dấu và lọc theo loại', async () => {
    stubFetch((url) => (url.endsWith('/api/v1/admin/library') ? jsonResponse(VIEW) : undefined));
    renderAt('/library');
    expect(await screen.findByRole('heading', { name: 'Thư viện Template' })).toBeInTheDocument();
    const catalog = screen.getByRole('region', { name: 'Danh mục cAI' });
    expect(within(catalog).getAllByRole('listitem').map((item) => item.getAttribute('aria-label')))
      .toEqual(['Khởi đầu với trợ lý quản trị', 'Đội nội dung', 'Quản lý đội xe']);
    const fleet = screen.getByTestId('library-catalog-green_sm_fleet');
    expect(fleet).toHaveTextContent('Mẫu');
    expect(fleet).toHaveTextContent('Có bản mới');
    const org = screen.getByRole('region', { name: 'Template của tổ chức' });
    expect(within(org).getByTestId('library-template-school')).toHaveTextContent('Tổ chức đang chạy');
    expect(within(org).getByTestId('library-template-school')).toHaveTextContent('2 space đang dùng');
    expect(within(org).getByTestId('library-template-content_team')).toHaveTextContent('Thêm từ danh mục');

    fireEvent.change(screen.getByPlaceholderText('Tìm theo tên hoặc mô tả'), { target: { value: 'noi dung' } });
    expect(within(catalog).getAllByRole('listitem')).toHaveLength(1);
    expect(within(catalog).getByText('Đội nội dung')).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText('Tìm theo tên hoặc mô tả'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('radio', { name: /Vận hành/ }));
    expect(within(catalog).getAllByRole('listitem').map((item) => item.getAttribute('aria-label'))).toEqual(['Quản lý đội xe']);
    fireEvent.change(screen.getByPlaceholderText('Tìm theo tên hoặc mô tả'), { target: { value: 'không có gì' } });
    expect(within(catalog).getByText('Không có Template nào khớp "không có gì".')).toBeInTheDocument();
    fireEvent.click(within(catalog).getByRole('button', { name: 'Bỏ lọc' }));
    expect(within(catalog).getAllByRole('listitem')).toHaveLength(3);

    fireEvent.click(screen.getByTestId('library-catalog-content_team'));
    expect(await screen.findByRole('link', { name: 'Thư viện' })).toBeInTheDocument();
  });

  it('ở space: báo thư viện chỉ có ở tổ chức gốc', async () => {
    stubFetch((url) => (url.endsWith('/admin/library') ? errorResponse(403, 'library_root_only', 'Chỉ org gốc') : undefined));
    renderAt('/library');
    expect(await screen.findByText(/chỉ có ở tổ chức gốc/)).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Danh mục cAI' })).not.toBeInTheDocument();
  });
});

describe('LibraryCatalogDetail', () => {
  it('trang chi tiết liệt kê điều Template mang theo; thêm = xem trước rồi thêm, rồi mở bản đã thêm', async () => {
    let previews = 0;
    const stub = stubFetch((url, init) => {
      if (url.endsWith('/admin/library/catalog/content_team')) return jsonResponse({ ...CONTENT, ...SECTIONS, name: 'Content team', description: '' });
      if (url.endsWith('/catalog/content_team/preview')) {
        previews += 1;
        return jsonResponse({ ...PREVIEW, bundle_digest: `d${previews}` });
      }
      if (url.endsWith('/catalog/content_team/add') && init?.method === 'POST') {
        return stub.callsTo('/add').length === 1
          ? errorResponse(409, 'catalog_changed', 'Đổi')
          : jsonResponse({ template_id: 'content_team', name: 'Content team', version: 1, created: true, digest: 'd2' });
      }
      if (url.endsWith('/admin/library/templates/content_team')) return jsonResponse({ ...ADDED, ...SECTIONS });
      return undefined;
    });
    renderAt('/library/catalog/content_team');
    expect(await screen.findByRole('heading', { level: 1, name: 'Đội nội dung' })).toBeInTheDocument();
    expect(screen.getByText('1 agent · 1 kỹ năng · 0 việc tự chạy · 0 ứng dụng')).toBeInTheDocument();
    const team = screen.getByRole('region', { name: 'Đội agent' });
    expect(team).toHaveTextContent('Biên tập viên');
    const apps = screen.getByRole('region', { name: 'Ứng dụng' });
    expect(apps).toHaveTextContent('2 tool · 1 thao tác ghi, luôn hỏi duyệt');
    expect(apps).toHaveTextContent('Chưa có trên hệ thống này');
    expect(screen.getByRole('region', { name: 'Cần điền khi mở space' })).toHaveTextContent('drive_root');
    expect(screen.getByRole('region', { name: 'Việc tự chạy' })).toHaveTextContent('Không có.');

    fireEvent.click(screen.getByRole('button', { name: 'Thêm vào tổ chức' }));
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText('Content team')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm thành v1' }));
    expect(await within(dialog).findByText(/Danh mục vừa có bản mới/)).toBeInTheDocument();
    expect(stub.callsTo('/add')[0].body).toMatchObject({ expected_digest: 'd1', expected_version: null, as_template_id: null });
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Thêm thành v1' })).toBeEnabled());
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm thành v1' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Content' })).toBeInTheDocument();
    expect(stub.callsTo('/add')[1].body).toMatchObject({ expected_digest: 'd2' });
    expect(screen.getByTestId('where')).toHaveTextContent('/library/templates/content_team');
  });

  it('đã thêm nhưng danh mục có bản mới: nút Cập nhật xem trước trên đúng bản sao đã thêm', async () => {
    const stub = stubFetch((url) => {
      if (url.endsWith('/admin/library/catalog/green_sm_fleet')) {
        return jsonResponse({ ...FLEET, ...SECTIONS, in_org: { template_id: 'fleet-copy', version: 2, current: false }, name: 'Fleet', description: '' });
      }
      if (url.endsWith('/catalog/green_sm_fleet/preview')) {
        return jsonResponse({ ...PREVIEW, template_id: 'fleet-copy', source_template_id: 'green_sm_fleet', mode: 'new_version', current_version: 2, next_version: 3 });
      }
      return undefined;
    });
    renderAt('/library/catalog/green_sm_fleet');
    expect(await screen.findByText(/Mẫu minh họa/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cập nhật lên bản mới' }));
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByRole('button', { name: 'Thêm thành v3' })).toBeEnabled();
    expect(stub.callsTo('/preview')[0].body).toEqual({ as_template_id: 'fleet-copy' });
  });

  it('mục chưa thêm được (connector thiếu): lỗi trùng gộp một dòng kèm vị trí, nút thêm khóa', async () => {
    const missing = 'connector fleet-db không có trong danh mục';
    stubFetch((url) => {
      if (url.endsWith('/admin/library/catalog/green_sm_fleet')) return jsonResponse({ ...FLEET, ...SECTIONS, in_org: null, name: 'Fleet', description: '' });
      if (url.endsWith('/catalog/green_sm_fleet/preview')) {
        return jsonResponse({ ...PREVIEW, template_id: 'green_sm_fleet', mode: 'invalid', next_version: 1, issues: [0, 1, 2, 3, 4]
          .map((index) => ({ file: 'tools.yaml', path: `tools[${index}].params.server_ref`, message: missing })) });
      }
      return undefined;
    });
    renderAt('/library/catalog/green_sm_fleet');
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm vào tổ chức' }));
    const dialog = await screen.findByRole('dialog');
    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent('Chưa thêm được Template này (5 lỗi)');
    expect(within(alert).getAllByRole('listitem')).toHaveLength(1);
    expect(alert).toHaveTextContent('tools[0].params.server_ref, tools[1].params.server_ref, tools[2].params.server_ref và 2 chỗ khác');
    expect(within(dialog).getByRole('button', { name: 'Thêm thành v1' })).toBeDisabled();
  });

  it('quy ước TP-4: việc đầu tiên nên thử của agent; việc tự chạy ghi rõ bắt đầu tắt', async () => {
    const team = [{ ...SECTIONS.team[0], starters: ['Viết nháp bài đăng giới thiệu sản phẩm mới'] }];
    const routines = [{ routine_id: 'dau-ca', schedule: '06:05', timezone: 'Asia/Ho_Chi_Minh', target: 'writer',
      target_name: 'Biên tập viên', task: 'Tổng hợp việc đầu ca.' }];
    stubFetch((url) => url.endsWith('/admin/library/catalog/content_team')
      ? jsonResponse({ ...CONTENT, ...SECTIONS, team, routines, counts: { ...COUNTS, routines: 1 } }) : undefined);
    renderAt('/library/catalog/content_team');
    const agents = await screen.findByRole('region', { name: 'Đội agent' });
    expect(within(agents).getByRole('heading', { name: 'Việc đầu tiên nên thử' })).toBeInTheDocument();
    expect(agents).toHaveTextContent('Viết nháp bài đăng giới thiệu sản phẩm mới');
    const section = screen.getByRole('region', { name: 'Việc tự chạy' });
    expect(section).toHaveTextContent('bắt đầu tắt khi thêm vào tổ chức; chỉ chạy khi bạn bật');
    expect(section).toHaveTextContent('Hằng ngày 06:05 (Asia/Ho_Chi_Minh)Bắt đầu tắt');
  });

  it('mục không có trong danh mục: báo không tìm thấy', async () => {
    stubFetch((url) => (url.includes('/admin/library/catalog/') ? errorResponse(404, 'not_found', 'Không có') : undefined));
    renderAt('/library/catalog/nope');
    expect(await screen.findByText('Không tìm thấy Template này trong thư viện.')).toBeInTheDocument();
  });
});

describe('LibraryTemplateDetail', () => {
  it('Template org giữ: Sửa trong Template, Mở space (tab Spaces mở sẵn form), Xuất gói', async () => {
    stubFetch((url) => (url.endsWith('/admin/library/templates/content_team') ? jsonResponse({ ...ADDED, ...SECTIONS }) : undefined));
    const { unmount } = renderAt('/library/templates/content_team');
    expect(await screen.findByRole('heading', { level: 1, name: 'Content' })).toBeInTheDocument();
    expect(screen.getByText('Thêm từ danh mục')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Sửa trong Template' }));
    expect(screen.getByTestId('where')).toHaveTextContent('/template|');
    expect(screen.getByTestId('where')).toHaveTextContent('"templateId":"content_team"');
    unmount();

    stubFetch((url) => (url.endsWith('/admin/library/templates/school') ? jsonResponse({ ...RUNNING, ...SECTIONS }) : undefined));
    renderAt('/library/templates/school');
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa trong Template' }));
    expect(screen.getByTestId('where')).toHaveTextContent('"templateId":null');
  });

  it('Mở space chuyển sang tab Spaces với Template + version', async () => {
    stubFetch((url) => (url.endsWith('/admin/library/templates/content_team') ? jsonResponse({ ...ADDED, ...SECTIONS }) : undefined));
    renderAt('/library/templates/content_team');
    fireEvent.click(await screen.findByRole('button', { name: 'Mở space' }));
    const where = screen.getByTestId('where');
    expect(where).toHaveTextContent('/admin|');
    expect(where).toHaveTextContent('"adminTab":"spaces"');
    expect(where).toHaveTextContent('"openSpace":{"template_id":"content_team","version":1}');
  });
});
