# Duyệt tài liệu và đối chiếu tài liệu cũ

> Bản nháp chờ duyệt. Đây là đợt thiết lập baseline đầu tiên; không sao chép toàn bộ lịch sử trao đổi vào AGENTS.md.

## Quyền phê duyệt

Project Lead duyệt tất cả tài liệu trước khi chúng trở thành nguồn chính thức. PR cần thêm approval của team lead theo CONTRIBUTING. Việc đưa file lên branch/PR không phải approval hoặc merge.

Các quyết định trong hội thoại có thể đã xác nhận, trong khi tài liệu mô tả chúng vẫn là Draft. Không đánh đồng hai trạng thái này.

## Trình tự đề xuất

1. Review scope, architecture, ownership, contribution rules và ADR.
2. Ghi người duyệt, thời điểm và phiên bản/PR được duyệt.
3. Chỉ sau đó đánh dấu tài liệu thay thế là authoritative; tài liệu cũ là Superseded và liên kết bản thay thế.
4. Giữ lý do/nguồn quyết định cũ để tra cứu; không duy trì hai bản cùng tự nhận là hiện hành.

## Đối chiếu cần thực hiện sau khi duyệt

| Nội dung cũ | Baseline trong bản nháp mới |
| --- | --- |
| PoC chỉ là một subset nhỏ của toàn bộ platform | Final PoC là toàn bộ phạm vi được duyệt; hero flow chỉ là ưu tiên iteration đầu. |
| Framework chính chưa chọn | React + FastAPI + LangGraph; Python, PostgreSQL, OpenAI và Pydantic đã xác nhận. |
| Shared VM và teach-by-demo là bắt buộc | Hai phần này đã bị loại trong trao đổi. |
| Không embed SharePoint hoặc RAG chưa có demo source | SharePoint thật với tài liệu tổng hợp là một nguồn RAG demo. |
| Skill synthesis chỉ đang cân nhắc | Có cả dùng skill sẵn và synthesis từ trace, validation, human review. |
| BE sở hữu harness hoặc connector là fake adapter | AI sở hữu harness; DEVOPS sở hữu real integration với BE hỗ trợ. |
| Team lead hoặc Project Lead có thể duyệt riêng lẻ | Mọi PR cần cả hai. |
| Hero flow chưa chọn | Đã chọn GSM tuần 1, dùng fixture, SharePoint số liệu và KB evidence; dừng sau approval → task/notification nhân lực. |
| Agent mặc định dùng quyền độc lập hoặc agent được approve | Giới hạn requester/agent/task; chỉ human approve; routing theo chuỗi giao việc. Chi tiết còn mở trong policy decisions. |
| Tài liệu/diagram có nghĩa đã có runtime hoạt động | Tài liệu là thiết kế; implementation và evidence được kiểm chứng riêng. |

Các tài liệu local cũ như ARCHITECTURE_OVERVIEW.md, PROJECT_STRUCTURE_PLAN.md, C1/C2/C6, C3/C4/C5 và các bản HTML chưa bị sửa hay tải lên trong PR này. Một số phần vẫn hữu ích, nhưng cần đối chiếu trước khi dùng làm yêu cầu. Bảng này không tự chuyển trạng thái của chúng.

## Những điểm không tự quyết

Chỉ số/fixture contract và acceptance chi tiết cho hero GSM đã chọn; acceptance theo feature/milestone; UI library/router; model version; embedding model/vector storage; GitHub reviewer mapping và người thay thế khi reviewer là PR author; integration ngoài SharePoint; deployment và detailed permission policy.

Các điểm này không ngăn review bộ tài liệu, nhưng phải được giải quyết trước phần implementation phụ thuộc.

## Trạng thái repo

Application scaffold bổ sung source tối thiểu và CI build/test để review. Chưa cấu hình branch protection, member access hoặc deployment secret; không thay đổi visibility. Không thêm open-source LICENSE khi chưa có quyết định của công ty.


## Bộ spec tuần 1 bổ sung

[Spec 002–006](specs/README.md) cụ thể hóa hero GSM và năm khoảng trống kỹ thuật đã review: task/run/conversation, harness state, API/event, policy interface, source/data. Tất cả còn Draft; P01–P06 có owner và ảnh hưởng rõ. Không coi proposal trong spec là thay đổi đã duyệt của các quyết định cũ; không đóng Q chỉ vì đã có văn bản. Ngày 18/09 có thêm [review P02.1 và P02.3 của Spec 004](reviews/spec004-p02-review-2026-09-18.md) ghi gap G01–G09 và H04–H08 cần xử lý trước khi duyệt; không thay đổi trạng thái duyệt của bộ spec.
