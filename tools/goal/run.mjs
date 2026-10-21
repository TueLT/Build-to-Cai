// Runner goal check của plan production (21/10/2026): chạy các test có gắn mã check rồi gộp thành scorecard.
//
// Test gắn mã check:
//   - pytest: @pytest.mark.goal("B1") (backend/tests/goal_plugin.py);
//   - Playwright: tag "@goal:J1" (trong tên test hoặc `{ tag: '@goal:J1' }`).
// Check loại drill/review/user test/doc không có test tự động: bước sở hữu ghi bằng chứng ở file status riêng.
//
// Cách chạy (từ root):
//   npm run goal:check                          # chạy pytest (unit + integration) và E2E có gắn mã check
//   npm run goal:check -- --suites pytest       # chỉ pytest
//   npm run goal:check -- --strict              # exit 1 khi có check đỏ
//   npm run goal:check -- --from-reports        # không chạy test, gộp report đã có trong thư mục out (CI)
// Integration cần CAI_TEST_DATABASE_URL như `npm run test:db`; E2E cần môi trường như `npm run test:e2e`.
// `--from-reports` đọc mọi `pytest*.json` (pytest `--goal-report=<file>`) và `playwright*.json` (reporter json của
// Playwright) trong thư mục out: CI ghi report ngay ở các bước test chính nên không chạy test hai lần.
// Kết quả: .local/goal/report.json và .local/goal/scorecard.md.
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const isWindows = process.platform === 'win32';
const TAG = /@goal:([A-Z]\d+)/g;
// pytest: 0 pass, 1 có test hỏng, 5 không có test nào được chọn; mã khác là lỗi của chính lần chạy (collect, cấu hình).
const PYTEST_OK_EXIT = new Set([0, 1, 5]);

function parseArgs(argv) {
  const options = { suites: ['pytest', 'e2e'], out: resolve(repoRoot, '.local', 'goal'), strict: false, fromReports: false };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--suites') options.suites = argv[++index].split(',').map((suite) => suite.trim()).filter(Boolean);
    else if (arg === '--out') options.out = resolve(argv[++index]);
    else if (arg === '--strict') options.strict = true;
    else if (arg === '--from-reports') options.fromReports = true;
    else throw new Error(`Tham số không hợp lệ: ${arg}`);
  }
  for (const suite of options.suites) {
    if (!['pytest', 'e2e'].includes(suite)) throw new Error(`Suite không hỗ trợ: ${suite}`);
  }
  return options;
}

function run(command, args, env = {}) {
  const result = spawnSync(command, args, {
    cwd: repoRoot,
    stdio: 'inherit',
    env: { ...process.env, ...env },
    shell: isWindows,
  });
  if (result.error) throw result.error;
  return result.status ?? 1;
}

/** Kết quả từ report của goal_plugin: [{ suite, name, checks, outcome }]. Outcome: passed | failed | skipped. */
function pytestResults(file) {
  const { tests } = JSON.parse(readFileSync(file, 'utf8'));
  return tests.map((test) => ({ suite: 'pytest', name: test.nodeid, checks: test.checks, outcome: test.outcome }));
}

/** Test Playwright gắn mã check, đọc từ report JSON. Tag có thể nằm trong tên spec hoặc `spec.tags` (không có '@'). */
function playwrightTests(suites, parents = []) {
  const found = [];
  for (const suite of suites ?? []) {
    const path = [...parents, suite.title].filter(Boolean);
    for (const spec of suite.specs ?? []) {
      const text = [spec.title, ...(spec.tags ?? []).map((tag) => (tag.startsWith('@') ? tag : `@${tag}`))].join(' ');
      const checks = [...new Set([...text.matchAll(TAG)].map((match) => match[1]))];
      if (!checks.length) continue;
      for (const test of spec.tests ?? []) {
        const outcome = test.status === 'expected' || test.status === 'flaky'
          ? 'passed'
          : test.status === 'skipped' ? 'skipped' : 'failed';
        found.push({ suite: 'e2e', name: [...path, spec.title, test.projectName].filter(Boolean).join(' › '), checks, outcome });
      }
    }
    found.push(...playwrightTests(suite.suites, path));
  }
  return found;
}

function e2eResults(file) {
  return playwrightTests(JSON.parse(readFileSync(file, 'utf8')).suites);
}

function runPytest(outDir) {
  const report = resolve(outDir, 'pytest.json');
  rmSync(report, { force: true });
  const status = run('uv', [
    'run', '--directory', 'backend', 'pytest', 'tests', '-m', 'goal', '-n', 'auto', '--dist', 'loadfile',
    '-p', 'no:cacheprovider', `--goal-report=${report}`,
  ]);
  return { status, ok: PYTEST_OK_EXIT.has(status), tests: existsSync(report) ? pytestResults(report) : [] };
}

function runE2e(outDir) {
  const report = resolve(outDir, 'playwright.json');
  rmSync(report, { force: true });
  const npx = isWindows ? 'npx.cmd' : 'npx';
  const status = run(npx, ['playwright', 'test', '--grep', '@goal:', '--pass-with-no-tests', '--reporter=list,json'], {
    PLAYWRIGHT_JSON_OUTPUT_NAME: report,
  });
  // Playwright exit 1 cả khi test hỏng lẫn khi lỗi cấu hình; thiếu report nghĩa là lần chạy không tới được test.
  const tests = existsSync(report) ? e2eResults(report) : [];
  return { status, ok: existsSync(report), tests };
}

/** Gộp report có sẵn trong thư mục out (CI): mọi pytest*.json và playwright*.json. */
function collectReports(outDir) {
  const runs = {};
  for (const name of readdirSync(outDir).sort()) {
    const file = resolve(outDir, name);
    if (/^pytest.*\.json$/.test(name)) runs[name] = { status: null, ok: true, tests: pytestResults(file) };
    else if (/^playwright.*\.json$/.test(name)) runs[name] = { status: null, ok: true, tests: e2eResults(file) };
  }
  return runs;
}

function summarize(catalog, tests) {
  const entries = [...catalog.checks, ...catalog.journeys];
  return entries.map((entry) => {
    const mine = tests.filter((test) => test.checks.includes(entry.id));
    const passed = mine.filter((test) => test.outcome === 'passed').length;
    const failed = mine.filter((test) => test.outcome === 'failed').length;
    const skipped = mine.filter((test) => test.outcome === 'skipped').length;
    let status = 'no automated test';
    if (failed) status = 'red';
    else if (passed) status = skipped ? 'partial' : 'green';
    else if (skipped) status = 'pending';
    return { ...entry, status, passed, failed, skipped, tests: mine.map((test) => `${test.suite}: ${test.name} (${test.outcome})`) };
  });
}

function markdown(rows, generatedAt) {
  const counts = {};
  for (const row of rows) counts[row.status] = (counts[row.status] ?? 0) + 1;
  const lines = [
    '# Scorecard tự động (goal check)',
    '',
    `Tạo lúc ${generatedAt} bởi \`tools/goal/run.mjs\`. Chỉ phản ánh test tự động; check drill/review/user test/doc lấy bằng chứng ở file status của từng bước.`,
    '',
    `Tổng: ${Object.entries(counts).map(([status, count]) => `${status} ${count}`).join(', ')}.`,
    '',
    '| Mã | Check | Bước | Bằng chứng | Trạng thái | Pass | Fail | Chờ |',
    '|---|---|---|---|---|---|---|---|',
  ];
  for (const row of rows) {
    lines.push(`| ${row.id} | ${row.title} | ${row.step} | ${row.evidence ?? 'journey'} | ${row.status} | ${row.passed} | ${row.failed} | ${row.skipped} |`);
  }
  return `${lines.join('\n')}\n`;
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  mkdirSync(options.out, { recursive: true });
  const catalog = JSON.parse(readFileSync(resolve(repoRoot, 'tools', 'goal', 'checks.json'), 'utf8'));
  let runs = {};
  if (options.fromReports) runs = collectReports(options.out);
  else {
    if (options.suites.includes('pytest')) runs.pytest = runPytest(options.out);
    if (options.suites.includes('e2e')) runs.e2e = runE2e(options.out);
  }
  const tests = Object.values(runs).flatMap((value) => value.tests);
  const known = new Set([...catalog.checks, ...catalog.journeys].map((entry) => entry.id));
  const unknown = [...new Set(tests.flatMap((test) => test.checks))].filter((id) => !known.has(id));
  const broken = Object.entries(runs).filter(([, value]) => !value.ok).map(([name, value]) => `${name} (exit ${value.status})`);
  const rows = summarize(catalog, tests);
  const generatedAt = new Date().toISOString();
  const suites = Object.fromEntries(
    Object.entries(runs).map(([name, value]) => [name, { exitCode: value.status, ok: value.ok, tests: value.tests.length }]),
  );
  writeFileSync(
    resolve(options.out, 'report.json'),
    `${JSON.stringify({ generatedAt, suites, unknownChecks: unknown, checks: rows }, null, 2)}\n`,
  );
  writeFileSync(resolve(options.out, 'scorecard.md'), markdown(rows, generatedAt));
  const red = rows.filter((row) => row.status === 'red').map((row) => row.id);
  console.log(`goal:check: ${tests.length} test gắn mã check; đỏ: ${red.join(', ') || 'không'}; báo cáo ở ${options.out}`);
  if (unknown.length) console.warn(`goal:check: mã check không có trong tools/goal/checks.json: ${unknown.join(', ')}`);
  if (broken.length) console.warn(`goal:check: lần chạy không ra kết quả: ${broken.join(', ')}`);
  if (unknown.length || broken.length || (options.strict && red.length)) process.exit(1);
}

main();
