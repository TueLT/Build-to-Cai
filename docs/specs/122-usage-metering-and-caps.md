# SPEC 122 — Đo usage, chi phí model và hạn mức tháng của org

- Trạng thái: **Approved** — quyết định dưới sự phê duyệt thường trực của owner ngày 21/10/2026 ("Approve everything for
  me while executing the plan"); đã viết code.
- Issue/PR: PR của nhánh `claude/project-thread-jwvgsh` (bước 4 vòng 1, PR 3)
- Owner và nhóm phối hợp: AI (đo ở client provider, cổng trong worker), BE (sổ usage, API, lệnh owner), FE (Cài đặt › Sử
  dụng, thông báo, thông điệp lỗi)
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Bước trong kế hoạch: bước 4 "Models and agent runtime" của `/mnt/project-files/plans/cai-production-plan.md`, check C4;
  hàng north star ST-6 (đồng hồ usage, câu báo khi hết hạn mức) và ST-7 (hết hạn mức giữa lượt chạy). Nền:
  [Spec 120](120-provider-layer-and-failover.md) (router provider), [Spec 121](121-byok-provider-keys.md) (khóa riêng).

Đường dẫn code tính từ gốc repo.

## Mục tiêu

1. Mọi lời gọi provider (lượt agent, duyệt tự động, tóm tắt, rerank, embedding, sandbox hosted) được đo token và chi phí,
   gán đúng org, run, agent, mục đích và người trả tiền (khóa nền tảng hay khóa riêng của org).
2. Chi phí tính theo bảng giá có nguồn, cộng theo giờ, theo ngày, theo tháng, theo run và theo org.
3. Mỗi org gốc có hạn mức tháng trên khóa nền tảng (free tier mặc định $10, owner đổi theo từng org). Admin được báo ở 80%
   và 100%; hết hạn mức thì việc mới dừng với câu giải thích rõ và lối thoát (khóa API riêng).
4. Owner có một nguồn chi phí đúng thay cho LangSmith: lệnh `usage:orgs` và tab chi phí của Quản trị đọc từ sổ usage.

## Ngoài phạm vi

- Thu tiền, hóa đơn, gói trả phí và mua thêm hạn mức (bước thương mại sau; sổ usage là đầu vào của chúng).
- Hạn mức theo space, theo agent hay theo người: hạn mức là của org gốc, tính chung mọi space.
- Hạn mức trên khóa riêng của org: chi phí đó do tài khoản provider của org trả, cAI chỉ đo và hiện.
- Đối soát với hóa đơn thật của provider: chi phí là ước tính theo giá niêm yết.

## Thiết kế

```mermaid
flowchart LR
    subgraph worker[Worker và API]
        turn[Lượt agent / lời gọi phụ] --> scope[metering_scope: org, run, agent, mục đích]
        scope --> mc[MeteredClient bọc client provider]
    end
    mc -->|request| prov[(OpenAI / Anthropic / endpoint tương thích)]
    prov -->|usage trong response| mc
    mc -->|UsageEvent| ledger[UsageLedger]
    prices[configs/prices.json] --> ledger
    ledger --> hourly[(model_usage_hourly)]
    ledger --> runcost[(run_usage: cost)]
    ledger -->|vượt 80% / 100%| alerts[UsageAlerts: thông báo admin]
    caps[(org_usage_caps)] --> allowance[Allowance của tenant]
    hourly --> allowance
    allowance --> gate[UsageGate: việc mới]
    allowance --> router[OrgProviders: lượt đang chạy]
    gate -->|402 usage_cap_reached| user[Người dùng]
    hourly --> report[GET /settings/usage, /admin/cost-metrics, usage:orgs]
```

### §1 Đo (`backend/harness/runtime/metering.py`)

- `MeteredClient(client, meter, provider, billing, org_id, purpose)` bọc client SDK. `responses.create/parse/stream`,
  `embeddings.create` và `containers.create` ghi một `UsageEvent` khi response có usage; stream ghi đúng một lần lúc kết
  thúc (kể cả khi caller không đọc response cuối), stream hỏng giữa chừng không ghi. Lỗi của sổ không bao giờ làm hỏng lời
  gọi.
- Phạm vi gán (`metering_scope(**changes)`, contextvar): orchestrator đặt org, run, agent quanh mỗi lượt; duyệt tự động
  đặt `purpose="approval"`, tóm tắt lịch sử `summary`, ingest `embedding`. Giá trị None giữ giá trị cũ. Org của phạm vi
  thắng org của client; mục đích của client (rerank, sandbox) thắng mục đích của phạm vi.
- Đo ở client chứ không ở port model, để mọi lời gọi phụ đều được đếm. Router (Spec 120) bọc mọi client nó trả ra:
  `platform` cho khóa deployment, `byok` cho khóa riêng của org (Spec 121).
- Lời gọi không gán được org (lệnh vận hành, lỗi gán) ghi vào org `_platform` để owner vẫn thấy.

### §2 Bảng giá (`configs/prices.json`, `backend/harness/runtime/pricing.py`)

- Giá USD trên một triệu token theo `provider/model`: vào, đọc cache, ghi cache, ra; bậc ngữ cảnh dài
  (`long_context.above_input_tokens`) áp cho cả lời gọi khi prompt vượt ngưỡng. Tool tính theo lần (`code_interpreter`
  session). Mỗi mục ghi `source` (trang giá của provider) và file ghi `as_of`.
- Mọi model của `configs/models.json` và model embedding phải có giá (test chặn). Model không có giá (endpoint tự host)
  tính 0 và được đếm riêng `unpriced_calls` để giao diện đánh dấu "Chưa có giá".
- Chi phí lưu số nguyên micro-USD, tính lúc ghi: đổi bảng giá không viết lại quá khứ.

### §3 Sổ usage (`backend/persistence/usage_ledger.py`, migration `0086`)

- `model_usage_hourly`: một dòng mỗi (org, giờ UTC, provider, model, billing, mục đích), cộng dồn số lời gọi, token vào,
  đọc cache, ghi cache, ra, chi phí và số lời gọi chưa có giá; `billing_org_id` (org gốc) để cộng hạn mức. Upsert cộng dồn
  nên nhiều worker ghi song song không mất số.
- `run_usage` thêm `cost_micros` và `platform_cost_micros`; run con cộng vào run gốc.
- `org_usage_caps`: hạn mức owner đặt cho org gốc (`monthly_cap_micros` hoặc `unlimited`, `updated_by`).
- Cả hai bảng mới bật policy tenant `tenant_isolation` (Spec 110) ngay trong migration.
- `Allowance` của tenant: hạn mức, chi tiêu trên khóa nền tảng, chi tiêu trên khóa riêng, tháng dương lịch UTC; worker
  cache 10 giây và cộng ngay chi phí vừa ghi vào bản cache.

### §4 Hạn mức và quy tắc giữa lượt chạy (ST-7)

| Trạng thái | Điều kiện (chi tiêu trên khóa nền tảng) | Việc mới | Việc đang chạy |
|---|---|---|---|
| `ok` | dưới 80% hạn mức | nhận | chạy |
| `warning` | từ 80% | nhận; admin được báo một lần | chạy |
| `reached` | từ 100% | **từ chối** (402 / request `failed`), trừ agent chạy trên khóa riêng | chạy tiếp tới hạn mức + phần du di |
| `exhausted` | từ hạn mức + phần du di | từ chối như trên | lượt trên khóa nền tảng dừng với `usage_cap_reached`; lượt trên khóa riêng vẫn chạy |
| `unlimited` | owner bỏ giới hạn | nhận | chạy |

- Hạn mức mặc định `CAI_FREE_TIER_MONTHLY_CAP_USD` (10); owner đặt theo từng org gốc bằng `npm run usage:cap`. Chỉ chi phí
  trên khóa nền tảng tính vào hạn mức.
- Phần du di = max(10% hạn mức, $0,50). Lý do: việc đang chạy không bị cắt ngang ngay ở ngưỡng (Grok Bot: "a limit is not
  a hard stop in the middle of a run"; người dùng Codex và Claude Code phàn nàn mất việc khi bị dừng giữa chừng), nhưng
  vẫn có trần cứng để một vòng lặp không tiêu vô hạn bằng tiền của nền tảng.
- Cổng việc mới (`backend/task_services/usage.py` `UsageGate`): API kiểm sau quyền khi gửi tin nhắn tới agent
  (402 `usage_cap_reached`); worker kiểm khi nhận request đã xếp hàng (routine, request gửi trước khi hết hạn mức) và đánh
  dấu `failed` cùng mã, người gửi nhận thông báo "Yêu cầu không hoàn tất". Được miễn khi mọi agent đích chạy model trên
  provider có khóa riêng đang active của org.
- Lượt đang chạy (`OrgProviders.platform_capped`, `OpenAIModelPort._routes`): quá hạn mức + phần du di thì binding trên
  khóa nền tảng không gọi được; chuỗi dự phòng vẫn thử model trên khóa riêng. Lượt sandbox hosted luôn trên khóa nền tảng
  (Spec 121 §5) nên dừng. Lượt kết thúc bằng `FailureOutcome(usage_cap_reached)` với câu giải thích, không giả vờ có kết
  quả.
- Đọc sổ lỗi thì không chặn: sổ là ước lượng chi phí, không phải cổng an toàn.

### §5 Thông báo cho admin

- Người nhận: người dùng active giữ `connector.manage` trên org gốc (người thêm được khóa API riêng).
- `org.usage.warning` (80%) và `org.usage.cap_reached` (100%), mở Cài đặt › Sử dụng (`target_ref = settings:usage`).
  `source_effect_key = usage-cap:{org}:{YYYY-MM}:{ngưỡng}` giữ mỗi ngưỡng một lần mỗi tháng dù nhiều process cùng vượt.
- Báo khi sổ ghi một lời gọi làm vượt ngưỡng, và khi cổng lần đầu từ chối việc của tenant trong tháng (owner hạ hạn mức
  xuống dưới chi tiêu thì không có lời gọi nào "vượt", nhưng admin vẫn phải biết).

### §6 API và giao diện

- `GET /api/v1/settings/usage?month=YYYY-MM` → `UsageReportView`, cần `admin.view` ở org của viewer. Org gốc thấy cả tenant
  (`scope = tenant`: org gốc và mọi space), space chỉ thấy dòng của chính nó (`scope = space`); hạn mức luôn của org gốc.
  Gồm trạng thái, hạn mức, phần du di, chi tiêu trên khóa nền tảng và khóa riêng, theo model, theo mục đích, theo space,
  theo ngày (tới hết hôm nay) và 10 run tốn nhất. Tháng sai dạng → 422 `invalid_month`.
- `POST /api/v1/conversations/{id}/messages` thêm 402 `usage_cap_reached`.
- Cài đặt › Sử dụng (`apps/web/src/components/settings/UsageSettings.tsx`): chọn tháng, thẻ hạn mức (thanh tiến độ, nhãn
  trạng thái, cảnh báo 80%, cảnh báo hết hạn mức với nút "Thêm khóa API" tới Cài đặt › Nhà cung cấp model), biểu đồ theo
  ngày, bảng theo model, loại lời gọi, space, lượt chạy tốn nhất; ghi ngày của bảng giá.
- Lỗi gửi tin hiện ngay dưới tin nhắn với câu giải thích; request bị dừng hiện "Yêu cầu không chạy: tổ chức đã dùng hết
  hạn mức…".

### §7 Owner nền tảng (`backend/task_services/usage_admin.py`)

- `npm run usage:orgs -- [--month YYYY-MM] [--json]`: mọi org gốc với hạn mức, chi tiêu trên khóa nền tảng, trên khóa
  riêng, trạng thái; dòng `_platform` cho lời gọi không gán được org.
- `npm run usage:cap -- --org <org_id> (--usd N | --unlimited | --default)`: đặt hạn mức của org gốc (space bị từ chối),
  audit `org.usage_cap.changed`, có hiệu lực ở lượt sau (worker đọc lại sau tối đa 10 giây).
- Tab chi phí của Quản trị (`/admin/cost-metrics`) đọc từ sổ usage thay cho LangSmith.

## Quyết định và lý do (dưới phê duyệt thường trực 21/10/2026)

1. **ST-7: việc mới dừng ở 100%, việc đang chạy được du di tới hạn mức + max(10%, $0,50), rồi dừng.** Grok Bot để Bot đang
   chạy làm xong quá giới hạn; người dùng Codex và Claude Code mất việc khi bị cắt giữa chừng và xin tạm dừng trước ngưỡng.
   Phần du di có trần vì tiền là của nền tảng.
2. **Khóa riêng được miễn hạn mức:** tiền do tài khoản provider của org trả; đây cũng là lối thoát cho admin ngay khi hết
   hạn mức, không phải chờ tháng sau.
3. **Đo ở client provider:** port model chỉ thấy lượt agent; duyệt tự động, tóm tắt, rerank, embedding và sandbox cũng tốn
   tiền.
4. **Tháng dương lịch UTC, cộng theo giờ:** một mốc reset cho mọi org, đủ mịn cho biểu đồ theo ngày, ít dòng.
5. **Báo cho người giữ `connector.manage`:** người đó thêm được khóa riêng, tức là làm được gì đó với thông báo.
6. **Owner đổi hạn mức bằng lệnh, không có giao diện:** chỉ owner nền tảng đổi; giao diện cho owner nền tảng là việc của
   bước sau.

## Acceptance criteria

1. Chi phí theo bảng giá vào dòng giờ, đúng org, provider, model, billing và mục đích; lời gọi khóa riêng chỉ đo.
2. Trạng thái đổi ở 80%, 100% và hạn mức + phần du di; admin nhận mỗi ngưỡng một lần mỗi tháng, kể cả khi process khác
   vượt lại.
3. Hết hạn mức: tin nhắn mới → 402 `usage_cap_reached`; request đã xếp hàng → `failed` cùng mã và người gửi được báo;
   agent trên khóa riêng active vẫn nhận việc; owner bỏ giới hạn thì nhận việc lại ngay.
4. Owner hạ hạn mức xuống dưới chi tiêu: lần từ chối đầu tiên báo admin ngưỡng 100%.
5. Quá hạn mức + phần du di: lượt trên khóa nền tảng và lượt sandbox hosted dừng với `usage_cap_reached`; lượt trên khóa
   riêng chạy.
6. Chi phí cộng vào run gốc (tổng và phần khóa nền tảng).
7. Báo cáo chỉ cho admin; tháng trước rỗng; tháng sai dạng 422; theo ngày tới hết hôm nay.
8. Mọi model của catalog có giá có nguồn.

## Verification

Đã chạy trong cloud (model scripted, không gọi provider):

- Unit: `tests/unit/test_pricing.py` (giá có nguồn cho mọi model, cache, bậc ngữ cảnh dài), `test_metering.py` (phạm vi,
  stream, embedding, container, lỗi sổ không làm hỏng lời gọi), `test_model_usage_cap.py` (lượt quá hạn mức + du di dừng,
  khóa riêng chạy, sandbox dừng) — tiêu chí 5, 8.
- DB: `tests/integration/test_usage_caps.py` trên PostgreSQL dưới RLS + HTTP thật — tiêu chí 1–4, 6, 7.
- FE: `apps/web/src/components/settings/usageSettings.test.tsx`, `AreaChart.test.tsx`, `NotificationBell.test.tsx`.
- Trình duyệt: `tests/e2e/usage-cap.spec.ts` (`@goal:C4 @goal:J5 @ns:ST-6 @ns:ST-7`): admin xem Cài đặt › Sử dụng; owner hạ hạn
  mức về $0 bằng `usage:cap`; quản lý gửi tin và thấy câu giải thích; admin nhận thông báo "Đã hết hạn mức sử dụng", bấm
  vào mở trang Sử dụng với thanh đầy, cảnh báo và nút "Thêm khóa API"; trả hạn mức về mặc định thì gửi lại được.
  `tests/e2e/a11y.spec.ts` có `/settings/usage`.

Chờ owner (không chặn merge): xem số liệu thật sau khi production chạy với khóa thật; giá trong `configs/prices.json` cần
rà lại khi provider đổi giá.

## Nguồn

- OpenAI API pricing (Standard, cached input, ngữ cảnh dài, code interpreter): https://developers.openai.com/api/docs/pricing
  (tra 21/10/2026).
- Anthropic pricing (model, prompt caching 5 phút, ngữ cảnh dài): https://platform.claude.com/docs/en/about-claude/pricing
  (tra 21/10/2026).
- Grok Bot plans ("A limit is not a hard stop in the middle of a run"): https://cursor.com/help/grok-bot/plans (qua
  `/mnt/project-files/research/north-star/grok-bot-docs.md`).
- Codex dừng giữa việc khi chạm giới hạn: https://community.openai.com/t/codex-stops-middle-of-the-task-reaching-the-limit/1397136/3
  và yêu cầu cảnh báo + tạm dừng an toàn:
  https://community.openai.com/t/feature-request-user-configurable-usage-limit-warning-and-safe-pause-for-codex-work/1398420.
- Claude Code: yêu cầu tự tạm dừng trước giới hạn để không mất việc:
  https://claudeissues.com/issue/47157-feature-request-auto-pause-when-approaching-usage-limit-to-prevent-work-loss.

## Kết quả review

Điền khi merge.
