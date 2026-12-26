# SPEC 162 — Thư viện Template

- Trạng thái: **Approved** 21/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1: Q&A của rule 6 được miễn; mọi quyết định ghi ở
  mục [Quyết định](#quyết-định)).
- Issue/PR: PR của thread "Platform features backlog" (bước 7 của kế hoạch).
- Owner và nhóm phối hợp: BE + FE + Template
- Người/ngày phê duyệt: owner (Project Lead), chấp thuận chung 21/10/2026
- Bảng north-star (`/mnt/project-files/research/north-star/north-star-map.md`): TP-2 (thư viện có trang chi tiết), ON-6
  (chọn đội dựng sẵn khi đăng ký), TP-4 (quy ước của Template khởi đầu trong thư viện).
- Quyết định nền: [Spec 087](087-template-definitions-and-spaces.md) + [ADR 016](../decisions/016-template-definitions-and-child-orgs.md)
  (định nghĩa Template do org gốc sở hữu, space), [Spec 089](089-new-org-admin-onboarding.md) (Template khởi đầu),
  [Spec 098](098-self-serve-org-signup.md) (tự đăng ký org), [Spec 161](161-template-space-export-import.md) và
  [ADR 030](../decisions/030-portable-bundles.md) (nhập Template thành định nghĩa), quyết định của owner 19/10/2026 (org gốc
  chỉ dành cho admin, giữ Template; người dùng cuối làm việc trong space).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `86a6e74`.

## Bối cảnh

- Deployment có hai Template trong `templates/`: `starter` (Spec 089, seed cho mọi org mới) và `green_sm_fleet` (GSM).
  Không có màn nào cho admin thấy chúng; org tự đăng ký luôn nhận `starter` (`backend/task_services/signup.py`,
  `STARTER_DIR`).
- Org gốc giữ nhiều định nghĩa Template (`template_defs`, Spec 087 §5): Template org đang chạy, Template nhập từ gói (Spec
  161) và Template dùng để mở space. Admin chỉ thấy chúng trong bộ chọn của màn Template, dưới dạng tên.
- Spec 087 §12 gọi "thư viện" (giai đoạn 3) là kho skill/artifact có version ghim. Kế hoạch production dùng "thư viện
  Template" theo nghĩa của Grok Bot: nơi duyệt, xem và bắt đầu từ Template. Spec này làm nghĩa thứ hai; kho skill có
  version của §12 vẫn là việc sau (Ngoài phạm vi).

## Cách ngành làm

| Hệ thống | Nơi duyệt | Trang chi tiết | Bắt đầu từ Template |
|---|---|---|---|
| Grok Bot | Marketplace trong sidebar và trên web; danh mục (Marketing, Sales, Operations…), hàng Featured; thẻ có tên, "by", một câu hứa và **Add** | "Facts it already knows", "Playbooks it can run", "Jobs that run on their own", "Apps it can use", nút **Import Bot** | **Add** tạo bản chép không có máy, đăng nhập hay lịch sử; routine của template "stay off until you turn them on"; setup pack cài nhiều Bot cùng lúc và hỏi khoảng 20 câu khi khởi động |
| Microsoft Copilot Studio | Explore agents trên trang Create; Agent Library (Agent Kit) cho template riêng của tổ chức, admin tải lên zip | thẻ mô tả, kết nối cần có | chọn template → đặt tên, xác nhận kết nối dữ liệu; nút Create tắt khi thiếu kết nối; người không có quyền cài chỉ tải zip |
| Relevance AI | Marketplace ở sidebar và trên web | xem chi tiết agent trước khi clone | **Clone** tạo bản trong tài khoản của mình, sửa tự do |

Điểm chung: thẻ có một câu nói rõ Template làm được gì; trang chi tiết liệt kê cái Template mang theo (kiến thức, quy trình,
việc tự chạy, ứng dụng) trước khi thêm; thêm là **chép**, bản chép thuộc người thêm và sửa tự do; thiếu kết nối thì báo
trước, không chặn đọc; template có thể chọn ngay khi mới bắt đầu (setup pack).

Nguồn: https://x.ai/bot/marketplace ; https://x.ai/bot/marketplace/bots/pg ; https://docs.x.ai/grok-bot/bots ;
https://x.ai/bot/guides/templates-for-grok-bot ; https://x.ai/bot/guides/grok-bot-for-founder-led-sales ;
https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/kit-agent-library ;
https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/kit-agent-library-custom-templates ;
https://relevanceai.com/docs/agent/templates (tóm tắt các trang Grok Bot ở
`/mnt/project-files/research/north-star/grok-bot-docs.md`).

## Mục tiêu

1. Admin org gốc mở trang **Thư viện**, thấy Template của deployment (danh mục) và Template org đang giữ, lọc theo nhóm và
   tìm theo tên.
2. Trang chi tiết của mỗi Template cho biết trước khi dùng: đội agent, điều nó biết, quy trình nó chạy được, việc tự chạy,
   ứng dụng nó dùng (có trong deployment hay chưa), role, giá trị cần điền khi mở space.
3. Admin **thêm** một Template của danh mục vào org (thành định nghĩa org sở hữu, như nhập gói), rồi sửa ở màn Template, mở
   space từ nó, hoặc xuất gói.
4. Người tự đăng ký org **chọn** Template khởi đầu trong các Template danh mục cho phép đăng ký (J1, ON-6).

## Ngoài phạm vi

- Kho skill/artifact có version ghim giữa các Template (Spec 087 §12, giai đoạn 3).
- Đăng Template của org lên danh mục cho org khác (chia sẻ công khai, link template). Giữa các org vẫn dùng gói (Spec 161).
- Đổi Template org gốc đang chạy sang Template khác (Spec 098 cũng để ngoài).
- Nội dung Template marketing: kế hoạch để Template đội marketing cho sau mục tiêu này, dựng cùng người dùng thật. Danh mục
  và bộ chọn khi đăng ký đã sẵn để thêm nó bằng một thư mục.
- Câu hỏi khởi động kiểu setup pack (hỏi khi cài): trợ lý quản trị đã hỏi qua chat (skill `setting-up-org`).

## Quyết định

Quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026.

1. **Hai nguồn, một trang.** *Danh mục* là Template của deployment (thư mục trong `templates/`, đọc từ file, giống nhau cho mọi
   org, không có bảng DB); *của tổ chức* là định nghĩa org gốc sở hữu (`template_defs`). Danh mục là dữ liệu chung nên không đi
   vào bảng theo org (quy tắc RLS của bước 3).
2. **Metadata danh mục ở `library.yaml`** cạnh file Template, không nằm trong nội dung định nghĩa: sửa Template trong org không
   đổi thẻ của danh mục, và thêm Template vào org không chép metadata danh mục. Loader Template bỏ qua file này.
3. **Thêm là chép.** "Thêm vào tổ chức" đi đúng đường nhập gói của Spec 161 (`append_definition`): Template mới, version mới
   khi danh mục có bản mới hơn, hoặc "đã có"; không bao giờ ghi đè Template org đang chạy (thêm thành bản sao với id khác).
   Không có liên kết sống tới danh mục: bản trong org sửa tự do; trang danh mục chỉ báo "có bản mới hơn" khi digest khác.
4. **Trang chi tiết theo bốn mục của Grok Bot**, đổi cho cAI: *Đội agent* (tên, vị trí, trách nhiệm), *Điều nó biết* (quy ước
   chung `AGENTS.md` và nguồn tri thức/corpus), *Quy trình nó chạy được* (skill), *Việc tự chạy* (routine: giờ, múi giờ, agent
   đích), *Ứng dụng nó dùng* (connector theo nhóm, số tool, số tool ghi phải duyệt, có trong deployment hay chưa); thêm *Role*
   và *Cần điền khi mở space* (slot). Không bao giờ có người, kết nối hay dữ liệu.
5. **Đăng ký chọn Template.** Danh mục đánh dấu `signup: true` cho Template dùng được lúc đăng ký: phải khai role `org-admin`
   và không có slot bắt buộc (lúc đăng ký chưa có chỗ điền). Màn đăng ký hiện thẻ chọn khi có từ hai Template như vậy; một thì
   không hiện bộ chọn (dùng luôn). Mặc định là `starter`. GSM là mẫu (`sample: true`, dữ liệu demo, cần connector demo) nên
   không dùng cho đăng ký.
6. **Quyền:** như màn Template và gói: `role.manage` trên org gốc (`TemplateConfigServices._manage`, bind digest của thao
   tác), thêm Template có binding `mcp` cần thêm `connector.manage`. Chỉ org gốc có thư viện; trong space trả `403
   library_root_only` (Template của space do org cha quản lý). Môi trường như màn Template (`require_demo_environment`), một
   công tắc chung khi bước 3 mở màn Template ở production.
7. **Quy ước của Template trong danh mục (TP-4)** ghi ở `docs/guides/template-guide.md`: tự giới thiệu và gợi ý việc đầu tiên
   (agent đầu tiên có skill khởi động), sở thích chưa đặt thì hỏi khi bắt đầu, trạng thái làm việc ở file chứ không ở trí nhớ,
   routine tắt cho tới khi người bật (cơ chế chạy của routine là Spec 165). Kiểm tra máy làm được: `library.yaml` hợp lệ,
   Template validate được, Template `signup` có `org-admin` và không có slot bắt buộc; `test_library_catalog` chạy trên mọi
   thư mục danh mục. Bổ sung 22/10/2026 (TP-4, quyết định dưới sự chấp thuận chung của owner ngày 21/10): mục danh mục cần
   ít nhất một agent đang bật và agent đang bật nào cũng có `starters` hoặc skill; trang chi tiết hiện `starters` của agent
   ("Việc đầu tiên nên thử") và ghi việc tự chạy "Bắt đầu tắt". E2E `library.spec.ts` (`@goal:H2 @ns:TP-4`).
8. **Nhóm cố định** để lọc: `general`, `marketing`, `sales`, `operations`, `support`; chuỗi vi/en ở FE.
9. **Môi trường test** thêm thư mục danh mục qua `CAI_TEMPLATE_CATALOG_DIRS` (danh sách đường dẫn, dùng `:` trên
   Linux/macOS và `;` trên Windows), chỉ đọc khi `CAI_ENV=test`; fixture `backend/tests/fixtures/catalog/` có một
   Template `signup: true` thứ hai để J1 thử bộ chọn.

## Thiết kế

```mermaid
flowchart LR
  subgraph Deploy["Deployment (file)"]
    T1["templates/starter + library.yaml"]
    T2["templates/green_sm_fleet + library.yaml"]
  end
  subgraph Root["Org gốc (DB, RLS theo org)"]
    D["template_defs: định nghĩa org sở hữu"]
    S["Space (org con)"]
  end
  Cat["Danh mục (đọc file, cache theo digest)"]
  T1 --> Cat
  T2 --> Cat
  Cat -->|"Thêm vào tổ chức: append_definition"| D
  Cat -->|"Đăng ký: seed Template signup"| NewOrg["Org mới"]
  D -->|"Mở space"| S
  D -->|"Xuất gói (Spec 161)"| Zip["cai-bundle .zip"]
  Admin["Admin org gốc: role.manage"] --> Lib["Trang Thư viện"]
  Lib --> Cat
  Lib --> D
```

### 1. `library.yaml`

```yaml
title: {vi: "Khởi đầu với trợ lý quản trị", en: "Start with an admin assistant"}
summary: {vi: "…một câu nói nó làm gì…", en: "…"}
category: general          # general | marketing | sales | operations | support
publisher: cAI
signup: true               # dùng được khi tự đăng ký org
sample: false              # mẫu có dữ liệu/connector demo
order: 10                  # thứ tự trong danh mục (nhỏ trước)
```

- Khóa lạ, thiếu `vi`/`en`, nhóm lạ → thư mục bị loại khỏi danh mục và ghi log lỗi (deployment vẫn chạy); test danh mục bắt
  lỗi trước khi merge. Id mục danh mục là tên thư mục (`starter`, `green_sm_fleet`).
- `backend/template/catalog.py`: `load_catalog()` đọc `templates/*/library.yaml` (và `CAI_TEMPLATE_CATALOG_DIRS` khi test),
  `load_definition_dir` cho từng thư mục, cache theo đường dẫn + mtime. Trả `CatalogEntry(entry_id, meta, definition)`.

### 2. API

Tất cả dưới `/api/v1/admin/library`, quyền theo Quyết định 6, có dòng trong `backend/tests/route_authorization.py`.

- `GET /api/v1/admin/library` → `{catalog: [CatalogCard], templates: [OrgTemplateCard]}`.
  - `CatalogCard`: `entry_id`, `template_id`, `title`, `summary` (theo ngôn ngữ của người xem, vi mặc định; kèm cả hai để FE
    đổi ngôn ngữ không gọi lại), `category`, `publisher`, `signup`, `sample`, `counts` (agents, skills, routines, apps),
    `digest`, `in_org`: `null` hoặc `{template_id, version, current: bool}` (`current` = bản trong org cùng digest danh mục).
  - `OrgTemplateCard`: `template_id`, `name`, `description`, `version` mới nhất, `in_use` (org đang chạy), `spaces` (số space
    đang ghim), `counts`, `origin`: `catalog:<entry_id>` khi id trùng mục danh mục, `import` khi version đầu đến từ gói, còn lại
    `org`.
- `GET /api/v1/admin/library/catalog/{entry_id}` và `GET /api/v1/admin/library/templates/{template_id}` → `LibraryDetail`:
  thẻ ở trên + `team`, `knowledge` (`conventions`: đoạn đầu của `AGENTS.md`, `corpora`: id + mô tả + kiểu nguồn), `skills`
  (id, tên, mô tả, tool cần), `routines` (id, giờ, múi giờ, agent đích, nội dung rút gọn), `apps` (nhóm theo connector/server:
  tên, số tool, số tool ghi, `available`), `roles` (id, tên, trách nhiệm), `slots`. Mục danh mục thêm `add`: bản xem trước thêm
  vào org (`mode`, `current_version`, `next_version`, `issues`, `needs_connector_manage`), cùng hình với xem trước nhập gói.
- `POST /api/v1/admin/library/catalog/{entry_id}/add` (Idempotency-Key) body
  `{expected_digest, expected_version, as_template_id?, note?}` → `{template_id, name, version, created, digest}`.
  Digest danh mục đổi → `409 catalog_changed`; Template đang chạy → `409 template_in_use`; không đổi → `422 no_changes`;
  version đổi → `409`; thiếu `connector.manage` khi có `mcp` → 403. Audit `template.added_from_library` (entry, template,
  version, digest). Gửi lại cùng key trả receipt cũ.
- Xuất gói của Template org giữ dùng `GET /admin/template-config/export?template_id=` (Spec 161); mở space dùng
  `/admin/spaces` (Spec 087).

### 3. Đăng ký (Spec 098)

- `GET /api/v1/signup` thêm `templates: [SignupTemplate]` (`entry_id`, `title`, `summary`, `counts`, cả vi/en) theo `order`.
- `POST /api/v1/signup/orgs` thêm `template` (tùy chọn, mặc định `starter`); không có trong danh sách `signup` → `422
  template_not_available`. Org mới seed Template đó qua `render_for_org` như hiện nay (template_id = slug org, name = tên org);
  audit `org.self_signup` ghi thêm `template`.

### 4. FE

- Trang `/library` (mục **Thư viện** ở thanh bên của admin, sau Template): ô tìm, chip nhóm, hai khu "Của cAI" và "Của tổ chức";
  thẻ có tên, câu tóm tắt, nhà cung cấp, nhãn (Mẫu, Đang dùng, Đã thêm vN, Có bản mới), số đếm, nút chính (Thêm / Xem).
- `/library/catalog/:entryId` và `/library/templates/:templateId`: trang chi tiết các mục ở Quyết định 4. Nút: danh mục →
  **Thêm vào tổ chức** (hộp thoại dùng lại phần xem trước của nhập Template: chế độ, cảnh báo, id bản sao khi đang dùng) rồi
  mở bản trong org; của tổ chức → **Sửa trong Template**, **Mở space** (có `space.manage`, mở form của tab Spaces với Template
  đã chọn), **Xuất gói**.
- Màn đăng ký: thẻ chọn Template (radio group có nhãn) khi có từ hai Template `signup`.
- Mọi chuỗi vi + en; lưới thẻ một cột ở 375 px; mỗi thẻ là một nút trong mục danh sách có nhãn (tên Template), bàn phím đi
  được.

## Tiêu chí chấp nhận

1. Danh mục có `starter` và `green_sm_fleet`, mỗi thư mục có `library.yaml` hợp lệ; test danh mục chạy trên mọi thư mục.
2. Admin org gốc thấy cả danh mục và Template org giữ; người thiếu `role.manage` nhận 403; trong space nhận `403
   library_root_only`.
3. Trang chi tiết GSM liệt kê 6 agent, skill, routine, connector `fleet-db`/Google với trạng thái có trong deployment, slot thư
   mục Drive; không có người hay giá trị slot.
4. Thêm một mục vào org (test dùng `content_team` vì không cần mạng): định nghĩa v1, audit một dòng, gửi lại cùng key trả
   receipt cũ; thêm lần nữa → "không đổi"; danh mục đổi digest → thẻ báo có bản mới, thêm → v2; Template đang chạy → chỉ
   thêm được thành bản sao. `green_sm_fleet` thêm được khi deployment có connector `fleet-db` và `google-personal`; thiếu
   thì xem trước báo lỗi (lỗi trùng gộp một dòng) và nút thêm khóa.
5. Đăng ký với `template` = mục `signup` thứ hai → org mới chạy Template đó; mục không `signup` → 422.
6. Browser: duyệt, lọc, mở chi tiết, thêm, mở trong Template, mở space; đăng ký chọn Template (J1); 375 px không cuộn ngang.
   Test Playwright `tests/e2e/library.spec.ts` gắn `@ns:TP-2`, `@ns:ON-6`. Màn `/signup` chỉ mở sau đăng nhập Google thật nên
   test đăng ký giả API tự đăng ký ở trình duyệt; phía server có test DB (`test_self_signup.py`).

## Phạm vi file/module

- BE: `backend/template/catalog.py` (mới), `backend/task_services/library.py` (mới), `backend/task_services/bundles.py`
  (tách phần áp định nghĩa dùng chung), `backend/task_services/signup.py`, `backend/api/library.py` (mới),
  `backend/api/schemas/library.py` (mới), `backend/api/schemas/auth.py`, `backend/api/auth.py`, `backend/api/main.py`,
  `backend/tests/route_authorization.py`.
- Template: `templates/starter/library.yaml`, `templates/green_sm_fleet/library.yaml`, `backend/tests/fixtures/catalog/`.
- FE: `apps/web/src/components/workspace/library/` (mới), `apps/web/src/components/auth/SignupView.tsx`,
  `apps/web/src/components/workspace/Sidebar.tsx`, `apps/web/src/App.tsx`, `apps/web/src/api/client.ts`, chuỗi vi/en.
- Tài liệu: `docs/guides/template-guide.md` (danh mục và quy ước TP-4), `docs/implementation/platform-core.md`.
