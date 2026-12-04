# SPEC 178 — Xóa Template GSM: repo tập trung vào nền tảng chung

> Lịch sử: quyết định xóa ở spec này được thay một phần bởi [Spec 179](179-restore-gsm-showcase.md), khôi phục GSM dưới
> dạng Template showcase độc lập và vẫn giữ `starter` làm mặc định.

- Trạng thái: **Draft, đã cài trên nhánh của PR** — owner (Project Lead) đã chốt hướng trong thread "Grill me to spec changes"
  và bảo bắt đầu cài; chờ owner review PR và full suite trên laptop.
- Issue/PR: PR spec của thread "Grill me to spec changes" (cùng Spec 174–177).
- Owner và nhóm phối hợp: Template + BE (test, script) + FE (người mẫu đăng nhập, test) + dev tooling (`tools/dev`,
  `package.json`) + tài liệu.
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead — duyệt hướng trong thread; văn bản chờ review PR.
- Nền: [Spec 028](028-fleet-mock-db-connector-and-sandbox-template.md) (DB mock đội xe, connector `fleet-db`),
  [Spec 087](087-template-definitions-and-spaces.md) §11 (GSM là định nghĩa của org gốc, space chạy nó),
  [Spec 089](089-new-org-admin-onboarding.md) (org trống `org-new` từ Template khởi đầu),
  [Spec 162](162-template-library.md) (thư viện Template), [Spec 113](113-org-data-export-deletion-and-retention.md)
  (xóa tổ chức), [Spec 176](176-knowledge-maps-replace-knowledge-bases.md), [Spec 177](177-config-out-of-env.md).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `e8ee634`.

## Hiện trạng (trước spec này)

- `templates/` có hai Template: `starter` (Template khởi đầu, dùng khi tự đăng ký) và `green_sm_fleet` (GSM: năm agent đội
  xe, phòng, routine, thẻ dashboard, corpus Drive, `library.yaml` với `sample: true`).
- GSM kéo theo:
  - connector `fleet-db`: server `tools/mcp_fleet_db`, bộ dựng DB mock `tools/fleet_db` (~0,9 GB khi dựng đủ), mục
    `fleet-db` trong `configs/environments/local/mcp-directory.yaml`, biến `CAI_FLEET_DB_*`;
  - người, slot và space demo: `configs/environments/local/people-green-sm.yaml`, `slots-green-sm.yaml`,
    `spaces-green-sm.yaml`; 10 biến `GSM_DRIVE_*`;
  - ba model `model-gsm-orchestrator`, `model-gsm-specialist`, `model-gsm-notify` trong `configs/models.json`;
  - `npm run dev:all` (`tools/dev/start-all.mjs`): dựng DB mock (`fleet:db:setup`), chạy `mcp:fleet-db`, seed `org-green-sm`
    (`GSM_SEED`, `GSM_ROOT`, `CAI_DEV_SEED`) và space "Ban Quản lý đội xe";
  - bảy script `fleet:*` và `mcp:fleet-db`, `dev:reset-test` (`fleet:clock`), `demo:reset` +
    `tools/demo/reset_onboard_demo.py`;
  - bước seed GSM khi deploy: `infra/environments/production/deploy.sh`, `.github/workflows/cd.yml`;
  - người mẫu đăng nhập `user-fleet-*` (`apps/web/src/api/identities.ts`);
  - test: khoảng 15 file backend dùng Template, server hoặc DB của GSM (`backend/tests/fleet_support.py` và các file dùng nó),
    test web đọc file của Template (`gsmReadinessCard.test.ts`, `LibraryView.test.tsx`…), hai E2E mở
    `/library/catalog/green_sm_fleet` (`tests/e2e/library.spec.ts`, `tests/e2e/a11y.spec.ts`).
- Code sản phẩm (`backend/`, `apps/web/src/` trừ test) không phụ thuộc GSM; chỉ còn ví dụ trong comment.
- E2E dùng Template fixture (`backend/tests/fixtures/templates/_sample*`, danh mục fixture `content_team`), không dùng GSM.

Owner: "Gsm is only created to serve the demo and the demo is over so we can delete that template", tập trung vào ứng dụng
chung của nền tảng.

## Mục tiêu

1. Repo không còn Template GSM và mọi thứ chỉ GSM dùng.
2. `npm run dev:all` chỉ seed org trống `org-new` từ Template khởi đầu; không dựng DB mock, không cần 2 GB đĩa.
3. Thư viện Template của deployment chỉ còn Template khởi đầu (thêm Template mẫu mới là việc riêng).
4. Không mất độ phủ test của tính năng nền tảng mà GSM đang là ví dụ duy nhất.

## Ngoài phạm vi

- Dữ liệu của DB đang chạy (prod `cai_r228`, DB local của owner): không migration, không xóa org `org-green-sm`.
- Spec, review, ADR cũ nhắc GSM: giữ làm lịch sử.
- Viết Template mẫu thay GSM.
- Deploy (prod đang đóng băng; Railway chưa dựng).

## Thiết kế

```mermaid
flowchart LR
  subgraph del["Xóa"]
    t1["templates/green_sm_fleet"]
    t2["tools/fleet_db, tools/mcp_fleet_db, mục fleet-db"]
    t3["người, slot, space demo; GSM_DRIVE_*"]
    t4["model-gsm-* trong models.json"]
    t5["test và script chỉ cho GSM"]
  end
  subgraph keep["Giữ, đổi mặc định"]
    k1["dev:all chỉ seed org-new"]
    k2["script reset và mở space: mặc định org-new"]
    k3["E2E dùng danh mục fixture content_team"]
  end
  subgraph same["Không đổi"]
    s1["code sản phẩm"]
    s2["dữ liệu DB đang chạy"]
    s3["spec và ADR cũ"]
  end
```

### §1 Xóa

- `templates/green_sm_fleet/` (cả `library.yaml`).
- `tools/fleet_db/`, `tools/mcp_fleet_db/`; mục `fleet-db` trong `configs/environments/local/mcp-directory.yaml`; dòng
  `mcp_fleet_db` trong danh sách server của `tools/dev/start-all.mjs` (bước dọn cổng/tiến trình).
- `configs/environments/local/people-green-sm.yaml`, `slots-green-sm.yaml`, `spaces-green-sm.yaml`.
- `model-gsm-orchestrator`, `model-gsm-specialist`, `model-gsm-notify` trong `configs/models.json`; sửa `note` của
  `model-admin-assistant` (bỏ "cùng model với gsm-admin-assistant").
- `package.json`: `mcp:fleet-db`, bảy script `fleet:*`, `dev:reset-test`, `demo:reset`. Xóa
  `tools/demo/reset_onboard_demo.py` (dựng lại bản demo onboarding của GSM).
- Biến: `GSM_DRIVE_*` (10), `CAI_FLEET_DB_MCP_SHARED_TOKEN`, `CAI_FLEET_DB_CREDENTIALS_FILE`, `CAI_FLEET_DB_CALL_LOG`,
  `CAI_DEV_SEED` khỏi `.env.example` và code đọc chúng (Spec 177 ghi vào `REMOVED`).
- Bước "Seed Template green_sm_fleet" trong `infra/environments/production/deploy.sh` và `.github/workflows/cd.yml` (chỉ sửa
  file; không chạy deploy, không chạy workflow).

### §2 `npm run dev:all`

- `tools/dev/start-all.mjs`: bỏ `GSM_SEED`, `GSM_ROOT`, bước dựng DB mock, tiến trình `fleet-db`, cờ `--no-fleet-db`/`--no-fleet`,
  `CAI_DEV_SEED`, bước mở space từ `spaces-green-sm.yaml`. Còn lại: migrate, server MCP của repo, API, worker, web, và tạo
  `org-new` từ `templates/starter` (Spec 089, bước f hiện có). Docstring đầu file và `--dry-run` cập nhật theo.
- DB local cũ đã có `org-green-sm`: không đụng tới. Org đó còn trong DB nhưng agent dùng `fleet-db` hoặc `model-gsm-*` báo lỗi
  cấu hình khi chạy; người dùng local xóa bằng Cài đặt › Dữ liệu (Spec 113) nếu muốn.

### §3 Script dùng chung

- `backend/scripts/reset_demo.py`: mặc định chỉ `org-new` (bỏ `org-green-sm` và space con).
- `backend/scripts/clear_conversations.py`, `backend/scripts/reset_template_tests.py`: ví dụ trong docstring dùng `org-new`.
- `backend/scripts/open_spaces.py`: file space là đối số bắt buộc (không còn file mặc định của GSM).
- `backend/template/cli.py`, `backend/template/people.py`: docstring trỏ `people-new-org.yaml` thay cho file của GSM.
- Comment lấy GSM làm ví dụ (`backend/harness/runtime/activity.py`, `backend/integrations/mcp_directory.py`,
  `tools/mcp_google/server.py`, `backend/tests/fixtures/people/people.yaml`): đổi ví dụ cho trung tính. Tên thư mục giả của
  server Google giả trong E2E (`connections-picker.spec.ts`, `default-scopes.spec.ts`) là dữ liệu tổng hợp, giữ.

### §4 Web

- `apps/web/src/api/identities.ts`: bỏ nhóm người mẫu `user-fleet-*` (org `org-green-sm`) và người "chờ onboard"
  (`ONBOARDING_PEOPLE`, chỉ có người của GSM; `LoginView.tsx` bỏ nhánh đó và chuỗi `auth.pendingOnboard`); màn đăng nhập mẫu
  còn admin của `org-new` và người của Template fixture khi chạy test (`testPersonas.ts`). Cập nhật `identities.test.ts`,
  `LoginView.test.tsx`.
- Xóa `apps/web/src/components/workspace/intelligent/gsmReadinessCard.test.ts` (đọc file thẻ của GSM).
- Test đọc file hoặc id của Template GSM (`LibraryView.test.tsx`, `ConnectionsView.test.tsx`, `TemplateUpdateCard.test.tsx`,
  `adminAssistant.test.tsx`) đổi sang Template khởi đầu hoặc dữ liệu tổng hợp. Test chỉ dùng chuỗi kiểu `gsm-…` làm dữ liệu mẫu
  không bắt buộc đổi.
- Comment nhắc GSM trong code sản phẩm (`displayText.ts`, `identityDisplay.tsx`, `connectorLogo.tsx`, `LoginView.tsx`,
  `types/cai-workspace.ts`) đổi ví dụ cho trung tính.

### §5 Test backend và E2E

- Xóa: `backend/tests/fleet_support.py`, `backend/tests/unit/test_green_sm_template.py`,
  `backend/tests/unit/test_fleet_db_server.py`, `test_fleet_db_shift.py`, `test_fleet_db_shift_daily.py`,
  `backend/tests/integration/test_green_sm_flow.py`, `test_fleet_db.py`, `test_fleet_db_metrics.py`, `test_fleet_db_shift.py`;
  fixture DB đội xe trong `backend/tests/integration/conftest.py`; mục `green_sm_fleet` trong
  `backend/tests/template_fixtures.py` (`FIXTURE_ORGS`, `FIXTURE_SLOTS`).
- `PERSONAL_ENTRY`, `PERSONAL_ID` chuyển sang `backend/tests/mcp_support.py` (đang dùng ở `test_create_org.py`,
  `test_spaces.py`, `test_starter_template.py`).
- Sửa để không cần GSM: `test_prompt_guardrails.py` (bỏ `fleet_db_session`, quét Template khởi đầu và fixture),
  `test_langsmith_tracing.py` (bỏ ca nhật ký gọi của `fleet-db`), `test_library.py`, `test_library_catalog.py`,
  `test_office_skills_sandbox.py`, `test_office_scripts.py` (skill văn phòng giờ ở Template khởi đầu, §7),
  `test_self_signup.py`, `test_connector_directory.py`, `test_template_definitions.py`, `test_telegram_gateway.py`,
  `tests/rls_system_scopes.py` (bỏ dòng của `reset_onboard_demo.py`).
- Xóa `backend/tests/integration/test_export_reuse_flow.py` (chạy worker với `fleet-db` thật): tái dùng kết quả export đã
  có test unit `test_tool_memo.py`.
- Danh mục fixture thêm mục mẫu `backend/tests/fixtures/catalog/ops_sample` (`sample: true`, không dùng khi đăng ký): hai
  agent có vị trí, quy ước `AGENTS.md`, hai skill, hai routine, slot thư mục, connector MCP `ops-db` có tool ghi nhưng không
  có trong danh mục MCP. Nó thay GSM trong các ca thẻ "Mẫu", trang chi tiết đầy đủ, lọc theo loại, routine bắt đầu tắt và
  "connector không discover được thì không thêm được" (`test_library.py`, E2E `library.spec.ts`).
- Giữ độ phủ: tính năng mà GSM là ví dụ thật duy nhất (phòng `rooms.yaml`, thẻ `artifacts/`, slot thư mục Drive, routine đầu
  ca) phải còn test riêng. `test_rooms.py`, `test_template_artifacts.py`, `test_template_definitions.py`, `test_artifacts.py`
  đã dựng Template tạm từ fixture `_sample`, không đọc GSM, nên không cần thêm vào fixture.
- E2E: `tests/e2e/library.spec.ts` và `tests/e2e/a11y.spec.ts` mở `/library/catalog/ops_sample` thay cho
  `/library/catalog/green_sm_fleet`.

### §6 Tài liệu

- Xóa `docs/guides/demo-script-gsm.md`.
- Sửa phần GSM: `README.md`, `AGENTS.md`, `apps/web/PRODUCT.md`, `docs/development.md` (dev:all, DB mock), `docs/scope.md`,
  `docs/guides/template-guide.md` (ví dụ dùng Template khởi đầu), `docs/guides/google-workspace-setup.md` (bỏ phần slot
  Drive của GSM), `docs/guides/onboarding-tester.md`, `docs/test-plans/intelligent-workspace.md`, `docs/ux/plan.md`,
  `docs/deployment/vm_requirements.md` (bỏ 2 GB cho DB mock), `docs/implementation/platform-core.md`.
- `docs/demo/`, `docs/implementation/` còn lại, spec, review, ADR: giữ làm lịch sử.

### §7 Skill chung của GSM chuyển sang Template khởi đầu

GSM giữ các skill không gắn đội xe mà Template khởi đầu chưa có. Chúng chuyển sang `templates/starter/skills/` (ví dụ đội xe
đổi cho trung tính), để admin gắn cho agent mới khi agent có đủ `required_tools` (skill `setting-up-org` liệt kê chúng):
`analyzing-data`, `creating-docx`, `creating-pptx`, `creating-xlsx`, `filing-tickets`, `filling-document-templates`,
`managing-conversation-files`, `planning-work`, `remembering`, `rendering-artifacts`, `scheduling-routines`. Không chuyển
`scheduling-meetings` (cần tool `calendar_*` mà Template khởi đầu không bind) và các skill chỉ của đội xe (chỉ số, dashboard,
cảnh báo đầu ca). Test skill văn phòng (`test_office_scripts.py`, `test_office_skills_sandbox.py`) đọc thư mục skill của
Template khởi đầu.

## Quyết định

1. **Xóa hẳn Template GSM** và mọi thứ chỉ nó dùng (owner: demo đã xong, tập trung vào nền tảng chung).
2. **Không đụng dữ liệu** của DB đang chạy: không migration, không tự xóa `org-green-sm`; xóa org là việc của người quản trị
   deployment (Spec 113).
3. **`dev:all` chỉ seed `org-new`** từ Template khởi đầu.
4. **Thư viện chỉ còn Template khởi đầu**; Template mẫu mới là một spec riêng nếu cần.
5. **Giữ độ phủ test** của phòng, thẻ, slot và routine bằng fixture, không bằng Template thật.
6. **Skill chung của GSM chuyển sang Template khởi đầu** (§7; đề xuất của thread, owner chưa chọn khác).

## Tiêu chí chấp nhận

1. `git grep -E "green_sm_fleet|fleet-db|mcp_fleet_db|GSM_DRIVE|org-green-sm"` ngoài `docs/specs/`, `docs/reviews/`,
   `docs/decisions/`, `docs/demo/`, `docs/implementation/` không còn kết quả.
2. DB trống: `npm run dev:all` khởi động không có bước `fleet:db:setup`, không cổng 8768; có `org-new`; đăng nhập mẫu bằng
   admin của `org-new` vào được.
3. `/library` của deployment chỉ có thẻ "Khởi đầu với trợ lý quản trị" (`test_library_catalog.py`); tự đăng ký tổ chức chạy
   như trước.
4. Suite backend, web và E2E xanh (trừ nhiễu đã biết của `main`).

## Test

- Toàn bộ suite trước khi merge (`npm run test:full` trên laptop của owner), theo quy trình hiện có.
- Không có test mới ngoài phần chuyển độ phủ sang fixture (§5): mục danh mục `ops_sample`.

## Việc của owner

Không có lúc merge. Khi deploy bản có spec này lên một deployment còn org `org-green-sm` (prod hiện tại), owner quyết xóa org
đó trước (Cài đặt › Dữ liệu, Spec 113) hay để nó báo lỗi khi agent chạy.

## Hạn chế

- Deployment còn `org-green-sm` giữ dữ liệu nhưng agent của org đó không chạy được (thiếu `fleet-db` và `model-gsm-*`).
- Repo không còn Template "đầy đủ" (phòng, routine, thẻ, nhiều agent) làm ví dụ cho người viết Template cho tới khi có Template
  mẫu mới.
