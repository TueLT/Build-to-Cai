"""`scripts.railway_secrets` (Spec 105 §5): chỉ đặt biến còn thiếu, giá trị đi qua stdin, không in giá trị, không xoay vòng
khóa của dữ liệu đã mã hóa; secrets.json đúng định dạng."""

import base64
import json

import pytest
from cryptography.fernet import Fernet

from scripts import railway_secrets
from scripts.railway_secrets import REDEPLOY_ORDER, SecretsError, apply, load_spec

SPEC = {
    "api": {
        "CAI_SESSION_SECRET": {"generate": "hex32"},
        "CAI_LOCAL_ENVELOPE_KEY": {"generate": "base64-32"},
        "OPENAI_API_KEY": {"provide": "required"},
        "ANTHROPIC_API_KEY": {"provide": "optional"},
    },
    "mcp-meta": {"CAI_META_MCP_STORE_KEY": {"generate": "fernet"}, "CAI_META_APP_ID": {"provide": "optional"}},
}


class FakeRailway:
    def __init__(self, existing: dict[str, dict[str, str]], list_shape: str = "dict"):
        self.existing = existing
        self.list_shape = list_shape
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args: list[str], stdin: str | None) -> str:
        self.calls.append((args, stdin))
        if args[:2] == ["variable", "list"]:
            values = self.existing.get(args[args.index("--service") + 1], {})
            if self.list_shape == "list":
                return json.dumps([{"name": key, "value": value} for key, value in values.items()])
            return json.dumps(values)
        if args[:2] == ["variable", "set"]:
            self.existing.setdefault(args[3], {})[args[4]] = stdin
        return ""

    def sets(self) -> dict[tuple[str, str], str]:
        return {(args[3], args[4]): stdin for args, stdin in self.calls if args[:2] == ["variable", "set"]}


def prompts(*answers: str):
    queue = list(answers)
    asked: list[str] = []

    def prompt(label: str) -> str:
        asked.append(label)
        return queue.pop(0)
    prompt.asked = asked
    return prompt


def test_sets_only_missing_values_through_stdin():
    railway = FakeRailway({"api": {"CAI_SESSION_SECRET": "giữ"}, "mcp-meta": {}}, list_shape="list")
    prompt = prompts("", "sk-test-value", "", "")
    report = apply(SPEC, railway, prompt)

    sets = railway.sets()
    assert ("api", "CAI_SESSION_SECRET") not in sets
    assert sets[("api", "OPENAI_API_KEY")] == "sk-test-value"
    assert len(base64.b64decode(sets[("api", "CAI_LOCAL_ENVELOPE_KEY")], validate=True)) == 32
    Fernet(sets[("mcp-meta", "CAI_META_MCP_STORE_KEY")].encode())
    for args, stdin in railway.calls:
        if stdin is not None:
            assert stdin not in args and "--stdin" in args and "--skip-deploys" in args
    assert report.kept == {"api": ["CAI_SESSION_SECRET"]}
    assert report.skipped == {"api": ["ANTHROPIC_API_KEY"], "mcp-meta": ["CAI_META_APP_ID"]}
    # Bắt buộc: trống thì hỏi lại; tùy chọn: Enter là bỏ qua.
    assert [label.split(" ")[2].rstrip(":") for label in prompt.asked] == ["OPENAI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                                                              "CAI_META_APP_ID"]


def test_rotate_regenerates_but_refuses_data_keys():
    railway = FakeRailway({"api": {"CAI_SESSION_SECRET": "cũ", "CAI_LOCAL_ENVELOPE_KEY": "k", "OPENAI_API_KEY": "o",
                                   "ANTHROPIC_API_KEY": "a"}})
    apply(SPEC, railway, prompts(), services=["api"], rotate=frozenset({"CAI_SESSION_SECRET"}))
    assert len(railway.sets()[("api", "CAI_SESSION_SECRET")]) == 64

    for name in ("CAI_LOCAL_ENVELOPE_KEY", "CAI_META_MCP_STORE_KEY"):
        with pytest.raises(SecretsError, match="không xoay vòng"):
            apply(SPEC, FakeRailway({}), prompts(), rotate=frozenset({name}))
    with pytest.raises(SecretsError, match="không có trong secrets.json"):
        apply(SPEC, FakeRailway({}), prompts(), services=["worker"])


def test_main_prints_names_never_values(monkeypatch, capsys):
    railway = FakeRailway({})
    monkeypatch.setattr(railway_secrets, "railway_runner", lambda _binary: railway)
    monkeypatch.setattr(railway_secrets, "load_spec", lambda: SPEC)
    monkeypatch.setattr(railway_secrets.getpass, "getpass", prompts("sk-super-secret", "", ""))
    assert railway_secrets.main(["--redeploy"]) == 0
    out = capsys.readouterr()
    values = [value for value in railway.sets().values()]
    assert values and not any(value in out.out + out.err for value in values)
    assert "OPENAI_API_KEY" in out.out
    redeployed = [args[2] for args, _ in railway.calls if args[0] == "redeploy"]
    assert redeployed == list(REDEPLOY_ORDER)


def test_repo_secrets_file_is_valid_and_every_owner_is_redeployed():
    spec = load_spec()
    assert set(spec) <= set(REDEPLOY_ORDER)
    assert spec["api"]["OPENROUTER_API_KEY"]["provide"] == "required"
    assert spec["api"]["OPENAI_API_KEY"]["provide"] == "optional"
    assert all(railway_secrets.is_data_key(name) for name in ("CAI_GOOGLE_MCP_STORE_KEY", "CAI_LOCAL_ENVELOPE_KEY"))


def test_spec_rejects_unknown_generator(tmp_path):
    path = tmp_path / "secrets.json"
    path.write_text(json.dumps({"api": {"X": {"generate": "hex8"}}}), encoding="utf-8")
    with pytest.raises(SecretsError, match="generate"):
        load_spec(path)
