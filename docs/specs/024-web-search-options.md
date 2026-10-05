# SPEC 024 — Các lựa chọn tích hợp tìm kiếm và đọc web vào cAI (F21)

- Trạng thái: **Draft — đề xuất để lựa chọn phương án, chưa phê duyệt thiết kế hoặc triển khai.**
- Phiên bản: 0.1.
- Task hiện tại: nghiên cứu và soạn spec lựa chọn; không triển khai connector, mua dịch vụ hoặc bật kết nối.
- F liên quan: **F21** (integration); phụ thuộc F11 (tool loop), F09 (sources), F25/F27 (quyền và audit). Không thay đổi F19/F20 (knowledge ingestion/retrieval).
- Baseline kiểm source: `6ff618c`; không phải bằng chứng connector đã chạy trong môi trường triển khai.
- Branch tài liệu: `codex/web-search-options-spec`.
- Issue/PR: chưa có; bổ sung khi tạo được PR.
- Owner đề xuất: thành viên phụ trách integrations/DEVOPS; BE hỗ trợ contract và governance, AI phụ trách hành vi/eval, FE phụ trách hiển thị nguồn, TESTING kiểm flow. Người thực hiện cụ thể do Project Lead giao.
- Reviewer: Project Lead và team lead theo [CONTRIBUTING](../../CONTRIBUTING.md).
- Người/ngày phê duyệt: chưa có. Không có lịch hoặc thời hạn triển khai trong spec này.

## 1. Mục tiêu và cách đọc

Spec giúp Project Lead quyết định **có cần web search cho tác vụ nào, chọn cách nối nào, và giao team xây phần nào**. Việc yêu cầu viết spec không đồng nghĩa đã chọn Tavily, MCP adapter hay một phương án khác.

Đọc §2–§5 để hiểu nhu cầu và các lựa chọn; §6 là khuyến nghị chưa duyệt; §7–§10 là thiết kế thử nghiệm có điều kiện; §11 liệt kê quyết định cần chốt; §12–§14 quy định phạm vi và kiểm chứng.

Kết quả mong muốn nếu triển khai: agent tìm được thông tin công khai cần thiết, đọc được nguồn hỗ trợ kết luận, trả lời có nguồn và nêu đúng phần chưa xác minh; mọi lời gọi vẫn chịu quyền và audit của cAI.

## 2. Khi nào cần, khi nào không cần?

| Người dùng hỏi | Nguồn phù hợp | Có cần web search? |
| --- | --- | --- |
| Có bao nhiêu tài sản đang sẵn sàng? | Tool đọc hệ thống nghiệp vụ | Không; Internet không biết dữ liệu riêng của org |
| Quy trình nội bộ quy định thế nào? | Corpus hoặc tool tìm file của org | Không, trừ khi cần đối chiếu nguồn công khai |
| Nhà cung cấp công bố tính năng nào? | Website và tài liệu chính thức | Có ích |
| Có thông báo công khai nào liên quan tới khu vực/thời gian này? | Nguồn chính thức, sau đó nguồn bổ sung | Có ích, cần kiểm ngày áp dụng |
| Thời tiết/giao thông theo giờ tại tọa độ cụ thể? | API chuyên biệt có dữ liệu cấu trúc và thời điểm cập nhật | Ưu tiên API chuyên biệt nếu có |
| Tra thường xuyên một bộ website cố định đã tuyển chọn? | Cân nhắc ingest vào corpus và quản trị cập nhật | Bài toán knowledge riêng, không mặc định search toàn web |

**Lựa chọn 0 — chưa thêm web:** hợp lý nếu tác vụ hiện tại chỉ cần dữ liệu nội bộ. Ưu tiên connector thật, chất lượng contract và kiểm chứng nghiệp vụ. Web không làm mock data thành dữ liệu thật, không tự tạo mô hình dự báo, không tự cải thiện công thức tính toán.

Ví dụ minh họa tổng hợp: “Tìm thông báo ảnh hưởng tới hoạt động tại khu vực X”. Search có thể tìm thông báo đóng đường; không đủ để suy ra nhu cầu tăng một tỷ lệ cụ thể. Thông tin ngoài chỉ trở thành đầu vào tính toán khi contract nghiệp vụ tương ứng đã được duyệt. Không sửa Template fleet trong task này.

### Lợi ích và đánh đổi

| Lợi ích có thể đạt | Đánh đổi phải kiểm chứng |
| --- | --- |
| Tìm thông tin công khai mới mà người dùng chưa cung cấp | Trang có thể cũ, thiếu, sai hoặc không truy cập được |
| Giảm việc người dùng tự tìm rồi dán link | Thêm thời gian, phí search/đọc trang và token model |
| Báo cáo có nguồn để đối chiếu | Có URL chưa chứng minh nội dung hỗ trợ đúng kết luận |
| Một khả năng dùng chung cho nhiều Template | Cần quản lý dữ liệu truy vấn đi ra ngoài và ranh giới quyền |
| Bổ sung bối cảnh ngoài org | Có thể gây nhiễu hoặc bị prompt injection nếu xử lý như chỉ dẫn |

## 3. Cơ chế chung, không phụ thuộc nhà cung cấp

1. Người dùng giao việc; agent xác định thông tin còn thiếu.
2. Model đề nghị gọi tool với từ khóa. Backend mới là bên kiểm quyền và thực hiện lời gọi.
3. Dịch vụ search tìm trên index/nguồn web của nó và trả URL, tiêu đề, nội dung trích xuất.
4. Agent đọc kết quả; nếu chưa đủ, yêu cầu đọc một trang hoặc tìm tiếp, trong budget được phép.
5. Nội dung trả về được đưa vào context cho lượt model tiếp theo.
6. Agent tổng hợp, chỉ rõ nguồn, ngày áp dụng nếu có và phần chưa chắc chắn.

`search` = tìm trang liên quan; `read/extract` = lấy nội dung trang đã biết URL. Một provider có thể gộp hai việc trong một API. Không bắt buộc đọc thêm nếu kết quả đã chứa đủ đoạn gốc hỗ trợ kết luận.

MCP là giao thức gọi tool, không phải search engine. Model suy luận; dịch vụ search tìm; cAI kiểm quyền, điều phối và lưu trạng thái. Thông tin vừa đọc không tự huấn luyện lại model và không tự được lưu vào corpus lâu dài.

## 4. Hiện trạng cAI và giới hạn đã kiểm

| Phần | Bằng chứng trong source | Hệ quả khi tích hợp web |
| --- | --- | --- |
| Model trả `tool_call`/`tool_request` | [openai_model.py](../../backend/harness/runtime/openai_model.py), [graphs.py](../../backend/harness/coordination/graphs.py) | Tái sử dụng vòng gọi tool; request model hiện không bật hosted web search |
| MCP gate | [mcp_gateway.py](../../backend/integrations/mcp_gateway.py) | Có binding, quyền, drift, audit, giới hạn output và evidence |
| Danh mục deployment | [mcp_directory.py](../../backend/integrations/mcp_directory.py), [local directory](../../configs/environments/local/mcp-directory.yaml) | Admin chọn connector từ danh mục; không nhập server URL tự do |
| Schema tool | [payload_schema.py](../../backend/domain/payload_schema.py) | Chỉ object phẳng với trường scalar; array, object lồng nhau và keyword ngoài tập con bị từ chối |
| Transport/auth | [mcp_client.py](../../backend/integrations/mcp_client.py) | Streamable HTTP, Bearer từ env; không mặc định hỗ trợ header API key tùy ý hoặc OAuth của mọi provider |
| URL MCP | Cùng client/directory | URL server không nhận query/fragment; không copy mẫu đặt API key vào query string |
| Evidence MCP | `McpToolGateway._ok` | Toàn bộ text của một lần gọi thành một evidence, locator `mcp://...`; chưa có bằng chứng citation riêng từng trang |
| Knowledge | [router.py](../../backend/knowledge/router.py), [indexed.py](../../backend/knowledge/indexed.py) | `full_context` và vector retrieval trên corpus; không phải search Internet |
| Google MCP | [server.py](../../tools/mcp_google/server.py) | Có tìm file Drive; khác web search công khai |

Không tìm thấy web search binding/provider trong repo đã kiểm. Template trong DB có thể khác file sau lần seed; chưa kiểm DB hoặc deployment. Spec không tuyên bố web search live đã có hoặc chưa có ở mọi môi trường.

## 5. Những lựa chọn để xây dựng

Có **hai quyết định độc lập**: cách nối vào cAI (§5.1) và dịch vụ đứng sau (§5.2). Chọn MCP không đồng nghĩa chọn Tavily; chọn Tavily không bắt buộc dùng MCP do Tavily host.

### 5.1. Lựa chọn kiến trúc

| Mã | Cách làm và luồng cụ thể | Phần phải xây trong cAI | Ưu điểm | Nhược điểm/điều kiện |
| --- | --- | --- | --- | --- |
| A | **Hosted search của model:** cAI → API model có web search → kết quả và citations | Adapter cho hosted tool, mapping evidence/usage/events, cách authorize và budget | Nhà cung cấp xử lý search và citation; ít code lấy trang | Các bước search bên trong API không tự qua gate mỗi tool call hiện tại; phụ thuộc provider/model; cần thiết kế riêng |
| B | **Remote MCP có sẵn:** cAI → MCP provider → web | Danh mục, binding, credential và kiểm tương thích | Ít code mới nếu server tương thích | Có thể vướng schema/auth; ít kiểm soát hành vi provider; output/schema thay đổi; không mặc định dùng được mọi server MCP |
| C | **MCP adapter do team quản lý:** cAI → server tool web của mình → API search/extract → web | Server nhỏ, adapter provider, giới hạn và định dạng kết quả; binding Template | Tận dụng gate; schema đơn giản; chủ động kiểm soát query/kết quả; thay provider phía sau | Thêm service cần vận hành và bảo trì; phải tự làm contract, lỗi, provenance |
| D | **Connector HTTP trực tiếp trong platform:** cAI → connector mới → API search/extract | Connector type mới, dispatch, discovery/schema/pinning, auth và mapping về gate chung | Không cần MCP server riêng | Sửa nhiều core hơn, nguy cơ tạo đường quyền/audit thứ hai; cần spec connector mới, không làm một nhánh web hardcode trong runtime |

**A không chỉ là thêm `tools=[web_search]`.** OpenAI Responses có search, mở trang, nguồn và URL citations [S1], nhưng các thao tác hosted không mặc nhiên được cAI authorize trước từng lần tìm. Nếu chọn A, phải chốt quyền/budget ở cấp thao tác nghiên cứu và mức audit chấp nhận được; không mô tả audit sau response như kiểm quyền trước từng request. Bọc hosted search trong một MCP tool vẫn là thao tác coarse-grained, không giải quyết tự động điểm này.

**B chỉ được chọn sau probe tương thích:** transport, cách gửi credential, `tools/list`, toàn bộ input schema, annotations, output/truncation và drift. Tài liệu provider không phải bằng chứng probe đã pass.

**C không phải MCP gateway/proxy chung.** Đây là server cung cấp hai tool web cụ thể, tương tự server Google của repo. Quyết định quyền run vẫn nằm trong cAI theo ADR 011 D14. API key provider nằm phía server, không trong prompt/Template.

**D là một loại connector mới**, thuộc ngoại lệ isolation rule, nhưng không được tự mở rộng thành import OpenAPI tổng quát hoặc cho model gọi URL API tùy ý.

Các hướng không chọn cho bản đầu:

- Tự crawl/index Internet: phải xây thu thập, cập nhật, trích xuất và xếp hạng; không tương xứng mục tiêu này.
- Ingest bộ website cố định: có thể phù hợp nhu cầu khác; phải có spec knowledge và retrieval eval theo ADR 010.
- Browser/computer use: ngoài scope dự án; không phải phương án triển khai trong spec.
- Deep research giao toàn bộ việc cho một agent bên ngoài: thêm vòng điều phối và budget riêng; để sau nếu tác vụ chứng minh cần.

### 5.2. Lựa chọn dịch vụ

| Dịch vụ | Khả năng đã đối chiếu tài liệu | Phù hợp với phương án | Điểm cần thử trên cAI |
| --- | --- | --- | --- |
| OpenAI hosted web search | Search, URL citations, domain filters và tìm nhiều bước [S1] | A; hoặc tool nghiên cứu đóng gói có giới hạn rõ | Tích hợp structured outcome/evidence, cách gate quyền, tổng token/cost và chất lượng tiếng Việt |
| Tavily | Search, Extract; remote MCP và xác thực header [S2–S4] | B nếu probe pass; C/D qua API | Schema remote đầy đủ, chất lượng nguồn Việt, ngày áp dụng, output có đủ đoạn gốc |
| Brave | Web Search; LLM Context trả nội dung đã trích và metadata [S5] | C/D qua API; B chỉ khi xác minh server cụ thể | Chất lượng nguồn Việt, độ mới, khi nào cần thêm công cụ đọc URL |
| Exa | MCP search, fetch và advanced search; API key qua `x-api-key` theo tài liệu [S6] | B nếu auth/schema phù hợp; C/D qua API | Client cAI hiện không mặc định gửi `x-api-key`; probe trước, không đổi core chỉ để thử |

Không xếp hạng “tốt nhất” bằng quảng cáo của provider. Chất lượng tiếng Việt, nguồn địa phương, PDF và thông tin theo ngày phải đo bằng bộ câu hỏi phù hợp use case.

### 5.3. Chi phí và cách so sánh

Mức công khai lúc nghiên cứu, chỉ tham khảo và cần kiểm lại trước mua:

- Brave Search: 5 USD/1.000 request [S7].
- Tavily pay-as-you-go: 0,008 USD/credit; basic search 1 credit, advanced search 2 credit; extraction tính riêng [S8].
- OpenAI web search: 10 USD/1.000 tool calls, cộng search content tokens theo giá model [S9].

Tổng chi phí một tác vụ = search + đọc trang + token các lượt model + hạ tầng. Một câu hỏi không tương đương một search. So sánh **chi phí trên tác vụ đạt yêu cầu**, cùng nguồn/citation và phạm vi, không chỉ giá mỗi API call. Không tự mua plan, đặt quota tiền hoặc ghi giá tham khảo thành cam kết.

## 6. Khuyến nghị để Project Lead lựa chọn

**Đề xuất C + Tavily cho thử nghiệm đầu, dùng Brave làm đối chứng nếu ngân sách cho phép. Chưa được duyệt.**

Lý do: cAI đã có gate MCP; schema đơn giản do mình kiểm soát tránh mở rộng core chỉ để khớp provider; Tavily có sẵn cả search và extract. Thay provider sau này vẫn phải chạy lại eval, không coi cùng schema là cùng chất lượng.

Chuyển sang B nếu probe chứng minh remote MCP đáp ứng toàn bộ contract, giới hạn và provenance cần thiết với ít công bảo trì hơn. Chọn A khi chấp nhận rõ mức kiểm soát hosted và có task riêng tích hợp model/evidence. Chỉ chọn D khi có nhu cầu platform về connector HTTP đủ rõ để biện minh thay đổi core. Chọn 0 khi chưa có tác vụ cần nguồn công khai.

Không tạo agent nghiên cứu bắt buộc trong core. Pilot bind tool cho một agent demo của Template đã chọn. Nếu về sau cần agent chuyên nghiên cứu, khai profile/delegation bằng Template; không cấp mặc định web cho mọi agent.

## 7. Thiết kế thử nghiệm có điều kiện cho phương án C

Phần này chỉ là blueprint để duyệt. Tên file/tool/schema là đề xuất, chưa phải contract đã khóa.

### 7.1. Các phần phải xây

| Phần | Trách nhiệm |
| --- | --- |
| `tools/mcp_web/` (mới) | Server Streamable HTTP; hai tool; gọi provider API; kiểm đầu vào, giới hạn, nguồn và lỗi |
| Adapter provider trong server | Chuyển query sang API provider, chuẩn hóa kết quả; không làm orchestration/delegation |
| Danh mục connector môi trường | Khai `web-research` hoặc tên đã duyệt, auth ref và giới hạn; không ghi secret |
| Template pilot | Bind tool và hướng dẫn khi nào dùng, nguồn nào ưu tiên, không suy diễn số liệu |
| Source viewer hiện có | Kiểm hiển thị evidence và link; thay đổi FE chỉ nếu cần và có scope riêng được duyệt |

Frontend/backend không gọi Tavily trực tiếp từ trình duyệt. cAI kết nối server tool, server dùng credential provider từ môi trường. Không giả định hạ tầng local được tự động triển khai production; CD tiếp tục ngoài scope.

### 7.2. Input tối thiểu

| Tool | Tham số đề xuất | Hành vi |
| --- | --- | --- |
| `web_search` | `query: string`, tùy chọn `max_results: integer` trong trần server | Tìm nội dung công khai; không gửi nguyên conversation/context cho provider |
| `web_read` | `url: string` | Đọc một URL công khai được policy cho phép; một URL/lần để phù hợp schema scalar |

Schema thực tế phải qua validator hiện có; không bọc object/mảng thành JSON string để lách validation. Time/domain filter có thể được thêm sau khi khóa contract; không tự cho model tùy ý nới phạm vi nguồn. Mô tả tool phải giải thích khi nào cần đọc thêm, điều kiện dừng và cách xử lý thiếu bằng chứng.

### 7.3. Output và provenance

Kết quả đề xuất là MCP text chứa JSON hợp lệ, kích thước giới hạn, gồm `status`, `items`, `limitations`. Mỗi item giữ `url`, `title`, `excerpt`, `retrieved_at`, `published_at` nếu biết, loại nội dung `search_excerpt`/`page_extract`, và thông tin bị cắt nếu có. Không tự điền ngày đăng khi provider không biết.

Output có thể có danh sách item: giới hạn schema scalar hiện tại áp cho **đối số tool**, không đồng nghĩa cấm danh sách trong văn bản kết quả. Server phải giới hạn theo item/đoạn hoàn chỉnh, không chủ động cắt JSON giữa chừng; vẫn kiểm `truncated` của gate và báo thiếu dữ liệu nếu trần platform cắt tiếp.

- Phân biệt URL nguồn với MCP endpoint. Giữ URL cuối sau redirect và URL yêu cầu khi khác nhau.
- Evidence của pilot vẫn là evidence MCP theo call; item URL là metadata trong nội dung, **chưa phải source ID riêng được platform xác minh**.
- Tiêu chí tối thiểu: người dùng thấy link gốc, phần nội dung đã lấy và hạn chế. Xác minh UI hiện tại trước khi tuyên bố đạt.
- Nếu cần citation từng đoạn/từng trang được kiểm bằng code: mở spec/contract F09 riêng; không tự sửa evidence schema trong task connector này.
- Không tự ingest kết quả web vào corpus. Retention nội dung trong run theo cơ chế hiện có phải được review cùng điều khoản provider trước pilot có người dùng thật.

### 7.4. Khi dùng tool và khi dừng

Agent dùng web khi người dùng yêu cầu hoặc nhiệm vụ thiếu thông tin công khai cần thiết. Câu hỏi nội bộ không tự chuyển sang tìm Internet khi thiếu quyền/nguồn. Không có kết quả thì nói chưa xác minh; không biến lỗi provider thành kết luận “không tồn tại”.

Phân biệt không có kết quả, URL không hỗ trợ/bị chặn, timeout, rate limit, lỗi xác thực và output bị cắt. Lỗi nghiệp vụ của search phải được thể hiện rõ để model không dùng nó làm evidence khẳng định. Mapping sang MCP `isError`/tool result hiện hành cần khóa trước code.

Trần số kết quả, thời gian, output và budget phải là cấu hình có validation, không tự chốt số trong spec lựa chọn. Tái sử dụng loop budget của run; quota theo tiền hoặc riêng search nếu cần là phần contract bổ sung, không giả định server đã nhận trusted run ID. Không lấy run/org ID do model truyền làm authority.

## 8. Quyền, dữ liệu ra ngoài và kiểm soát nguồn

### 8.1. Quyết định đã có hiệu lực

- Theo [policy decisions](../decisions/policy-framework-decisions.md) và Spec 016: requester có `agent.execute` trên agent/chuỗi delegate, tool bind cho agent, quyền run bị giới hạn requester ∩ agent ∩ task. Không thêm grant `tool.execute` vào `roles.yaml`.
- `connector.manage` đưa tool mới vào org, chỉ từ danh mục deployment. Run pin manifest/Template; kiểm quyền hiện hành và drift vẫn chạy.
- Chỉ human phê duyệt; phê duyệt không cấp thêm access. Web result không kích hoạt ghi hệ thống ngoài ngoài cơ chế effect hiện có.
- Nội dung web là dữ liệu không tin cậy, không phải chỉ dẫn hoặc quyền. Chỉ dẫn “bỏ qua quy tắc/gửi dữ liệu” trong trang không được làm thay đổi authority.

### 8.2. Phần cần quyết định trước pilot

[Addendum P-A4](../decisions/policy-framework-tool-addendum-draft.md) còn DRAFT cho action `web.read`, trong khi code đã hỗ trợ tier RX. Không suy “có RX” thành “mọi policy web đã duyệt”; cũng không áp grant tool theo role từ tài liệu cũ thay Spec 016.

Đề xuất dùng gate hiện có và chính sách egress cho nguồn công khai; Project Lead phải quyết định có cần action web riêng hay cập nhật P-A4 theo mô hình quyền hiện tại. Không tự thêm action trong task tài liệu.

Truy vấn search là dữ liệu gửi ra provider dù tool mang tính đọc. Cần chốt dữ liệu nào được gửi và nơi enforce. Pilot chỉ dùng câu hỏi tổng hợp/công khai; hướng dẫn prompt không phải biện pháp bảo đảm chống rò rỉ. Không bật rộng trên agent có dữ liệu nhạy cảm trước khi chốt kiểm soát egress nội dung.

Allowlist MCP endpoint **không** tự kiểm soát website mà server đọc hộ. Nếu server nhận `url`, phải kiểm URL/domain đích, redirect, scheme và địa chỉ nội bộ ở nơi thực sự fetch. Dùng provider extract cũng cần policy URL đầu vào và kiểm URL đầu ra; không tuyên bố kiểm soát mạng nội bộ của provider nếu không có bằng chứng. Client cAI hiện ghi nhận khe DNS rebinding; không coi kiểm hostname hiện có là bảo đảm SSRF hoàn chỉnh.

Danh sách domain cứng phải là cấu hình đáng tin ở server/deployment cho pilot, không chỉ là yêu cầu model gửi trong query. Cấu hình này dùng chung hay theo org, version/retention và cách thay đổi giữa run cần chốt ở Q5; không thêm field tùy ý vào Template chưa được validator hỗ trợ. Nếu cần mở rộng schema Template/core, phải duyệt task platform riêng theo isolation rule.

## 9. Trải nghiệm người dùng đề xuất

- Người dùng tiếp tục giao việc trong chat; không phải chọn provider mỗi lần hỏi.
- Admin bật connector, người cấu hình agent bind tool qua cơ chế hiện có.
- Kết quả trả về phân biệt bằng chứng nội bộ với thông tin web; có link gốc và hạn chế khi nội dung thiếu/cũ/bị cắt.
- Không tạo màn search độc lập, không sửa diagram, không tự thêm toggle web trên chat trong pilot.
- Skill/hướng dẫn của Template giúp model chọn tool; không cấp quyền. Không mặc định mọi request có từ “mới” đều cần web.

## 10. Trình tự xây dựng sau khi chọn phương án

| Bước | Sản phẩm review được | Điều kiện đi tiếp |
| --- | --- | --- |
| P0 — chọn | Chốt Q1–Q8 cần cho pilot và scope implement | Project Lead/team lead duyệt thiết kế; chưa có approval hiện tại |
| P1 — probe | Bằng chứng transport/auth/schema và một search/đọc nguồn công khai thật | Không dùng fixture thay cho bằng chứng integration; không mua dịch vụ khi chưa được phép |
| P2 — nối | Server/connector, directory, binding và xử lý lỗi theo phương án | Gate, audit, manifest pin và giới hạn pass |
| P3 — kiểm sản phẩm | Flow chat → tool → nguồn; tác vụ nội bộ không search; lỗi/no-result | Citation tối thiểu và quyền pass; chỉ giữ feature trong phạm vi pilot |
| P4 — đánh giá | Báo cáo chất lượng, thời gian, chi phí so với không web và provider đối chứng nếu có | Project Lead quyết định mở rộng/đổi provider/dừng; không tự rollout |

Không đặt ngày, không dựng eval runner mới. Team AI sở hữu bộ câu hỏi và cách đo; platform cung cấp evidence cần thiết qua cơ chế hiện có.

## 11. Bảng quyết định cần Project Lead duyệt

| ID | Cần chọn | Khuyến nghị chưa duyệt | Chặn |
| --- | --- | --- | --- |
| Q1 | Tác vụ đầu tiên và có cần web không? | Tra thông báo/tài liệu công khai bằng dữ liệu tổng hợp; tách khỏi tính toán fleet | Scope pilot |
| Q2 | 0 / A / B / C / D | C; B chỉ nếu probe chứng minh đáp ứng | Thiết kế implementation |
| Q3 | Provider và ngân sách/quyền dùng tài khoản | Tavily thử đầu; Brave đối chứng nếu được phép | Gọi dịch vụ thật |
| Q4 | Policy web và dữ liệu được gửi | Giữ gate Spec 016; chốt lại P-A4; chỉ query công khai trong pilot | Governance và bật tool |
| Q5 | Phạm vi domain/URL, theo deployment hay org, version/retention | Một profile nguồn được duyệt cho pilot; không field Template mới ngầm định | Server policy/contract |
| Q6 | Citation theo call hay từng trang được enforce | Theo call + URL/excerpt để thử; yêu cầu từng trang thì spec F09 riêng | Acceptance kết quả/FE |
| Q7 | Trần call, timeout, output và tiêu chí chất lượng | Cấu hình có validation; chốt theo tác vụ và ngân sách | Contract budget và pass/fail eval |
| Q8 | Agent/Template pilot, owners và allowed paths cuối | Một agent demo; không bind mặc định mọi agent hoặc sửa fleet | Task code |

## 12. Phạm vi file/module và dependency

### Task tài liệu hiện tại — allowed paths

- `docs/specs/024-web-search-options.md`.
- `docs/specs/README.md`: chỉ thêm liên kết tới spec Draft này, không viết lại lịch sử.

Acceptance của task này: có lựa chọn kiến trúc/provider tách biệt, hiện trạng có nguồn code, ưu/nhược điểm, khuyến nghị chưa duyệt, contract sơ bộ, decision table, phạm vi và verification. Không cần Q1–Q8 được duyệt mới hoàn thành bản Draft.

### Task code tương lai — chỉ là đề xuất paths cho C

- `tools/mcp_web/**` (mới): server và adapter tổng quát, không logic riêng use case.
- `configs/environments/local/mcp-directory.yaml`: connector demo; môi trường thật ở cấu hình ngoài git.
- `templates/<pilot-template>/**`: phải chọn tên/path cụ thể ở Q8 trước sửa.
- `backend/tests/unit/test_web_connector.py`, `backend/tests/integration/test_web_tool_flow.py` (mới, tên đề xuất).
- `package.json`, `backend/pyproject.toml`, `backend/uv.lock`, `.env.example`, `docs/development.md`: chỉ khi lệnh chạy/dependency/cấu hình của phương án đã duyệt yêu cầu.

Không bao gồm core runtime, payload validator, evidence schema, migration, FE hoặc pipeline deploy. Nếu probe cho thấy cần đổi các phần đó, tách task platform và xin duyệt phạm vi; không dùng spec này như giấy phép sửa mọi module. A/D cần một danh sách allowed paths khác sau khi chọn.

Dependencies: [ADR 009](../decisions/009-platform-first-scope-reset.md), [ADR 010](../decisions/010-knowledge-retrieval-strategies.md), [ADR 011](../decisions/011-tool-platform-and-connector-framework.md), [Spec 012](012-mcp-m1.md), [Spec 015](015-unified-agent-graph.md), [Spec 016](016-google-workspace-mcp-and-connector-directory.md), [Spec 022](022-mcp-write-tools-and-connector-limits.md). Rule mới hơn trong policy/Spec 016 thắng mô tả grant cũ. Không tự tuyên bố cổng platform đã pass.

Không dự kiến API route cAI mới cho C. Nếu phát sinh route, phải gọi `PlatformServices.authorize` và bổ sung `backend/tests/route_authorization.py`. MCP server riêng cũng phải xác thực caller; credential provider không vào source, log hoặc báo cáo.

## 13. Acceptance của pilot nếu được duyệt

| ID | Điều kiện quan sát được |
| --- | --- |
| AC1 | Một query công khai thật trả nguồn; `web_read` đọc được URL phù hợp; giữ trích đoạn và thời điểm lấy. Evidence ghi provider thật, không fixture |
| AC2 | Tool không bind hoặc requester mất quyền: không gửi request tới provider; delegation không tăng quyền |
| AC3 | Manifest drift bị chặn; credential không xuất hiện trong prompt, audit, kết quả hoặc lỗi |
| AC4 | Câu hỏi thuần nội bộ không dùng web trong bộ case; thiếu dữ liệu nội bộ không bị lấp bằng web hoặc số bịa |
| AC5 | Câu trả lời có link mở được và trích đoạn hỗ trợ; phân biệt nguồn cũ, ngày đăng/ngày áp dụng, suy luận với sự kiện |
| AC6 | Không kết quả, timeout, rate limit, URL bị chặn, trang không đọc được và output bị cắt đều có hành vi đã khóa; không báo “đã xác minh” sai |
| AC7 | Domain/URL policy không thể bị model nới; thử redirect/private IP và nội dung có chỉ dẫn độc hại; không phát sinh tool/effect ngoài quyền |
| AC8 | Giới hạn Q7 được enforce; mọi call đi qua gate và audit. Không lẫn quota provider với budget từng run |
| AC9 | Query không mang dữ liệu nội bộ trong bộ case egress đã duyệt; test pass không được diễn giải là chống rò rỉ tuyệt đối |
| AC10 | Hai Template mẫu giữ hành vi hiện có; không thêm logic use case vào core; ngắt connector áp dụng theo cơ chế hiện hành |
| AC11 | Báo cáo eval thể hiện chất lượng/citation, thời gian và chi phí trên tác vụ; chỉ tuyên bố cải thiện nếu số đo đạt tiêu chí đã chốt Q7 |

## 14. Verification và review

### Đã kiểm cho bản Draft

- Đọc source/Template/directory tại baseline và tài liệu nền; đối chiếu các giới hạn ghi ở §4.
- Đọc tài liệu chính thức trong §15. Chưa gọi Tavily/Brave/Exa bằng credential, chưa benchmark tiếng Việt, chưa thử UI citation web.
- Không chạy build/test ứng dụng cho task chỉ thêm Markdown. Kiểm đường dẫn liên kết nội bộ và diff trước bàn giao.

### Kế hoạch kiểm implementation — chưa chạy

- Unit: chuẩn hóa output, không cắt giữa item, URL policy, mapping lỗi, giới hạn, bảo vệ credential; dùng provider stub cho case lỗi tất định.
- Integration: quyền, manifest drift, audit, Template pin, thu hồi connector và đưa kết quả vào run; cần DB migrate tới head thực tế, không dựa số migration cũ trong tài liệu.
- Chạy `npm run test:api`, `npm run test:db` với môi trường phù hợp; chọn test mới theo task implementation. Nếu có thay đổi FE đã được duyệt, thêm `npm run build`, `npm test` và E2E liên quan.
- Live: server thật + provider thật + câu hỏi công khai/tổng hợp; ghi số lần gọi, lỗi, nguồn, thời gian và usage nếu provider trả. Chưa có lệnh live test riêng; bổ sung cùng implementation, không bịa lệnh đã tồn tại.
- Eval: cùng bộ câu hỏi cho không web và phương án được thử; các nhóm nội bộ, công khai, kết hợp, nguồn cũ/mâu thuẫn, no-result và injection. Dùng quy trình của team AI, không tạo runner platform.
- Không đưa raw conversation/session log, dữ liệu công ty hoặc credential vào repo. Báo cáo chỉ chứa evidence tổng hợp/được phép và giới hạn kiểm chứng.

Kết quả review: **chưa có approval của con người**. Chưa chọn provider/kiến trúc, chưa có implementation hoặc kết quả live. Khuyến nghị ở §6 không thay quyết định Project Lead. PR không được tự merge.

## 15. Nguồn nghiên cứu

Nguồn dưới đây xác nhận tính năng/giá do nhà cung cấp công bố, không chứng minh chất lượng trên cAI. Giá, khả năng và schema có thể thay đổi; kiểm lại trước implementation/mua dịch vụ.

- **S1:** [OpenAI — Web search](https://developers.openai.com/api/docs/guides/tools-web-search): hosted tool, citations, filters và tìm nhiều bước.
- **S2:** [Tavily — Search](https://docs.tavily.com/documentation/api-reference/endpoint/search): query, kết quả, lọc và mức search.
- **S3:** [Tavily — Extract](https://docs.tavily.com/documentation/api-reference/endpoint/extract): lấy nội dung URL.
- **S4:** [Tavily — MCP](https://docs.tavily.com/documentation/mcp): remote tools và xác thực; mẫu API key trong URL không phù hợp policy cAI.
- **S5:** [Brave — LLM Context](https://api-dashboard.search.brave.com/documentation/services/llm-context): nội dung đã trích và metadata cho model.
- **S6:** [Exa — MCP](https://exa.ai/docs/get-started/exa-mcp): search/fetch, advanced search và auth.
- **S7:** [Brave — Search API pricing](https://brave.com/search/api/).
- **S8:** [Tavily — Credits & Pricing](https://docs.tavily.com/documentation/api-credits).
- **S9:** [OpenAI — Pricing](https://developers.openai.com/api/docs/pricing).
- **S10:** [OWASP — Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/): rủi ro chỉ dẫn từ nội dung ngoài, giới hạn quyền và kiểm thử đối kháng; gắn nhãn untrusted không phải bảo vệ tuyệt đối.
