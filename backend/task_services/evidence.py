"""Nội dung effect đã duyệt và nội dung nguồn theo quyền hiện hành.

Không nhận đường dẫn từ caller: source_id chỉ tra trong source registry dựng từ binding của
Template version hiện hành (Spec 009 §6); org chưa có Template fail closed. Reference trên report
được resolve từ tool result bền, không tin locator do model khai.

Lần chạy code trong sandbox (Spec 024, `sandbox:<call_id>`) dựng lại từ `sandbox_executions` (code + output đã audit).

File người dùng tải lên hội thoại (Spec 026, `file:<file_id>`): quyền = đọc được hội thoại chứa file (file chưa xóa);
`expected_hash` = sha256 của file; body là mô tả file + đầu nội dung văn bản, `rows` là vài dòng đầu của bảng.

Evidence tool connector (Spec 012, `mcp:<tool_id>:<call_id>`) không đọc lại server: viewer trả đúng
đoạn kết quả đã lưu trong kết quả assignment của run (dữ liệu không tin cậy, đã cắt theo trần), khi
tool vẫn được bind trong Template hiện hành và hash khớp citation. Quyền là `source.read` trên nguồn
của tool, như mọi nguồn Template: ai được đọc nguồn tool thì cũng tự gọi được cùng tool đó.
"""
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError
from sqlalchemy import and_, select

from domain.canonical import content_digest
from domain.sources import (
    parse_computer_source_id,
    parse_file_source_id,
    parse_mcp_source_id,
    parse_sandbox_source_id,
)
from domain.uploads import describe_for_model
from governance.auth.actions import Action, ResourceType
from harness.runtime.types import EffectPayload, SourceRef
from integrations.file_source import FileSourceError, SourceChanged
from integrations.google_drive import drive_loader_from_env
from integrations.source_registry import TemplateSources, UnknownSource
from knowledge.documents import SourceUnavailable
from persistence.effect import effect_payload_of
from persistence.run_configs import MissingRunConfiguration, load_snapshot
from persistence.schema import assignments, effects, proposals, receipts, runs
from task_services.platform import Conflict, NotFound
from template.effects import pinned_template, template_version
from template.errors import TemplateNotConfigured
from template.model import Template
from template.repository import current_pin

MAX_LINEAGE_RUNS = 256


def required_source_ids(payload: EffectPayload) -> set[str]:
    return set(payload.source_refs).union(*(set(item.source_refs) for item in [*payload.observations, *payload.hypotheses]))


def source_refs_from_result(result: dict[str, Any] | None) -> list[SourceRef]:
    """Chỉ port results có schema xác định; không duyệt mọi dict/source_id do model viết."""
    result = result or {}
    refs = [ref for metrics in result.get('metrics_results', []) for ref in metrics.get('source_refs', [])]
    refs += [evidence['source_ref'] for knowledge in result.get('knowledge_results', [])
             for evidence in knowledge.get('evidence', [])]
    refs += [evidence['source_ref'] for tool in result.get('tool_results', [])
             for evidence in tool.get('evidence', [])]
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


def default_sources(template: Template, *, engine=None, corpus_pins: dict[str, str] | None = None) -> TemplateSources:
    # Viewer chỉ đọc nguồn theo binding; không cần embedder (không truy xuất indexed). Engine để đọc snapshot corpus
    # Drive (Spec 032); `corpus_pins` = snapshot run đã ghim (lineage), None = snapshot theo hash/hiện hành.
    return TemplateSources(template, engine=engine, drive_loader=drive_loader_from_env(), corpus_pins=corpus_pins)


class EvidenceServices:
    def __init__(self, services, *, sources_for: Callable[..., TemplateSources] | None = None):
        self.services = services
        self.sources_for = sources_for or (lambda template, **kwargs: default_sources(
            template, engine=services.engine, **kwargs))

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
                    if item.child_run_id is not None:  # human task không có child run
                        pending.append(item.child_run_id)
            # Corpus full_context agent đề xuất tự nạp đầu run không nằm trong assignment con;
            # tái lập từ Template version run đã pin (chỉ nguồn nằm trong Template).
            try:
                template = pinned_template(conn, binding['run_id'])
            except MissingRunConfiguration:
                template = None  # không biết version đã pin: không tái lập lineage (fail closed)
            if template is not None:
                agent_id = conn.execute(select(runs.c.agent_id).where(
                    runs.c.org_id == context.org_id, runs.c.run_id == binding['run_id'])).scalar_one()
                pins = load_snapshot(conn, binding['run_id']).corpus_snapshots
                source_refs.extend(self.sources_for(template, corpus_pins=pins).context_refs(agent_id))
            resolved = resolve_payload_sources(payload, source_refs)
        return {'task': task, 'canonical_payload': payload.model_dump(mode='json'), 'source_refs': resolved,
                'proposal_id': binding['proposal_id'], 'proposal_revision': binding['revision']}

    def source(self, caller: str, source_id: str, expected_hash: str) -> dict[str, Any]:
        viewer = self.services.viewer(caller)
        self.services.authorize(viewer, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        file_id = parse_file_source_id(source_id)
        if file_id is not None:
            return self._file_source(viewer.org_id, file_id, expected_hash)
        with self.services.engine.connect() as conn:
            pin = current_pin(conn, viewer.org_id)
            if pin is None:
                raise TemplateNotConfigured(viewer.org_id)
            template = template_version(conn, viewer.org_id, pin.version)
            mcp = parse_mcp_source_id(source_id)
            if mcp is not None:
                return self._tool_result_source(conn, viewer.org_id, template, source_id, mcp, expected_hash)
        computer = parse_computer_source_id(source_id)
        if computer is not None:
            # Trang/màn hình agent đã đọc trên máy tính của nó (Spec 170 §7): nội dung đã trả model, lưu cùng trace.
            from task_services.computer import ComputerServices

            return ComputerServices(self.services).source(viewer, source_id, computer, expected_hash)
        sandbox_call = parse_sandbox_source_id(source_id)
        if sandbox_call is not None:
            # Lần chạy code trong sandbox (Spec 024 §4): dựng lại từ bản ghi đã audit, kiểm cả nguồn của file đầu vào.
            from task_services.sandbox import SandboxServices

            return SandboxServices(self.services).source(viewer, sandbox_call, expected_hash)
        try:
            return self.sources_for(template).read_source(source_id, expected_hash)
        except UnknownSource as exc:
            raise NotFound('Không có nguồn này trong binding của Template.') from exc
        except SourceChanged as exc:
            raise Conflict('Nguồn đã đổi phiên bản; không trình bày dữ liệu mới như citation cũ.') from exc
        except SourceUnavailable as exc:
            raise NotFound('Nguồn chưa sẵn sàng.') from exc
        except FileSourceError as exc:
            raise Conflict(f'Nguồn không trình bày được: {exc}') from exc

    # Đầu nội dung văn bản trình bày trong source viewer (bản đầy đủ tải về qua `GET /files/{file_id}/content`).
    FILE_PREVIEW_CHARS = 8000

    def _file_source(self, org_id: str, file_id: str, expected_hash: str) -> dict[str, Any]:
        from harness.runtime.attachments import attachment_evidence
        from persistence.conversation_files import PgConversationFiles

        files = PgConversationFiles(self.services.engine)
        row = files.get(org_id, file_id)
        if row is None:
            raise NotFound(file_id)
        if row['sha256'] != expected_hash:
            raise Conflict('Nguồn đã đổi phiên bản; không trình bày dữ liệu mới như citation cũ.')
        meta = row.get('table_meta') or {}
        body = describe_for_model(row['name'], row['mime_type'], row['size_bytes'], meta or None, row.get('text_meta'))
        rows: list[dict[str, Any]] = []
        if row['kind'] == 'text':
            text = files.text(org_id, file_id)  # Spec 169: PDF/DOCX trình bày phần chữ đã rút
            body = f"{body}\n\n{text[:self.FILE_PREVIEW_CHARS]}" if text else body
        elif row['kind'] == 'table':
            columns = meta.get('columns') or []
            rows = [{(columns[index] if index < len(columns) else f'col_{index + 1}'): value
                     for index, value in enumerate(item)} for item in meta.get('preview') or []]
        evidence = attachment_evidence(row)
        return {'source_ref': evidence.source_ref.model_dump(mode='json'), 'kind': 'file', 'title': row['name'],
                'body': body, 'rows': rows, 'passage_locator': None}

    @staticmethod
    def _tool_result_source(conn, org_id: str, template: Template, source_id: str, parsed: tuple[str, str],
                            expected_hash: str) -> dict[str, Any]:
        tool_id, call_id = parsed
        binding = next((tool for tool in template.tools if tool.tool_id == tool_id and tool.connector), None)
        if binding is None:
            raise NotFound('Không có nguồn này trong binding của Template.')
        row = conn.execute(select(assignments.c.result).where(
            assignments.c.org_id == org_id,
            assignments.c.result.contains({'tool_results': [{'call_id': call_id}]}),
        ).limit(1)).scalar_one_or_none()
        evidence = next((item for result in (row or {}).get('tool_results', []) if result.get('call_id') == call_id
                         for item in result.get('evidence', []) if item['source_ref']['source_id'] == source_id), None)
        if evidence is None:
            raise NotFound('Không tìm thấy kết quả tool đã lưu cho citation này.')
        if evidence['source_ref']['content_hash'] != expected_hash:
            raise Conflict('Nguồn đã đổi phiên bản; không trình bày dữ liệu mới như citation cũ.')
        return {'source_ref': SourceRef.model_validate(evidence['source_ref']).model_dump(mode='json'), 'kind': 'tool',
                'title': binding.description or tool_id, 'body': evidence['excerpt'], 'rows': [],
                'passage_locator': evidence.get('passage_locator')}
