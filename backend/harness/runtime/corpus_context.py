"""Context Builder cho `retrieve_evidence` của org dùng Template (ADR 010 §12).

Thêm vào context danh sách corpus mà agent được bind **và** được phép trong run này, kèm mô tả
từ Template ("tool definition"). Corpus không được phép không bao giờ được liệt kê. Đây là dữ
liệu tham khảo cho model chọn `corpus_refs`; router vẫn kiểm lại quyền lúc truy xuất.
"""

from collections.abc import Callable

from harness.runtime.types import CorpusOption, ModelContext

CorpusOptions = Callable[[str, str], list[CorpusOption]]  # (agent_id, scope_ref) → corpus


class CorpusContextModel:
    def __init__(self, model, options: CorpusOptions) -> None:
        self.model = model
        self._options = options

    def decide(self, context: ModelContext):
        corpora = self._options(context.agent_id, context.scope_ref)
        return self.model.decide(context.model_copy(update={"corpora": corpora}) if corpora else context)
