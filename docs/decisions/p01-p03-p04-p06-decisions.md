# Ghi nhận quyết định P01, P03, P04 và P06 — Execution và showcase tuần 1

> Ngày: 18/09/2026. Người chốt: Project Lead (người dùng), qua trao đổi trực tiếp.
> P01.1–P01.5, P03.1–P03.9, P04.1–P04.5 và P06.1–P06.8 đã được ghi nhận như bên dưới; P01.6 còn thảo luận. P03.2 cần BE/AI rà chi tiết field trước khi tạo database. P04.3–P04.4 mở rộng yêu cầu tuần 1, cần cụ thể hóa danh sách cấu hình và acceptance khi giao việc. P06.5 giới hạn bộ tài liệu tuần 1 ở phạm vi demo kiến trúc, chưa đại diện toàn bộ tài liệu của dự án.

File này tổng hợp quyết định cho P01, P03, P04 và P06 trong [todo.md](../../todo.md). Theo yêu cầu, giữ nguyên các tài liệu gốc và tên file ghi nhận này. Đây là ghi nhận quyết định, chưa phải bản cập nhật đầy đủ contract/schema hoặc bằng chứng đã triển khai.

Phạm vi: F02 (conversation), F03 (task), F04 (routine), F05 (agent configuration), F10 (run lifecycle), F12 (delegation), F13 (checkpoint/recovery), F19–F20 (RAG), F22 (SharePoint connector), F26 (human approval), F32 (RAG eval), F33 (persistence), F34 (test và demo); hero flow GSM tuần 1, mốc review 22/09/2026. Tham chiếu: [Spec 002](../specs/002-gsm-week1.md), [Spec 003](../specs/003-execution-state.md), [Spec 004](../specs/004-api-events.md), [Spec 006](../specs/006-demo-data.md).

## P01.1 — Chat thường và routine alert không tạo task trên board

**Đã chốt:** không tự tạo task trên board cho chat thường hoặc cảnh báo routine. Agent vẫn có run để thực hiện yêu cầu; run có thể không gắn task (`task_id` nullable).

Ví dụ GSM: routine 9h chạy, Agent 1 đọc headline fixture và gửi cảnh báo. Chưa có task điều tra trên board. Khi vận hành yêu cầu điều tra tiếp, áp dụng P01.2.

Quyết định này nói về việc tạo task. Riêng thứ tự cảnh báo → human hỏi tiếp → coordinator điều tra là flow GSM đã xác nhận; không suy rộng thành quy tắc cấm mọi routine khác delegation.

## P01.2 — Một cuộc điều tra tạo một task duy nhất

**Đã chốt:** follow-up yêu cầu điều tra tạo một task điều tra. Agent 1, coordinator và hai specialist có run riêng nhưng cùng thuộc task này.

Ví dụ: vận hành yêu cầu “Kiểm tra GSM có tình trạng tương tự không”. Board có một task điều tra; lấy số liệu SharePoint và tìm evidence trong KB là các phần xử lý của task đó.

## P01.3 — Delegation tạo assignment và child run

**Đã chốt:** delegation chỉ tạo assignment và child run, không tự sinh thêm task trên board.

Ví dụ: coordinator giao SharePoint specialist tính số liệu và KB specialist tìm evidence. Hai phần giao việc nằm dưới task điều tra chung, không trở thành hai task độc lập trên board.

## P01.4 — Task HR riêng, liên kết task điều tra

**Đã chốt:** sau khi human duyệt chuyển HR, tạo task HR riêng, liên kết với task điều tra và gửi notification cho HR. Task HR giữ trạng thái `open`; demo dừng khi HR nhận task/notification.

Ví dụ: vận hành duyệt giao HR xem xét vấn đề từ báo cáo điều tra. Hệ thống tạo task HR mới kèm nội dung đã duyệt và liên kết về cuộc điều tra. Demo chưa chạy bước HR xử lý hoặc tự đưa task HR sang `in_progress`/`completed`. Quyền xem nguồn và conversation vẫn theo policy hiện hành.

## P01.5 — Một yêu cầu chính đang chạy; yêu cầu mới xếp hàng

**Đã chốt, thay đổi so với proposal gốc:** mỗi conversation chỉ có một yêu cầu chính đang chạy. Yêu cầu chính mới được đưa vào hàng chờ; khi yêu cầu hiện tại chạy xong mới xử lý yêu cầu tiếp theo.

Ví dụ: agent đang điều tra GSM, người dùng gửi thêm “Sau đó tổng hợp báo cáo tuần” trong cùng conversation. Yêu cầu báo cáo tuần chờ đến khi yêu cầu điều tra kết thúc mới bắt đầu.

Proposal cũ trong `todo.md` và Spec 003 trả conflict khi đang có yêu cầu chính active. Project Lead chọn **xếp hàng chờ**, không từ chối chỉ vì conversation đang bận.

Ranh giới cần giữ khi cụ thể hóa: hàng chờ áp dụng cho yêu cầu chính mới. Child run, human reply và approval phục vụ yêu cầu hiện tại vẫn cần được tiếp nhận để yêu cầu đó hoàn tất; không xếp chúng sau chính yêu cầu đang chờ phản hồi.

Chi tiết như giới hạn hàng chờ, hủy/sửa yêu cầu đang chờ, lưu/khôi phục và xử lý khi yêu cầu trước lỗi hoặc bị hủy chưa được chốt trong trao đổi này.

## P01.6 — Command kết hợp prompt thường: còn thảo luận

**Chưa chốt cơ chế cuối cùng.** Project Lead muốn tiếp tục thảo luận theo hướng:

- Có danh sách command, ví dụ `/delegate @nova ...`.
- Vẫn giao work được bằng prompt chat bình thường, không bắt buộc nhớ command.
- Có rule xác định khi nào agent chuyển sang thực hiện work.

Ví dụ ý tưởng của Project Lead: người dùng gõ “tạo ảnh ...” thì hệ thống nhận biết cần gọi công cụ tạo ảnh. Đây là phép ví von về trải nghiệm mong muốn, không bổ sung feature tạo ảnh vào scope cAI hoặc xác nhận thiết kế routing cụ thể.

Ví dụ trong cAI để thảo luận: `/delegate @nova kiểm tra tình hình GSM` và “Nova, hãy kiểm tra tình hình GSM giúp tôi” đều có thể là cách giao việc. Danh sách command, cú pháp, rule nhận biết, xử lý câu mơ hồ và thời điểm tạo task vẫn cần thống nhất.

Chưa duyệt việc bắt người dùng tự chọn `chat` hay `work`, cũng chưa chốt giữ hay thay field API `intent: chat|work`. Rule nhận biết work không thay thế kiểm quyền và approval hiện hành.

## P03 — Các quyết định bổ sung ngày 18/09/2026

Người chốt: Project Lead (người dùng). Nguồn: xác nhận trực tiếp cho từng mục P03.1–P03.9, sau phần giải thích proposal trong hội thoại.

### P03.1 — Mỗi run có checkpoint riêng trong PostgreSQL

**Đã chốt:** `thread_id = run_id`; mỗi run dùng một LangGraph thread, lưu checkpoint trong PostgreSQL. Namespace theo org như proposal P03.1.

Ví dụ: agent đang xử lý thì hệ thống gián đoạn; khi khôi phục có thể đọc tiến độ đã lưu của đúng run đó.

### P03.2 — Duyệt cấu trúc ghi nhận; BE/AI rà chi tiết field

**Đã chốt:** duyệt cấu trúc ghi nhận trong Spec 003 để xác định task nào, run nào, ai giao ai, kết quả và lần duyệt nào liên quan với nhau. Bao gồm các logical records, ID/linkage, dedupe keys và state tối thiểu phục vụ theo dõi và khôi phục.

**Điều kiện trước khi tạo database:** BE/AI rà chi tiết field. Việc duyệt cấu trúc không có nghĩa mọi field, kiểu dữ liệu, constraint hoặc migration đã được rà và chốt đầy đủ.

Ví dụ: kết quả từ SharePoint phải truy ngược được về đúng assignment, run và task điều tra GSM, tránh ghép sang công việc khác.

### P03.3 — Trạng thái run và lý do chờ

**Đã chốt:** dùng các trạng thái `queued`, `running`, `waiting_children`, `waiting_human`, `succeeded`, `failed`, `cancelled`. Lý do chờ người phân biệt `approval` (chờ duyệt), `access` (chờ xử lý quyền), `input` (chờ thông tin).

Ví dụ: hệ thống hiển thị “Chờ vận hành duyệt chuyển HR”, thay vì chỉ báo đang xử lý.

### P03.4 — Resume cùng run; retry sau kết thúc tạo run mới

**Đã chốt:** resume sau wait hoặc crash tiếp tục cùng run. Explicit retry khi run đã ở trạng thái kết thúc tạo run mới, có liên kết với run cũ.

Ví dụ: hệ thống gián đoạn sau khi human duyệt thì khôi phục run cũ và tiếp tục từ trạng thái đã ghi nhận. Nếu run đã lỗi và người dùng chủ động thử lại, lần thử lại có run riêng để truy vết.

### P03.5 — Ghi nhận phân công trước khi chạy child

**Đã chốt:** ghi parent outcome, assignment và pending dispatch trước khi chạy child. Parent chờ children; kết quả được lưu theo assignment ID.

Ví dụ: coordinator giao hai nhánh SharePoint và KB. Nhánh nào xong trước thì giữ kết quả đúng phân công, không ghi đè kết quả nhánh còn lại. Các child có thể chạy song song trong cùng yêu cầu chính; vẫn giữ giới hạn P01.5 cho các yêu cầu chính trong conversation.

### P03.6 — Coordinator công bố report một lần

**Đã chốt:** coordinator công bố report và gửi yêu cầu approval. Agent 1 nhận receipt, không phát lại cùng final report.

Ví dụ: người vận hành nhận một báo cáo GSM, không nhận hai bản giống nhau từ coordinator và Agent 1.

### P03.7 — Lưu pending effect, receipt và đối chiếu khi khôi phục

**Đã chốt:** dùng durable pending effect, receipt và reconciliation để phục hồi. Không coi checkpoint tự bảo đảm effect không bị lặp.

Ví dụ: đã tạo task HR nhưng hệ thống gián đoạn trước khi báo thành công; lúc khôi phục phải đối chiếu record/receipt để nhận ra task đã tồn tại, tránh tạo thêm task mới.

### P03.8 — Tạo HR task, notification và receipt trong cùng transaction

**Đã chốt:** `CreateHRHandoff` tạo HR task, notification record và receipt trong cùng PostgreSQL transaction. Chỉ báo thành công sau commit.

Ví dụ: tránh lưu notification trỏ tới task chưa được tạo. Quyết định này nói về các record trong database; không khẳng định việc hiển thị hay gửi thông báo qua mọi kênh bên ngoài hoàn thành đồng thời.

### P03.9 — Trạng thái task do root workflow owner tổng hợp

**Đã chốt:** vòng đời task dùng `open → in_progress → waiting → completed|failed|cancelled`. Root workflow owner tổng hợp trạng thái; child không tự complete task chung.

Human từ chối chuyển HR thì task điều tra kết thúc với kết quả “không chuyển việc”, không tạo task HR. Nếu được duyệt, task HR riêng được tạo và giữ `open` tại điểm dừng demo theo P01.4.

Ví dụ: SharePoint specialist tính xong nhưng KB chưa trả evidence thì task điều tra chưa được coi là hoàn thành chỉ vì nhánh SharePoint đã xong.

### Phần vẫn cần cụ thể hóa sau khi chốt P03

- BE/AI rà chi tiết field trước khi tạo database theo P03.2.
- Cách chuyển sang yêu cầu tiếp theo trong hàng chờ P01.5 khi yêu cầu hiện tại lỗi hoặc bị hủy chưa được chốt trong lần xác nhận này.
- Worker deployment, claim/lease, budget, timeout, retry limits, retention và SQL driver/migration vẫn cần lựa chọn cụ thể theo các mục cấu hình liên quan trong `todo.md`.

## P04 — Các quyết định bổ sung ngày 18/09/2026

Người chốt: Project Lead (người dùng). P04.1, P04.2 và P04.5 đồng ý proposal; P04.3 và P04.4 ghi nhận yêu cầu mở rộng công việc tuần 1 so với proposal ban đầu.

### P04.1 — Showcase tuần 1 trên Web app

**Đã chốt:** Web app là kênh showcase tuần 1. Teams gateway vẫn nằm trong final scope nhưng không chặn hero flow đầu tiên.

Ví dụ: vận hành xem cảnh báo, chat và duyệt chuyển HR trên Web app trong buổi demo.

### P04.2 — Headline qua fixture adapter

**Đã chốt:** headline đi qua fixture adapter, có nhãn mô phỏng và citation tới fixture; chưa cần live crawler VnExpress.

Ví dụ: cảnh báo trỏ tới bản tin mô phỏng dùng trong demo, không dùng URL báo thật để chứng minh số liệu fixture. SharePoint connector và RAG vẫn chạy thật theo baseline đã xác nhận.

### P04.3 — Làm và demo được Set routine/schedule profile cho agent trong tuần 1

**Yêu cầu đã chốt của Project Lead:** “Làm luôn feature Set routine/schedule profile cho agent trong tuần 1 và có thể demo được”.

Tuần 1 phải có tính năng thiết lập routine/schedule profile cho agent hoạt động thực tế và trình diễn được. Yêu cầu này mở rộng proposal ban đầu vốn chỉ cho phép kích routine để rehearsal; chỉ có nút chạy thử hoặc lịch seed sẵn chưa đáp ứng phần thiết lập lịch mà Project Lead yêu cầu.

Ví dụ minh họa: thiết lập lịch cho Agent 1 theo dõi headline lúc 9h, lưu cấu hình và quan sát agent chạy theo lịch đã thiết lập. Timezone và các trường cấu hình chi tiết chưa được tự chọn qua ví dụ này.

Chi tiết nút kích rehearsal, cách reset và xử lý occurrence bị bỏ lỡ vẫn cần cụ thể hóa; không coi câu xác nhận này là đã duyệt đầy đủ cơ chế rehearsal. Routine phải đi qua execution path và policy của hệ thống.

### P04.4 — Hoàn thành phần cấu hình liên quan đến showcase

**Yêu cầu đã chốt của Project Lead:** “Hoàn thành hết cho tôi”.

Ghi nhận trong ngữ cảnh P04.4 về routine, agent config và demo: yêu cầu hoàn thành phần cấu hình và các màn hình cấu hình liên quan trong tuần 1, thay cho phương án chỉ chuẩn bị seed/setup và hoãn hoàn thiện màn hình cấu hình. Seed/setup nếu dùng để hỗ trợ chuẩn bị không thay cho tính năng cấu hình hoàn chỉnh được yêu cầu.

Ví dụ minh họa: người demo thao tác cấu hình trên ứng dụng, lưu và sử dụng được cấu hình đó để chạy flow; không phải sửa dữ liệu thủ công mỗi lần muốn thay cấu hình.

Danh sách chính xác các màn hình, field và thao tác thuộc “hoàn thành hết” chưa được liệt kê trong trao đổi. Cần cụ thể hóa với Project Lead khi giao task; chưa suy rộng thành yêu cầu hoàn thành toàn bộ F01–F34 trong tuần 1.

### P04.5 — Duyệt tiêu chí bàn giao A01–A06 và các nhánh cơ bản

**Đã chốt:** dùng acceptance A01–A06 và các nhánh cơ bản trong Spec 002 làm tiêu chí bàn giao tuần 1.

- **A01:** routine/alert và follow-up hoạt động trong cùng conversation.
- **A02:** delegation đúng luồng và giới hạn quyền requester/agent/task.
- **A03:** fetch SharePoint và ingest/embed/retrieve KB thật trên dữ liệu fixture.
- **A04:** report đúng số liệu, có nguồn; không đánh đồng trạng thái tài xế hoặc khẳng định nguyên nhân khi thiếu bằng chứng.
- **A05:** approve/reject/revision thực sự chi phối việc tạo task/notification HR, không chỉ đổi thông báo trên UI.
- **A06:** HR nhận task/notification thật, đọc lại được theo quyền; task HR còn mở và không có bước HR xử lý tiếp trong demo.

Các nhánh cần kiểm gồm: reject không tạo HR task/notification; yêu cầu sửa phải xin duyệt revision mới; thiếu quyền chặn trước fetch/retrieval/context; thiếu evidence phải nói rõ phần chưa biết; gửi approval lặp không tạo task/notification logic trùng.

Ví dụ: UI hiện “Đã chuyển HR” nhưng tài khoản HR không đọc được task được giao thì chưa đạt. Việc duyệt tiêu chí không xác nhận hệ thống hiện tại đã đạt các tiêu chí đó.

### Phần cần cụ thể hóa sau khi chốt P04

- FE/BE/AI/DEVOPS phối hợp xác định màn hình, field, thao tác, API và acceptance cho Set routine/schedule profile và phần cấu hình P04.4; TESTING kiểm chứng flow.
- Timezone, rehearsal/reset, occurrence bị bỏ lỡ và các hành vi lịch chưa được quyết định cụ thể trong lần ghi nhận này.
- A01–A06 đã được duyệt cho hero flow; cần bổ sung tiêu chí kiểm riêng cho phần cấu hình được yêu cầu thêm ở P04.3–P04.4.
- Chỉ số, baseline/ngưỡng, bằng chứng nguyên nhân và việc có cho chuyển HR khi báo cáo thiếu một nhánh vẫn cần chốt theo các mục liên quan trong `todo.md`; P04.5 không tự điền giá trị cho những phần còn mở này.
- Khi giao implementation, cần đối chiếu lại Spec 002, Spec 004 và kế hoạch tuần 1: các đoạn cho phép chỉ seed/setup hoặc để API cấu hình routine/agent ngoài gói tuần 1 chưa phản ánh yêu cầu mới. Lần này chỉ cập nhật file ghi nhận theo yêu cầu.

## P06 — Các quyết định bổ sung ngày 18/09/2026

Người chốt: Project Lead (người dùng). P06.1–P06.4 và P06.6–P06.8 đồng ý proposal; P06.5 được chốt với giới hạn tuần 1 là demo kiến trúc trên bộ tài liệu phục vụ hero flow, chưa phải bộ tài liệu đầy đủ của toàn dự án. Mục P06.6 được người dùng nêu hai lần với cùng lựa chọn “đồng ý”, nên chỉ ghi nhận một quyết định.

### P06.1 — Dữ liệu tổng hợp theo ngày, khu vực và metric

**Đã chốt:** fixture số liệu dùng dữ liệu tổng hợp theo ngày × khu vực × metric; tuần 1 chưa cần danh tính từng tài xế.

Ví dụ: lưu “ngày 18/09, khu vực A, 100 tài xế không hoạt động”, chưa cần danh sách 100 người cụ thể.

Quyết định này chốt cấu trúc tổng hợp, chưa chốt metric là nghỉ việc, nghỉ làm hay không hoạt động; định nghĩa nghiệp vụ vẫn phải được Project Lead cung cấp trước khi tạo dataset và expected answer.

### P06.2 — Dùng chung source/result schemas trong Spec 006

**Đã chốt:** dùng các schema `SourceRef`, `MetricDefinition`, `MetricRow`, `MetricQuery`, `MetricsResult`, `KnowledgeDocument`, `Chunk`, `KnowledgeResult` và `Evidence` trong Spec 006 làm cấu trúc chung để review và triển khai.

Ví dụ: một kết quả số liệu phải cho biết metric, khoảng thời gian, khu vực, công thức và nguồn; một bằng chứng KB phải truy ngược được tới đúng tài liệu, phiên bản và đoạn trích.

Các lựa chọn kiểu dữ liệu vật lý, parser, file format và migration chưa được suy ra từ quyết định này.

### P06.3 — Tính số liệu xác định từ SharePoint

**Đã chốt:** dữ liệu số từ SharePoint đi qua fetch → parse/validate → tính theo công thức đã duyệt → trả source và row references. Không dùng semantic search để cộng tổng.

Ví dụ: muốn tính tổng hai khu vực thì dùng các dòng dữ liệu đã kiểm tra và công thức rõ ràng, không để model lấy vài đoạn tìm kiếm rồi tự đoán con số.

### P06.4 — KB ingestion và retrieval thật, có quyền và citation

**Đã chốt:** KB đi qua ingest → chunk/embed/index → retrieval theo quyền → citation; giữ liên kết source/version/access tới từng chunk.

Ví dụ: agent giải thích “không hoạt động” dựa trên đúng đoạn trong tài liệu nghiệp vụ mà requester được phép xem, kèm nguồn và phiên bản.

### P06.5 — Tuần 1 demo kiến trúc trên bộ tài liệu giới hạn

**Đã chốt với điều chỉnh so với cách hiểu rộng:** tuần 1 chỉ demo kiến trúc; chưa chốt toàn bộ bộ tài liệu cho toàn bộ dự án.

Chỉ cần xác định một bộ fixture/tài liệu giới hạn đủ để chạy và kiểm chứng hero flow GSM. Bộ demo này phải có version, được kiểm tra rồi mới publish index generation. Việc “full ingest” ở tuần 1 chỉ có nghĩa ingest đầy đủ **bộ tài liệu demo đã chọn**, không có nghĩa ingest hoặc chốt toàn bộ kho tài liệu của dự án.

Ví dụ: chọn một bảng số liệu GSM, một tài liệu định nghĩa trạng thái và một bản tin vận hành/thời tiết mô phỏng để chứng minh pipeline hoạt động. Các phòng ban, chủ đề và tài liệu khác sẽ được xác định sau.

### P06.6 — Báo cáo tách rõ sự thật, giả thuyết và giới hạn

**Đã chốt:** report tách `observations`, `hypotheses`, `limitations`, `recommended_action` và `sources`; report của hero flow không tự được lưu thành persistent memory hoặc skill.

Ví dụ: báo cáo ghi “số tài xế không hoạt động tăng” là quan sát; “có thể liên quan mưa lụt” là giả thuyết nếu chưa có bằng chứng nhân quả; phần chưa xác minh phải được nêu rõ.

### P06.7 — HR chỉ nhận nội dung cần thiết đã duyệt

**Đã chốt:** task HR chỉ nhận payload cần thiết đã được human duyệt; không sao chép toàn bộ conversation.

Ví dụ: HR nhận tóm tắt, số liệu, giả thuyết, giới hạn và việc cần xác minh; quyền xem task HR không tự mở quyền đọc toàn bộ chat hoặc mọi nguồn gốc.

### P06.8 — Dữ liệu sai hoặc thiếu phải được báo rõ

**Đã chốt:** validate giá trị null/missing, dòng trùng, unit, grain và source version; không tự sửa dữ liệu để khớp con số mong muốn. TESTING tạo reference độc lập với pipeline.

Ví dụ: ô trống không tự được tính là 0; dòng bị lặp không được cộng hai lần; kết quả kiểm thử không lấy chính output của agent làm đáp án chuẩn.

### Phần vẫn cần Project Lead chốt trước dataset, prompt và eval

- Metric là nghỉ việc, nghỉ làm hay không hoạt động; population, grain, đơn vị, vùng và trường hợp loại trừ.
- Date window, baseline, công thức và ngưỡng nào được coi là bất thường.
- Mưa lụt chỉ là giả thuyết hay bộ fixture sẽ có evidence đủ để cho phép kết luận; phạm vi câu chữ được phép dùng.
- Danh sách cụ thể của bộ tài liệu demo giới hạn theo P06.5. Không cần chốt toàn bộ corpus của dự án trong tuần 1.
- Model/embedding, parser, file format, chunking và vector backend vẫn là lựa chọn kỹ thuật cần chốt riêng.

## Tình trạng tài liệu liên quan

- P01.1–P01.4: ghi nhận đồng ý với hành vi tương ứng trong proposal.
- P01.5: ghi nhận lựa chọn hàng chờ thay cho conflict khi conversation bận.
- P01.6: lưu ý tưởng để thảo luận, chưa đánh dấu đã duyệt.
- P03.1–P03.9: đã ghi nhận quyết định ngày 18/09/2026; P03.2 giữ yêu cầu BE/AI rà chi tiết field trước khi tạo database.
- P04.1, P04.2, P04.5: đồng ý proposal; A01–A06 và các nhánh cơ bản được chọn làm tiêu chí bàn giao.
- P04.3: yêu cầu triển khai và demo được Set routine/schedule profile cho agent trong tuần 1.
- P04.4: yêu cầu hoàn thành phần cấu hình liên quan; danh sách màn hình/field/thao tác cần cụ thể hóa khi giao việc.
- P06.1–P06.4 và P06.6–P06.8: đồng ý proposal.
- P06.5: tuần 1 demo kiến trúc trên bộ tài liệu/fixture giới hạn cho hero flow; chưa chốt toàn bộ tài liệu của dự án.
- P02, P05: không có quyết định mới trong lần ghi nhận này.

`todo.md`, roadmap và các spec gốc được giữ nguyên theo yêu cầu. Các nhãn chưa duyệt trong tài liệu gốc chưa được cập nhật; quyết định P01/P03/P04/P06 trong hội thoại được ghi riêng tại file này. Trước khi giao code phụ thuộc, cần đồng bộ spec/contract theo quyết định đã chốt và làm rõ phần còn mở. Không suy ra toàn bộ corpus, metric nghiệp vụ, field vật lý, API hoặc các proposal khác đã được duyệt qua việc chốt P01/P03/P04/P06.
