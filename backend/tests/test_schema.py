from typing import Any

from letterlens.domain import ExplanationDraft, Extraction
from letterlens.llm.schema import strict_schema


def walk(node: Any) -> list[dict[str, Any]]:
    found = []
    if isinstance(node, dict):
        if node.get("type") == "object" and "properties" in node:
            found.append(node)
        for value in node.values():
            found += walk(value)
    elif isinstance(node, list):
        for value in node:
            found += walk(value)
    return found


def test_extraction_schema_is_strict() -> None:
    schema = strict_schema(Extraction)
    assert "$defs" not in schema and "$ref" not in str(schema)
    for obj in walk(schema):
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])


def test_explanation_schema_has_no_open_objects() -> None:
    schema = strict_schema(ExplanationDraft)
    for obj in walk(schema):
        assert obj["additionalProperties"] is False


def test_document_text_is_bounded() -> None:
    """One request cannot send millions of characters (and so tokens) to the model."""
    import pytest
    from pydantic import ValidationError

    from letterlens.domain import MAX_DOCUMENT_CHARS, LetterDocument, OcrLine

    def doc(lines: int, chars: int) -> LetterDocument:
        return LetterDocument(
            lines=[OcrLine(page=1 + i // 500, index=1 + i % 500, text="x" * chars) for i in range(lines)]
        )

    assert doc(100, MAX_DOCUMENT_CHARS // 100)  # exactly at the limit
    with pytest.raises(ValidationError):
        doc(2000, 2000)  # 4 million characters
