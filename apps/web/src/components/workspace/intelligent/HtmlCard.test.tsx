import { act, fireEvent, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { HtmlCard, buildCardDocument, type CardData } from './HtmlCard';
import { CARD_COMPONENT_CSS as cardKitCss } from './cardKitCss';
import { setThemePreference } from '../../../lib/theme';

function nonceOf(frame: HTMLIFrameElement): string {
  return /var n="([^"]+)"/.exec(frame.getAttribute('srcdoc') ?? '')?.[1] ?? '';
}

describe('HtmlCard — khung thẻ HTML của widget', () => {
  it('cô lập thẻ: sandbox chỉ cho script (không cùng origin) và CSP chặn mọi kết nối mạng', () => {
    const { container } = render(<HtmlCard html='<div class="k-stat">27</div>' title="Trạm sạc" />);
    const frame = container.querySelector('iframe')!;
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts');
    const doc = frame.getAttribute('srcdoc')!;
    expect(doc).toContain("default-src 'none'");
    expect(doc).toContain('<div class="k-stat">27</div>');
  });

  it('chỉ nhận hành động từ đúng iframe và đúng nonce của thẻ', () => {
    const onAction = vi.fn();
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" onAction={onAction} />);
    const frame = container.querySelector('iframe')!;
    const nonce = nonceOf(frame);
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { data: { type: 'cai-card:action', prompt: 'giả mạo', nonce } }));
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:action', prompt: 'sai nonce', nonce: 'x' }, source: frame.contentWindow,
      }));
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:action', prompt: '  Giao xưởng khôi phục xe  ', nonce }, source: frame.contentWindow,
      }));
    });
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(onAction).toHaveBeenCalledWith('Giao xưởng khôi phục xe');
  });

  it('co giãn theo chiều cao thẻ báo lên, có trần', () => {
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" />);
    const frame = container.querySelector('iframe')!;
    const nonce = nonceOf(frame);
    act(() => {
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:height', height: 333, nonce }, source: frame.contentWindow,
      }));
    });
    expect(frame.style.height).toBe('333px');
    act(() => {
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:height', height: 99999, nonce }, source: frame.contentWindow,
      }));
    });
    expect(frame.style.height).toBe('1400px');
  });

  it('lấp đầy ô lưới (fill): cao bằng khung, nội dung dài cuộn trong thẻ, bỏ qua chiều cao thẻ báo lên', () => {
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" fill />);
    const frame = container.querySelector('iframe')!;
    expect(frame.style.height).toBe('100%');
    expect(frame.getAttribute('srcdoc')).toContain('html,body{height:100%}body{overflow:auto');
    act(() => {
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:height', height: 333, nonce: nonceOf(frame) }, source: frame.contentWindow,
      }));
    });
    expect(frame.style.height).toBe('100%');
  });

  it('script cầu nối nằm sau nội dung của model', () => {
    const doc = buildCardDocument('<script>alert(1)</script>', 'abc', '--fg:#000');
    expect(doc.indexOf('cai-card:height')).toBeGreaterThan(doc.indexOf('alert(1)'));
  });

  it('trạng thái thẻ: nhúng trạng thái đã lưu, nhận trạng thái mới từ đúng thẻ mà không dựng lại khung', () => {
    const onStateChange = vi.fn();
    const { container } = render(
      <HtmlCard html="<p>x</p>" title="T" initialState={{ done: [true], note: '</script>' }} onStateChange={onStateChange} />);
    const frame = container.querySelector('iframe')!;
    const before = frame.getAttribute('srcdoc')!;
    expect(before).toContain('"done":[true]');
    expect(before).not.toContain('"note":"</script>"');
    const nonce = nonceOf(frame);
    act(() => {
      window.dispatchEvent(new MessageEvent('message', { data: { type: 'cai-card:state', state: { x: 1 }, nonce } }));
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:state', state: { added: ['Việc mới'] }, nonce }, source: frame.contentWindow,
      }));
      window.dispatchEvent(new MessageEvent('message', {
        data: { type: 'cai-card:state', state: { big: 'x'.repeat(30_000) }, nonce }, source: frame.contentWindow,
      }));
    });
    expect(onStateChange).toHaveBeenCalledTimes(1);
    expect(onStateChange).toHaveBeenCalledWith({ added: ['Việc mới'] });
    expect(frame.getAttribute('srcdoc')).toBe(before);
  });

  it('đổi theme: không dựng lại khung (giữ trạng thái thẻ), gửi token màu mới vào đúng thẻ', async () => {
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" />);
    const frame = container.querySelector('iframe')!;
    const before = frame.getAttribute('srcdoc')!;
    expect(before).toContain('id="cai-theme"');
    expect(before).toContain('color-scheme:');
    const post = vi.spyOn(frame.contentWindow!, 'postMessage');
    act(() => setThemePreference(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'));
    await act(() => new Promise((resolve) => requestAnimationFrame(() => resolve(undefined))));
    expect(frame.getAttribute('srcdoc')).toBe(before);
    expect(post).toHaveBeenCalledWith(expect.objectContaining({ type: 'cai-card:theme', nonce: nonceOf(frame) }), '*');
  });
});


// --- Spec 068 §7.4: số liệu của thẻ có nguồn (`caiCard.data` / `onData`, `cai-card:data`) ---

const DATA: CardData = { values: { readiness: { so_xe_san_sang: 291, tong_xe: 400 } }, dataAsOf: '2026-10-14T01:00:00+00:00', errors: [] };
const NEWER: CardData = { values: { readiness: { so_xe_san_sang: 300, tong_xe: 400 } }, dataAsOf: '2026-10-14T02:00:00+00:00', errors: [] };

/** Chạy script cầu nối phía thẻ (đầu tài liệu) với `window`/`parent` giả để kiểm hành vi thật của `window.caiCard`. */
function pageBridge(data?: CardData | null) {
  const doc = buildCardDocument('<p>x</p>', 'n1', '--fg:#000', { done: [1] }, false, data);
  const script = /<script>([\s\S]*?)<\/script>/.exec(doc)![1];
  const handlers: ((event: unknown) => void)[] = [];
  const parentWindow = { postMessage: vi.fn() };
  const fakeWindow: Record<string, unknown> = {
    addEventListener: (type: string, handler: (event: unknown) => void) => { if (type === 'message') handlers.push(handler); },
  };
  new Function('window', 'parent', script)(fakeWindow, parentWindow);
  /** Như `MessageEvent`: nguồn gửi + nội dung (`data`). */
  const send = (source: unknown, data: Record<string, unknown>) => handlers.forEach((handler) => handler({ source, data }));
  return { doc, caiCard: fakeWindow.caiCard as Record<string, unknown> & {
    onData: (fn: (data: unknown, meta: unknown) => void) => void; saveState: (state: unknown) => void;
  }, parentWindow, send };
}

describe('HtmlCard — số liệu của thẻ (Spec 068 §7)', () => {
  it('nhúng caiCard.data/dataAsOf khi dựng khung; `</script` trong số liệu không đóng được thẻ script', () => {
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" data={{
      ...DATA, values: { note: 'a </script><script>alert(1)</script>' } }} />);
    const doc = container.querySelector('iframe')!.getAttribute('srcdoc')!;
    expect(doc).toContain('dataAsOf:"2026-10-14T01:00:00+00:00"');
    expect(doc).toContain('\\u003c/script>');
    expect(doc).not.toContain('<script>alert(1)</script>');
    const none = render(<HtmlCard html="<p>x</p>" title="T" />).container.querySelector('iframe')!.getAttribute('srcdoc')!;
    expect(none).toContain('data:null,dataAsOf:null,errors:[]');
  });

  it('caiCard.onData: gọi ngay khi đã có số, sau mỗi lần làm mới (cai-card:data đúng trang cha + nonce), bỏ tin giả', () => {
    const bridge = pageBridge(DATA);
    const seen: unknown[][] = [];
    bridge.caiCard.onData((data, meta) => seen.push([data, meta]));
    expect(seen).toEqual([[DATA.values, { dataAsOf: DATA.dataAsOf, errors: [] }]]);
    const refreshed = { type: 'cai-card:data', nonce: 'n1', data: NEWER.values, data_as_of: NEWER.dataAsOf,
      errors: [{ key: 'readiness', code: 'denied', message: 'x' }] };
    bridge.send({ notParent: true }, refreshed);                                // không phải trang cha
    bridge.send(bridge.parentWindow, { ...refreshed, nonce: 'khac' });          // sai nonce
    bridge.send(bridge.parentWindow, { ...refreshed, type: 'cai-card:theme' });
    expect(seen).toHaveLength(1);
    bridge.send(bridge.parentWindow, refreshed);
    expect(seen).toHaveLength(2);
    expect(seen[1]).toEqual([NEWER.values, { dataAsOf: NEWER.dataAsOf, errors: refreshed.errors }]);
    expect(bridge.caiCard.data).toEqual(NEWER.values);
    expect(bridge.caiCard.dataAsOf).toBe(NEWER.dataAsOf);
  });

  it('thẻ chưa có số: onData chờ tới lần làm mới đầu; trình nghe lỗi không chặn trình nghe khác', () => {
    const bridge = pageBridge(null);
    const calls: string[] = [];
    bridge.caiCard.onData(() => { calls.push('a'); throw new Error('thẻ lỗi'); });
    bridge.caiCard.onData(() => calls.push('b'));
    expect(bridge.caiCard.data).toBeNull();
    expect(calls).toEqual([]);
    bridge.send(bridge.parentWindow, { type: 'cai-card:data', nonce: 'n1', data: DATA.values, data_as_of: DATA.dataAsOf,
      errors: [] });
    expect(calls).toEqual(['a', 'b']);
  });

  it('cầu không có lệnh gọi tool hay API: chỉ saveState + onData, chỉ gửi state/height/action lên trang cha', () => {
    const bridge = pageBridge(DATA);
    expect(Object.keys(bridge.caiCard).sort()).toEqual(['data', 'dataAsOf', 'errors', 'onData', 'saveState', 'state']);
    bridge.caiCard.saveState({ done: [2] });
    expect(bridge.parentWindow.postMessage).toHaveBeenCalledWith({ type: 'cai-card:state', state: { done: [2] }, nonce: 'n1' }, '*');
    const scripts = [...bridge.doc.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((match) => match[1])
      .filter((script) => script.includes('caiCard') || script.includes('cai-card:height'));
    expect(scripts.length).toBe(3);  // state (caiCard), cầu nối (height/action), bộ component (đọc caiCard.data)
    const code = scripts.join('\n');
    expect(code).not.toMatch(/\bfetch\b|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts|callTool|localStorage/);
    expect([...code.matchAll(/type:"(cai-card:[a-z]+)"/g)].map((match) => match[1]).sort())
      .toEqual(['cai-card:action', 'cai-card:height', 'cai-card:state']);
  });

  it('số mới gửi vào đúng thẻ bằng cai-card:data khi khung đã tải, không dựng lại khung (state/tab của thẻ giữ nguyên)', () => {
    const { container, rerender } = render(<HtmlCard html="<p>x</p>" title="T" data={DATA} initialState={{ tab: 'why' }} />);
    const frame = container.querySelector('iframe')!;
    const before = frame.getAttribute('srcdoc')!;
    const nonce = nonceOf(frame);
    const post = vi.spyOn(frame.contentWindow!, 'postMessage');
    fireEvent.load(frame);
    expect(post).not.toHaveBeenCalled();           // số đã nhúng sẵn trong khung
    rerender(<HtmlCard html="<p>x</p>" title="T" data={NEWER} initialState={{ tab: 'why' }} />);
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith({ type: 'cai-card:data', data: NEWER.values, data_as_of: NEWER.dataAsOf, errors: [], nonce }, '*');
    expect(frame.getAttribute('srcdoc')).toBe(before);  // không dựng lại iframe
    rerender(<HtmlCard html="<p>x</p>" title="T" data={NEWER} initialState={{ tab: 'why' }} />);
    expect(post).toHaveBeenCalledTimes(1);          // cùng số liệu: không gửi lại
  });

  it('số tới trước khi khung tải xong thì gửi lúc khung tải xong; đổi HTML dựng lại khung với số mới nhất', () => {
    const { container, rerender } = render(<HtmlCard html="<p>x</p>" title="T" />);
    const frame = container.querySelector('iframe')!;
    const post = vi.spyOn(frame.contentWindow!, 'postMessage');
    rerender(<HtmlCard html="<p>x</p>" title="T" data={DATA} />);
    expect(post).not.toHaveBeenCalled();
    fireEvent.load(frame);
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith(expect.objectContaining({ type: 'cai-card:data', data: DATA.values }), '*');
    rerender(<HtmlCard html="<p>y</p>" title="T" data={NEWER} />);
    const rebuilt = frame.getAttribute('srcdoc')!;
    expect(rebuilt).toContain('<p>y</p>');
    expect(rebuilt).toContain('"so_xe_san_sang":300');
    fireEvent.load(frame);
    expect(post).toHaveBeenCalledTimes(1);          // số mới đã nhúng trong khung vừa dựng
  });
});


// --- Spec 068 §8.0: bộ component của thẻ (k-stats, k-bars, k-breakdown, k-trend, k-table, k-section, k-cols) ---

const KIT_DATA = {
  dashboard: {
    data_as_of: '2026-10-14T06:00:00+07:00',
    moc: { tong_xe: 400, so_xe_san_sang: 300, so_xe_cho_sac: 25, ty_le_san_sang: 75 },
    so_sanh: { so_xe_san_sang: 340, so_xe_cho_sac: 18, ty_le_san_sang: 85 },
    khu_vuc: [
      { id: 'KV01', tong_xe: 136, so_xe_san_sang: 100, ty_le: 73.53, dap_ung: 100 },
      { id: 'KV02', tong_xe: 132, so_xe_san_sang: 100, ty_le: 75.76, dap_ung: 99.5 },
      { id: 'KV03', tong_xe: 132, so_xe_san_sang: 100, ty_le: 76.5, dap_ung: 98 },
    ],
    ly_do: [{ nhan: 'Chờ sạc', so_xe: 25 }, { nhan: 'Sửa chữa', so_xe: 65 }, { nhan: 'Khóa pháp lý', so_xe: 10 }],
    xu_huong: {
      ngay: ['23/09', '24/09', '25/09', '26/09', '27/09', '28/09', '29/09'],
      toan_doi: [86, 85.5, 84.8, 85.2, 86, 85, 75],
      khu_vuc: [{ id: 'KV01', values: [85, 84, 83, 84, 85, 83, 73.5] }, { id: 'KV02', values: [null, null, 85, 85, 86, 85, 75.8] }],
    },
  },
};

const KIT_HTML = `
<k-section title="Chỉ số">
  <k-stats>
    <k-stat label="Tỷ lệ sẵn sàng" bind="dashboard.moc.ty_le_san_sang" unit="%" decimals="1" compare="dashboard.so_sanh.ty_le_san_sang"
      compare-label="hôm qua" better="up" sub="{dashboard.moc.so_xe_san_sang}/{dashboard.moc.tong_xe} xe"></k-stat>
    <k-stat label="Xe sẵn sàng" bind="dashboard.moc.so_xe_san_sang" of="dashboard.moc.tong_xe" unit="xe" compare="dashboard.so_sanh.so_xe_san_sang"
      better="up"></k-stat>
    <k-stat label="Chờ sạc" bind="dashboard.moc.so_xe_cho_sac" unit="xe" compare="dashboard.so_sanh.so_xe_cho_sac" better="down"></k-stat>
    <k-stat label="Tự gõ" value="42" unit="xe"></k-stat>
  </k-stats>
</k-section>
<k-bars bind="dashboard.khu_vuc" label="id" value="ty_le" unit="%" decimals="2" max="100" flag="min" sub="{so_xe_san_sang}/{tong_xe} xe"></k-bars>
<k-cols>
  <k-breakdown bind="dashboard.ly_do" label="nhan" value="so_xe" unit="xe"></k-breakdown>
  <k-table bind="dashboard.khu_vuc">
    <k-col key="id" label="Khu vực"></k-col>
    <k-col key="ty_le" label="Sẵn sàng" num unit="%" decimals="2"></k-col>
    <k-col key="so_xe_san_sang" label="Xe" text="{so_xe_san_sang}/{tong_xe}"></k-col>
    <k-col key="id" label="Tình trạng" chips="KV01:bad,KV02:warn" names="KV01:Thấp nhất,KV02:Cần chú ý"></k-col>
  </k-table>
</k-cols>
<k-trend labels="dashboard.xu_huong.ngay" unit="%" decimals="1" height="300">
  <k-series name="Toàn đội" bind="dashboard.xu_huong.toan_doi"></k-series>
  <k-series name-bind="dashboard.xu_huong.khu_vuc.0.id" bind="dashboard.xu_huong.khu_vuc.0.values"></k-series>
  <k-series name-bind="dashboard.xu_huong.khu_vuc.1.id" bind="dashboard.xu_huong.khu_vuc.1.values"></k-series>
  <k-series name="Thiếu" bind="dashboard.xu_huong.khong_co"></k-series>
</k-trend>`;

/** Chạy bộ component thật (script cuối tài liệu thẻ) trên DOM của JSDOM: số tới qua `caiCard.onData` như trong khung. */
function mountKit(html: string, data?: CardData | null, lang = 'vi') {
  document.body.innerHTML = '';
  const host = document.createElement('div');
  host.innerHTML = html;
  document.body.appendChild(host);
  document.documentElement.lang = lang;
  const doc = buildCardDocument(html, 'n1', '--fg:#000', null, false, data, lang);
  const scripts = [...doc.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((match) => match[1]);
  const handlers: ((event: unknown) => void)[] = [];
  const parentWindow = { postMessage: vi.fn() };
  const fakeWindow: Record<string, unknown> = {
    addEventListener: (type: string, handler: (event: unknown) => void) => { if (type === 'message') handlers.push(handler); },
  };
  new Function('window', 'parent', scripts[0])(fakeWindow, parentWindow);              // window.caiCard
  new Function('window', 'document', scripts[scripts.length - 1])(fakeWindow, document); // bộ component
  const refresh = (values: Record<string, unknown>, asOf = '2026-10-14T07:00:00+00:00') =>
    handlers.forEach((handler) => handler({ source: parentWindow, data: { type: 'cai-card:data', nonce: 'n1', data: values, data_as_of: asOf, errors: [] } }));
  return { host, doc, refresh, scripts };
}
const KIT: CardData = { values: KIT_DATA, dataAsOf: KIT_DATA.dashboard.data_as_of, errors: [] };
const texts = (nodes: NodeListOf<Element>) => [...nodes].map((node) => node.textContent);

describe('HtmlCard — bộ component của thẻ (Spec 068 §8.0)', () => {
  it('nhúng CSS + script component vào mọi thẻ, script chạy sau nội dung thẻ và sau cầu nối', () => {
    const doc = buildCardDocument('<p>x</p>', 'abc', '--fg:#000');
    expect(doc).toContain('k-stats,k-bars,k-breakdown,k-trend,k-table,k-section,k-cols{display:block');
    expect(doc.lastIndexOf('<script>')).toBeGreaterThan(doc.indexOf('cai-card:height'));
    const { container } = render(<HtmlCard html="<p>x</p>" title="T" />);
    expect(container.querySelector('iframe')!.getAttribute('srcdoc')).toContain('window.caiCard');
  });

  it('k-stats: số theo bind, đơn vị, "of", so sánh ▲/▼ theo better, mẫu sub, giá trị gõ tay; định dạng vi-VN', () => {
    const { host } = mountKit(KIT_HTML, KIT);
    const stats = [...host.querySelectorAll('.kc-stat')];
    expect(stats).toHaveLength(4);
    expect(stats[0].querySelector('.kc-label')!.textContent).toBe('Tỷ lệ sẵn sàng');
    expect(stats[0].querySelector('.kc-value')!.textContent).toBe('75,0%');
    expect(stats[0].querySelector('.kc-delta b')!.textContent).toBe('▼ 10,0 điểm %');
    expect(stats[0].querySelector('.kc-delta b')!.className).toBe('bad');                  // giảm mà better=up
    expect(stats[0].querySelector('.kc-delta span')!.textContent).toBe('so với hôm qua');
    expect(stats[0].querySelector('.kc-sub')!.textContent).toBe('300/400 xe');
    expect(stats[1].querySelector('.kc-value')!.textContent).toBe('300/400 xe');            // số + "/tổng đơn vị"
    expect(stats[1].querySelector('.kc-delta span')!.textContent).toBe('so với trước');      // không khai compare-label
    expect(stats[2].querySelector('.kc-delta b')!.className).toBe('bad');                  // chờ sạc tăng 18 → 25, better=down
    expect(stats[2].querySelector('.kc-delta b')!.textContent).toBe('▲ 7 xe');
    expect(stats[3].querySelector('.kc-value')!.textContent).toBe('42xe');                  // value gõ tay, không có nguồn
    expect(stats[3].querySelector('.kc-delta')).toBeNull();
  });

  it('chỉ dòng ▲/▼ có màu theo nghĩa; số giữ màu chữ; không khai better thì chênh lệch trung tính', () => {
    const { host } = mountKit(`<k-stats>
      <k-stat label="A" bind="a" compare="b" better="up"></k-stat><k-stat label="B" bind="a" compare="b" better="down"></k-stat>
      <k-stat label="C" bind="a" compare="b"></k-stat><k-stat label="D" bind="a" compare="a" better="up"></k-stat></k-stats>`,
    { values: { a: 10, b: 8 }, dataAsOf: null, errors: [] });
    expect(texts(host.querySelectorAll('.kc-delta b'))).toEqual(['▲ 2', '▲ 2', '▲ 2', '= 0']);
    expect([...host.querySelectorAll('.kc-delta b')].map((node) => node.className)).toEqual(['good', 'bad', 'flat', 'flat']);
    expect(host.querySelector('.kc-value')!.className).toBe('kc-value');                   // số không mang class màu
  });

  it('k-bars: sắp giảm dần, đánh dấu flag=min bằng màu nghĩa, tối đa 8 thanh, chữ lấy theo text (không HTML)', () => {
    const { host } = mountKit(KIT_HTML, KIT);
    const bars = [...host.querySelectorAll('.kc-bar')];
    expect(bars.map((bar) => bar.querySelector('.lab')!.textContent)).toEqual(['KV03', 'KV02', 'KV01']);
    expect(bars.map((bar) => bar.querySelector('.num b')!.textContent)).toEqual(['76,50%', '75,76%', '73,53%']);
    expect(bars.map((bar) => bar.classList.contains('flag'))).toEqual([false, false, true]);
    expect(bars[0].querySelector('.num small')!.textContent).toBe('100/132 xe');
    expect(bars[2].querySelector('.trk i')!.getAttribute('style')).toBe('--v:73.5%');      // max=100 → 73,53 % bề ngang
    const many = { values: { rows: Array.from({ length: 12 }, (_, index) => ({ n: `Mục ${index}`, v: index + 1 })) }, dataAsOf: null, errors: [] };
    expect(mountKit('<k-bars bind="rows" label="n" value="v"></k-bars>', many).host.querySelectorAll('.kc-bar')).toHaveLength(8);
    const evil = { values: { rows: [{ n: '<img src=x onerror=alert(1)>', v: 3 }] }, dataAsOf: null, errors: [] };
    const evilHost = mountKit('<k-bars bind="rows" label="n" value="v"></k-bars>', evil).host;
    expect(evilHost.querySelector('img')).toBeNull();
    expect(evilHost.querySelector('.lab')!.textContent).toBe('<img src=x onerror=alert(1)>');
  });

  it('k-breakdown: các phần của một tổng, % tự tính, tối đa 6 phần', () => {
    const { host } = mountKit(KIT_HTML, KIT);
    const items = [...host.querySelectorAll('.kc-break li')];
    expect(items.map((item) => item.querySelector('.lab')!.textContent)).toEqual(['Sửa chữa', 'Chờ sạc', 'Khóa pháp lý']);
    expect(items.map((item) => item.querySelector('b')!.textContent)).toEqual(['65 xe', '25 xe', '10 xe']);
    expect(items.map((item) => item.querySelector('.pct')!.textContent)).toEqual(['65%', '25%', '10%']);
    expect(host.querySelectorAll('.kc-stack i')).toHaveLength(3);
    const many = { values: { rows: Array.from({ length: 9 }, (_, index) => ({ n: `P${index}`, v: index + 1 })) }, dataAsOf: null, errors: [] };
    expect(mountKit('<k-breakdown bind="rows" label="n" value="v"></k-breakdown>', many).host.querySelectorAll('.kc-break li')).toHaveLength(6);
  });

  it('k-trend: đường theo bind, tên chuỗi theo name-bind, bỏ chuỗi thiếu số liệu, chú giải có giá trị cuối, nhãn trục', () => {
    const { host } = mountKit(KIT_HTML, KIT);
    const svg = host.querySelector('.kc-trend svg')!;
    expect(svg.getAttribute('height')).toBe('300');                                         // height="300"
    expect(svg.querySelectorAll('path[stroke-width="2.5"]')).toHaveLength(1);                // chuỗi chính
    expect(svg.querySelectorAll('path[stroke-width="1.75"]')).toHaveLength(2);               // hai chuỗi phụ; chuỗi "Thiếu" bỏ
    expect([...svg.querySelectorAll('text.axis')].map((node) => node.textContent)).toEqual(
      expect.arrayContaining(['23/09', '29/09', '70', '90']));
    expect(svg.querySelector('text.end')!.textContent).toBe('75,0%');                         // nhãn cuối của chuỗi chính
    const legend = [...host.querySelectorAll('.kc-legend span')].map((node) => node.textContent);
    expect(legend).toEqual(['Toàn đội 75,0%', 'KV01 73,5%', 'KV02 75,8%']);
    // Khung hẹp (JSDOM không dàn trang nên rộng mặc định 340px): nhãn trục x thưa dần, nhãn đầu và cuối luôn hiện, không chồng nhau.
    const axis = [...svg.querySelectorAll('text.axis')].map((node) => node.textContent).filter((text) => /\d\d\/\d\d/.test(text ?? ''));
    expect(axis).toEqual(['23/09', '25/09', '27/09', '29/09']);
    const noData = mountKit('<k-trend labels="x" ><k-series name="A" bind="y"></k-series></k-trend>', KIT).host;
    expect(noData.querySelector('.kc-empty')!.textContent).toBe('Chưa có số liệu');
  });

  it('k-table: cột theo k-col, số định dạng + đơn vị, mẫu text theo dòng, chip trạng thái, tối đa 6 dòng / 5 cột', () => {
    const { host } = mountKit(KIT_HTML, KIT);
    expect(texts(host.querySelectorAll('.kc-table th'))).toEqual(['Khu vực', 'Sẵn sàng', 'Xe', 'Tình trạng']);
    const rows = [...host.querySelectorAll('.kc-table tbody tr')];
    expect(rows).toHaveLength(3);
    expect(texts(rows[0].querySelectorAll('td'))).toEqual(['KV01', '73,53%', '100/136', 'Thấp nhất']);  // names: chữ hiện thay mã
    expect(texts(rows[2].querySelectorAll('td'))[3]).toBe('KV03');                            // không có trong names: giá trị thô
    expect(rows[0].querySelector('.kc-chip')!.className).toBe('kc-chip bad');
    expect(rows[1].querySelector('.kc-chip')!.className).toBe('kc-chip warn');
    expect(rows[2].querySelector('.kc-chip')!.className).toBe('kc-chip');                    // không có trong bảng chip: trung tính
    const wide = { values: { rows: Array.from({ length: 9 }, (_, index) => ({ a: index, b: 1, c: 2, d: 3, e: 4, f: 5 })) }, dataAsOf: null, errors: [] };
    const html = `<k-table bind="rows">${['a', 'b', 'c', 'd', 'e', 'f'].map((key) => `<k-col key="${key}" label="${key}"></k-col>`).join('')}</k-table>`;
    const big = mountKit(html, wide).host;
    expect(big.querySelectorAll('tbody tr')).toHaveLength(6);
    expect(big.querySelectorAll('th')).toHaveLength(5);
  });

  it('k-section thêm tiêu đề; k-cols là lưới hai cột tự xuống dòng (CSS)', () => {
    const { host, doc } = mountKit(KIT_HTML, KIT);
    expect(host.querySelector('k-section > .kc-title')!.textContent).toBe('Chỉ số');
    expect(host.querySelector('k-section')!.hasAttribute('title')).toBe(false);          // không thành tooltip của trình duyệt
    expect(host.querySelector('k-trend')!.hasAttribute('title')).toBe(false);
    expect(doc).toContain('k-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr))');
  });

  it('Làm mới (cai-card:data) vẽ lại số trong chính các phần tử đó: không dựng lại cấu trúc, ô đổi số nháy sáng', () => {
    const { host, refresh } = mountKit(KIT_HTML, KIT);
    const stats = host.querySelector('k-stats')!;
    const bars = host.querySelector('k-bars')!;
    const next = structuredClone(KIT_DATA);
    next.dashboard.moc.ty_le_san_sang = 80;
    next.dashboard.moc.so_xe_san_sang = 320;
    next.dashboard.khu_vuc[0].ty_le = 90;
    next.dashboard.xu_huong.toan_doi[6] = 80;
    refresh(next);
    expect(host.querySelector('k-stats')).toBe(stats);                                      // cùng phần tử, không thay thế
    expect(host.querySelector('k-bars')).toBe(bars);
    expect(host.querySelector('.kc-value')!.textContent).toBe('80,0%');
    expect(host.querySelector('.kc-delta b')!.textContent).toBe('▼ 5,0 điểm %');
    expect(host.querySelector('.kc-sub')!.textContent).toBe('320/400 xe');
    expect(texts(host.querySelectorAll('.kc-bar .lab'))).toEqual(['KV01', 'KV03', 'KV02']);  // sắp lại theo số mới
    expect(host.querySelector('.kc-trend text.end')!.textContent).toBe('80,0%');
    expect(host.querySelector('.kc-value')!.classList.contains('kc-flash')).toBe(true);
    expect([...host.querySelectorAll('.kc-stat')][2].querySelector('.kc-value')!.classList.contains('kc-flash')).toBe(false);  // chờ sạc không đổi
    expect(host.querySelectorAll('k-stat, k-col, k-series')).toHaveLength(0);                // cấu hình đã đọc, không vẽ lại từ nó
  });

  it('thẻ chưa có số liệu: số "—", danh sách báo chưa có số liệu; có số tới sau thì vẽ', () => {
    const { host, refresh } = mountKit(KIT_HTML, null);
    expect(host.querySelector('.kc-value')!.textContent).toBe('—%');
    expect(host.querySelector('.kc-delta')).toBeNull();
    expect(texts(host.querySelectorAll('.kc-empty'))).toEqual(['Chưa có số liệu', 'Chưa có số liệu', 'Chưa có số liệu', 'Chưa có số liệu']);
    refresh(KIT_DATA);
    expect(host.querySelector('.kc-value')!.textContent).toBe('75,0%');
    expect(host.querySelectorAll('.kc-empty')).toHaveLength(0);
  });

  it('en: chữ cố định của component theo ngôn ngữ giao diện; định dạng số vẫn vi-VN', () => {
    const { host } = mountKit('<k-stats><k-stat label="A" bind="a" compare="b" unit="%" decimals="1"></k-stat></k-stats><k-bars bind="x" label="l" value="v"></k-bars>',
      { values: { a: 75, b: 85 }, dataAsOf: null, errors: [] }, 'en');
    expect(host.querySelector('.kc-delta b')!.textContent).toBe('▼ 10,0 pts');
    expect(host.querySelector('.kc-delta span')!.textContent).toBe('vs previous');
    expect(host.querySelector('.kc-empty')!.textContent).toBe('No data yet');
  });

  it('chỉ dựng bằng DOM API: số liệu có thẻ HTML/script không thành phần tử; bind không đi vào prototype', () => {
    const data = { values: { a: '<script>alert(1)</script>', rows: [{ n: '<b>x</b>', v: 1 }] }, dataAsOf: null, errors: [] };
    const { host } = mountKit(`<k-stats><k-stat label="<i>L</i>" bind="a"></k-stat><k-stat label="P" bind="constructor"></k-stat>
      <k-stat label="Q" bind="rows.0.__proto__"></k-stat></k-stats>`, data);
    expect(host.querySelector('script, i, b')).toBeNull();
    expect(texts(host.querySelectorAll('.kc-value'))).toEqual(['<script>alert(1)</script>', '—', '—']);
    expect(host.querySelector('.kc-label')!.textContent).toBe('<i>L</i>');
  });

  it('theme: component chỉ dùng token (var(--…)), không có màu cứng; token chuỗi biểu đồ đi theo theme', () => {
    const doc = buildCardDocument('<k-trend></k-trend>', 'abc', '--fg:#000');
    const css = /<style>([\s\S]*?)<\/style>/g;
    const kit = [...doc.matchAll(css)].map((match) => match[1]).join('\n');
    const kitOnly = kit.slice(kit.indexOf('k-stats,k-bars'));
    expect(kitOnly).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|oklch\((?!\))[0-9.]/);
    expect(kitOnly).toMatch(/var\(--green\)/);
    expect(kitOnly).toMatch(/var\(--c2\)|var\(--red\)/);
    const { container } = render(<HtmlCard html="<k-trend></k-trend>" title="T" />);
    const srcdoc = container.querySelector('iframe')!.getAttribute('srcdoc')!;
    for (const token of ['--c2:', '--c3:', '--c4:', '--card:', '--amber-soft:', '--green:', '--red:']) expect(srcdoc).toContain(token);
  });

  it('thẻ HTML cũ dùng class k-* vẫn đủ CSS cũ, và component không đổi nghĩa class cũ', () => {
    const doc = buildCardDocument('<div class="k-grid"><div class="k-stat"><div class="k-label">A</div><div class="k-value">1</div></div></div>', 'abc', '--fg:#000');
    for (const rule of ['.k-stat{background:var(--surface);border-radius:10px;padding:10px 12px;min-width:0}', '.k-value{font-size:20px', '.k-bars{display:flex',
      '.k-table{width:100%', '.k-note{border-radius:10px', '.k-chip{display:inline-flex']) expect(doc).toContain(rule);
    expect(cardKitCss).not.toMatch(/\.k-(stat|label|value|bar|bars|table|title|chip|note|grid|card)\b/);   // component dùng tiền tố kc-
    const { host } = mountKit('<div class="k-grid"><div class="k-stat"><div class="k-label">A</div><div class="k-value">1</div></div></div>', null);
    expect(host.innerHTML).toBe('<div class="k-grid"><div class="k-stat"><div class="k-label">A</div><div class="k-value">1</div></div></div>');
  });

  it('script component không có lệnh gọi tool/API hay kết nối: chỉ đọc caiCard.data', () => {
    const { scripts } = mountKit('<p>x</p>', null);
    const code = scripts[scripts.length - 1];
    expect(code).not.toMatch(/\bfetch\b|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts|callTool|localStorage|sessionStorage|postMessage|innerHTML|eval\(|new Function/);
    expect(code).toContain('caiCard');
  });
});
