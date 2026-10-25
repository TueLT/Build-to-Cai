// Chạy nhiều lần Playwright cùng lúc, mỗi lần trên một stack E2E riêng: DB `cai_s<n>_e2e` (n là chỗ chạy, 1…số stack),
// khối cổng riêng (API, web, các server fake, site fixture máy tính agent), thư mục trạng thái `<out>/stack-<job>` (log
// backend, khóa phiên, kho file) và cache Vite `.local/e2e-pool/vite-s<n>`. Mỗi lần chạy vẫn như `npm run test:e2e` một
// mình: một worker Playwright, DB dựng lại từ đầu, backend và web do `webServer` của config tự bật rồi tắt. Dùng bởi
// tools/e2e/journeys.mjs và tools/e2e/all.mjs.
//
// Số stack chạy cùng lúc (`--jobs`): mặc định theo số CPU (một stack ăn chừng 3 luồng CPU khi chạy test), tối đa 4;
// `--jobs 1` chạy lần lượt như trước. Postgres dùng chung (compose local), mỗi stack một database.
import { spawn } from 'node:child_process';
import { createWriteStream, existsSync, mkdirSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { createServer } from 'node:net';
import { availableParallelism } from 'node:os';
import { dirname, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const PLAYWRIGHT_CLI = resolve(repoRoot, 'node_modules', '@playwright', 'test', 'cli.js');
const DEFAULT_DATABASE_URL = 'postgresql://cai:cai-local-only@127.0.0.1:5433/cai_e2e';
// Biến cổng mà start-backend.mjs, playwright.config.ts và spec đọc; mỗi stack một khối liên tiếp theo thứ tự này.
const PORT_ENVS = ['CAI_E2E_API_PORT', 'CAI_E2E_WEB_PORT', 'CAI_E2E_MCP_PORT', 'CAI_E2E_GOOGLE_PORT', 'CAI_E2E_SIGNIN_PORT',
  'CAI_E2E_META_PORT', 'CAI_E2E_WEB_MCP_PORT', 'CAI_E2E_TIKTOK_PORT', 'CAI_E2E_GOOGLE_MARKETING_PORT',
  'CAI_E2E_PROVIDER_PORT', 'CAI_E2E_COMPUTER_SITE_PORT'];
// Khối cổng bắt đầu từ 21000, cách nhau 20; tránh dải cổng động (49152+) và cổng mặc định của dev/E2E thường.
const PORT_BASE = 21000;
const PORT_STEP = 20;
const MAX_JOBS = 4;

/** Số stack mặc định: một stack mỗi 3 luồng CPU, từ 1 tới 4. */
export function defaultJobs() {
  return Math.max(1, Math.min(MAX_JOBS, Math.floor(availableParallelism() / 3)));
}

function portFree(port) {
  return new Promise((done) => {
    const server = createServer();
    server.once('error', () => done(false));
    server.listen({ port, host: '127.0.0.1', exclusive: true }, () => server.close(() => done(true)));
  });
}

const taken = new Set();
/** Khối cổng còn trống (kiểm từng cổng, bỏ khối đang dùng bởi stack khác của lần chạy này). */
async function allocatePorts() {
  for (let base = PORT_BASE; base < PORT_BASE + PORT_STEP * 200; base += PORT_STEP) {
    if (taken.has(base)) continue;
    // Giữ khối trước khi kiểm (stack khác đang tìm cùng lúc không lấy trùng), cổng bận thì trả lại.
    taken.add(base);
    const ports = PORT_ENVS.map((_, index) => base + index);
    if ((await Promise.all(ports.map(portFree))).every(Boolean)) {
      return { base, env: Object.fromEntries(PORT_ENVS.map((name, index) => [name, String(ports[index])])) };
    }
    taken.delete(base);
  }
  throw new Error('Không tìm được khối cổng trống cho stack E2E');
}

function stackEnv(slot, job, out) {
  const url = new URL(process.env.CAI_E2E_DATABASE_URL ?? DEFAULT_DATABASE_URL);
  url.pathname = `/cai_s${slot}_e2e`;
  return {
    CAI_E2E_DATABASE_URL: url.toString(),
    CAI_E2E_STATE_DIR: resolve(out, `stack-${job.name}`),
    CAI_VITE_CACHE_DIR: resolve(repoRoot, '.local', 'e2e-pool', `vite-s${slot}`),
  };
}

// URL loopback có cổng viết cứng trong spec (`'http://127.0.0.1:8000…'`): trên stack của pool, cổng đó không phải của
// stack, có thể là app dev local (DB của bạn). Spec phải đọc cổng từ biến CAI_E2E_*_PORT.
const FIXED_PORT = /(https?:\/\/|['"`])(127\.0\.0\.1|localhost):\d/;

/** Dừng trước khi chạy nếu spec nào trong tests/e2e còn URL loopback có cổng viết cứng. */
function assertNoFixedPorts() {
  const found = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = resolve(dir, entry.name);
      if (entry.isDirectory()) walk(path);
      else if (entry.name.endsWith('.ts')) {
        readFileSync(path, 'utf8').split('\n').forEach((line, index) => {
          if (FIXED_PORT.test(line)) found.push(`${relative(repoRoot, path)}:${index + 1}`);
        });
      }
    }
  };
  walk(resolve(repoRoot, 'tests', 'e2e'));
  if (found.length) {
    throw new Error(`Spec có cổng viết cứng, đổi sang biến CAI_E2E_*_PORT (tools/e2e/pool.mjs): ${found.join(', ')}`);
  }
}

/** Số test theo kết quả trong report JSON của Playwright, cùng danh sách test hỏng (file:dòng tên test). */
export function readReport(report) {
  if (!existsSync(report)) return null;
  const data = JSON.parse(readFileSync(report, 'utf8'));
  const failed = [];
  // Suite cấp trên cùng là file; suite con là `describe`.
  const walk = (suite, titles) => {
    for (const spec of suite.specs ?? []) {
      for (const item of spec.tests ?? []) {
        if (item.status === 'unexpected') failed.push(`${spec.file}:${spec.line} ${[...titles, spec.title].join(' › ')}`);
      }
    }
    for (const child of suite.suites ?? []) walk(child, [...titles, child.title]);
  };
  for (const suite of data.suites ?? []) walk(suite, []);
  const { stats } = data;
  return { passed: stats.expected, flaky: stats.flaky, failed: stats.unexpected, skipped: stats.skipped, failedTests: failed };
}

function runJob(job, slot, ports, out) {
  const env = { ...process.env, ...ports.env, ...stackEnv(slot, job, out), PLAYWRIGHT_JSON_OUTPUT_NAME: job.report };
  // Mỗi lần chạy một thư mục kết quả (trace, ảnh lỗi), vì Playwright xóa thư mục kết quả của nó lúc bắt đầu.
  const args = [PLAYWRIGHT_CLI, 'test', ...job.args, `--output=${resolve(out, `results-${job.name}`)}`,
    '--reporter=list,json'];
  const logPath = resolve(out, `${job.name}.log`);
  const log = createWriteStream(logPath, { flags: 'w' });
  const started = Date.now();
  console.log(`[${job.name}] bắt đầu (stack s${slot}, cổng ${ports.base}–${ports.base + PORT_ENVS.length - 1}, log ${relative(repoRoot, logPath)})`);
  return new Promise((done) => {
    const child = spawn(process.execPath, args, { cwd: repoRoot, env, stdio: ['ignore', 'pipe', 'pipe'] });
    const relay = (stream) => {
      let buffer = '';
      stream.setEncoding('utf8');
      stream.on('data', (chunk) => {
        log.write(chunk);
        buffer += chunk;
        const lines = buffer.split(/\r?\n/);
        buffer = lines.pop() ?? '';
        for (const line of lines) if (line.trim()) console.log(`[${job.name}] ${line}`);
      });
    };
    relay(child.stdout);
    relay(child.stderr);
    child.on('exit', (code, signal) => {
      log.end();
      const seconds = Math.round((Date.now() - started) / 1000);
      console.log(`[${job.name}] xong sau ${seconds} s (exit ${code ?? signal})`);
      done({ name: job.name, status: code ?? 1, seconds, report: readReport(job.report) });
    });
  });
}

/**
 * Chạy các job (`{ name, args, report }`: tham số Playwright và đường dẫn report JSON), tối đa `jobs` job cùng lúc, theo
 * thứ tự trong danh sách (đặt job dài trước). Trả kết quả theo thứ tự của danh sách.
 */
export async function runPool(list, { jobs, out }) {
  assertNoFixedPorts();
  mkdirSync(out, { recursive: true });
  for (const job of list) rmSync(job.report, { force: true });
  const results = new Array(list.length);
  let next = 0;
  const worker = async (slot) => {
    while (next < list.length) {
      const index = next++;
      const ports = await allocatePorts();
      try {
        results[index] = await runJob(list[index], slot, ports, out);
      } finally {
        taken.delete(ports.base);
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(jobs, list.length) }, (_, index) => worker(index + 1)));
  return results;
}

/**
 * Bảng kết quả theo job và exit code chung: 0 khi mọi job thoát 0 và có report (Playwright thoát khác 0 cả khi stack
 * không dựng được hay không tìm thấy test, lúc đó report rỗng).
 */
export function summarize(title, results, started) {
  console.log(`\n${title}:`);
  for (const row of results) {
    const report = row.report;
    const ran = report && report.passed + report.failed + report.flaky + report.skipped > 0;
    console.log(ran
      ? `  ${row.name}: ${report.passed} pass, ${report.failed} hỏng, ${report.flaky} flaky, ${report.skipped} bỏ qua (${row.seconds} s)${
        row.status !== 0 && report.failed === 0 ? `, exit ${row.status}` : ''}`
      : `  ${row.name}: không chạy được (exit ${row.status}, ${row.seconds} s; xem log của job)`);
    for (const test of report?.failedTests ?? []) console.log(`      hỏng: ${test}`);
  }
  console.log(`Tổng thời gian: ${Math.round((Date.now() - started) / 1000)} s`);
  return results.every((row) => row.status === 0 && row.report && row.report.failed === 0) ? 0 : 1;
}

export function parseJobs(value) {
  const jobs = Number(value);
  if (!Number.isInteger(jobs) || jobs < 1) throw new Error(`--jobs phải là số nguyên ≥ 1 (đang là ${value})`);
  return jobs;
}
