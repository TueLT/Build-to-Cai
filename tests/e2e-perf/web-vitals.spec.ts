import { expect, test, type APIRequestContext, type Browser, type Page } from '@playwright/test';
import { readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { gzipSync } from 'node:zlib';
import { signIn } from '../e2e/support/ux';

/**
 * Tốc độ (Spec 140 D16, check E5) trên bản build production (playwright.perf.config.ts):
 * - ngân sách JS: bundle đầu (entry + modulepreload của index.html) ≤ 300 KB gzip, mỗi chunk tải muộn ≤ 120 KB gzip;
 * - Core Web Vitals "good" ở p75 (web.dev): LCP ≤ 2,5 s, INP ≤ 200 ms, CLS ≤ 0,1, đo bằng `web-vitals` với CPU chậm theo
 *   máy (xem `cpuSlowdown`) và cache tắt, mỗi trang của hành trình mở `CAI_PERF_RUNS` lần (mặc định 5).
 */
const repoRoot = resolve(__dirname, '..', '..');
const DIST = resolve(repoRoot, 'apps', 'web', 'dist');
const KB = 1024;
const INITIAL_BUDGET = 300 * KB;
const CHUNK_BUDGET = 120 * KB;
const GOOD = { lcp: 2500, inp: 200, cls: 0.1 };
const RUNS = Number(process.env.CAI_PERF_RUNS ?? 5);
/**
 * CPU chậm theo máy chạy test, như hướng dẫn hiệu chỉnh của Lighthouse (docs/throttling.md): hệ số = BenchmarkIndex của
 * máy / BenchmarkIndex của thiết bị đích (điện thoại tầm trung). Desktop mạnh (BenchmarkIndex 1500–2000, vd. container
 * cloud ~1900) ra ~4×, đúng mặc định 4× của Lighthouse; laptop yếu hơn ra hệ số nhỏ hơn, để máy nào cũng giả lập cùng một
 * điện thoại thay vì một điện thoại chậm hơn trên máy chậm hơn. Tối đa 4× như bảng của Lighthouse (desktop mạnh nhất là
 * 4×): BenchmarkIndex cao hơn chưa chắc trang chạy nhanh hơn (laptop Windows của owner 2921 nhưng đo chậm hơn cloud ~1950).
 * `CAI_PERF_CPU_SLOWDOWN` ghi đè (vd. 4 để so với số cũ).
 */
const TARGET_BENCHMARK_INDEX = 475;
const MAX_CPU_SLOWDOWN = 4;
const API = 'http://127.0.0.1:8000/api/v1';
const MANAGER = 'user-sample-manager';
const WEB_VITALS = readFileSync(resolve(repoRoot, 'node_modules', 'web-vitals', 'dist', 'web-vitals.iife.js'), 'utf8');

/** Vì sao LCP muộn (in khi một trang vượt ngưỡng): phần tử LCP, GET API bắt đầu trước LCP (bắt đầu–xong, ms từ lúc mở trang),
 *  tổng khung hình dài (long animation frame) trước LCP, và từng khung đó: bắt đầu+dài, phần vẽ (style/layout/paint), các
 *  script dài nhất (ai gọi → file, ms; `MessagePort.onmessage` là một lượt render của React). */
type Trace = { element: string | null; domInteractive: number; longFramesMs: number; api: string[]; frames: string[] };
type Sample = { lcp: number | null; inp: number | null; cls: number | null; trace?: Trace };
/** sessionStorage + localStorage của một phiên đã đăng nhập (phiên người mẫu nằm ở sessionStorage, Playwright không lưu). */
type Storage = { session: Record<string, string>; local: Record<string, string> };

const gzip = (file: string) => gzipSync(readFileSync(resolve(DIST, file))).length;

test('ngân sách JS: bundle đầu ≤ 300 KB gzip, mỗi chunk tải muộn ≤ 120 KB gzip @goal:E5', () => {
  const html = readFileSync(resolve(DIST, 'index.html'), 'utf8');
  const initial = [...new Set([...html.matchAll(/(?:src|href)="\/(assets\/[^"]+\.js)"/g)].map((match) => match[1]))];
  expect(initial.length).toBeGreaterThan(0);
  const initialBytes = initial.reduce((sum, file) => sum + gzip(file), 0);
  const lazy = readdirSync(resolve(DIST, 'assets')).filter((name) => name.endsWith('.js'))
    .map((name) => `assets/${name}`).filter((file) => !initial.includes(file))
    .map((file) => ({ file, bytes: gzip(file) })).sort((a, b) => b.bytes - a.bytes);
  const report = { initial_kb: +(initialBytes / KB).toFixed(1), initial_files: initial.length,
    largest_lazy: lazy.slice(0, 5).map(({ file, bytes }) => `${file} ${(bytes / KB).toFixed(1)} KB`) };
  console.log(`E5 bundle: ${JSON.stringify(report)}`);
  test.info().annotations.push({ type: 'bundle', description: JSON.stringify(report) });
  expect(initialBytes, `bundle đầu ${report.initial_kb} KB gzip`).toBeLessThanOrEqual(INITIAL_BUDGET);
  expect(lazy.filter(({ bytes }) => bytes > CHUNK_BUDGET), 'chunk tải muộn vượt 120 KB gzip').toEqual([]);
});

/** BenchmarkIndex của Lighthouse (`computeBenchmarkIndex`, core/lib/page-functions.js, Apache-2.0): trung bình của một vòng
 *  tạo chuỗi (có GC) và một vòng chép mảng (không GC), mỗi vòng 500 ms, số lần mỗi giây chia 10. */
function benchmarkIndex(): number {
  function benchmarkIndexGC() {
    const start = Date.now();
    let iterations = 0;
    while (Date.now() - start < 500) {
      let s = '';
      for (let j = 0; j < 10000; j++) s += 'a';
      if (s.length === 1) throw new Error('will never happen, but prevents compiler optimizations');
      iterations++;
    }
    return Math.round(iterations / 10 / ((Date.now() - start) / 1000));
  }
  function benchmarkIndexNoGC() {
    const arrA: number[] = [];
    const arrB: number[] = [];
    for (let i = 0; i < 100000; i++) arrA[i] = arrB[i] = i;
    const start = Date.now();
    let iterations = 0;
    while (iterations % 10 !== 0 || Date.now() - start < 500) {
      const src = iterations % 2 === 0 ? arrA : arrB;
      const tgt = iterations % 2 === 0 ? arrB : arrA;
      for (let j = 0; j < src.length; j++) tgt[j] = src[j];
      iterations++;
    }
    return Math.round(iterations / 10 / ((Date.now() - start) / 1000));
  }
  return (benchmarkIndexGC() + benchmarkIndexNoGC()) / 2;
}

/** Hệ số CPU chậm của lần chạy: trung vị BenchmarkIndex của ba lần đo trên trình duyệt không bị làm chậm. */
async function cpuSlowdown(browser: Browser): Promise<{ rate: number; benchmarkIndex: number | null }> {
  const forced = Number(process.env.CAI_PERF_CPU_SLOWDOWN);
  if (forced > 0) return { rate: forced, benchmarkIndex: null };
  const page = await browser.newPage();
  const values: number[] = [];
  for (let run = 0; run < 3; run += 1) values.push(await page.evaluate(benchmarkIndex));
  await page.close();
  const index = values.sort((a, b) => a - b)[1];
  const rate = Math.min(MAX_CPU_SLOWDOWN, Math.max(1, Math.round((index / TARGET_BENCHMARK_INDEX) * 10) / 10));
  return { rate, benchmarkIndex: index };
}

/** Trang mới: CPU chậm `rate` lần, cache tắt, `web-vitals` ghi mọi thay đổi vào `window.__vitals`. */
async function measuredPage(browser: Browser, rate: number, storage?: Storage) {
  const context = await browser.newContext();
  const page = await context.newPage();
  if (storage) {
    await page.addInitScript((saved: Storage) => {
      for (const [key, value] of Object.entries(saved.session)) window.sessionStorage.setItem(key, value);
      for (const [key, value] of Object.entries(saved.local)) window.localStorage.setItem(key, value);
    }, storage);
  }
  const cdp = await context.newCDPSession(page);
  await cdp.send('Emulation.setCPUThrottlingRate', { rate });
  await cdp.send('Network.enable');
  await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  await page.addInitScript(`${WEB_VITALS}
    window.__vitals = { lcp: null, inp: null, cls: null };
    const opts = { reportAllChanges: true };
    webVitals.onLCP((m) => { window.__vitals.lcp = m.value; }, opts);
    webVitals.onCLS((m) => { window.__vitals.cls = m.value; }, opts);
    webVitals.onINP((m) => { window.__vitals.inp = m.value; }, { ...opts, durationThreshold: 16 });
    window.__lcpElement = null;
    window.__frames = [];
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        const element = entry.element;
        const scope = element && element.closest('[data-testid]');
        window.__lcpElement = element ? element.tagName.toLowerCase() + (scope ? ' in ' + scope.getAttribute('data-testid') : '')
          + ' "' + (element.textContent || '').trim().slice(0, 40) + '"' : null;
      }
    }).observe({ type: 'largest-contentful-paint', buffered: true });
    try {
      new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) {
          const scripts = (entry.scripts || []).filter((script) => script.duration >= 20)
            .sort((a, b) => b.duration - a.duration).slice(0, 3)
            .map((script) => script.invokerType + ' ' + String(script.invoker).split('/assets/').pop().slice(0, 50)
              + ' → ' + String(script.sourceURL).split('/').pop() + ' ' + Math.round(script.duration) + ' ms'
              + (script.forcedStyleAndLayoutDuration >= 10 ? ' (layout ' + Math.round(script.forcedStyleAndLayoutDuration) + ')' : ''));
          const render = entry.renderStart ? entry.startTime + entry.duration - entry.renderStart : 0;
          window.__frames.push([entry.startTime, entry.duration, Math.round(render), scripts]);
        }
      }).observe({ type: 'long-animation-frame', buffered: true });
    } catch {}`);
  return { context, page };
}

/** Số đo của lần mở trang, kèm `Trace` của LCP. */
async function sample(page: Page): Promise<Sample> {
  return page.evaluate(() => {
    const saved = window as unknown as { __vitals: Sample; __lcpElement: string | null;
      __frames: [number, number, number, string[]][] };
    const at = saved.__vitals.lcp ?? 0;
    const navigation = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined;
    const api = (performance.getEntriesByType('resource') as PerformanceResourceTiming[])
      .filter((entry) => entry.name.includes('/api/') && entry.startTime < at)
      .map((entry) => {
        const url = new URL(entry.name);
        const path = `${url.pathname.replace('/api/v1', '')}${url.search}`.replace(/[a-z]+_[0-9a-f]{8,}/g, ':id');
        return `${Math.round(entry.startTime)}–${Math.round(entry.responseEnd)} ${path}`;
      });
    const before = saved.__frames.filter(([start]) => start < at);
    const longFramesMs = before.reduce((sum, [, duration]) => sum + duration, 0);
    const frames = before.map(([start, duration, render, scripts]) =>
      `${Math.round(start)}+${Math.round(duration)} (vẽ ${render})${scripts.length ? `: ${scripts.join('; ')}` : ''}`);
    return { ...saved.__vitals, trace: { element: saved.__lcpElement, domInteractive: Math.round(navigation?.domInteractive ?? 0),
      longFramesMs: Math.round(longFramesMs), api, frames } };
  });
}

/** Chờ vùng nội dung vẽ xong (không còn khung chờ của chunk hay dữ liệu), rồi một nhịp cho dịch chuyển muộn. */
async function settle(page: Page) {
  await expect(page.locator('main#main, main').first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId('page-fallback')).toHaveCount(0, { timeout: 30_000 });
  await page.waitForTimeout(1500);
}

/** Tương tác thường gặp để có INP: mở bảng lệnh (Ctrl+K), gõ, đóng (Escape). */
async function interactWithPalette(page: Page) {
  await page.keyboard.press('Control+k');
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.type('ta');
  await page.keyboard.press('Escape');
  await page.waitForTimeout(500);
}

const p75 = (values: number[]) => {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.max(0, Math.ceil(sorted.length * 0.75) - 1)];
};

/** p75 của từng chỉ số; INP không có giá trị = mọi tương tác dưới 16 ms (tốt), tính là 0. */
function summarize(samples: Sample[]) {
  return {
    lcp: p75(samples.map((sample) => sample.lcp ?? Number.POSITIVE_INFINITY)),
    inp: p75(samples.map((sample) => sample.inp ?? 0)),
    cls: p75(samples.map((sample) => sample.cls ?? 0)),
  };
}

/** `Trace` của lần mở có LCP đúng bằng p75. */
function traceAtP75(samples: Sample[]): Trace | undefined {
  const sorted = [...samples].sort((a, b) => (a.lcp ?? Number.POSITIVE_INFINITY) - (b.lcp ?? Number.POSITIVE_INFINITY));
  return sorted[Math.max(0, Math.ceil(sorted.length * 0.75) - 1)]?.trace;
}

async function seededConversation(request: APIRequestContext): Promise<string> {
  const headers = { 'X-Dev-User': MANAGER, 'Idempotency-Key': crypto.randomUUID() };
  const created = await request.post(`${API}/conversations`, { headers, data: { target_agent_id: 'sample-orchestrator' } });
  expect(created.status()).toBe(201);
  const conversationId = (await created.json()).conversation_id as string;
  const sent = await request.post(`${API}/conversations/${conversationId}/messages`, {
    headers: { ...headers, 'Idempotency-Key': crypto.randomUUID() },
    data: { text: 'phân tích đơn xuất trễ ở kho-a tuần này', target_agent_id: 'sample-orchestrator' },
  });
  expect(sent.status()).toBe(202);
  // Có câu trả lời của agent (model scripted) để trang hội thoại có nội dung thật.
  await expect.poll(async () => {
    const response = await request.get(`${API}/conversations/${conversationId}/messages`, { headers: { 'X-Dev-User': MANAGER } });
    return ((await response.json()).items as unknown[] | undefined ?? []).length;
  }, { timeout: 90_000 }).toBeGreaterThan(1);
  return conversationId;
}

test('Core Web Vitals "good" ở p75 trên các trang của hành trình, CPU chậm như điện thoại tầm trung @goal:E5',
  async ({ browser, request }) => {
  const cpu = await cpuSlowdown(browser);
  const results: Record<string, ReturnType<typeof summarize> & { runs: number }> = {};
  const traces: Record<string, Trace | undefined> = {};
  const record = (name: string, samples: Sample[]) => {
    results[name] = { ...summarize(samples), runs: samples.length };
    traces[name] = traceAtP75(samples);
  };

  // Màn đăng nhập: chưa có phiên.
  const login: Sample[] = [];
  for (let run = 0; run < RUNS; run += 1) {
    const { context, page } = await measuredPage(browser, cpu.rate);
    await page.goto('/login');
    await expect(page.getByRole('button', { name: 'Chọn người dùng mẫu' })).toBeVisible({ timeout: 30_000 });
    await page.waitForTimeout(1500);
    await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
    await page.keyboard.press('Escape');
    await page.waitForTimeout(500);
    login.push(await sample(page));
    await context.close();
  }
  record('/login', login);

  // Phiên của người quản lý mẫu, dùng lại cho mọi lần mở trang (như người đã đăng nhập mở lại app).
  const signedIn = await browser.newContext();
  const first = await signedIn.newPage();
  await signIn(first, MANAGER);
  const storage: Storage = await first.evaluate(() => ({
    session: Object.fromEntries(Object.entries(window.sessionStorage)),
    local: Object.fromEntries(Object.entries(window.localStorage)),
  }));
  await signedIn.close();
  const conversationId = await seededConversation(request);

  for (const path of ['/workspace', '/tasks', '/inbox', `/conversations/${conversationId}`, '/settings']) {
    const samples: Sample[] = [];
    for (let run = 0; run < RUNS; run += 1) {
      const { context, page } = await measuredPage(browser, cpu.rate, storage);
      await page.goto(path);
      await settle(page);
      await interactWithPalette(page);
      samples.push(await sample(page));
      await context.close();
    }
    record(path.startsWith('/conversations/') ? '/conversations/:id' : path, samples);
  }

  console.log(`E5 web vitals (p75, CPU ${cpu.rate}× theo BenchmarkIndex ${cpu.benchmarkIndex ?? 'không đo (ghi đè)'}, ${RUNS} `
    + `lần mỗi trang): ${JSON.stringify(results)}`);
  test.info().annotations.push({ type: 'web-vitals', description: JSON.stringify({ cpu, results }) });
  for (const [page, metrics] of Object.entries(results)) {
    if (metrics.lcp > GOOD.lcp) {
      console.log(`E5 LCP ${page} p75 ${metrics.lcp} ms, lần mở ở p75: ${JSON.stringify(traces[page])}`);
      test.info().annotations.push({ type: 'lcp-trace', description: JSON.stringify({ page, trace: traces[page] }) });
    }
    expect.soft(metrics.lcp, `${page} LCP p75`).toBeLessThanOrEqual(GOOD.lcp);
    // INP của màn đăng nhập chỉ ghi số, không chặn: tương tác đo được là bộ chọn người mẫu, chỉ có khi bật dev identity
    // (local/test/demo); production chỉ có nút Google (chuyển trang). Spec 140 §10.
    if (page !== '/login') expect.soft(metrics.inp, `${page} INP p75`).toBeLessThanOrEqual(GOOD.inp);
    expect.soft(metrics.cls, `${page} CLS p75`).toBeLessThanOrEqual(GOOD.cls);
  }
});
