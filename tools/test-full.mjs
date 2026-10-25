// Full suite trước merge trong một lệnh (cổng merge của AGENTS.md): build (gồm type check), Vitest, pytest unit, pytest
// DB lần lượt (Vitest và test hàng chờ của DB dễ chập chờn khi máy bận), rồi E2E thường và hành trình song song trên nhiều
// stack (tools/e2e/all.mjs). Mỗi bộ ghi log riêng; cuối cùng in bảng thời gian và kết quả từng bộ.
//
//   npm run test:full                         # mọi bộ
//   npm run test:full -- --skip unit,db       # bỏ bộ (build, vitest, unit, db, e2e), ví dụ PR chỉ sửa web
//   npm run test:full -- --jobs 2             # số stack E2E cùng lúc (mặc định theo CPU, tối đa 4)
//
// Log và report: .local/test-full/<bộ>.log, report E2E ở .local/test-full/e2e/ (cùng tên `npm run goal:check` đọc).
// Exit 0 khi mọi bộ đã chạy đều xanh. Bộ DB cần Postgres compose local như `npm run test:db`.
import { spawn } from 'node:child_process';
import { createWriteStream, mkdirSync } from 'node:fs';
import { dirname, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const isWindows = process.platform === 'win32';
const npm = isWindows ? 'npm.cmd' : 'npm';
const SUITES = ['build', 'vitest', 'unit', 'db', 'e2e'];
// Dòng tổng kết của từng bộ trong log (Vitest, pytest, tools/e2e/all.mjs).
const SUMMARY = {
  build: /✓ built in .*/,
  vitest: /^\s*Tests\s+.*$/m,
  unit: /^=*\s*(\d+ (failed|passed|errors?)[^=]*?)\s*=*$/m,
  db: /^=*\s*(\d+ (failed|passed|errors?)[^=]*?)\s*=*$/m,
  e2e: null,
};

function parseArgs(argv) {
  const options = { skip: new Set(), out: resolve(repoRoot, '.local', 'test-full'), jobs: null };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--skip') for (const name of argv[++index].split(',').map((item) => item.trim()).filter(Boolean)) {
      if (!SUITES.includes(name)) throw new Error(`Bộ không có: ${name} (có: ${SUITES.join(', ')})`);
      options.skip.add(name);
    }
    else if (arg === '--jobs') options.jobs = argv[++index];
    else if (arg === '--out') options.out = resolve(argv[++index]);
    else throw new Error(`Tham số không hợp lệ: ${arg}`);
  }
  return options;
}

/** Chạy một bộ; `echo` in output ra console (bộ chạy một mình), còn lại chỉ ghi log. */
function run(name, command, args, out, { echo = false } = {}) {
  const logPath = resolve(out, `${name}.log`);
  const log = createWriteStream(logPath, { flags: 'w' });
  const started = Date.now();
  let text = '';
  console.log(`[${name}] bắt đầu (log ${relative(repoRoot, logPath)})`);
  return new Promise((done) => {
    // npm trên Windows là npm.cmd: cần shell (tham số ở đây không có khoảng trắng).
    const child = spawn(command, args, { cwd: repoRoot, shell: isWindows && command === npm, env: process.env,
      stdio: ['ignore', 'pipe', 'pipe'] });
    for (const stream of [child.stdout, child.stderr]) {
      stream.setEncoding('utf8');
      stream.on('data', (chunk) => {
        log.write(chunk);
        text += chunk;
        if (text.length > 400_000) text = text.slice(-200_000);
        if (echo) process.stdout.write(chunk);
      });
    }
    child.on('exit', (code, signal) => {
      log.end();
      const seconds = Math.round((Date.now() - started) / 1000);
      const status = code ?? 1;
      const match = SUMMARY[name] ? text.match(SUMMARY[name]) : null;
      const summary = match ? (match[1] ?? match[0]).trim() : (name === 'e2e'
        ? text.split(/\r?\n/).filter((line) => /^\s{2}(e2e|journeys)-/.test(line)).map((line) => line.trim()).join('; ')
        : '');
      console.log(`[${name}] xong sau ${seconds} s (exit ${status ?? signal})`);
      done({ name, status, seconds, summary });
    });
  });
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  mkdirSync(options.out, { recursive: true });
  const started = Date.now();
  const wanted = (name) => !options.skip.has(name);
  const results = [];
  if (wanted('build')) results.push(await run('build', npm, ['run', 'build'], options.out));
  if (wanted('vitest')) results.push(await run('vitest', npm, ['test'], options.out));
  if (wanted('unit')) results.push(await run('unit', npm, ['run', 'test:api'], options.out));
  if (wanted('db')) results.push(await run('db', npm, ['run', 'test:db'], options.out));
  if (wanted('e2e')) {
    results.push(await run('e2e', process.execPath, ['tools/e2e/all.mjs', '--out', resolve(options.out, 'e2e'),
      ...(options.jobs ? ['--jobs', options.jobs] : [])], options.out, { echo: true }));
  }
  console.log('\nFull suite:');
  for (const row of results) {
    console.log(`  ${row.name.padEnd(7)} ${String(row.seconds).padStart(5)} s  ${row.status === 0 ? 'xanh' : `đỏ (exit ${row.status})`}  ${row.summary}`);
  }
  console.log(`Tổng thời gian: ${Math.round((Date.now() - started) / 1000)} s; log: ${relative(repoRoot, options.out)}`);
  process.exit(results.every((row) => row.status === 0) ? 0 : 1);
}

await main();
