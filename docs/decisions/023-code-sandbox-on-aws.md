# ADR 023 — Sandbox chạy code trên AWS: AgentCore Code Interpreter, VPC không egress, không execution role

- Trạng thái: **Accepted** — quyết định dưới sự phê duyệt thường trực của owner ngày 21/10/2026
- Ngày soạn: 22/10/2026
- Decision owner: owner (Project Lead)
- Người/ngày phê duyệt: owner, phê duyệt thường trực 21/10/2026 ("Approve everything for me while executing the plan")
- Spec liên quan: [Spec 124](../specs/124-web-and-code-tools.md) §3; nền: Spec 024 (sandbox hosted), Spec 031 §2
  (backend docker), Spec 063 §3 (file skill), [ADR 007](007-runtime-demo-config.md)

## Bối cảnh

`sandbox_run` (agent chạy Python trên file của yêu cầu) có hai backend: OpenAI Code Interpreter (chỉ cho model OpenAI)
và `docker` (container trên cùng máy với worker, `--network none`, rootfs read-only). Trên AWS, worker chạy trên ECS
Fargate (Spec 100): task Fargate không có daemon Docker, nên backend docker không chạy được ở đó; backend OpenAI không
dùng được cho agent chạy model Anthropic (Spec 120). Cần một backend cho AWS mà:

1. chạy code không tin cậy cách ly khỏi worker, database, mạng nội bộ và credential AWS;
2. giữ được mô hình hiện có: một môi trường mỗi cây run, file đi vào và ra qua platform (luật `source.read`, harvest,
   audit `sandbox_executions` của Spec 031 không đổi);
3. khởi động nhanh (lần chạy đầu của một yêu cầu không chờ nửa phút);
4. không bắt owner vận hành thêm hạ tầng.

## Phương án

1. **Task ECS/Fargate riêng cho mỗi cây run.** Cô lập tốt (microVM Firecracker riêng, security group riêng), giá theo
   giây. Nhưng thời gian cấp task Fargate thường 30–60 giây (kéo image, gắn ENI), phải tự xây kênh chạy lệnh (ECS Exec
   hoặc agent HTTP trong container) và kênh chuyển file, tự dọn task treo
   ([re:Post](https://www.repost.aws/questions/QUjZAzJd27SZWxXM7MgyxOZw/how-to-speed-up-provisioning-of-ecs-fargate-task),
   [NVIDIA NeMo Gym: sandbox trên ECS Fargate](https://docs.nvidia.com/nemo/gym/v0.6.0/infrastructure/sandbox/ecs-fargate.md),
   [AWS: Fargate security considerations](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-security-considerations.html)).
2. **Amazon Bedrock AgentCore Code Interpreter, interpreter hệ thống `aws.codeinterpreter.v1` (chế độ `SANDBOX`).**
   Không cần tạo gì, session theo yêu cầu, có API ghi/đọc/liệt kê file và chạy lệnh nền. Nhưng nghiên cứu của Sonrai
   (2026) cho thấy code ở chế độ `SANDBOX` vẫn gọi được S3 và đọc được credential của execution role qua dịch vụ
   metadata của microVM (MMDS, 169.254.169.254)
   ([Sonrai Security](https://sonraisecurity.com/blog/sandboxed-to-compromised-new-research-exposes-credential-exfiltration-paths-in-aws-code-interpreters/)).
3. **AgentCore Code Interpreter, interpreter custom ở network mode `VPC`, subnet không route ra ngoài, security group
   không egress, không execution role** (đã chọn). Cùng API như (2); mạng của microVM nằm trong VPC của cAI nên security
   group quyết định nó đi được đâu (ở đây: không đâu), và không có role nào để lấy credential.

## Quyết định

- Backend mới `CAI_SANDBOX_BACKEND=agentcore` (`backend/harness/runtime/sandbox/agentcore_backend.py`), cùng giao diện
  với backend docker nên `SandboxExecRuntime`, luật quyền file, harvest, trần file/byte, audit và trace dùng nguyên.
- Một session mỗi cây run, tên `cai-sbx-<root_run_id>` (như tên container của backend docker); worker khác tìm lại
  session theo tên. Session sống tối đa `CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS` (mặc định 3600, AWS tối đa
  28800); idle TTL và dọn khi yêu cầu xong dừng session như hủy container.
- File vào bằng `writeFiles`, code chạy bằng `startCommandExecution` + `getTask` (không giữ kết nối suốt lần chạy),
  quá thời gian thì `stopTask`; output, exit code và danh sách file đọc bằng script phụ trong session nên không phụ
  thuộc định dạng output của từng tool AWS; byte file đọc về phải khớp sha256 đã liệt kê.
- Terraform (`infra/terraform/modules/platform/sandbox.tf`): `aws_bedrockagentcore_code_interpreter` network mode `VPC`
  trên subnet private-data (không route NAT), security group không rule nào (Terraform gỡ egress mặc định), không
  `execution_role_arn`. Worker chỉ được 5 action session trên đúng ARN interpreter này.
- Lỗi AWS là kết quả `unavailable` có cấu trúc cho model; không tự chuyển sang backend khác (giữ Q7 của Spec 031).

## Hệ quả

- Tốt: không thêm dịch vụ phải vận hành; session lên trong vài giây thay vì nửa phút; code không có mạng và không có
  credential; agent chạy model nào cũng dùng được sandbox; cùng bộ test hành vi với backend docker.
- Đổi lại: thư mục skill không mount chỉ đọc được (code ghi đè được bản chép trong session của chính nó; harvest bỏ qua
  thư mục này nên không thành file của run); CPU/RAM của session do AWS cố định (không có `CAI_SANDBOX_CPU`/`MEMORY_MB`);
  mỗi lần chạy tốn 4–6 lời gọi API; giá AgentCore theo vCPU-giây và GB-giây khi session hoạt động.
- Chưa kiểm trên AWS thật (chưa có tài khoản AWS của cAI): lần chạy thật đầu tiên phải xác nhận (a) user của session tạo
  được `/work` (lệnh khởi tạo thử `sudo -n` khi không phải root; không được thì session báo `unavailable` rõ ràng, chỉ dẫn
  của model cần đổi đường dẫn), (b) IAM theo ARN interpreter đủ cho các action session, (c) role liên kết dịch vụ cho
  ENI của network mode VPC được tạo ở lần `apply` đầu. Ghi trong owner actions của bước 4.
