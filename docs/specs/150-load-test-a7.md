# SPEC 150 — Kiểm tải A7: 100 org, 20 run cùng lúc, p95 API không chờ model

- Trạng thái: **Approved** — phê duyệt thường trực của owner ngày 21/10/2026 cho vòng 1 kế hoạch production
- Issue/PR: #282
- Owner và nhóm phối hợp: BE, DEVOPS
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Spec cha: kế hoạch production (`/mnt/project-files/plans/cai-production-plan.md`) §4 check A7, bước 9.

## Mục tiêu

Một lệnh dựng stack, tạo tải như 100 org đang dùng cùng lúc với 20 yêu cầu agent đang chạy, đo thời gian trả lời của mọi
lời gọi API không chờ model, và kết luận đạt/không đạt A7 bằng số. Vòng 1 chạy trên stack local (diễn tập, tìm nút thắt);
vòng 2 chạy cùng kịch bản trên staging AWS.

## Ngoài phạm vi

Thời gian của model thật (giả bằng độ trễ cố định), thời gian vẽ trang trên trình duyệt (check E5), chạy trên staging
AWS (vòng 2: cần đăng nhập thật thay cho X-Dev-User, xem §6).

## Phạm vi file/module

`tools/load/` (prepare_db.py, run.py, record-pages.mjs, model-scripts/), `backend/harness/runtime/scripted_model.py`
(trường `latency_ms`, chỉ ở `CAI_ENV=test`), `package.json` (`test:load`), `docs/development.md`. Sửa nút thắt tìm được
(§7.2): `backend/persistence/tenancy.py`, `backend/api/dev_identity.py`, `backend/api/stream.py`,
`backend/task_services/stream.py`, `backend/task_services/platform.py`, `backend/task_services/agent_configuration.py`,
`backend/task_services/template_changes.py`, `apps/web/src/api/useApiResource.ts`.

## 1. Mô hình tải

Tham khảo: mô hình tải đóng và mở của k6 (https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/open-vs-closed/),
chọn percentile thay cho trung bình (Google SRE, https://sre.google/sre-book/service-level-objectives/), co giãn worker
theo hàng đợi trên mỗi worker (AWS, https://docs.aws.amazon.com/autoscaling/ec2/userguide/as-using-sqs-queue.html).

- **Org hoạt động**: N org (mặc định 100), mỗi org chạy Template fixture `_sample` với người tổng hợp; mỗi org có một
  người đang mở app: một kết nối SSE `/api/v1/stream` (như web app) và các trang mở cách nhau trung bình `--think` giây
  (phân phối mũ, mặc định 10 s): tải lại trang, trang chính, hội thoại gần nhất, Công việc, Thành viên, Kết nối.
- **Lời gọi của mỗi trang** ghi bằng trình duyệt trên bản build production của web app (trưởng vận hành của `_sample`),
  không đoán từ code; ghi lại mỗi khi web app đổi cách gọi (`tools/load/record-pages.mjs` trên stack `--serve`,
  docs/development.md). Bản 22/10/2026 (sau §7.2 mục 5, ghi lại sau khi main thêm agent ẩn và đánh dấu đã đọc của Spec
  140 §6, xuất dữ liệu của Spec 113): tải lại trang 30 lời gọi (khung app, gồm 3 lời gọi cấu hình agent, 6 lời gọi dò
  quyền trả 403 cho người thường và một lượt đọc lại khi SSE `ready`), trang chính trong app 9, Thành viên 3, Kết nối 6.
  Mở một hội thoại thì báo đã đọc tới tin cuối (`POST /conversations/{id}/read`). Như trình duyệt, mỗi người một client
  HTTP, lời gọi của một lượt gửi song song, tối đa 6 một lúc (HTTP/1.1), kết nối rảnh bỏ trước keep-alive 5 s của
  uvicorn.
- **Run cùng lúc**: R vòng (mặc định 20) gửi yêu cầu cho agent điều phối; mỗi yêu cầu giao việc cho agent con, agent con gọi
  tool `metrics_query`, agent điều phối stream câu trả lời. Trong lúc run chạy, web app đọc lại các GET đang mở mỗi khi SSE
  báo event bền (trình duyệt ghi được khoảng một lượt 10 lời gọi mỗi giây: hội thoại, request, luồng, tin, tóm tắt, thông
  báo, run, hoạt động, Công việc) và báo đã đọc mỗi khi có tin mới (đọc lại danh sách hội thoại nếu nó còn ghi chưa đọc),
  rồi 17 lời gọi khi xong cộng lần báo đã đọc cuối. Mỗi vòng làm đúng như vậy tới khi request xong rồi gửi yêu cầu
  kế ở org kế (mô hình đóng), nên lúc nào cũng có R yêu cầu đang chờ và cả N org đều có run.
- **Thời gian model giả**: mỗi lượt model giữ worker `latency_ms` (1–1,5 s mỗi lượt, khoảng 7,5 s mỗi run kể cả stream),
  như model thật đang xử lý; không gọi model hay dịch vụ ngoài.
- Người xem là mô hình đóng với thời gian nghĩ dài so với thời gian trả lời, nên khi hệ thống chưa bão hòa sai lệch do
  "coordinated omission" nhỏ; khi bão hòa, p95 đo được là cận dưới và báo cáo phải nói vậy.

## 2. Đo và tiêu chí

- **API không chờ model**: mọi lời gọi HTTP của người xem và vòng gửi yêu cầu (tạo hội thoại, gửi tin, hỏi trạng thái,
  đọc tin, các trang), trừ SSE (mở lâu có chủ đích). Gửi tin trả 202 ngay khi xếp hàng nên cũng tính.
- Bỏ `--warmup` giây đầu (mặc định 60 trong 300). Percentile theo hạng gần nhất trên toàn bộ lời gọi và từng route.
- **Đạt A7** khi cả bốn: p95 ≤ 500 ms; lỗi 5xx và lỗi mạng ≤ 0,5% lời gọi; mọi run xong đúng kết quả (không hỏng, không
  hết giờ 180 s); worker theo kịp R run: p95 của tuổi request chờ lâu nhất trong hàng ≤ 2 s. Kèm điều kiện để số đo dùng
  được: vòng sự kiện của chính bộ tạo tải trễ p95 ≤ 50 ms (`--max-client-lag-ms`); vượt thì thời gian đo gồm cả thời gian
  chờ trong bộ tạo tải, kết quả không đạt dù API có thể nhanh.
- Tiêu chí thứ tư đọc mỗi giây đúng metric hàng đợi mà autoscaling của worker dùng (`observability.worker_vitals`,
  Spec 104 §7: `ActiveRequests`, `ClaimableRequests`, `OldestQueuedRequestAgeSeconds`). Không lấy "R request đang chạy
  cùng lúc": một run xen kẽ lượt của agent điều phối, lượt của agent con, tool và nhịp poll, nên cả R run cùng ở giữa lượt
  model gần như không xảy ra kể cả khi thừa runner; thiếu runner thì request mới phải chờ và tuổi chờ tăng theo hàng đợi.
- Báo cáo `.local/load/report.json` và `report.md`: cấu hình, bốn tiêu chí và điều kiện số đo, bảng theo route, loại lỗi
  mạng, số run mỗi phút, thời gian một run p50/p95, hàng đợi, số kết nối PostgreSQL cao nhất (căn cứ cho pool và RDS Proxy,
  Spec 104 §7). Exit 1 khi không đạt.

## 3. Stack

`npm run test:load` dựng DB `cai_load` (tên bắt buộc kết thúc `_load`), chạy API uvicorn `--api-processes` process (mặc
định 2, như production tối thiểu 2 task API) và worker như production: `--workers` runner (mặc định R; mỗi runner chạy một
request một lúc) chia thành task, mỗi task một `python -m harness.coordination.supervisor` với `CAI_WORKER_PROCESSES` tối
đa `--worker-processes` (mặc định 8 như task production), CAI_ENV=test, X-Dev-User, model scripted. Cùng máy chạy cả
PostgreSQL và bộ tạo tải, nên kết quả local bi quan hơn AWS (API, worker và RDS tách máy).

## 4. Acceptance criteria

1. `npm run test:load -- --orgs 100 --runs 20` chạy từ DB trống tới báo cáo không cần thao tác tay; dừng sạch mọi process.
2. Báo cáo có bốn tiêu chí §2 với số đo và kết luận; exit code khớp kết luận.
3. Kịch bản model kiểm tải được validate trong unit test; `latency_ms` chỉ có trong model scripted (`CAI_ENV=test`).

## 5. Verification

- `uv run --directory backend pytest tests/unit/test_scripted_model.py`.
- `npm run test:load` trên stack local; kết quả ở §7.

## 6. Vòng 2 (staging AWS)

Cùng bộ tạo tải trỏ staging: thay X-Dev-User bằng phiên đăng nhập thật của người tổng hợp (cookie phiên của Spec 057 và
Spec 112, tạo như `tools/e2e/seed_session.py`),
seed org bằng `template.cli` trong task migrate, worker là các task ECS của staging (supervisor, autoscale theo hàng đợi).
Không chạy trên production.

## 7. Kết quả vòng 1 (stack local, 22/10/2026)

Máy: container cloud 4 vCPU (Xeon 2,1 GHz) chạy cùng lúc PostgreSQL 16 riêng cho kiểm tải (`max_connections` 450), API, 20
runner trong 3 task worker và bộ tạo tải. Mỗi lần chạy 180 s, đo 120 s sau 60 s khởi động, model giả 4 s mỗi lượt, 100 org và
20 run trừ dòng cuối.

```mermaid
flowchart LR
  subgraph Tab["Một tab web app"]
    P["GET của trang<br/>tải lại 30, trang chính 9"]
    S["SSE /api/v1/stream"]
  end
  subgraph API["Một process API"]
    R["Route đọc: danh tính,<br/>policy, truy vấn, audit"]
    L["Vòng SSE: đọc outbox<br/>mỗi giây"]
  end
  W["Runner worker<br/>ghi event vào outbox"]
  DB[("PostgreSQL<br/>mỗi transaction: ping, BEGIN,<br/>set_config RLS, truy vấn, COMMIT")]
  P --> R --> DB
  S --> L --> DB
  W --> DB
```

### 7.1 Các lần chạy

| Lần | Sửa trước lần chạy (§7.2) | Process API | Lời gọi/s | p50 | p95 | p99 | Lỗi 5xx/mạng | Run xong |
|---|---|---|---|---|---|---|---|---|
| 1 | bản đầu | 2 | — | 30 s | 30 s | 30 s | gần 100% (hết giờ) | 0 |
| 3 | mục 1 | 2 | 40 | 5,8 s | 16,1 s | 24,8 s | 0,27% | 7 |
| 6 | mục 2 | 2 | 54 | 4,6 s | 10,5 s | 12,3 s | 0,05% | 9 |
| 7 | mục 3a | 2 | 65 | 2,9 s | 5,4 s | 13,2 s | 0,17% | 21 |
| 8 | mục 3b | 2 | 73 | 2,2 s | 4,8 s | 11,7 s | 0,23% | 22 |
| 9 | mục 4 | 2 | 81 | 1,7 s | 4,1 s | 15,8 s | 0,21% | 24 |
| 11 | mục 5, 6 | 2 | 81 | 1,7 s | 3,2 s | 4,1 s | 0% | 33 |
| 12 | như 11 | 4 | 81 | 1,2 s | 2,6 s | 3,4 s | 0,02% | 34 |
| 30 org, 6 run | như 11 | 2 | 46 | 152 ms | 375 ms | 534 ms | 0% | 24 |
| 30 org, 6 run | merge main, ghi lại trang (§1) | 2 | 45 | 97 ms | 255 ms | 443 ms | 0% | 25 |

Mọi lần: không run hỏng, worker theo kịp (request chờ lâu nhất p95 ≤ 0,6 s từ lần 3). Hai lần 30 org đạt cả bốn tiêu chí
và điều kiện số đo (vòng sự kiện của bộ tạo tải trễ p95 3,7 ms và 2,0 ms); lần sau chạy trên container vừa khởi động lại,
nên phần chênh p95 một phần là nhiễu của máy, không chỉ do code.

### 7.2 Nút thắt tìm được và cách sửa

1. **Pool kết nối cạn.** Phạm vi RLS của request (Spec 110) tra org trên một kết nối thứ hai trong lúc request đang giữ kết
   nối của transaction đầu: dưới tải mọi slot pool (5 + 10 mỗi process) bị giữ bởi request chờ kết nối thứ hai, mọi lời gọi
   hết giờ 30 s. Sửa: tra trên chính kết nối của transaction đầu; `tests/integration/test_rls_request_scope.py` chạy API
   trên pool đúng một kết nối.
2. **Bộ tạo tải đội số đo.** Một `httpx.AsyncClient` chung cho hơn 700 kết nối: pool httpx duyệt mọi kết nối mỗi lần gửi và
   trả kết nối, vòng sự kiện trễ p95 0,65–1,2 s; curl gọi cùng lúc thấy API trả 60–500 ms trong khi báo cáo ghi hàng giây.
   Sửa: mỗi người một client như mỗi người một trình duyệt (CPU của bộ tạo tải 0,5 → 0,1 vCPU) và điều kiện "số đo tin
   được" (§2).
3. **SSE chiếm nửa công việc của API.** Mỗi tab đang mở đọc outbox mỗi giây; profile (py-spy) cho thấy 50% thời gian thread
   API ở `StreamService.next_batch`, 69% trong đó là resolve lại danh tính viewer.
   - a. Nhịp không có event mới không resolve danh tính (không có gì để lộ). Danh tính vẫn được kiểm trước mọi event và ít
     nhất mỗi heartbeat, nên người bị thu hồi quyền vẫn nhận `reset_required` khi org im lặng; danh tính sang org khác thì
     stream reset.
   - b. Lô có event dùng chung một policy và một transaction audit (lô kiểm quyền, Spec 059); quyền đọc hội thoại kiểm một
     lần mỗi hội thoại của lô. Trước đó mỗi event của mỗi tab resolve danh tính, đọc hội thoại, kiểm quyền và ghi audit
     riêng. Sau a và b, SSE còn 18% công việc của API.
4. **Đọc cấu hình agent** (route gọi nhiều nhất, 25% công việc API sau mục 3): mỗi lời gọi nạp policy ba lần, ghi audit ba
   transaction và resolve danh tính hai lần; nay là một lô kiểm quyền, mỗi thứ một lần.
5. **Web app gọi trùng.** Ba view cùng đọc cấu hình của mọi agent. `useApiResource`: các view cùng `cacheKey` bắt đầu đọc
   trong cùng một lượt (cùng commit) dùng chung một request; view đọc lại sau một thay đổi không bao giờ nhận kết quả của
   request bắt đầu trước thay đổi đó. Tải lại trang 37 → 28 lời gọi, trang chính 13 → 9 (ghi lại bằng trình duyệt; sau đó
   main thêm 3 lời gọi khi tải lại trang và báo đã đọc, §1).
6. **Lỗi mạng giả.** Bộ tạo tải gửi đúng lúc uvicorn đóng kết nối rảnh (keep-alive 5 s); trình duyệt tự gửi lại, httpx thì
   không. Client bỏ kết nối rảnh sau 4 s; báo cáo ghi loại lỗi mạng.

### 7.3 Kết luận A7 local

- Quy mô đầy đủ không đạt trên một máy 4 vCPU chứa mọi thứ: tải đóng cân bằng ở ~81 lời gọi/s với p95 2,6–3,2 s, và điều
  kiện số đo không đạt (bộ tạo tải tranh CPU, vòng sự kiện trễ p95 ~0,3 s). Không có lỗi chức năng: 0–0,02% lỗi, mọi run xong
  đúng kết quả.
- Khoảng 30% tải A7 (30 org, 6 run) đạt cả bốn tiêu chí: p95 375 ms ở 46 lời gọi/s, hai process API dùng 0,9 vCPU; lặp lại
  với bản ghi trang mới (báo đã đọc, dò quyền mới) p95 255 ms ở 45 lời gọi/s.
- Kết luận A7 thật ở vòng 2: staging AWS với bộ tạo tải ở máy riêng (§6).

### 7.4 Chi phí mỗi lời gọi và cỡ AWS

Đo ở lần đạt (30 org, 6 run), chia cho số lời gọi HTTP (đã gồm SSE nền của mọi tab):

- API ~19 ms CPU mỗi lời gọi; mỗi process ~0,45 vCPU khi p95 375 ms. PostgreSQL ~5 ms CPU mỗi lời gọi. Runner ~0,04 vCPU mỗi
  run đang chạy (model giả, không tính gọi model thật).
- Mỗi lời gọi đọc mở 5–8 transaction với 16–25 câu lệnh; cộng ping của pool, BEGIN và COMMIT mỗi transaction là 30–50 lượt
  đi về DB. Trên một máy bận, số lượt đi về này khuếch đại độ trễ chờ lịch CPU; trên AWS mỗi lượt thêm độ trễ mạng tới RDS.

Tải A7 khi hệ thống trả nhanh ≈ 46 × 100/30 ≈ 155 lời gọi/s:

- **API** ≈ 155 × 19 ms ≈ 3 vCPU bận. Giữ mức của lần đạt (~45% mỗi process) cần ~7 task 1 vCPU, trong khi production đang
  `api.max_count = 6` với CPU mục tiêu 60%: cho lần chạy A7 vòng 2, đặt tối đa 8 task và mục tiêu 50%, rồi đọc lại từ số đo
  staging.
- **RDS** ≈ 155 × 5 ms ≈ 0,8 vCPU: `db.m7g.large` (2 vCPU) đủ.
- **Kết nối PostgreSQL**: ~16 mỗi process API (pool 5 + 10 và một kết nối LISTEN), ~6 mỗi runner; đo được 155 (2 API, 20
  runner) và 209–224 (4 API, 20 runner). 7 API + 20 runner ≈ 250, tối đa 8 API + 32 runner ≈ 320, dưới `max_connections`
  của `db.m7g.large` (~800 theo bộ nhớ): chưa cần RDS Proxy vì số kết nối.
- **Worker**: 20 run cùng lúc vừa 3 task 8 runner; autoscale theo hàng đợi đủ (§2 tiêu chí 4 đạt ở mọi lần sau mục 1).

### 7.5 Việc tiếp theo (đề xuất, chưa làm)

1. **Bớt transaction mỗi lời gọi** (đòn bẩy lớn nhất còn lại): ping của pool, BEGIN, `set_config` của RLS và COMMIT chiếm
   ~45% thời gian thread API. Hướng: một kết nối cho cả request, gộp đọc danh tính và policy vào transaction của route, ping
   chỉ khi kết nối rảnh lâu. Đụng RLS (Spec 110) và cách hồi phục khi DB failover nên cần quyết định riêng.
2. **SSE không đọc DB khi im lặng**: dispatcher outbox `NOTIFY` org vừa có event, hub LISTEN sẵn có (Spec 021) đánh thức
   stream của org đó; poll mỗi giây chỉ còn làm dự phòng.
3. **Web**: đưa sơ đồ agent lên provider dùng chung (trang chính còn đọc cấu hình hai lượt), gộp 6 lời gọi dò quyền trả 403
   vào một trường quyền của `/auth/me` (mỗi màn mới lại thêm một lời gọi dò, như usage và xuất dữ liệu), mở SSE trước các
   GET đầu để bỏ lượt đọc lại khi `ready`.
4. **Process uvicorn**: nếu staging cho tail cao, chạy hai process mỗi task 2 vCPU thay vì một process mỗi task 1 vCPU (local:
   4 process cho p99 3,4 s so với 4,1 s của 2 process ở cùng tải).
