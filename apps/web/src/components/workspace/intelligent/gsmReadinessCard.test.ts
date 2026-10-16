import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { parseArtifactDocument } from './ArtifactAttachment';

/**
 * Thẻ Template `san-sang-doi-xe-ca-chieu` (GSM) vẽ số từ kết quả thật của tool `fleet_get_readiness` (Spec 068 §7.2): script của
 * thẻ chạy trong DOM thật (JSDOM) với `caiCard.onData` giả. Dạng JSON dưới đây là dạng tool trả (`tools/mcp_fleet_db/server.py`,
 * `fleet_get_readiness`); số là số tổng hợp của test, không phải số liệu thật.
 */

const FILE = resolve(__dirname, '../../../../../../templates/green_sm_fleet/artifacts/san-sang-doi-xe-ca-chieu.artifact.html');
const CARD = readFileSync(FILE, 'utf-8');

const READINESS = {
  connector: 'fleet-db', tool: 'fleet_get_readiness', sim_now: '2026-10-14T08:00:00+07:00', data_as_of: '2026-10-14T07:55:00+07:00',
  moc: {
    as_of: '2026-10-14T08:00:00+07:00', tong_xe: 400, so_xe_san_sang: 291, so_xe_chua_san_sang: 109, ty_le_san_sang: 72.75,
    phan_ra_chua_san_sang: [
      { trang_thai: 'CHO_SAC', trang_thai_con: 'xep_hang', so_xe: 34, ty_trong: 31.2 },
      { trang_thai: 'SUA_CHUA', trang_thai_con: 'cho_phu_tung', so_xe: 65, ty_trong: 59.6 },
      { trang_thai: 'KHOA_PHAP_LY', trang_thai_con: 'het_dang_kiem', so_xe: 10, ty_trong: 9.2 },
    ],
  },
  chenh_lech: { ty_le_san_sang_diem_phan_tram: -1.25 },
  quality_flag: 'ok', limitations: [],
};

let draw: ((data: unknown) => void) | null = null;

/** Dựng thẻ: HTML vào body, chạy script của thẻ với `caiCard.onData` giả (thẻ đăng ký trình vẽ một lần). */
function mount(html: string) {
  document.body.innerHTML = html.replace(/<script>[\s\S]*<\/script>/, '');
  const script = /<script>([\s\S]*)<\/script>/.exec(html)![1];
  draw = null;
  (window as unknown as { caiCard: unknown }).caiCard = { onData: (fn: (data: unknown) => void) => { draw = fn; } };
  new Function(script)();
  return (data: unknown) => draw!(data);
}

const text = (id: string) => document.getElementById(id)!.textContent;

beforeEach(() => { document.body.innerHTML = ''; });
afterEach(() => { delete (window as unknown as { caiCard?: unknown }).caiCard; });

describe('thẻ Template san-sang-doi-xe-ca-chieu', () => {
  it('khai nguồn số liệu đọc `fleet_get_readiness` của A02 (không đối số mốc) và không còn ghi "Số liệu mẫu"', () => {
    const header = JSON.parse(CARD.slice('<!--cai-artifact '.length, CARD.indexOf('-->')));
    expect(header.sources).toEqual([{ key: 'readiness', agent_id: 'gsm-tinh-trang-xe', tool_id: 'fleet_get_readiness', args: {} }]);
    expect(header.description).not.toContain('Số liệu mẫu');
    expect(parseArtifactDocument(CARD).html).toContain('window.caiCard.onData');
  });

  it('vẽ số từ kết quả của tool: tử số/mẫu số, tỉ lệ, chưa sẵn sàng, so với hôm trước, mốc dữ liệu', () => {
    const render = mount(parseArtifactDocument(CARD).html);
    render({ readiness: READINESS });
    expect(text('ready')).toBe('291/400');
    expect(text('ready-rate')).toBe('72,75% toàn đội');
    expect(text('unready')).toBe('109');
    expect(text('delta')).toBe('-1,25');
    expect(document.getElementById('delta-stat')!.hidden).toBe(false);
    expect(document.getElementById('delta')!.className).toContain('warn');
    expect((document.getElementById('rate-bar') as HTMLElement).style.getPropertyValue('--v')).toBe('72.75%');
    expect(text('as-of')).toBe('Mốc dữ liệu: 08:00 ngày 14/10');
    expect(document.getElementById('quality')!.hidden).toBe(true);
  });

  it('lý do chưa sẵn sàng: nhãn tiếng Việt, xếp theo số xe giảm dần, thanh theo mục lớn nhất; làm mới vẽ lại không nhân đôi', () => {
    const render = mount(parseArtifactDocument(CARD).html);
    render({ readiness: READINESS });
    const bars = () => [...document.querySelectorAll('#reasons .k-bar')];
    expect(bars().map((bar) => bar.textContent)).toEqual(['Sửa chữa – chờ phụ tùng65 xe', 'Chờ sạc – xếp hàng34 xe',
      'Khóa pháp lý – hết hạn đăng kiểm10 xe']);
    expect(bars().map((bar) => bar.className)).toEqual(['k-bar warn', 'k-bar info', 'k-bar bad']);
    expect(bars().map((bar) => bar.querySelector('i')!.style.getPropertyValue('--v'))).toEqual(['100%', '52%', '15%']);
    render({ readiness: { ...READINESS, moc: { ...READINESS.moc, so_xe_san_sang: 300, so_xe_chua_san_sang: 100,
      phan_ra_chua_san_sang: [{ trang_thai: 'SUA_CHUA', trang_thai_con: null, so_xe: 100, ty_trong: 100 }] } } });
    expect(bars()).toHaveLength(1);
    expect(text('ready')).toBe('300/400');
    expect(bars()[0].textContent).toBe('Sửa chữa100 xe');
  });

  it('mã chưa biết giữ nhãn dự phòng; không có chênh lệch thì ẩn ô so sánh; chất lượng dữ liệu kém hiện ghi chú', () => {
    const render = mount(parseArtifactDocument(CARD).html);
    render({ readiness: { ...READINESS, chenh_lech: undefined, quality_flag: 'clock_at_data_end',
      limitations: ['Đồng hồ mô phỏng đã chạm hết dữ liệu.'],
      moc: { ...READINESS.moc, phan_ra_chua_san_sang: [{ trang_thai: 'MOI_LA', trang_thai_con: 'mot_hai', so_xe: 3, ty_trong: 100 }] } } });
    expect(document.getElementById('delta-stat')!.hidden).toBe(true);
    expect(document.getElementById('quality')!.hidden).toBe(false);
    expect(text('quality')).toBe('Đồng hồ mô phỏng đã chạm hết dữ liệu.');
    expect(document.querySelector('#reasons .k-bar')!.textContent).toBe('moi la – mot hai3 xe');
  });

  it('thiếu xe nào tại mốc / không có kết quả: giữ chỗ trống, không lỗi', () => {
    const render = mount(parseArtifactDocument(CARD).html);
    render(null);
    render({});
    expect(text('ready')).toBe('—');
    render({ readiness: { ...READINESS, moc: { as_of: READINESS.moc.as_of, tong_xe: 0, so_xe_san_sang: 0, so_xe_chua_san_sang: 0,
      ty_le_san_sang: null, phan_ra_chua_san_sang: [] } } });
    expect(text('ready')).toBe('0/0');
    expect(text('ready-rate')).toBe('chưa có xe nào tại mốc này');
    expect(document.getElementById('reasons-empty')!.hidden).toBe(false);
  });

  it('hai tab và nút giao việc vẫn hoạt động', () => {
    mount(parseArtifactDocument(CARD).html);
    const [now, why] = [...document.querySelectorAll<HTMLElement>('[data-tab]')];
    why.click();
    expect((document.querySelector('[data-panel="now"]') as HTMLElement).hidden).toBe(true);
    expect((document.querySelector('[data-panel="why"]') as HTMLElement).hidden).toBe(false);
    expect(why.classList.contains('primary')).toBe(true);
    now.click();
    expect((document.querySelector('[data-panel="now"]') as HTMLElement).hidden).toBe(false);
    expect(document.querySelector('[data-cai-action]')!.getAttribute('data-cai-action')).toContain('Trưởng xưởng kỹ thuật');
  });
});
