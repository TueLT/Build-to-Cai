"""Nội dung effect đã duyệt và nguồn fixture theo quyền hiện hành.

Không nhận đường dẫn từ caller; source_id chỉ lookup trong hai file fixture cố định.
Reference trên report được resolve từ tool result bền, không tin locator do model khai.
"""
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import and_, select

from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from harness.runtime.types import EffectPayload, SourceRef
from integrations.fixtures import _source_ref
from persistence.effect import effect_payload_of
from persistence.schema import assignments, effects, proposals, receipts
from task_services.platform import Conflict, NotFound

MAX_FIXTURE_BYTES = 2_000_000
MAX_SOURCE_ROWS = 2_000
MAX_LINEAGE_RUNS = 256


def required_source_ids(payload: EffectPayload) -> set[str]:
    return set(payload.source_refs).union(*(set(item.source_refs) for item in [*payload.observations, *payload.hypotheses]))


def source_refs_from_result(result: dict[str, Any] | None) -> list[SourceRef]:
    """Chỉ port results có schema xác định; không duyệt mọi dict/source_id do model viết."""
    result = result or {}
    refs = [ref for metrics in result.get('metrics_results', []) for ref in metrics.get('source_refs', [])]
    refs += [evidence['source_ref'] for knowledge in result.get('knowledge_results', [])
             for evidence in knowledge.get('evidence', [])]
    return [SourceRef.model_validate(ref) for ref in refs]


def resolve_payload_sources(payload: EffectPayload, refs: list[SourceRef]) -> list[dict[str, Any]]:
    resolved = []
    for source_id in sorted(required_source_ids(payload)):
        candidates = { (ref.source_version, ref.content_hash): ref for ref in refs if ref.source_id == source_id }
        if not candidates:
            raise Conflict('Nội dung bàn giao thiếu lineage nguồn đã sử dụng.')
        if len(candidates) != 1:
            raise Conflict('Nguồn có nhiều phiên bản; chưa thể xác định citation của bản bàn giao.')
        resolved.append(next(iter(candidates.values())).model_dump(mode='json'))
    return resolved


class EvidenceServices:
    def __init__(self, services, *, fixture_dir: Path):
        self.services = services
        self.fixture_dir = fixture_dir

    def task_detail(self, caller: str, task_id: str) -> dict[str, Any]:
        task = self.services.get_task(caller, task_id=task_id)
        context = self.services.viewer(caller)
        with self.services.engine.connect() as conn:
            binding = conn.execute(select(proposals.c.payload, proposals.c.proposal_id,
                proposals.c.revision, proposals.c.run_id, proposals.c.status.label('proposal_status'),
                proposals.c.recipient_ref, effects.c.status.label('effect_status'), effects.c.payload_digest)
                .select_from(receipts.join(effects, and_(receipts.c.effect_key == effects.c.effect_key,
                    receipts.c.org_id == effects.c.org_id)).join(proposals, and_(
                    proposals.c.org_id == effects.c.org_id, proposals.c.proposal_id == effects.c.proposal_id,
                    proposals.c.revision == effects.c.proposal_revision)))
                .where(receipts.c.org_id == context.org_id, receipts.c.task_id == task_id)).mappings().one_or_none()
            if binding is None:
                if effect_payload_of(task.get('result_payload')):
                    raise Conflict('Task thiếu receipt bàn giao đã duyệt.')
                return {'task': task, 'canonical_payload': None, 'source_refs': [], 'proposal_id': None, 'proposal_revision': None}
            try:
                payload = EffectPayload.model_validate(binding['payload'])
            except ValidationError as exc:
                # Row tạo trước Spec 009 §5 có payload dạng cũ; không hiển thị lệch bản đã duyệt.
                raise Conflict('Nội dung task không khớp bản bàn giao đã duyệt.') from exc
            if (binding['proposal_status'] != 'approved' or binding['effect_status'] != 'succeeded'
                or binding['recipient_ref'] != task['assignee_ref']
                or content_digest(payload.model_dump(mode='json')) != binding['payload_digest']
                or effect_payload_of(task.get('result_payload')) != binding['payload']):
                raise Conflict('Nội dung task không khớp bản bàn giao đã duyệt.')
            # Gate trước trả cả title/summary/claim. Source grant không đến từ quyền task.read.
            for source_id in required_source_ids(payload):
                self.services.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
            pending, visited, source_refs = [binding['run_id']], set(), []
            while pending:
                current = pending.pop()
                if current in visited:
                    continue
                visited.add(current)
                if len(visited) > MAX_LINEAGE_RUNS:
                    raise Conflict('Lineage vượt giới hạn truy xuất của bản demo.')
                for item in conn.execute(select(assignments.c.child_run_id, assignments.c.result).where(
                    assignments.c.org_id == context.org_id, assignments.c.parent_run_id == current)):
                    source_refs.extend(source_refs_from_result(item.result))
                    pending.append(item.child_run_id)
            resolved = resolve_payload_sources(payload, source_refs)
        return {'task': task, 'canonical_payload': payload.model_dump(mode='json'), 'source_refs': resolved,
                'proposal_id': binding['proposal_id'], 'proposal_revision': binding['revision']}

    def source(self, caller: str, source_id: str, expected_hash: str) -> dict[str, Any]:
        self.services.authorize(self.services.viewer(caller), Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        return read_fixture_source(self.fixture_dir, source_id, expected_hash)


def _read_known_file(directory: Path, filename: str) -> dict[str, Any]:
    path = directory / filename  # filename chỉ từ literal phía dưới, không từ API.
    try:
        with path.open('rb') as stream:
            raw = stream.read(MAX_FIXTURE_BYTES + 1)
        if len(raw) > MAX_FIXTURE_BYTES:
            raise Conflict('Nguồn fixture vượt giới hạn xem trước.')
        return json.loads(raw.decode('utf-8-sig'))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise NotFound('Nguồn fixture chưa sẵn sàng.') from exc


def read_fixture_source(directory: Path, source_id: str, expected_hash: str) -> dict[str, Any]:
    metrics = _read_known_file(directory, 'metrics.json')
    if metrics['source_id'] == source_id:
        ref = _source_ref(source_id, metrics['rows'], version=metrics['version'])
        if ref.content_hash != expected_hash:
            raise Conflict('Nguồn đã đổi phiên bản; không trình bày dữ liệu mới như citation cũ.')
        if len(metrics['rows']) > MAX_SOURCE_ROWS:
            raise Conflict('Nguồn vượt giới hạn số dòng xem trước của bản demo.')
        return {'source_ref': ref.model_dump(mode='json'), 'kind': 'metrics', 'title': source_id,
                'body': 'Dữ liệu mô phỏng. Đây là bảng nguồn; không phải kết luận hoặc chỉ số đã được phê duyệt.',
                'rows': metrics['rows'], 'passage_locator': None}
    knowledge = _read_known_file(directory, 'knowledge.json')
    for document in knowledge['documents']:
        if document['document_id'] != source_id:
            continue
        ref = _source_ref(source_id, document, version=knowledge['version'])
        if ref.content_hash != expected_hash:
            raise Conflict('Nguồn đã đổi phiên bản; không trình bày dữ liệu mới như citation cũ.')
        return {'source_ref': ref.model_dump(mode='json'), 'kind': 'knowledge', 'title': document['title'],
                'body': document['text'], 'rows': [], 'passage_locator': document.get('locator', 'toàn văn')}
    raise NotFound('Không có source fixture này trong danh mục được phục vụ.')
