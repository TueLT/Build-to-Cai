// Bộ E2E trước merge trong một lệnh: E2E thường (playwright.config.ts) chia thành nhiều phần theo file, cùng bốn project
// hành trình (tools/e2e/journeys.mjs), chạy song song trên các stack E2E riêng (tools/e2e/pool.mjs). Mỗi phần E2E là một
// lần Playwright như `npm run test:e2e` trên một nhóm file, DB dựng mới; test của mỗi file vẫn chạy tuần tự trong một
// worker như trước.
//
//   npm run test:e2e:all                      # E2E thường + hành trình, số stack theo CPU (tối đa 4)
//   npm run test:e2e:all -- --jobs 2          # 2 stack cùng lúc
//   npm run test:e2e:all -- --shards 6        # chia E2E thường thành 6 phần (mặc định bằng số stack)
//   npm run test:e2e:all -- --only e2e        # chỉ E2E thường (hoặc `--only journeys`)
//   npm run test:e2e:all -- --dry-run         # chỉ in cách chia, không chạy
//   npm run test:e2e:all -- --write-durations # ghi thời gian từng file của lần chạy này vào tools/e2e/durations.json
//
// Chia file: theo thời gian từng file trong tools/e2e/durations.json (file chưa có thì ước theo số test), mỗi file vào
// phần đang nhẹ nhất, file dài trước. Report: <out>/playwright-e2e-<n>.json và playwright-journeys-<project>.json (cùng
// tên `npm run goal:check` đọc), log từng phần <out>/<job>.log. Exit 0 khi mọi lần chạy có report và không test nào hỏng.
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { relative, resolve } from 'node:path';
import { journeyJob, PROJECTS } from './journeys.mjs';
import { defaultJobs, parseJobs, repoRoot, runPool, summarize } from './pool.mjs';

const DURATIONS = resolve(repoRoot, 'tools', 'e2e', 'durations.json');
// File chưa có trong durations.json: ước theo số test.
const SECONDS_PER_TEST = 12;

function parseArgs(argv) {
  const options = { out: resolve(repoRoot, '.local', 'e2e-all'), jobs: defaultJobs(), shards: null,
    only: null, writeDurations: false, dryRun: false };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--out') options.out = resolve(argv[++index]);
    else if (arg === '--jobs') options.jobs = parseJobs(argv[++index]);
    else if (arg === '--shards') options.shards = parseJobs(argv[++index]);
    else if (arg === '--only') options.only = argv[++index];
    else if (arg === '--write-durations') options.writeDurations = true;
    else if (arg === '--dry-run') options.dryRun = true;
    else throw new Error(`Tham số không hợp lệ: ${arg}`);
  }
  if (options.only && !['e2e', 'journeys'].includes(options.only)) throw new Error('--only nhận e2e hoặc journeys');
  options.shards ??= options.jobs;
  return options;
}

const posix = (file) => file.split('\\').join('/');

/** File test của E2E thường (đường dẫn tương đối từ root) và số test mỗi file, theo `playwright test --list`. */
function listFiles() {
  const cli = resolve(repoRoot, 'node_modules', '@playwright', 'test', 'cli.js');
  const listed = spawnSync(process.execPath, [cli, 'test', '--list', '--reporter=json'], {
    cwd: repoRoot, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  if (listed.status !== 0) throw new Error(`playwright test --list lỗi (exit ${listed.status}):\n${listed.stderr}`);
  const data = JSON.parse(listed.stdout);
  const counts = new Map();
  const walk = (suite) => {
    for (const spec of suite.specs ?? []) {
      const file = posix(relative(repoRoot, resolve(data.config.rootDir, spec.file)));
      counts.set(file, (counts.get(file) ?? 0) + spec.tests.length);
    }
    for (const child of suite.suites ?? []) walk(child);
  };
  for (const suite of data.suites ?? []) walk(suite);
  return counts;
}

/** Chia file vào `shards` phần: file dài trước, mỗi file vào phần đang có tổng thời gian nhỏ nhất. */
function splitFiles(counts, shards) {
  const known = existsSync(DURATIONS) ? JSON.parse(readFileSync(DURATIONS, 'utf8')) : {};
  const files = [...counts.keys()].map((file) => ({ file, seconds: known[file] ?? counts.get(file) * SECONDS_PER_TEST }))
    .sort((a, b) => b.seconds - a.seconds || a.file.localeCompare(b.file));
  const parts = Array.from({ length: Math.min(shards, files.length) }, () => ({ files: [], seconds: 0 }));
  for (const item of files) {
    const lightest = parts.reduce((best, part) => (part.seconds < best.seconds ? part : best));
    lightest.files.push(item.file);
    lightest.seconds += item.seconds;
  }
  return parts;
}

/** Tham số lọc đúng một file (regex neo cuối đường dẫn, Playwright khớp cả đường dẫn kiểu Windows). */
const exactFile = (file) => `(^|/)${file.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`;

/** Thời gian từng file (giây) trong các report E2E thường của lần chạy này. */
function fileDurations(reports) {
  const seconds = {};
  for (const report of reports) {
    if (!existsSync(report)) continue;
    const data = JSON.parse(readFileSync(report, 'utf8'));
    const walk = (suite) => {
      for (const spec of suite.specs ?? []) {
        const file = posix(relative(repoRoot, resolve(data.config.rootDir, spec.file)));
        const ms = spec.tests.flatMap((item) => item.results ?? []).reduce((sum, result) => sum + result.duration, 0);
        seconds[file] = (seconds[file] ?? 0) + ms / 1000;
      }
      for (const child of suite.suites ?? []) walk(child);
    };
    for (const suite of data.suites ?? []) walk(suite);
  }
  return Object.fromEntries(Object.entries(seconds).sort(([a], [b]) => a.localeCompare(b))
    .map(([file, value]) => [file, Math.round(value)]));
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  const started = Date.now();
  const jobs = [];
  if (options.only !== 'journeys') {
    const parts = splitFiles(listFiles(), options.shards);
    parts.forEach((part, index) => jobs.push({
      name: `e2e-${index + 1}`,
      args: part.files.map(exactFile),
      report: resolve(options.out, `playwright-e2e-${index + 1}.json`),
      estimate: part.seconds,
      files: part.files,
    }));
  }
  if (options.only !== 'e2e') for (const project of PROJECTS) jobs.push(journeyJob(project, options.out));
  console.log(`E2E: ${jobs.length} lần chạy, ${options.jobs} stack cùng lúc`);
  for (const job of jobs.filter((item) => item.files)) {
    console.log(`  ${job.name}: ${job.files.length} file, ước ${Math.round(job.estimate)} s`);
    if (options.dryRun) for (const file of job.files) console.log(`      ${file}`);
  }
  if (options.dryRun) return;
  const results = await runPool(jobs, { jobs: options.jobs, out: options.out });
  const code = summarize('E2E thường và hành trình', results, started);
  if (options.writeDurations) {
    const measured = fileDurations(jobs.filter((job) => job.files).map((job) => job.report));
    writeFileSync(DURATIONS, `${JSON.stringify(measured, null, 2)}\n`, 'utf8');
    console.log(`Đã ghi ${relative(repoRoot, DURATIONS)} (${Object.keys(measured).length} file)`);
  }
  console.log(`Report: ${options.out}`);
  process.exit(code);
}

await main();
