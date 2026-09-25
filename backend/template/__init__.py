"""Template theo use case (Spec 009 §1, ADR 009 §2): chỉ là dữ liệu, một cấp, thuộc một org.

Template viết thành thư mục YAML trong `templates/<template_id>/`, được validate khi load rồi seed
vào DB thành version bất biến; sau lần seed đầu, DB là nguồn sự thật và có lệnh export ngược ra file.
"""
