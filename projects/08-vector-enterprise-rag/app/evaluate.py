"""Evaluación reproducible de recuperación y abstención (sin LLM ni base externa).

Uso:
    python -m app.evaluate --embedding-backend hash
    python -m app.evaluate --embedding-backend sentence-transformers --json

El conjunto de preguntas es pequeño y sintético: sirve para detectar regresiones
de chunking/embeddings/umbral, no como benchmark académico.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from app.answering import ExtractiveAnswerer
from app.config import BASE_DIR, Settings, get_settings
from app.embeddings import Embedder, build_embedder
from app.ingest import Ingestor
from app.retriever import QueryService
from app.store import InMemoryVectorStore


@dataclass(frozen=True)
class EvaluationCase:
    id: str
    question: str
    expected_doc_id: str | None
    expect_refusal: bool


@dataclass(frozen=True)
class CaseResult:
    id: str
    question: str
    expected_doc_id: str | None
    retrieved_doc_id: str | None
    rank: int | None
    grounded: bool
    cited_doc_ids: tuple[str, ...]
    correct: bool
    detail: str


@dataclass(frozen=True)
class EvaluationReport:
    cases: tuple[CaseResult, ...]
    hit_at_1: float
    hit_at_3: float
    mrr: float
    answer_accuracy: float
    refusal_accuracy: float
    overall_accuracy: float
    embedding_backend: str
    documents: int
    chunks: int
    top_k: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "embedding_backend": self.embedding_backend,
            "documents": self.documents,
            "chunks": self.chunks,
            "top_k": self.top_k,
            "metrics": {
                "hit_at_1": round(self.hit_at_1, 4),
                "hit_at_3": round(self.hit_at_3, 4),
                "mrr": round(self.mrr, 4),
                "answer_accuracy": round(self.answer_accuracy, 4),
                "refusal_accuracy": round(self.refusal_accuracy, 4),
                "overall_accuracy": round(self.overall_accuracy, 4),
            },
            "cases": [
                {
                    "id": case.id,
                    "question": case.question,
                    "expected_doc_id": case.expected_doc_id,
                    "retrieved_doc_id": case.retrieved_doc_id,
                    "rank": case.rank,
                    "grounded": case.grounded,
                    "cited_doc_ids": list(case.cited_doc_ids),
                    "correct": case.correct,
                    "detail": case.detail,
                }
                for case in self.cases
            ],
        }


def load_cases(path: Path) -> list[EvaluationCase]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw_questions = payload.get("questions", [])
    cases = [
        EvaluationCase(
            id=str(item["id"]),
            question=str(item["question"]),
            expected_doc_id=item.get("expected_doc_id"),
            expect_refusal=bool(item.get("expect_refusal", item.get("expected_doc_id") is None)),
        )
        for item in raw_questions
    ]
    if not cases:
        raise ValueError("El archivo de evaluación no contiene preguntas")
    return cases


def evaluate(
    settings: Settings,
    *,
    questions_path: Path,
    top_k: int = 4,
    embedder: Embedder | None = None,
    show_progress: bool = False,
) -> EvaluationReport:
    store = InMemoryVectorStore(dimension=settings.embedding_dimension)
    concrete_embedder = embedder or build_embedder(settings)
    ingestor = Ingestor(store, concrete_embedder, settings)
    ingestion = ingestor.run()
    cases = load_cases(questions_path)
    service = QueryService(store, concrete_embedder, ExtractiveAnswerer(), settings)

    results: list[CaseResult] = []
    answerable_ranks: list[int | None] = []
    answerable_correct = 0
    answerable_total = 0
    refusal_correct = 0
    refusal_total = 0

    for index, case in enumerate(cases, start=1):
        if show_progress:
            print(f"[{index}/{len(cases)}] {case.id}", file=sys.stderr)
        response = service.query(case.question, top_k=top_k)
        hits = service.retrieve(case.question, top_k=top_k)
        retrieved_ids = [hit.chunk.doc_id for hit in hits]
        retrieved = retrieved_ids[0] if retrieved_ids else None
        rank = None
        if case.expected_doc_id:
            try:
                rank = retrieved_ids.index(case.expected_doc_id) + 1
            except ValueError:
                rank = None
        cited = tuple(citation.doc_id for citation in response.citations)

        if case.expected_doc_id is None:
            refusal_total += 1
            correct = not response.grounded
            if correct:
                refusal_correct += 1
            detail = (
                "abstención correcta"
                if correct
                else f"respondió sin evidencia: {response.answer[:90]}"
            )
        else:
            answerable_total += 1
            answerable_ranks.append(rank)
            correct = response.grounded and case.expected_doc_id in cited
            if correct:
                answerable_correct += 1
            if rank is None:
                detail = "documento esperado fuera del top-k"
            elif not response.grounded:
                detail = f"recuperado en rank {rank}, pero se abstuvo"
            elif not correct:
                detail = f"recuperado en rank {rank}, pero citó {cited}"
            else:
                detail = f"correcto (rank {rank})"

        results.append(
            CaseResult(
                id=case.id,
                question=case.question,
                expected_doc_id=case.expected_doc_id,
                retrieved_doc_id=retrieved,
                rank=rank,
                grounded=response.grounded,
                cited_doc_ids=cited,
                correct=correct,
                detail=detail,
            )
        )

    hit_at_1 = (
        sum(1 for rank in answerable_ranks if rank == 1) / answerable_total
        if answerable_total
        else 0.0
    )
    hit_at_3 = (
        sum(1 for rank in answerable_ranks if rank is not None and rank <= 3)
        / answerable_total
        if answerable_total
        else 0.0
    )
    mrr = (
        sum(1.0 / rank for rank in answerable_ranks if rank is not None)
        / answerable_total
        if answerable_total
        else 0.0
    )
    answer_accuracy = answerable_correct / answerable_total if answerable_total else 0.0
    refusal_accuracy = refusal_correct / refusal_total if refusal_total else 0.0
    overall = (answerable_correct + refusal_correct) / len(cases)

    return EvaluationReport(
        cases=tuple(results),
        hit_at_1=hit_at_1,
        hit_at_3=hit_at_3,
        mrr=mrr,
        answer_accuracy=answer_accuracy,
        refusal_accuracy=refusal_accuracy,
        overall_accuracy=overall,
        embedding_backend=concrete_embedder.backend,
        documents=ingestion.documents_indexed,
        chunks=ingestion.chunks_indexed,
        top_k=top_k,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evalúa recuperación y abstención de VECTOR")
    parser.add_argument("--docs-dir", type=Path, help="Sobrescribe DOCS_DIR")
    parser.add_argument("--questions", type=Path, default=BASE_DIR / "eval" / "questions.json")
    parser.add_argument("--top-k", type=int, default=4)
    parser.add_argument(
        "--embedding-backend",
        choices=["sentence-transformers", "hash"],
        help="Sobrescribe EMBEDDING_BACKEND",
    )
    parser.add_argument("--json", action="store_true", help="Salida JSON únicamente")
    args = parser.parse_args(argv)

    settings = get_settings()
    if args.docs_dir:
        settings = replace(settings, docs_dir=args.docs_dir)
    if args.embedding_backend:
        settings = replace(settings, embedding_backend=args.embedding_backend)
    settings = replace(settings, store_backend="memory")
    if not 1 <= args.top_k <= settings.max_top_k:
        parser.error(f"--top-k debe estar entre 1 y {settings.max_top_k}")

    report = evaluate(settings, questions_path=args.questions, top_k=args.top_k)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
        return 0

    print(f"Embeddings: {report.embedding_backend} · documentos: {report.documents} · "
          f"chunks: {report.chunks} · top_k: {report.top_k}")
    print("-" * 110)
    for case in report.cases:
        status = "OK " if case.correct else "FALLA"
        print(
            f"{status} {case.id:<28} esperado={str(case.expected_doc_id):<32} "
            f"rank={str(case.rank):<4} {case.detail}"
        )
    print("-" * 110)
    print(
        f"hit@1={report.hit_at_1:.2%} hit@3={report.hit_at_3:.2%} MRR={report.mrr:.3f} "
        f"respuestas={report.answer_accuracy:.2%} abstención={report.refusal_accuracy:.2%} "
        f"global={report.overall_accuracy:.2%}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
