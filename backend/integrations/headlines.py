"""Headline fixture có citation; không giả crawler hoặc gán tin mô phỏng cho báo thật."""
import hashlib
import json
from pathlib import Path

from sqlalchemy import select

from governance.auth.actions import Action, ResourceType
from harness.runtime.types import FailureOutcome, FinalOutcome, SourceRef
from persistence.schema import routine_occurrences, runs
from task_services.platform import Denied

HEADLINE_SOURCE = 'fixture-headline-monitor'


def load_headline(path: Path) -> tuple[dict, SourceRef]:
    raw = path.read_bytes()
    content = json.loads(raw)
    if content.get('synthetic') is not True or content.get('source_id') != HEADLINE_SOURCE:
        raise ValueError('Headline demo phải là fixture có source_id đúng và synthetic=true')
    for field in ('title', 'body', 'version'):
        if not isinstance(content.get(field), str) or not content[field].strip():
            raise ValueError(f'Headline thiếu {field}')
    source = SourceRef(source_id=HEADLINE_SOURCE, connection_ref='connection-fixture-local',
        provider='fixture', locator='/api/v1/demo/headline', source_version=content['version'],
        content_hash=hashlib.sha256(raw).hexdigest(), citation_ref=HEADLINE_SOURCE,
        synthetic=True, access_ref=HEADLINE_SOURCE)
    return content, source


class RoutineHeadlineModel:
    """Routine được nhận diện bằng occurrence bền, không bằng chuỗi prompt do user khai."""
    def __init__(self, delegate, services, fixture_path: Path, headline_agent_ids: set[str]):
        self.delegate, self.services = delegate, services
        self.fixture_path, self.headline_agent_ids = fixture_path, headline_agent_ids

    def decide(self, context):
        if context.agent_id not in self.headline_agent_ids or context.phase != 'plan':
            return self.delegate.decide(context)
        with self.services.engine.connect() as conn:
            row = conn.execute(select(runs.c.org_id).join(routine_occurrences,
                (routine_occurrences.c.request_id == runs.c.request_id) &
                (routine_occurrences.c.org_id == runs.c.org_id)).where(
                    runs.c.run_id == context.run_id)).first()
        if row is None:
            return self.delegate.decide(context)
        execution = self.services.resolver.resolve_run_context(row.org_id, context.run_id)
        try:
            if execution is None:
                raise Denied('run_context_missing')
            self.services.authorize(execution, Action.SOURCE_READ, ResourceType.SOURCE, HEADLINE_SOURCE)
        except Denied:
            return FailureOutcome(code='headline_access_denied', message='Không có quyền đọc headline fixture.')
        data, source = load_headline(self.fixture_path)
        return FinalOutcome(summary=f"[Mô phỏng] {data['title']}\n{data['body']}", source_refs=[source])
