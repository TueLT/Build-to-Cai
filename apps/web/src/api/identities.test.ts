import { readFileSync } from 'node:fs';
import { basename, dirname, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { DEV_PERSONAS, NEW_ORG_PEOPLE, ONBOARDING_PEOPLE, PRODUCT_PEOPLE, SAMPLE_PEOPLE, TEST_PERSONAS_ENABLED, initialsOf, isKnownPersona, shortOrgLabel } from './identities';
import { TEST_PEOPLE } from './testPersonas';

/** Đọc people file local bằng regex (không thêm parser YAML): mỗi người là một khối `- principal_id:`. */
function peopleFromYaml(relativePath: string): { id: string; name: string; org: string; roles: string }[] {
  // Vitest chạy trong apps/web (npm test của workspace); repo root là hai cấp trên.
  const cwd = process.cwd();
  const root = basename(cwd) === 'web' && basename(dirname(cwd)) === 'apps' ? resolve(cwd, '../..') : cwd;
  const text = readFileSync(resolve(root, relativePath), 'utf-8');
  const people = text.split(/\n(?=people:|supervisors:)/).find((part) => part.startsWith('people:')) ?? '';
  return people.split(/\n\s*- principal_id:/).slice(1).map((block) => ({
    id: block.split('\n')[0].trim(),
    name: /display_name:\s*(.+)/.exec(block)?.[1].trim() ?? '',
    org: /org_id:\s*(.+)/.exec(block)?.[1].trim() ?? '',
    roles: /role_ids:\s*(.+)/.exec(block)?.[1].trim() ?? '',
  }));
}

const PRODUCT_FILE = 'configs/environments/local/people-green-sm.yaml';
const NEW_ORG_FILE = 'configs/environments/local/people-new-org.yaml';
const FIXTURE_FILE = 'backend/tests/fixtures/people/people.yaml';
const pick = (people: readonly { id: string; name: string; org: string }[]) => people.map(({ id, name, org }) => ({ id, name, org }));

describe('api/identities', () => {
  it('danh sách sản phẩm khớp đúng people-green-sm.yaml, chỉ có org-green-sm', () => {
    const fromFile = peopleFromYaml(PRODUCT_FILE);
    expect(fromFile.length).toBeGreaterThan(0);
    expect(pick(PRODUCT_PEOPLE)).toEqual(pick(fromFile));
    expect(new Set(PRODUCT_PEOPLE.map((person) => person.org))).toEqual(new Set(['org-green-sm']));
    // Spec 087 §11 (19/10/2026): ở org gốc chỉ admin giữ role; người làm việc giữ role GSM trong space.
    expect(fromFile.filter((person) => person.roles !== '[]').map((person) => [person.id, person.roles])).toEqual([
      ['user-fleet-admin', '[org-admin]']]);
  });

  it('admin của org trống khớp people-new-org.yaml (Spec 089): chỉ org-new, giữ org-admin', () => {
    const fromFile = peopleFromYaml(NEW_ORG_FILE);
    expect(pick(NEW_ORG_PEOPLE)).toEqual(pick(fromFile));
    expect(fromFile.map((person) => [person.org, person.roles])).toEqual([['org-new', '[org-admin]']]);
    expect(isKnownPersona('user-new-admin')).toBe(true);
  });

  it('người của Template fixture test khớp people file fixture, có tài khoản không role', () => {
    const fromFile = peopleFromYaml(FIXTURE_FILE);
    expect(pick(TEST_PEOPLE)).toEqual(pick(fromFile));
    const noRole = fromFile.filter((person) => person.roles === '[]').map((person) => person.id);
    expect(noRole).toEqual(['user-sample-no-role', 'user-b-no-role']);
    expect(TEST_PEOPLE.some((person) => person.org === 'org-green-sm')).toBe(false);
  });

  it('chỉ Vitest/E2E mới thêm người fixture vào danh sách đăng nhập', () => {
    // Vitest chạy MODE=test; build sản phẩm (không VITE_CAI_TEST_PERSONAS) chỉ có PRODUCT_PEOPLE.
    expect(TEST_PERSONAS_ENABLED).toBe(true);
    expect(pick(SAMPLE_PEOPLE)).toEqual(pick([...PRODUCT_PEOPLE, ...ONBOARDING_PEOPLE, ...NEW_ORG_PEOPLE, ...TEST_PEOPLE]));
    for (const id of ['user-sample-no-role', 'user-b-no-role', 'user-fleet-manager']) expect(isKnownPersona(id)).toBe(true);
  });

  it('người chờ onboard có ở màn đăng nhập nhưng chưa có trong people file (admin thêm qua trợ lý quản trị)', () => {
    const fromFile = new Set(peopleFromYaml(PRODUCT_FILE).map((person) => person.id));
    expect(ONBOARDING_PEOPLE.length).toBeGreaterThan(0);
    for (const person of ONBOARDING_PEOPLE) {
      expect(fromFile.has(person.id)).toBe(false);
      expect(person.org).toBe('org-green-sm');
      expect(isKnownPersona(person.id)).toBe(true);
    }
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

  it('nhãn ngắn của org/Template cho chip màn đăng nhập', () => {
    expect(shortOrgLabel('Green SM Fleet Intelligence')).toBe('GSM');
    expect(shortOrgLabel('Tổ chức mới')).toBe('Tổ chức mới');
    expect(shortOrgLabel('VinUni CS101')).toBe('VinUni CS101');
  });
});
