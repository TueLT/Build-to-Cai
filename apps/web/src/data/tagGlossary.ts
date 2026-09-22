/**
 * Định nghĩa ngắn cho các tag Skill/Tool xuất hiện trong dữ liệu mô phỏng agent
 * (`caiWorkspaceData.ts`). Dùng làm nội dung tooltip khi hover/tap vào badge, giúp người xem
 * không rành kỹ thuật hiểu nhanh mỗi tag nghĩa là gì. Đây là nội dung minh hoạ, không phải mô tả
 * sản phẩm chính thức.
 */

export const TAG_GLOSSARY: Record<string, string> = {
  // --- Skills ---
  'Task Decomposition': 'Chia một yêu cầu lớn thành các bước nhỏ để giao việc dễ dàng hơn.',
  'Strategic Planning': 'Lập kế hoạch tổng thể, xác định thứ tự ưu tiên cho các mục tiêu.',
  'Conflict Resolution': 'Xử lý khi 2 tác vụ/kết quả mâu thuẫn nhau, chọn hướng giải quyết hợp lý.',
  'Pipeline Scheduling': 'Sắp xếp thứ tự và thời điểm chạy các bước xử lý nối tiếp nhau.',
  'Queue Management': 'Theo dõi và điều phối hàng đợi công việc đang chờ xử lý.',
  'Task Dispatching': 'Giao việc cụ thể xuống đúng agent/worker phù hợp.',
  'Fault Tolerance': 'Giữ hệ thống hoạt động ổn định ngay cả khi có lỗi xảy ra ở một phần.',
  'Data Synthesis': 'Tổng hợp dữ liệu từ nhiều nguồn thành một kết quả thống nhất.',
  'Statistical Analysis': 'Phân tích số liệu bằng phương pháp thống kê để rút ra kết luận.',
  'Model Evaluation': 'Đánh giá chất lượng/độ chính xác của kết quả do mô hình AI tạo ra.',
  'KPI Reporting': 'Tổng hợp và báo cáo các chỉ số hiệu suất (KPI) quan trọng.',
  'Event Streaming': 'Truyền dữ liệu dạng sự kiện liên tục, gần thời gian thực.',
  'Message Routing': 'Định tuyến tin nhắn/thông điệp tới đúng nơi nhận.',
  'Protocol Translation': 'Chuyển đổi dữ liệu giữa các định dạng/giao thức khác nhau.',
  'Push Notifications': 'Gửi thông báo chủ động tới người dùng hoặc hệ thống khác.',
  'Data Extraction': 'Trích xuất thông tin cần thiết từ nguồn dữ liệu thô.',
  'Schema Normalization': 'Chuẩn hoá cấu trúc dữ liệu về một khuôn mẫu thống nhất.',
  'Batch Processing': 'Xử lý dữ liệu theo từng lô lớn thay vì từng cái một.',
  'Data Validation': 'Kiểm tra dữ liệu đầu vào có đúng định dạng/hợp lệ hay không.',
  'Integrity Check': 'Kiểm tra tính toàn vẹn, đảm bảo dữ liệu không bị thiếu hoặc sai lệch.',
  'Quality Review': 'Rà soát chất lượng kết quả trước khi bàn giao.',
  'Prompt Execution': 'Chạy câu lệnh/prompt gửi tới mô hình ngôn ngữ lớn (LLM).',
  'Context Management': 'Quản lý và duy trì ngữ cảnh hội thoại/tác vụ xuyên suốt quá trình xử lý.',
  'Semantic Inference': 'Suy luận ý nghĩa/ngữ nghĩa từ dữ liệu văn bản.',
  'Vector Embeddings': 'Chuyển dữ liệu (văn bản, ảnh...) thành vector số để máy tính so sánh được.',
  'Cosine Indexing': 'Lập chỉ mục dữ liệu vector để tìm kiếm độ tương đồng nhanh hơn.',
  'Similarity Search': 'Tìm các mục có nội dung/ý nghĩa gần giống nhau.',
  'Payload Formatting': 'Định dạng lại dữ liệu (payload) trước khi gửi đi.',
  'Data Serialization': 'Chuyển dữ liệu sang định dạng có thể lưu trữ hoặc truyền đi (vd JSON).',
  'Template Rendering': 'Điền dữ liệu vào khuôn mẫu (template) có sẵn để tạo nội dung hoàn chỉnh.',
  'Notification Delivery': 'Đảm bảo thông báo được gửi tới đúng người nhận.',
  'WebSocket Streaming': 'Truyền dữ liệu hai chiều liên tục qua kết nối WebSocket.',
  'Alert Broadcasting': 'Phát cảnh báo đồng thời tới nhiều kênh/người nhận.',

  // --- Tools ---
  'LangGraph Orchestrator': 'Công cụ điều phối luồng làm việc giữa nhiều agent (LangGraph).',
  'Workflow Router': 'Định tuyến luồng xử lý tới đúng bước/agent tiếp theo.',
  'Global State Checkpoint': 'Nơi lưu trạng thái chung của toàn hệ thống để có thể khôi phục khi cần.',
  'Task Dispatcher': 'Công cụ giao việc xuống các agent/worker cụ thể.',
  'Queue Monitor': 'Công cụ theo dõi tình trạng hàng đợi công việc.',
  'Load Balancer': 'Công cụ chia đều tải công việc giữa nhiều worker.',
  'Analytics Engine': 'Công cụ xử lý và phân tích số liệu.',
  'Data Aggregator': 'Công cụ gom dữ liệu từ nhiều nguồn về một chỗ.',
  'Jupyter Lab': 'Môi trường viết và chạy code phân tích dữ liệu tương tác.',
  'Python Worker': 'Tiến trình chạy script Python để xử lý tác vụ nền.',
  'Event Bus': 'Kênh trung gian truyền sự kiện giữa các thành phần hệ thống.',
  'Message Gateway': 'Cổng trung chuyển tin nhắn giữa các hệ thống khác nhau.',
  'Webhook Publisher': 'Công cụ gửi dữ liệu tự động tới URL webhook khi có sự kiện.',
  'Notification Hub': 'Trung tâm quản lý và gửi thông báo.',
  'ETL Pipeline': 'Quy trình trích xuất - chuyển đổi - nạp dữ liệu (Extract-Transform-Load).',
  'Web Scraper': 'Công cụ tự động thu thập dữ liệu từ trang web.',
  'SharePoint Reader': 'Công cụ đọc dữ liệu/tài liệu từ SharePoint.',
  'Validator Suite': 'Bộ công cụ kiểm tra tính hợp lệ của dữ liệu.',
  'JSON Schema Checker': 'Công cụ kiểm tra dữ liệu JSON có đúng cấu trúc (schema) quy định không.',
  'LLM Inference API': 'API gọi mô hình ngôn ngữ lớn để lấy kết quả suy luận.',
  'Prompt Runner': 'Công cụ chạy và quản lý các câu lệnh prompt gửi tới mô hình AI.',
  'Vector DB Client': 'Công cụ kết nối tới cơ sở dữ liệu vector.',
  'Embedding Model': 'Mô hình chuyển dữ liệu thành vector số (embedding).',
  'KNN Search': 'Thuật toán tìm các mục gần giống nhất (K-Nearest Neighbors).',
  'JSON Formatter': 'Công cụ định dạng lại dữ liệu JSON cho dễ đọc/đúng chuẩn.',
  'Markdown Compiler': 'Công cụ chuyển văn bản Markdown thành định dạng hiển thị.',
  'Template Engine': 'Công cụ xử lý khuôn mẫu (template) để tạo nội dung động.',
  'WebSocket Notifier': 'Công cụ gửi thông báo real-time qua kết nối WebSocket.',
  'Toast Dispatcher': 'Công cụ hiển thị thông báo dạng "toast" ngắn trên giao diện.',
  'Email Gateway': 'Cổng gửi/nhận email tự động.',
};

const FALLBACK_DEFINITION = 'Chưa có mô tả chi tiết cho mục này.';

export function getTagDefinition(tag: string): string {
  return TAG_GLOSSARY[tag] ?? FALLBACK_DEFINITION;
}
