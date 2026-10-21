import { expect, test } from '@playwright/test';
import {
  apiAs, composer, editTemplateAgent, loginAs, newConversation, pickTemplateOptions, saveTemplate, switchPersona,
} from './support/workspace';

const ADMIN = 'user-sample-admin';
const SUPERVISOR = 'user-sample-manager';
const AGENT = 'stock-analyst';
const AGENT_NAME = 'Phân tích số liệu kho';
const SKILL = 'stock-review';

/**
 * Spec 011 §5 flow 3 (`_sample`): org-admin thêm skill cho agent trong trình sửa Template (sửa agent cần
 * `agent.configure`, người giám sát không tự có) → người giám sát dùng `/<skill>` trong chat → run dùng Template version
 * mới. Model scripted báo skill được yêu cầu và Template version mà run đã pin (tests/e2e/model-scripts/sample.json).
 */
test('thêm skill cho agent → dùng /skill trong chat → run pin Template version mới', async ({ page }) => {
  const api = await apiAs(ADMIN);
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

  // Trình sửa Template: mở khóa agent → chọn skill (chip "đã chọn") → lưu kèm ghi chú thành version mới.
  await loginAs(page, ADMIN);
  const agent = await editTemplateAgent(page, AGENT_NAME);
  await pickTemplateOptions(page, agent, 'Kỹ năng (skills)', [SKILL]);
  await expect(agent.getByRole('list', { name: 'Kỹ năng (skills) đã chọn' })).toContainText(SKILL);
  const after = await saveTemplate(page, 'E2E: thêm skill stock-review');
  expect(after).toBeGreaterThan(before);

  // API: skill đã gán và Template hiện hành là version vừa lưu.
  const saved = await (await api.get(`agents/${AGENT}/configuration`)).json();
  expect(saved.skill_ids).toContain(SKILL);
  expect((await (await api.get('templates/current')).json()).version).toBe(after);

  // Người giám sát chat với agent vừa sửa; menu "/" liệt kê skill đang gán.
  await switchPersona(page, SUPERVISOR, 'Trưởng vận hành kho');
  await newConversation(page, AGENT);
  await composer(page).fill('/');
  const menu = page.getByRole('listbox', { name: 'Skill của agent' });
  await menu.getByRole('option', { name: new RegExp(`/${SKILL}`) }).click();
  await expect(composer(page)).toHaveValue(`/${SKILL} `);
  await composer(page).pressSequentially('rà soát kho-a từ 08/09 đến 10/09');
  await composer(page).press('Enter');

  // Kết luận của run: skill được yêu cầu áp dụng và run pin đúng Template version mới.
  const conclusion = page.getByRole('article', { name: `Tin nhắn từ ${AGENT_NAME}` });
  await expect(conclusion).toContainText(`Skill được yêu cầu: ${SKILL}.`);
  await expect(conclusion).toContainText(`Template v${after}.`);
  await api.dispose();
});
