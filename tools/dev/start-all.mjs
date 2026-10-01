// Chạy cả platform local bằng một lệnh: `npm run dev:all`.
//
// Khởi động theo thứ tự các script có sẵn trong package.json:
//   1. `mcp:fixture` (cổng 8765): fixture MCP server; `_sample_b` bind tool MCP nên API/worker cần nó.
//      Bỏ qua bằng `--no-mcp` khi không dùng Template có tool MCP.
//   2. `mcp:google` (cổng 8766): MCP server Google Drive/Sheets (Spec 016, Spec 018). Cần token chia sẻ
//      `CAI_GOOGLE_MCP_SHARED_TOKEN` (shell, file env của server, hoặc `.env` của cAI — cùng giá trị API dùng qua
//      `auth_ref` của danh mục) và một chế độ: OAuth (`CAI_GOOGLE_MCP_CLIENT_ID`), service account
//      (`CAI_GOOGLE_SA_KEY_FILE`) hoặc fake (`CAI_GOOGLE_MCP_FAKE=1`). Biến của server lấy từ shell hoặc file env
//      riêng của server `.local/mcp_google/server.env` (gitignored; server tự đọc); từ `.env` của cAI chỉ lấy token
//      chia sẻ. Thiếu thì tự bỏ qua kèm cảnh báo; bỏ hẳn bằng `--no-google`.
//   3. `mcp:fleet-db` (cổng 8768): MCP server fleet-db của Template green_sm_fleet (DB mock đội xe `fleet_mock`, chỉ
//      đọc; Spec 028). Chạy khi có token chia sẻ `CAI_FLEET_DB_MCP_SHARED_TOKEN` (shell hoặc `.env` của cAI — cùng giá trị
//      API dùng qua `auth_ref` của danh mục); thiếu thì bỏ qua (không cảnh báo: chỉ Template green_sm_fleet cần). Server
//      tự đọc URL DB từ `.local/fleet_db/credentials.env` (do `npm run fleet:db:setup` sinh). Bỏ hẳn bằng `--no-fleet-db`.
//   4. `dev:api` (cổng 8000), chờ cổng mở.
//   5. `dev:worker` × `CAI_WORKER_COUNT` process (Spec 029 §1; mặc định 2 khi `CAI_ENV=local`, 1 ở môi trường khác;
//      1..8, sai thì dừng). Log gắn nhãn [worker-1], [worker-2]…
//   6. `dev:web` (cổng 5173).
// Log của từng tiến trình được gắn tiền tố [mcp]/[google]/[fleet-db]/[api]/[worker-n]/[web]. Ctrl+C hoặc một tiến trình dừng
// bất thường sẽ dừng cả cây tiến trình (gồm tiến trình con của uvicorn --reload và Vite), không để sót.
// Cấu hình API/worker/web vẫn đọc từ `.env` như khi chạy từng script riêng.
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { connect } from 'node:net';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const isWindows = process.platform === 'win32';
const withMcp = !process.argv.includes('--no-mcp');

/** `KEY=VALUE` của một file env (không in giá trị ra log). */
function readEnvFile(path) {
  const values = {};
  if (!existsSync(path)) return values;
  for (const line of readFileSync(path, 'utf8').split(/\r?\n/)) {
    const match = /^\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(.*?)\s*$/.exec(line);
    if (match && match[2] !== '') values[match[1]] = match[2].replace(/^(['"])(.*)\1$/, '$2');
  }
  return values;
}

// Biến của server Google: shell > file env riêng của server; token chia sẻ có thể lấy thêm từ `.env` của cAI.
const googleFile = readEnvFile(resolve(repoRoot, process.env.CAI_GOOGLE_MCP_ENV_FILE || '.local/mcp_google/server.env'));
const googleVar = (name) => (process.env[name] ?? '').trim() || (googleFile[name] ?? '').trim();
const sharedToken = googleVar('CAI_GOOGLE_MCP_SHARED_TOKEN') || (readEnvFile(resolve(repoRoot, '.env')).CAI_GOOGLE_MCP_SHARED_TOKEN ?? '');
const googleMode = googleVar('CAI_GOOGLE_MCP_AUTH')
  || (['1', 'true'].includes(googleVar('CAI_GOOGLE_MCP_FAKE').toLowerCase()) ? 'fake' : '')
  || (googleVar('CAI_GOOGLE_SA_KEY_FILE') ? 'service_account' : '')
  || (googleVar('CAI_GOOGLE_MCP_CLIENT_ID') ? 'oauth' : '');
const withGoogle = !process.argv.includes('--no-google') && sharedToken !== '' && googleMode !== '';
if (!process.argv.includes('--no-google') && !withGoogle) {
  console.warn('[dev] bỏ qua mcp:google: cần CAI_GOOGLE_MCP_SHARED_TOKEN và một trong CAI_GOOGLE_MCP_CLIENT_ID (OAuth), '
    + 'CAI_GOOGLE_SA_KEY_FILE hoặc CAI_GOOGLE_MCP_FAKE=1 (xem docs/guides/google-drive-mcp-setup.md); '
    + 'trang Kết nối sẽ báo Google không truy cập được.');
}

// Server fleet-db: token chia sẻ từ shell hoặc `.env` của cAI; biến khác của server (file credentials/URL DB, nhật ký gọi
// tool, trần file của sandbox, `CAI_TRACING_ENABLED` — bật tracing thì server tắt nhật ký gọi tool, Spec 038) lấy từ
// shell, không có thì lấy từ `.env` của cAI.
const caiEnv = readEnvFile(resolve(repoRoot, '.env'));
const fleetVar = (name) => (process.env[name] ?? '').trim() || (caiEnv[name] ?? '').trim();
const fleetToken = fleetVar('CAI_FLEET_DB_MCP_SHARED_TOKEN');
const withFleet = !process.argv.includes('--no-fleet-db') && !process.argv.includes('--no-fleet') && fleetToken !== '';
const fleetEnv = Object.fromEntries(['CAI_FLEET_DB_MCP_SHARED_TOKEN', 'CAI_FLEET_DB_CREDENTIALS_FILE',
  'CAI_FLEET_DB_URL_A02', 'CAI_FLEET_DB_URL_A03', 'CAI_FLEET_DB_URL_A04', 'CAI_FLEET_DB_URL_A05',
  'CAI_FLEET_DB_URL_SHARED', 'CAI_FLEET_DB_CALL_LOG', 'CAI_SANDBOX_MAX_FILE_BYTES', 'CAI_TRACING_ENABLED']
  .map((name) => [name, fleetVar(name)]).filter(([, value]) => value !== ''));

// Telegram gateway (Spec 027): chỉ bật khi có bot token trong shell hoặc `.env` (secret, không in ra).
const telegramToken = (process.env.CAI_TELEGRAM_BOT_TOKEN ?? '').trim() || (caiEnv.CAI_TELEGRAM_BOT_TOKEN ?? '').trim();
const withTelegram = !process.argv.includes('--no-telegram') && telegramToken !== '';

// Số process worker (Spec 029 §1, ADR 007): shell > `.env`; trần theo kết nối DB (mỗi worker một pool SQLAlchemy +
// checkpointer) và bộ nhớ (mỗi worker một process Python + LangGraph).
const MAX_WORKER_COUNT = 8;
const workerCountRaw = (process.env.CAI_WORKER_COUNT ?? '').trim() || (caiEnv.CAI_WORKER_COUNT ?? '').trim();
const deploymentEnv = (process.env.CAI_ENV ?? '').trim() || (caiEnv.CAI_ENV ?? '').trim();
const workerCount = workerCountRaw === '' ? (deploymentEnv === 'local' ? 2 : 1) : Number(workerCountRaw);
if (!/^\d+$/.test(String(workerCount)) || workerCount < 1 || workerCount > MAX_WORKER_COUNT) {
  console.error(`[dev] CAI_WORKER_COUNT phải là số nguyên 1..${MAX_WORKER_COUNT} (đang là "${workerCountRaw}")`);
  process.exit(1);
}

const COLORS = { mcp: 35, google: 34, 'fleet-db': 95, api: 36, worker: 33, web: 32, telegram: 96 };
const SERVICES = [
  ...(withMcp ? [{ name: 'mcp', script: 'mcp:fixture', port: 8765 }] : []),
  ...(withGoogle ? [{ name: 'google', script: 'mcp:google', port: 8766,
    env: { CAI_GOOGLE_MCP_SHARED_TOKEN: sharedToken } }] : []),
  ...(withFleet ? [{ name: 'fleet-db', script: 'mcp:fleet-db', port: 8768, env: fleetEnv }] : []),
  { name: 'api', script: 'dev:api', port: 8000 },
  ...Array.from({ length: workerCount }, (_, index) => ({ name: `worker-${index + 1}`, color: 'worker', script: 'dev:worker' })),
  { name: 'web', script: 'dev:web', port: 5173 },
  ...(withTelegram ? [{ name: 'telegram', script: 'dev:telegram' }] : []),
];

const children = [];
let stopping = false;

function tag(name, color = name) {
  return process.stdout.isTTY ? `\x1b[${COLORS[color]}m[${name}]\x1b[0m` : `[${name}]`;
}

function killTree(child) {
  if (child.exitCode !== null) return;
  if (isWindows) spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
  else {
    try {
      process.kill(-child.pid, 'SIGTERM');
    } catch {
      child.kill('SIGTERM');
    }
  }
}

function stopAll(code) {
  if (stopping) return;
  stopping = true;
  console.log('[dev] dừng tất cả tiến trình…');
  for (const child of children) killTree(child);
  process.exit(code);
}

function isPortOpen(port) {
  return new Promise((done) => {
    const socket = connect({ host: '127.0.0.1', port });
    socket.once('connect', () => { socket.destroy(); done(true); });
    socket.once('error', () => { socket.destroy(); done(false); });
  });
}

async function waitForPort(name, port, timeoutMs = 60_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (stopping) return;
    if (await isPortOpen(port)) return;
    await new Promise((done) => setTimeout(done, 300));
  }
  console.error(`[dev] ${name} không mở cổng ${port} sau ${timeoutMs / 1000} giây`);
  stopAll(1);
}

function start({ name, script, color = name, env: extra = {} }) {
  const env = { ...process.env, ...extra };
  delete env.VIRTUAL_ENV;
  const child = spawn('npm', ['run', script], {
    cwd: repoRoot,
    env,
    shell: isWindows,
    detached: !isWindows,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  const forward = (stream, out) => {
    let buffer = '';
    stream.setEncoding('utf8');
    stream.on('data', (chunk) => {
      buffer += chunk;
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? '';
      for (const line of lines) if (line.trim()) out.write(`${tag(name, color)} ${line}\n`);
    });
  };
  forward(child.stdout, process.stdout);
  forward(child.stderr, process.stderr);
  child.on('exit', (code, signal) => {
    if (stopping) return;
    console.error(`[dev] ${name} dừng (exit ${code ?? signal}); dừng các tiến trình còn lại`);
    stopAll(1);
  });
  children.push(child);
}

for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, () => stopAll(0));

// Cổng đang bận thường là phiên cũ chưa dừng; báo rõ thay vì để từng tiến trình lỗi riêng.
const busy = [];
for (const service of SERVICES) {
  if (service.port && (await isPortOpen(service.port))) busy.push(`${service.name} (${service.port})`);
}
if (busy.length) {
  console.error(`[dev] cổng đang bận: ${busy.join(', ')}. Dừng phiên cũ rồi chạy lại.`);
  process.exit(1);
}

for (const service of SERVICES) {
  start(service);
  if (service.port && service.name !== 'web') await waitForPort(service.name, service.port);
}
if (!stopping) {
  console.log('[dev] đã khởi động: web http://localhost:5173 · API http://127.0.0.1:8000/docs · Ctrl+C để dừng tất cả');
}
