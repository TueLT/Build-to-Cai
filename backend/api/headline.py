"""Đọc citation fixture qua quyền hiện hành, không phục vụ file tùy ý."""
import os
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from api.deps import get_services
from api.dev_identity import verified_user_id
from governance.auth.actions import Action, ResourceType
from integrations.headlines import HEADLINE_SOURCE, load_headline
from task_services.platform import Conflict

router = APIRouter(prefix='/api/v1/demo', tags=['demo-sources'])


class HeadlineView(BaseModel):
    title: str
    body: str
    synthetic: bool
    source_id: str
    version: str
    content_hash: str


@router.get('/headline', response_model=HeadlineView, operation_id='get_headline_fixture')
def get_headline_fixture(caller: Annotated[str, Depends(verified_user_id)],
                        services: Annotated[Any, Depends(get_services)], expected_hash: str | None = None):
    services.authorize(services.viewer(caller), Action.SOURCE_READ, ResourceType.SOURCE, HEADLINE_SOURCE)
    directory = Path(os.environ.get('CAI_CONFIG_DIR', Path(__file__).resolve().parents[2] / 'configs'))
    data, source = load_headline(directory / 'fixtures/headline.json')
    if expected_hash and expected_hash != source.content_hash:
        raise Conflict('Nguồn fixture đã đổi phiên bản; không trình bày bản mới như citation cũ.')
    return HeadlineView(**{key: data[key] for key in ('title','body','synthetic','source_id','version')},
                        content_hash=source.content_hash)
