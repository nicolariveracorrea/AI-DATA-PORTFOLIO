from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import BASE_DIR
from app.evaluate import evaluate, load_cases

QUESTIONS = BASE_DIR / "eval" / "questions.json"


def test_load_cases() -> None:
    cases = load_cases(QUESTIONS)
    assert len(cases) == 12
    assert len({case.id for case in cases}) == 12
    assert sum(case.expected_doc_id is None for case in cases) == 2
    assert all(case.question for case in cases)


def test_evaluation_regression_with_hash_embeddings(settings) -> None:
    report = evaluate(settings, questions_path=QUESTIONS, top_k=4)
    assert report.documents == 8
    assert report.chunks > 0
    assert report.hit_at_1 >= 0.9
    assert report.hit_at_3 >= 0.9
    assert report.mrr >= 0.85
    assert report.answer_accuracy >= 0.9
    assert report.refusal_accuracy == 1.0
    assert report.overall_accuracy >= 0.9

    payload = report.as_dict()
    assert payload["metrics"]["hit_at_3"] == round(report.hit_at_3, 4)
    assert len(payload["cases"]) == 12
    json.dumps(payload)


def test_evaluation_rejects_empty_questions(tmp_path: Path) -> None:
    empty = tmp_path / "empty.json"
    empty.write_text('{"questions": []}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_cases(empty)
