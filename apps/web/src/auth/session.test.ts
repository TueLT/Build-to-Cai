import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SESSION_PERSONA_KEY, SESSION_STORAGE_KEY, clearSession, loadSession, saveSession } from './session';
import { DEV_PERSONAS, registerPersonas } from '../api/identities';

describe('auth/session', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it('trả null khi chưa có phiên', () => {
    expect(loadSession()).toBeNull();
  });

  it('đọc lại đúng giá trị vừa lưu', () => {
    saveSession('user-b-tech-1');
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBe('user-b-tech-1');
    expect(loadSession()).toBe('user-b-tech-1');
  });

  it('bỏ qua giá trị không thuộc danh sách danh tính demo', () => {
    window.sessionStorage.setItem(SESSION_STORAGE_KEY, 'khong-ton-tai');
    expect(loadSession()).toBeNull();
  });

  it('xóa phiên', () => {
    saveSession('user-sample-manager');
    clearSession();
    expect(loadSession()).toBeNull();
    expect(window.sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });

  it('không ném lỗi khi sessionStorage không truy cập được', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('storage bị chặn');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('storage bị chặn');
    });
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new Error('storage bị chặn');
    });

    expect(loadSession()).toBeNull();
    expect(() => saveSession('user-sample-manager')).not.toThrow();
    expect(() => clearSession()).not.toThrow();
  });

  it('F5 giữ phiên của người mẫu lấy từ DB (không có trong danh sách chép tay)', () => {
    registerPersonas([{ id: 'user-db-only', name: 'Người từ DB', org: 'org-db' }]);
    saveSession('user-db-only');
    delete DEV_PERSONAS['user-db-only'];
    expect(loadSession()).toBe('user-db-only');
    expect(DEV_PERSONAS['user-db-only']).toMatchObject({ name: 'Người từ DB', org: 'org-db' });
    clearSession();
    expect(window.sessionStorage.getItem(SESSION_PERSONA_KEY)).toBeNull();
  });
});
