"""Câu hỏi trắc nghiệm trên thẻ câu hỏi của agent (Spec 086).

`ask_requester` / `ask_member` nhận thêm `choices`: 1–4 câu, mỗi câu 2–4 phương án (nhãn + mô tả, tối đa một phương án
đề xuất), chọn một hoặc nhiều. Platform luôn thêm phương án "Khác: …" có ô nhập chữ, nên model không tự viết phương án
"Khác"/"Other".

- `parse_choices`: kiểm `choices` model gửi (giới hạn, nhãn trùng, nhãn dành riêng); sai → `ValueError` (lượt sửa).
- `check_answers`: kiểm `choice_answers` của reply theo đúng câu đã hỏi; sai → `InvalidChoiceAnswer` (API 422
  `invalid_choice_answer`).
- `answer_text`: chữ của tin trả lời (người đọc trong hội thoại): mỗi câu một dòng `<header>: <nhãn>[, <nhãn>]`
  (chữ thường: tin của người hiện không qua Markdown).
- `model_answer_text` / `render_choices_text`: bản cho history của model (câu hỏi đầy đủ, phương án đánh số), để câu trả
  lời gõ tay như "1, 3" vẫn có ngữ cảnh.

Module thuần (không DB, không harness) để harness, persistence và service cùng dùng.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

MAX_QUESTIONS = 4
MIN_OPTIONS = 2
MAX_OPTIONS = 4
HEADER_MAX_CHARS = 16
QUESTION_MAX_CHARS = 300
LABEL_MAX_CHARS = 40
DESCRIPTION_MAX_CHARS = 120
OTHER_TEXT_MAX_CHARS = 500
# Phương án "Khác: …" do platform thêm; nhãn của model trùng các từ này bị từ chối (so sánh không phân biệt hoa thường,
# bỏ dấu `:`/`…` ở cuối).
RESERVED_LABELS = frozenset({"khác", "khac", "other", "others", "khác…", "other…"})
OTHER_LABEL = "Khác"


class ChoiceOption(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    label: str = Field(min_length=1, max_length=LABEL_MAX_CHARS)
    description: str = Field(default="", max_length=DESCRIPTION_MAX_CHARS)
    recommended: bool = False


class ChoiceQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    header: str = Field(min_length=1, max_length=HEADER_MAX_CHARS)
    question: str = Field(min_length=1, max_length=QUESTION_MAX_CHARS)
    options: list[ChoiceOption] = Field(min_length=MIN_OPTIONS, max_length=MAX_OPTIONS)
    multi_select: bool = False

    @model_validator(mode="after")
    def _well_formed(self) -> "ChoiceQuestion":
        if not self.header.strip() or not self.question.strip():
            raise ValueError("header và question không được rỗng")
        labels = [option.label.strip() for option in self.options]
        if not all(labels):
            raise ValueError("label của phương án không được rỗng")
        if len({label.casefold() for label in labels}) != len(labels):
            raise ValueError(f"label trùng trong câu '{self.header}'")
        if any(_reserved(label) for label in labels):
            raise ValueError("không tự viết phương án Khác/Other: platform luôn thêm 'Khác: …' có ô nhập chữ")
        if sum(option.recommended for option in self.options) > 1:
            raise ValueError(f"tối đa một phương án recommended mỗi câu ('{self.header}')")
        return self


class ChoiceAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    question_index: int = Field(ge=0)
    selected: list[int] = Field(default_factory=list)
    other_text: str | None = Field(default=None, max_length=OTHER_TEXT_MAX_CHARS)


class InvalidChoiceAnswer(ValueError):
    """`choice_answers` không khớp câu đã hỏi (HTTP 422 `invalid_choice_answer`)."""


_QUESTIONS = TypeAdapter(list[ChoiceQuestion])
_ANSWERS = TypeAdapter(list[ChoiceAnswer])


def _reserved(label: str) -> bool:
    return label.strip().rstrip(" :.…").casefold() in RESERVED_LABELS


def parse_choices(value: Iterable[Any]) -> list[ChoiceQuestion]:
    """`choices` của control call → model đã kiểm; sai giới hạn → `ValueError` (thông điệp không chứa nội dung model)."""
    questions = _QUESTIONS.validate_python(list(value))
    if not 1 <= len(questions) <= MAX_QUESTIONS:
        raise ValueError(f"choices cần 1–{MAX_QUESTIONS} câu (có {len(questions)})")
    return questions


def _one_line(text: str) -> str:
    return " ".join(text.split())


def check_answers(choices: Sequence[Mapping[str, Any] | ChoiceQuestion],
                  answers: Sequence[Mapping[str, Any] | ChoiceAnswer]) -> list[ChoiceAnswer]:
    """Kiểm câu trả lời theo đúng câu đã hỏi; trả câu trả lời theo thứ tự câu hỏi, `other_text` đã gọn (rỗng → None).

    Đủ mọi câu, mỗi câu đúng một lần; chỉ số phương án trong khoảng, không trùng; câu chọn một có đúng một lựa chọn (một
    phương án hoặc chữ "Khác"); câu chọn nhiều có ít nhất một."""
    try:
        questions = _QUESTIONS.validate_python([item if isinstance(item, ChoiceQuestion) else dict(item)
                                                for item in choices])
        parsed = _ANSWERS.validate_python([item if isinstance(item, ChoiceAnswer) else dict(item) for item in answers])
    except ValidationError as exc:
        raise InvalidChoiceAnswer(f"choice_answers sai dạng ({exc.error_count()} lỗi)") from None
    if not questions:
        raise InvalidChoiceAnswer("câu hỏi này không có phương án để chọn")
    by_index: dict[int, ChoiceAnswer] = {}
    for answer in parsed:
        if answer.question_index >= len(questions):
            raise InvalidChoiceAnswer(f"question_index {answer.question_index} ngoài khoảng")
        if answer.question_index in by_index:
            raise InvalidChoiceAnswer(f"câu {answer.question_index} được trả lời hai lần")
        by_index[answer.question_index] = answer
    missing = [index for index in range(len(questions)) if index not in by_index]
    if missing:
        raise InvalidChoiceAnswer(f"thiếu câu trả lời cho câu {', '.join(str(index) for index in missing)}")
    out = []
    for index, question in enumerate(questions):
        answer = by_index[index]
        if len(set(answer.selected)) != len(answer.selected):
            raise InvalidChoiceAnswer(f"câu {index}: phương án chọn trùng")
        if any(not 0 <= item < len(question.options) for item in answer.selected):
            raise InvalidChoiceAnswer(f"câu {index}: chỉ số phương án ngoài khoảng")
        other = _one_line(answer.other_text or "") or None
        count = len(answer.selected) + (other is not None)
        if not question.multi_select and count != 1:
            raise InvalidChoiceAnswer(f"câu {index} chỉ chọn một (một phương án hoặc Khác)")
        if question.multi_select and count < 1:
            raise InvalidChoiceAnswer(f"câu {index} cần ít nhất một lựa chọn")
        out.append(ChoiceAnswer(question_index=index, selected=sorted(answer.selected), other_text=other))
    return out


def _values(question: ChoiceQuestion, answer: ChoiceAnswer) -> str:
    values = [question.options[item].label.strip() for item in answer.selected]
    if answer.other_text:
        values.append(answer.other_text)
    return ", ".join(values)


def answer_text(choices: Sequence[Mapping[str, Any] | ChoiceQuestion],
                answers: Sequence[Mapping[str, Any] | ChoiceAnswer]) -> str:
    """Chữ của tin trả lời (đã kiểm bằng `check_answers`): mỗi câu một dòng `<header>: <nhãn>[, <nhãn>]`; chữ "Khác"
    là chính chữ người gõ."""
    questions = parse_stored(choices)
    checked = check_answers(questions, answers)
    return "\n".join(f"{_one_line(question.header)}: {_values(question, answer)}"
                     for question, answer in zip(questions, checked))


def answer_items(choices: Sequence[Mapping[str, Any] | ChoiceQuestion],
                 answers: Sequence[Mapping[str, Any] | ChoiceAnswer]) -> list[dict[str, Any]]:
    """Câu trả lời có cấu trúc cho thẻ hỏi–đáp trong chat: mỗi câu hỏi kèm nhãn đã chọn và chữ "Khác" (nếu có)."""
    questions = parse_stored(choices)
    checked = check_answers(questions, answers)
    return [{"header": _one_line(question.header), "question": _one_line(question.question),
             "answers": [question.options[item].label.strip() for item in answer.selected],
             "other_text": answer.other_text}
            for question, answer in zip(questions, checked)]


def model_answer_text(choices: Sequence[Mapping[str, Any] | ChoiceQuestion],
                      answers: Sequence[Mapping[str, Any] | ChoiceAnswer]) -> str:
    """Bản cho history của model: mỗi câu một dòng `<câu hỏi> → <nhãn>[, <nhãn>]` (câu hỏi đầy đủ thay cho header)."""
    questions = parse_stored(choices)
    checked = check_answers(questions, answers)
    return "\n".join(f"{_one_line(question.question)} → {_values(question, answer)}"
                     for question, answer in zip(questions, checked))


def render_choices_text(question: str, choices: Sequence[Mapping[str, Any] | ChoiceQuestion] | None) -> str:
    """Câu dẫn + từng câu với phương án đánh số (kèm mô tả, đề xuất) và dòng "Khác"; không có `choices` → câu dẫn."""
    if not choices:
        return question
    try:
        questions = parse_stored(choices)
    except ValidationError:  # dữ liệu lưu sai dạng: chỉ còn câu dẫn, không chặn việc dựng history
        return question
    parts = [question.strip()] if question.strip() else []
    total = len(questions)
    for number, item in enumerate(questions, start=1):
        mode = "chọn nhiều" if item.multi_select else "chọn một"
        counter = f"{number}/{total} " if total > 1 else ""
        lines = [f"{counter}**{_one_line(item.header)}**: {_one_line(item.question)} ({mode})"]
        for index, option in enumerate(item.options, start=1):
            mark = " (đề xuất)" if option.recommended else ""
            detail = f": {_one_line(option.description)}" if option.description.strip() else ""
            lines.append(f"{index}. {option.label.strip()}{mark}{detail}")
        lines.append(f"{OTHER_LABEL}: người trả lời tự gõ câu trả lời")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def parse_stored(choices: Sequence[Mapping[str, Any] | ChoiceQuestion]) -> list[ChoiceQuestion]:
    """`choices` đã lưu (state, `runs.output`, `messages.choices`) → model; dữ liệu do platform ghi nên không kiểm lại giới
    hạn số câu."""
    return _QUESTIONS.validate_python([item if isinstance(item, ChoiceQuestion) else dict(item) for item in choices])
