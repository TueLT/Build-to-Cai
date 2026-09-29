import { readFileSync } from 'node:fs';
import { basename, dirname, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { DEV_PERSONAS, SAMPLE_PEOPLE, initialsOf, isKnownPersona } from './identities';

/** Đọc people file local bằng regex (không thêm parser YAML): mỗi người là một khối `- principal_id:`. */
function peopleFromYaml(): { id: string; name: string; org: string; roles: string }[] {
  // Vitest chạy trong apps/web (npm test của workspace); repo root là hai cấp trên.
  const cwd = process.cwd();
  const root = basename(cwd) === 'web' && basename(dirname(cwd)) === 'apps' ? resolve(cwd, '../..') : cwd;
  const path = resolve(root, 'configs/environments/local/people.yaml');
  const text = readFileSync(path, 'utf-8');
  const people = text.split(/\n(?=people:|supervisors:)/).find((part) => part.startsWith('people:')) ?? '';
  return people.split(/\n\s*- principal_id:/).slice(1).map((block) => ({
    id: block.split('\n')[0].trim(),
    name: /display_name:\s*(.+)/.exec(block)?.[1].trim() ?? '',
    org: /org_id:\s*(.+)/.exec(block)?.[1].trim() ?? '',
    roles: /role_ids:\s*(.+)/.exec(block)?.[1].trim() ?? '',
  }));
}

describe('api/identities', () => {
  it('khớp người mẫu trong configs/environments/local/people.yaml', () => {
    const fromFile = peopleFromYaml();
    expect(fromFile.length).toBeGreaterThan(0);
    expect(SAMPLE_PEOPLE.map(({ id, name, org }) => ({ id, name, org })))
      .toEqual(fromFile.map(({ id, name, org }) => ({ id, name, org })));
  });

  it('có tài khoản không role của mỗi Template mẫu', () => {
    const noRole = peopleFromYaml().filter((person) => person.roles === '[]').map((person) => person.id);
    expect(noRole).toEqual(['user-sample-no-role', 'user-b-no-role', 'user-fleet-no-role']);
    for (const id of noRole) expect(isKnownPersona(id)).toBe(true);
  });

  it('không nhận danh tính ngoài danh sách', () => {
    expect(isKnownPersona('khong-ton-tai')).toBe(false);
    expect(isKnownPersona(42)).toBe(false);
    expect(DEV_PERSONAS['user-b-tech-1'].org).toBe('org-sample-b');
  });

  it('lấy initials bỏ phần ngoặc', () => {
    expect(initialsOf('Kỹ thuật viên 1 (mẫu B)')).toBe('K1');
    expect(initialsOf('Agent')).toBe('AG');
  });
});
