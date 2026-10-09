import { expect, test } from '@playwright/test';
import { apiAs, composer, loginAs } from './support/workspace';

const SUPERVISOR = 'user-sample-manager';
const AGENT = 'stock-analyst';
const SKILL = 'stock-review';
const SKILL_NAME = 'Rà soát tồn kho theo kho';  // `name` của skill trong backend/tests/fixtures/templates/_sample/skills/stock-review.md

/**
 * Spec 011 §5 flow 3 (`_sample`): người giám sát thêm skill cho agent trong trang Tác tử → dùng
 * `/<skill>` trong chat → run dùng Template version mới. Model scripted báo skill được yêu cầu và
 * Template version mà run đã pin (tests/e2e/model-scripts/sample.json).
 */
test('thêm skill cho agent → dùng /skill trong chat → run pin Template version mới', async ({ page }) => {
  const api = await apiAs(SUPERVISOR);
  // Template mẫu seed sẵn skill cho agent; bỏ skill qua API để bước UI là "thêm" thật sự.
  const current = await (await api.get(`agents/${AGENT}/configuration`)).json();
  if (current.skill_ids.includes(SKILL)) {
    const removed = await api.post(`agents/${AGENT}/configuration-revisions`, {
      headers: { 'Idempotency-Key': `e2e-remove-${Date.now()}` },
      data: {
        expected_version: current.version, name: current.name, description: current.description, role: current.role,
        instructions: current.instructions, model_ref: current.model_ref,
        delegate_agent_ids: current.delegate_agent_ids, tool_ids: current.tool_ids, skill_ids: [],
      },
    });
    expect(removed.status(), await removed.text()).toBe(201);
  }
  const before = (await (await api.get('templates/current')).json()).version as number;

  await loginAs(page, SUPERVISOR);
  await page.getByRole('button', { name: 'Tác tử', exact: true }).click();
  await page.getByRole('navigation', { name: 'Agent', exact: true }).getByRole('button', { name: /Phân tích số liệu kho/ }).click();
  const form = page.getByRole('form', { name: 'Sửa cấu hình agent' });
  await expect(form.getByRole('heading', { name: 'Phân tích số liệu kho' })).toBeVisible();
  // Skill chọn bằng dropdown nhiều lựa chọn (tên skill của Template); mục đã chọn hiện thành chip.
  await form.getByRole('button', { name: 'Skill', exact: true }).click();
  const skill = form.getByRole('option', { name: new RegExp(SKILL_NAME) });
  await expect(skill).toHaveAttribute('aria-selected', 'false');
  await skill.click();
  const chosen = form.getByRole('list', { name: 'Skill đã chọn' });
  await expect(chosen).toContainText(SKILL_NAME);
  await form.getByRole('button', { name: 'Lưu và áp dụng' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Run mới sẽ dùng cấu hình này.' })).toBeVisible();
  await expect(chosen).toContainText(SKILL_NAME);

  // API: skill đã gán và Template có version mới.
  const saved = await (await api.get(`agents/${AGENT}/configuration`)).json();
  expect(saved.skill_ids).toContain(SKILL);
  const after = (await (await api.get('templates/current')).json()).version as number;
  expect(after).toBeGreaterThan(before);

  // Chat thử với agent vừa sửa; menu "/" liệt kê skill đang gán.
  await form.getByRole('button', { name: 'Mở chat thử' }).click();
  await expect(page).toHaveURL(/\/conversations\/(?!new)[^/]+$/);
  await composer(page).fill('/');
  const menu = page.getByRole('listbox', { name: 'Skill của agent' });
  await menu.getByRole('option', { name: new RegExp(`/${SKILL}`) }).click();
  await expect(composer(page)).toHaveValue(`/${SKILL} `);
  await composer(page).pressSequentially('rà soát kho-a từ 08/09 đến 10/09');
  await composer(page).press('Enter');

  // Kết luận của run: skill được yêu cầu áp dụng và run pin đúng Template version mới.
  const conclusion = page.getByRole('article', { name: 'Tin nhắn từ Phân tích số liệu kho' });
  await expect(conclusion).toContainText(`Skill được yêu cầu: ${SKILL}.`);
  await expect(conclusion).toContainText(`Template v${after}.`);
  await api.dispose();
});
