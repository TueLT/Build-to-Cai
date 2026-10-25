/** Nhãn đọc được của trang đang mở trên máy tính agent: tiêu đề, không có thì host của URL. */
export function pageLabel(url: string | null | undefined, title: string | null | undefined): string {
  if (title?.trim()) return title.trim();
  return hostOf(url);
}

/** Host của URL (bỏ `www.`); URL hỏng hay trống thì chuỗi gốc. */
export function hostOf(url: string | null | undefined): string {
  if (!url) return '';
  try {
    return new URL(url).host.replace(/^www\./, '');
  } catch {
    return url;
  }
}

type Translate = (key: string, options?: Record<string, unknown>) => string;

const CLICK = new Set(['left_click', 'right_click', 'middle_click', 'double_click', 'triple_click', 'left_mouse_down',
  'left_mouse_up', 'click']);
const READ = new Set(['read_page', 'find', 'get_page_text']);
const LOOK = new Set(['screenshot', 'zoom', 'cursor_position']);
const SCROLL = new Set(['scroll', 'scroll_to']);
const OWN = new Set(['navigate', 'new_tab', 'file_upload', 'key', 'hold_key', 'type', 'form_input', 'handle_dialog',
  'request_sign_in', 'handoff', 'take_over', 'return_control', 'sign_in', 'wait', 'switch_tab', 'close_tab',
  'list_tabs', 'drag', 'left_click_drag', 'hover', 'mouse_move']);

/**
 * Câu ngắn cho một bước máy tính (trace, thẻ duyệt): động từ theo `member`, đối tượng theo tên phần tử hoặc URL. Không bao
 * giờ hiện chữ agent gõ (args của trace đã che ô nhạy cảm, nhưng câu tóm tắt cũng không cần nội dung).
 */
export function describeAction(t: Translate, member: string, args: Record<string, unknown> = {}, target = ''): string {
  const text = (value: unknown, max: number) => (typeof value === 'string' ? value.slice(0, max) : '');
  const url = text(args.url, 200);
  const name = target || text(args.ref_name, 80);
  if (CLICK.has(member)) return name ? t('computer.do.clickOn', { target: name }) : t('computer.do.click');
  if (READ.has(member)) return t('computer.do.read');
  if (LOOK.has(member)) return t('computer.do.look');
  if (SCROLL.has(member)) return t('computer.do.scroll');
  if (member === 'navigate' || member === 'new_tab') {
    if (url === 'back' || url === 'forward') return t(`computer.do.${url}`);
    return url ? t('computer.do.open', { url }) : t('computer.do.navigate');
  }
  if (member === 'key' || member === 'hold_key') return t('computer.do.key', { keys: text(args.text, 40) });
  if (member === 'type' || member === 'form_input') return name ? t('computer.do.typeInto', { target: name }) : t('computer.do.type');
  if (OWN.has(member)) return t(`computer.do.${member}`);
  return member;
}

/** Lý do (mã ổn định của classifier/chính sách mạng) → câu cho người; mã lạ thì chữ chi tiết của server. */
const REASONS = new Set(['form_submit', 'verb', 'submit_detected', 'enter_submit', 'enter_composer', 'dialog_confirm',
  'domain_ask', 'file_upload', 'safety_check', 'provider_safety_check', 'password_field', 'payment_field',
  'one_time_code_field', 'captcha', 'agent_request', 'invalid_host', 'private_network', 'deployment_deny', 'org_deny',
  'not_in_allowlist', 'navigation_blocked', 'device_site']);

export function reasonLabel(t: Translate, reason: string | null | undefined, detail = ''): string {
  if (reason && REASONS.has(reason)) return t(`computer.reason.${reason}`);
  return detail || reason || '';
}
