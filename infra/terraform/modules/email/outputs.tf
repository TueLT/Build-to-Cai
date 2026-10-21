output "configuration_set_name" {
  description = "Configuration set (CAI_EMAIL_SES_CONFIGURATION_SET)."
  value       = aws_sesv2_configuration_set.this.configuration_set_name
}

output "identity_arn" {
  description = "ARN identity domain (quyền ses:SendEmail của worker)."
  value       = aws_sesv2_email_identity.domain.arn
}

output "dns_records" {
  description = "Bản ghi DNS owner thêm ở nhà đăng ký khi không dùng Route 53."
  value = concat(
    [for token in aws_sesv2_email_identity.domain.dkim_signing_attributes[0].tokens : {
      name  = "${token}._domainkey.${var.sending_domain}"
      type  = "CNAME"
      value = "${token}.dkim.amazonses.com"
    }],
    [
      {
        name  = aws_sesv2_email_identity_mail_from_attributes.domain.mail_from_domain
        type  = "MX"
        value = "10 feedback-smtp.${var.region}.amazonses.com"
      },
      {
        name  = aws_sesv2_email_identity_mail_from_attributes.domain.mail_from_domain
        type  = "TXT"
        value = "v=spf1 include:amazonses.com -all"
      },
      {
        name  = "_dmarc.${var.sending_domain}"
        type  = "TXT"
        value = coalesce(var.dmarc_record, "v=DMARC1; p=none")
      },
    ],
  )
}
