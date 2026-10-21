import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { DirectoryContext } from '../../api/useDirectory';
import { DEV_PERSONAS } from '../../api/identities';
import { MANAGER, directoryValue } from '../../test/fixtures';
import { vi as viLocale } from '../../i18n/locales/vi';
import { en as enLocale } from '../../i18n/locales/en';
import { AccountContext, type Account } from './accountContext';
import { ProfileSettings } from './ProfileSettings';
import { SETTINGS_GROUPS, SETTINGS_SECTIONS } from './sections';

function account(overrides: Partial<Account> = {}): Account {
  return {
    devUser: MANAGER, persona: DEV_PERSONAS[MANAGER], authMethod: 'google', googleEmail: 'manager@example.test',
    orgs: [{ org_id: 'org-sample', name: 'Kho mẫu', current: true, parent_org_id: null } as Account['orgs'][number]],
    onLogout: vi.fn(), ...overrides,
  };
}

describe('Hồ sơ (Spec 140 §4)', () => {
  it('hiện tên, email, cách đăng nhập, tổ chức, vị trí, tuyến báo cáo và đăng xuất được', () => {
    const value = account();
    render(
      <DirectoryContext.Provider value={directoryValue()}>
        <AccountContext.Provider value={value}><ProfileSettings /></AccountContext.Provider>
      </DirectoryContext.Provider>);
    const details = screen.getByRole('region', { name: 'Hồ sơ' });
    expect(within(details).getAllByText('Trưởng vận hành kho').length).toBeGreaterThan(0);
    const rows = within(details).getAllByRole('definition').map((node) => node.textContent);
    expect(rows).toEqual(['manager@example.test', 'Tài khoản Google', 'Kho mẫu', 'Vị trí mẫu', 'user-sample-director']);
    fireEvent.click(screen.getByRole('button', { name: 'Đăng xuất' }));
    expect(value.onLogout).toHaveBeenCalledOnce();
  });

  it('người mẫu không có email: ghi rõ chưa có email và môi trường thử', () => {
    render(
      <DirectoryContext.Provider value={directoryValue()}>
        <AccountContext.Provider value={account({ authMethod: 'dev', googleEmail: null })}><ProfileSettings /></AccountContext.Provider>
      </DirectoryContext.Provider>);
    expect(screen.getByText('Chưa có email')).toBeInTheDocument();
    expect(screen.getByText('Người dùng mẫu (môi trường thử)')).toBeInTheDocument();
  });
});

describe('registry Cài đặt', () => {
  it('mỗi mục có nhãn vi và en, đường dẫn và id không trùng, nhóm hợp lệ', () => {
    const ids = SETTINGS_SECTIONS.map((section) => section.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(new Set(SETTINGS_SECTIONS.map((section) => section.path)).size).toBe(ids.length);
    for (const section of SETTINGS_SECTIONS) {
      expect(SETTINGS_GROUPS).toContain(section.group);
      expect((viLocale.settings.nav as Record<string, string>)[section.id], section.id).toBeTruthy();
      expect((enLocale.settings.nav as Record<string, string>)[section.id], section.id).toBeTruthy();
    }
  });
});
