/**
 * Spec 065 §8: yêu cầu sửa Template của Spec 058 bị thay bằng ticket + trợ lý quản trị. UI của 058 (nút "Gửi yêu cầu duyệt"
 * trong các trình sửa, mục "Yêu cầu của tôi" ở màn Agent, tab "Yêu cầu sửa Template" của /admin/) bị tháo — người không có
 * quyền ghi thấy trình sửa ở chế độ chỉ đọc. Route/service/bảng của 058 giữ nguyên tới đợt xóa sau; bật lại cờ này chỉ để
 * đối chiếu, không dùng cho demo.
 */
export const TEMPLATE_CHANGE_REQUESTS_UI = false;
