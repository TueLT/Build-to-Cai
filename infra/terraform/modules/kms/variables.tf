variable "name" {
  description = "Tên môi trường, dùng làm tiền tố alias."
  type        = string
}

variable "deletion_window_days" {
  description = "Số ngày chờ trước khi KMS xóa hẳn khóa đã lên lịch xóa (7–30)."
  type        = number
  default     = 30
}
