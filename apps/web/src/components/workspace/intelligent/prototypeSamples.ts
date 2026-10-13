import type { WidgetBlock } from './widgetSpec';

/**
 * CHỈ DÙNG CHO BẢN DỰNG THỬ — không đưa vào main.
 *
 * Bản thật: web gửi prompt tới agent; agent lấy dữ liệu qua tool (quyền = người xem ∩ agent), trả về spec khối
 * (`WidgetBlock[]`) theo dạng stream, web vẽ dần. Ở bản thử chưa có API đó, nên prompt được khớp từ khóa với vài spec mẫu.
 * Số liệu lấy từ câu trả lời thật của A01 trên DB mock đội xe (Template green_sm_fleet) ngày 12/10/2026; core không được
 * chứa dữ liệu kịch bản, nên file này phải được thay bằng lời gọi API trước khi merge.
 */

export interface SampleWidget {
  title: string;
  blocks: WidgetBlock[];
}

const FLEET: SampleWidget = {
  title: 'Sẵn sàng đội xe ca chiều',
  blocks: [
    { type: 'stats', items: [
      { label: 'Xe sẵn sàng', value: '291/400', hint: '72,75% toàn đội', tone: 'good' },
      { label: 'Nhu cầu dự báo', value: '174', hint: 'ca 14:00–22:00' },
      { label: 'Chưa sẵn sàng', value: '109', hint: 'cần xử lý', tone: 'warn' },
    ] },
    { type: 'bars', title: 'Lý do chưa sẵn sàng', unit: 'xe', items: [
      { label: 'Sửa/chờ PT', value: 65, tone: 'warn' },
      { label: 'Chờ sạc', value: 34, tone: 'info' },
      { label: 'Hết đăng kiểm', value: 10, tone: 'bad' },
    ] },
    { type: 'actions', items: [
      { label: 'Chụp lại nguồn xe lúc 13:30', prompt: 'Chụp lại vị trí, pin và tài xế của 291 xe sẵn sàng lúc 13:30.' },
      { label: 'Giao xưởng khôi phục xe', prompt: 'Giao cho Trưởng xưởng kỹ thuật ưu tiên khôi phục xe có thể bàn giao trong ca chiều.' },
    ] },
  ],
};

const CHARGING: SampleWidget = {
  title: 'Trạm sạc đang nghẽn',
  blocks: [
    { type: 'progress', label: 'ST03 · cổng hoạt động', value: 5, max: 8, hint: '3/8 cổng lỗi · 27 xe đang chờ', tone: 'bad' },
    { type: 'bars', title: 'Xe chờ theo trạm', unit: 'xe', items: [
      { label: 'ST03', value: 27, tone: 'bad' },
      { label: 'ST02', value: 4 },
      { label: 'ST05', value: 2 },
      { label: 'ST07', value: 1 },
    ] },
    { type: 'note', text: 'Không đưa thêm xe cần sạc về ST03; hướng sang ST02, ST05, ST07 khi còn cổng trống.', tone: 'warn' },
  ],
};

const DEMAND: SampleWidget = {
  title: 'Điểm ưu tiên nhận xe',
  blocks: [
    { type: 'bars', title: 'Nhu cầu ca chiều theo điểm', unit: 'xe', items: [
      { label: 'D04', value: 17, tone: 'info' },
      { label: 'D08', value: 17, tone: 'info' },
      { label: 'D12', value: 17, tone: 'info' },
      { label: 'D03', value: 15 },
      { label: 'D07', value: 15 },
      { label: 'D11', value: 15 },
    ] },
    { type: 'note', text: 'Chưa xác minh số xe dư/thiếu tại từng điểm vì thiếu dữ liệu tài xế thực tế ca chiều.' },
  ],
};

const SHIFT: SampleWidget = {
  title: 'Việc cần làm trước giao ca',
  blocks: [
    { type: 'list', items: [
      { title: 'Chụp lại nguồn xe trước giao ca', meta: 'Điều phối đội xe · trước 13:30', tone: 'warn' },
      { title: 'Phân bổ D04, D08, D12 trước; rồi D03, D07, D11', meta: 'Điều phối khu vực', tone: 'info' },
      { title: 'Giảm hàng chờ sạc tại ST03', meta: 'Điều phối sạc · kiểm lại gần 14:00', tone: 'bad' },
      { title: 'Khôi phục 65 xe đang sửa/chờ phụ tùng', meta: 'Xưởng kỹ thuật · đã giao, chờ nhận', tone: 'good' },
    ] },
  ],
};

const RULES: [RegExp, SampleWidget][] = [
  [/sạc|trạm|charg|st0/i, CHARGING],
  [/nhu cầu|khu vực|điểm|demand|d0/i, DEMAND],
  [/việc|giao ca|todo|cần làm/i, SHIFT],
];

/** Khớp prompt với spec mẫu; không khớp thì trả widget tổng quan đội xe, đặt tên theo prompt. */
export function sampleWidgetFor(prompt: string): SampleWidget {
  const hit = RULES.find(([pattern]) => pattern.test(prompt));
  if (hit) return hit[1];
  return FLEET;
}

export const PROMPT_SUGGESTIONS = [
  'Tình trạng sẵn sàng của đội xe cho ca chiều',
  'Trạm sạc nào đang nghẽn?',
  'Nhu cầu xe theo khu vực ca chiều',
  'Danh sách việc cần làm trước giao ca',
];
