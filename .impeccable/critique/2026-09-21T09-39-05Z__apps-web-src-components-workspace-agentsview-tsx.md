---
target: màn Agents & Fleet Templates (apps/web/src/components/workspace/AgentsView.tsx)
total_score: 24
max_score: 40
na_heuristics: 
p0_count: 1
p1_count: 2
target_identity: "file:/Users/kenngoc/Downloads/Vinsmart Future/vsf-cAI-prj/apps/web/src/components/workspace/AgentsView.tsx"
target_fingerprint: "sha256:ba737ad5996732b05ab7b0b38a1110120b144c9d81215e84af825c13104a5ca3"
target_path: /Users/kenngoc/Downloads/Vinsmart Future/vsf-cAI-prj/apps/web/src/components/workspace/AgentsView.tsx
timestamp: 2026-09-21T09-39-05Z
slug: apps-web-src-components-workspace-agentsview-tsx
---
Method: dual-agent (A: ad45a95b4639a7123 · B: a167ec7df4f179285)

# Critique — Màn "Đội ngũ Agent" (Agents & Fleet Templates)

## Design Health Score

| # | Heuristic | Score | Key Issue |
|---|-----------|-------|-----------|
| 1 | Visibility of System Status | 2 | Badge trạng thái đặt góc trên-phải, nhỏ, tách khỏi trọng tâm thị giác |
| 2 | Match System / Real World | 2 | Search placeholder, "Running/Waiting", "Active" vẫn tiếng Anh giữa UI Việt hoá |
| 3 | User Control and Freedom | 2 | Ô search không có nút xoá nhanh |
| 4 | Consistency and Standards | 2 | Card cắt tools 3+"+N" nhưng Inspector hiện toàn bộ — 2 luật khác nhau |
| 5 | Error Prevention | 3 | View chỉ-đọc, MockDataBadge dùng nhất quán |
| 6 | Recognition Rather Than Recall | 3 | tagGlossary.ts tốt; badge Scope thiếu nhãn |
| 7 | Flexibility and Efficiency | 1 | Không phím tắt, không filter theo tier/status |
| 8 | Aesthetic and Minimalist Design | 3 | Gọn nhưng 3 đường kẻ ngang/card hơi nhiều |
| 9 | Error Recovery | 3 | ApiErrorBanner có retry ở Inspector |
| 10 | Help and Documentation | 3 | Popover Role/Skill/Tool tốt nhưng chỉ ở Inspector |
| Total | | 24/40 | Acceptable (60%) |

## Design Specificity Verdict

LLM assessment: mascot, ẩn dụ "nhân viên ảo", cấu trúc 3 tầng, tagGlossary.ts đặc trưng rõ. Nhưng lớp vận hành (badge status, search, routine count, footer) là công thức card-grid generic, không phản ánh cấu trúc multi-agent phân cấp mà data model (parent, tier) đã mô tả.

Deterministic scan: impeccable detect --json trên AgentsView.tsx, Inspector.tsx, PixelMascotSvgNode.tsx → 0 findings (exit 0). Không false positive.

Visual overlays: không khả dụng — không có browser automation tool trong session.

## Overall Impression

Điểm khởi đầu ấm (mascot + ẩn dụ) nhưng khi thao tác thật (quét trạng thái, hiểu phân cấp) quay về công thức dashboard chung, để lộ vài chỗ chưa hoàn thiện (tiếng Anh sót, không thao tác bàn phím được). Cơ hội lớn nhất: để cấu trúc phân cấp thật dẫn dắt layout.

## What's Working

1. tagGlossary.ts + tooltip — help-in-context đúng bài.
2. PixelMascotAvatar canh giữa theo bounding-box thực.
3. MockDataBadge/MockDataNotice minh bạch nguồn dữ liệu đúng chỗ, đúng lúc.

## Priority Issues

[P0] Card agent không thao tác được bằng bàn phím — AgentsView.tsx dòng 53-56 dùng div onClick không role/tabIndex/onKeyDown/focus-visible.
Why: hành động chính của màn hình, chặn hoàn toàn người dùng bàn phím/screen reader.
Fix: đổi sang button, hoặc thêm role="button" tabIndex={0} + onKeyDown Enter/Space + focus-visible.
Suggested command: /impeccable harden

[P1] Trộn ngôn ngữ Anh-Việt không nhất quán — placeholder search, "Running/Waiting", "Active" còn tiếng Anh giữa UI Việt hoá.
Why: phá Consistency + Match-real-world, đọc như localize dở dang.
Fix: Việt hoá placeholder; tạo mapping label trạng thái agent (giống pattern TASK_STATUS_LABEL ở apiLabels.ts).
Suggested command: /impeccable clarify

[P1] Cấu trúc 3 tầng bị phẳng hoá thành lưới đồng hạng — tier/parent có sẵn trong data nhưng AgentsView chỉ .map() phẳng.
Why: người dùng phải tự dựng sơ đồ tổ chức trong đầu; mất điểm khác biệt sản phẩm.
Fix: group lưới theo tier hoặc thêm breadcrumb parent nhỏ trên mỗi card.
Suggested command: /impeccable layout

[P2] Không có phản hồi khi search rỗng/không khớp — filteredAgents rỗng chỉ render grid trống.
Why: không phân biệt "đang tải" vs "không có kết quả".
Fix: thêm dòng đếm kết quả + empty-state gợi ý xoá bộ lọc.
Suggested command: /impeccable clarify

[P2] Badge trạng thái có trọng lượng thị giác thấp nhất card.
Why: "ai đang chạy/chờ" là câu hỏi số 1 khi quét lưới fleet.
Fix: thêm accent viền/nền theo màu trạng thái, hoặc pill to hơn cạnh tên.
Suggested command: /impeccable polish

## Persona Red Flags

Alex (Power User): không phím tắt, không filter theo tier/status.

Sam (Accessibility-Dependent User): red flag nghiêm trọng nhất — card không Tab-focus được, không phản hồi Enter/Space. Tooltip dựa vào title HTML gốc, không đảm bảo screen reader đọc nhất quán.

Jordan (First-Timer): placeholder tiếng Anh ngay đầu màn; badge "Running/Waiting" không giải thích dễ hiểu nhầm là lỗi.

## Minor Observations

- Badge Scope không có nhãn "Phạm vi:".
- 3 đường kẻ ngang/card hơi nhiều.
- Sub-agent trong Inspector vẫn dùng avatar "2 ký tự đầu" thay vì PixelMascotAvatar.
