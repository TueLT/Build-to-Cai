"""Spec 063 §3 (C1, C3) trên PostgreSQL thật, dữ liệu tổng hợp.

- C1: seed Template có skill dạng thư mục → byte `scripts/`/`assets/` vào kho blob của org + dòng `template_blobs` theo
  version; GC blob giữ blob mà version nào đó tham chiếu (run pin version cũ vẫn cần), xóa blob mồ côi; export từ DB ghi
  lại đúng byte; màn Template: xem file (route mới), sửa `references/…` = version mới, không đổi được scripts/assets.
- C3: file agent (cả agent con) lưu bằng `files_save` trong một yêu cầu thành thẻ dưới câu trả lời cuối của yêu cầu đó.
"""

import hashlib
import shutil
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from persistence.blobs import BlobGarbageCollector, default_blob_store
from persistence.schema import template_blobs
from task_services.files import saved_file_cards
from task_services.platform import PlatformServices
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_PEOPLE, FIXTURE_TEMPLATES
from test_conversation_files_store import call, make, seed_conversation, seed_run
from test_effect_routing import seed_template
from test_template_platform import CONFIG, MANAGER, ORG

ADMIN = "user-sample-admin"
SKILL = "stock-review"
SCRIPT = b"def helper():\n    return 42\n"
ASSET = b"\x89PNG\r\n\x1a\nbinary"
V1 = "/api/v1/admin/template-config"


def folder_template(tmp_path):
    directory = tmp_path / "_sample"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample", directory)
    skill = directory / "skills" / SKILL
    (skill / "scripts").mkdir()
    (skill / "scripts" / "helper.py").write_bytes(SCRIPT)
    (skill / "assets").mkdir()
    (skill / "assets" / "logo.png").write_bytes(ASSET + uuid.uuid4().bytes)  # digest riêng mỗi lần chạy
    (skill / "references").mkdir()
    (skill / "references" / "guide.md").write_bytes("# Hướng dẫn\n".encode())
    return load_template_dir(directory)


@pytest.fixture
def seeded(engine, tmp_path, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    template = folder_template(tmp_path)
    profiles = bind_people(load_people_file(FIXTURE_PEOPLE), template)
    version = TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=True).version
    yield template, version
    seed_template(engine, "_sample", ORG)


def test_seed_stores_skill_blobs_and_gc_keeps_them(engine, seeded, tmp_path):
    template, version = seeded
    store = default_blob_store()
    digests = template.skill_blob_digests()
    assert len(digests) == 2 and all(store.exists(ORG, digest) for digest in digests)
    with engine.connect() as conn:
        rows = set(conn.execute(select(template_blobs.c.digest).where(
            template_blobs.c.org_id == ORG, template_blobs.c.template_version == version)).scalars())
    assert rows == digests
    orphan = store.put(ORG, b"mo coi " + uuid.uuid4().bytes)
    later = datetime.now(UTC) + timedelta(hours=2)
    gc = BlobGarbageCollector(engine, store)
    gc.run_once(later)
    assert not store.exists(ORG, orphan)
    assert all(store.exists(ORG, digest) for digest in digests)  # version đã ghi vẫn tham chiếu
    # Version mới hơn bỏ skill file → version cũ (run đã pin) vẫn giữ blob sống.
    seed_template(engine, "_sample", ORG)
    gc.run_once(later)
    assert all(store.exists(ORG, digest) for digest in digests)


def test_export_from_db_writes_skill_files_back_byte_identical(engine, seeded, tmp_path):
    template, _ = seeded
    out = tmp_path / "export"
    TemplateStore(engine).export(ORG, out)
    skill = out / "skills" / SKILL
    assert (skill / "scripts" / "helper.py").read_bytes() == SCRIPT
    assert (skill / "assets" / "logo.png").read_bytes() == template.skill_blob(
        next(item.sha256 for s in template.skills for item in s.files if item.path == "assets/logo.png"))
    assert (skill / "references" / "guide.md").read_bytes() == "# Hướng dẫn\n".encode()
    reloaded = load_template_dir(out)
    assert reloaded.skills == template.skills


def test_admin_views_skill_files_edits_references_but_not_scripts(engine, seeded):
    _, version = seeded
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))

    def headers(user):
        return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}

    with TestClient(app) as client:
        script = client.get(f"{V1}/skill-file", params={"skill_id": SKILL, "path": "scripts/helper.py"},
                            headers=headers(ADMIN))
        assert script.status_code == 200, script.text
        assert script.json()["text"] == SCRIPT.decode() and script.json()["size"] == len(SCRIPT)
        binary = client.get(f"{V1}/skill-file", params={"skill_id": SKILL, "path": "assets/logo.png"},
                            headers=headers(ADMIN)).json()
        assert binary["text"] is None
        assert client.get(f"{V1}/skill-file", params={"skill_id": SKILL, "path": "scripts/helper.py"},
                          headers=headers(MANAGER)).status_code == 403
        assert client.get(f"{V1}/skill-file", params={"skill_id": SKILL, "path": "scripts/none.py"},
                          headers=headers(ADMIN)).status_code == 404
        current = client.get(V1, headers=headers(ADMIN)).json()
        skills = current["content"]["skills"]
        skill = next(item for item in skills if item["skill_id"] == SKILL)
        assert skill["references"] == {"references/guide.md": "# Hướng dẫn\n"} and len(skill["files"]) == 2
        # Sửa file text của skill → version mới, file blob giữ nguyên (blob đã có trong kho).
        skill["references"]["references/guide.md"] = "# Hướng dẫn (sửa)\n"
        saved = client.put(V1, json={"expected_template_version": current["template_version"], "skills": skills},
                           headers=headers(ADMIN))
        assert saved.status_code == 200, saved.text
        new_version = saved.json()["template_version"]
        with engine.connect() as conn:
            assert set(conn.execute(select(template_blobs.c.digest).where(
                template_blobs.c.org_id == ORG, template_blobs.c.template_version == new_version)).scalars()) == {
                item["sha256"] for item in skill["files"]}
        # Đổi manifest scripts/assets ở màn Template bị từ chối (đổi bằng seed lại).
        skill["files"][0] = {**skill["files"][0], "size": skill["files"][0]["size"] + 1}
        locked = client.put(V1, json={"expected_template_version": new_version, "skills": skills},
                            headers=headers(ADMIN))
        assert locked.status_code == 422 and locked.json()["code"] == "skill_files_locked", locked.text


def test_files_saved_in_a_request_become_cards_under_its_final_answer(engine):
    seeded_conv = seed_conversation(engine)
    root = seed_run(engine, seeded_conv)
    child = seed_run(engine, seeded_conv, agent="worker", parent=root)
    other_root = seed_run(engine, seeded_conv)
    tool, _, files = make(engine)
    assert call(tool, root, "write", name="tong-hop.md", content="# Tổng hợp\n").status == "ok"
    assert call(tool, child, "write", agent="worker", name="bao-cao.csv", content="a,b\n1,2\n").status == "ok"
    assert call(tool, other_root, "write", name="khac.md", content="x").status == "ok"
    rows = [{"run_id": root, "message_id": f"msg:{root}:final", "attachments": []},
            {"run_id": root, "message_id": f"msg:{root}:proposal:p:1", "attachments": []},
            {"run_id": other_root, "message_id": f"msg:{other_root}:final", "attachments": [],
             "files_withheld": True}]
    saved_file_cards(engine, seeded_conv["org"], rows)
    assert [card["name"] for card in rows[0]["attachments"]] == ["tong-hop.md", "bao-cao.csv"]
    assert all(card["size_bytes"] > 0 and not card["deleted"] for card in rows[0]["attachments"])
    assert rows[1]["attachments"] == []  # chỉ câu trả lời cuối
    assert rows[2]["attachments"] == []  # tin bị ẩn vì mất quyền nguồn: không có thẻ
    # Gọi lại không nhân đôi thẻ.
    saved_file_cards(engine, seeded_conv["org"], rows)
    assert len(rows[0]["attachments"]) == 2
