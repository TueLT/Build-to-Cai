import { describe, expect, it } from 'vitest';
import {
  closeOutcome, keyMessage, liveSocketUrl, MAX_TEXT_CHARS, mouseMessage, reconnectDelay, RECONNECT_DELAYS_MS, textMessages,
  toViewport,
} from './liveInput';
import { describeAction, hostOf, pageLabel, reasonLabel } from './computerLabels';
import { mergeActions } from './ComputerTrace';
import type { ComputerActionView } from '../../../api/client';

const key = (init: Partial<{ key: string; code: string; ctrlKey: boolean; altKey: boolean; shiftKey: boolean; metaKey: boolean;
  isComposing: boolean }>) => ({ key: '', code: '', ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, ...init });

describe('live view input', () => {
  it('maps pointer coordinates to the session viewport and clamps them', () => {
    const rect = { left: 100, top: 50, width: 640, height: 400 };
    expect(toViewport(420, 250, rect, [1280, 800])).toEqual({ x: 640, y: 400 });
    expect(toViewport(0, 0, rect, [1280, 800])).toEqual({ x: 0, y: 0 });
    expect(toViewport(5000, 5000, rect, [1280, 800])).toEqual({ x: 1279, y: 799 });
    expect(toViewport(10, 10, { left: 0, top: 0, width: 0, height: 0 }, [1280, 800])).toEqual({ x: 0, y: 0 });
    expect(mouseMessage('down', { x: 3, y: 4 }, { button: 'right', clicks: 2, shift: true })).toEqual({
      type: 'mouse', action: 'down', x: 3, y: 4, button: 'right', clicks: 2, dx: 0, dy: 0,
      ctrl: false, alt: false, shift: true, meta: false,
    });
  });

  it('sends special keys and chords as key events, printable text through the input field', () => {
    expect(keyMessage('down', key({ key: 'Enter', code: 'Enter' }))).toMatchObject({ type: 'key', action: 'down', key: 'Enter' });
    expect(keyMessage('up', key({ key: 'Backspace', code: 'Backspace' }))).toMatchObject({ action: 'up', key: 'Backspace' });
    expect(keyMessage('down', key({ key: 'a', code: 'KeyA', ctrlKey: true }))).toMatchObject({ key: 'a', ctrl: true });
    // Chữ thường, chữ hoa, chữ có dấu và emoji đi bằng tin chữ của ô nhập.
    for (const printable of ['a', 'A', 'đ', '😀']) expect(keyMessage('down', key({ key: printable }))).toBeNull();
    expect(keyMessage('down', key({ key: 'A', shiftKey: true }))).toBeNull();
    // Bộ gõ đang soạn, phím bổ trợ đứng một mình, phím không xác định (bàn phím ảo Android).
    expect(keyMessage('down', key({ key: 'a', isComposing: true }))).toBeNull();
    for (const ignored of ['Process', 'Unidentified', 'Shift', 'Control', 'Meta', 'CapsLock', 'MediaPlay']) {
      expect(keyMessage('down', key({ key: ignored }))).toBeNull();
    }
    // Ctrl/Cmd+V dán chữ từ máy của người, không dán clipboard của máy agent.
    expect(keyMessage('down', key({ key: 'v', ctrlKey: true }))).toBeNull();
    expect(keyMessage('down', key({ key: 'v', metaKey: true }))).toBeNull();
  });

  it('splits long text into messages the server accepts, without breaking characters', () => {
    expect(textMessages('Đà Nẵng')).toEqual([{ type: 'text', text: 'Đà Nẵng' }]);
    const long = '😀'.repeat(MAX_TEXT_CHARS + 5);
    const messages = textMessages(long);
    expect(messages).toHaveLength(2);
    expect([...messages[0].text]).toHaveLength(MAX_TEXT_CHARS);
    expect(messages.map((message) => message.text).join('')).toBe(long);
    expect(textMessages('')).toEqual([]);
  });

  it('turns close codes into the next step and backs off reconnects', () => {
    expect(closeOutcome(4401)).toBe('new_ticket');
    expect(closeOutcome(4403)).toBe('blocked');
    expect(closeOutcome(4404)).toBe('ended');
    expect(closeOutcome(4429)).toBe('too_many_viewers');
    expect(closeOutcome(1011)).toBe('reconnect');
    expect(closeOutcome(1006)).toBe('reconnect');
    expect(closeOutcome(1000)).toBe('closed');
    expect(RECONNECT_DELAYS_MS.map((_, index) => reconnectDelay(index))).toEqual(RECONNECT_DELAYS_MS);
    expect(reconnectDelay(RECONNECT_DELAYS_MS.length)).toBeNull();
    expect(liveSocketUrl('/api/v1/computer/sessions/cs_1/live', 'a+b/c', { protocol: 'https:', host: 'cai.example' }))
      .toBe('wss://cai.example/api/v1/computer/sessions/cs_1/live?ticket=a%2Bb%2Fc');
    expect(liveSocketUrl('/x', 't', { protocol: 'http:', host: 'localhost:5173' })).toBe('ws://localhost:5173/x?ticket=t');
  });
});

describe('computer labels', () => {
  const t = (key: string, options?: Record<string, unknown>) => `${key}${options ? JSON.stringify(options) : ''}`;

  it('describes steps without the text the agent typed', () => {
    expect(describeAction(t, 'left_click', {}, 'Gửi')).toBe('computer.do.clickOn{"target":"Gửi"}');
    expect(describeAction(t, 'navigate', { url: 'https://shop.example' })).toBe('computer.do.open{"url":"https://shop.example"}');
    expect(describeAction(t, 'navigate', { url: 'back' })).toBe('computer.do.back');
    expect(describeAction(t, 'type', { text: 'mật khẩu bí mật' }, 'Email')).toBe('computer.do.typeInto{"target":"Email"}');
    expect(describeAction(t, 'type', { text: 'mật khẩu bí mật' })).not.toContain('bí mật');
    expect(describeAction(t, 'take_over')).toBe('computer.do.take_over');
    expect(describeAction(t, 'something_new')).toBe('something_new');
  });

  it('labels known reasons and falls back to the server detail', () => {
    expect(reasonLabel(t, 'private_network')).toBe('computer.reason.private_network');
    expect(reasonLabel(t, 'brand_new', 'chi tiết')).toBe('chi tiết');
    expect(reasonLabel(t, null)).toBe('');
    expect(hostOf('https://www.shop.example/login?x=1')).toBe('shop.example');
    expect(hostOf('not a url')).toBe('not a url');
    expect(pageLabel('https://shop.example/a', '  Giỏ hàng ')).toBe('Giỏ hàng');
    expect(pageLabel('https://shop.example/a', '')).toBe('shop.example');
  });
});

describe('computer trace', () => {
  const row = (seq: number, decision: ComputerActionView['decision']) =>
    ({ action_id: `ca_${seq}`, seq, decision }) as ComputerActionView;

  it('replaces rows whose decision changed and keeps order by seq', () => {
    const merged = mergeActions([row(1, 'allowed'), row(2, 'pending')], [row(2, 'approved'), row(3, 'allowed')]);
    expect(merged.map((item) => [item.seq, item.decision])).toEqual([[1, 'allowed'], [2, 'approved'], [3, 'allowed']]);
    const many = mergeActions([], Array.from({ length: 60 }, (_, index) => row(index + 1, 'allowed')));
    expect(many).toHaveLength(50);
    expect(many[0].seq).toBe(11);
  });
});
