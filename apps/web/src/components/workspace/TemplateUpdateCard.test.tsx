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

  it('đề xuất dạng cũ (theo mục) hiện cảnh báo không áp được', () => {
    render(<TemplateUpdateCard update={{
      status: 'ok', base_version: 3, items: [{ section: 'roles', id: 'kho', change: 'add', diff: '+role_id: kho' }],
    }} />);
    expect(screen.getByTestId('template-update-outdated')).toBeTruthy();
    expect(screen.getAllByTestId('template-update-file')).toHaveLength(1);
  });
});
