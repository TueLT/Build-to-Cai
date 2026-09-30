/**
 * Danh tính tạm cho môi trường local/test/demo.
 *
 * SSO chưa có nên backend nhận diện người gọi bằng header `X-Dev-User` (chỉ khi
 * CAI_DEV_IDENTITY=1 và CAI_ENV là local/test/demo). Danh sách dưới đây **chép tay** từ people file
 * local `configs/environments/local/people.yaml` (người tổng hợp của Template mẫu `_sample`, `_sample_b`,
 * Template test `_sample_debate`, `_sample_sandbox`, `_sample_files` và Template `green_sm_fleet`), gồm cả tài khoản không có role để thử đường bị từ chối.
 *
 * Chọn chép tay thay vì sinh lúc build: màn đăng nhập phải có danh sách trước khi có danh tính để
 * gọi `GET /members`, và bundle FE không đọc file ngoài `apps/web`. `identities.test.ts` đối chiếu
 * danh sách này với people file nên lệch là test fail. Tên hiển thị trong workspace lấy từ
 * `GET /members` sau khi đăng nhập; đây **không** phải danh sách người dùng thật, xóa khi có SSO.
 */

import type { Persona, PersonaId } from '../types/cai-workspace';

interface SamplePerson {
  id: string;
  name: string;
  org: string;
}

export const SAMPLE_PEOPLE: readonly SamplePerson[] = [
  { id: 'user-sample-director', name: 'Giám đốc khu vực (mẫu)', org: 'org-sample' },
  { id: 'user-sample-manager', name: 'Trưởng vận hành kho (mẫu)', org: 'org-sample' },
  { id: 'user-sample-reviewer-1', name: 'Chuyên viên rà soát 1 (mẫu)', org: 'org-sample' },
  { id: 'user-sample-reviewer-2', name: 'Chuyên viên rà soát 2 (mẫu)', org: 'org-sample' },
  { id: 'user-sample-no-role', name: 'Tài khoản kiểm thử không có role (mẫu)', org: 'org-sample' },
  { id: 'user-sample-admin', name: 'Quản trị org mẫu (mẫu)', org: 'org-sample' },
  // Principal hệ thống của Telegram gateway (Spec 027) — không đăng nhập qua FE, chỉ để khớp people file.
  { id: 'user-telegram-gateway', name: 'Telegram Gateway (tài khoản hệ thống mẫu)', org: 'org-sample' },
  { id: 'user-b-desk-head', name: 'Quản lý bàn dịch vụ chính (mẫu B)', org: 'org-sample-b' },
  { id: 'user-b-desk-deputy', name: 'Quản lý bàn dịch vụ phó (mẫu B)', org: 'org-sample-b' },
  { id: 'user-b-ops-lead', name: 'Trưởng nhóm vận hành (mẫu B)', org: 'org-sample-b' },
  { id: 'user-b-tech-1', name: 'Kỹ thuật viên 1 (mẫu B)', org: 'org-sample-b' },
  { id: 'user-b-tech-2', name: 'Kỹ thuật viên 2 (mẫu B)', org: 'org-sample-b' },
  { id: 'user-b-no-role', name: 'Tài khoản kiểm thử không có role (mẫu B)', org: 'org-sample-b' },
  { id: 'user-b-admin', name: 'Quản trị org mẫu B (mẫu B)', org: 'org-sample-b' },
  // Template test tranh luận có điều phối `_sample_debate` (Spec 019).
  { id: 'user-debate-owner', name: 'Người ra quyết định (mẫu tranh luận)', org: 'org-sample-debate' },
  { id: 'user-debate-follow-up', name: 'Người theo dõi quyết định (mẫu tranh luận)', org: 'org-sample-debate' },
  // Template test sandbox chạy code `_sample_sandbox` (Spec 024).
  { id: 'user-sandbox-owner', name: 'Người đặt câu hỏi phân tích (mẫu sandbox)', org: 'org-sample-sandbox' },
  { id: 'user-sandbox-lead-only', name: 'Người chỉ dùng agent dẫn nhóm (mẫu sandbox)', org: 'org-sample-sandbox' },
  // Template test file đính kèm `_sample_files` (Spec 026).
  { id: 'user-files-owner', name: 'Người gửi file (mẫu file)', org: 'org-sample-files' },
  { id: 'user-files-other', name: 'Người dùng khác (mẫu file)', org: 'org-sample-files' },
  { id: 'user-files-admin', name: 'Quản trị org (mẫu file)', org: 'org-sample-files' },
  // Template Green SM Fleet Intelligence `green_sm_fleet` (mock data).
  { id: 'user-fleet-director', name: 'Tổng giám đốc vận hành (mẫu Green SM)', org: 'org-green-sm' },
  { id: 'user-fleet-manager', name: 'Quản lý phụ trách đội xe (mẫu Green SM)', org: 'org-green-sm' },
  { id: 'user-fleet-admin', name: 'Quản trị org Green SM (mẫu Green SM)', org: 'org-green-sm' },
  { id: 'user-fleet-no-role', name: 'Tài khoản kiểm thử không có role (mẫu Green SM)', org: 'org-green-sm' },
  // Principal hệ thống của Telegram gateway cho org-green-sm (Spec 027) — không đăng nhập qua FE, chỉ để khớp people file.
  { id: 'user-telegram-gateway-fleet', name: 'Telegram Gateway (tài khoản hệ thống mẫu Green SM)', org: 'org-green-sm' },
];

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

export const DEFAULT_DEV_USER: PersonaId = 'user-sample-manager';

export function isKnownPersona(value: unknown): value is PersonaId {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(DEV_PERSONAS, value);
}
