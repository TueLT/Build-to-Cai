# Showcase Green SM Fleet Intelligence

Showcase này chứng minh platform có thể nhận một domain hoàn chỉnh dưới dạng Template, không thêm nhánh nghiệp vụ vào
core. Dữ liệu đội xe và người demo là dữ liệu tổng hợp; tài liệu Google thật nằm ngoài repo và chỉ được đọc qua connector sau khi
người dùng cấp quyền.

## Chuẩn bị một lần

1. Cài dependency và dựng platform DB như hướng dẫn ở `docs/development.md`.
2. Trong `.env`, đặt một token local ngẫu nhiên:

   ```dotenv
   CAI_LOCAL_DATA_MCP_SHARED_TOKEN=<token-ngẫu-nhiên>
   ```

   Có thể sinh token bằng `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Không commit giá trị này.

   Showcase gọi model, embedding và rerank qua endpoint OpenRouter. Đặt `OPENROUTER_API_KEY` trong `.env`; không ghi key
   vào Template hay commit vào repo. `OPENAI_API_KEY` không bắt buộc cho đường chạy GSM này. Endpoint dùng Chat Completions
   cho tool calling; embedding dùng `openai/text-embedding-3-small` và phải reindex khi đổi
   `embedding_config_version`.
3. Dựng slice dữ liệu gọn và đưa ngày tình huống về ngày hiện tại:

   ```bash
   npm run db:up
   npm run gsm:db:setup
   ```

4. Tạo org quản trị, thêm định nghĩa Template và mở space đội xe:

   ```bash
   npm run gsm:setup
   ```

Lệnh setup có thể chạy lại: org/space đã có được giữ nguyên; định nghĩa Template chỉ tạo version mới khi nội dung đổi.

## Chạy showcase

Mở hai terminal từ root:

```bash
npm run dev:all
npm run mcp:fleet-db
```

Vào `http://127.0.0.1:5173`, đăng nhập bằng **Quản lý phụ trách đội xe**, rồi mở space
**Ban Quản lý đội xe** và chọn **A01 Quản lý đội xe**.

Câu hỏi trình diễn:

> Kiểm tra mức sẵn sàng đội xe hiện tại, các điểm hoặc trạm đang có rủi ro và đề xuất việc cần làm trước ca tiếp theo.
> Giao song song cho các agent chuyên môn, nêu rõ mốc dữ liệu, nguồn và phần nào cần quản lý phê duyệt.

Điểm nên chỉ cho người xem:

- A01 là coordinator, giao việc cho A02 tình trạng xe, A03 hạ tầng sạc và A04 nhu cầu khu vực.
- Mỗi specialist chỉ có tool dữ liệu thuộc miền của mình; connector dùng các PostgreSQL role tách biệt.
- Kết quả số liệu đến từ MCP `fleet-db`, không nằm trong prompt hoặc Template.
- Đề xuất hành động không tự thi hành; effect vẫn qua cơ chế duyệt của platform.
- Org mới thông thường vẫn dùng `templates/starter`; GSM chỉ xuất hiện khi chạy lệnh showcase riêng.

## Google Drive

File slot local dùng biến môi trường để giữ ID Drive ngoài repo:

| Slot | Biến trong `.env` |
| --- | --- |
| Thư mục gốc | `GSM_DRIVE_ROOT` |
| Quy định chung | `GSM_DRIVE_QUY_DINH_CHUNG` |
| Đội xe | `GSM_DRIVE_DOI_XE` |
| Kỹ thuật - Bảo dưỡng | `GSM_DRIVE_KY_THUAT` |
| Trạm sạc | `GSM_DRIVE_TRAM_SAC` |
| Điều phối | `GSM_DRIVE_DIEU_PHOI` |
| Cảnh báo vận hành | `GSM_DRIVE_CANH_BAO` |
| Kế hoạch - Phương án | `GSM_DRIVE_KE_HOACH` |
| Phương án đã trình | `GSM_DRIVE_PHUONG_AN` |
| Báo cáo | `GSM_DRIVE_BAO_CAO` |

Chạy `npm run mcp:google` ở chế độ OAuth thật, cập nhật `slot_values` của space trên màn Admin > Spaces, rồi từng người dùng
chọn Google Workspace ở trang Kết nối và cấp consent. Connector đọc trực tiếp file bằng `drive_search`/`drive_list`/`drive_read`
và Sheet bằng `sheets_read`; không sao chép tài liệu hoặc ID thật vào Git. Showcase số liệu Fleet DB vẫn chạy khi Google chưa nối,
nhưng câu hỏi cần tài liệu sẽ dừng ở thẻ yêu cầu kết nối.

Với demo local đã phục hồi theo Spec 180, `CAI_LEGACY_KNOWLEDGE_ENABLED=true` bật thêm kho tri thức snapshot trong PostgreSQL.
Các agent dùng `knowledge_search`/`knowledge_read` để lấy quy định đã index ngay cả khi phiên Drive cũ không còn; Drive live vẫn là
đường đọc file mới và thao tác file. Đây là hai đường khác nhau. Snapshot demo là dữ liệu tổng hợp, không phải dữ liệu doanh nghiệp.
Số liệu vận hành động luôn lấy từ `fleet-db`, không lấy từ RAG.

Khi không có Internet hoặc không thể đăng nhập Google, chạy Google MCP bằng `--fake` và mở một space dùng
`configs/environments/local/slots-green-sm.fake.yaml`. Fixture offline có đủ 10 thư mục, tài liệu quy định, kế hoạch, cảnh báo,
phương án, báo cáo và một Sheet danh mục vận hành tổng hợp; tuyệt đối không trộn fixture này với số liệu doanh nghiệp.

## Kịch bản trình bày 5–7 phút

1. Đăng nhập bằng **Quản lý phụ trách đội xe**, giới thiệu A01 điều phối và A02–A05 chuyên môn.
2. Hỏi A02: `Tỷ lệ xe sẵn sàng hiện tại là bao nhiêu? Nêu phân rã xe chưa sẵn sàng và mốc dữ liệu.`
3. Hỏi A03: `Trong ngày hôm nay trạm nào từng nghẽn, thời gian chờ P90 và số xe chờ lớn nhất là bao nhiêu?`
4. Hỏi A04: `Ca sáng điểm nào có tỷ lệ đáp ứng thấp nhất? Chỉ dùng giờ đã có số thực tế.`
5. Hỏi A01 câu điều phối tổng hợp ở phần trên để cho thấy delegation song song và bước cần quản lý duyệt.
6. Nếu Google đã kết nối, hỏi A02: `Đọc quy định khai thác xe và dẫn nguồn cho định nghĩa xe sẵn sàng.`

Giải thích khi dashboard 06:00 hiển thị 75% nhưng số trực tiếp sau đó là 81,25%: snapshot đầu ca còn 25 xe chờ sạc; số trực tiếp
phản ánh trạng thái sau khi nhóm xe này đã rời trạm. Luôn nêu mốc dữ liệu, không gọi đây là số liệu Green SM thật.

## Kiểm tra nhanh

```bash
npm run template:validate -- templates/green_sm_fleet
npm run fleet:db:verify
npm run fleet:clock -- --status
npm run gsm:preflight
npm run gsm:rag:verify
```

`gsm:rag:verify` chỉ đọc DB, kiểm snapshot pin, chunk, source metadata và embedding 1536 chiều; không gọi model. Muốn kiểm đường
hybrid/vector thật (có một lượt embedding provider), chạy:

```bash
npm run knowledge:search -- --org org-green-sm-ban-quan-ly-doi-xe \
  --corpus gsm-doi-xe --corpus gsm-ky-thuat \
  --q "Khi nào một xe được phép nhận ca và trường hợp nào phải khóa không cho chạy?" --mode hybrid
```

`gsm:preflight` không in secret hay ID Drive. Lệnh trả mã 2 khi Fleet DB đã dùng được nhưng tài khoản/consent Google còn thiếu;
dùng `npm run gsm:preflight -- --allow-offline-drive` khi chủ động trình diễn không có Drive thật.

Nếu `template:validate` báo không kết nối được `fleet-db`, kiểm tra terminal MCP và bảo đảm token trong tiến trình API
và MCP giống nhau. Nếu tool báo `database_unavailable`, chạy lại `npm run gsm:db:setup`.
