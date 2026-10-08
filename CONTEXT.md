# cAI platform

Platform nơi con người và agent làm việc như đồng nghiệp; mỗi org chạy theo một Template. File này là bảng thuật ngữ
(chi tiết miền đầy đủ ở [docs/domain-model.md](docs/domain-model.md)).

## Ngôn ngữ

### Chạy agent

**Run**:
Một lần một agent làm việc cho một yêu cầu, với quyền = requester ∩ agent ∩ task.
_Avoid_: job, execution

**Run tree**:
Run gốc do một tin nhắn/yêu cầu tạo ra cùng mọi run con mà nó giao việc; mỗi tin nhắn mới tạo một run tree mới.
_Avoid_: request tree, task tree

**Sandbox container**:
Máy Linux cách ly, dùng một lần, nơi code của mọi run trong **một run tree** chạy; không mạng, các run trong cây dùng
chung.
_Avoid_: VM, sandbox (đứng một mình khi cần phân biệt với backend)

**Run files area**:
Thư mục file dùng chung của một run tree bên trong sandbox container (`/work`), là ảnh của các file các run trong cây
được phép thấy; file bền nằm trong platform, không ở thư mục này.
_Avoid_: workspace (trùng nghĩa với Workspace)

**Conversation file**:
File thuộc một conversation, do người tải lên hoặc agent chủ động lưu lại; thành viên của conversation đó dùng lại
được ở các yêu cầu sau. File agent tạo theo câu trả lời sinh ra nó: câu trả lời còn "chỉ bạn thấy" thì chỉ người yêu
cầu dùng được, đã chia sẻ với nhóm thì mọi thành viên dùng được. Luôn ghi rõ gốc: người (ai) hay agent (agent nào, từ
yêu cầu nào).
_Avoid_: attachment (chỉ là một loại), workspace file, shelf

### Cộng tác

**Workspace**:
Giao diện và phạm vi cộng tác của người với agent: agent, conversation, task và output.
_Avoid_: dùng cho thư mục file của sandbox
