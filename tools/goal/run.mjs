// Runner goal check của plan production (21/10/2026): chạy các test có gắn mã check rồi gộp thành scorecard.
//
// Test gắn mã check:
//   - pytest: @pytest.mark.goal("B1") (backend/tests/goal_plugin.py);
//   - Playwright: tag "@goal:J1" (trong tên test hoặc `{ tag: '@goal:J1' }`).
// H2 (tính năng north star của round này) chấm theo tag Playwright "@ns:<ID>" (ví dụ `{ tag: ['@goal:H2', '@ns:RT-2'] }`):
// xanh khi mọi tính năng "this round" trong tools/goal/north-star.json có test trình duyệt pass.
// E2 (hành trình ở tiếng Việt/tiếng Anh, desktop/điện thoại) chấm theo bộ `journeys` (tools/e2e/journeys.mjs: các test
// `@goal:J<n>` ở bốn project, mỗi project một DB): xanh khi mọi hành trình J1–J8 có test pass ở cả bốn project. Kết quả
// của bộ này chỉ tính cho E2; J1–J8 vẫn chấm theo E2E thường.
// Check loại drill/review/user test/doc không có test tự động: bước sở hữu ghi bằng chứng ở file status riêng.
//
// Cách chạy (từ root):
//   npm run goal:check                          # chạy pytest (unit + integration), E2E (thường + failover) có gắn mã
//                                               # và bộ hành trình của E2
//   npm run goal:check -- --suites pytest       # chỉ pytest
//   npm run goal:check -- --strict              # exit 1 khi có check đỏ
//   npm run goal:check -- --from-reports        # không chạy test, gộp report đã có trong thư mục out (CI)
// Integration cần CAI_TEST_DATABASE_URL như `npm run test:db`; E2E cần môi trường như `npm run test:e2e`.
// `--from-reports` đọc mọi `pytest*.json` (pytest `--goal-report=<file>`) và `playwright*.json` (reporter json của
// Playwright; `playwright-journeys-<project>.json` là bộ hành trình) trong thư mục out: CI ghi report ngay ở các bước test
// chính nên không chạy test hai lần.
// Kết quả: .local/goal/report.json và .local/goal/scorecard.md.
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const isWindows = process.platform === 'win32';
const TAG = /@goal:([A-Z]\d+)/g;
const NS_TAG = /@ns:([A-Z]{2}-\d+)/g;
// Bộ E2E: report của từng bộ là playwright<suffix>.json (CI ghi cùng tên).
const E2E_CONFIGS = [
  { config: null, report: 'playwright.json' },
  { config: 'playwright.failover.config.ts', report: 'playwright-failover.json' },
  // E5 (Spec 140 D16): bản build production qua `vite preview`.
  { config: 'playwright.perf.config.ts', report: 'playwright-perf.json' },
];
// pytest: 0 pass, 1 có test hỏng, 5 không có test nào được chọn; mã khác là lỗi của chính lần chạy (collect, cấu hình).
const PYTEST_OK_EXIT = new Set([0, 1, 5]);
// E2: các hành trình và bốn project của playwright.journeys.config.ts.
const JOURNEY_PROJECTS = ['vi-desktop', 'en-desktop', 'vi-phone', 'en-phone'];
const JOURNEY_REPORT = /^playwright-journeys-.+\.json$/;

function parseArgs(argv) {
  const options = { suites: ['pytest', 'e2e', 'journeys'], out: resolve(repoRoot, '.local', 'goal'), strict: false,
    fromReports: false };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--suites') options.suites = argv[++index].split(',').map((suite) => suite.trim()).filter(Boolean);
    else if (arg === '--out') options.out = resolve(argv[++index]);
    else if (arg === '--strict') options.strict = true;
    else if (arg === '--from-reports') options.fromReports = true;
    else throw new Error(`Tham số không hợp lệ: ${arg}`);
  }
  for (const suite of options.suites) {
    if (!['pytest', 'e2e', 'journeys'].includes(suite)) throw new Error(`Suite không hỗ trợ: ${suite}`);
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
  return tests.map((test) => ({ suite: 'pytest', name: test.nodeid, checks: test.checks, ns: [], outcome: test.outcome }));
}

/** Test Playwright gắn mã check hoặc mã north star, đọc từ report JSON. Tag nằm trong tên spec hoặc `spec.tags`. */
function playwrightTests(suites, parents = []) {
  const found = [];
  for (const suite of suites ?? []) {
    const path = [...parents, suite.title].filter(Boolean);
    for (const spec of suite.specs ?? []) {
      const text = [spec.title, ...(spec.tags ?? []).map((tag) => (tag.startsWith('@') ? tag : `@${tag}`))].join(' ');
      const checks = [...new Set([...text.matchAll(TAG)].map((match) => match[1]))];
      const ns = [...new Set([...text.matchAll(NS_TAG)].map((match) => match[1]))];
      if (!checks.length && !ns.length) continue;
      for (const test of spec.tests ?? []) {
        const outcome = test.status === 'expected' || test.status === 'flaky'
          ? 'passed'
          : test.status === 'skipped' ? 'skipped' : 'failed';
        found.push({ suite: 'e2e', name: [...path, spec.title, test.projectName].filter(Boolean).join(' › '), checks, ns, outcome,
          project: test.projectName });
      }
    }
    found.push(...playwrightTests(suite.suites, path));
  }
  return found;
}

function e2eResults(file) {
  return playwrightTests(JSON.parse(readFileSync(file, 'utf8')).suites);
}

/** Test của bộ hành trình (E2): mã J<n> giữ ở `journeys`, không tính vào check J<n> của E2E thường. */
function journeyResults(file) {
  return e2eResults(file).map((test) => ({ ...test, suite: 'journeys', checks: [], ns: [],
    journeys: test.checks.filter((id) => /^J\d+$/.test(id)) }));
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
  const npx = isWindows ? 'npx.cmd' : 'npx';
  const runs = {};
  for (const { config, report: name } of E2E_CONFIGS) {
    const report = resolve(outDir, name);
    rmSync(report, { force: true });
    const status = run(npx, [
      // Windows chạy qua shell (npx.cmd): bọc ngoặc kép để `|` không thành pipe.
      'playwright', 'test', ...(config ? ['-c', config] : []), '--grep', isWindows ? '"@goal:|@ns:"' : '@goal:|@ns:',
      '--pass-with-no-tests',
      '--reporter=list,json',
    ], { PLAYWRIGHT_JSON_OUTPUT_NAME: report });
    // Playwright exit 1 cả khi test hỏng lẫn khi lỗi cấu hình; thiếu report nghĩa là lần chạy không tới được test.
    runs[name] = { status, ok: existsSync(report), tests: existsSync(report) ? e2eResults(report) : [] };
  }
  return runs;
}

/** Bộ hành trình (E2): tools/e2e/journeys.mjs ghi playwright-journeys-<project>.json vào thư mục out. */
function runJourneys(outDir) {
  for (const name of readdirSync(outDir)) if (JOURNEY_REPORT.test(name)) rmSync(resolve(outDir, name), { force: true });
  const status = run('node', ['tools/e2e/journeys.mjs', '--out', outDir]);
  const runs = {};
  for (const project of JOURNEY_PROJECTS) {
    const name = `playwright-journeys-${project}.json`;
    const report = resolve(outDir, name);
    runs[name] = { status, ok: existsSync(report), tests: existsSync(report) ? journeyResults(report) : [] };
  }
  return runs;
}

/** Gộp report có sẵn trong thư mục out (CI): mọi pytest*.json và playwright*.json. */
function collectReports(outDir) {
  const runs = {};
  for (const name of readdirSync(outDir).sort()) {
    const file = resolve(outDir, name);
    if (/^pytest.*\.json$/.test(name)) runs[name] = { status: null, ok: true, tests: pytestResults(file) };
    else if (JOURNEY_REPORT.test(name)) runs[name] = { status: null, ok: true, tests: journeyResults(file) };
    else if (/^playwright.*\.json$/.test(name)) runs[name] = { status: null, ok: true, tests: e2eResults(file) };
  }
  return runs;
}

/** E2: một ô cho mỗi hành trình ở mỗi project của bộ hành trình. */
function journeyCells(catalog, tests) {
  const journeys = tests.filter((test) => test.suite === 'journeys');
  return catalog.journeys.flatMap((journey) => JOURNEY_PROJECTS.map((project) => {
    const mine = journeys.filter((test) => test.project === project && test.journeys.includes(journey.id));
    const passed = mine.filter((test) => test.outcome === 'passed').length;
    const failed = mine.filter((test) => test.outcome === 'failed').length;
    const skipped = mine.filter((test) => test.outcome === 'skipped').length;
    return { journey: journey.id, project, status: statusOf(passed, failed, skipped),
      tests: mine.map((test) => `${test.name} (${test.outcome})`) };
  }));
}

/** Trạng thái từ số test pass/fail/skip của một mục (check hoặc tính năng north star). */
function statusOf(passed, failed, skipped) {
  if (failed) return 'red';
  if (passed) return skipped ? 'partial' : 'green';
  return skipped ? 'pending' : 'no automated test';
}

/** H2: mỗi tính năng "this round" của bản đồ north star với test trình duyệt gắn `@ns:<ID>`. */
function northStarRows(northStar, tests) {
  return northStar.items.filter((item) => item.decision === 'this round').map((item) => {
    const mine = tests.filter((test) => test.ns.includes(item.id));
    const passed = mine.filter((test) => test.outcome === 'passed').length;
    const failed = mine.filter((test) => test.outcome === 'failed').length;
    const skipped = mine.filter((test) => test.outcome === 'skipped').length;
    return { ...item, status: statusOf(passed, failed, skipped), passed, failed, skipped,
      tests: mine.map((test) => `${test.suite}: ${test.name} (${test.outcome})`) };
  });
}

function summarize(catalog, tests, nsRows, cells) {
  const entries = [...catalog.checks, ...catalog.journeys];
  return entries.map((entry) => {
    const mine = tests.filter((test) => test.checks.includes(entry.id));
    let passed = mine.filter((test) => test.outcome === 'passed').length;
    let failed = mine.filter((test) => test.outcome === 'failed').length;
    let skipped = mine.filter((test) => test.outcome === 'skipped').length;
    let status = statusOf(passed, failed, skipped);
    if (entry.id === 'H2') {
      // Đếm theo tính năng: xanh khi mọi tính năng có test pass; đỏ khi có tính năng đỏ; còn lại là "partial".
      passed = nsRows.filter((row) => row.status === 'green').length;
      failed = nsRows.filter((row) => row.status === 'red').length;
      skipped = nsRows.length - passed - failed;
      status = failed ? 'red' : passed === nsRows.length ? 'green' : passed ? 'partial' : 'no automated test';
    }
    if (entry.id === 'E2') {
      // Đếm theo ô hành trình × project: xanh khi mọi ô có test pass; đỏ khi có ô đỏ; còn lại là "partial".
      passed = cells.filter((cell) => cell.status === 'green').length;
      failed = cells.filter((cell) => cell.status === 'red').length;
      skipped = cells.length - passed - failed;
      status = failed ? 'red' : passed === cells.length ? 'green' : passed ? 'partial' : 'no automated test';
      return { ...entry, status, passed, failed, skipped,
        tests: cells.flatMap((cell) => cell.tests.map((test) => `journeys: ${test}`)) };
    }
    return { ...entry, status, passed, failed, skipped, tests: mine.map((test) => `${test.suite}: ${test.name} (${test.outcome})`) };
  });
}

function markdown(rows, nsRows, cells, generatedAt) {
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
  const done = nsRows.filter((row) => row.status === 'green').length;
  lines.push(
    '',
    `## H2: tính năng north star của round này (${done}/${nsRows.length} có test trình duyệt pass)`,
    '',
    'Pass/Fail/Chờ của H2 ở bảng trên đếm theo tính năng; bảng này đếm theo test gắn `@ns:<ID>`.',
    '',
    '| Mã | Tính năng | Bước | Trạng thái | Pass | Fail | Chờ |',
    '|---|---|---|---|---|---|---|',
  );
  for (const row of nsRows) {
    lines.push(`| ${row.id} | ${row.capability.replace(/\|/g, '\\|')} | ${row.step ?? '—'} | ${row.status} | ${row.passed} | ${row.failed} | ${row.skipped} |`);
  }
  const green = cells.filter((cell) => cell.status === 'green').length;
  lines.push(
    '',
    `## E2: hành trình ở hai ngôn ngữ và hai cỡ màn hình (${green}/${cells.length} ô pass)`,
    '',
    'Bộ `npm run test:e2e:journeys`; mỗi ô là các test gắn `@goal:J<n>` ở một project.',
    '',
    `| Hành trình | ${JOURNEY_PROJECTS.join(' | ')} |`,
    `|---|${JOURNEY_PROJECTS.map(() => '---').join('|')}|`,
  );
  for (const journey of [...new Set(cells.map((cell) => cell.journey))]) {
    const row = JOURNEY_PROJECTS.map((project) => cells.find((cell) => cell.journey === journey && cell.project === project).status);
    lines.push(`| ${journey} | ${row.join(' | ')} |`);
  }
  return `${lines.join('\n')}\n`;
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  mkdirSync(options.out, { recursive: true });
  const catalog = JSON.parse(readFileSync(resolve(repoRoot, 'tools', 'goal', 'checks.json'), 'utf8'));
  const northStar = JSON.parse(readFileSync(resolve(repoRoot, 'tools', 'goal', 'north-star.json'), 'utf8'));
  let runs = {};
  if (options.fromReports) runs = collectReports(options.out);
  else {
    if (options.suites.includes('pytest')) runs.pytest = runPytest(options.out);
    if (options.suites.includes('e2e')) Object.assign(runs, runE2e(options.out));
    if (options.suites.includes('journeys')) Object.assign(runs, runJourneys(options.out));
  }
  const tests = Object.values(runs).flatMap((value) => value.tests);
  const known = new Set([...catalog.checks, ...catalog.journeys].map((entry) => entry.id));
  const knownNs = new Set(northStar.items.map((item) => item.id));
  const unknown = [
    ...[...new Set(tests.flatMap((test) => test.checks))].filter((id) => !known.has(id)),
    ...[...new Set(tests.flatMap((test) => test.ns))].filter((id) => !knownNs.has(id)).map((id) => `@ns:${id}`),
  ];
  const broken = Object.entries(runs).filter(([, value]) => !value.ok).map(([name, value]) => `${name} (exit ${value.status})`);
  const nsRows = northStarRows(northStar, tests);
  const cells = journeyCells(catalog, tests);
  const rows = summarize(catalog, tests, nsRows, cells);
  const generatedAt = new Date().toISOString();
  const suites = Object.fromEntries(
    Object.entries(runs).map(([name, value]) => [name, { exitCode: value.status, ok: value.ok, tests: value.tests.length }]),
  );
  writeFileSync(
    resolve(options.out, 'report.json'),
    `${JSON.stringify({ generatedAt, suites, unknownChecks: unknown, checks: rows, northStar: nsRows, journeys: cells }, null, 2)}\n`,
  );
  writeFileSync(resolve(options.out, 'scorecard.md'), markdown(rows, nsRows, cells, generatedAt));
  const red = rows.filter((row) => row.status === 'red').map((row) => row.id);
  console.log(`goal:check: ${tests.length} test gắn mã check; đỏ: ${red.join(', ') || 'không'}; báo cáo ở ${options.out}`);
  if (unknown.length) {
    console.warn(`goal:check: mã không có trong tools/goal/checks.json hoặc north-star.json: ${unknown.join(', ')}`);
  }
  if (broken.length) console.warn(`goal:check: lần chạy không ra kết quả: ${broken.join(', ')}`);
  if (unknown.length || broken.length || (options.strict && red.length)) process.exit(1);
}

main();
