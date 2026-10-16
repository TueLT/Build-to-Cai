# Checklist viết skill

## Front matter
- `skill_id`: tiếng Anh, chữ thường nối bằng gạch ngang, bắt đầu bằng động từ dạng -ing (`reporting-weekly-charging`),
  tối đa 63 ký tự, không trùng skill có sẵn.
- `name`: tiếng Anh, ngắn, nói việc skill làm ("Reporting weekly charging").
- `description`: một hoặc hai câu nói skill làm gì và **khi nào** dùng, kèm vài cụm từ người dùng hay nói (trong ngoặc
  kép). Không chồng với mô tả skill khác của cùng agent; chồng một phần thì ghi rõ ranh giới ("không dùng cho …").
- `required_tools`: đúng id các tool mà các bước gọi. Agent được gắn skill phải có đủ các tool này.

## Thân (`instructions`)
- Viết theo ngôn ngữ của Template (Template này: tiếng Việt), giữ nguyên id tool và thuật ngữ kỹ thuật.
- Mở đầu bằng một câu: skill giúp làm việc gì.
- `## Cách làm`: các bước đánh số, mỗi bước một việc; gọi tool bằng đúng id; nói cần hỏi người dùng gì và khi nào hỏi lại.
- `## Luật`: vài dòng về điều không làm, kèm lý do ngắn thay vì viết hoa "PHẢI".
- `## Kết quả`: kết quả trông thế nào (độ dài, định dạng; có số liệu thì nói lấy từ tool nào).
- Viết ngắn: agent đã biết làm việc chung, chỉ viết điều riêng của org này. Thân dưới khoảng 6 000 ký tự (trần 2 000 token
  mỗi skill, tổng skill của một agent cũng có trần). Phần tra cứu dài (bảng mã, mẫu báo cáo) đưa vào
  `references/<tên>.md` và nói trong thân khi nào đọc file đó.
- Ví dụ trong skill dùng dữ liệu giả, không có người thật, số liệu thật hay credential.
