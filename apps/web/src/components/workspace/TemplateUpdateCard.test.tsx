import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TemplateUpdateCard } from './TemplateUpdateCard';

describe('thẻ duyệt template_update (Spec 090 §6)', () => {
  it('một khối diff mỗi file, nhãn theo loại thay đổi', () => {
    render(<TemplateUpdateCard update={{
      status: 'ok', base_version: 7, note: 'Onboard team kho', ticket_refs: ['T-3'],
      files: [
        { path: 'roles.yaml', change: 'update', diff: '--- roles.yaml (trước)\n+++ roles.yaml (sau)\n@@ -1 +1,2 @@\n roles:\n+- role_id: kho' },
        { path: 'agents/kho-bot.yaml', change: 'create', diff: '+member_id: kho-bot' },
        { path: 'people.yaml', change: 'update', diff: '+- member_id: user-kho' },
      ],
    }} />);
    const card = screen.getByTestId('template-update');
    const files = within(card).getAllByTestId('template-update-file');
    expect(files).toHaveLength(3);
    expect(within(files[0]).getByText('roles.yaml')).toBeTruthy();
    expect(within(files[1]).getByText('agents/kho-bot.yaml')).toBeTruthy();
    // Tiêu đề `---`/`+++` của unified diff không lặp lại trong khối.
    expect(within(files[0]).queryByText(/roles\.yaml \(trước\)/)).toBeNull();
    expect(within(card).getByTestId('template-update-tickets').textContent).toContain('T-3');
    expect(within(card).queryByTestId('template-update-outdated')).toBeNull();
  });

  it('Template của space (org không dùng) ghi tên Template và việc nâng version ở tab Spaces', () => {
    render(<TemplateUpdateCard update={{
      status: 'ok', base_version: 4, template_id: 'green_sm_fleet', template_name: 'GSM Fleet Intelligence',
      files: [{ path: 'agents/a01.yaml', change: 'update', diff: '+instructions: ngắn hơn' }],
    }} />);
    const intro = screen.getByTestId('template-update').querySelector('p')?.textContent ?? '';
    expect(intro).toContain('GSM Fleet Intelligence');
    expect(intro).toContain('v4');
    expect(intro).toContain('Spaces');
  });

  it('cảnh báo quyền chưa đủ (Spec 095): một dòng mỗi (role, agent), nằm trên diff', () => {
    const warning = { role_id: 'truong-xuong', role_title: 'Trưởng xưởng', agent_id: 'a03', agent_name: 'A03 Trạm sạc' };
    render(<TemplateUpdateCard update={{
      status: 'ok', base_version: 5, files: [{ path: 'roles.yaml', change: 'update', diff: '+- action: agent.execute' }],
      access_warnings: [
        { ...warning, corpus_id: 'gsm-tram-sac', corpus_description: 'Trạm sạc' },
        { ...warning, corpus_id: 'gsm-dieu-phoi', corpus_description: 'Điều phối' },
      ],
    }} />);
    const block = screen.getByTestId('template-update-access-warnings');
    const lines = within(block).getAllByTestId('template-update-access-warning');
    expect(lines).toHaveLength(1);
    expect(lines[0].textContent).toContain('Trưởng xưởng');
    expect(lines[0].textContent).toContain('A03 Trạm sạc');
    expect(lines[0].textContent).toContain('gsm-tram-sac, gsm-dieu-phoi');
    expect(block.textContent).toContain('corpora.yaml');
    // Khối cảnh báo đứng trước diff.
    const file = screen.getByTestId('template-update-file');
    expect(block.compareDocumentPosition(file) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('không có khoảng hở thì không có khối cảnh báo', () => {
    render(<TemplateUpdateCard update={{
      status: 'ok', base_version: 5, files: [{ path: 'roles.yaml', change: 'update', diff: '+x' }],
    }} />);
    expect(screen.queryByTestId('template-update-access-warnings')).toBeNull();
  });

  it('đề xuất dạng cũ (theo mục) hiện cảnh báo không áp được', () => {
    render(<TemplateUpdateCard update={{
      status: 'ok', base_version: 3, items: [{ section: 'roles', id: 'kho', change: 'add', diff: '+role_id: kho' }],
    }} />);
    expect(screen.getByTestId('template-update-outdated')).toBeTruthy();
    expect(screen.getAllByTestId('template-update-file')).toHaveLength(1);
  });
});
