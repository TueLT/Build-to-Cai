// Backend cho E2E (Spec 011 §5), do `webServer` của playwright.config.ts gọi khi chạy `npm run test:e2e`.
//
// 1. Dựng DB riêng (mặc định `cai_e2e` trên Postgres compose local): migrate head + seed `_sample`,
//    `_sample_b` (tools/e2e/prepare_db.py).
// 2. Chạy API (uvicorn, cổng 8000) và worker với CAI_ENV=test, nhận diện tạm X-Dev-User và model
//    scripted (tests/e2e/model-scripts) — không gọi OpenAI; OPENAI_API_KEY bị xóa khỏi môi trường con.
// 3. Một tiến trình con dừng thì dừng cả hai; Playwright kết thúc cây tiến trình này sau khi test xong.
//    Log API/worker ghi vào .local/e2e/backend.log (ngoài git); tiến trình con dừng bất thường thì in
//    phần cuối log ra stderr.
//
// Thông số vận hành lấy giá trị khởi điểm từ .env.example (T08), rồi ghi đè phần riêng của E2E.
import { spawn, spawnSync } from 'node:child_process';
import { createWriteStream, mkdirSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const isWindows = process.platform === 'win32';
const DEFAULT_DATABASE_URL = 'postgresql://cai:cai-local-only@127.0.0.1:5433/cai_e2e';

function envExample() {
  const values = {};
  for (const line of readFileSync(resolve(repoRoot, '.env.example'), 'utf8').split(/\r?\n/)) {
    const match = /^([A-Z0-9_]+)=(.*)$/.exec(line.trim());
    if (match && match[2] !== '') values[match[1]] = match[2];
  }
  return values;
}

const env = {
  ...process.env,
  ...envExample(),
  CAI_ENV: 'test',
  CAI_DEV_IDENTITY: '1',
  CAI_DATABASE_URL: process.env.CAI_E2E_DATABASE_URL ?? DEFAULT_DATABASE_URL,
  CAI_MODEL_PROVIDER: 'scripted',
  CAI_MODEL_SCRIPT: resolve(repoRoot, 'tests', 'e2e', 'model-scripts'),
  CAI_PEOPLE_FILE: resolve(repoRoot, 'configs', 'environments', 'local', 'people.yaml'),
  CAI_ORG_ID: '',
  // Worker poll ngắn để test không chờ lâu; lease vẫn phải lớn hơn nhịp poll.
  CAI_WORKER_POLL_SECONDS: process.env.CAI_E2E_WORKER_POLL_SECONDS ?? '0.2',
  PYTHONUNBUFFERED: '1',
  PYTHONIOENCODING: 'utf-8',
};
delete env.OPENAI_API_KEY;
delete env.VIRTUAL_ENV;

const uv = (args) => ['uv', ['run', '--directory', 'backend', ...args]];

const prepare = spawnSync(...uv(['python', '../tools/e2e/prepare_db.py']), {
  cwd: repoRoot, env, stdio: 'inherit',
});
if (prepare.status !== 0) {
  console.error(`[e2e] dựng database E2E lỗi (exit ${prepare.status ?? prepare.signal})`);
  process.exit(1);
}

const logDir = resolve(repoRoot, '.local', 'e2e');
mkdirSync(logDir, { recursive: true });
const logPath = resolve(logDir, 'backend.log');
const log = createWriteStream(logPath, { flags: 'w' });
const recent = [];
console.log(`[e2e] log API/worker: ${logPath}`);

const children = [];
let stopping = false;

function stopAll(code) {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    if (child.exitCode !== null) continue;
    if (isWindows) spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
    else child.kill('SIGTERM');
  }
  process.exit(code);
}

function start(name, args) {
  const child = spawn(...uv(args), { cwd: repoRoot, env, stdio: ['ignore', 'pipe', 'pipe'] });
  const prefix = (stream) => {
    let buffer = '';
    stream.setEncoding('utf8');
    stream.on('data', (chunk) => {
      buffer += chunk;
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? '';
      for (const line of lines) {
        log.write(`[${name}] ${line}\n`);
        recent.push(`[${name}] ${line}`);
        if (recent.length > 60) recent.shift();
      }
    });
  };
  prefix(child.stdout);
  prefix(child.stderr);
  child.on('exit', (code, signal) => {
    if (stopping) return;
    console.error(recent.join('\n'));
    console.error(`[e2e] ${name} dừng (exit ${code ?? signal}); dừng backend E2E (log: ${logPath})`);
    stopAll(1);
  });
  children.push(child);
}

start('api', ['uvicorn', '--factory', 'api.main:create_app', '--host', '127.0.0.1', '--port', '8000']);
start('worker', ['python', '-m', 'harness.coordination.runner']);

for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, () => stopAll(0));
