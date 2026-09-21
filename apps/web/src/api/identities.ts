/**
 * Danh tính tạm cho môi trường local.
 *
 * SSO chưa có (T05) nên backend nhận diện người gọi bằng header `X-Dev-User`
 * (chỉ hoạt động khi CAI_DEV_IDENTITY=1 và CAI_ENV là local/test). Hai giá trị dưới đây trùng
 * với principal demo trong tools/setup/seed_demo.py và grant trong configs/policies/.
 * Đây **không** phải danh sách người dùng thật; xóa khi có SSO.
 */

import type { Persona, PersonaId } from '../types/cai-workspace';

export const DEFAULT_DEV_USER: PersonaId = 'user-van-hanh';

export const DEV_PERSONAS: Record<PersonaId, Persona> = {
  'user-van-hanh': {
    id: 'user-van-hanh',
    name: 'Vận hành',
    full: 'Giám đốc vận hành (demo)',
    initials: 'VH',
    role: 'user-van-hanh',
  },
  'user-nhan-luc': {
    id: 'user-nhan-luc',
    name: 'Nhân lực',
    full: 'Trưởng phòng nhân lực (demo)',
    initials: 'NL',
    role: 'user-nhan-luc',
  },
};

/**
 * Agent đích có thể giao việc. `GET /api/v1/agents` còn trả 501 nên danh sách lấy tạm từ
 * configs/agents/*.json; thay bằng dữ liệu API khi route được triển khai.
 */
export const RUNNABLE_AGENTS: { id: string; label: string }[] = [
  { id: 'agent-headline', label: 'Theo dõi tin tức — headline mô phỏng' },
  { id: 'agent-coordinator', label: 'Coordinator — điều phối và tổng hợp' },
];

// Leaf specialist nhận assignment qua coordinator, chưa có entry point root.
export const TARGET_AGENTS = RUNNABLE_AGENTS;
export const DEFAULT_TARGET_AGENT_ID = 'agent-coordinator';
