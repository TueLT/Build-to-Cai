/**
 * cAI trên Railway (Spec 105, ADR 019): toàn bộ hạ tầng của một môi trường Railway, áp bằng `railway config plan|apply`
 * (CLI >= 5.42.1, chạy trong thư mục repo đã `railway link`). Hướng dẫn: docs/deployment/railway/README.md.
 *
 *   web (Caddy, domain công khai) ──/api/*──▶ api ──▶ postgres (pgvector)      bucket `files` (blob)
 *                                 ──/oauth/*─▶ mcp-google|meta|tiktok|google-marketing ──▶ database cai_connectors
 *   worker ──▶ postgres, bucket, connector (mạng riêng `<service>.railway.internal`)
 *   db-admin: mỗi deploy dựng role + migrate, rồi chờ (shell quản trị)
 *
 * Mọi service build từ repo, nhánh `production` (deploy = đẩy một commit của main lên nhánh đó). Secret không nằm ở đây:
 * secrets.json liệt kê secret của từng service, khai bằng preserve() để apply không ghi đè giá trị
 * `python -m scripts.railway_secrets` đã đặt; service khác tham chiếu `${{<service>.<BIẾN>}}`.
 */
import { readFileSync } from "node:fs";

import { bucket, database, defineRailway, github, preserve, ref, service } from "railway/iac";

/** Tên partial: tài nguyên không khai ở đây (bucket PITR mà Railway tự tạo) không thuộc file này nên apply không xóa. */
export const partial = "cai";

export const REPO = "HoangPhong210703/vsf-cAI-prj";
export const BRANCH = "production";
export const REGION = "asia-southeast1-eqsg3a";
export const BUCKET_REGION = "sin";

/** Domain công khai của web (không có https://). Đặt ở đây khi đã chọn; `CAI_PUBLIC_HOST` ghi đè khi chạy lệnh. */
export const PUBLIC_HOST: string | null = null;

export const PORTS = {
  web: 8080,
  api: 8000,
  "mcp-google": 8766,
  "mcp-meta": 8770,
  "mcp-tiktok": 8771,
  "mcp-google-marketing": 8772,
  "mcp-web": 8773,
};

/** Tên và tiền tố env của connector, như connector_catalog của infra/terraform/modules/platform/connectors.tf. */
export const CONNECTORS = {
  "mcp-google": { script: "mcp_google", prefix: "CAI_GOOGLE_MCP", redirect: "/oauth/callback", oauth: true },
  "mcp-meta": { script: "mcp_meta", prefix: "CAI_META_MCP", redirect: "/oauth/meta/callback", oauth: true },
  "mcp-tiktok": { script: "mcp_tiktok", prefix: "CAI_TIKTOK_MCP", redirect: "/oauth/tiktok/callback", oauth: true },
  "mcp-google-marketing": {
    script: "mcp_google_marketing",
    prefix: "CAI_GOOGLE_MARKETING_MCP",
    redirect: "/oauth/google-marketing/callback",
    oauth: true,
  },
  "mcp-web": { script: "mcp_web", prefix: "CAI_WEB_MCP", redirect: null, oauth: false },
} as const;

export const POSTGRES_IMAGE = "ghcr.io/railwayapp-templates/postgres-ssl:17";
export const APP_DB_ROLES = { app: "cai_app", migrator: "cai_migrator", connector: "cai_connector" };
export const CONNECTOR_DATABASE = "cai_connectors";

type SecretSpec = { generate?: string; provide?: string; help?: string };
export const SECRETS: Record<string, Record<string, SecretSpec>> = Object.fromEntries(
  Object.entries(JSON.parse(readFileSync(new URL("./secrets.json", import.meta.url), "utf8"))).filter(
    ([name]) => !name.startsWith("$"),
  ),
) as Record<string, Record<string, SecretSpec>>;

export function publicHost(): string {
  const host = (process.env.CAI_PUBLIC_HOST ?? PUBLIC_HOST ?? "").trim();
  if (!/^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$/.test(host)) {
    throw new Error("Đặt PUBLIC_HOST trong .railway/railway.ts (hoặc CAI_PUBLIC_HOST) là domain của cAI, ví dụ app.example.com");
  }
  return host;
}

const secretsOf = (owner: string) => Object.fromEntries(Object.keys(SECRETS[owner]).map((name) => [name, preserve()]));
const refsTo = (owner: string, names: string[]) => Object.fromEntries(names.map((name) => [name, `\${{${owner}.${name}}}`]));

export default defineRailway((_ctx, project) => {
  const host = publicHost();
  const baseUrl = `https://${host}`;
  const source = github(REPO, { branch: BRANCH });
  const regions = { [REGION]: 1 };
  const backendBuild = { builder: "DOCKERFILE" as const, dockerfilePath: "Dockerfile.backend" };

  const postgres = database("postgres", "postgres", {
    image: POSTGRES_IMAGE,
    output: "DATABASE_URL",
    defaultMountPath: "/var/lib/postgresql/data",
    region: REGION,
  });
  const files = bucket("files", { region: BUCKET_REGION });

  const pgHost = "${{postgres.RAILWAY_PRIVATE_DOMAIN}}";
  const pgDatabase = "${{postgres.PGDATABASE}}";
  const dbUrl = (role: string, password: string, database: string) =>
    `postgresql://${role}:\${{db-admin.${password}}}@${pgHost}:5432/${database}`;
  const appDatabaseUrl = dbUrl(APP_DB_ROLES.app, "CAI_DB_APP_PASSWORD", pgDatabase);
  const migratorDatabaseUrl = dbUrl(APP_DB_ROLES.migrator, "CAI_DB_MIGRATOR_PASSWORD", pgDatabase);
  const connectorDatabaseUrl = dbUrl(APP_DB_ROLES.connector, "CAI_DB_CONNECTOR_PASSWORD", CONNECTOR_DATABASE);

  // Biến chung của mọi process Python (như common_environment của AWS, không OTel collector).
  const common = {
    CAI_ENV: "production",
    CAI_DEPLOYMENT_NAME: "railway",
    CAI_LOG_FORMAT: "json",
    CAI_OTEL_ENABLED: "false",
    CAI_DATA_DIR: "/tmp/cai-data",
    CAI_APP_BASE_URL: baseUrl,
  };

  // api, worker và db-admin (lệnh quản trị): như app_environment của AWS, thay KMS/Secrets Manager/S3.
  const app = {
    ...common,
    CAI_DATABASE_URL: appDatabaseUrl,
    CAI_MCP_DIRECTORY_FILE: "/app/configs/environments/railway/mcp-directory.yaml",
    CAI_GOOGLE_SIGNIN_REDIRECT_URI: `${baseUrl}/api/v1/auth/google/callback`,
    CAI_EMAIL_BACKEND: "disabled",
    CAI_DATA_KEY_PROVIDER: "env",
    CAI_SANDBOX_BACKEND: "off",
    CAI_BLOB_STORE: "s3",
    CAI_BLOB_S3_COMPAT: "basic",
    CAI_BLOB_S3_ADDRESSING: "virtual",
    CAI_BLOB_S3_BUCKET: ref(files, "BUCKET"),
    AWS_ACCESS_KEY_ID: ref(files, "ACCESS_KEY_ID"),
    AWS_SECRET_ACCESS_KEY: ref(files, "SECRET_ACCESS_KEY"),
    AWS_REGION: ref(files, "REGION"),
    AWS_ENDPOINT_URL_S3: ref(files, "ENDPOINT"),
  };
  const appSecrets = refsTo("api", Object.keys(SECRETS.api));
  const connectorTokens = Object.fromEntries(
    Object.entries(CONNECTORS).map(([name, connector]) => [
      `${connector.prefix}_SHARED_TOKEN`,
      `\${{${name}.${connector.prefix}_SHARED_TOKEN}}`,
    ]),
  );
  const always = { restartPolicyType: "ALWAYS" as const };

  const web = service("web", {
    source,
    build: { builder: "DOCKERFILE", dockerfilePath: "Dockerfile.web" },
    start: "caddy run --config /etc/caddy/Caddyfile.railway --adapter caddyfile",
    healthcheck: "/",
    regions,
    domains: [{ domain: host, port: PORTS.web }],
    deploy: always,
    env: { PORT: String(PORTS.web), CAI_BUILD_SHA: "${{RAILWAY_GIT_COMMIT_SHA}}" },
  });

  const api = service("api", {
    source,
    build: backendBuild,
    // Chỉ web gọi được api (api không có domain công khai), nên tin header proxy của mọi địa chỉ trong mạng riêng
    // (FORWARDED_ALLOW_IPS của uvicorn, đặt qua env để dấu `*` không phụ thuộc cách Railway tách start command).
    start: `uvicorn --factory api.main:create_app --host :: --port ${PORTS.api} --proxy-headers --timeout-graceful-shutdown 25 --no-server-header`,
    // Chỉ nhận traffic khi schema ở head (db-admin migrate xong); lần dựng đầu chờ cả build của db-admin.
    healthcheck: "/api/health/ready",
    healthcheckTimeout: 1200,
    regions,
    deploy: { ...always, drainingSeconds: 30 },
    env: {
      ...app,
      ...secretsOf("api"),
      ...connectorTokens,
      PORT: String(PORTS.api),
      FORWARDED_ALLOW_IPS: "*",
      CAI_TRUSTED_PROXY_HOPS: "1",
      // Máy tính của người dùng (Spec 173): api ghi địa chỉ relay này cho máy đã nối; worker (service khác) gọi tới
      // đó, nên phải là địa chỉ mạng riêng của api, không phải 127.0.0.1 mặc định. Relay nằm trong process: một bản sao.
      CAI_COMPUTER_RELAY_URL: `http://api.railway.internal:${PORTS.api}`,
    },
  });

  const worker = service("worker", {
    source,
    build: backendBuild,
    start: "python -m harness.coordination.supervisor",
    preDeploy: "python -m scripts.db_migrate --await-head --wait 1200",
    regions,
    // Lượt đang chạy có tối đa 120 giây sau SIGTERM để xong hoặc nhả lease (như stop_timeout của ECS).
    deploy: { ...always, preDeployTimeoutSeconds: 1500, drainingSeconds: 120 },
    env: {
      ...app,
      ...appSecrets,
      ...connectorTokens,
      CAI_WORKER_PROCESSES: "2",
      CAI_WORKER_HEARTBEAT_FILE: "/tmp/cai-worker-heartbeat",
    },
  });

  const dbAdmin = service("db-admin", {
    source,
    build: backendBuild,
    start: "sh scripts/railway_db_admin.sh",
    regions,
    deploy: { restartPolicyType: "ON_FAILURE", restartPolicyMaxRetries: 5 },
    env: {
      ...app,
      ...appSecrets,
      ...secretsOf("db-admin"),
      CAI_ADMIN_DATABASE_URL: migratorDatabaseUrl,
      CAI_DB_HOST: pgHost,
      CAI_DB_PORT: "5432",
      CAI_DB_NAME: pgDatabase,
      CAI_DB_MASTER_USERNAME: "${{postgres.PGUSER}}",
      CAI_DB_MASTER_PASSWORD: "${{postgres.PGPASSWORD}}",
      CAI_DB_MIGRATOR_USERNAME: APP_DB_ROLES.migrator,
      CAI_DB_APP_USERNAME: APP_DB_ROLES.app,
      CAI_DB_CONNECTOR_USERNAME: APP_DB_ROLES.connector,
      CAI_DB_CONNECTOR_DATABASE: CONNECTOR_DATABASE,
    },
  });

  const connectors = Object.entries(CONNECTORS).map(([name, connector]) => {
    const port = PORTS[name as keyof typeof PORTS];
    const env: Record<string, string | ReturnType<typeof preserve>> = {
      ...common,
      ...secretsOf(name),
      PORT: String(port),
      CAI_MCP_ALLOWED_HOSTS: `${name}.railway.internal:${port},${host}`,
    };
    if (connector.oauth) {
      Object.assign(env, {
        CAI_CONNECTOR_VAULT: "postgres",
        CAI_CONNECTOR_LEDGER_DSN: connectorDatabaseUrl,
        [`${connector.prefix}_REDIRECT_URI`]: `${baseUrl}${connector.redirect}`,
        [`${connector.prefix}_RETURN_URL`]: `${baseUrl}/connections`,
      });
    }
    if (name === "mcp-google") env.CAI_GOOGLE_MCP_AUTH = "oauth";
    return service(name, {
      source,
      build: backendBuild,
      start: `python /app/tools/${connector.script}/server.py --host :: --port ${port}`,
      healthcheck: "/healthz",
      regions,
      deploy: always,
      env,
    });
  });

  return project("cai", { resources: [postgres, files, web, api, worker, dbAdmin, ...connectors] });
});
