"""Đọc task payload/evidence được phép, không nhận file path hoặc proxy URL tùy ý."""
import os
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from api.deps import get_services
from api.dev_identity import verified_user_id
from api.mappers import task_view
from api.schemas.common import ContractModel, ErrorBody, OpaqueId
from api.schemas.views import SourceRef, TaskView
from harness.runtime.types import HandoffPayload
from task_services.evidence import EvidenceServices

router = APIRouter(prefix='/api/v1', tags=['evidence'])
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
READ_ERRORS = {code: {'model': ErrorBody} for code in (401, 403, 404, 409, 503)}


class TaskDetailView(ContractModel):
    task: TaskView
    canonical_payload: HandoffPayload | None
    source_refs: list[SourceRef]
    proposal_id: str | None
    proposal_revision: int | None


class SourceContentView(ContractModel):
    source_ref: SourceRef
    kind: Literal['metrics', 'knowledge']
    title: str
    body: str
    rows: list[dict[str, Any]]
    passage_locator: str | None


def evidence_service(services):
    directory = Path(os.environ.get('CAI_CONFIG_DIR', Path(__file__).resolve().parents[2] / 'configs'))
    return EvidenceServices(services, fixture_dir=directory / 'fixtures')


@router.get('/tasks/{task_id}/detail', response_model=TaskDetailView, responses=READ_ERRORS, operation_id='get_task_detail')
def get_task_detail(task_id: OpaqueId, caller: Caller, services: Services):
    data = evidence_service(services).task_detail(caller, task_id)
    return TaskDetailView(**{**data, 'task': task_view(data['task'])})


@router.get('/sources/{source_id}', response_model=SourceContentView, responses=READ_ERRORS, operation_id='get_source_content')
def get_source_content(source_id: OpaqueId, caller: Caller, services: Services,
                       expected_hash: Annotated[str, Query(min_length=1)]):
    return evidence_service(services).source(caller, source_id, expected_hash)
