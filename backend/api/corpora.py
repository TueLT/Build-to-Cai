"""Route quản trị corpus `/api/v1/corpora` (Spec 032 §1): trạng thái nạp và làm mới corpus nguồn Drive của org.

Mọi route cần `connector.manage` trên org của người gọi (qua `PlatformServices.authorize`, có audit) trước khi đọc
Template.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.corpora import CorpusListView, CorpusRefreshReceipt
from task_services.corpora import CorpusServices

router = APIRouter(prefix="/api/v1/corpora", tags=["corpora"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
CorpusId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}


@router.get("", response_model=CorpusListView, responses=ERRORS)
def list_corpora(caller: Caller, services: Services) -> CorpusListView:
    """Corpus của Template hiện hành kèm trạng thái nạp (Drive: `pending`/`ready`, snapshot, lỗi gần nhất)."""
    return CorpusListView.model_validate(CorpusServices(services).listing(caller))


@router.post("/{corpus_id}/refresh", response_model=CorpusRefreshReceipt, responses=ERRORS)
def refresh_corpus(corpus_id: CorpusId, caller: Caller, services: Services) -> CorpusRefreshReceipt:
    """Nạp lại corpus Drive qua kết nối Google của org thành snapshot mới; run mới thấy bản mới, run cũ giữ bản đã
    ghim. Nguồn chưa đọc được → `ok: false` + mã (không đổi trạng thái)."""
    return CorpusRefreshReceipt.model_validate(CorpusServices(services).refresh(caller, corpus_id))
