/**
 * Người tổng hợp của các Template fixture test (`backend/tests/fixtures/templates/_sample*`), **chép tay** từ
 * `backend/tests/fixtures/people/people.yaml`. Chỉ dùng cho Vitest (`MODE=test`) và E2E (Playwright bật
 * `VITE_CAI_TEST_PERSONAS=1` cho web server); không hiện ở màn đăng nhập của sản phẩm. `identities.test.ts` đối chiếu
 * danh sách này với people file fixture nên lệch là test fail. Không chứa người thật.
 */

export interface DemoPerson {
  id: string;
  name: string;
  org: string;
  /** Principal hệ thống (gateway…): có trong people file nhưng không phải người — không hiện ở màn đăng nhập và danh bạ. */
  system?: boolean;
}

export const TEST_PEOPLE: readonly DemoPerson[] = [
  { id: 'user-sample-director', name: 'Giám đốc khu vực', org: 'org-sample' },
  { id: 'user-sample-manager', name: 'Trưởng vận hành kho', org: 'org-sample' },
  { id: 'user-sample-reviewer-1', name: 'Chuyên viên rà soát 1', org: 'org-sample' },
  { id: 'user-sample-reviewer-2', name: 'Chuyên viên rà soát 2', org: 'org-sample' },
  { id: 'user-sample-no-role', name: 'Tài khoản kiểm thử không có role', org: 'org-sample' },
  { id: 'user-sample-admin', name: 'Quản trị org mẫu', org: 'org-sample' },
  // Principal hệ thống của Telegram gateway (Spec 027) — không đăng nhập qua FE, chỉ để khớp people file.
  { id: 'user-telegram-gateway', name: 'Telegram Gateway', org: 'org-sample' },
  { id: 'user-b-desk-head', name: 'Quản lý bàn dịch vụ chính', org: 'org-sample-b' },
  { id: 'user-b-desk-deputy', name: 'Quản lý bàn dịch vụ phó', org: 'org-sample-b' },
  { id: 'user-b-ops-lead', name: 'Trưởng nhóm vận hành', org: 'org-sample-b' },
  { id: 'user-b-tech-1', name: 'Kỹ thuật viên 1', org: 'org-sample-b' },
  { id: 'user-b-tech-2', name: 'Kỹ thuật viên 2', org: 'org-sample-b' },
  { id: 'user-b-no-role', name: 'Tài khoản kiểm thử không có role', org: 'org-sample-b' },
  { id: 'user-b-admin', name: 'Quản trị org mẫu B', org: 'org-sample-b' },
  // Template fixture tranh luận có điều phối `_sample_debate` (Spec 019).
  { id: 'user-debate-owner', name: 'Người ra quyết định', org: 'org-sample-debate' },
  { id: 'user-debate-follow-up', name: 'Người theo dõi quyết định', org: 'org-sample-debate' },
  // Template fixture sandbox chạy code `_sample_sandbox` (Spec 024).
  { id: 'user-sandbox-owner', name: 'Người đặt câu hỏi phân tích', org: 'org-sample-sandbox' },
  { id: 'user-sandbox-lead-only', name: 'Người chỉ dùng agent dẫn nhóm', org: 'org-sample-sandbox' },
  // Template fixture file đính kèm `_sample_files` (Spec 026).
  { id: 'user-files-owner', name: 'Người gửi file', org: 'org-sample-files' },
  { id: 'user-files-other', name: 'Người dùng khác', org: 'org-sample-files' },
  { id: 'user-files-admin', name: 'Quản trị org', org: 'org-sample-files' },
  // Template fixture máy tính của agent `_sample_computer` (Spec 170–172, J8).
  { id: 'user-computer-owner', name: 'Người giao việc trên web', org: 'org-sample-computer' },
  { id: 'user-computer-admin', name: 'Quản trị máy tính agent', org: 'org-sample-computer' },
];
