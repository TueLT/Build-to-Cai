// Kiểm .railway/railway.ts không cần tài khoản Railway (Spec 105 §6): `npm test --prefix .railway`.
// Tham chiếu `${{service.BIẾN}}` trỏ tới service và biến có thật, secret chỉ khai bằng preserve(), cổng và tên service
// khớp Caddyfile.railway, danh mục MCP của Railway và connectors.tf của AWS.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { createRailwayContext, project } from "railway/iac";

process.env.CAI_PUBLIC_HOST = "cai.example.com";
const module = await import("./railway.ts");
const { CONNECTORS, PORTS, SECRETS, publicHost } = module;
const definition = await module.default(createRailwayContext({ environment: "production" }), project);

const repo = (path: string) => new URL(`../${path}`, import.meta.url);
const read = (path: string) => readFileSync(repo(path), "utf8");

type Variable = { type: string; value?: string; resource?: string; output?: string };
type Resource = {
  name: string;
  type: string;
  variables?: Record<string, Variable>;
  build?: { dockerfilePath?: string };
  deploy?: { startCommand?: string; preDeployCommand?: string[]; healthcheckPath?: string };
  networking?: { customDomains?: Record<string, { port?: number }> };
};
const resources = definition.resources as Resource[];
const byName = new Map(resources.map((resource) => [resource.name, resource]));
const services = resources.filter((resource) => resource.type === "service");

// Biến Railway tự cấp cho service/database (không cần khai).
const PROVIDED = new Set(["RAILWAY_PRIVATE_DOMAIN", "RAILWAY_PUBLIC_DOMAIN", "RAILWAY_GIT_COMMIT_SHA", "PORT"]);
const POSTGRES = new Set(["DATABASE_URL", "PGDATABASE", "PGHOST", "PGPASSWORD", "PGPORT", "PGUSER"]);
const BUCKET = new Set(["BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY", "REGION", "ENDPOINT"]);

test("khai đủ tài nguyên, một partial có tên", () => {
  assert.equal(module.partial, "cai");
  assert.deepEqual(
    [...byName.keys()].sort(),
    [
      "api",
      "db-admin",
      "files",
      "mcp-google",
      "mcp-google-marketing",
      "mcp-meta",
      "mcp-tiktok",
      "mcp-web",
      "postgres",
      "web",
      "worker",
    ],
  );
  assert.equal((byName.get("postgres") as unknown as { image: string }).image, "ghcr.io/railwayapp-templates/postgres-ssl:17");
});

test("mọi tham chiếu ${{...}} trỏ tới service và biến có thật", () => {
  for (const resource of services) {
    for (const [key, variable] of Object.entries(resource.variables ?? {})) {
      if (variable.type === "reference") {
        assert.equal(variable.resource, "bucket.files", `${resource.name}.${key}`);
        assert.ok(BUCKET.has(variable.output ?? ""), `${resource.name}.${key}`);
        continue;
      }
      for (const [, target, name] of (variable.value ?? "").matchAll(/\$\{\{\s*([\w-]+)\.(\w+)\s*\}\}/g)) {
        const where = `${resource.name}.${key} → ${target}.${name}`;
        if (target === "postgres") {
          assert.ok(POSTGRES.has(name) || PROVIDED.has(name), where);
          continue;
        }
        const owner = byName.get(target);
        assert.ok(owner && owner.type === "service", where);
        assert.ok(PROVIDED.has(name) || owner.variables?.[name] !== undefined, where);
      }
      for (const [, name] of (variable.value ?? "").matchAll(/\$\{\{\s*(\w+)\s*\}\}/g)) {
        assert.ok(PROVIDED.has(name), `${resource.name}.${key} → ${name}`);
      }
    }
  }
});

test("secret chỉ khai bằng preserve() ở service giữ nó, không có giá trị trong file", () => {
  for (const [owner, secrets] of Object.entries(SECRETS)) {
    const variables = byName.get(owner)?.variables ?? {};
    for (const name of Object.keys(secrets)) {
      assert.equal(variables[name]?.type, "preserve", `${owner}.${name}`);
      const spec = secrets[name];
      assert.ok(spec.generate ? ["hex32", "fernet", "base64-32"].includes(spec.generate) : spec.provide, name);
    }
  }
  const secretNames = new Set(Object.values(SECRETS).flatMap((secrets) => Object.keys(secrets)));
  for (const resource of services) {
    for (const [key, variable] of Object.entries(resource.variables ?? {})) {
      if (variable.type === "preserve") {
        assert.ok(SECRETS[resource.name]?.[key], `${resource.name}.${key}: preserve() mà không có trong secrets.json`);
      }
      if (variable.type === "literal" && /(SECRET|PASSWORD|TOKEN|_KEY)$/.test(key)) {
        assert.match(variable.value ?? "", /^\$\{\{[\w-]+\.\w+\}\}$/, `${resource.name}.${key} phải là tham chiếu`);
      }
      if (variable.type === "literal" && secretNames.has(key)) {
        assert.match(variable.value ?? "", /^\$\{\{[\w-]+\.\w+\}\}$/, `${resource.name}.${key}`);
      }
    }
  }
});

test("cổng, tên service và đường công khai khớp Caddyfile, danh mục MCP và connectors.tf", () => {
  const caddy = read("deploy/Caddyfile.railway");
  const upstreams = [...caddy.matchAll(/reverse_proxy ([\w-]+)\.railway\.internal:(\d+)/g)].map(([, name, port]) => [name, Number(port)]);
  assert.ok(upstreams.length >= 4);
  for (const [name, port] of upstreams) {
    assert.equal(PORTS[name as keyof typeof PORTS], port, `Caddyfile → ${name}`);
  }
  const directory = read("configs/environments/railway/mcp-directory.yaml");
  for (const [, name, port] of directory.matchAll(/url: http:\/\/([\w-]+)\.railway\.internal:(\d+)\/mcp/g)) {
    assert.ok(name in CONNECTORS, `danh mục → ${name}`);
    assert.equal(PORTS[name as keyof typeof PORTS], Number(port), `danh mục → ${name}`);
  }
  const terraform = read("infra/terraform/modules/platform/connectors.tf");
  for (const [name, connector] of Object.entries(CONNECTORS)) {
    const block = terraform.match(new RegExp(`"${name}" = \\{(.*?)\\n    \\}`, "s"))?.[1] ?? "";
    assert.match(block, new RegExp(`port\\s*=\\s*${PORTS[name as keyof typeof PORTS]}\\b`), name);
    assert.match(block, new RegExp(`env_prefix\\s*=\\s*"${connector.prefix}"`), name);
    if (connector.redirect) assert.match(block, new RegExp(`redirect\\s*=\\s*"${connector.redirect}"`), name);
    assert.ok(existsSync(repo(`tools/${connector.script}/server.py`)), name);
    const variables = byName.get(name)?.variables ?? {};
    assert.equal(variables.CAI_MCP_ALLOWED_HOSTS?.value, `${name}.railway.internal:${PORTS[name as keyof typeof PORTS]},cai.example.com`);
  }
});

test("build và lệnh chạy trỏ tới file có trong repo; api chờ schema, worker chờ trong pre-deploy", () => {
  for (const resource of services) {
    assert.ok(existsSync(repo(resource.build?.dockerfilePath ?? "missing")), resource.name);
  }
  assert.match(read("Dockerfile.web"), /COPY deploy\/Caddyfile\.railway \/etc\/caddy\/Caddyfile\.railway/);
  assert.match(byName.get("web")?.deploy?.startCommand ?? "", /--config \/etc\/caddy\/Caddyfile\.railway/);
  assert.deepEqual(byName.get("web")?.networking?.customDomains, { "cai.example.com": { port: PORTS.web } });
  assert.equal(byName.get("api")?.deploy?.healthcheckPath, "/api/health/ready");
  assert.deepEqual(byName.get("worker")?.deploy?.preDeployCommand, ["python -m scripts.db_migrate --await-head --wait 1200"]);
  assert.ok(existsSync(repo("backend/scripts/railway_db_admin.sh")));
  assert.equal(byName.get("db-admin")?.deploy?.startCommand, "sh scripts/railway_db_admin.sh");
  // Chỉ db-admin giữ URL của vai trò migration; api và worker chỉ có vai trò app.
  for (const name of ["api", "worker", ...Object.keys(CONNECTORS)]) {
    const values = Object.values(byName.get(name)?.variables ?? {}).map((variable) => variable.value ?? "");
    assert.ok(!values.some((value) => value.includes("CAI_DB_MIGRATOR_PASSWORD")), name);
  }
});

test("thiếu domain thì dừng với hướng dẫn", () => {
  const saved = process.env.CAI_PUBLIC_HOST;
  try {
    process.env.CAI_PUBLIC_HOST = "";
    assert.throws(() => publicHost(), /PUBLIC_HOST/);
    process.env.CAI_PUBLIC_HOST = "https://cai.example.com";
    assert.throws(() => publicHost(), /PUBLIC_HOST/);
  } finally {
    process.env.CAI_PUBLIC_HOST = saved;
  }
});

test("api và worker không đặt biến đã bỏ hay thông số tinh chỉnh (Spec 177 §2)", () => {
  const registry = read("backend/env_registry.py");
  const removedBlock = registry.split("REMOVED: dict[str, str] = {", 2)[1].split("\n}", 1)[0];
  const removed = [...removedBlock.matchAll(/^\s+"([A-Z][A-Z0-9_]+)":/gm)].map((match) => match[1]);
  const tuning = [...registry.matchAll(/^\s+([A-Z][A-Z0-9_]+)=_tuning\(/gm)].map((match) => match[1]);
  assert.ok(removed.includes("CAI_APPROVAL_TTL_HOURS") && tuning.includes("CAI_WORKER_POLL_SECONDS"));
  for (const name of ["api", "worker"]) {
    const variables = Object.keys(byName.get(name)?.variables ?? {});
    assert.deepEqual(variables.filter((key) => removed.includes(key) || tuning.includes(key)), [], name);
    for (const required of ["CAI_ENV", "CAI_DATABASE_URL", "OPENROUTER_API_KEY"]) assert.ok(variables.includes(required), `${name}: ${required}`);
  }
});
