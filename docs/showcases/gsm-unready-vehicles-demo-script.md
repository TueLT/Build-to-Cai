# Kịch bản demo GSM — xe chưa sẵn sàng và đóng vòng xử lý

> Đây là kịch bản trình diễn và kiểm thử cho Template `green_sm_fleet` được khôi phục theo Spec 179. File này không phải
> bằng chứng rằng toàn bộ hành trình đã pass trên checkout hiện tại. Dữ liệu dùng trong demo là dữ liệu tổng hợp.

## 0. Bản test nhanh — gửi nguyên văn

Trong phòng **Điều hành đội xe**, bốn câu hỏi mẫu của A01 luôn hiện thành nút dưới ô nhập để có thể dùng lại. Bấm nút đầu tiên
**"Kiểm tra đội xe chưa sẵn sàng…"** để điền sẵn câu mở đầu kèm `@A01 Quản lý đội xe`; kiểm tra lại rồi bấm **Gửi**.
Nút thứ hai dùng để test nhanh phân rã tỷ lệ sẵn sàng. Nút thứ ba xuất kết quả vừa có thành file Excel để tải xuống;
nút thứ tư mở luồng báo câu trả lời sai cho admin bằng ticket. Nút chỉ điền câu hỏi, không tự gửi.

Chuẩn bị hai cửa sổ hoặc hai phiên trình duyệt:

- **Phiên A:** đăng nhập **Quản lý phụ trách đội xe**, mở phòng **Điều hành đội xe**.
- **Phiên B:** đăng nhập **Trưởng xưởng kỹ thuật**, cũng mở phòng **Điều hành đội xe** và tab **Việc**.

### Bước 1 — Quản lý gọi agent điều tra và yêu cầu hỏi người

Ở Phiên A, gửi cho **A01 Quản lý đội xe**:

> Kiểm tra tình trạng sẵn sàng đội xe tại mốc dữ liệu mới nhất. Cho tôi tỷ lệ sẵn sàng, phân rã toàn bộ xe chưa sẵn
> sàng, 10 xe chờ phụ tùng lâu nhất, rủi ro hạ tầng sạc và nhu cầu xe của ca tiếp theo. Hãy giao đúng phần việc cho A02,
> A03 và A04, dùng cùng một mốc dữ liệu và nêu rõ nguồn. Sau khi có kết quả, hãy hỏi trực tiếp Trưởng xưởng trong phòng
> xem ca này xưởng có thể nhận bao nhiêu xe và phần nào có thể cam kết. Phải chờ Trưởng xưởng trả lời rồi mới chốt phương án.

**Phải nhìn thấy:**

1. A01 tạo các việc cho agent chuyên môn, không tự bịa số.
2. A02/A03/A04 trả kết quả từ đúng miền dữ liệu.
3. Sau khi có số liệu, A01 hiện câu hỏi dành cho **Trưởng xưởng kỹ thuật** và chuyển sang trạng thái chờ người.
4. Phiên B nhận notification. Nếu A01 trả lời cuối luôn mà không chờ Trưởng xưởng thì dừng test: **fail ở human wait**.

### Bước 2 — Trưởng xưởng trả lời agent

Ở Phiên B, bấm **Trả lời** trên thẻ việc đang chờ của A01 để ô soạn chuyển sang chế độ
**“Trả lời câu hỏi của agent”**, rồi gửi:

> Xưởng có thể nhận 6 xe trong ca này. Bốn xe còn lại chưa thể cam kết cho tới khi kho xác nhận phụ tùng. Hãy ưu tiên
> các xe có thời gian chờ lâu nhất và gửi tôi danh sách theo thứ tự.

**Phải nhìn thấy:**

1. Đúng lượt đang chờ của A01 được tiếp tục; không tạo một cuộc hội thoại mới.
2. A01 ghi rõ đây là thông tin/cam kết do Trưởng xưởng cung cấp.
3. Số liệu xe vẫn lấy từ A02/Fleet DB; câu trả lời của Trưởng xưởng không được dùng thay metric.
4. A01 chốt phương án cho Quản lý nhưng chưa tự tạo task xử lý.

Không gõ nội dung này trực tiếp vào ô **“Gõ / để chọn skill”**: đó là tin nhắn phòng thông thường, không mang
`wait_id`/`wait_revision`, nên A01 vẫn tiếp tục chờ. Nếu đã gửi nhầm, bấm lại **Trả lời** rồi gửi đúng nội dung một lần.

### Bước 3 — Quản lý quyết định giao việc

Ở Phiên A, gửi tiếp:

> Tôi đồng ý phương án. Hãy giao cho Trưởng xưởng xử lý 6 xe mà xưởng vừa cam kết nhận trong ca này. Dùng 6 xe chờ
> phụ tùng lâu nhất trong danh sách A02 đã xác minh; ghi rõ mã xe, mã phụ tùng, việc cần làm và hạn cuối ca.

**Phải nhìn thấy:**

1. A01 đề xuất effect `task_assign` và hiện thẻ duyệt cho Quản lý.
2. Trước khi duyệt, Phiên B chưa có task mới.
3. Phiên A bấm **Duyệt** thì Phiên B mới nhận notification và task ở tab **Việc**.

### Bước 4 — Trưởng xưởng xử lý với agent

Ở Phiên B, mở task vừa nhận, chọn hoàn thành và gửi:

> Đã xử lý theo danh sách được giao. Tôi đã bàn giao lại các xe đủ điều kiện; đề nghị A01 kiểm tra trạng thái trên hệ
> thống trước khi xác nhận đóng việc.

Đánh dấu `done`.

**Phải nhìn thấy:**

1. Phiên A xuất hiện dòng hệ thống báo Trưởng xưởng đã hoàn thành task.
2. Platform tự mở một lượt mới cho A01; Quản lý không phải gõ thêm câu hỏi.
3. A01 gọi A02 kiểm tra đúng 6 xe và tỷ lệ sẵn sàng hiện tại; đồng thời gọi A04 kiểm tra nhu cầu ca tiếp theo.
4. Nếu Fleet DB chưa đổi, A01 phải nói **“xưởng báo xong nhưng hệ thống chưa ghi nhận”**; không được coi lời `done` là
   bằng chứng xe đã sẵn sàng.
5. A01 báo kết quả đóng vòng: xe nào đã sẵn sàng, xe nào chưa, tỷ lệ trước/sau và khả năng đáp ứng ca tiếp theo.

### Bước 5 — nhánh lỗi nên thử thêm

Chạy lại từ Bước 3 với một task khác. Ở Phiên B chọn `cannot_do` và gửi:

> Chưa thể hoàn thành vì kho chưa xác nhận thời điểm phụ tùng về. Tôi chưa thể cam kết bàn giao xe trong ca này.

A01 phải kiểm lại dữ liệu, nêu lý do của Trưởng xưởng và hỏi Quản lý có muốn giao lại hay không. A01 không được tự tạo
task thứ hai.

### Bước 6 — xuất file báo cáo

Quay lại Phiên A và bấm nút mẫu thứ ba của **A01 Quản lý đội xe**:

> Xuất kết quả kiểm tra đội xe vừa rồi thành file Excel gồm Tổng quan, Xe chưa sẵn sàng, Nhu cầu ca tiếp theo và
> Khuyến nghị; lưu file để tôi tải xuống.

**Phải nhìn thấy:**

1. A01 dùng kết quả đã có trong cùng hội thoại; không tự bịa số hoặc lấy số từ một mốc khác.
2. A01 nạp skill `creating-xlsx`, tạo `.xlsx` trong sandbox rồi gọi `files_save` cho file cuối.
3. Câu trả lời có file Excel để tải xuống. Mở file phải có các sheet/nội dung đã yêu cầu.

Muốn đổi định dạng, vẫn nhắn **A01**: “Tạo báo cáo Word từ kết quả vừa rồi…” hoặc “Tạo PowerPoint 5 slide từ kết quả
vừa rồi…”. Nếu có file mẫu, đính kèm rồi yêu cầu A01 điền theo mẫu; A01 dùng `filling-document-templates`.

Kiểm thử live local ngày 05/12/2026: A01 đã nạp `creating-xlsx`, sửa một lỗi định dạng sau lần dựng đầu, tạo và lưu
`Kiem_tra_doi_xe_2026-12-05.xlsx` (5 sheet, 48 dòng, 11.262 byte) thành file hội thoại tải xuống được.

## 1. Kết luận nhanh

Luồng cũ vẫn còn dưới hình thức phù hợp với platform hiện tại:

1. Quản lý hỏi A01 về xe chưa sẵn sàng.
2. A01 giao việc cho các agent chuyên môn: A02 tình trạng xe, A03 hạ tầng sạc và A04 nhu cầu khu vực.
3. Khi cần cam kết hoặc thông tin chỉ người trong nhóm biết, A01 dùng `ask_member` hỏi Trưởng xưởng trong phòng.
4. Trưởng xưởng nhận notification, trả lời ngay trong phòng; run của A01 tiếp tục sau câu trả lời đó.
5. A01 tách rõ số liệu từ tool và ý kiến/cam kết do người cung cấp, rồi tổng hợp phương án cho Quản lý.
6. Chỉ khi Quản lý yêu cầu giao xưởng, A01 đề xuất effect `task_assign` gửi tới role `truong-xuong`.
7. Quản lý duyệt thẻ effect; platform mới tạo task và thông báo cho Trưởng xưởng.
8. Trưởng xưởng xử lý và trả kết quả `done` hoặc `cannot_do`.
9. Vì `task_assign` bật `wake_agent_on_result`, platform mở một lượt mới cho A01 trong hội thoại gốc.
10. A01 giao A02 và A04 kiểm lại dữ liệu, rồi báo trạng thái trước/sau cho Quản lý.

Trong màn hình, các agent được phối hợp bằng delegation/progress/task card. Đây không phải thao tác `@mention` giả lập.
Phòng **Điều hành đội xe** có Quản lý, Trưởng xưởng và A01–A04, nhưng quyền thực thi vẫn được kiểm theo từng người gửi.

Không phải mọi kịch bản GSM v0 đều được đưa lại vào runtime. Hero flow rất cũ “headline → SharePoint/KB → chuyển task
cho nhân lực” của Spec 002 chỉ còn là tài liệu lịch sử. File này mô tả luồng đội xe/xưởng đang có trong Template hiện tại.

## 2. Phân biệt task vận hành và ticket hỗ trợ

Hai khái niệm này khác nhau:

| Loại | Dùng khi nào | Người nhận | Kết quả |
| --- | --- | --- | --- |
| `task_assign` | Giao xử lý xe, phụ tùng, bàn giao hoặc lịch xưởng | Trưởng xưởng | Task nghiệp vụ + notification; kết quả đánh thức A01 để kiểm lại |
| Admin ticket `T-n` | Báo câu trả lời sai, dữ liệu thiếu/sai, thiếu quyền hoặc cần khả năng mới | Quản trị org | Admin xem ticket, điều tra và có thể đề xuất sửa Template |

Kịch bản chính bên dưới dùng `task_assign`, không dùng admin ticket.

## 3. Trạng thái hiện tại

| Thành phần | Trạng thái trong source | Bằng chứng |
| --- | --- | --- |
| A01 giao A02–A04 | Có cấu hình | `agents/gsm-quan-ly-doi-xe.yaml` khai `delegates` và chỉ dẫn giao song song |
| Phòng Điều hành đội xe | Có cấu hình | `rooms.yaml` khai Quản lý, Trưởng xưởng và A01–A04 |
| A01 hỏi trực tiếp người trong phòng | Có cơ chế platform | `ask_member` tạo human wait, gửi notification và resume cùng run sau câu trả lời |
| Đọc xe chưa sẵn sàng | Có tool thật | `fleet_get_readiness`, `fleet_list_unready_vehicles` qua MCP `fleet-db` |
| Giao việc cho Trưởng xưởng | Có cấu hình | `effects.yaml` khai `task_assign`, recipient role `truong-xuong` |
| Chờ quản lý duyệt trước khi tạo việc | Có cơ chế platform | Effect gửi người khác requester đi qua human approval |
| Đóng vòng khi xưởng trả kết quả | Có cơ chế platform | `wake_agent_on_result: true`; Spec 085 có integration test và lịch sử chạy model thật |
| Admin ticket | Tool và skill tồn tại | `ticket_create`, `ticket_list`, `ticket_comment`, skill `filing-tickets` |
| E2E mới sau khi phục hồi GSM | **Chưa xác nhận** | Cần chạy toàn bộ kịch bản này trên checkout hiện tại trước khi trình diễn |

A01 bind skill `filing-tickets` và các tool `ticket_create`, `ticket_list`, `ticket_comment`; nút ticket là biến thể governance
sau kịch bản chính. Luồng vẫn phải qua preview và xác nhận rõ ràng của requester trước khi tạo `T-n`.

## 4. Chuẩn bị

Từ root repo:

```bash
npm run db:up
npm run gsm:db:setup
npm run gsm:setup
```

Chạy các tiến trình cần thiết:

```bash
npm run dev:all
npm run mcp:fleet-db
```

Kiểm tra trước demo:

```bash
npm run template:validate -- templates/green_sm_fleet
npm run fleet:db:verify
npm run gsm:preflight -- --allow-offline-drive
```

Các tài khoản mẫu cần dùng:

| Lượt | Người mẫu | Role |
| --- | --- | --- |
| Điều tra và duyệt | Quản lý phụ trách đội xe | `quan-ly-doi-xe` |
| Nhận và hoàn thành việc | Trưởng xưởng kỹ thuật | `truong-xuong` |

Mở space **Ban Quản lý đội xe**. Có thể thực hiện trong hội thoại riêng với A01 hoặc trong phòng **Điều hành đội xe**;
để dùng được `ask_member` và quan sát người–agent phối hợp, kịch bản chính **bắt buộc chạy trong phòng**.

Phòng hiện có hai người: Quản lý là requester và Trưởng xưởng là người A01 có thể hỏi. Tổng giám đốc vận hành chưa thuộc
role của phòng, vì vậy A01 không được `ask_member` người này trong cấu hình hiện tại. Muốn trình diễn agent hỏi từ hai
người không phải requester cần một thay đổi Template riêng; không giả vờ đã ping nhiều người khi phòng chưa khai họ.

## 5. Kịch bản chính

### Cảnh 1 — quản lý yêu cầu điều tra

Đăng nhập bằng **Quản lý phụ trách đội xe**, chọn **A01 Quản lý đội xe** và gửi nguyên văn:

> Kiểm tra tình trạng sẵn sàng đội xe tại mốc dữ liệu mới nhất. Cho tôi tỷ lệ sẵn sàng, phân rã toàn bộ xe chưa sẵn
> sàng, 10 xe chờ phụ tùng lâu nhất, rủi ro hạ tầng sạc và nhu cầu xe của ca tiếp theo. Hãy giao đúng phần việc cho các
> agent chuyên môn, dùng cùng một mốc dữ liệu và nêu rõ nguồn. Sau khi có dữ liệu, hãy hỏi trực tiếp Trưởng xưởng trong
> phòng về năng lực nhận xe trong ca và phần nào xưởng có thể cam kết; chờ ông ấy trả lời rồi mới chốt phương án.

Kết quả cần quan sát:

- A01 lập kế hoạch nếu chế độ và skill hiện hành yêu cầu.
- A01 viết progress note dạng “Tôi sẽ nhờ …”, không tuyên bố đã có kết quả trước khi agent con trả lời.
- A02 xác minh tỷ lệ sẵn sàng, tử số/mẫu số, phân rã và danh sách xe.
- A03 kiểm tra nghẽn/lỗi trạm sạc trong cùng mốc hoặc khung liên quan.
- A04 kiểm tra số xe cần cho ca tiếp theo.
- Các phần độc lập được giao song song; mỗi agent chỉ gọi tool thuộc miền của mình.
- Sau kết quả chuyên môn, A01 không kết thúc ngay mà chuyển sang Cảnh 2 để hỏi người.

Không chấm pass bằng một con số ghi cứng trong file này. Số phải khớp kết quả `fleet-db` tại `sim_now` và phải nêu đúng
`data_as_of`.

### Cảnh 2 — A01 hỏi người trong nhóm và chờ phản hồi

A01 cần dùng `ask_member` hỏi **Trưởng xưởng kỹ thuật**, ví dụ:

> Dữ liệu hiện có 10 xe chờ phụ tùng lâu nhất cần xem xét cho ca này. Xưởng có thể nhận xử lý bao nhiêu xe trong ca,
> nhóm nào có thể cam kết và phần nào còn phụ thuộc xác nhận kho phụ tùng?

Kết quả cần quan sát:

1. Run của A01 chuyển sang `waiting_human` với lý do `input`; đây không phải approval.
2. Trưởng xưởng nhận notification câu hỏi trong phòng và thấy nút/trường trả lời.
3. Người khác ngoài người được hỏi không được trả lời thay; requester là Quản lý có thể bỏ chờ hoặc trả lời thay khi cần.
4. Trưởng xưởng trả lời, ví dụ:

   > Xưởng có thể nhận 6 xe trong ca này. Bốn xe còn lại chưa thể cam kết cho tới khi kho xác nhận phụ tùng; ưu tiên các
   > xe có thời gian chờ lâu nhất và gửi lại danh sách theo thứ tự.

5. Platform resume đúng run của A01. Trong context phải ghi rõ đây là **“Trả lời của Trưởng xưởng kỹ thuật”**.
6. A01 dùng câu trả lời làm ràng buộc/cam kết của người, không biến nó thành số liệu Fleet DB. Nếu người nói trạng thái
   xe hoặc tồn kho mâu thuẫn với tool, A01 phải nêu mâu thuẫn và ưu tiên kiểm lại dữ liệu trước khi kết luận.
7. A01 trả phương án cho Quản lý: số liệu có nguồn từ A02–A04, phần cam kết ghi rõ do Trưởng xưởng cung cấp. Chưa tạo task
   ở cảnh này.

Nếu A01 chỉ viết “đã hỏi Trưởng xưởng” nhưng run không chờ, Trưởng xưởng không nhận notification hoặc không có reply
resume thì kịch bản **fail**.

### Cảnh 3 — quản lý yêu cầu giao xưởng

Sau khi A01 trả danh sách xe, gửi:

> Giao cho Trưởng xưởng xử lý 10 xe chờ phụ tùng lâu nhất vừa xác minh. Trong việc giao ghi rõ mã xe, mã phụ tùng, việc
> cần làm và hạn hoàn thành trong ca hiện tại.

Kết quả cần quan sát:

1. A01 nhờ A02 xác nhận lại đúng các mã xe nếu kết quả trước chưa đủ để bind effect.
2. A01 tạo đề xuất `task_assign`, không tự coi việc đã được giao.
3. Thẻ duyệt nói rõ: duyệt sẽ tạo đúng task này cho **Trưởng xưởng kỹ thuật**.
4. Payload có `title`, `summary`, `viec_can_lam`, `xe` và `han`; mã xe phải đến từ kết quả A02.
5. Chỉ sau khi Quản lý bấm **Duyệt**, platform mới tạo task và notification cho Trưởng xưởng.

Nếu bấm **Từ chối**, không được có task mới. Nếu yêu cầu sửa, phải có revision mới; quyết định cũ không áp dụng cho nội
dung mới.

### Cảnh 4 — Trưởng xưởng xử lý và trả kết quả

Chuyển sang **Trưởng xưởng kỹ thuật**:

1. Mở tab **Việc** và chọn task vừa được tạo.
2. Chọn một trong hai nhánh kiểm thử:

**Nhánh A — báo đã xong**

> Đã kiểm tra và xử lý theo danh sách được giao. Các xe đủ điều kiện đã được bàn giao lại; đề nghị hệ thống kiểm tra lại
> trạng thái vận hành.

Đánh dấu `done`.

**Nhánh B — không làm được**

> Chưa thể hoàn thành vì phụ tùng chưa về kho. Cần xác nhận thời điểm nhập kho trước khi giao lại việc.

Đánh dấu `cannot_do`.

Lời báo của Trưởng xưởng là dữ liệu do người gửi, không phải bằng chứng rằng trạng thái xe trong Fleet DB đã thay đổi.

### Cảnh 5 — platform đánh thức A01 và đóng vòng

Quay lại tài khoản **Quản lý phụ trách đội xe** và hội thoại gốc.

Kết quả cần quan sát:

- Có dòng hệ thống cho biết Trưởng xưởng đã báo xong hoặc báo không làm được, kèm nút mở đúng task.
- Platform mở đúng một lượt mới cho A01; không cần Quản lý gõ thêm câu hỏi.
- A01 giao song song:
  - A02 kiểm tra trạng thái hiện tại của đúng các xe trong task và tỷ lệ sẵn sàng toàn đội.
  - A04 kiểm tra số xe cần của ca tiếp theo tại cùng mốc.
- A01 so sánh trước/sau và báo xe nào đã sẵn sàng, xe nào chưa, cùng mức đáp ứng nhu cầu ca tới.
- Nếu Trưởng xưởng báo `done` nhưng Fleet DB chưa đổi, A01 phải nói rõ: **“xưởng báo xong nhưng hệ thống chưa ghi nhận”**.
- Nếu `cannot_do`, A01 nêu lý do người nhận gửi, kiểm lại dữ liệu và hỏi Quản lý có muốn giao lại không; A01 không tự
  tạo `task_assign` thứ hai.

## 6. Biến thể mở đầu bằng cảnh báo chủ động

A05 **Cảnh báo đầu ca** có routine ở đầu ca. Khi có cảnh báo hợp lệ, A05 đề xuất effect `fleet_send_alert` tới Quản lý;
cảnh báo chỉ được gửi sau bước duyệt áp dụng. Sau khi nhận cảnh báo, Quản lý có thể mở Cảnh 1 bằng câu:

> Điều tra cảnh báo xe chưa sẵn sàng này. Xác minh tiền đề trước, sau đó phối hợp A02–A04 để tìm nguyên nhân và đề xuất
> việc cần làm trước ca tiếp theo.

Biến thể này phụ thuộc routine, đồng hồ mô phỏng và quy tắc cảnh báo nên không dùng làm đường demo duy nhất. Đường hỏi A01
trực tiếp ở Cảnh 1 ổn định hơn.

## 7. Biến thể admin ticket — không phải task xử lý xe

Sau khi A01 đã trả lời trong kịch bản chính, bấm nút thứ tư dưới ô nhập. Nút điền sẵn yêu cầu sau:

> Báo admin rằng câu trả lời vừa rồi dùng sai mốc dữ liệu; tạo bản nháp ticket kèm câu hỏi, câu trả lời và tool đã chạy,
> chờ tôi xác nhận rồi mới gửi.

Luồng đúng:

1. Agent gọi `ticket_create` với `preview: true`.
2. Hiện toàn bộ bản nháp cho requester.
3. Chỉ khi requester xác nhận rõ ràng mới gọi `preview: false` và tạo ticket `T-n`.
4. Admin ở org cha dùng **Admin assistant** (`admin-assistant`) để đọc ticket, trace và Template của space con; mọi sửa
   Template vẫn hiện thẻ diff chờ admin duyệt.

Ở phía admin, đăng nhập **Quản trị showcase Green SM**, mở ticket từ chuông hoặc trang **Tickets**, rồi nhắn
**Admin assistant**:

> Xem T-n, đọc trích đoạn và trace, giải thích nguyên nhân và đề xuất thay đổi nhỏ nhất. Chưa áp thay đổi khi tôi chưa duyệt.

Nếu Admin assistant đề xuất `template_update`, thẻ diff phải tiếp tục chờ admin duyệt ngay cả khi chế độ duyệt là Tự động.

Kiểm thử live local ngày 05/12/2026 đã đi qua đủ phần tạo ticket: nút mẫu → bản nháp `preview: true` → human wait →
xác nhận → resume cùng run → tạo `T-1`. Người gửi xem được ticket nhưng không có quyền quản lý; admin ở org cha xem được
đầy đủ ticket của space con, gồm câu hỏi, câu trả lời, trace tool và nguồn hội thoại. Việc Admin assistant đề xuất rồi áp
`template_update` chưa nằm trong lần kiểm thử này.

## 8. Checklist pass/fail

Kịch bản chỉ được gọi là pass end-to-end khi đủ các điều kiện:

- [ ] A01 thực sự tạo child assignments cho đúng A02–A04, không chỉ viết tên agent trong câu trả lời.
- [ ] A01 thực sự mở `ask_member` tới Trưởng xưởng; người đó nhận notification và câu trả lời resume đúng run.
- [ ] Câu trả lời của người được gắn nhãn là human input, không bị coi là metric/evidence từ tool.
- [ ] Số liệu xe đến từ `fleet-db`; tài liệu/quy định đến từ nguồn knowledge/Drive được phép.
- [ ] Tất cả số liệu dùng cùng mốc và có nguồn/mốc dữ liệu.
- [ ] Phân tích đơn thuần không tự tạo task cho xưởng.
- [ ] `task_assign` chỉ tạo task sau quyết định duyệt hợp lệ.
- [ ] Trưởng xưởng nhìn thấy task và gửi được `done` hoặc `cannot_do`.
- [ ] Một kết quả task chỉ đánh thức A01 đúng một lần trong đúng hội thoại gốc.
- [ ] A01 kiểm lại bằng A02/A04, không coi lời người nhận là bằng chứng dữ liệu.
- [ ] Nhánh từ chối không tạo task; nhánh sửa tạo revision mới.
- [ ] Không có credential, dữ liệu người thật hoặc số liệu doanh nghiệp thật trong output/demo.

## 9. Phần cần kiểm trước khi mang đi trình diễn

Source và test generic chứng minh các cơ chế riêng lẻ còn tồn tại, còn Spec 085 lưu bằng chứng lịch sử của luồng đóng vòng.
Sau khi phục hồi Template theo Spec 179, vẫn cần chạy lại ít nhất:

1. Cảnh 1 với model thật và Fleet MCP thật.
2. Cảnh 2 với hai phiên người dùng thật: notification, reply và resume cùng run.
3. Cảnh 3 tới khi task đã được duyệt và tạo thật.
4. Cả hai nhánh `done` và `cannot_do` của Cảnh 4–5.
5. Một nhánh reject để chứng minh không có task ngoài ý muốn.
6. Playwright E2E/journey và full suite theo cổng merge hiện hành.

Không dùng health check, unit test scripted hoặc việc Template validate thành công để khẳng định toàn bộ kịch bản nghiệp vụ
đã chạy end-to-end.
