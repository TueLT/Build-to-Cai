/**
 * Danh tính tạm cho môi trường local/test/demo.
 *
 * Người thật đăng nhập bằng Google (Spec 057, cookie phiên). Người mẫu dưới đây vẫn dùng để kiểm thử: backend nhận
 * diện bằng header `X-Dev-User` (chỉ khi
 * CAI_DEV_IDENTITY=1 và CAI_ENV là local/test/demo). Danh sách của sản phẩm **chép tay** từ people file local
 * `configs/environments/local/people-green-sm.yaml` (người tổng hợp của Template `green_sm_fleet`) và
 * `configs/environments/local/people-new-org.yaml` (admin của org trống `org-new` tạo từ Template khởi đầu, Spec 089). Người của các Template fixture test (`_sample*`) ở `testPersonas.ts`, chỉ thêm vào khi chạy Vitest
 * (`MODE=test`) hoặc E2E (`VITE_CAI_TEST_PERSONAS=1`, playwright.config.ts) — không hiện ở màn đăng nhập sản phẩm.
 *
 * Màn đăng nhập lấy người mẫu từ DB qua `GET /auth/dev-personas` (người của mỗi org gốc, kèm tên Template và role) rồi
 * `registerPersonas`, nên người mới thêm vào Template (vd giảng viên, sinh viên) hiện ngay mà không sửa web. Danh sách chép
 * tay ở đây là **dự phòng** khi backend chưa có route đó, và là danh sách của Vitest/E2E. `identities.test.ts` đối chiếu
 * các danh sách với các people file nên lệch là test fail. Tên hiển thị trong workspace lấy từ `GET /members` sau khi đăng
 * nhập; đây **không** phải danh sách người dùng thật.
 */

import type { Persona, PersonaId } from '../types/cai-workspace';
import { TEST_PEOPLE, type DemoPerson } from './testPersonas';

/** Người mẫu của sản phẩm: Template `green_sm_fleet` (mock data). */
export const PRODUCT_PEOPLE: readonly DemoPerson[] = [
  { id: 'user-fleet-director', name: 'Tổng giám đốc vận hành', org: 'org-green-sm' },
  { id: 'user-fleet-manager', name: 'Quản lý phụ trách đội xe', org: 'org-green-sm' },
  { id: 'user-fleet-workshop', name: 'Trưởng xưởng kỹ thuật', org: 'org-green-sm' },
  { id: 'user-fleet-admin', name: 'Quản trị org Green SM', org: 'org-green-sm' },
];

/**
 * Người chờ onboard (kịch bản demo "onboard team qua Admin assistant"): **không** có trong people file, nên seed không
 * tạo sẵn. Admin dán yêu cầu onboard cho trợ lý quản trị, duyệt thẻ diff `template_update` thì người này mới thành
 * principal có role; trước đó đăng nhập được nhưng không có quyền gì.
 */
export const ONBOARDING_PEOPLE: readonly DemoPerson[] = [
  { id: 'user-fleet-reporter', name: 'Chuyên viên báo cáo vận hành', org: 'org-green-sm' },
];

/**
 * Admin của org trống `org-new` (Spec 089): `npm run dev:all` tạo org này từ Template khởi đầu `templates/starter`, chỉ có
 * admin và trợ lý quản trị; admin dựng Template từ đầu bằng trò chuyện với trợ lý hoặc tự sửa ở tab Template.
 */
export const NEW_ORG_PEOPLE: readonly DemoPerson[] = [
  { id: 'user-new-admin', name: 'Quản trị tổ chức mới', org: 'org-new' },
];

/** Vitest (`MODE=test`) và E2E (`VITE_CAI_TEST_PERSONAS=1`) thêm người của Template fixture test. */
export const TEST_PERSONAS_ENABLED = import.meta.env.MODE === 'test' || import.meta.env.VITE_CAI_TEST_PERSONAS === '1';

export const SAMPLE_PEOPLE: readonly DemoPerson[] = TEST_PERSONAS_ENABLED
  ? [...PRODUCT_PEOPLE, ...ONBOARDING_PEOPLE, ...NEW_ORG_PEOPLE, ...TEST_PEOPLE]
  : [...PRODUCT_PEOPLE, ...ONBOARDING_PEOPLE, ...NEW_ORG_PEOPLE];

/** Principal hệ thống trong people file (không phải người): ẩn ở màn đăng nhập và nhóm "Người" của danh bạ. */
const SYSTEM_PRINCIPALS = new Set(SAMPLE_PEOPLE.filter((person) => person.system).map((person) => person.id));
export const isSystemPrincipal = (id: string): boolean => SYSTEM_PRINCIPALS.has(id);

/** Hai chữ cái đầu của tên (bỏ phần ghi chú trong ngoặc) để làm avatar. */
export function initialsOf(name: string): string {
  const words = name.replace(/\(.*?\)/g, '').trim().split(/\s+/).filter(Boolean);
  const letters = words.length >= 2 ? words[0][0] + words[words.length - 1][0] : (words[0] ?? '?').slice(0, 2);
  return letters.toUpperCase();
}

export const DEV_PERSONAS: Record<PersonaId, Persona> = Object.fromEntries(
  SAMPLE_PEOPLE.map((person): [PersonaId, Persona] => [person.id, {
    id: person.id,
    name: person.name,
    full: person.name,
    initials: initialsOf(person.name),
    role: person.id,
    org: person.org,
  }])
);

/**
 * Thêm người mẫu lấy từ DB (`GET /auth/dev-personas`) vào `DEV_PERSONAS`, để đăng nhập, khôi phục phiên và workspace nhận
 * ra họ như người chép tay. Người đã có giữ nguyên org; tên hiển thị lấy theo DB.
 */
export function registerPersonas(people: readonly DemoPerson[]): void {
  for (const person of people) {
    DEV_PERSONAS[person.id] = {
      id: person.id,
      name: person.name,
      full: person.name,
      initials: initialsOf(person.name),
      role: person.id,
      org: DEV_PERSONAS[person.id]?.org ?? person.org,
    };
  }
}

/**
 * Nhãn ngắn của org/Template cho chip ở màn đăng nhập: tên ngắn (≤ 12 ký tự) giữ nguyên; tên dài lấy chữ đầu của hai từ
 * đầu, từ viết hoa toàn bộ giữ nguyên ("Green SM Fleet Intelligence" → "GSM").
 */
export function shortOrgLabel(name: string): string {
  const clean = name.trim();
  if (clean.length <= 12) return clean;
  const words = clean.split(/\s+/).slice(0, 2);
  return words.map((word) => (word.length > 1 && word === word.toUpperCase() ? word : word[0].toUpperCase())).join('');
}

export function isKnownPersona(value: unknown): value is PersonaId {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(DEV_PERSONAS, value);
}

/**
 * Người đang dùng khi đăng nhập bằng Google (Spec 057): dựng từ `GET /auth/me` (tên hiển thị của danh bạ), không từ
 * danh sách người mẫu — người thật không có trong `SAMPLE_PEOPLE`.
 */
export function sessionPersona(me: { principal_id: string; display_name: string; org_id: string }): Persona {
  const name = me.display_name || me.principal_id;
  return { id: me.principal_id, name, full: name, initials: initialsOf(name), role: me.principal_id, org: me.org_id };
}
