// Chạy cả platform local bằng một lệnh: `npm run dev:all`.
//
// Khởi động theo thứ tự các script có sẵn trong package.json:
//   1. `mcp:fixture` (cổng 8765): fixture MCP server (mục `servicedesk` của danh mục local); chỉ Template fixture test
//      `_sample_b` (backend/tests/fixtures) bind tool của nó. Bỏ qua bằng `--no-mcp` khi không dùng Template đó.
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
//   3b. `mcp:meta` (cổng 8770): MCP server Meta (Page, Instagram, quảng cáo; Spec 132). Chạy khi có token chia sẻ
//      `CAI_META_MCP_SHARED_TOKEN` (shell, `.local/mcp_meta/server.env` hoặc `.env` của cAI) và một chế độ: app Meta thật
//      (`CAI_META_APP_ID`) hoặc fake (`CAI_META_MCP_FAKE=1`); thiếu thì bỏ qua (không cảnh báo: chỉ Template marketing
//      cần). Biến khác server tự đọc từ file env riêng. Bỏ hẳn bằng `--no-meta`.
//   3c. `mcp:web` (cổng 8773): MCP server tìm và đọc web (Spec 124). Chạy khi có token chia sẻ `CAI_WEB_MCP_SHARED_TOKEN`
//      (shell hoặc `.env` của cAI); khóa `CAI_BRAVE_SEARCH_API_KEY` (không có thì web_search báo thiếu khóa, web_fetch vẫn
//      chạy) hoặc `CAI_WEB_MCP_FAKE=1` (dữ liệu tổng hợp). Bỏ hẳn bằng `--no-web-mcp`.
//   3d. `mcp:tiktok` (cổng 8771): MCP server TikTok (đăng video/ảnh, quảng cáo; Spec 133). Như Meta: token chia sẻ
//      `CAI_TIKTOK_MCP_SHARED_TOKEN` và app thật (`CAI_TIKTOK_CLIENT_KEY` hoặc `CAI_TIKTOK_ADS_APP_ID`) hoặc fake
//      (`CAI_TIKTOK_MCP_FAKE=1`), file env riêng `.local/mcp_tiktok/server.env`. Bỏ hẳn bằng `--no-tiktok`.
//   3e. `mcp:google-marketing` (cổng 8772): MCP server Google Ads, Analytics, YouTube, Search Console (Spec 134). Như
//      Meta: token chia sẻ `CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN` và OAuth client thật
//      (`CAI_GOOGLE_MARKETING_CLIENT_ID`) hoặc fake (`CAI_GOOGLE_MARKETING_MCP_FAKE=1`), file env riêng
//      `.local/mcp_google_marketing/server.env`. Bỏ hẳn bằng `--no-google-marketing`.
//   4. `dev:api` (cổng 8000), chờ cổng mở.
//   5. `dev:worker` × `CAI_WORKER_COUNT` process (Spec 029 §1; mặc định 2 khi `CAI_ENV=local`, 1 ở môi trường khác;
//      1..8, sai thì dừng). Log gắn nhãn [worker-1], [worker-2]…
//   6. `dev:web` (cổng 5173).
// Log của từng tiến trình được gắn tiền tố [mcp]/[google]/[fleet-db]/[meta]/[tiktok]/[marketing]/[api]/[worker-n]/[web]. Ctrl+C hoặc một tiến trình dừng
// bất thường sẽ dừng cả cây tiến trình (gồm tiến trình con của uvicorn --reload và Vite), không để sót.
// Cấu hình API/worker/web vẫn đọc từ `.env` như khi chạy từng script riêng.
//
// Chuẩn bị trước khi chạy (bỏ cả phần này bằng `--no-prepare`; mỗi bước nhanh khi không có gì để làm):
//   a. Phiên cũ còn sót: cổng 8000/5173/8765/8766/8768 đang bị tiến trình dev của chính repo này giữ (uvicorn api, Vite,
//      các MCP server của repo) hoặc còn worker `harness.coordination.runner` → dừng các tiến trình đó (chỉ khi command
//      line khớp chữ ký của repo; tiến trình lạ giữ cổng thì báo và dừng như cũ). Bỏ bằng `--no-cleanup`.
//   b. `db:up` (Postgres docker, idempotent) và `db:migrate` (alembic tới head). `--restore-db <file.dump>`: sau `db:up`,
//      đưa DB của `CAI_DATABASE_URL` về một bản `pg_dump -Fc` (pg_restore --clean, chỉ DB Postgres docker local) trước
//      khi migrate — dùng để tập lại kịch bản demo từ cùng một trạng thái (`npm run demo:reset`).
//   c. DB mock đội xe: chưa có `.local/fleet_db/credentials.env` thì chạy `fleet:db:setup -- --yes --drop-sqlite` một lần
//      (mất vài phút, cần ~2 GB đĩa; xóa SQLite tạm sau khi nạp); đã có thì không dựng lại. Bỏ bằng `--no-fleet-db`.
//   d. Sau khi MCP server mở cổng, org gốc chạy Template quản trị (Spec 087 §11, sửa 19/10/2026: org gốc chỉ giữ Template
//      và quản trị, việc chạy trong space). Seed target GSM mặc định có mặt thì `org-green-sm` được tạo từ Template khởi
//      đầu `templates/starter` (`org:create`, tên "Green SM", người trong `CAI_PEOPLE_FILE` hoặc
//      `configs/environments/local/people-green-sm.yaml`); DB cũ còn chạy `green_sm_fleet` ở org gốc thì chuyển sang
//      Template quản trị một lần (`--replace-template green_sm_fleet`: GSM ở lại làm định nghĩa, agent của nó tắt ở org
//      gốc, không xóa dữ liệu). Org đã chạy Template quản trị thì không đổi gì.
//   e. Seed Template khai trong `CAI_DEV_SEED` (`dir=org[=file slot | =definition]` cách nhau dấu phẩy; mặc định ở
//      `CAI_ENV=local`: `templates/green_sm_fleet=org-green-sm=definition`; `off` để tắt) — chỉ khi file Template (hoặc file
//      slot) đổi so với lần dev:all seed trước (ghi trong `.local/dev/seeded.json`). `=definition`: định nghĩa org gốc sở
//      hữu mà không chạy (`template:seed --definition-only`, version mới khi nội dung đổi). Có file slot / không có: org
//      chạy Template đó; chưa có Template → seed lần đầu, đã có → version mới (`--force-new-version`). DB là nguồn sự thật
//      (ADR 009): sửa trên UI được giữ tới khi file Template đổi. Bỏ bằng `--no-seed`.
//   f. Spec 089 (chỉ `CAI_ENV=local`): tạo org trống `org-new` từ Template khởi đầu `templates/starter` (`org:create`, admin
//      trong `configs/environments/local/people-new-org.yaml`) để thử luồng admin dựng org từ đầu. Org đã có Template thì bỏ
//      qua: không bao giờ seed lại, Template admin đã dựng được giữ. Tắt bằng `CAI_DEV_NEW_ORG=off` hoặc `--no-seed`.
//   g. Spec 087 §11 (chỉ `CAI_ENV=local`): mở space khai trong `CAI_DEV_SPACES` (file cách nhau dấu phẩy; mặc định
//      `configs/environments/local/spaces-green-sm.yaml`: space "Ban Quản lý đội xe" của org-green-sm) bằng `space:open
//      -- <file> --skip-existing`. Space đã có thì không mở lại; bước e vừa thêm version định nghĩa mới thì nâng space lên
//      version đó (`--upgrade`, như nút "Nâng lên vN"), không thì giữ version admin đã chọn. Tắt bằng `CAI_DEV_SPACES=off`
//      hoặc `--no-seed`.
import { spawn, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { connect } from 'node:net';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const isWindows = process.platform === 'win32';
const withMcp = !process.argv.includes('--no-mcp');
const prepare = !process.argv.includes('--no-prepare');
// `--dry-run`: chỉ in việc dọn phiên cũ và seed sẽ làm, không dừng/chạy gì.
const dryRun = process.argv.includes('--dry-run');
const restoreArg = process.argv.indexOf('--restore-db');
const restoreFile = restoreArg === -1 ? null : resolve(repoRoot, process.argv[restoreArg + 1] || '');
if (restoreFile && !existsSync(restoreFile)) {
  console.error(`[dev] --restore-db: không có file ${restoreFile}`);
  process.exit(1);
}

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

// Server Meta (Spec 132): như Google, biến của server lấy từ shell > file env riêng; token chia sẻ có thể lấy từ `.env`.
const metaFile = readEnvFile(resolve(repoRoot, process.env.CAI_META_MCP_ENV_FILE || '.local/mcp_meta/server.env'));
const metaVar = (name) => (process.env[name] ?? '').trim() || (metaFile[name] ?? '').trim();
const metaToken = metaVar('CAI_META_MCP_SHARED_TOKEN') || (caiEnv.CAI_META_MCP_SHARED_TOKEN ?? '').trim();
const metaMode = ['1', 'true'].includes(metaVar('CAI_META_MCP_FAKE').toLowerCase()) || metaVar('CAI_META_APP_ID') !== '';
const withMeta = !process.argv.includes('--no-meta') && metaToken !== '' && metaMode;

// Server tìm và đọc web (Spec 124): token, khóa Brave và cờ fake lấy từ shell > `.env`.
const caiVar = (name) => (process.env[name] ?? '').trim() || (caiEnv[name] ?? '').trim();
const webMcpEnv = Object.fromEntries(['CAI_WEB_MCP_SHARED_TOKEN', 'CAI_BRAVE_SEARCH_API_KEY', 'CAI_WEB_MCP_FAKE']
  .map((name) => [name, caiVar(name)]).filter(([, value]) => value !== ''));
const withWebMcp = !process.argv.includes('--no-web-mcp') && webMcpEnv.CAI_WEB_MCP_SHARED_TOKEN !== undefined;
// Server TikTok (Spec 133): như Meta.
const tiktokFile = readEnvFile(resolve(repoRoot, process.env.CAI_TIKTOK_MCP_ENV_FILE || '.local/mcp_tiktok/server.env'));
const tiktokVar = (name) => (process.env[name] ?? '').trim() || (tiktokFile[name] ?? '').trim();
const tiktokToken = tiktokVar('CAI_TIKTOK_MCP_SHARED_TOKEN') || (caiEnv.CAI_TIKTOK_MCP_SHARED_TOKEN ?? '').trim();
const tiktokMode = ['1', 'true'].includes(tiktokVar('CAI_TIKTOK_MCP_FAKE').toLowerCase())
  || tiktokVar('CAI_TIKTOK_CLIENT_KEY') !== '' || tiktokVar('CAI_TIKTOK_ADS_APP_ID') !== '';
const withTiktok = !process.argv.includes('--no-tiktok') && tiktokToken !== '' && tiktokMode;

// Server Google marketing (Spec 134): như Meta.
const marketingFile = readEnvFile(resolve(repoRoot, process.env.CAI_GOOGLE_MARKETING_MCP_ENV_FILE
  || '.local/mcp_google_marketing/server.env'));
const marketingVar = (name) => (process.env[name] ?? '').trim() || (marketingFile[name] ?? '').trim();
const marketingToken = marketingVar('CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN')
  || (caiEnv.CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN ?? '').trim();
const marketingMode = ['1', 'true'].includes(marketingVar('CAI_GOOGLE_MARKETING_MCP_FAKE').toLowerCase())
  || marketingVar('CAI_GOOGLE_MARKETING_CLIENT_ID') !== '';
const withMarketing = !process.argv.includes('--no-google-marketing') && marketingToken !== '' && marketingMode;

// Telegram gateway (Spec 027) là legacy từ 16/10/2026: không còn chạy cùng dev:all, kể cả khi `.env` có bot token.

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

const COLORS = {
  mcp: 35, google: 34, 'fleet-db': 95, meta: 94, tiktok: 91, marketing: 93, 'web-mcp': 96, api: 36, worker: 33,
  web: 32,
};
const SERVICES = [
  ...(withMcp ? [{ name: 'mcp', script: 'mcp:fixture', port: 8765 }] : []),
  ...(withGoogle ? [{ name: 'google', script: 'mcp:google', port: 8766,
    env: { CAI_GOOGLE_MCP_SHARED_TOKEN: sharedToken } }] : []),
  ...(withFleet ? [{ name: 'fleet-db', script: 'mcp:fleet-db', port: 8768, env: fleetEnv }] : []),
  ...(withMeta ? [{ name: 'meta', script: 'mcp:meta', port: 8770, env: { CAI_META_MCP_SHARED_TOKEN: metaToken } }] : []),
  ...(withWebMcp ? [{ name: 'web-mcp', script: 'mcp:web', port: 8773, env: webMcpEnv }] : []),
  ...(withTiktok ? [{ name: 'tiktok', script: 'mcp:tiktok', port: 8771,
    env: { CAI_TIKTOK_MCP_SHARED_TOKEN: tiktokToken } }] : []),
  ...(withMarketing ? [{ name: 'marketing', script: 'mcp:google-marketing', port: 8772,
    env: { CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN: marketingToken } }] : []),
  { name: 'api', script: 'dev:api', port: 8000 },
  ...Array.from({ length: workerCount }, (_, index) => ({ name: `worker-${index + 1}`, color: 'worker', script: 'dev:worker' })),
  { name: 'web', script: 'dev:web', port: 5173 },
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

// --- Chuẩn bị ---

/** Chạy một script npm, in log có nhãn [prep]; trả exit code. */
function runStep(label, script, args = []) {
  console.log(`[prep] ${label}…`);
  const env = { ...process.env };
  delete env.VIRTUAL_ENV;
  const result = spawnSync('npm', ['run', script, ...(args.length ? ['--', ...args] : [])],
    { cwd: repoRoot, env, shell: isWindows, stdio: 'inherit' });
  return result.status ?? 1;
}

/** `--restore-db`: pg_restore bản dump vào DB của `CAI_DATABASE_URL`, qua container Postgres của compose local. */
function restoreDatabase(file) {
  // Restore cần quyền chủ bảng: vai trò quản trị khi có (Spec 110), không thì URL của app (máy dev một vai trò).
  const url = new URL((process.env.CAI_ADMIN_DATABASE_URL || caiEnv.CAI_ADMIN_DATABASE_URL || process.env.CAI_DATABASE_URL
    || caiEnv.CAI_DATABASE_URL || '').replace(/^postgresql\+\w+:/, 'postgresql:'));
  const database = url.pathname.replace(/^\//, '');
  // Chỉ DB của Postgres docker local (cổng 5433 của compose); không bao giờ restore đè DB ở nơi khác.
  if (!['127.0.0.1', 'localhost'].includes(url.hostname) || url.port !== '5433' || !database) {
    console.error(`[prep] --restore-db chỉ dùng cho Postgres docker local (127.0.0.1:5433), CAI_DATABASE_URL đang trỏ ${url.host}`);
    return 1;
  }
  console.log(`[prep] restore DB ${database} ← ${relative(repoRoot, file)}…`);
  const result = spawnSync('docker', ['compose', '-f', 'infra/environments/local/compose.yaml', 'exec', '-T', 'postgres',
    'pg_restore', '-U', decodeURIComponent(url.username), '-d', database, '--clean', '--if-exists', '--no-owner'],
  { cwd: repoRoot, input: readFileSync(file), stdio: ['pipe', 'inherit', 'inherit'], maxBuffer: 1024 * 1024 * 1024 });
  return result.status ?? 1;
}

// Chữ ký command line của tiến trình dev do repo này chạy (dev:api, dev:worker, dev:web, các MCP server của repo).
const DEV_SIGNATURES = ['api.main:create_app', 'harness.coordination.runner', 'mcp_fixture', 'mcp_google',
  'mcp_fleet_db', 'mcp_meta', 'mcp_tiktok'];
// `vite` / `start-all.mjs` chỉ tính khi command line chứa đường dẫn repo này (tránh dừng dự án khác).
const normalizePath = (text) => text.toLowerCase().replaceAll('\\', '/');
const REPO_MARK = normalizePath(repoRoot);
const isDevProcess = (commandLine) => DEV_SIGNATURES.some((mark) => commandLine.includes(mark))
  || (['vite', 'start-all.mjs'].some((mark) => commandLine.includes(mark))
    && normalizePath(commandLine).includes(REPO_MARK));

/** Tiến trình đang chạy: [{pid, ppid, cmd}] (Windows qua CIM, nơi khác qua ps). */
function listProcesses() {
  if (isWindows) {
    const out = spawnSync('powershell', ['-NoProfile', '-Command',
      '[Console]::OutputEncoding=[Text.Encoding]::UTF8; '
      + 'Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress'],
    { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 }).stdout || '[]';
    // Command line có thể chứa ký tự điều khiển thô (JSON không hợp lệ): thay bằng khoảng trắng.
    const rows = JSON.parse(out.replace(/[ -]/g, ' '));
    return (Array.isArray(rows) ? rows : [rows]).map((row) => ({
      pid: row.ProcessId, ppid: row.ParentProcessId, cmd: row.CommandLine || '' }));
  }
  const out = spawnSync('ps', ['-eo', 'pid=,ppid=,args='], { encoding: 'utf8' }).stdout || '';
  return out.split('\n').filter(Boolean).map((line) => {
    const [, pid, ppid, cmd] = /^\s*(\d+)\s+(\d+)\s+(.*)$/.exec(line) || [];
    return { pid: Number(pid), ppid: Number(ppid), cmd: cmd || '' };
  });
}

/** PID đang nghe trên cổng (Windows: OwningProcess; nơi khác: lsof). */
function portOwners(port) {
  if (isWindows) {
    const out = spawnSync('powershell', ['-NoProfile', '-Command',
      `(Get-NetTCPConnection -LocalPort ${port} -State Listen -ErrorAction SilentlyContinue).OwningProcess`],
    { encoding: 'utf8' }).stdout || '';
    return out.split(/\s+/).filter(Boolean).map(Number);
  }
  const out = spawnSync('lsof', ['-t', `-iTCP:${port}`, '-sTCP:LISTEN'], { encoding: 'utf8' }).stdout || '';
  return out.split(/\s+/).filter(Boolean).map(Number);
}

function killPid(pid) {
  if (isWindows) spawnSync('taskkill', ['/pid', String(pid), '/T', '/F'], { stdio: 'ignore' });
  else {
    try { process.kill(pid, 'SIGTERM'); } catch { /* đã dừng */ }
  }
}

/** Dừng tiến trình dev của phiên cũ đang giữ cổng hoặc worker còn sót; trả danh sách cổng còn bận bởi tiến trình lạ. */
async function cleanupStale(ports) {
  const processes = listProcesses();
  const byPid = new Map(processes.map((item) => [item.pid, item]));
  const ancestors = new Set();
  for (let pid = process.pid; pid && byPid.has(pid); pid = byPid.get(pid).ppid) {
    if (ancestors.has(pid)) break;
    ancestors.add(pid);
  }
  const targets = new Map();
  const foreign = [];
  for (const port of ports) {
    if (!(await isPortOpen(port))) continue;
    let matched = false;
    for (const owner of portOwners(port)) {
      // Cha đã chết (uvicorn --reload): tiến trình con kế thừa socket vẫn mang PID của cha → tìm con khớp chữ ký.
      const candidates = byPid.has(owner) ? [byPid.get(owner)] : processes.filter((item) => item.ppid === owner);
      for (const item of candidates) {
        if (isDevProcess(item.cmd) && !ancestors.has(item.pid)) { targets.set(item.pid, item.cmd); matched = true; }
      }
    }
    if (!matched) foreign.push(port);
  }
  for (const item of processes) {
    if (item.cmd.includes('harness.coordination.runner') && !ancestors.has(item.pid)) targets.set(item.pid, item.cmd);
  }
  if (dryRun) {
    for (const [pid, cmd] of targets) console.log(`[dry-run] sẽ dừng PID ${pid}: ${cmd.slice(0, 140)}`);
    if (foreign.length) console.log(`[dry-run] cổng do tiến trình lạ giữ (không dừng): ${foreign.join(', ')}`);
    return;
  }
  if (targets.size) {
    console.log(`[prep] dừng ${targets.size} tiến trình dev của phiên cũ (giữ cổng hoặc worker còn sót)`);
    for (const pid of targets.keys()) killPid(pid);
    await new Promise((done) => setTimeout(done, 1500));
  }
  if (foreign.length) console.warn(`[prep] cổng ${foreign.join(', ')} do tiến trình không phải của dev:all giữ — không dừng`);
}

/** Digest nội dung thư mục Template (đường dẫn + nội dung, bỏ file ẩn/cache). */
function dirDigest(dir) {
  const hash = createHash('sha256');
  const walk = (current) => {
    for (const name of readdirSync(current).sort()) {
      if (name.startsWith('.') || name === '__pycache__') continue;
      const path = join(current, name);
      if (statSync(path).isDirectory()) walk(path);
      else hash.update(relative(dir, path).replaceAll('\\', '/')).update('\0').update(readFileSync(path)).update('\0');
    }
  };
  walk(dir);
  return hash.digest('hex');
}

// Spec 087 §11 (sửa 19/10/2026): GSM là định nghĩa của org gốc, chỉ space "Ban Quản lý đội xe" chạy nó.
const GSM_SEED = 'templates/green_sm_fleet=org-green-sm=definition';
const DEFINITION = 'definition';
// Org gốc của GSM chạy Template quản trị (bước d); DB cũ chạy `green_sm_fleet` ở org gốc thì chuyển một lần.
const GSM_ROOT = { org: 'org-green-sm', name: 'Green SM', replace: 'green_sm_fleet' };

function seedTargets() {
  const raw = (process.env.CAI_DEV_SEED ?? '').trim() || (caiEnv.CAI_DEV_SEED ?? '').trim();
  if (raw.toLowerCase() === 'off') return [];
  const spec = raw || (deploymentEnv === 'local' ? GSM_SEED : '');
  return spec.split(',').map((item) => item.trim()).filter(Boolean).map((item) => {
    const [dir, org, third = ''] = item.split('=').map((part) => part.trim());
    const definition = third === DEFINITION;
    return { dir, org, slots: definition ? '' : third, definition };
  }).filter(({ dir, org, slots }) => {
    if (!dir || !org || !existsSync(resolve(repoRoot, dir))) return false;
    if (slots && !existsSync(resolve(repoRoot, slots))) {
      console.warn(`[prep] bỏ qua seed ${dir} → ${org}: không có file slot ${slots}`);
      return false;
    }
    return true;
  });
}

/** Digest của lần seed: thư mục Template + file slot (đổi giá trị slot cũng seed lại). */
function seedDigest({ dir, slots }) {
  const digest = dirDigest(resolve(repoRoot, dir));
  if (!slots) return digest;
  return createHash('sha256').update(digest).update('\0').update(readFileSync(resolve(repoRoot, slots))).digest('hex');
}

/** Như runStep nhưng không chặn event loop (MCP server đang chạy, log của chúng vẫn được đọc). */
function runAsync(args, { capture = false } = {}) {
  return new Promise((done) => {
    const env = { ...process.env };
    delete env.VIRTUAL_ENV;
    const child = spawn('npm', ['run', ...args], { cwd: repoRoot, env, shell: isWindows,
      stdio: capture ? ['ignore', 'pipe', 'pipe'] : 'inherit' });
    let output = '';
    if (capture) {
      child.stdout.setEncoding('utf8').on('data', (chunk) => { output += chunk; });
      child.stderr.setEncoding('utf8').on('data', (chunk) => { output += chunk; });
    }
    child.on('exit', (code) => done({ status: code ?? 1, output }));
  });
}

const peopleFile = () => (process.env.CAI_PEOPLE_FILE ?? '').trim() || (caiEnv.CAI_PEOPLE_FILE ?? '').trim()
  || 'configs/environments/local/people-green-sm.yaml';
const printPrep = (output) =>
  process.stdout.write(output.split(/\r?\n/).filter((line) => line.trim()).map((line) => `[prep] ${line}\n`).join(''));

/** Bước d: org gốc của GSM chạy Template quản trị khi seed target GSM (định nghĩa) có mặt; idempotent. */
async function prepareGsmRoot() {
  if (!seedTargets().some((target) => target.definition && target.org === GSM_ROOT.org)) return;
  const { status, output } = await runAsync(['org:create', '--', '--org', GSM_ROOT.org, '--name', GSM_ROOT.name,
    '--people', peopleFile(), '--skip-existing', '--replace-template', GSM_ROOT.replace], { capture: true });
  printPrep(output);
  if (status !== 0) console.error(`[prep] org gốc ${GSM_ROOT.org} lỗi (exit ${status}); chạy tiếp với Template hiện có`);
}

/** Bước e. Trả true khi vừa thêm version định nghĩa mới (bước g nâng space lên version đó). */
async function seedChangedTemplates() {
  const stateDir = resolve(repoRoot, '.local', 'dev');
  const statePath = join(stateDir, 'seeded.json');
  const state = existsSync(statePath) ? JSON.parse(readFileSync(statePath, 'utf8')) : {};
  let newDefinition = false;
  for (const target of seedTargets()) {
    const { dir, org, slots, definition } = target;
    const key = `${dir}=${org}`;
    const digest = seedDigest(target);
    if (state[key] === digest) {
      console.log(`[prep] Template ${dir} (${org}) không đổi từ lần seed trước — bỏ qua`);
      continue;
    }
    let status;
    if (definition) {
      console.log(`[prep] seed định nghĩa ${dir} → ${org} (file Template đổi từ lần seed trước)…`);
      const result = await runAsync(['template:seed', '--', dir, '--org', org, '--definition-only'], { capture: true });
      printPrep(result.output);
      status = result.status;
      newDefinition ||= status === 0 && result.output.includes('Đã thêm định nghĩa');
    } else {
      // Lần đầu thử seed thường (org chưa có Template); org đã có thì tạo version mới.
      console.log(`[prep] seed Template ${dir} → ${org} (file Template đổi từ lần seed trước)…`);
      const base = ['template:seed', '--', dir, '--org', org, '--people', peopleFile(), ...(slots ? ['--slots', slots] : [])];
      const first = await runAsync([...base, '--skip-existing'], { capture: true });
      status = first.status;
      if (status === 0 && first.output.includes('Bỏ qua')) {
        console.log(`[prep] org ${org} đã có Template → tạo version mới`);
        status = (await runAsync([...base, '--force-new-version'])).status;
      } else {
        printPrep(first.output);
      }
    }
    if (status !== 0) {
      console.error(`[prep] seed ${dir} lỗi (exit ${status}); chạy tiếp với Template hiện có trong DB`);
      continue;
    }
    state[key] = digest;
    mkdirSync(stateDir, { recursive: true });
    writeFileSync(statePath, JSON.stringify(state, null, 2));
  }
  return newDefinition;
}

const NEW_ORG = { org: 'org-new', people: 'configs/environments/local/people-new-org.yaml' };
const newOrgEnabled = () => deploymentEnv === 'local'
  && ((process.env.CAI_DEV_NEW_ORG ?? '').trim() || (caiEnv.CAI_DEV_NEW_ORG ?? '').trim()).toLowerCase() !== 'off';

/** Bước e: org trống từ Template khởi đầu (Spec 089); `--skip-existing` nên org đã có thì không đổi gì. */
async function createNewOrg() {
  if (!newOrgEnabled()) return;
  const { status, output } = await runAsync(['org:create', '--', '--org', NEW_ORG.org, '--people', NEW_ORG.people,
    '--skip-existing'], { capture: true });
  printPrep(output);
  if (status !== 0) console.error(`[prep] tạo ${NEW_ORG.org} lỗi (exit ${status}); chạy tiếp không có org này`);
}

/** File space của bước f (Spec 087 §11); chỉ ở `CAI_ENV=local`. */
function spaceFiles() {
  if (deploymentEnv !== 'local') return [];
  const raw = (process.env.CAI_DEV_SPACES ?? '').trim() || (caiEnv.CAI_DEV_SPACES ?? '').trim();
  if (raw.toLowerCase() === 'off') return [];
  return (raw || 'configs/environments/local/spaces-green-sm.yaml').split(',').map((item) => item.trim())
    .filter((file) => file && existsSync(resolve(repoRoot, file)));
}

/** Bước g: mở space khai trong file; space đã có thì không mở lại, `upgrade` (vừa seed định nghĩa mới) thì nâng version. */
async function openSpaces(upgrade) {
  for (const file of spaceFiles()) {
    const { status, output } = await runAsync(['space:open', '--', file, '--skip-existing', ...(upgrade ? ['--upgrade'] : [])],
      { capture: true });
    printPrep(output);
    if (status !== 0) console.error(`[prep] mở space từ ${file} lỗi (exit ${status}); chạy tiếp không có space này`);
  }
}

const ports = SERVICES.filter((service) => service.port).map((service) => service.port);
if (prepare && !process.argv.includes('--no-cleanup')) await cleanupStale(ports);
if (dryRun) {
  const stateFile = resolve(repoRoot, '.local', 'dev', 'seeded.json');
  const state = existsSync(stateFile) ? JSON.parse(readFileSync(stateFile, 'utf8')) : {};
  if (seedTargets().some((target) => target.definition && target.org === GSM_ROOT.org)) {
    console.log(`[dry-run] org gốc ${GSM_ROOT.org}: tạo từ templates/starter nếu chưa có; đang chạy ${GSM_ROOT.replace} thì chuyển sang Template quản trị`);
  }
  for (const target of seedTargets()) {
    const changed = state[`${target.dir}=${target.org}`] !== seedDigest(target);
    const kind = target.definition ? ' (định nghĩa, org không chạy)' : target.slots ? ` (slot: ${target.slots})` : '';
    console.log(`[dry-run] Template ${target.dir} → ${target.org}${kind}: `
      + (changed ? 'sẽ seed (file đổi hoặc chưa seed bằng dev:all)' : 'không đổi, bỏ qua'));
  }
  if (newOrgEnabled()) console.log(`[dry-run] org trống ${NEW_ORG.org}: tạo từ templates/starter nếu chưa có Template`);
  for (const file of spaceFiles()) console.log(`[dry-run] space khai trong ${file}: mở nếu chưa có; nâng version khi vừa seed định nghĩa mới`);
  console.log(`[dry-run] fleet DB: ${existsSync(resolve(repoRoot, '.local', 'fleet_db', 'credentials.env')) ? 'đã có, không dựng lại' : 'sẽ chạy fleet:db:setup'}`);
  console.log(`[dry-run] dịch vụ sẽ chạy: ${SERVICES.map((service) => service.name).join(', ')}`);
  process.exit(0);
}

// Cổng đang bận thường là phiên cũ chưa dừng; báo rõ thay vì để từng tiến trình lỗi riêng.
const busy = [];
for (const service of SERVICES) {
  if (service.port && (await isPortOpen(service.port))) busy.push(`${service.name} (${service.port})`);
}
if (busy.length) {
  console.error(`[dev] cổng đang bận: ${busy.join(', ')}. Tiến trình giữ cổng không phải của dev:all; dừng nó rồi chạy lại.`);
  process.exit(1);
}

if (prepare) {
  if (runStep('Postgres (db:up)', 'db:up') !== 0) {
    console.error('[prep] không bật được Postgres (Docker Desktop đã chạy chưa?)');
    process.exit(1);
  }
  if (restoreFile && restoreDatabase(restoreFile) !== 0) {
    console.error('[prep] restore DB lỗi; dừng, không chạy stack trên DB dở dang');
    process.exit(1);
  }
  if (runStep('migrate DB (db:migrate)', 'db:migrate') !== 0) process.exit(1);
  if (withFleet && !existsSync(resolve(repoRoot, '.local', 'fleet_db', 'credentials.env'))) {
    console.log('[prep] chưa có DB mock đội xe: dựng lần đầu (vài phút, cần ~2 GB đĩa)');
    if (runStep('fleet:db:setup', 'fleet:db:setup', ['--yes', '--drop-sqlite']) !== 0) {
      console.error('[prep] dựng DB mock đội xe lỗi; fleet-db sẽ báo database_unavailable');
    }
  }
}

const seedAfter = prepare && !process.argv.includes('--no-seed') ? SERVICES.findIndex((service) => service.name === 'api') : -1;
for (const [index, service] of SERVICES.entries()) {
  // Seed cần MCP server đang chạy (discover manifest) và chạy trước API/worker để chúng dùng Template mới.
  if (index === seedAfter) {
    await prepareGsmRoot();
    const newDefinition = await seedChangedTemplates();
    await createNewOrg();
    await openSpaces(newDefinition);
  }
  start(service);
  if (service.port && service.name !== 'web') await waitForPort(service.name, service.port);
}
if (!stopping) {
  console.log('[dev] đã khởi động: web http://localhost:5173 · API http://127.0.0.1:8000/docs · Ctrl+C để dừng tất cả');
}
