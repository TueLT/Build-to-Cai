// Check E2 (plan production): chạy hành trình J1–J8 ở bốn project của playwright.journeys.config.ts (vi/en × desktop/
// điện thoại), mỗi project một lần Playwright riêng nên mỗi lần dựng DB E2E mới (hành trình ghi dữ liệu và kiểm số lần).
//
//   npm run test:e2e:journeys                                   # cả bốn project
//   npm run test:e2e:journeys -- --projects en-desktop,vi-phone # một số project
//   npm run test:e2e:journeys -- --out .local/goal tests/e2e/mcp-tool.spec.ts   # thư mục report; còn lại chuyển cho Playwright
//
// Report JSON của từng project: <out>/playwright-journeys-<project>.json (`npm run goal:check` đọc để chấm E2); trace và
// ảnh của test hỏng: <out>/results-<project>/.
// Exit 0 khi mọi project chạy được và không test nào hỏng.
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, rmSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const isWindows = process.platform === 'win32';
const PROJECTS = ['vi-desktop', 'en-desktop', 'vi-phone', 'en-phone'];

function parseArgs(argv) {
  const options = { projects: PROJECTS, out: resolve(repoRoot, '.local', 'journeys'), rest: [] };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--projects') options.projects = argv[++index].split(',').map((name) => name.trim()).filter(Boolean);
    else if (arg === '--out') options.out = resolve(argv[++index]);
    else options.rest.push(arg);
  }
  const unknown = options.projects.filter((name) => !PROJECTS.includes(name));
  if (unknown.length) throw new Error(`Project không có: ${unknown.join(', ')} (có: ${PROJECTS.join(', ')})`);
  return options;
}

/** Số test theo kết quả trong report JSON của Playwright. */
function counts(report) {
  const { stats } = JSON.parse(readFileSync(report, 'utf8'));
  return { passed: stats.expected + stats.flaky, failed: stats.unexpected, skipped: stats.skipped };
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  mkdirSync(options.out, { recursive: true });
  const npx = isWindows ? 'npx.cmd' : 'npx';
  const rows = [];
  for (const project of options.projects) {
    const report = resolve(options.out, `playwright-journeys-${project}.json`);
    rmSync(report, { force: true });
    console.log(`\n== ${project}`);
    // Mỗi project một thư mục kết quả (trace, ảnh lỗi), vì mỗi lần Playwright xóa thư mục kết quả của nó lúc bắt đầu.
    const output = resolve(options.out, `results-${project}`);
    const result = spawnSync(npx, ['playwright', 'test', '-c', 'playwright.journeys.config.ts', `--project=${project}`,
      `--output=${output}`, '--reporter=list,json', ...options.rest], {
      cwd: repoRoot,
      stdio: 'inherit',
      env: { ...process.env, PLAYWRIGHT_JSON_OUTPUT_NAME: report },
      shell: isWindows,
    });
    // Thiếu report nghĩa là lần chạy không tới được test (server không lên, lỗi cấu hình).
    rows.push({ project, status: result.status ?? 1, ...(existsSync(report) ? counts(report) : { broken: true }) });
  }
  console.log('\nHành trình (E2):');
  for (const row of rows) {
    console.log(row.broken ? `  ${row.project}: không chạy được (exit ${row.status})`
      : `  ${row.project}: ${row.passed} pass, ${row.failed} hỏng, ${row.skipped} bỏ qua`);
  }
  console.log(`Report: ${options.out}`);
  process.exit(rows.every((row) => !row.broken && row.failed === 0) ? 0 : 1);
}

main();
