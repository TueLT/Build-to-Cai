# Evals datasets — hero flow GSM tuần 1

Bộ đáp án kỳ vọng mô phỏng (D08) cho hero flow GSM. **Toàn bộ số liệu và kết luận là mock**, tính trực tiếp từ fixture nguồn; chưa phải dataset nghiệp vụ được Project Lead duyệt (T01 vẫn mở) và không phải acceptance bắt buộc.

## File

| File | Nội dung |
| --- | --- |
| `gsm-hero-flow-v1.json` | Metric cases, knowledge cases, derived comparisons, report policy cases, handoff cases. `synthetic: true`. |
| `README.md` | File này. |

Nguồn phụ thuộc: `configs/fixtures/metrics.json`, `configs/fixtures/knowledge.json`, `configs/fixtures/headline.json`, danh mục chung `configs/fixtures/references.json` (D07). Sửa nguồn phải bump version ở cả hai nơi và chạy lại checker.

## Kiểm chứng reference độc lập

```bash
python evals/harness/reference_check.py
```

Script tái tính mọi `expected` trực tiếp từ bảng nguồn (không qua adapter runtime), đối chiếu registry D07 với file fixture, kiểm unique key và grants. Thoát khác 0 khi có mục FAIL. Đây là reference độc lập theo Spec 006 §7 — TESTING có thể thay bằng harness chính thức; `expected` không lấy từ output pipeline.

## Ý nghĩa từng khối case

- **metric_cases:** kết quả tool `read_metrics` phải khớp (status/value/row count) cho cửa sổ spike, baseline, vùng đối chứng, no_data (hỏi sau 18/09, khu-vuc-c), error (metric lạ).
- **derived_comparisons:** trung bình/ngày do specialist tự tính từ dòng tool trả về — giá trị tham chiếu, không phải output tool.
- **knowledge_cases:** hành vi retrieval hiện tại (khớp từ khóa, không phải semantic) của `FixtureKnowledgePort`, gồm một case `no_evidence` bắt buộc không được bịa bằng chứng.
- **report_policy_cases:** kết luận được phép, hypothesis bắt buộc ghi cơ sở + phần cần xác minh (mưa lụt), kết luận bị cấm (suy nghỉ việc từ không hoạt động, khẳng định nguyên nhân, bịa nguồn) và limitations phải có.
- **handoff_cases:** approve/reject/revise/approval lặp/thiếu quyền chi phối effect thật (task/notification), demo dừng khi HR nhận task.

## Giới hạn

- Không index file này vào KB và không đưa vào context của agent — chỉ dùng cho grading/eval.
- `knowledge_cases` ghi đúng hành vi khớp từ khóa hiện tại; khi nối RAG semantic thật sẽ thay expected theo retrieval thật (Spec 006 §7: paraphrase phải tìm được passage, no evidence không tạo nguồn giả).
- Định nghĩa chỉ số, baseline, ngưỡng anomaly là bản nháp chờ chốt; không dùng để nghiệm thu SharePoint connector thật hay RAG thật.
