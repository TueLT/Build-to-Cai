// Check E2 (plan production): chạy hành trình J1–J8 ở bốn project của playwright.journeys.config.ts (vi/en × desktop/
// điện thoại), mỗi project một lần Playwright riêng trên stack E2E riêng nên mỗi lần dựng DB E2E mới (hành trình ghi dữ
// liệu và kiểm số lần). Các project chạy song song, mỗi project một stack (tools/e2e/pool.mjs).
//
//   npm run test:e2e:journeys                                   # cả bốn project
//   npm run test:e2e:journeys -- --projects en-desktop,vi-phone # một số project
//   npm run test:e2e:journeys -- --jobs 1                       # lần lượt từng project (mặc định theo số CPU, tối đa 4)
//   npm run test:e2e:journeys -- --out .local/goal tests/e2e/mcp-tool.spec.ts   # thư mục report; còn lại chuyển cho Playwright
//
// Report JSON của từng project: <out>/playwright-journeys-<project>.json (`npm run goal:check` đọc để chấm E2); log của
// từng project: <out>/journeys-<project>.log; trace và ảnh của test hỏng: <out>/results-journeys-<project>/.
// Exit 0 khi mọi project chạy được và không test nào hỏng.
import { resolve } from 'node:path';
import { defaultJobs, parseJobs, repoRoot, runPool, summarize } from './pool.mjs';

export const PROJECTS = ['vi-desktop', 'en-desktop', 'vi-phone', 'en-phone'];

function parseArgs(argv) {
  const options = { projects: PROJECTS, out: resolve(repoRoot, '.local', 'journeys'), jobs: defaultJobs(), rest: [] };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--projects') options.projects = argv[++index].split(',').map((name) => name.trim()).filter(Boolean);
    else if (arg === '--out') options.out = resolve(argv[++index]);
    else if (arg === '--jobs') options.jobs = parseJobs(argv[++index]);
    else options.rest.push(arg);
  }
  const unknown = options.projects.filter((name) => !PROJECTS.includes(name));
  if (unknown.length) throw new Error(`Project không có: ${unknown.join(', ')} (có: ${PROJECTS.join(', ')})`);
  return options;
}

/** Job của pool cho một project hành trình (tools/e2e/all.mjs dùng chung). */
export function journeyJob(project, out, rest = []) {
  return {
    name: `journeys-${project}`,
    args: ['-c', 'playwright.journeys.config.ts', `--project=${project}`, ...rest],
    report: resolve(out, `playwright-journeys-${project}.json`),
  };
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  const started = Date.now();
  console.log(`Hành trình: ${options.projects.join(', ')}; ${options.jobs} stack cùng lúc`);
  const results = await runPool(options.projects.map((project) => journeyJob(project, options.out, options.rest)),
    { jobs: options.jobs, out: options.out });
  const code = summarize('Hành trình (E2)', results, started);
  console.log(`Report: ${options.out}`);
  process.exit(code);
}

if (resolve(process.argv[1] ?? '') === resolve(repoRoot, 'tools', 'e2e', 'journeys.mjs')) await main();
