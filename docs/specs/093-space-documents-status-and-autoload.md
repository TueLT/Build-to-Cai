# SPEC 093 — Trạng thái tài liệu của space và tự nạp corpus

- **Legacy (phần corpus)** — kho tri thức đã tháo theo [Spec 176](176-knowledge-maps-replace-knowledge-bases.md): Quản trị › Spaces không còn cột Tài liệu và nút Làm mới, worker không tự nạp corpus (`corpus_autoload` không còn đường gọi).
- Trạng thái: **Đã duyệt, đã triển khai** 20/10/2026. Owner duyệt hướng đề xuất ("yes to all") và yêu cầu triển khai, merge, deploy.
- Issue/PR: PR #234 (triển khai), PR #229 (spec)
- Owner và nhóm phối hợp: BE (corpus, space, worker), FE (Quản trị › Spaces, Tổng quan)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, 20/10/2026 (trong thread)
- Quyết định nền: [Spec 087](087-template-definitions-and-spaces.md) §6, §8, §11 (space, kết nối ở org gốc, hàng rào
  cứng của admin), [Spec 032](032-green-sm-google-drive.md) §1 (corpus Drive, snapshot, `pending`),
  [ADR 010](../decisions/010-knowledge-retrieval-strategies.md).
- Nghiên cứu: `/mnt/project-files/specs/drafts/ux-r228-spec-notes.md` §2 (Glean, Gemini Enterprise, Microsoft 365
  Copilot connectors).

## Bối cảnh

UX test trên prod sau PR #228 (finding 2): tài liệu của space "Ban Quản lý đội xe" chưa từng nạp (`google_reauth_required`
từ lúc mở space) mà admin không thấy ở đâu; A01 chỉ nói "tài liệu không đọc được". Trạng thái corpus chỉ có ở
`GET /corpora` của chính org người xem, admin org gốc không là thành viên space nên không xem được. Corpus chỉ tự nạp trong
CLI (`template:seed`, `space:open`); mở/nâng space từ giao diện, kết nối lại Google hay bất kỳ lịch nào đều không nạp. Câu
báo cho agent khi corpus chưa nạp chỉ tới "trang Kết nối", sai chỗ với space.

Sản phẩm khác hiện trạng thái từng nguồn (đang đồng bộ, đã nạp bao nhiêu, lỗi kèm cách sửa và link tới chỗ sửa) và tự đồng
bộ lại khi thông tin đăng nhập được sửa, không dựa vào nút làm mới bằng tay.

## Mục tiêu

1. Admin org gốc thấy trạng thái tài liệu của từng space (số corpus sẵn sàng / chưa nạp, lỗi gần nhất và cách sửa) ở tab
   Spaces, và thấy việc cần chú ý ở Tổng quan.
2. Corpus chưa nạp tự nạp trong worker: corpus mới (mở/nâng space, version Template mới) và corpus lỗi vì Google chưa
   kết nối khi kết nối đã ổn lại. Không có lịch đồng bộ lại corpus đã sẵn sàng.
3. Câu báo cho agent khi corpus chưa nạp chỉ đúng chỗ sửa (Spaces cho space, Kết nối cho org gốc).

## Ngoài phạm vi

- Không đồng bộ định kỳ corpus đã `ready` (bản sửa Drive vẫn cần "Làm mới corpus").
- Không hiện tên file, nội dung hay số liệu của space cho admin (hàng rào cứng §6): chỉ cấu hình corpus và trạng thái.
- Không đổi retrieval, chunking, embedding.

## 1. Trạng thái corpus của space

- `SpaceView` thêm `corpora`: danh sách corpus Drive của bản dựng hiện hành của space, mỗi mục `corpus_id`, `description`,
  `status` (`ready` | `pending`), `documents` (số tài liệu của snapshot hiện hành, null khi chưa có), `last_error`
  (`code`, `hint`, `at`; null khi không có), `attempted` (đã thử nạp lần nào chưa). Tính như `CorpusServices.listing`
  (snapshot hiện hành phải khớp nguồn).
- Tab Spaces: mỗi hàng có ô "Tài liệu": "7/7 sẵn sàng" (xanh), "Đang nạp…" (chưa thử lần nào), hoặc "3/7 chưa nạp" (vàng)
  kèm gợi ý của lỗi gần nhất (`HINTS`). Nút "Làm mới corpus" giữ nguyên; xong thì tải lại danh sách.

## 2. Tổng quan

- `AdminOverviewView` thêm `attention`: danh sách mục cần chú ý, mỗi mục `kind`, `org_id`, `name`, `detail`, `hint`:
  - `documents_not_loaded`: org đang xem hoặc space của nó có corpus Drive chưa sẵn sàng (đếm, lỗi gần nhất).
  - `connection_needs_reconnect`: connector `org_oauth` đang được dùng (binding trong Template org đang chạy hoặc trong
    định nghĩa org sở hữu) mà tài khoản `not_connected` / `reauth_required` / `unavailable`.
- Tab Tổng quan hiện mục "Cần chú ý" (ẩn khi rỗng) phía trên ba cột số liệu; mục tài liệu mở tab Spaces (hoặc trang Kết
  nối với org gốc), mục kết nối mở trang Kết nối.

## 3. Tự nạp trong worker

- Bước định kỳ chỉ chạy ở leader, mỗi `CAI_CORPUS_AUTOLOAD_SECONDS` giây (mặc định 60; `0` = tắt), chạy trong thread nền,
  mỗi lúc tối đa một lượt. Mỗi lượt xét mọi org có Template hiện hành, mọi corpus Drive chưa có snapshot hiện hành:
  - chưa thử lần nào (`last_attempt_at` rỗng) → nạp;
  - lỗi gần nhất là `google_not_connected` / `google_reauth_required` → nạp khi tài khoản Google của org kết nối
    (`root_org`) đang `connected` (hỏi server một lần mỗi lượt cho mỗi org kết nối) và lần thử trước cách ít nhất 60 giây;
  - lỗi khác → nạp lại khi lần thử trước cách ít nhất 15 phút.
- Nạp bằng `refresh_corpus` (cùng loader, embedder như nút làm mới), actor `system:corpus-autoload`; lỗi chỉ ghi vào
  `corpus_states` và log, không chặn vòng worker.
- Kết quả: mở space từ giao diện thì tài liệu tự nạp trong khoảng một phút; kết nối lại Google thì corpus lỗi vì kết nối
  tự nạp trong lượt kế tiếp.

## 4. Câu báo cho agent

- `pending_message` nhận biết org là space: "Tài liệu {corpus} của space chưa nạp; admin của tổ chức xem ở Quản trị ›
  Spaces (tài liệu tự nạp khi kết nối Google ổn)." Org gốc giữ câu chỉ tới trang Kết nối. Không có nội dung corpus trong
  run như cũ.

## Phạm vi file/module

`backend/task_services/spaces.py`, `backend/task_services/admin.py`, `backend/task_services/corpora.py` (dùng chung hàm
trạng thái), `backend/knowledge/drive_corpus.py`, `backend/harness/coordination/runner.py` (bước định kỳ), module mới
cho vòng tự nạp (ví dụ `backend/knowledge/corpus_autoload.py`), `backend/api/schemas/spaces.py`, `admin.py`,
`contracts/openapi.json`, `apps/web/src/api/schema.d.ts` (sinh lại), `apps/web/src/components/workspace/SpacesTab.tsx`,
`apps/web/src/components/workspace/AdminView.tsx` (tab Tổng quan), `apps/web/src/i18n/locales/vi.ts`, `en.ts`, `docs/development.md` (biến môi trường mới),
test tương ứng.

## Dependency và contract

- `SpaceView.corpora`, `AdminOverviewView.attention` (mặc định rỗng). Biến môi trường `CAI_CORPUS_AUTOLOAD_SECONDS`.
- Không migration (`corpus_states.last_attempt_at` đã có).
- Spec 092 không phụ thuộc; hai spec cùng đọc trạng thái tài khoản qua `integrations.mcp_account.account_status`.

## Acceptance criteria

1. Space có 7 corpus Drive, 3 lỗi `google_reauth_required`: hàng Spaces hiện "4/7" và gợi ý kết nối lại; Tổng quan có mục
   `documents_not_loaded` cho space đó.
2. Mở space mới từ API: corpus `pending`, chưa thử; một lượt tự nạp nạp chúng (loader giả trong test).
3. Corpus lỗi `google_not_connected`: lượt tự nạp bỏ qua khi tài khoản chưa kết nối, nạp khi đã kết nối; corpus lỗi khác
   chỉ thử lại sau 15 phút.
4. `CAI_CORPUS_AUTOLOAD_SECONDS=0` tắt bước này.
5. Agent trong space gặp corpus chưa nạp nhận câu chỉ tới Quản trị › Spaces.
6. Người không có `space.manage` / `admin.view` không đọc được các trường mới (route cũ, quyền cũ).

## Verification

- Integration: `backend/tests/integration/test_spaces.py` (trạng thái corpus), test mới cho vòng tự nạp (loader giả),
  test overview; Vitest cho SpacesTab và tab Tổng quan.
- Browser pass (Playwright): admin org gốc mở Spaces thấy ô Tài liệu, Tổng quan thấy "Cần chú ý".

## Kết quả review

Triển khai 20/10/2026. Chỗ spec để ngỏ, đã chọn như sau:

- **"Chưa thử"** tính từ lúc tạo version Template hiện hành của org (`attempted` của `SpaceView.corpora`): corpus mới (mở
  space, version mới thêm corpus) chưa có `last_attempt_at`; corpus đổi nguồn ở version mới (đổi slot, nâng space) có
  snapshot cũ không khớp nguồn và lần thử cũ trước version đó, nên cũng được nạp ngay. Hệ quả: corpus đang lỗi được thử lại
  một lần khi org có version mới (ví dụ đổi người của space).
- **Hai trường thêm** ở mục `attention`: `pending`, `total` (số corpus chưa sẵn sàng / tổng) để FE ghép câu theo ngôn ngữ;
  `detail` là mã (lỗi nạp gần nhất, hoặc trạng thái tài khoản), `hint` là câu của server. FE dùng câu riêng theo mã đã biết
  (vi, en), mã lạ thì hiện `hint` của server.
- **Hàng Spaces**: "4/7 sẵn sàng · 3 chưa nạp" (vàng) kèm gợi ý của lỗi gần nhất; "7/7 sẵn sàng" (xanh); "Đang nạp…" khi mọi
  corpus chưa sẵn sàng đều chưa thử; "—" khi space không có corpus Drive.
- **Vòng tự nạp** bỏ qua space đã tắt và theo giới hạn org của worker (`org_id` của runner: chỉ org đó và space của nó).
  Lỗi không đến từ nguồn (tham số hỏng, lỗi DB) ghi mã `autoload_error` để áp nhịp 15 phút thay vì thử lại mỗi lượt. Không
  ghi audit cho lần tự nạp; snapshot do vòng này tạo có `created_by = system:corpus-autoload`.

