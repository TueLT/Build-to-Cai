"""Cổng email (Spec 102): template vi/en, backend console/file/SES (Stubber kiểm request theo model của SES v2)."""

import email
import io
from email import policy

import boto3
import pytest
from botocore.stub import Stubber

from mailer import backends
from mailer.backends import EmailError, OutgoingEmail, backend_from_env
from mailer.outbox import InvalidAddress, check_address, retry_delay
from mailer.templates import LOCALES, TemplateError, load_template, placeholders, render, template_names
from runtime_config import ConfigurationError

SAMPLE = {
    "invite": {"inviter_name": "Lan", "org_name": "Cửa hàng A", "accept_url": "https://app.example/invite/x",
               "expires_at": "21/10 17:00"},
    "notification": {"title": "Cần bạn duyệt", "summary": "Agent muốn đăng bài", "open_url": "https://app.example/a",
                     "settings_url": "https://app.example/settings/notifications"},
    "test_message": {"environment": "staging"},
}


def test_every_template_has_both_locales_with_the_same_variables():
    assert set(template_names()) == set(SAMPLE)
    for name in template_names():
        parts = load_template(name)
        variables = {locale: set().union(*(placeholders(parts[locale][part]) for part in parts[locale]))
                     for locale in LOCALES}
        assert variables["vi"] == variables["en"] == set(SAMPLE[name]), name
        for locale in LOCALES:
            rendered = render(name, locale, SAMPLE[name])
            assert rendered.subject and "\n" not in rendered.subject
            assert f'<html lang="{locale}">' in rendered.html and rendered.text.endswith("\n")


def test_values_are_escaped_in_html_but_not_in_text():
    rendered = render("invite", "en", {**SAMPLE["invite"], "org_name": "<script>alert(1)</script> & co"})
    assert "<script>" not in rendered.html and "&lt;script&gt;alert(1)&lt;/script&gt; &amp; co" in rendered.html
    assert "<script>alert(1)</script> & co" in rendered.text


def test_subject_is_one_line_and_dollar_values_stay_literal():
    rendered = render("notification", "vi", {**SAMPLE["notification"], "title": "Duyệt\r\nBcc: x@y.z $amount"})
    assert rendered.subject == "Duyệt Bcc: x@y.z $amount"


def test_unknown_locale_falls_back_to_vietnamese():
    assert render("test_message", "fr", SAMPLE["test_message"]).subject.startswith("Email thử")
    assert render("test_message", None, SAMPLE["test_message"]).subject.startswith("Email thử")


def test_missing_variable_bad_url_and_unknown_template_fail_at_render():
    with pytest.raises(TemplateError, match="thiếu biến accept_url"):
        render("invite", "vi", {key: value for key, value in SAMPLE["invite"].items() if key != "accept_url"})
    with pytest.raises(TemplateError, match="accept_url"):
        render("invite", "vi", {**SAMPLE["invite"], "accept_url": "javascript:alert(1)"})
    with pytest.raises(TemplateError):
        render("../secrets", "vi", {})
    with pytest.raises(TemplateError):
        render("missing_template", "vi", {})


@pytest.mark.parametrize("address", ["a@b.co", " Lan.Tran+x@example.com.vn "])
def test_valid_addresses(address):
    assert check_address(address) == address.strip()


@pytest.mark.parametrize("address", ["", "a", "a@b", "a@@b.co", "a b@c.co", "a@b.co\nBcc: x@y.z", "a@b.co, c@d.co",
                                     "x" * 250 + "@b.co"])
def test_invalid_addresses(address):
    with pytest.raises(InvalidAddress):
        check_address(address)


def test_retry_delay_grows_with_jitter_and_caps():
    assert retry_delay(1, jitter=lambda: 0.5) == 60
    assert retry_delay(2, jitter=lambda: 0.0) == pytest.approx(240)
    assert retry_delay(2, jitter=lambda: 1.0) == pytest.approx(360)
    assert retry_delay(99, jitter=lambda: 0.5) == 14400


def _email(**overrides):
    rendered = render("test_message", "en", SAMPLE["test_message"])
    values = {"email_id": "eml_abc", "to": "lan@example.com", "subject": rendered.subject, "text": rendered.text,
              "html": rendered.html, "template": "test_message", **overrides}
    return OutgoingEmail(**values)


def test_console_backend_prints_the_message():
    stream = io.StringIO()
    assert backends.ConsoleBackend(stream=stream).send(_email()) is None
    out = stream.getvalue()
    assert "To: lan@example.com" in out and "cAI test email (staging)" in out


def test_file_backend_writes_a_multipart_eml(tmp_path):
    name = backends.FileBackend(tmp_path / "mail", sender="cAI <no-reply@example.com>").send(_email())
    message = email.message_from_bytes((tmp_path / "mail" / name).read_bytes(), policy=policy.default)
    assert message["To"] == "lan@example.com" and message["From"] == "cAI <no-reply@example.com>"
    assert message.get_body(("plain",)).get_content().startswith("This is a test email")
    assert '<html lang="en">' in message.get_body(("html",)).get_content()
    assert not list((tmp_path / "mail").glob(".*.tmp"))


def _ses_backend(**kwargs):
    client = boto3.client("sesv2", region_name="ap-southeast-1", aws_access_key_id="AKIAIOSFODNN7EXAMPLE",
                          aws_secret_access_key="example-not-a-secret")
    return backends.SesBackend("cAI <no-reply@example.com>", client=client, **kwargs), Stubber(client)


def test_ses_backend_sends_simple_content_with_configuration_set_and_tag():
    backend, stub = _ses_backend(configuration_set="cai-staging")
    sent = _email()
    stub.add_response("send_email", {"MessageId": "ses-1"}, {
        "FromEmailAddress": "cAI <no-reply@example.com>",
        "Destination": {"ToAddresses": ["lan@example.com"]},
        "Content": {"Simple": {
            "Subject": {"Data": sent.subject, "Charset": "UTF-8"},
            "Body": {"Text": {"Data": sent.text, "Charset": "UTF-8"}, "Html": {"Data": sent.html, "Charset": "UTF-8"}},
        }},
        "EmailTags": [{"Name": "template", "Value": "test_message"}],
        "ConfigurationSetName": "cai-staging",
    })
    with stub:
        assert backend.send(sent) == "ses-1"
    stub.assert_no_pending_responses()


@pytest.mark.parametrize("code,retryable", [("MessageRejected", False), ("BadRequestException", False),
                                            ("TooManyRequestsException", True), ("SendingPausedException", True),
                                            ("MailFromDomainNotVerifiedException", True)])
def test_ses_errors_map_to_retryable_or_permanent(code, retryable):
    backend, stub = _ses_backend()
    stub.add_client_error("send_email", service_error_code=code, http_status_code=400)
    with stub, pytest.raises(EmailError) as raised:
        backend.send(_email())
    assert raised.value.code == code and raised.value.retryable is retryable


def test_backend_from_env(tmp_path):
    assert backend_from_env({}).name == "console"
    file_backend = backend_from_env({"CAI_EMAIL_BACKEND": "file", "CAI_EMAIL_FILE_DIR": str(tmp_path)})
    assert file_backend.name == "file" and file_backend.directory == tmp_path
    ses = backend_from_env({"CAI_EMAIL_BACKEND": "ses", "CAI_EMAIL_FROM": "cAI <no-reply@example.com>",
                            "CAI_EMAIL_SES_CONFIGURATION_SET": "cai-production", "AWS_REGION": "ap-southeast-1"})
    assert ses.name == "ses" and ses.sender == "cAI <no-reply@example.com>"
    assert backend_from_env({"CAI_EMAIL_BACKEND": "disabled"}).name == "disabled"
    with pytest.raises(ConfigurationError):
        backend_from_env({"CAI_EMAIL_BACKEND": "ses"})
    with pytest.raises(ConfigurationError):
        backend_from_env({"CAI_EMAIL_BACKEND": "smtp"})
