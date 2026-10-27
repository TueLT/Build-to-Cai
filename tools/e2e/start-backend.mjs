// Backend cho E2E (Spec 011 §5), do `webServer` của playwright.config.ts gọi khi chạy `npm run test:e2e`.
//
// 0. Chạy fixture MCP server tất định (tools/mcp_fixture, Spec 012 §6) trên loopback, cổng
//    CAI_E2E_MCP_PORT (mặc định 8765): Template fixture `_sample_b` bind tool MCP nên seed và run cần server này. Chạy MCP
//    server Google ở chế độ fake (tools/mcp_google, Spec 016, dữ liệu tổng hợp, không gọi Google) ở cổng
//    CAI_E2E_GOOGLE_PORT (mặc định 8766). Danh mục connector của E2E ghi ra .local/e2e/mcp-directory.yaml.
//    Server Google bắt buộc bearer token chia sẻ (Spec 018): mỗi lần chạy sinh một token ngẫu nhiên đặt vào
//    CAI_GOOGLE_MCP_SHARED_TOKEN của server và API/worker; luồng OAuth giả đưa trình duyệt về trang Kết nối
//    của web E2E (CAI_GOOGLE_MCP_RETURN_URL theo CAI_E2E_WEB_PORT). Server Meta chế độ fake (tools/mcp_meta, Spec 132,
//    Graph giả) ở cổng CAI_E2E_META_PORT (mặc định 8770) cho mục `meta-pages` và `meta-ads`, token chia sẻ riêng.
//    Server tìm và đọc web chế độ fake (tools/mcp_web, Spec 124, trang và kết quả tìm tổng hợp, không gọi mạng) ở cổng
//    CAI_E2E_WEB_MCP_PORT (mặc định 8773) cho mục `web`.
//    Server TikTok chế độ fake (tools/mcp_tiktok, Spec 133, TikTok giả) ở cổng CAI_E2E_TIKTOK_PORT (mặc định 8771) cho
//    mục `tiktok-content` và `tiktok-ads`, token chia sẻ riêng. Server Google marketing chế độ fake
//    (tools/mcp_google_marketing, Spec 134, Google giả) ở cổng CAI_E2E_GOOGLE_MARKETING_PORT (mặc định 8772) cho mục
//    `google-ads`, `google-analytics`, `youtube`, `search-console`, token chia sẻ riêng.
//    Google giả cho đăng nhập (tools/e2e/fake_google_signin.py, hành trình J1) ở cổng CAI_E2E_SIGNIN_PORT (mặc định
//    8768): API đặt CAI_GOOGLE_SIGNIN_FAKE_URL (chỉ nhận khi CAI_ENV=test) nên nút "Đăng nhập bằng Google" chạy đúng
//    luồng Spec 057/098 (PKCE, state, nonce, ID token ký RS256) mà không gọi Google. Client secret và session secret sinh
//    ngẫu nhiên mỗi lần chạy.
// 1. Dựng DB riêng (mặc định `cai_e2e` trên Postgres compose local): migrate head + seed Template fixture test
//    `_sample`, `_sample_b`, `_sample_debate` từ backend/tests/fixtures (tools/e2e/prepare_db.py).
// 2. Chạy API (uvicorn, cổng CAI_E2E_API_PORT, mặc định 8000) và worker với CAI_ENV=test, nhận diện tạm X-Dev-User và model
//    scripted (tests/e2e/model-scripts) — không gọi OpenAI; OPENAI_API_KEY bị xóa khỏi môi trường con.
// 3. `CAI_E2E_FAKE_PROVIDERS=1` (`npm run test:e2e:failover`, Spec 120 §6): worker dùng model thật trỏ provider giả trên
//    loopback (tools/e2e/fake_providers.py, cổng CAI_E2E_PROVIDER_PORT, mặc định 8767): OpenAI từ chối khóa (hoặc
//    `CAI_E2E_FAKE_OPENAI=down`: 503), Anthropic trả lời, nên mọi lượt chạy trên model dự phòng. Không gọi provider thật.
//    API nhận base URL của provider giả để kiểm khóa riêng của org (Spec 121) và cùng khóa chủ mã hóa local ngẫu nhiên
//    với worker; worker đọc lại khóa của org ở mỗi lượt (CAI_PROVIDER_KEY_CACHE_SECONDS=0).
// 4. Máy tính của agent (Spec 170–172, J8): site fixture tổng hợp (tools/e2e/computer_site.py) trên loopback cổng
//    CAI_E2E_COMPUTER_SITE_PORT (mặc định 8779); kịch bản model `tests/e2e/model-scripts/computer.json` mở địa chỉ
//    `shop.localhost:8779`, cổng khác thì script chép thư mục kịch bản vào thư mục trạng thái với cổng đã thay. Trình duyệt
//    của agent chạy backend local (Chromium của Playwright); loopback và cổng của site chỉ mở cho E2E (CAI_ENV=test).
// 5. Eval (Spec 123, `npm run eval`): `CAI_E2E_MODEL_SCRIPT` thay thư mục kịch bản model scripted, `CAI_E2E_STATE_DIR` thay
//    thư mục log/trạng thái (.local/e2e) để chạy song song với E2E. `CAI_E2E_LIVE_MODELS=1` (chỉ `npm run eval -- --live`):
//    worker gọi model thật bằng OPENAI_API_KEY/ANTHROPIC_API_KEY của tiến trình gọi (thiếu khóa nào thì provider đó tắt).
//    Kho file (CAI_DATA_DIR) của lần chạy ở `<thư mục trạng thái>/data`, xóa lúc bắt đầu như DB, nên các stack chạy song
//    song (tools/e2e/pool.mjs, mỗi stack một thư mục trạng thái) không đụng nhau.
// 6. Một tiến trình con dừng thì dừng cả hai; Playwright kết thúc cây tiến trình này sau khi test xong.
//    Log API/worker ghi vào <thư mục trạng thái>/backend.log (ngoài git); tiến trình con dừng bất thường thì in
//    phần cuối log ra stderr.
//
// Biến của deployment lấy giá trị khởi điểm từ .env.example, thông số tinh chỉnh theo mặc định trong code (Spec 177),
// rồi ghi đè phần riêng của E2E.
import { spawn, spawnSync } from 'node:child_process';
import { generateKeyPairSync, randomBytes } from 'node:crypto';
import { createWriteStream, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { connect } from 'node:net';
import { basename, dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const isWindows = process.platform === 'win32';
const DEFAULT_DATABASE_URL = 'postgresql://cai:cai-local-only@127.0.0.1:5433/cai_e2e';
const mcpPort = process.env.CAI_E2E_MCP_PORT ?? '8765';
// Cổng API của E2E; đổi khi 8000 đang bận (playwright.config.ts đọc cùng biến).
const apiPort = process.env.CAI_E2E_API_PORT ?? '8000';
const mcpOrigin = `http://127.0.0.1:${mcpPort}`;
const googlePort = process.env.CAI_E2E_GOOGLE_PORT ?? '8766';
const googleOrigin = `http://127.0.0.1:${googlePort}`;
const metaPort = process.env.CAI_E2E_META_PORT ?? '8770';
const metaOrigin = `http://127.0.0.1:${metaPort}`;
const webMcpPort = process.env.CAI_E2E_WEB_MCP_PORT ?? '8773';
const webMcpOrigin = `http://127.0.0.1:${webMcpPort}`;
const tiktokPort = process.env.CAI_E2E_TIKTOK_PORT ?? '8771';
const tiktokOrigin = `http://127.0.0.1:${tiktokPort}`;
const marketingPort = process.env.CAI_E2E_GOOGLE_MARKETING_PORT ?? '8772';
const marketingOrigin = `http://127.0.0.1:${marketingPort}`;
const webPort = process.env.CAI_E2E_WEB_PORT ?? '5173';
// Cổng site fixture mà kịch bản model trong repo ghi sẵn (computer.json).
const SCRIPTED_SITE_PORT = '8779';
const computerSitePort = process.env.CAI_E2E_COMPUTER_SITE_PORT ?? SCRIPTED_SITE_PORT;
const signinPort = process.env.CAI_E2E_SIGNIN_PORT ?? '8768';

function envExample() {
  const values = {};
  for (const line of readFileSync(resolve(repoRoot, '.env.example'), 'utf8').split(/\r?\n/)) {
    const match = /^([A-Z0-9_]+)=(.*)$/.exec(line.trim());
    if (match && match[2] !== '') values[match[1]] = match[2];
  }
  return values;
}

const adminDatabaseUrl = process.env.CAI_E2E_DATABASE_URL ?? DEFAULT_DATABASE_URL;
const appDatabaseUrl = (() => {
  const url = new URL(adminDatabaseUrl);
  url.username = 'cai_app_e2e';
  url.password = 'cai-app-e2e-only';
  return url.toString();
})();

const sessionSecret = `e2e-${randomBytes(24).toString('hex')}`;
// Spec 123: khóa provider thật chỉ khi eval live bật rõ ràng; lấy trước khi env con xóa khóa.
const liveModels = process.env.CAI_E2E_LIVE_MODELS === '1';
const liveKeys = Object.fromEntries(['OPENAI_API_KEY', 'ANTHROPIC_API_KEY']
  .filter((name) => liveModels && process.env[name]).map((name) => [name, process.env[name]]));

// Spec 168: khóa VAPID của lần chạy; web push chỉ tới dịch vụ push giả trên loopback của test (tests/e2e/notifications-push).
const vapidJwk = generateKeyPairSync('ec', { namedCurve: 'prime256v1' }).privateKey.export({ format: 'jwk' });
const vapidPublic = Buffer.concat([Buffer.from([4]), Buffer.from(vapidJwk.x, 'base64url'), Buffer.from(vapidJwk.y, 'base64url')])
  .toString('base64url');

const env = {
  ...process.env,
  ...envExample(),
  CAI_ENV: 'test',
  CAI_DEV_IDENTITY: '1',
  // Spec 110: API/worker chạy bằng vai trò app dưới row-level security như production (prepare_db tạo vai trò); migration,
  // seed và checkpoint bằng vai trò chủ bảng của DB E2E, không bao giờ vào DB dev của .env.example.
  CAI_DATABASE_URL: appDatabaseUrl,
  CAI_ADMIN_DATABASE_URL: adminDatabaseUrl,
  CAI_MODEL_PROVIDER: 'scripted',
  CAI_MODEL_SCRIPT: process.env.CAI_E2E_MODEL_SCRIPT ?? resolve(repoRoot, 'tests', 'e2e', 'model-scripts'),
  // People file của Template fixture test (người mẫu E2E đăng nhập; web E2E bật VITE_CAI_TEST_PERSONAS).
  CAI_PEOPLE_FILE: resolve(repoRoot, 'backend', 'tests', 'fixtures', 'people', 'people.yaml'),
  // Spec 020: stream chữ câu trả lời (mặc định chỉ bật ở local, Spec 177); journey kiểm `message.delta`.
  CAI_ANSWER_STREAMING: 'true',
  // Thư viện Template (Spec 162): danh mục test thêm mục `content_team` (không tool MCP, `signup: true`) để thêm vào org.
  CAI_TEMPLATE_CATALOG_DIRS: resolve(repoRoot, 'backend', 'tests', 'fixtures', 'catalog'),
  // Spec 140 §7 (north-star ER-3): trang Trợ giúp hiện link trạng thái khi deployment cấu hình (test chỉ kiểm link).
  CAI_STATUS_PAGE_URL: 'https://status.example.com',
  // Spec 167 §4: bộ duyệt tự động giả chỉ xét theo quy tắc duyệt (không gọi model; effect không có quy tắc vẫn chờ người).
  CAI_SCRIPTED_APPROVAL_REVIEWER: 'rules',
  // Worker poll ngắn để test không chờ lâu; lease vẫn phải lớn hơn nhịp poll.
  CAI_WORKER_POLL_SECONDS: process.env.CAI_E2E_WORKER_POLL_SECONDS ?? '0.2',
  // Fixture MCP server của E2E (Spec 012): URL cho binding `env:MCP_SERVICEDESK_URL`; allowlist là danh mục
  // connector của E2E (Spec 016, ghi bên dưới).
  MCP_SERVICEDESK_URL: `${mcpOrigin}/mcp`,
  CAI_GOOGLE_MCP_FAKE: '1',
  CAI_GOOGLE_MCP_AUTH: 'fake',
  CAI_GOOGLE_MCP_SHARED_TOKEN: `e2e-${randomBytes(16).toString('hex')}`,
  CAI_GOOGLE_MCP_RETURN_URL: `http://127.0.0.1:${webPort}/connections`,
  // Đăng nhập Google qua Google giả (J1); callback đi qua proxy Vite để cookie cùng origin với web E2E.
  CAI_GOOGLE_SIGNIN_CLIENT_ID: 'e2e-signin.apps.example.test',
  CAI_GOOGLE_SIGNIN_CLIENT_SECRET: `e2e-${randomBytes(16).toString('hex')}`,
  CAI_GOOGLE_SIGNIN_REDIRECT_URI: `http://127.0.0.1:${webPort}/api/v1/auth/google/callback`,
  CAI_GOOGLE_SIGNIN_FAKE_URL: `http://127.0.0.1:${signinPort}`,
  CAI_META_MCP_FAKE: '1',
  CAI_META_MCP_SHARED_TOKEN: `e2e-${randomBytes(16).toString('hex')}`,
  CAI_META_MCP_RETURN_URL: `http://127.0.0.1:${webPort}/connections`,
  CAI_WEB_MCP_SHARED_TOKEN: `e2e-${randomBytes(16).toString('hex')}`,
  CAI_TIKTOK_MCP_FAKE: '1',
  CAI_TIKTOK_MCP_SHARED_TOKEN: `e2e-${randomBytes(16).toString('hex')}`,
  CAI_TIKTOK_MCP_RETURN_URL: `http://127.0.0.1:${webPort}/connections`,
  CAI_GOOGLE_MARKETING_MCP_FAKE: '1',
  CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN: `e2e-${randomBytes(16).toString('hex')}`,
  CAI_GOOGLE_MARKETING_MCP_RETURN_URL: `http://127.0.0.1:${webPort}/connections`,
  // Spec 121, Spec 170 §4: khóa chủ mã hóa phong bì (khóa API riêng của org, hồ sơ trình duyệt, mật khẩu đã lưu của
  // máy tính agent); local, mỗi lần chạy một khóa mới.
  CAI_LOCAL_ENVELOPE_KEY: randomBytes(32).toString('base64'),
  // Spec 170 §6: trình duyệt của agent vào được site fixture trên loopback (chỉ CAI_ENV=local/test).
  CAI_COMPUTER_ALLOW_LOOPBACK: '1',
  CAI_COMPUTER_ALLOWED_PORTS: `80,443,${computerSitePort}`,
  // Spec 173 §3: worker tới phiên trên máy người dùng (cai-helper) qua relay của chính API E2E.
  CAI_COMPUTER_RELAY_URL: `http://127.0.0.1:${apiPort}`,
  // Spec 112 §4: khóa ký phiên cookie, mỗi lần chạy một khóa mới; test phiên Google (ST-5) chèn phiên bằng
  // tools/e2e/seed_session.py đọc khóa này ở .local/e2e/session-secret (không có đăng nhập Google thật trong E2E).
  CAI_SESSION_SECRET: sessionSecret,
  CAI_VAPID_PUBLIC_KEY: vapidPublic,
  CAI_VAPID_PRIVATE_KEY: vapidJwk.d,
  CAI_VAPID_SUBJECT: 'mailto:e2e@example.test',
  CAI_PUSH_ALLOWED_HOSTS: '127.0.0.1',
  // Đang dùng cAI thì push đợi 20 giây (đủ để "đã xem hội thoại" đóng thông báo trước), không phải 3 phút; vòng gửi
  // thông báo mỗi 2 giây thay vì 15 để test push không phải chờ vòng.
  CAI_NOTIFY_PUSH_DELAY_SECONDS: '20',
  CAI_NOTIFY_INTERVAL_SECONDS: '2',
  PYTHONUNBUFFERED: '1',
  PYTHONIOENCODING: 'utf-8',
};
delete env.CAI_KMS_KEY_ID;
delete env.OPENAI_API_KEY;
delete env.OPENAI_BASE_URL;
delete env.ANTHROPIC_API_KEY;
delete env.ANTHROPIC_BASE_URL;
delete env.VIRTUAL_ENV;
delete env.CAI_MCP_ALLOWED_SERVERS;
delete env.CAI_GOOGLE_SA_KEY_FILE;
delete env.CAI_GOOGLE_MCP_CLIENT_ID;
delete env.CAI_GOOGLE_MCP_CLIENT_SECRET;
delete env.CAI_GOOGLE_MCP_STORE_KEY;
delete env.CAI_META_APP_ID;
delete env.CAI_META_APP_SECRET;
delete env.CAI_META_MCP_STORE_KEY;
delete env.CAI_TIKTOK_CLIENT_KEY;
delete env.CAI_TIKTOK_CLIENT_SECRET;
delete env.CAI_TIKTOK_ADS_APP_ID;
delete env.CAI_TIKTOK_ADS_SECRET;
delete env.CAI_TIKTOK_MCP_STORE_KEY;
delete env.CAI_GOOGLE_MARKETING_CLIENT_ID;
delete env.CAI_GOOGLE_MARKETING_CLIENT_SECRET;
delete env.CAI_GOOGLE_MARKETING_MCP_STORE_KEY;

const uv = (args) => ['uv', ['run', '--directory', 'backend', ...args]];

const logDir = process.env.CAI_E2E_STATE_DIR ? resolve(process.env.CAI_E2E_STATE_DIR) : resolve(repoRoot, '.local', 'e2e');
mkdirSync(logDir, { recursive: true });
const started = Date.now();
const elapsed = () => `${((Date.now() - started) / 1000).toFixed(1)} s`;
env.CAI_DATA_DIR = resolve(logDir, 'data');
rmSync(env.CAI_DATA_DIR, { recursive: true, force: true });
mkdirSync(env.CAI_DATA_DIR, { recursive: true });
// Site fixture ở cổng khác cổng ghi trong kịch bản: chép kịch bản model với cổng của lần chạy này.
if (computerSitePort !== SCRIPTED_SITE_PORT && env.CAI_MODEL_SCRIPT) {
  const source = env.CAI_MODEL_SCRIPT;
  const files = statSync(source).isDirectory()
    ? readdirSync(source).filter((name) => name.endsWith('.json')).map((name) => resolve(source, name)) : [source];
  const scripts = resolve(logDir, 'model-scripts');
  rmSync(scripts, { recursive: true, force: true });
  mkdirSync(scripts, { recursive: true });
  for (const file of files) {
    writeFileSync(resolve(scripts, basename(file)), readFileSync(file, 'utf8')
      .replaceAll(`shop.localhost:${SCRIPTED_SITE_PORT}`, `shop.localhost:${computerSitePort}`), 'utf8');
  }
  env.CAI_MODEL_SCRIPT = scripts;
}
const logPath = resolve(logDir, 'backend.log');
writeFileSync(resolve(logDir, 'session-secret'), sessionSecret, { mode: 0o600 });
// Danh mục connector của E2E: các mục như local nhưng theo cổng E2E.
const directoryPath = resolve(logDir, 'mcp-directory.yaml');
writeFileSync(directoryPath, [
  'connectors:',
  '  - connector_id: servicedesk',
  '    name: Bàn dịch vụ (fixture)',
  '    description: Fixture MCP server tất định (E2E, dữ liệu tổng hợp).',
  `    url: ${mcpOrigin}/mcp`,
  '    risk_tier: R',
  // `_sample_b` bind tool ghi của fixture (Spec 022): mục phải cho ghi; giới hạn riêng để trang Kết nối hiển thị.
  '    allow_write: true',
  '    max_output_chars: 20000',
  '  - connector_id: google-workspace',
  '    name: Google Workspace',
  '    description: MCP server Google chế độ fake (E2E, dữ liệu tổng hợp, OAuth giả, không gọi Google).',
  `    url: ${googleOrigin}/mcp`,
  '    risk_tier: RX',
  '    auth_ref: env:CAI_GOOGLE_MCP_SHARED_TOKEN',
  // Spec 175: hai chế độ tài khoản; org trong E2E không có dòng chế độ nên theo mặc định Của từng người.
  '    org_oauth: true',
  '    user_oauth: true',
  '    default_account_mode: personal',
  // Spec 023: server có tool ghi (Sheets/Drive); Template chỉ dùng được qua effect đã duyệt.
  '    allow_write: true',
  // Spec 032: bản xem trước (dry-run) của tool ghi cho thẻ duyệt; kết quả HTML của sheets_read_rendered dài hơn 8000.
  '    preview_tool: sheets_preview_write',
  '    max_output_chars: 30000',
  // Spec 039: phạm vi thư mục theo agent (connector_scopes) gửi trong header của server Google.
  '    resource_scope: {kind: folders, header: X-Cai-Allowed-Folders}',
  // Spec 131 §5: trang chọn file giả của server Google (nút "Chọn file cho cAI").
  '    picker: true',
  // Spec 175: mục cũ của tài khoản cá nhân (tool `personal_*`), đã gộp vào google-workspace; ẩn, chỉ cho binding cũ.
  '  - connector_id: google-personal',
  '    name: Google Workspace cá nhân (cũ)',
  '    description: Mục cũ đã gộp vào Google Workspace (E2E, server fake).',
  `    url: ${googleOrigin}/mcp`,
  '    risk_tier: RX',
  '    auth_ref: env:CAI_GOOGLE_MCP_SHARED_TOKEN',
  '    user_oauth: true',
  '    listed: false',
  '    allow_write: true',
  '    picker: true',
  // Spec 132: một server Meta fake, hai mục tách bằng tool_prefixes.
  '  - connector_id: meta-pages',
  '    name: Facebook Page và Instagram',
  '    description: MCP server Meta chế độ fake (E2E, Graph giả, OAuth giả, không gọi Meta).',
  `    url: ${metaOrigin}/mcp`,
  '    risk_tier: RX',
  '    auth_ref: env:CAI_META_MCP_SHARED_TOKEN',
  '    org_oauth: true',
  '    allow_write: true',
  '    preview_tool: meta_pages_preview_write',
  '    tool_prefixes: [facebook_, instagram_, meta_pages_]',
  '    human_approval: true',
  '    timeout_seconds: 120',
  '  - connector_id: meta-ads',
  '    name: Quảng cáo Meta',
  '    description: Quảng cáo Meta trên server fake (E2E, tài khoản quảng cáo tổng hợp).',
  `    url: ${metaOrigin}/mcp`,
  '    risk_tier: RX',
  '    auth_ref: env:CAI_META_MCP_SHARED_TOKEN',
  '    org_oauth: true',
  '    allow_write: true',
  '    preview_tool: meta_ads_preview_write',
  '    tool_prefixes: [meta_ads_]',
  '    human_approval: true',
  '    timeout_seconds: 60',
  // Spec 124: tìm và đọc web trên dữ liệu tổng hợp (tools/mcp_web/fixtures/web.json).
  '  - connector_id: web',
  '    name: Tìm và đọc web',
  '    description: Tìm và đọc web trên server fake (E2E, trang tổng hợp, không gọi mạng).',
  `    url: ${webMcpOrigin}/mcp`,
  // Spec 111 §6: như danh mục thật, web_fetch chỉ mở URL đã thấy.
  '    url_args: [url]',
  '    risk_tier: R',
  '    auth_ref: env:CAI_WEB_MCP_SHARED_TOKEN',
  '    max_output_chars: 20000',
  '    timeout_seconds: 30',
  // Spec 133: một server TikTok fake, hai mục tách bằng tool_prefixes.
  '  - connector_id: tiktok-content',
  '    name: TikTok',
  '    description: MCP server TikTok chế độ fake (E2E, TikTok giả, OAuth giả, không gọi TikTok).',
  `    url: ${tiktokOrigin}/mcp`,
  '    risk_tier: RX',
  '    auth_ref: env:CAI_TIKTOK_MCP_SHARED_TOKEN',
  '    org_oauth: true',
  '    allow_write: true',
  '    preview_tool: tiktok_content_preview_write',
  '    tool_prefixes: [tiktok_content_, tiktok_profile, tiktok_videos_, tiktok_creator_, tiktok_publish_, tiktok_upload_, tiktok_post_]',
  '    human_approval: true',
  '    timeout_seconds: 120',
  '  - connector_id: tiktok-ads',
  '    name: Quảng cáo TikTok',
  '    description: Quảng cáo TikTok trên server fake (E2E, nhà quảng cáo tổng hợp).',
  `    url: ${tiktokOrigin}/mcp`,
  '    risk_tier: RX',
  '    auth_ref: env:CAI_TIKTOK_MCP_SHARED_TOKEN',
  '    org_oauth: true',
  '    allow_write: true',
  '    preview_tool: tiktok_ads_preview_write',
  '    tool_prefixes: [tiktok_ads_]',
  '    human_approval: true',
  '    timeout_seconds: 60',
  // Spec 134: một server Google marketing fake, bốn mục tách bằng tool_prefixes.
  '  - connector_id: google-ads',
  '    name: Google Ads',
  '    description: Google Ads trên server Google marketing fake (E2E, Google giả, OAuth giả, không gọi Google).',
  `    url: ${marketingOrigin}/mcp`,
  '    risk_tier: RX',
  '    auth_ref: env:CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN',
  '    org_oauth: true',
  '    allow_write: true',
  '    preview_tool: google_ads_preview_write',
  '    tool_prefixes: [google_ads_]',
  '    human_approval: true',
  '    timeout_seconds: 60',
  '  - connector_id: google-analytics',
  '    name: Google Analytics',
  '    description: GA4 trên server Google marketing fake (E2E, property tổng hợp).',
  `    url: ${marketingOrigin}/mcp`,
  '    risk_tier: R',
  '    auth_ref: env:CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN',
  '    org_oauth: true',
  '    tool_prefixes: [google_analytics_]',
  '    timeout_seconds: 60',
  '  - connector_id: youtube',
  '    name: YouTube',
  '    description: YouTube trên server Google marketing fake (E2E, kênh tổng hợp).',
  `    url: ${marketingOrigin}/mcp`,
  '    risk_tier: RX',
  '    auth_ref: env:CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN',
  '    org_oauth: true',
  '    allow_write: true',
  '    preview_tool: youtube_preview_write',
  '    tool_prefixes: [youtube_]',
  '    human_approval: true',
  '    timeout_seconds: 120',
  '  - connector_id: search-console',
  '    name: Search Console',
  '    description: Search Console trên server Google marketing fake (E2E, site tổng hợp).',
  `    url: ${marketingOrigin}/mcp`,
  '    risk_tier: R',
  '    auth_ref: env:CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN',
  '    org_oauth: true',
  '    tool_prefixes: [search_console_]',
  '    timeout_seconds: 60',
  '',
].join('\n'), 'utf8');
env.CAI_MCP_DIRECTORY_FILE = directoryPath;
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

function start(name, args, extraEnv = {}) {
  const child = spawn(...uv(args), { cwd: repoRoot, env: { ...env, ...extraEnv }, stdio: ['ignore', 'pipe', 'pipe'] });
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

/** Chờ cổng TCP nhận kết nối (fixture MCP server đã lắng nghe). */
async function waitForPort(port, timeoutMs = 30_000, label = 'fixture MCP server') {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const open = await new Promise((done) => {
      const socket = connect({ host: '127.0.0.1', port: Number(port) });
      socket.once('connect', () => { socket.destroy(); done(true); });
      socket.once('error', () => { socket.destroy(); done(false); });
    });
    if (open) return;
    await new Promise((done) => setTimeout(done, 200));
  }
  throw new Error(`${label} không lắng nghe cổng ${port}`);
}

start('mcp', ['python', '../tools/mcp_fixture/servicedesk_server.py', '--port', mcpPort]);
start('google', ['python', '../tools/mcp_google/server.py', '--port', googlePort, '--fake']);
start('signin', ['python', '../tools/e2e/fake_google_signin.py', '--port', signinPort]);
start('site', ['python', '../tools/e2e/computer_site.py', '--port', computerSitePort]);
start('meta', ['python', '../tools/mcp_meta/server.py', '--port', metaPort, '--fake']);
start('web', ['python', '../tools/mcp_web/server.py', '--port', webMcpPort, '--fake']);
start('tiktok', ['python', '../tools/mcp_tiktok/server.py', '--port', tiktokPort, '--fake']);
start('marketing', ['python', '../tools/mcp_google_marketing/server.py', '--port', marketingPort, '--fake']);
const fakeProviders = process.env.CAI_E2E_FAKE_PROVIDERS === '1';
const providerPort = process.env.CAI_E2E_PROVIDER_PORT ?? '8767';
if (fakeProviders) {
  start('providers', ['python', '../tools/e2e/fake_providers.py', '--port', providerPort,
    '--openai', process.env.CAI_E2E_FAKE_OPENAI ?? 'unusable']);
}
try {
  await waitForPort(mcpPort);
  await waitForPort(googlePort, 30_000, 'MCP server Google (fake)');
  await waitForPort(signinPort, 30_000, 'Google giả của đăng nhập');
  await waitForPort(computerSitePort, 30_000, 'site fixture máy tính agent');
  await waitForPort(metaPort, 30_000, 'MCP server Meta (fake)');
  await waitForPort(webMcpPort, 30_000, 'MCP server web (fake)');
  await waitForPort(tiktokPort, 30_000, 'MCP server TikTok (fake)');
  await waitForPort(marketingPort, 30_000, 'MCP server Google marketing (fake)');
  if (fakeProviders) await waitForPort(providerPort, 30_000, 'provider giả');
} catch (error) {
  console.error(`[e2e] ${error.message} (log: ${logPath})`);
  stopAll(1);
}

const prepare = spawnSync(...uv(['python', '../tools/e2e/prepare_db.py']), {
  cwd: repoRoot, env, stdio: 'inherit',
});
if (prepare.status !== 0) {
  console.error(`[e2e] dựng database E2E lỗi (exit ${prepare.status ?? prepare.signal})`);
  stopAll(1);
}
console.log(`[e2e] server fake và DB E2E sẵn sàng sau ${elapsed()}`);

// API chỉ nhận base URL (kiểm khóa riêng của org) và khóa Anthropic giả (để biết platform có khóa), không có khóa OpenAI:
// seed và API chạy như E2E thường (không embed bằng provider giả).
// Eval live: API biết platform có khóa nào (đổi model của org sang Claude cần khóa Anthropic), worker gọi model thật.
start('api', ['uvicorn', '--factory', 'api.main:create_app', '--host', '127.0.0.1', '--port', apiPort], liveModels ? {
  ...liveKeys,
} : fakeProviders ? {
  OPENAI_BASE_URL: `http://127.0.0.1:${providerPort}/v1`,
  ANTHROPIC_API_KEY: 'test-only-fake-anthropic',
  ANTHROPIC_BASE_URL: `http://127.0.0.1:${providerPort}`,
} : {});
start('worker', ['python', '-m', 'harness.coordination.runner'], liveModels ? {
  CAI_MODEL_PROVIDER: 'openai',
  CAI_MODEL_SCRIPT: '',
  ...liveKeys,
} : fakeProviders ? {
  CAI_PROVIDER_KEY_CACHE_SECONDS: '0',
  CAI_MODEL_PROVIDER: 'openai',
  CAI_MODEL_SCRIPT: '',
  OPENAI_API_KEY: 'test-only-fake-openai',
  OPENAI_BASE_URL: `http://127.0.0.1:${providerPort}/v1`,
  ANTHROPIC_API_KEY: 'test-only-fake-anthropic',
  ANTHROPIC_BASE_URL: `http://127.0.0.1:${providerPort}`,
} : {});

for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, () => stopAll(0));
